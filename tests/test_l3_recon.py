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
    spawn_label,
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


def test_book_rejects_second_instrument_before_mutation():
    """One Book holds one instrument for its whole lifetime.

    The first instrumented event fixes the instrument. A later event
    with a different instrument raises before any book mutation.
    """
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1", instrument_id=118))
    assert book.instrument_id == 118
    with pytest.raises(ValueError) as excinfo:
        book.apply(_evt(1001, "ADD", "ASK", 23601, 5, "o2", instrument_id=119))
    message = str(excinfo.value)
    assert "118" in message
    assert "119" in message
    assert "o2" not in book.orders_by_id
    assert book.orders_by_id["o1"].quantity == 10
    assert list(book.orders_by_id) == ["o1"]
    assert len(book.asks) == 0
    assert book.instrument_id == 118


def test_book_clear_book_does_not_permit_new_instrument():
    """CLEAR_BOOK empties orders but keeps the book instrument fixed."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1", instrument_id=118))
    book.apply(_evt(1001, "CLEAR_BOOK", "NONE", 0, 0, "0", instrument_id=118))
    assert len(book.orders_by_id) == 0
    with pytest.raises(ValueError, match="119"):
        book.apply(_evt(1002, "ADD", "BID", 23600, 3, "o2", instrument_id=119))
    assert len(book.orders_by_id) == 0
    assert book.instrument_id == 118
    book.apply(_evt(1003, "ADD", "BID", 23600, 3, "o3", instrument_id=118))
    assert book.orders_by_id["o3"].quantity == 3


def test_book_none_instrument_events_keep_legacy_behavior():
    """Events with instrument_id None never fix or break the invariant."""
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 10, "o1"))
    assert book.instrument_id is None
    book.apply(_evt(1001, "ADD", "ASK", 23601, 5, "o2", instrument_id=118))
    assert book.instrument_id == 118
    book.apply(_evt(1002, "NONE", "NONE", 0, 0, "sys"))
    book.apply(_evt(1003, "CANCEL", "BID", 23600, 0, "o1", cancel_qty=10))
    assert "o1" not in book.orders_by_id
    book.apply(_evt(1004, "ADD", "BID", 23599, 2, "o3", instrument_id=118))
    assert book.orders_by_id["o3"].quantity == 2
    assert book.instrument_id == 118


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
    """Size increase at same price removes the full old quantity.

    The order loses priority and moves behind orders that were behind it,
    including any hypothetical order at this price. The removed quantity
    is the full resting quantity before the increase, not the delta.
    """
    book = Book()
    book.apply(_evt(1000, "ADD", "BID", 23600, 5, "o1"))
    event = _evt(2000, "MODIFY", "BID", 23600, 8, "o1")
    assert compute_removed_qty(event, book) == 5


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
    """Ahead cancel moves hypothetical to front. A passive fill then fills it.

    The fill time is the FILL time, not the earlier cancel time.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 1, "o_front", flags=128),
        _evt(105_000_000, "ADD", "BID", 23600, 1, "o_behind", flags=0),
        # o_front cancels: hypothetical order reaches the front, but no fill yet.
        _evt(110_000_000, "CANCEL", "BID", 23600, 0, "o_front", flags=0),
        # A passive FILL at the label price now reaches the hypothetical order.
        _evt(120_000_000, "FILL", "BID", 23600, 0, "resting1", fill_qty=1, flags=0),
        _evt(1_200_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(
        events,
        horizons_ns=[1_000_000_000],
        label_interval_ns=100_000_000,
    )
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert spawned
    assert all(l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == 120_000_000 for l in spawned)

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


# ===========================================================================
# FIFO hypothetical order tracking - synthetic scenarios
# ===========================================================================


def test_fifo_behind_cancel_and_shrink_never_fill_label():
    """Behind orders added after spawn sit behind the hypothetical order.

    Full cancels and shrinks of those behind orders never deplete the
    ahead queue. After those removals, passive FILL volume of exactly
    the original ahead quantity (2) still leaves the label unfilled.
    One more lot then fills it at that FILL time. If a behind removal
    had wrongly emptied the ahead queue, the first FILL would fill the
    label at its earlier time instead.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 2, "o1", flags=128),
        _evt(110_000_000, "ADD", "BID", 23600, 10, "o_behind", flags=0),
        _evt(120_000_000, "CANCEL", "BID", 23600, 0, "o_behind", flags=0),
        _evt(130_000_000, "ADD", "BID", 23600, 4, "o_behind2", flags=0),
        _evt(140_000_000, "MODIFY", "BID", 23600, 1, "o_behind2", flags=0),
        _evt(150_000_000, "ADD", "BID", 23600, 10, "o_late", flags=0),
        _evt(160_000_000, "CANCEL", "BID", 23600, 0, "o_late", cancel_qty=10, flags=0),
        _evt(170_000_000, "FILL", "BID", 23600, 0, "resting1", fill_qty=2, flags=0),
        _evt(180_000_000, "FILL", "BID", 23600, 0, "resting2", fill_qty=1, flags=0),
        _evt(210_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert len(spawned) == 1
    assert all(l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == 180_000_000 for l in spawned)


def test_fifo_ahead_cancel_without_trade_does_not_fill_label():
    """A full ahead cancel moves the hypothetical order to the front.

    Without a later trade at the label price, the label stays unfilled.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 1, "o1", flags=128),
        _evt(110_000_000, "ADD", "BID", 23600, 3, "o_behind", flags=0),
        _evt(120_000_000, "CANCEL", "BID", 23600, 0, "o1", flags=0),
        _evt(210_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert spawned
    assert all(not l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == -1 for l in spawned)


def test_fifo_ahead_partial_cancel_depletes_by_cancel_qty_only():
    """A sized ahead cancel of 3 on quantity 5 leaves 2 ahead from that order.

    A passive FILL of 7 then consumes the remaining ahead quantity exactly
    and does not fill the label. One more filled lot fills it at that time.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 5, "o1", flags=0),
        _evt(101_000_000, "ADD", "BID", 23600, 5, "o2", flags=128),
        _evt(110_000_000, "CANCEL", "BID", 23600, 0, "o1", cancel_qty=3, flags=0),
        _evt(120_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=7, flags=0),
        _evt(130_000_000, "FILL", "BID", 23600, 0, "resting2", fill_qty=1, flags=0),
        _evt(201_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 101_000_000]
    assert spawned
    assert all(l.total_queue_depth_ahead == 10 for l in spawned)
    assert all(l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == 130_000_000 for l in spawned)


def test_fifo_fill_consumes_ahead_then_fills_at_fill_time():
    """Passive FILL volume consumes ahead orders in FIFO order before the label.

    The first FILL of 3 consumes o1 in full and 1 lot of o2. The second
    FILL consumes the last lot of o2 and then fills the hypothetical
    order, so the fill time is the second FILL time.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 2, "o1", flags=0),
        _evt(101_000_000, "ADD", "BID", 23600, 2, "o2", flags=128),
        _evt(110_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=3, flags=0),
        _evt(120_000_000, "FILL", "BID", 23600, 0, "o2", fill_qty=2, flags=0),
        _evt(201_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 101_000_000]
    assert spawned
    assert all(l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == 120_000_000 for l in spawned)


def test_fifo_confirming_modify_after_fill_does_not_double_count():
    """A modify that confirms a fill syncs by absolute quantity.

    A FILL of 3 on quantity 5 leaves 2 ahead. The confirming modify to
    quantity 2 must not subtract the same 3 lots a second time. A later
    FILL of 2 then consumes the ahead remainder exactly, with no fill.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 5, "o1", flags=128),
        _evt(110_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=3, flags=0),
        _evt(120_000_000, "MODIFY", "BID", 23600, 2, "o1", flags=0),
        _evt(130_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=2, flags=0),
        _evt(210_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert spawned
    assert all(not l.filled_within_horizon for l in spawned)


def test_fifo_ahead_size_increase_moves_order_behind_hypothetical():
    """A same price size increase by an ahead order loses its priority.

    The order moves behind the hypothetical order in full. A FILL of 2
    then consumes only the other ahead order, and one more lot fills.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 2, "o1", flags=0),
        _evt(101_000_000, "ADD", "BID", 23600, 2, "o2", flags=128),
        _evt(110_000_000, "MODIFY", "BID", 23600, 5, "o1", flags=0),
        _evt(120_000_000, "FILL", "BID", 23600, 0, "o2", fill_qty=2, flags=0),
        _evt(130_000_000, "FILL", "BID", 23600, 0, "resting2", fill_qty=1, flags=0),
        _evt(201_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 101_000_000]
    assert spawned
    assert all(l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == 130_000_000 for l in spawned)


def test_fifo_behind_size_increase_has_no_effect_on_label():
    """A same price size increase by a behind order changes nothing.

    The ahead quantity stays at the spawned order quantity. A FILL of
    that quantity reaches the front without filling, and one more lot
    fills the hypothetical order.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 2, "o1", flags=128),
        _evt(110_000_000, "ADD", "BID", 23600, 2, "o_behind", flags=0),
        _evt(120_000_000, "MODIFY", "BID", 23600, 9, "o_behind", flags=0),
        _evt(130_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=2, flags=0),
        _evt(140_000_000, "FILL", "BID", 23600, 0, "resting2", fill_qty=1, flags=0),
        _evt(210_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert spawned
    assert all(l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == 140_000_000 for l in spawned)


def test_fifo_equal_size_ahead_orders_tracked_by_identity():
    """Two ahead orders of equal size are distinguished by order id.

    Cancelling o2 removes only o2. A later size increase on o1 then moves
    o1 behind the hypothetical order, so one filled lot fills the label.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 3, "o1", flags=0),
        _evt(101_000_000, "ADD", "BID", 23600, 3, "o2", flags=128),
        _evt(110_000_000, "CANCEL", "BID", 23600, 0, "o2", flags=0),
        _evt(120_000_000, "MODIFY", "BID", 23600, 5, "o1", flags=0),
        _evt(130_000_000, "FILL", "BID", 23600, 0, "resting2", fill_qty=1, flags=0),
        _evt(201_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 101_000_000]
    assert spawned
    assert all(l.total_queue_depth_ahead == 6 for l in spawned)
    assert all(l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == 130_000_000 for l in spawned)


def test_fifo_fill_at_exact_horizon_deadline_is_emitted():
    """A fill at spawn plus horizon is inside the horizon (inclusive)."""
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 1, "o1", flags=128),
        _evt(200_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=2, flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert spawned
    assert all(l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == 200_000_000 for l in spawned)


def test_fifo_fill_after_horizon_deadline_is_not_emitted():
    """Sparse events: the first event after the deadline must not count.

    The queue clears and the hypothetical order fills at 250M, which is
    after spawn plus the 100M horizon. No fill is emitted for that horizon
    even though the consuming event arrives in the expiry iteration.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 1, "o1", flags=128),
        _evt(250_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=2, flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert spawned
    assert all(not l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == -1 for l in spawned)


def test_fifo_fill_time_used_when_confirming_cancel_arrives_after_horizon():
    """The FILL fills the label. A confirming cancel after the deadline
    does not move the fill time and does not revoke the fill.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 2, "o1", flags=128),
        _evt(150_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=3, flags=0),
        _evt(250_000_000, "CANCEL", "BID", 23600, 0, "o1", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert spawned
    assert all(l.filled_within_horizon for l in spawned)
    assert all(l.time_to_fill_ns == 150_000_000 for l in spawned)


def test_fifo_confirming_cancel_after_fill_does_not_double_debit():
    """Auditor replay: ahead 5, FILL 2, confirming sized CANCEL 2, FILL 3.

    The confirming cancel must not debit the tracked remainder a second
    time. After FILL 3 the queue ahead is truly empty and the label sits
    unfilled at the front. Only the next lot fills it, at that time.
    """
    book = Book()
    book.apply(_evt(100_000_000, "ADD", "BID", 23600, 5, "o1", flags=128))
    label = spawn_label(book, 100_000_000, side="BID", order_qty=1)
    assert label is not None
    assert label.remaining_ahead == 5

    fill2 = _evt(110_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=2)
    assert label.on_event(fill2, book) is False
    assert label.remaining_ahead == 3
    book.apply(fill2)

    confirming = _evt(120_000_000, "CANCEL", "BID", 23600, 0, "o1", cancel_qty=2)
    assert label.on_event(confirming, book) is False
    assert label.remaining_ahead == 3
    book.apply(confirming)
    assert book.orders_by_id["o1"].quantity == 3

    fill3 = _evt(130_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=3)
    assert label.on_event(fill3, book) is False
    assert label.remaining_ahead == 0
    assert label.fill_time_ns == -1
    book.apply(fill3)

    fill1 = _evt(140_000_000, "FILL", "BID", 23600, 0, "resting2", fill_qty=1)
    assert label.on_event(fill1, book) is True
    assert label.fill_time_ns == 140_000_000


def test_fifo_confirming_modify_after_fill_cannot_restore_consumed_lots():
    """A same-price MODIFY sync is capped at the tracked remainder.

    A FILL of 2 on quantity 5 leaves 3 tracked ahead while the book
    still shows 5. A confirming MODIFY to 4 must not restore the 2
    consumed lots to the tracked queue. FILL 3 then leaves the label
    unfilled at the front, and one more lot fills it.
    """
    book = Book()
    book.apply(_evt(100_000_000, "ADD", "BID", 23600, 5, "o1", flags=128))
    label = spawn_label(book, 100_000_000, side="BID", order_qty=1)
    assert label is not None

    fill2 = _evt(110_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=2)
    assert label.on_event(fill2, book) is False
    assert label.remaining_ahead == 3
    book.apply(fill2)

    modify4 = _evt(120_000_000, "MODIFY", "BID", 23600, 4, "o1")
    assert label.on_event(modify4, book) is False
    assert label.remaining_ahead == 3
    book.apply(modify4)

    fill3 = _evt(130_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=3)
    assert label.on_event(fill3, book) is False
    assert label.fill_time_ns == -1
    book.apply(fill3)

    fill1 = _evt(140_000_000, "FILL", "BID", 23600, 0, "resting2", fill_qty=1)
    assert label.on_event(fill1, book) is True
    assert label.fill_time_ns == 140_000_000


def test_trade_aggressor_does_not_consume_and_fill_fills_passive_at_fill_time():
    """Feed shape: TRADE carries the aggressor side, FILL the passive side.

    A buy TRADE at the label price must not consume a BID label queue.
    The following ASK FILL fills the ASK label at the FILL time, not at
    the TRADE time, and leaves the BID label untouched. Both labels sit
    at the same price here only to isolate side handling from price.
    """
    book = Book()
    book.apply(_evt(100_000_000, "ADD", "BID", 23600, 1, "b1", flags=128))
    book.apply(_evt(100_000_000, "ADD", "ASK", 23600, 1, "a1", flags=0))
    bid_label = spawn_label(book, 100_000_000, side="BID", order_qty=1)
    ask_label = spawn_label(book, 100_000_000, side="ASK", order_qty=1)
    assert bid_label is not None and ask_label is not None

    trade = _evt(110_000_000, "TRADE", "BID", 23600, 0, "agg1", fill_qty=2)
    assert bid_label.on_event(trade, book) is False
    assert ask_label.on_event(trade, book) is False
    assert bid_label.remaining_ahead == 1
    assert ask_label.remaining_ahead == 1
    assert bid_label.fill_time_ns == -1
    assert ask_label.fill_time_ns == -1
    book.apply(trade)

    ask_fill = _evt(120_000_000, "FILL", "ASK", 23600, 0, "a1", fill_qty=2)
    assert bid_label.on_event(ask_fill, book) is False
    assert bid_label.remaining_ahead == 1
    assert bid_label.fill_time_ns == -1
    assert ask_label.on_event(ask_fill, book) is True
    assert ask_label.fill_time_ns == 120_000_000
    book.apply(ask_fill)

    bid_fill = _evt(130_000_000, "FILL", "BID", 23600, 0, "b1", fill_qty=2)
    assert bid_label.on_event(bid_fill, book) is True
    assert bid_label.fill_time_ns == 130_000_000


def test_reconstruct_queue_one_tracker_per_origin_sparse_fill_exact_counts():
    """One tracker per origin emits exactly one row per horizon.

    The fill lands 2s after spawn, between the 1s and 5s deadlines.
    The origin at 100M must yield exactly 3 rows: 100ms false, 1s false,
    and 5s true with the fill time recorded.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 1, "o1", flags=128),
        _evt(2_100_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=2, flags=0),
        _evt(6_100_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(
        events,
        horizons_ns=[100_000_000, 1_000_000_000, 5_000_000_000],
        label_interval_ns=100_000_000,
    )
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert len(spawned) == 3
    by_horizon = {l.horizon_ns: l for l in spawned}
    assert by_horizon[100_000_000].filled_within_horizon is False
    assert by_horizon[100_000_000].time_to_fill_ns == -1
    assert by_horizon[1_000_000_000].filled_within_horizon is False
    assert by_horizon[1_000_000_000].time_to_fill_ns == -1
    assert by_horizon[5_000_000_000].filled_within_horizon is True
    assert by_horizon[5_000_000_000].time_to_fill_ns == 2_100_000_000


def test_fifo_clear_book_invalidates_label():
    """CLEAR_BOOK removes every resting order, so the label is invalidated.

    After a clear and a rebuild at the same price, even with reused
    order ids, FILL volume must not fill the invalidated label.
    """
    book = Book()
    book.apply(_evt(100_000_000, "ADD", "BID", 23600, 2, "o1", flags=128))
    label = spawn_label(book, 100_000_000, side="BID", order_qty=1)
    assert label is not None
    assert label.remaining_ahead == 2

    clear = _evt(110_000_000, "CLEAR_BOOK", "NONE", 0, 0, "0")
    assert label.on_event(clear, book) is False
    assert label.invalidated is True
    assert label.ahead_orders == {}
    book.apply(clear)

    book.apply(_evt(120_000_000, "ADD", "BID", 23600, 5, "o1", flags=0))
    book.apply(_evt(121_000_000, "ADD", "BID", 23600, 5, "o2", flags=0))
    fill = _evt(130_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=99)
    assert label.on_event(fill, book) is False
    assert label.fill_time_ns == -1


def test_reconstruct_pair_fill_at_deadline_seen_before_expiry():
    """A TRADE and its passive FILL share a timestamp at the deadline.

    Expiry must wait for the FILL row in the same timestamp. The label
    then fills at the deadline and emits filled inside the horizon.
    """
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 1, "o1", flags=128),
        _evt(200_000_000, "TRADE", "ASK", 23600, 0, "agg1", fill_qty=2, flags=0),
        _evt(200_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=2, flags=0),
        _evt(300_000_000, "ADD", "ASK", 23604, 5, "o_ask", flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert len(spawned) == 1
    assert spawned[0].filled_within_horizon is True
    assert spawned[0].time_to_fill_ns == 200_000_000


def test_reconstruct_queue_exact_deadline_multi_fill_at_eof():
    # One lot ahead. TRADE then FILL then FILL share the exact
    # deadline timestamp, which is also the final timestamp.
    # Only the second FILL completes the label. Filled is True.
    events = [
        _evt(100_000_000, "ADD", "BID", 23600, 1, "o1", flags=128),
        _evt(200_000_000, "TRADE", "ASK", 23600, 0, "agg1", fill_qty=2, flags=0),
        _evt(200_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=1, flags=0),
        _evt(200_000_000, "FILL", "BID", 23600, 0, "o1", fill_qty=1, flags=0),
    ]
    labels = reconstruct_queue(events, horizons_ns=[100_000_000], label_interval_ns=100_000_000)
    spawned = [l for l in labels if l.timestamp_ns == 100_000_000]
    assert len(spawned) == 1
    assert spawned[0].filled_within_horizon is True
    assert spawned[0].time_to_fill_ns == 200_000_000


def test_reconstruct_opening_auction_debits_ahead_and_excludes_overlapping_horizons(caplog):
    bid = _evt(100, "ADD", "BID", 23604, 2, "b1", flags=128)
    ask = _evt(100, "ADD", "ASK", 23596, 1, "a1")
    auction = [
        _evt(120, "TRADE", "NONE", 23600, 0, "0", fill_qty=3),
        _evt(120, "FILL", "NONE", 23600, 0, "b1", fill_qty=1),
        _evt(120, "FILL", "NONE", 23600, 0, "a1", fill_qty=1),
        _evt(120, "FILL", "NONE", 23600, 0, "b1", fill_qty=1),
        _evt(120, "FILL", "NONE", 23600, 0, "unmatched", fill_qty=2),
    ]
    book = Book()
    book.apply(bid)
    book.apply(ask)
    bid_label = spawn_label(book, 100, side="BID")
    ask_label = spawn_label(book, 100, side="ASK")
    for event, expected in zip(auction, [(2, 1), (1, 1), (1, 0), (0, 0), (0, 0)]):
        for label in (bid_label, ask_label):
            assert not label.on_event(event, book)
            assert label.hypothetical_remaining_qty == 1
        assert (bid_label.remaining_ahead, ask_label.remaining_ahead) == expected
        book.apply(event)

    later = _evt(140, "FILL", "BID", 23604, 0, "b1", fill_qty=3)
    labels = reconstruct_queue([bid, ask, *auction, later], horizons_ns=[10, 20, 30])
    assert [(label.horizon_ns, label.filled_within_horizon) for label in labels] == [(10, False)]
    assert "Excluded 1 label origin" in caplog.text


def test_reconstruct_clear_book_emits_remaining_horizons_once():
    bid = _evt(100, "ADD", "BID", 23600, 1, "b1", flags=128)
    expire = _evt(110, "NONE", "NONE", 0, 0, "0")
    fill = _evt(120, "FILL", "BID", 23600, 0, "b1", fill_qty=2)
    clear = _evt(130, "CLEAR_BOOK", "NONE", 0, 0, "0")
    horizons = [10, 50, 100]
    live = reconstruct_queue([bid, expire], horizons_ns=horizons)
    assert [label.horizon_ns for label in live] == [10]
    assert len(reconstruct_queue([bid, clear], horizons_ns=[100])) == 1
    for before_clear, expected in [([expire], -1), ([expire, fill], 120)]:
        labels = reconstruct_queue([bid, *before_clear, clear], horizons_ns=horizons)
        assert [(label.horizon_ns, label.time_to_fill_ns) for label in labels] == [
            (10, -1), (50, expected), (100, expected),
        ]
