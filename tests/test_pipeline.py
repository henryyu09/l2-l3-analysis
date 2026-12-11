"""Tests for qsim.pipeline — MBO data loading and event normalization."""

from collections import Counter
from pathlib import Path

import pytest
import polars as pl

from qsim.pipeline import L3Event, load_day_mbo, stream_day_mbo
from qsim.l3_recon import Book


REAL_PARQUET = Path("data/GLBX-20260615-X8CTJLESUP/20260607.parquet")


# ---------------------------------------------------------------------------
# Real-data integration tests (skipped when file not present)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not REAL_PARQUET.exists(), reason="Real parquet not available")
def test_load_day_mbo_parquet_real():
    events = load_day_mbo(str(REAL_PARQUET), symbol="ESM6")
    assert len(events) > 0
    assert all(isinstance(e, L3Event) for e in events)
    assert all(isinstance(e.timestamp_ns, int) for e in events)
    assert all(isinstance(e.price_tq, int) for e in events)

    timestamps = [e.timestamp_ns for e in events]
    assert timestamps == sorted(timestamps)

    actions = Counter(e.action for e in events)
    expected_actions = {"ADD", "CANCEL", "MODIFY", "FILL", "TRADE", "CLEAR_BOOK"}
    assert expected_actions.issubset(set(actions.keys()))

    sides = Counter(e.side for e in events)
    assert {"BID", "ASK", "NONE"}.issubset(set(sides.keys()))

    assert events[0].action == "CLEAR_BOOK"
    assert events[0].side == "NONE"

    first_add = next(e for e in events if e.action == "ADD")
    assert first_add.side in {"BID", "ASK"}
    assert first_add.price_tq > 0


# ---------------------------------------------------------------------------
# CSV loading with synthetic data
# ---------------------------------------------------------------------------

def test_load_day_mbo_modify_zero_becomes_cancel(tmp_path):
    csv = tmp_path / "modify_zero.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000000000,A,B,5937.25,5,ord_1,0\n"
        "1000001000,M,B,5937.25,0,ord_1,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert len(events) == 2
    modify_event = events[1]
    assert modify_event.action == "CANCEL"
    assert modify_event.quantity == 0
    assert modify_event.cancel_qty == 0


def test_load_day_mbo_integer_price_nanodollars(tmp_path):
    csv = tmp_path / "nano.csv"
    # 5937.25 dollars = 5937250000000 nanodollars; tick_quarters = 5937.25 * 4 = 23749
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000000000,A,B,5937250000000,1,123,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert len(events) == 1
    assert events[0].price_tq == 23749
    assert events[0].action == "ADD"
    assert events[0].side == "BID"


def test_load_day_mbo_float_price_dollars(tmp_path):
    csv = tmp_path / "dollars.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000000000,A,A,5937.25,2,456,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert len(events) == 1
    assert events[0].price_tq == 23749
    assert events[0].action == "ADD"
    assert events[0].side == "ASK"


def test_load_day_mbo_action_normalization(tmp_path):
    """Databento single-character action codes normalize to full names."""
    csv = tmp_path / "actions.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000,A,B,5900.00,1,o1,0\n"   # ADD
        "2000,M,B,5900.00,2,o1,0\n"   # MODIFY
        "3000,C,B,5900.00,0,o1,0\n"   # CANCEL
        "4000,T,A,5900.25,3,o2,0\n"   # TRADE
        "5000,F,A,5900.25,1,o3,0\n"   # FILL
        "6000,R,B,0.00,0,o4,0\n"      # CLEAR_BOOK
        "7000,N,B,0.00,0,o5,0\n"      # NONE
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    expected = ["ADD", "CANCEL", "CANCEL", "TRADE", "FILL", "CLEAR_BOOK", "NONE"]
    # Note: MODIFY with size=2 (increase from 1) loses priority but remains MODIFY;
    # but the MODIFY at row 2 has size=2 while original had size=1 → increase.
    # Actually: row 1 is ADD(o1, size=1), row 2 is MODIFY(o1, size=2).
    # The MODIFY increases size so it becomes a re-ADD → action kept as MODIFY.
    # But row 3 CANCEL cancels it. Let me just check the actions we get back.
    actions = [e.action for e in events]
    # Row order: A(ADD), M(MODIFY), C(CANCEL), T(TRADE), F(FILL), R(CLEAR_BOOK), N(NONE)
    assert actions[0] == "ADD"
    assert actions[1] == "MODIFY"  # size increases → keeps as MODIFY but loses priority
    assert actions[2] == "CANCEL"
    assert actions[3] == "TRADE"
    assert actions[4] == "FILL"
    assert actions[5] == "CLEAR_BOOK"
    assert actions[6] == "NONE"


def test_load_day_mbo_side_normalization(tmp_path):
    """Databento single-character side codes normalize to full names."""
    csv = tmp_path / "sides.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000,A,B,5900.00,1,o1,0\n"
        "2000,A,A,5900.25,1,o2,0\n"
        "3000,A,N,0.00,0,o3,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[0].side == "BID"
    assert events[1].side == "ASK"
    assert events[2].side == "NONE"


def test_load_day_mbo_fill_qty_on_trade_and_fill(tmp_path):
    """TRADE and FILL events get fill_qty from the 'size' column."""
    csv = tmp_path / "fills.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000,T,B,5900.00,5,o1,0\n"   # TRADE, fill_qty = 5
        "2000,F,A,5900.25,3,o2,0\n"   # FILL, fill_qty = 3
        "3000,A,B,5900.00,10,o3,0\n"  # ADD, fill_qty = 0
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[0].action == "TRADE"
    assert events[0].fill_qty == 5
    assert events[1].action == "FILL"
    assert events[1].fill_qty == 3
    assert events[2].action == "ADD"
    assert events[2].fill_qty == 0


def test_load_day_mbo_cancel_none_quantity_zero(tmp_path):
    """CANCEL, CLEAR_BOOK, and NONE actions have quantity = 0."""
    csv = tmp_path / "zero_qty.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000,A,B,5900.00,10,o1,0\n"
        "2000,C,B,5900.00,0,o1,0\n"
        "3000,R,B,0.00,0,o4,0\n"
        "4000,N,B,0.00,0,o5,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    # ADD
    assert events[0].quantity == 10
    # CANCEL
    assert events[1].quantity == 0
    # CLEAR_BOOK
    assert events[2].quantity == 0
    # NONE
    assert events[3].quantity == 0


def test_load_day_mbo_cancel_size_carries_through(tmp_path):
    """A CANCEL size in the source is carried as cancel_qty."""
    csv = tmp_path / "cancel_size.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000,A,B,5900.00,10,o1,0\n"
        "2000,C,B,5900.00,3,o1,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[1].action == "CANCEL"
    assert events[1].cancel_qty == 3
    assert events[1].quantity == 0
    assert events[0].cancel_qty == 0


def test_load_day_mbo_cancel_size_zero_means_no_size_info(tmp_path):
    """A CANCEL with size 0 carries no cancel size (legacy full removal)."""
    csv = tmp_path / "cancel_zero.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000,A,B,5900.00,10,o1,0\n"
        "2000,C,B,5900.00,0,o1,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[1].action == "CANCEL"
    assert events[1].cancel_qty == 0


def test_load_day_mbo_explicit_cancel_qty_without_size_column(tmp_path):
    """An explicit cancel_qty column is honored without a size column."""
    csv = tmp_path / "cancel_qty_col.csv"
    csv.write_text(
        "timestamp_ns,action,side,price_tq,quantity,cancel_qty,order_id,flags\n"
        "1000,A,B,23600,10,0,o1,0\n"
        "2000,C,B,23600,0,3,o1,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[1].action == "CANCEL"
    assert events[1].cancel_qty == 3
    assert events[1].quantity == 0


def test_load_day_mbo_cancel_explicit_null_falls_back_to_size(tmp_path):
    """A null explicit cancel_qty falls back to a positive CANCEL size."""
    csv = tmp_path / "cancel_explicit_null.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags,cancel_qty\n"
        "1000,A,B,5900.00,10,o1,0,0\n"
        "2000,C,B,5900.00,3,o1,0,\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[1].action == "CANCEL"
    assert events[1].cancel_qty == 3
    book = Book()
    for event in events:
        book.apply(event)
    assert book.orders_by_id["o1"].quantity == 7


def test_load_day_mbo_cancel_explicit_zero_falls_back_to_size(tmp_path):
    """An explicit cancel_qty of 0 falls back to a positive CANCEL size."""
    csv = tmp_path / "cancel_explicit_zero.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags,cancel_qty\n"
        "1000,A,B,5900.00,10,o1,0,0\n"
        "2000,C,B,5900.00,3,o1,0,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[1].action == "CANCEL"
    assert events[1].cancel_qty == 3


def test_load_day_mbo_cancel_explicit_positive_wins_over_size(tmp_path):
    """A positive explicit cancel_qty wins over the CANCEL size."""
    csv = tmp_path / "cancel_explicit_wins.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags,cancel_qty\n"
        "1000,A,B,5900.00,10,o1,0,0\n"
        "2000,C,B,5900.00,5,o1,0,3\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[1].action == "CANCEL"
    assert events[1].cancel_qty == 3


@pytest.mark.parametrize(
    ("size", "cancel_qty", "expected"),
    [("3", "NaN", 3), ("NaN", "3.0", 3), ("NaN", "NaN", 0)],
    ids=["fallback-to-size", "prefer-explicit", "full-removal"],
)
def test_load_day_mbo_cancel_nan_candidates(tmp_path, size, cancel_qty, expected):
    csv = tmp_path / "cancel_nan.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags,cancel_qty\n"
        "1000,A,B,5900.00,10,o1,0,0\n"
        f"2000,C,B,5900.00,{size},o1,0,{cancel_qty}\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[1].action == "CANCEL"
    assert events[1].cancel_qty == expected
    book = Book()
    for event in events:
        book.apply(event)
    if expected:
        assert book.orders_by_id["o1"].quantity == 7
    else:
        assert "o1" not in book.orders_by_id


def test_load_day_mbo_modify_zero_ignores_explicit_cancel_qty(tmp_path):
    """A zero-size MODIFY rewritten to CANCEL gets cancel_qty 0."""
    csv = tmp_path / "modify_zero_explicit.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags,cancel_qty\n"
        "1000,A,B,5900.00,10,o1,0,0\n"
        "2000,M,B,5900.00,0,o1,0,3\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[1].action == "CANCEL"
    assert events[1].cancel_qty == 0
    book = Book()
    for event in events:
        book.apply(event)
    assert "o1" not in book.orders_by_id


def test_load_day_mbo_instrument_id_carried_through(tmp_path):
    """The instrument_id column survives parsing onto every event."""
    csv = tmp_path / "instrument.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags,instrument_id\n"
        "1000,A,B,5900.00,10,o1,0,4242\n"
        "2000,C,B,5900.00,3,o1,0,4242\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert [e.instrument_id for e in events] == [4242, 4242]


def test_load_day_mbo_instrument_id_absent_defaults_none(tmp_path):
    """Without an instrument_id column events default to None safely."""
    csv = tmp_path / "no_instrument.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000,A,B,5900.00,10,o1,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[0].instrument_id is None
    assert events[0].symbol == "ESM6"


def test_load_day_mbo_partial_cancel_reaches_book_end_to_end(tmp_path):
    """Parsed sized cancel applied to Book: 10 minus 3 leaves 7."""
    csv = tmp_path / "partial_cancel_e2e.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags,instrument_id\n"
        "1000,A,B,5900.00,10,o1,0,4242\n"
        "2000,C,B,5900.00,3,o1,0,4242\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    book = Book()
    for event in events:
        book.apply(event)
    assert "o1" in book.orders_by_id
    assert book.orders_by_id["o1"].quantity == 7
    assert book.orders_by_id["o1"].instrument_id == 4242


def test_load_day_mbo_timestamp_ordering(tmp_path):
    """Events are sorted by timestamp_ns, ties broken by row order."""
    csv = tmp_path / "ordering.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "3000,A,B,5900.00,1,o3,0\n"   # t=3000, row 0
        "1000,A,A,5900.25,1,o1,0\n"   # t=1000, row 1
        "2000,A,B,5900.00,1,o2,0\n"   # t=2000, row 2
        "1000,A,A,5900.25,1,o4,0\n"   # t=1000, row 3 (tie with row 1)
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    timestamps = [e.timestamp_ns for e in events]
    assert timestamps == [1000, 1000, 2000, 3000]
    # For the tie at t=1000, row index determines order: o1 before o4
    assert events[0].order_id == "o1"
    assert events[1].order_id == "o4"


def test_load_day_mbo_flags_default_zero(tmp_path):
    """When 'flags' column is missing, it defaults to 0."""
    csv = tmp_path / "no_flags.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id\n"
        "1000,A,B,5900.00,1,o1\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert len(events) == 1
    assert events[0].flags == 0


def test_load_day_mbo_flags_present(tmp_path):
    """When 'flags' column is present, it is parsed as int64."""
    csv = tmp_path / "with_flags.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000,A,B,5900.00,1,o1,128\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert events[0].flags == 128


def test_load_day_mbo_missing_columns_raises(tmp_path):
    """ValueError when required columns (ts_event or timestamp_ns) are missing."""
    csv = tmp_path / "bad.csv"
    csv.write_text("action,side,price,size,order_id\nA,B,5900.00,1,o1\n")
    with pytest.raises(ValueError, match="ts_event.*timestamp_ns"):
        load_day_mbo(str(csv))


def test_load_day_mbo_missing_price_raises(tmp_path):
    """ValueError when neither 'price' nor 'price_tq' column is present."""
    csv = tmp_path / "no_price.csv"
    csv.write_text(
        "ts_event,action,side,size,order_id,flags\n"
        "1000,A,B,1,o1,0\n"
    )
    with pytest.raises(ValueError, match="price.*price_tq"):
        load_day_mbo(str(csv))


# ---------------------------------------------------------------------------
# Streaming interface
# ---------------------------------------------------------------------------

def test_stream_day_mbo(tmp_path):
    """stream_day_mbo yields L3Event objects lazily."""
    csv = tmp_path / "stream_test.csv"
    csv.write_text(
        "ts_event,action,side,price,size,order_id,flags\n"
        "1000,A,B,5900.00,1,o1,0\n"
        "2000,A,A,5900.25,2,o2,0\n"
    )
    gen = stream_day_mbo(str(csv), symbol="ESM6")
    e1 = next(gen)
    assert isinstance(e1, L3Event)
    assert e1.timestamp_ns == 1000
    assert e1.action == "ADD"
    assert e1.side == "BID"
    e2 = next(gen)
    assert e2.timestamp_ns == 2000
    with pytest.raises(StopIteration):
        next(gen)


def test_stream_day_mbo_explicit_timestamp_ns_column(tmp_path):
    """Loading data that already has a timestamp_ns column works."""
    csv = tmp_path / "ts_ns.csv"
    csv.write_text(
        "timestamp_ns,action,side,price_tq,size,order_id,flags\n"
        "1000,A,B,23600,1,o1,0\n"
        "2000,C,B,0,0,o1,0\n"
    )
    events = load_day_mbo(str(csv), symbol="ESM6")
    assert len(events) == 2
    assert events[0].timestamp_ns == 1000


def test_load_day_mbo_parquet_preserves_price_tq(tmp_path):
    """Loading parquet with pre-computed price_tq column preserves values."""
    df = pl.DataFrame({
        "timestamp_ns": [1000, 2000],
        "action": ["A", "C"],
        "side": ["B", "B"],
        "price_tq": [23600, 0],
        "size": [1, 0],
        "order_id": ["o1", "o1"],
        "flags": [0, 0],
    })
    parquet_path = tmp_path / "test.parquet"
    df.write_parquet(parquet_path)
    events = load_day_mbo(str(parquet_path), symbol="ESM6")
    assert len(events) == 2
    assert events[0].price_tq == 23600
    assert events[0].action == "ADD"
    assert events[1].action == "CANCEL"
