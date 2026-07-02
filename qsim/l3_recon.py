"""L3 (MBO) order book reconstruction and L2 snapshot generation.

This module is the heart of the data pipeline. It reconstructs the full
order book state from sequential MBO events (ADD, MODIFY, CANCEL, TRADE,
FILL, CLEAR_BOOK), then derives L2 (MBP-10-like) snapshots for feature
extraction and tracks FIFO queue positions for fill-probability labels.

The ``Book`` class implements the order-tracking state machine from
Databento's Order Tracking example. The core semantics:

* Orders are stored in a FIFO queue per price level (CME Globex matching).
* On MODIFY: an order **loses its queue priority** if its price changes
  or its size increases (the timestamp is updated to the current time,
  moving it to the back of the queue). This is the critical domain rule
  from the Databento docs.
* ``F_LAST`` in the flags bitfield marks the last message in an event
  sequence — the correct moment to snapshot the book for L2 feature rows.
"""

from typing import Optional
from sortedcontainers import SortedDict
from dataclasses import dataclass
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

@dataclass
class ActiveLabel:
    """Internal tracker for a hypothetical order waiting to fill."""
    timestamp_ns: int
    price_tq: int
    remaining_ahead: int # starts at total_queue_depth_ahead + 1
    fill_time_ns: int = -1
    queue_position: int = 0
    total_queue_depth_ahead: int = 0
    emitted_horizons: set = None
    
    def __post_init__(self):
        if self.emitted_horizons is None:
            self.emitted_horizons = set()
    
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

    Raises:
        NotImplementedError: _description_
        NotImplementedError: _description_
        NotImplementedError: _description_

    Returns:
        _type_: _description_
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

class Book:
    """Full L3 order book reconstructed from MBO events.

    Maintains per-order state across all price levels and sides.
    Can generate L2 (MBP-10) snapshots for downstream feature extraction.

    **MODIFY queue-priority rule** (from Databento Order Tracking example):
    If a MODIFY changes the price or increases the size, the order loses
    its FIFO priority and is moved to the back of the queue.

    This is the primary runtime data structure. Every downstream label
    (queue position, fill probability) and every L2 feature (spread,
    imbalance, microprice) depends on its correctness.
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

    def apply(self, event: "L3Event") -> None:
        """Process a single MBO event and update book state.

        Handles ADD, CANCEL, MODIFY, TRADE, FILL, CLEAR_BOOK.

        MODIFY semantics (from Databento Order Tracking):
        If the price changes or size increases, the order loses priority
        — its timestamp is updated to the event timestamp, moving it to
        the back of the FIFO queue.

        Args:
            event: Normalized L3 event from ``load_day_mbo``.
        """
        if event.action == "ADD":
            state = OrderState(
                order_id=event.order_id,
                side=event.side,
                price_tq=event.price_tq,
                quantity=event.quantity,
                ts_event_ns=event.timestamp_ns,
            )
            self.orders_by_id[event.order_id] = state # add orderstate to the order book
            levels = self.bids if event.side == "BID" else self.asks
            if event.price_tq not in levels:
                levels[event.price_tq] = [] # first order at this price level
            levels[event.price_tq].append(state) # back of FIFO queue
            self._events.record_add(event.side, event.price_tq, event.timestamp_ns)
            
        elif event.action == "CANCEL":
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
                level[event.price_tq].append(state) # back of FIFO queue
            else:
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
        
        elif event.action == "NONE":
            pass

    def snapshot(self, levels: int = 10, timestamp_ns: int | None = None) -> dict:
        """Generate an L2 (MBP-10) snapshot from current book state.

        Returns aggregate bid/ask prices and sizes for the top N levels,
        matching the structure expected by ``l2_features.extract_features``.

        Args:
            levels: Number of price levels to include on each side (default 10).

        Returns:
            Polars DataFrame with one row: bid/ask prices, sizes, and counts
            for ``levels`` levels on each side.
        """
        data: dict[str,object] = {}
        for i in range(levels):
            for side_key, side_dict in [("bid", self.bids), ("ask", self.asks)]:
                info = self._level_info(side_dict, i)
                if info is not None:
                    data[f"{side_key}_px_{i:02d}"] = info[0]
                    data[f"{side_key}_sz_{i:02d}"] = info[1]
                    data[f"{side_key}_ct_{i:02d}"] = info[2]
                else:
                    data[f"{side_key}_px_{i:02d}"] = None
                    data[f"{side_key}_sz_{i:02d}"] = None
                    data[f"{side_key}_ct_{i:02d}"] = None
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
    
    def _remove_order(self, order_id: str) -> None:
        state = self.orders_by_id.pop(order_id, None)
        if state is None:
            return # order already gone
        levels = self.bids if state.side == "BID" else self.asks
        if state.price_tq in levels:
            levels[state.price_tq] = [
                order for order in levels[state.price_tq] if order.order_id != order_id
            ]
            if not levels[state.price_tq]: del levels[state.price_tq]
    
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
        return (price, sum(order.quantity for order in orders), len(orders))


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
    snapshot_rows: list[dict] = []
    next_label_time = events[0].timestamp_ns
    
    for event in events: # track qty changes at each active label's price level
        # check if event removes qty from level that active label is watching
        for label in active[:]:
            if (event.action in ("MODIFY", "CANCEL", "FILL", "TRADE") and event.side == "BID" and event.price_tq == label.price_tq):
                
                removed = compute_removed_qty(event, book)
                label.remaining_ahead -= removed
                if label.remaining_ahead <= 0 and label.fill_time_ns == -1:
                    label.fill_time_ns = event.timestamp_ns
        
        book.apply(event)
        
        # generate new label at interval + F_LAST end
        if event.timestamp_ns >= next_label_time and (event.flags & 128):
            if book.bids:
                best_bid_price, bid_queue = book.bids.peekitem(-1)
                total_qty = sum(order.quantity for order in bid_queue)
                order_count = len(bid_queue)
                
                for h in horizons_ns:
                    active.append(ActiveLabel(
                        timestamp_ns=event.timestamp_ns,
                        price_tq=best_bid_price,
                        remaining_ahead=total_qty + order_qty,
                        queue_position=order_count,
                        total_queue_depth_ahead=total_qty,
                    ))
                
            next_label_time = event.timestamp_ns + label_interval_ns
            
        if event.flags & 128:
            snapshot_rows.append(book.snapshot(timestamp_ns=event.timestamp_ns))
            
        # check for expired horizons
        for label in active[:]:
            for h in horizons_ns:
                if h not in label.emitted_horizons and event.timestamp_ns >= label.timestamp_ns + h:
                    label.emitted_horizons.add(h)
                    filled = label.fill_time_ns != -1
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
                    if len(label.emitted_horizons) == len(horizons_ns):
                        active.remove(label)
    return completed
    
def compute_removed_qty(event: L3Event, book: Book) -> int:
    """How many contracts were removed from this order."""
    if event.action == "CANCEL":
        state = book.orders_by_id.get(event.order_id)
        return state.quantity if state else 0
    elif event.action == "MODIFY":
        state = book.orders_by_id.get(event.order_id)
        if state is None:
            return 0
        
        old_qty = state.quantity
        new_qty = event.quantity
        if state.price_tq != event.price_tq:
            return old_qty # entire order leaves level
        elif new_qty > old_qty:
            # MODIFY with size increase at same price means order stays but gets pushed back
            return -(new_qty - old_qty)
        elif new_qty < old_qty:
            return old_qty - new_qty # partial removal
        return 0
    elif event.action in ("TRADE", "FILL"):
        # CME sends subsequent MODIFY/CANCEL after TRADE/FILL events
        return 0
    return 0


def estimate_queue_position(
    queue: "pl.DataFrame",
    order_id: str,
    timestamp_ns: int,
) -> Optional[int]:
    """Estimate the queue position of a specific order at a given time.

    Convenience wrapper around ``Book.queue_position()`` for queries
    against pre-computed queue reconstructions.

    Parameters
    ----------
    queue : pl.DataFrame
        Output of ``reconstruct_queue``.
    order_id : str
        The order of interest.
    timestamp_ns : int
        Query time in nanoseconds since epoch.

    Returns
    -------
    int or None
        Estimated position (0 = first), or None if the order is not found.
    """
    raise NotImplementedError("estimate_queue_position not implemented yet")


def compute_queue_imbalance(
    mbo: "pl.DataFrame",
    window_ns: int = 100_000_000,
) -> "pl.LazyFrame":
    """Compute cumulative queue-imbalance ratio over a rolling window.

    Queue imbalance = (bid_volume - ask_volume) / (bid_volume + ask_volume)
    at each price level.

    Parameters
    ----------
    mbo : pl.DataFrame
        Full-day MBO data.
    window_ns : int
        Rolling window in nanoseconds (default 100 ms).

    Returns
    -------
    pl.LazyFrame
        Time series of queue-imbalance values.
    """
    raise NotImplementedError("compute_queue_imbalance not implemented yet")
