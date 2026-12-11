"""Tests for adverse selection target correctness in the export pipeline.

These tests create synthetic MBO data, run it through _process_one_day()
(the same function that processes real market data), and verify that the
toxic_{T}ns columns are populated correctly.

The key insight: _process_one_day replays MBO events through the L3 book
and detects fills when trade volume reaches the hypothetical order
after ahead orders clear in FIFO order.
Adverse checks are scheduled at fill_time + each adverse horizon, and
fire when a subsequent event passes that timestamp.
"""

import shutil
import polars as pl
import numpy as np
import pytest
from pathlib import Path

from scripts.export_days import _process_one_day, DIR


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# We use a dummy date that won't collide with real data
TEST_DATE = "29990101"
DATA_DIR = DIR  # where _process_one_day looks for MBO parquet files
OUT_DIR = Path("data/one_day_val")


def _build_mbo_df(for_toxic: bool = True) -> pl.DataFrame:
    """Build a synthetic MBO DataFrame for adverse selection testing.

    The scenario (all timestamps in ns):
      t=1_000_000_000:  ADD ASK a1 at 1001tq qty=5, flags=128
                         → initializes next_label_time (no label: no bids yet)
      t=1_000_000_001:  ADD BID b1 at 1000tq qty=5, flags=128
                         → label created at best_bid=1000tq, ahead queue is b1 qty5
                           snapshot with both BID+ASK: valid feature row
      t=1_000_000_002:  ADD BID b2 at 1000tq qty=1 (behind b1)
      t=1_000_000_003:  ADD BID b3 at 999tq  qty=10 (second level)
      t=1_000_000_004:  ADD ASK a2 at 1001tq qty=3
      t=1_000_000_005:  ADD ASK a3 at 1002tq qty=10

      t=1_000_000_100:  CANCEL BID b1 (ahead): ahead queue empties, no fill yet
      t=1_000_000_101:  CANCEL BID b2 (behind): no effect on the label
      t=1_000_000_102:  TRADE ASK (sell aggressor) qty=1, then
                         FILL BID (passive) qty=1: fills the hypothetical order
                         mid_at_fill = (999 + 1001)/2 = 1000.0

      Then depending on for_toxic, manipulate the mid:
        TOXIC:   lower the ask so mid drops below 999.5
        NOT TOXIC: keep or raise the ask so mid stays flat or rises

      t=1_000_000_200:  CANCEL ASK a1
      t=1_000_000_201:  CANCEL ASK a2
      t=1_000_000_202:  ADD ASK  (toxic: a4 @998tq, not-toxic: a5 @1005tq) flags=128

      t=1_010_000_102:  ADD BID b5 at 999tq qty=5, flags=128
                         → adverse check fires! compare mid_now to mid_at_fill

      t=1_100_000_001:  ADD ASK a6 at 1006tq qty=5, flags=128
                         → 100ms fill horizon expires → emit FillLabel

    Prices are in float dollars ($250.0 = 1000 tick_quarters).
    """
    base_ts = 1_000_000_000

    rows = [
        # --- set up bids and asks ---
        {"ts_event": base_ts + 0, "side": "A", "price": 250.25, "order_id": "a1", "action": "A", "size": 5, "flags": 128},
        {"ts_event": base_ts + 1, "side": "B", "price": 250.0, "order_id": "b1", "action": "A", "size": 5, "flags": 128},
        {"ts_event": base_ts + 2, "side": "B", "price": 250.0, "order_id": "b2", "action": "A", "size": 1, "flags": 0},
        {"ts_event": base_ts + 3, "side": "B", "price": 249.75, "order_id": "b3", "action": "A", "size": 10, "flags": 0},
        {"ts_event": base_ts + 4, "side": "A", "price": 250.25, "order_id": "a2", "action": "A", "size": 3, "flags": 0},
        {"ts_event": base_ts + 5, "side": "A", "price": 250.5, "order_id": "a3", "action": "A", "size": 10, "flags": 0},

        # --- clear the ahead queue, then fill with a trade ---
        {"ts_event": base_ts + 100, "side": "B", "price": 250.0, "order_id": "b1", "action": "C", "size": 0, "flags": 0},
        # ^ ahead order b1 leaves. Hypothetical order is at front, not filled.
        {"ts_event": base_ts + 101, "side": "B", "price": 250.0, "order_id": "b2", "action": "C", "size": 0, "flags": 128},
        # ^ behind order b2 leaves. No effect on the label. flags=128: snapshot.
        {"ts_event": base_ts + 102, "side": "A", "price": 250.0, "order_id": "trade1", "action": "T", "size": 1, "flags": 0},
        {"ts_event": base_ts + 102, "side": "B", "price": 250.0, "order_id": "fill1", "action": "F", "size": 1, "flags": 0},
        # ^ TRADE carries the sell aggressor side. The passive FILL of 1 lot
        #   fills the hypothetical order at t=1_000_000_102.
        #   mid_at_fill = (999 + 1001) / 2 = 1000.0

        # --- manipulate mid after fill ---
        {"ts_event": base_ts + 200, "side": "A", "price": 250.25, "order_id": "a1", "action": "C", "size": 0, "flags": 0},
        {"ts_event": base_ts + 201, "side": "A", "price": 250.25, "order_id": "a2", "action": "C", "size": 0, "flags": 0},
    ]

    if for_toxic:
        # Lower the ask so mid drops below 999.5 → toxic
        rows.append({"ts_event": base_ts + 202, "side": "A", "price": 249.5,
                      "order_id": "a4_toxic", "action": "A", "size": 5, "flags": 128})
        # Now best_bid=999 (b3), best_ask=998 (a4): mid=998.5, drop of -1.5 tq
    else:
        # Raise the ask so mid rises → not toxic
        # Cancel old asks, remove a3 at 1002 too, then add ask way up
        rows.append({"ts_event": base_ts + 202, "side": "A", "price": 250.5, "order_id": "a3", "action": "C", "size": 0, "flags": 0})
        rows.append({"ts_event": base_ts + 203, "side": "A", "price": 251.25,
                      "order_id": "a5_safe", "action": "A", "size": 5, "flags": 128})
        # Now best_bid=999 (b3), best_ask=1005 (a5): mid=1002.0, rise of +2.0 tq

    # --- fire adverse check (fill at base_ts+102 + 10ms = base_ts+10_000_102) ---
    # We use 10_000_000ns adverse horizon so the check fires here
    rows.append({"ts_event": base_ts + 10_000_102, "side": "B", "price": 249.75,
                  "order_id": "b5", "action": "A", "size": 5, "flags": 128})
    # At this point: bid=999 (b3), ask=998 or 1005 → mid computed, check fires

    # --- fire fill horizon expiry (label at base_ts+1 + 100ms = base_ts+100_000_001) ---
    rows.append({"ts_event": base_ts + 100_000_001, "side": "A", "price": 251.5,
                  "order_id": "a6", "action": "A", "size": 5, "flags": 128})
    # 100ms horizon expires → emit FillLabel with filled=true

    return pl.DataFrame(rows)


def _run_test_day(mbo_df: pl.DataFrame, test_date: str = TEST_DATE) -> pl.DataFrame:
    """Write synthetic MBO to a temp parquet and run _process_one_day on it.

    Returns the output DataFrame.
    """
    # Write synthetic MBO data as a parquet file in the data directory
    out_path = DATA_DIR / f"{test_date}.parquet"
    mbo_df.write_parquet(str(out_path))

    try:
        # Run the pipeline with a short 10ms adverse horizon for testing
        # Using day_idx=99 to avoid clobbering real data
        _process_one_day(
            test_date,
            day_idx=99,
            adv_horizons=[10_000_000],
        )

        # Read the output
        result_path = OUT_DIR / "day_99.parquet"
        if not result_path.exists():
            raise FileNotFoundError(f"Output not found at {result_path}")
        return pl.read_parquet(str(result_path))
    finally:
        # Clean up the temp input
        if out_path.exists():
            out_path.unlink()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_adverse_check_created_on_fill():
    """Verify that when a fill occurs, toxic_{T}ns columns exist and have
    non-null values for the filled row."""
    df = _build_mbo_df(for_toxic=True)
    result = _run_test_day(df)

    # Should have at least one row (the labeled snapshot at t=1_000_000_001)
    assert len(result) > 0, "Expected at least one output row"

    # Should have the toxic column
    assert "toxic_10000000ns" in result.columns, (
        f"Missing toxic_10000000ns column. Got: {result.columns}"
    )

    # The bid row should be filled (we detected a fill). The
    # ask-side label row is unfilled and stays in the output.
    filled_col = "filled_100000000ns"
    assert filled_col in result.columns
    bid_rows = result.filter(pl.col("side") == "BID")
    filled_bid_rows = bid_rows.filter(pl.col(filled_col) == 1)
    assert len(filled_bid_rows) > 0, "Expected one filled bid row"

    # Toxic should be non-null for filled bid rows
    toxic_vals = filled_bid_rows["toxic_10000000ns"].to_numpy()
    assert not np.any(pd_isna(toxic_vals)), (
        "Toxic should not be null for filled rows"
    )
    # Should be either 0 or 1
    assert set(np.unique(toxic_vals[~np.isnan(toxic_vals)])).issubset({0, 1}), (
        f"Toxic values should be 0 or 1, got {np.unique(toxic_vals)}"
    )


def test_adverse_check_not_created_on_no_fill():
    """When no fill occurs, toxic_{T}ns should be null for all rows."""
    # Build MBO data with bids that never get cancelled (no fill)
    rows = [
        {"ts_event": 1_000_000_000, "side": "A", "price": 250.25, "order_id": "a1", "action": "A", "size": 5, "flags": 128},
        {"ts_event": 1_000_000_001, "side": "B", "price": 250.0, "order_id": "b1", "action": "A", "size": 5, "flags": 128},
        # No cancels — remaining_ahead stays > 0
        # Need events to trigger horizon expiry (label at t+100ms)
        {"ts_event": 1_100_000_001, "side": "A", "price": 250.5, "order_id": "a2", "action": "A", "size": 5, "flags": 128},
    ]
    df = pl.DataFrame(rows)
    result = _run_test_day(df, test_date="29990102")

    assert "toxic_10000000ns" in result.columns, "Missing toxic column"
    toxic_vals = result["toxic_10000000ns"].to_numpy()
    # All rows should have null toxic (no fill → no adverse check)
    assert np.all(pd_isna(toxic_vals)), (
        "Toxic should be null for rows without fill"
    )

    # Should NOT be filled (no fill detected)
    if "filled_100000000ns" in result.columns:
        assert result["filled_100000000ns"].to_numpy().sum() == 0, (
            "No fills should be detected"
        )


def test_toxic_label_logic():
    """When the mid drops >= 1 tick_quarter after fill, toxic = 1."""
    df = _build_mbo_df(for_toxic=True)
    result = _run_test_day(df)

    toxic_vals = result["toxic_10000000ns"].to_numpy()
    non_null = toxic_vals[~np.isnan(toxic_vals)]
    assert len(non_null) > 0, "Expected at least one non-null toxic value"
    assert np.all(non_null == 1), (
        f"All non-null toxic values should be 1 (mid dropped), got {np.unique(non_null)}"
    )


def test_toxic_not_on_favorable_move():
    """When the mid rises after fill, toxic = 0."""
    df = _build_mbo_df(for_toxic=False)
    result = _run_test_day(df)

    toxic_vals = result["toxic_10000000ns"].to_numpy()
    non_null = toxic_vals[~np.isnan(toxic_vals)]
    assert len(non_null) > 0, "Expected at least one non-null toxic value"
    assert np.all(non_null == 0), (
        f"All non-null toxic values should be 0 (mid rose), got {np.unique(non_null)}"
    )


def test_behind_cancel_does_not_fill_export_label():
    """Through _process_one_day, a behind order cancel never fills.

    The label spawns behind b1 qty5. Order b2 qty10 joins behind the
    hypothetical order and then cancels in full. That removal is larger
    than the whole ahead quantity. After the removal, passive FILL
    volume of exactly the original ahead quantity (5) lands before the
    100ms deadline and must still leave the label unfilled there. One
    more filled lot after that deadline fills it inside the 1s horizon.
    If the behind cancel had wrongly emptied the ahead queue, the first
    FILL would fill the label inside 100ms instead.
    """
    base_ts = 1_000_000_000
    rows = [
        {"ts_event": base_ts + 0, "side": "A", "price": 250.25, "order_id": "a1", "action": "A", "size": 5, "flags": 128},
        {"ts_event": base_ts + 1, "side": "B", "price": 250.0, "order_id": "b1", "action": "A", "size": 5, "flags": 128},
        {"ts_event": base_ts + 2, "side": "B", "price": 250.0, "order_id": "b2", "action": "A", "size": 10, "flags": 0},
        {"ts_event": base_ts + 3, "side": "B", "price": 250.0, "order_id": "b2", "action": "C", "size": 0, "flags": 128},
        {"ts_event": base_ts + 100_000_000, "side": "B", "price": 250.0, "order_id": "fill_exact", "action": "F", "size": 5, "flags": 0},
        {"ts_event": base_ts + 150_000_000, "side": "A", "price": 250.0, "order_id": "trade_next", "action": "T", "size": 1, "flags": 0},
        {"ts_event": base_ts + 150_000_000, "side": "B", "price": 250.0, "order_id": "fill_next", "action": "F", "size": 1, "flags": 0},
        {"ts_event": base_ts + 1_000_000_002, "side": "A", "price": 250.5, "order_id": "a2", "action": "A", "size": 5, "flags": 128},
    ]
    result = _run_test_day(pl.DataFrame(rows), test_date="29990103")
    bid_rows = result.filter(
        (pl.col("side") == "BID") & (pl.col("timestamp_ns") == base_ts + 1)
    )
    assert len(bid_rows) == 1
    assert bid_rows["filled_100000000ns"][0] == 0
    assert bid_rows["filled_1000000000ns"][0] == 1
    assert bid_rows["filled_5000000000ns"][0] == 1


def test_buy_aggressor_trade_and_ask_fill_do_not_fill_bid_label():
    """Feed shape through export: buy TRADE plus ASK FILL fills only the ask label.

    A buy aggressor TRADE at the ask price is followed by a passive ASK
    FILL. That execution rests against asks, so it must not fill the BID
    label. The ASK label ahead quantity is 1, so the FILL of 2 fills the
    ask label inside its 100ms horizon while the bid label stays unfilled.
    """
    base_ts = 1_000_000_000
    rows = [
        {"ts_event": base_ts + 0, "side": "A", "price": 250.25, "order_id": "a1", "action": "A", "size": 1, "flags": 0},
        {"ts_event": base_ts + 1, "side": "B", "price": 250.0, "order_id": "b1", "action": "A", "size": 1, "flags": 128},
        {"ts_event": base_ts + 100, "side": "B", "price": 250.25, "order_id": "agg_buy", "action": "T", "size": 2, "flags": 0},
        {"ts_event": base_ts + 101, "side": "A", "price": 250.25, "order_id": "a1", "action": "F", "size": 2, "flags": 0},
        {"ts_event": base_ts + 200_000_000, "side": "A", "price": 250.5, "order_id": "a2", "action": "A", "size": 5, "flags": 128},
    ]
    result = _run_test_day(pl.DataFrame(rows), test_date="29990104")
    ask_rows = result.filter(
        (pl.col("side") == "ASK") & (pl.col("timestamp_ns") == base_ts + 1)
    )
    bid_rows = result.filter(
        (pl.col("side") == "BID") & (pl.col("timestamp_ns") == base_ts + 1)
    )
    assert len(ask_rows) == 1
    assert len(bid_rows) == 1
    assert ask_rows["filled_100000000ns"][0] == 1
    assert bid_rows["filled_100000000ns"][0] == 0


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def pd_isna(arr: np.ndarray) -> np.ndarray:
    """Check for NA values (None or NaN). Polars uses None for nullable ints."""
    return np.array([v is None or (isinstance(v, float) and np.isnan(v)) for v in arr])
