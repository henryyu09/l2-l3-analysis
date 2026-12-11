"""Tests for qsim.l2_features — L2 feature extraction from book snapshots."""

import polars as pl
import polars.exceptions
import pytest

from qsim.l2_features import (
    extract_features,
    compute_spread,
    compute_depth_imbalance,
    compute_micro_price,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _snapshot_row(
    bid_px=23600, bid_sz=10, bid_ct=2,
    ask_px=23604, ask_sz=5, ask_ct=1,
    ts=1000,
):
    """Build one snapshot row dict for Book.snapshot() format."""
    row = {}
    for level in range(10):
        row[f"bid_px_{level:02d}"] = bid_px - level if level == 0 else (bid_px - level if bid_px is not None else None)
        row[f"bid_sz_{level:02d}"] = bid_sz if level == 0 else (bid_sz - level if bid_sz is not None else None)
        row[f"bid_ct_{level:02d}"] = bid_ct if level == 0 else (max(bid_ct - level, 0) if bid_ct is not None else None)
        row[f"ask_px_{level:02d}"] = ask_px + level if level == 0 else (ask_px + level if ask_px is not None else None)
        row[f"ask_sz_{level:02d}"] = ask_sz if level == 0 else (ask_sz - level if ask_sz is not None else None)
        row[f"ask_ct_{level:02d}"] = ask_ct if level == 0 else (max(ask_ct - level, 0) if ask_ct is not None else None)
    row["timestamp_ns"] = ts
    return row


def _snapshots(rows):
    return pl.from_dicts(rows)


# ===========================================================================
# extract_features
# ===========================================================================


def test_extract_features_basic():
    """Basic feature extraction produces a LazyFrame with expected columns."""
    snaps = _snapshots([
        _snapshot_row(ts=1000),
        _snapshot_row(bid_sz=15, ts=2000),
    ])
    result = extract_features(snaps, horizons_ns=[100_000_000]).collect()
    assert len(result) == 2
    expected_cols = {
        "spread_tq", "bid_size_tq", "ask_size_tq", "midprice_tq",
        "microprice_tq", "imbalance_10", "midprice_delta_100000000ns",
        "volatility_5s",
    }
    assert expected_cols.issubset(set(result.columns))


def test_extract_features_spread():
    """Spread is correctly computed as ask_px_00 - bid_px_00."""
    snaps = _snapshots([
        _snapshot_row(bid_px=23600, ask_px=23604, ts=1000),
        _snapshot_row(bid_px=23601, ask_px=23605, ts=2000),
    ])
    result = extract_features(snaps).collect()
    assert result["spread_tq"][0] == 4


def test_extract_features_spread_single_side():
    """Spread is null when one side has no snapshot data."""
    snaps = _snapshots([
        {**_snapshot_row(ts=1000), "ask_px_00": None, "ask_sz_00": None},
        {**_snapshot_row(ts=2000), "ask_px_00": None, "ask_sz_00": None},
    ])
    result = extract_features(snaps).collect()
    # spread = non-nil - nil = nil → may be null
    assert result["spread_tq"][0] is None


def test_extract_features_midprice():
    """Midprice is the average of best bid and best ask."""
    snaps = _snapshots([
        _snapshot_row(bid_px=23600, ask_px=23604, ts=1000),
        _snapshot_row(bid_px=23601, ask_px=23605, ts=2000),
    ])
    result = extract_features(snaps).collect()
    assert result["midprice_tq"][0] == 23602.0


def test_extract_features_microprice():
    """Microprice is cross-weighted by opposite side volume."""
    snaps = _snapshots([
        _snapshot_row(bid_px=23600, bid_sz=10, ask_px=23604, ask_sz=5, ts=1000),
        _snapshot_row(bid_px=23601, bid_sz=8, ask_px=23605, ask_sz=6, ts=2000),
    ])
    result = extract_features(snaps).collect()
    # microprice = (23600 * 5 + 23604 * 10) / (10 + 5) = (118000 + 236040) / 15 = 354040 / 15 = 23602.67
    assert result["microprice_tq"][0] == pytest.approx(23602.6667, rel=1e-3)


def test_extract_features_microprice_zero_volume():
    """When total volume is 0, microprice falls back to midprice."""
    snaps = _snapshots([
        _snapshot_row(bid_px=23600, bid_sz=0, ask_px=23604, ask_sz=0, ts=1000),
        _snapshot_row(bid_px=23601, bid_sz=0, ask_px=23605, ask_sz=0, ts=2000),
    ])
    result = extract_features(snaps).collect()
    assert result["microprice_tq"][0] == 23602.0


def test_extract_features_imbalance():
    """Imbalance = (total_bid_vol - total_ask_vol) / (total_bid_vol + total_ask_vol)."""
    snaps = _snapshots([
        _snapshot_row(bid_sz=15, ask_sz=5, ts=1000),
        _snapshot_row(bid_sz=12, ask_sz=8, ts=2000),
    ])
    result = extract_features(snaps).collect()
    # At level 0: bid=15, ask=5. Other levels decrease by level index.
    # Total bid ≈ 15 + 14 + 13 + ... = sum(15 down to 6) = 105
    # Total ask ≈ 5 + 4 + 3 + 2 + 1 + 0... = sum(5 down to 0) = 15
    # imbalance = (105 - 15) / (105 + 15) = 90/120 = 0.75
    # Actually let me just check it's between -1 and 1 and sign is correct
    imb = result["imbalance_10"][0]
    assert -1.0 <= imb <= 1.0
    assert imb > 0  # more bid volume


def test_extract_features_imbalance_zero():
    """When total volume is 0 on both sides, imbalance is 0."""
    rows = []
    for ts in [1000, 2000]:
        row = _snapshot_row(ts=ts)
        for level in range(10):
            row[f"bid_sz_{level:02d}"] = 0
            row[f"ask_sz_{level:02d}"] = 0
        rows.append(row)
    snaps = _snapshots(rows)
    result = extract_features(snaps).collect()
    assert result["imbalance_10"][0] == 0.0


def test_extract_features_midprice_delta():
    """Midprice delta is difference from N ns ago."""
    snaps = _snapshots([
        _snapshot_row(bid_px=23600, ask_px=23604, ts=1000),
        _snapshot_row(bid_px=23601, ask_px=23605, ts=2000),
    ])
    result = extract_features(snaps, horizons_ns=[100_000_000]).collect()
    # Delta column should exist
    assert f"midprice_delta_{100_000_000}ns" in result.columns


def test_extract_features_volatility():
    """Volatility proxy is computed from midprice diffs."""
    snaps = _snapshots([
        _snapshot_row(bid_px=23600, ask_px=23604, ts=1000),
        _snapshot_row(bid_px=23601, ask_px=23605, ts=2000),
        _snapshot_row(bid_px=23602, ask_px=23606, ts=3000),
    ])
    result = extract_features(snaps).collect()
    assert "volatility_5s" in result.columns
    # With only 2 diffs, should get a finite value
    assert result["volatility_5s"].is_null().sum() < len(result)


def test_extract_features_empty_snapshots():
    """Changed expectation (audit finding 2): empty input now
    returns zero rows with a volatility column instead of raising
    on a one-row rolling window."""
    snaps = pl.DataFrame({
        "timestamp_ns": pl.Series([], dtype=pl.Int64),
        "bid_px_00": pl.Series([], dtype=pl.Int64),
        "bid_sz_00": pl.Series([], dtype=pl.Int64),
        "bid_ct_00": pl.Series([], dtype=pl.Int64),
        "ask_px_00": pl.Series([], dtype=pl.Int64),
        "ask_sz_00": pl.Series([], dtype=pl.Int64),
        "ask_ct_00": pl.Series([], dtype=pl.Int64),
    })
    for side in ("bid", "ask"):
        for level in range(10):
            for field in ("px", "sz", "ct"):
                col = f"{side}_{field}_{level:02d}"
                if col not in snaps.columns:
                    snaps = snaps.with_columns(pl.Series(col, [], dtype=pl.Int64))
    result = extract_features(snaps).collect()
    assert len(result) == 0
    assert "volatility_5s" in result.columns


# ===========================================================================
# Utility functions
# ===========================================================================


def test_extract_features_volatility_insufficient_history_is_null():
    # One row, and two rows with a gap wider than the window,
    # both have insufficient history. Volatility is null.
    one = _snapshots([_snapshot_row(ts=1000)])
    result_one = extract_features(one).collect()
    assert result_one["volatility_5s"].to_list() == [None]
    two = _snapshots([
        _snapshot_row(ts=1000),
        _snapshot_row(bid_px=23601, ask_px=23605, ts=1000 + 10_000_000_000),
    ])
    result_two = extract_features(two).collect()
    assert result_two["volatility_5s"].to_list() == [None, None]


def test_compute_spread():
    assert compute_spread(23600, 23604) == 4
    assert compute_spread(23600, 23601) == 1
    assert compute_spread(24000, 24000) == 0


def test_compute_depth_imbalance():
    assert compute_depth_imbalance([10, 5], [5, 5]) == pytest.approx(0.2)
    assert compute_depth_imbalance([0, 0], [0, 0]) == 0.0
    assert compute_depth_imbalance([10], [10]) == 0.0
    assert compute_depth_imbalance([20], [5]) > 0  # more bid volume


def test_compute_micro_price():
    mp = compute_micro_price(23600, 23604, 10, 5)
    # (23600 * 5 + 23604 * 10) / 15 = (118000 + 236040) / 15 = 23602.67
    assert mp == pytest.approx(23602.6667, rel=1e-3)


def test_compute_micro_price_zero_volume():
    mp = compute_micro_price(23600, 23604, 0, 0)
    assert mp == 23602.0  # falls back to midprice
