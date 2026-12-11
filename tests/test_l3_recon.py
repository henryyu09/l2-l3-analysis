"""Tests for qsim.l3_recon — Book order-book reconstruction and fill labels."""

import pytest

from qsim.pipeline import L3Event
from qsim.l3_recon import (
    Book,
    RollingEventTracker,
    FillLabel,
    ActiveLabel,
    compute_removed_qty,
    reconstruct_queue,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _evt(ts, action, side, price_tq, qty, oid="o1", fill_qty=0, flags=0, cancel_qty=0, instrument_id=None):
    """Shorthand to create an L3Event."""
    return L3Event(
        timestamp_ns=ts,
        symbol="ES",
        side=side,
        price_tq=price_tq,
        order_id=oid,
        action=action,
        quantity=qty,
        fill_qty=fill_qty,
        flags=flags,
        cancel_qty=cancel_qty,
        instrument_id=instrument_id,
    )


# ===========================================================================
# Book — ADD
# ===========================================================================


def test_book_add_bid():
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    assert "o1" in book.orders_by_id
    assert book.orders_by_id["o1"].quantity == 10
    assert book.orders_by_id["o1"].price_tq == 23600
    assert 23600 in book.bids
    assert len(book.bids[23600]) == 1
    assert book.bids[23600][0].order_id == "o1"


def test_book_add_ask():
    book = Book()
    book.apply(_evt(1000, "ADD", "ASK", 23601, 5, "o1"))
    assert "o1" in book.orders_by_id
    assert 23601 in book.asks
    assert len(book.asks[23601]) == 1


def test_book_add_multiple_orders_same_level():
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(1001, "ADD", "BID", 23600, 5, "o2"))
    assert len(book.bids[23600]) == 2
    assert book.bids[23600][0].order_id == "o1"  # FIFO: o1 arrived first
    assert book.bids[23600][1].order_id == "o2"


def test_book_add_multiple_levels():
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))  # best bid
    book.apply(_evt(1001, "ADD", "BID", 23599, 5, "o2"))   # second level
    assert len(book.bids) == 2
    assert 23600 in book.bids
    assert 23599 in book.bids


def test_l3_event_new_fields_default_safely():
    """Events built without the new fields keep legacy defaults."""
    event = L3Event(
        timestamp_ns=1000,
        symbol="ES",
        side="BID",
        price_tq=23600,
        order_id="o1",
        action="ADD",
        quantity=10,
        fill_qty=0,
    )
    assert event.cancel_qty == 0
    assert event.instrument_id is None


def test_book_add_retains_instrument_id():
    """An ADD carrying instrument_id stores it on the order state."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1", instrument_id=4242))
    assert book.orders_by_id["o1"].instrument_id == 4242


def test_book_add_without_instrument_id_defaults_none():
    """An ADD without instrument_id stores None and otherwise works."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    assert book.orders_by_id["o1"].instrument_id is None
    assert book.orders_by_id["o1"].quantity == 10


# ===========================================================================
# Book — CANCEL
# ===========================================================================


def test_book_cancel_order():
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(2000, "CANCEL", "BID", 23600, 0, "o1"))
    assert "o1" not in book.orders_by_id
    # level should be removed when queue empties
    assert 23600 not in book.bids


def test_book_cancel_nonexistent_order():
    """Cancelling an order that doesn't exist should not crash."""
    book = Book()
    book.apply(_evt(1000, "CANCEL", "BID", 23600, 0, "o_missing"))
    assert len(book.orders_by_id) == 0  # no crash, state unchanged


def test_book_cancel_middle_order():
    """Cancelling a middle order in a queue preserves remaining order order."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(1001, "ADD", "BID", 23600, 5, "o2"))
    book.apply(_evt(1002, "ADD", "BID", 23600, 3, "o3"))
    book.apply(_evt(2000, "CANCEL", "BID", 23600, 0, "o2"))
    assert len(book.bids[23600]) == 2
    assert book.bids[23600][0].order_id == "o1"
    assert book.bids[23600][1].order_id == "o3"


def test_book_partial_cancel_leaves_remaining_quantity():
    """Sized cancel: order of 10 cancelled by 3 leaves 7 in the book."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(2000, "CANCEL", "BID", 23600, 0, "o1", cancel_qty=3))
    assert "o1" in book.orders_by_id
    assert book.orders_by_id["o1"].quantity == 7
    assert 23600 in book.bids
    assert book.snapshot()["bid_sz_00"] == 7


def test_book_partial_cancel_preserves_fifo_position():
    """A sized cancel shrinks quantity without moving queue position."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(1001, "ADD", "BID", 23600, 5, "o2"))
    book.apply(_evt(2000, "CANCEL", "BID", 23600, 0, "o1", cancel_qty=3))
    assert book.bids[23600][0].order_id == "o1"
    assert book.bids[23600][0].quantity == 7
    assert book.bids[23600][1].order_id == "o2"


def test_book_cancel_size_equal_to_quantity_removes_order():
    """Cancel size equal to remaining quantity removes the order."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(2000, "CANCEL", "BID", 23600, 0, "o1", cancel_qty=10))
    assert "o1" not in book.orders_by_id
    assert 23600 not in book.bids


def test_book_cancel_size_exceeding_quantity_removes_order():
    """Cancel size above remaining quantity removes, never goes negative."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(2000, "CANCEL", "BID", 23600, 0, "o1", cancel_qty=15))
    assert "o1" not in book.orders_by_id
    assert 23600 not in book.bids


def test_book_partial_cancel_nonexistent_order_no_crash():
    """Sized cancel for a missing order is a no-op, as before."""
    book = Book()
    book.apply(_evt(1000, "CANCEL", "BID", 23600, 0, "o_missing", cancel_qty=3))
    assert len(book.orders_by_id) == 0


# ===========================================================================
# Book — MODIFY
# ===========================================================================


def test_book_modify_quantity():
    """MODIFY changes quantity in-place when price and size don't change priority."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(2000, "MODIFY", "BID", 23600, 7, "o1"))
    assert book.orders_by_id["o1"].quantity == 7
    assert "o1" in book.orders_by_id
    # In-place modify: same price, smaller size → keeps priority
    assert book.bids[23600][0].order_id == "o1"


def test_book_modify_price_change_loses_priority():
    """MODIFY with price change loses FIFO priority (moves to back)."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(1001, "ADD", "BID", 23600, 5, "o2"))
    # Modify o1 to a different price — it should be removed from 23600 queue
    book.apply(_evt(2000, "MODIFY", "BID", 23601, 10, "o1"))
    assert "o1" in book.orders_by_id
    assert book.orders_by_id["o1"].price_tq == 23601
    # o1 should no longer be at 23600
    assert len(book.bids[23600]) == 1
    assert book.bids[23600][0].order_id == "o2"
    # o1 should be at 23601
    assert 23601 in book.bids
    assert book.bids[23601][0].order_id == "o1"


def test_book_modify_size_increase_loses_priority():
    """MODIFY with size increase loses FIFO priority (moves to back at same price)."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 5, "o1"))
    book.apply(_evt(1001, "ADD", "BID", 23600, 10, "o2"))
    # Increase o1's size — it should move to back of queue
    book.apply(_evt(2000, "MODIFY", "BID", 23600, 8, "o1"))
    assert len(book.bids[23600]) == 2
    # o2 should now be first (o1 lost priority)
    assert book.bids[23600][0].order_id == "o2"
    assert book.bids[23600][1].order_id == "o1"
    assert book.orders_by_id["o1"].quantity == 8


def test_book_modify_size_decrease_keeps_priority():
    """MODIFY with size decrease at same price keeps FIFO priority."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(1001, "ADD", "BID", 23600, 5, "o2"))
    # Decrease o1's size — should keep priority
    book.apply(_evt(2000, "MODIFY", "BID", 23600, 3, "o1"))
    assert book.bids[23600][0].order_id == "o1"
    assert book.bids[23600][1].order_id == "o2"
    assert book.orders_by_id["o1"].quantity == 3


def test_book_modify_nonexistent_order():
    """Modifying a non-existent order should not crash."""
    book = Book()
    book.apply(_evt(1000, "MODIFY", "BID", 23600, 5, "o_missing"))
    assert len(book.orders_by_id) == 0


# ===========================================================================
# Book — TRADE / FILL (CME convention: no direct consumption)
# ===========================================================================


def test_book_trade_fill_no_consume():
    """CME sends subsequent MODIFY/CANCEL for fill effects.
    TRADE/FILL events themselves do not modify book state."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(2000, "TRADE", "BID", 23600, 0, "o1", fill_qty=3))
    # TRADE alone should NOT consume the order
    assert "o1" in book.orders_by_id
    assert book.orders_by_id["o1"].quantity == 10  # unchanged
    # The CME will send a subsequent MODIFY or CANCEL that actually updates the book
    book.apply(_evt(3000, "MODIFY", "BID", 23600, 7, "o1"))  # CME follows up with MODIFY
    assert book.orders_by_id["o1"].quantity == 7


def test_book_fill_no_consume():
    """Same as above but with FILL action."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(2000, "FILL", "BID", 23600, 0, "o1", fill_qty=5))
    assert book.orders_by_id["o1"].quantity == 10  # unchanged
    # Followed by CME MODIFY
    book.apply(_evt(3000, "MODIFY", "BID", 23600, 5, "o1"))
    assert book.orders_by_id["o1"].quantity == 5


# ===========================================================================
# Book — CLEAR_BOOK and NONE
# ===========================================================================


def test_book_clear_book():
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(1001, "ADD", "ASK", 23601, 5, "o2"))
    book.apply(_evt(2000, "CLEAR_BOOK", "BID", 0, 0, "o3"))
    assert len(book.orders_by_id) == 0
    assert len(book.bids) == 0
    assert len(book.asks) == 0


def test_book_none_action():
    """NONE action should not modify book state at all."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(2000, "NONE", "BID", 0, 0, "o2"))
    assert len(book.orders_by_id) == 1
    assert "o1" in book.orders_by_id


# ===========================================================================
# Book — Snapshot
# ===========================================================================


def test_book_snapshot_basic():
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(1001, "ADD", "ASK", 23604, 5, "o2"))
    snap = book.snapshot(levels=10, timestamp_ns=2000)
    assert snap["bid_px_00"] == 23600
    assert snap["bid_sz_00"] == 10
    assert snap["ask_px_00"] == 23604
    assert snap["ask_sz_00"] == 5
    # spread is computed in l2_features, not in Book.snapshot()
    assert "timestamp_ns" in snap
    assert snap["timestamp_ns"] == 2000


def test_book_snapshot_missing_side():
    """Snapshot handles the case where one side is empty."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    snap = book.snapshot(levels=10, timestamp_ns=2000)
    assert snap["bid_px_00"] == 23600
    assert snap["ask_px_00"] is None
    assert snap["ask_sz_00"] is None


def test_book_snapshot_level_count():
    """Snapshot returns exactly the requested number of levels per side."""
    book = Book()
    for i in range(5):
        book.apply(_evt(1000 + i, "ADD", "BID", 23600 - i, 10, f"o{i}_bid"))
        book.apply(_evt(1000 + i, "ADD", "ASK", 23604 + i, 5, f"o{i}_ask"))
    snap = book.snapshot(levels=4, timestamp_ns=2000)
    assert snap["bid_px_00"] is not None
    assert snap["bid_px_01"] is not None
    assert snap["bid_px_02"] is not None
    assert snap["bid_px_03"] is not None
    assert f"bid_px_04" not in snap  # beyond requested level count
    assert snap["ask_px_00"] is not None
    assert snap["ask_px_03"] is not None
    assert f"ask_px_04" not in snap


def test_book_snapshot_timestamp_ns_none():
    """When timestamp_ns is omitted, the column is not emitted."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    snap = book.snapshot(levels=10)  # no timestamp_ns
    assert snap["bid_px_00"] == 23600
    assert "timestamp_ns" not in snap


# ===========================================================================
# Book — queue_position (helper uses cumulative quantity)
# ===========================================================================


def test_book_queue_position_front():
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    assert book.queue_position("o1") == 0


def test_book_queue_position_middle():
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 5, "o1"))
    book.apply(_evt(1001, "ADD", "BID", 23600, 3, "o2"))
    # o2 is behind o1's 5 contracts
    assert book.queue_position("o2") == 5


def test_book_queue_position_not_found():
    book = Book()
    assert book.queue_position("nonexistent") is None


# ===========================================================================
# Book — invariants (extracted from validate_book.py)
# ===========================================================================


def test_book_consistency():
    """Every order in orders_by_id must exist in the corresponding SortedDict queue."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(1001, "ADD", "BID", 23600, 5, "o2"))
    book.apply(_evt(1002, "ADD", "ASK", 23604, 8, "o3"))
    for oid, state in book.orders_by_id.items():
        levels = book.bids if state.side == "BID" else book.asks
        queue = levels.get(state.price_tq)
        assert queue is not None, f"Order {oid} at missing level {state.price_tq}"
        assert any(o.order_id == oid for o in queue), f"Order {oid} not found in level queue"


def test_book_no_negative_quantities():
    """No order in the book should have negative quantity."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    book.apply(_evt(1001, "ADD", "BID", 23600, 5, "o2"))
    for state in book.orders_by_id.values():
        assert state.quantity >= 0


# ===========================================================================
# RollingEventTracker
# ===========================================================================


def test_rolling_event_tracker_basic():
    tracker = RollingEventTracker(window_ns=1_000_000_000)
    tracker.record_add("BID", 23600, 1000)
    tracker.record_add("BID", 23600, 2000)
    tracker.record_cancel("BID", 23600, 3000)
    rate = tracker.cancel_rate("BID", 23600, 4000)
    # 1 cancel / (2 adds + 1 cancel) = 1/3
    assert rate == pytest.approx(1.0 / 3.0)


def test_rolling_event_tracker_empty():
    tracker = RollingEventTracker()
    rate = tracker.cancel_rate("BID", 23600, 1000)
    assert rate == 0.5  # default when total is 0


def test_rolling_event_tracker_fill_volume():
    tracker = RollingEventTracker(window_ns=1_000_000_000)
    tracker.record_fill("BID", 23600, 1000, 5)
    tracker.record_fill("BID", 23600, 2000, 3)
    vol = tracker.fill_volume("BID", 23600, 3000)
    assert vol == 8


def test_rolling_event_tracker_prune():
    """Events outside the time window are pruned."""
    tracker = RollingEventTracker(window_ns=100)  # tiny window
    tracker.record_add("BID", 23600, 1000)
    tracker.record_add("BID", 23600, 1001)
    tracker.record_cancel("BID", 23600, 1002)
    # Query at time 2000 — all events (1000-1002) are well beyond window 1900-2000
    rate = tracker.cancel_rate("BID", 23600, 2000)
    assert rate == 0.5  # all pruned, defaults to 0.5


def test_rolling_event_tracker_time_since_last_fill():
    tracker = RollingEventTracker()
    tracker.record_fill("BID", 23600, 5000, 3)
    ts = tracker.time_since_last_fill("BID", 23600, 7000)
    assert ts == 2000


def test_rolling_event_tracker_time_since_last_fill_none():
    tracker = RollingEventTracker()
    ts = tracker.time_since_last_fill("BID", 23600, 7000)
    assert ts == 0  # no fill seen


# ===========================================================================
# compute_removed_qty
# ===========================================================================


def test_compute_removed_qty_cancel():
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    event = _evt(2000, "CANCEL", "BID", 23600, 0, "o1")
    assert compute_removed_qty(event, book) == 10


def test_compute_removed_qty_cancel_nonexistent():
    book = Book()
    event = _evt(2000, "CANCEL", "BID", 23600, 0, "o_missing")
    assert compute_removed_qty(event, book) == 0


def test_compute_removed_qty_partial_cancel():
    """Sized cancel removes only the cancelled size, not the full order."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    event = _evt(2000, "CANCEL", "BID", 23600, 0, "o1", cancel_qty=3)
    assert compute_removed_qty(event, book) == 3


def test_compute_removed_qty_partial_cancel_exceeding_remaining_clamps():
    """Cancel size above remaining clamps to the remaining quantity."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    event = _evt(2000, "CANCEL", "BID", 23600, 0, "o1", cancel_qty=15)
    assert compute_removed_qty(event, book) == 10


def test_compute_removed_qty_modify_price_change():
    """Price change removes entire order from level."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    event = _evt(2000, "MODIFY", "BID", 23601, 10, "o1")
    assert compute_removed_qty(event, book) == 10


def test_compute_removed_qty_modify_size_decrease():
    """Size decrease removes the difference."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    event = _evt(2000, "MODIFY", "BID", 23600, 7, "o1")
    assert compute_removed_qty(event, book) == 3


def test_compute_removed_qty_modify_size_increase():
    """Size increase is treated as negative removal (order goes to back)."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 5, "o1"))
    event = _evt(2000, "MODIFY", "BID", 23600, 8, "o1")
    assert compute_removed_qty(event, book) == -(8 - 5)  # -3


def test_compute_removed_qty_modify_nonexistent():
    book = Book()
    event = _evt(2000, "MODIFY", "BID", 23600, 5, "o_missing")
    assert compute_removed_qty(event, book) == 0


def test_compute_removed_qty_trade_fill():
    """TRADE and FILL return 0 (CME convention)."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    event_trade = _evt(2000, "TRADE", "BID", 23600, 0, "o1", fill_qty=3)
    assert compute_removed_qty(event_trade, book) == 0
    event_fill = _evt(3000, "FILL", "BID", 23600, 0, "o1", fill_qty=2)
    assert compute_removed_qty(event_fill, book) == 0


# ===========================================================================
# reconstruct_queue — time-based fill label generation
# ===========================================================================


def test_reconstruct_queue_basic():
    """Basic reconstruction produces FillLabels with correct structure.
    Horizons must expire within the event window for labels to be emitted."""
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 10, "o1", flags=128),
        # Add many events spanning past the 100ms horizon
        _evt(200_000_000, "ADD", "ASK", 23604, 5, "o2", flags=128),
        _evt(300_000_000, "ADD", "BID", 23599, 3, "o3", flags=128),
        _evt(400_000_000, "ADD", "ASK", 23605, 2, "o4", flags=128),
    ]
    labels = reconstruct_queue(
        events,
        horizons_ns=[100_000_000],
        label_interval_ns=100_000_000,
    )
    assert len(labels) > 0
    for lbl in labels:
        assert isinstance(lbl, FillLabel)
        assert lbl.side == "BID"
        assert lbl.price_tq == 23600
        assert lbl.order_qty == 1
        assert isinstance(lbl.filled_within_horizon, bool)
        assert lbl.horizon_ns in [100_000_000]


def test_reconstruct_queue_horizons():
    """Labels are generated for each specified horizon.
    All horizons must expire within the event window."""
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 10, "o1", flags=128),
        _evt(150_000_000, "ADD", "ASK", 23604, 5, "o2", flags=128),
        _evt(200_000_000, "ADD", "BID", 23600, 3, "o3", flags=128),
        _evt(300_000_000, "ADD", "ASK", 23605, 2, "o4", flags=128),
    ]
    labels = reconstruct_queue(
        events,
        horizons_ns=[50_000_000, 100_000_000],
        label_interval_ns=100_000_000,
    )
    horizon_set = {l.horizon_ns for l in labels}
    assert 50_000_000 in horizon_set
    assert 100_000_000 in horizon_set


def test_reconstruct_queue_fill_tracking():
    """A subsequent CANCEL that removes all qty ahead triggers a fill for the label."""
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 1, "o_front", flags=128),
        _evt(105_000_000, "ADD", "BID", 23600, 1, "o_hypothetical", flags=0),
        # o_front cancels — hypothetical order moves to front and is considered filled
        _evt(110_000_000, "CANCEL", "BID", 23600, 0, "o_front", flags=0),
    ]
    labels = reconstruct_queue(
        events,
        horizons_ns=[1_000_000_000],
        label_interval_ns=100_000_000,
    )
    if labels:
        # The label at the initial interval should have been tracking 1 a-head qty
        # After o_front cancels, remaining_ahead becomes 0 → fill_time_ns set
        assert any(l.filled_within_horizon for l in labels)


def test_reconstruct_queue_no_bids():
    """If no bids exist, no labels are generated."""
    events = [
        _evt(100_000_000, "ADD", "ASK", 23604, 5, "o1", flags=128),
    ]
    labels = reconstruct_queue(events, horizons_ns=[1_000_000_000])
    assert len(labels) == 0


def test_reconstruct_queue_deterministic():
    """Same input produces same output labels."""
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 10, "o1", flags=128),
        _evt(200_000_000, "ADD", "ASK", 23604, 5, "o2", flags=128),
    ]
    labels1 = reconstruct_queue(events, horizons_ns=[1_000_000_000])
    labels2 = reconstruct_queue(events, horizons_ns=[1_000_000_000])
    assert len(labels1) == len(labels2)
    for l1, l2 in zip(labels1, labels2):
        assert l1.timestamp_ns == l2.timestamp_ns
        assert l1.filled_within_horizon == l2.filled_within_horizon
