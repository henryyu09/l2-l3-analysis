"""L3 (MBO) order book reconstruction and L2 snapshot generation.
"""

import logging
from typing import Optional
from itertools import islice
from sortedcontainers import SortedDict
from dataclasses import dataclass, field
from collections import deque
import polars as pl

from qsim.pipeline import L3Event

@dataclass
class OrderState:
    order_id: str
    side: str # "BID" or "ASK"
    price_tq: int
    quantity: int # remaining contracts
    ts_event_ns: int # for FIFO prio
    instrument_id: int | None = None # source instrument id, None when source provides none

@dataclass
class ActiveLabel:
    """A hypothetical order resting behind tracked ahead orders at one price.

    The hypothetical order joins the back of the queue at its spawn price.
    Orders resting at that price at spawn are ahead of it. They are tracked
    by order id in ahead_orders in FIFO order. Orders that arrive after
    spawn sit behind the hypothetical order and are never tracked. Their
    adds, cancels, shrinks, and size increases therefore cannot affect this
    label. An ahead order moves behind the hypothetical order when it
    changes price or increases in size at the same price. That rule matches
    Databento priority loss semantics and the Book.apply modify rule.

    Call on_event before Book.apply for each event. FILL volume at the
    label side and price consumes the queue in FIFO order, ahead orders
    first and then the hypothetical order. TRADE rows carry the aggressor
    side and never consume a resting queue here. The FILL rows that follow
    a TRADE carry the passive resting side, so they are the single
    consumption source in continuous trading. A side-less execution marks an
    opening auction. Identified FILLs debit only their own ahead orders, and
    unresolved horizons that overlap the auction are excluded because auction
    rows do not establish the hypothetical order's allocation. A cancel or
    modify that empties the ahead queue only moves the hypothetical order to
    the front of the queue. It does
    not fill the label. Only a later FILL that reaches the hypothetical
    order fills it, at that FILL event time. A CLEAR_BOOK event removes
    every resting order, so it invalidates the label instead of leaving
    it tracking pre-reset order ids.
    """

    timestamp_ns: int
    price_tq: int
    side: str = "BID"
    order_qty: int = 1
    ahead_orders: dict[str, int] = field(default_factory=dict)
    hypothetical_remaining_qty: int | None = None
    fill_time_ns: int = -1
    queue_position: int = 0
    total_queue_depth_ahead: int = 0
    emitted_horizons: set = None
    invalidated: bool = False
    auction_censored_at_ns: int | None = None

    def __post_init__(self):
        if self.emitted_horizons is None:
            self.emitted_horizons = set()
        if self.hypothetical_remaining_qty is None:
            self.hypothetical_remaining_qty = self.order_qty

    @property
    def remaining_ahead(self) -> int:
        """Total quantity still ahead of the hypothetical order."""
        return sum(self.ahead_orders.values())

    def on_event(self, event: "L3Event", book: "Book") -> bool:
        """Update the tracked ahead queue for one event.

        The book must still hold its pre-event state. A MODIFY size increase
        is judged against the resting quantity in the book. Returns True
        only when this event fills the hypothetical order.
        """
        if self.fill_time_ns != -1 or self.invalidated:
            return False

        if event.action == "CLEAR_BOOK":
            self.ahead_orders.clear()
            self.invalidated = True
            return False

        if (
            event.side == "NONE"
            and event.action in ("TRADE", "FILL")
            and event.fill_qty > 0
        ):
            if self.auction_censored_at_ns is None:
                self.auction_censored_at_ns = event.timestamp_ns
            # Ahead membership supplies the resting side and price, which
            # can differ from the execution price on the FILL row.
            if event.action == "FILL" and event.order_id in self.ahead_orders:
                remaining = self.ahead_orders[event.order_id] - event.fill_qty
                if remaining > 0:
                    self.ahead_orders[event.order_id] = remaining
                else:
                    del self.ahead_orders[event.order_id]
            return False

        if self.auction_censored_at_ns is not None or event.side != self.side:
            return False

        if event.action == "TRADE":
            # TRADE rows carry the aggressor side. The passive side fills
            # are reported by the following FILL rows, so a TRADE alone
            # must not consume any resting queue.
            return False

        if event.action == "FILL":
            if event.price_tq != self.price_tq or event.fill_qty <= 0:
                return False
            qty = event.fill_qty
            while qty > 0 and self.ahead_orders:
                front_id = next(iter(self.ahead_orders))
                front_qty = self.ahead_orders[front_id]
                take = min(qty, front_qty)
                qty -= take
                if take == front_qty:
                    del self.ahead_orders[front_id]
                else:
                    self.ahead_orders[front_id] = front_qty - take
            if qty <= 0 or self.ahead_orders:
                return False
            self.hypothetical_remaining_qty -= min(qty, self.hypothetical_remaining_qty)
            if self.hypothetical_remaining_qty > 0:
                return False
            self.fill_time_ns = event.timestamp_ns
            return True

        if event.action == "CANCEL":
            ahead_qty = self.ahead_orders.get(event.order_id)
            if ahead_qty is None:
                return False
            if event.cancel_qty > 0:
                state = book.orders_by_id.get(event.order_id) if book is not None else None
                if state is not None:
                    # Reconcile against the post-cancel absolute quantity
                    # implied by the pre-event book state. A confirming
                    # cancel after a fill therefore cannot debit the same
                    # lots a second time, and the min cap keeps a cancel
                    # sync from ever increasing the tracked remainder.
                    post_qty = max(state.quantity - event.cancel_qty, 0)
                    synced = min(ahead_qty, post_qty)
                else:
                    synced = ahead_qty - min(event.cancel_qty, ahead_qty)
            else:
                synced = 0
            if synced <= 0:
                del self.ahead_orders[event.order_id]
            else:
                self.ahead_orders[event.order_id] = synced
            return False

        if event.action == "MODIFY":
            if event.order_id not in self.ahead_orders:
                return False
            state = book.orders_by_id.get(event.order_id)
            if state is None:
                return False
            if state.price_tq != self.price_tq or event.price_tq != self.price_tq:
                del self.ahead_orders[event.order_id]
                return False
            if event.quantity > state.quantity:
                # Size increase at the same price loses priority. The whole
                # order moves behind the hypothetical order.
                del self.ahead_orders[event.order_id]
                return False
            if event.quantity <= 0:
                del self.ahead_orders[event.order_id]
                return False
            # Same price without a size increase keeps priority. Sync to
            # the new resting quantity, capped at the tracked remainder.
            # The cap stops a confirming modify from restoring lots that
            # an earlier fill already consumed from the tracked queue.
            self.ahead_orders[event.order_id] = min(
                self.ahead_orders[event.order_id], event.quantity
            )
            return False

        return False
    
@dataclass
class FillLabel:
    """Ground truth fill label for hypothetical passive buy order."""
    timestamp_ns: int
    side: str
    price_tq: int
    order_qty: int
    filled_within_horizon: bool
    time_to_fill_ns: int
    queue_position: int
    total_queue_depth_ahead: int
    horizon_ns: int
    
class RollingEventTracker:
    """Tracks aggregate event counts per (side, price) for L2 features.
    """
    def __init__(self, window_ns: int = 1_000_000_000):
        self.window_ns = window_ns
        self._adds: dict[str, dict[int, deque]] = {}
        self._cancels: dict[str, dict[int,deque]] = {}
        self._fills: dict[str, dict[int, deque]] = {}
        self._last_fill_ts: dict[str, dict[int, int]] = {}
    
    def record_add(self, side: str, price_tq: int, ts: int):
        dq = self._adds.setdefault(side, {}).setdefault(price_tq, deque())
        dq.append((ts, 1))
    
    def record_cancel(self, side: str, price_tq: int, ts: int):
        dq = self._cancels.setdefault(side, {}).setdefault(price_tq, deque())
        dq.append((ts, 1))
    
    def record_fill(self, side: str, price_tq: int, ts: int, qty: int):
        dq = self._fills.setdefault(side, {}).setdefault(price_tq, deque())
        dq.append((ts, qty))
        self._last_fill_ts.setdefault(side, {})[price_tq] = ts
        
    def _prune(self, dq: deque, now_ns: int):
        cutoff = now_ns - self.window_ns
        while dq and dq[0][0] < cutoff:
            dq.popleft()
    
    def cancel_rate(self, side: str, price_tq: int, now_ns: int) -> float:
        adds = self._adds.get(side, {}).get(price_tq, deque())
        cancels = self._cancels.get(side, {}).get(price_tq, deque())
        self._prune(adds, now_ns)
        self._prune(cancels, now_ns)
        n_adds = sum(d for _, d in adds)
        n_cancels = sum(d for _, d in cancels)
        total = n_adds + n_cancels
        return n_cancels / total if total > 0 else 0.5
    
    def fill_volume(self, side: str, price_tq: int, now_ns: int) -> int:
        fills = self._fills.get(side, {}).get(price_tq, deque())
        self._prune(fills, now_ns)
        return sum(q for _, q in fills)
    
    def time_since_last_fill(self, side: str, price_tq: int, now_ns: int) -> int:
        last = self._last_fill_ts.get(side, {}).get(price_tq, 0)
        return 0 if last == 0 else now_ns - last

_SNAPSHOT_KEYS: dict[int, tuple[tuple[str, str, str, str, str, str], ...]] = {}


def _snapshot_level_keys(levels: int):
    keys = _SNAPSHOT_KEYS.get(levels)
    if keys is None:
        keys = tuple(
            (
                f"bid_px_{i:02d}", f"bid_sz_{i:02d}", f"bid_ct_{i:02d}",
                f"ask_px_{i:02d}", f"ask_sz_{i:02d}", f"ask_ct_{i:02d}",
            )
            for i in range(levels)
        )
        _SNAPSHOT_KEYS[levels] = keys
    return keys


class Book:
    """Full L3 order book reconstructed from MBO events.

    Maintains per-order state across all price levels and sides.
    Can generate L2 (MBP-10) snapshots for downstream feature extraction.
    """

    def __init__(self) -> None:
        """Initialize empty book.

        Internal state should maintain:
        - orders_by_id: dict[str, OrderState] — all active orders keyed by order_id.
        - bids: SortedDict[int, list[OrderState]] — bid levels, highest price first.
        - asks: SortedDict[int, list[OrderState]] — ask levels, lowest price first.
        """
        self.orders_by_id: dict[str, OrderState] = {}
        self.bids: SortedDict[int, list[OrderState]] = SortedDict() # bid prices, ascending
        self.asks: SortedDict[int, list[OrderState]] = SortedDict() # ask prices, ascending
        self._events = RollingEventTracker()
        # The first event with a non-None instrument_id fixes the book
        # instrument for the whole book lifetime. CLEAR_BOOK removes
        # orders only. It does not reset this value, so a later event
        # for a different instrument still raises in apply.
        self.instrument_id: int | None = None
        # Cached per-price quantity totals. Invariant: each total equals
        # the sum of quantities of the orders in that side's level list
        # at that price. Maintained at every Book.apply mutation site
        # and in _remove_order. Pure speed: snapshot reads these totals
        # instead of re-summing every order at every level.
        self._bid_level_totals: dict[int, int] = {}
        self._ask_level_totals: dict[int, int] = {}

    def apply(self, event: "L3Event") -> None:
        """Process a single MBO event and update book state.

        Handles ADD, CANCEL, MODIFY, TRADE, FILL, CLEAR_BOOK.
        MODIFY semantics (from Databento Order Tracking):
        If the price changes or size increases, the order loses priority
        — its timestamp is updated to the event timestamp, moving it to
        the back of the FIFO queue.
        """
        event_instrument = getattr(event, "instrument_id", None)
        if event_instrument is not None:
            event_instrument = int(event_instrument)
            if self.instrument_id is None:
                self.instrument_id = event_instrument
            elif event_instrument != self.instrument_id:
                raise ValueError(
                    "Book instrument mismatch: book holds instrument "
                    f"{self.instrument_id}, event carries instrument "
                    f"{event_instrument} (action {event.action}, "
                    f"order_id {event.order_id}, "
                    f"ts {event.timestamp_ns})"
                )
        if event.action == "ADD":
            state = OrderState(
                order_id=event.order_id,
                side=event.side,
                price_tq=event.price_tq,
                quantity=event.quantity,
                ts_event_ns=event.timestamp_ns,
                instrument_id=event.instrument_id,
            )
            self.orders_by_id[event.order_id] = state # add orderstate to the order book
            levels = self.bids if event.side == "BID" else self.asks
            if event.price_tq not in levels:
                levels[event.price_tq] = [] # first order at this price level
            self._adjust_total(state, state.quantity)
            levels[event.price_tq].append(state) # back of FIFO queue
            self._events.record_add(event.side, event.price_tq, event.timestamp_ns)
            
        elif event.action == "CANCEL":
            if event.cancel_qty > 0:
                state = self.orders_by_id.get(event.order_id)
                if state is not None:
                    if event.cancel_qty >= state.quantity:
                        self._remove_order(event.order_id)
                    else:
                        self._adjust_total(state, -event.cancel_qty)
                        state.quantity -= event.cancel_qty
            else:
                self._remove_order(event.order_id)
            self._events.record_cancel(event.side, event.price_tq, event.timestamp_ns)
            
        elif event.action == "MODIFY":
            state = self.orders_by_id.get(event.order_id)
            if state is None:
                return # no previous order to modify
            no_prio = (state.price_tq != event.price_tq) or (event.quantity > state.quantity) # if modify occurs, the previous order loses its position in queue and goes to the back
            
            if no_prio:
                self._remove_order(event.order_id)
                # update previous order to new order's values
                state.price_tq = event.price_tq
                state.quantity = event.quantity
                state.ts_event_ns = event.timestamp_ns
                self.orders_by_id[event.order_id] = state
                level = self.bids if state.side == "BID" else self.asks
                if event.price_tq not in level:
                    level[event.price_tq] = [] # first order at this price level
                self._adjust_total(state, state.quantity)
                level[event.price_tq].append(state) # back of FIFO queue
            else:
                self._adjust_total(state, event.quantity - state.quantity)
                state.quantity = event.quantity
        
        elif event.action in ("TRADE", "FILL"):
            pass # CME book updated via subsequent MODIFY/CANCEL
            # state = self.orders_by_id.get(event.order_id)
            # if state is None:
            #     return
            # if event.fill_qty > state.quantity:
            #     print(f"WARNING: fill_qty {event.fill_qty} exceeds remaining {state.quantity} for order {event.order_id} at t={event.timestamp_ns}; clamping to 0")
            #     state.quantity = 0
            # else:
            #     state.quantity -= event.fill_qty
            # if state.quantity <= 0: # negative occurs when there is a data inconsistency or a bug
            #     self._remove_order(event.order_id)
            self._events.record_fill(event.side, event.price_tq, event.timestamp_ns, event.fill_qty)
        
        elif event.action == "CLEAR_BOOK":
            self.orders_by_id.clear()
            self.bids.clear()
            self.asks.clear()
            self._bid_level_totals.clear()
            self._ask_level_totals.clear()
        
        elif event.action == "NONE":
            pass

    def snapshot(self, levels: int = 10, timestamp_ns: int | None = None) -> dict:
        """Generate an L2 (MBP-10) snapshot from current book state.

        Args:
            levels: Number of price levels to include on each side (default 10).

        Returns:
            Polars DataFrame with one row: bid/ask prices, sizes, and counts
            for ``levels`` levels on each side.
        """
        data: dict[str,object] = {}
        bid_top = list(islice(reversed(self.bids.items()), levels))
        ask_top = list(islice(self.asks.items(), levels))
        bid_totals = self._bid_level_totals
        ask_totals = self._ask_level_totals
        for i, (bpx, bsz, bct, apx, asz, act) in enumerate(_snapshot_level_keys(levels)):
            if i < len(bid_top):
                price, orders = bid_top[i]
                total = bid_totals.get(price)
                if total is None:
                    total = sum(order.quantity for order in orders)
                data[bpx] = price
                data[bsz] = total
                data[bct] = len(orders)
            else:
                data[bpx] = None
                data[bsz] = None
                data[bct] = None
            if i < len(ask_top):
                price, orders = ask_top[i]
                total = ask_totals.get(price)
                if total is None:
                    total = sum(order.quantity for order in orders)
                data[apx] = price
                data[asz] = total
                data[act] = len(orders)
            else:
                data[apx] = None
                data[asz] = None
                data[act] = None
        if timestamp_ns is not None:
            data["timestamp_ns"] = timestamp_ns

        return data
    


    def queue_position(self, order_id: str) -> int | None:
        """Get cumulative quantity ahead of a specific order in the FIFO queue.
        0 = front of queue (first to fill). Returns the sum of quantities of all orders ahead of this order at the same price level.

        Args:
            order_id: The order to locate.

        Returns:
            Cumulative quantity of orders ahead (0 if at front), or None if the order is not found.
        """
        state = self.orders_by_id.get(order_id)
        if state is None:
            return None
        levels = self.bids if state.side == "BID" else self.asks
        queue = levels.get(state.price_tq)
        if queue is None:
            return None
        pos = 0
        for order in queue:
            if order.order_id == order_id:
                return pos
            pos += order.quantity
        return None
    
    def _adjust_total(self, state: OrderState, delta: int) -> None:
        """Apply the delta before changing the level or its orders."""
        totals = self._bid_level_totals if state.side == "BID" else self._ask_level_totals
        price = state.price_tq
        total = totals.get(price)
        if total is None:
            levels = self.bids if state.side == "BID" else self.asks
            total = sum(order.quantity for order in levels[price])
        totals[price] = total + delta

    def _remove_order(self, order_id: str) -> None:
        state = self.orders_by_id.pop(order_id, None)
        if state is None:
            return # order already gone
        levels = self.bids if state.side == "BID" else self.asks
        if state.price_tq in levels:
            kept = []
            removed_qty = 0
            for order in levels[state.price_tq]:
                if order.order_id == order_id:
                    removed_qty += order.quantity
                else:
                    kept.append(order)
            if kept:
                self._adjust_total(state, -removed_qty)
                levels[state.price_tq] = kept
            else:
                del levels[state.price_tq]
                totals = self._bid_level_totals if state.side == "BID" else self._ask_level_totals
                totals.pop(state.price_tq, None)
    
    def _level_info(self, levels: SortedDict, idx: int) -> tuple[int, int, int] | None:
        """Returns the information of the idx-th best level.

        Args:
            levels (SortedDict): Number of price levels on each side
            idx (int): index of the level

        Returns:
            tuple[int, int, int] | None: (price_tq, total_size, order_count) for the idx-th best level, or None.
        """
        if idx >= len(levels):
            return None
        price: int
        orders: list[OrderState]
        if levels is self.bids:
            price, orders = levels.peekitem(-(idx + 1)) # best bid = highest price
        else:
            price, orders = levels.peekitem(idx) # best ask = lowest price
        totals = self._bid_level_totals if levels is self.bids else self._ask_level_totals
        total = totals.get(price)
        if total is None:
            total = sum(order.quantity for order in orders)
        return (price, total, len(orders))


def spawn_label(
    book: Book,
    timestamp_ns: int,
    side: str = "BID",
    order_qty: int = 1,
) -> ActiveLabel | None:
    """Create a hypothetical order at the back of the touch queue on one side.

    Every order resting at the touch price becomes an ahead order, keyed by
    order id in FIFO order. Returns None when that side of the book is empty.
    Call this once per label so each label owns a separate ahead dict.
    """
    if side == "BID":
        if not book.bids:
            return None
        price_tq, queue = book.bids.peekitem(-1)
    elif side == "ASK":
        if not book.asks:
            return None
        price_tq, queue = book.asks.peekitem(0)
    else:
        return None
    ahead_orders = {order.order_id: order.quantity for order in queue}
    return ActiveLabel(
        timestamp_ns=timestamp_ns,
        price_tq=price_tq,
        side=side,
        order_qty=order_qty,
        ahead_orders=ahead_orders,
        queue_position=len(queue),
        total_queue_depth_ahead=sum(ahead_orders.values()),
    )


def reconstruct_queue(
    events: list[L3Event],
    horizons_ns: list[int] = None,
    order_qty: int = 1,
    label_interval_ns: int = 100_000_000,
) -> list[FillLabel]:
    # rewrite docstring
    if horizons_ns is None:
        horizons_ns = [100_000_000, 1_000_000_000, 5_000_000_000]
    
    book = Book()
    active: list[ActiveLabel] = []
    completed: list[FillLabel] = []
    auction_excluded_origins = 0
    snapshot_rows: list[dict] = []
    next_label_time = events[0].timestamp_ns
    
    for idx, event in enumerate(events):
        # FIFO label tracking runs before the book applies the event.
        for label in active[:]:
            label.on_event(event, book)
        
        book.apply(event)
        
        # generate new label at interval + F_LAST end
        if event.timestamp_ns >= next_label_time and (event.flags & 128):
            # One tracker per label origin. It emits one FillLabel per
            # horizon at expiry below.
            label = spawn_label(book, event.timestamp_ns, side="BID", order_qty=order_qty)
            if label is not None:
                active.append(label)
            next_label_time = event.timestamp_ns + label_interval_ns
            
        if event.flags & 128:
            snapshot_rows.append(book.snapshot(timestamp_ns=event.timestamp_ns))
            
        # Expire horizons only after the last row at this timestamp.
        # All rows at one timestamp (for example TRADE then several
        # FILL rows) must finish first, so a fill that completes at
        # the exact deadline counts as filled. At stream end the
        # final timestamp has no next row, so expiry runs there too.
        next_is_same_ts = (
            idx + 1 < len(events)
            and events[idx + 1].timestamp_ns == event.timestamp_ns
        )
        # A clear resolves outcomes immediately, including any prior fill.
        cleared = event.action == "CLEAR_BOOK"
        if cleared or not next_is_same_ts:
            for label in active[:]:
                auction_ts = label.auction_censored_at_ns
                for h in horizons_ns:
                    deadline = label.timestamp_ns + h
                    if h in label.emitted_horizons:
                        continue
                    if auction_ts is not None and auction_ts <= deadline:
                        continue
                    if cleared or deadline <= event.timestamp_ns:
                        label.emitted_horizons.add(h)
                        filled = (
                            label.fill_time_ns != -1
                            and label.fill_time_ns <= deadline
                        )
                        completed.append(FillLabel(
                            timestamp_ns=label.timestamp_ns,
                            side="BID",
                            price_tq=label.price_tq,
                            order_qty=order_qty,
                            filled_within_horizon=filled,
                            time_to_fill_ns=label.fill_time_ns if filled else -1,
                            queue_position=label.queue_position,
                            total_queue_depth_ahead=label.total_queue_depth_ahead,
                            horizon_ns=h,
                        ))
                if auction_ts is not None and len(label.emitted_horizons) < len(horizons_ns):
                    auction_excluded_origins += 1
                if auction_ts is not None or len(label.emitted_horizons) == len(horizons_ns):
                    active.remove(label)
    if auction_excluded_origins:
        logging.getLogger(__name__).warning(
            "Excluded %d label origin(s) with horizons overlapping the opening auction",
            auction_excluded_origins,
        )
    return completed
    
def compute_removed_qty(event: L3Event, book: Book) -> int:
    """How many contracts were removed from this order."""
    if event.action == "CANCEL":
        state = book.orders_by_id.get(event.order_id)
        if state is None:
            return 0
        if event.cancel_qty > 0:
            return min(event.cancel_qty, state.quantity)
        return state.quantity
    elif event.action == "MODIFY":
        state = book.orders_by_id.get(event.order_id)
        if state is None:
            return 0
        
        old_qty = state.quantity
        new_qty = event.quantity
        if state.price_tq != event.price_tq:
            return old_qty # entire order leaves level
        elif new_qty > old_qty:
            # Size increase at the same price loses priority. The full resting
            # quantity leaves its ahead position and moves behind any
            # hypothetical order at this price.
            return old_qty
        elif new_qty < old_qty:
            return old_qty - new_qty # partial removal
        return 0
    elif event.action in ("TRADE", "FILL"):
        # CME sends subsequent MODIFY/CANCEL after TRADE/FILL events
        return 0
    return 0
