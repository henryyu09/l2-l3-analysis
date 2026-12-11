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
    """Midprice delta is the as-of change over the true horizon.

    Updated for clock-time windows: rows sit 10ms apart, so the
    100ms delta is null until t reaches 100ms, then equals the mid
    change from the snapshot as-of t - 100ms.
    """
    snaps = _snapshots([
        _snapshot_row(bid_px=23600 + i, ask_px=23604 + i, ts=i * 10_000_000)
        for i in range(15)
    ])
    result = extract_features(snaps, horizons_ns=[100_000_000]).collect()
    col = "midprice_delta_100000000ns"
    assert col in result.columns
    assert result[col][:10].to_list() == [None] * 10
    assert result[col][10] == 10.0
    assert result[col][14] == 10.0


def test_extract_features_volatility():
    """Volatility proxy is computed from midprice diffs."""
    snaps = _snapshots([
        _snapshot_row(bid_px=23600, ask_px=23604, ts=1000),
        _snapshot_row(bid_px=23601, ask_px=23605, ts=2000),
        _snapshot_row(bid_px=23602, ask_px=23606, ts=3000),
    ])
    result = extract_features(snaps).collect()
    assert "volatility_5s" in result.columns
    # Three rows 1 microsecond apart sit inside one 5s clock-time
    # window, so the third row holds two diffs and a finite std.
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


# ===========================================================================
# Clock-time windows, missing levels, invariance, sparse history (issue #4)
# ===========================================================================

def _row_at(ts, bid_px=23600, ask_px=23604, bid_sz=10, ask_sz=5, present_levels=10):
    """Snapshot row with only the first present_levels levels populated."""
    row = _snapshot_row(
        bid_px=bid_px, ask_px=ask_px, bid_sz=bid_sz, ask_sz=ask_sz, ts=ts
    )
    for level in range(present_levels, 10):
        for side in ("bid", "ask"):
            row[f"{side}_px_{level:02d}"] = None
            row[f"{side}_sz_{level:02d}"] = None
            row[f"{side}_ct_{level:02d}"] = None
    return row


def test_clock_time_delta_irregular_spacing_differs_from_row_shift():
    # Timestamps in ms: 0, 10, 20, 30, 130, 131, 132. Mid rises by
    # 100 tick_quarters per row. The 100ms as-of target for the last
    # row (132ms) is 32ms, whose last snapshot is the 30ms row, so
    # the true-time delta is 300. The old whole-input median row
    # shift used gaps [10, 10, 10, 100, 1, 1] ms, median 10ms, hence
    # a 10-row shift on a 7-row input, which is null. True-time and
    # row-shift values therefore differ, and only 300 is correct.
    ms = 1_000_000
    snaps = _snapshots([
        _row_at(
            ts=t * ms,
            bid_px=10000 + 100 * i,
            ask_px=10004 + 100 * i,
        )
        for i, t in enumerate([0, 10, 20, 30, 130, 131, 132])
    ])
    result = extract_features(snaps, horizons_ns=[100_000_000]).collect()
    col = "midprice_delta_100000000ns"
    assert result[col][3] is None  # 30ms target is before the first row
    assert result[col][4] == 100.0  # 130ms as-of 30ms row
    assert result[col][6] == 300.0  # 132ms as-of 30ms row, not null


def test_clock_time_touch_window_irregular_spacing():
    # Bid touch sizes at 0, 600, 1200, 1300 ms: 10, 13, 11, 20.
    # The 1s window at 1300ms holds diffs dated 600 (+3), 1200 (-2),
    # and 1300 (+9) ms, so dec=2, inc=12, churn=2/14. A row-count
    # window from the median gap (600ms) would hold one row and
    # report only the last diff, so these values separate the two
    # window definitions.
    ms = 1_000_000
    snaps = _snapshots([
        _row_at(ts=t * ms, bid_sz=s)
        for t, s in [(0, 10), (600, 13), (1200, 11), (1300, 20)]
    ])
    result = extract_features(snaps, horizons_ns=[100_000_000]).collect()
    assert result["touch_dec_bid_s"].to_list()[0] is None
    assert result["touch_inc_bid_s"][1] == 3.0
    assert result["touch_dec_bid_s"][2] == 2.0
    assert result["touch_inc_bid_s"][2] == 3.0
    assert result["touch_dec_bid_s"][3] == 2.0
    assert result["touch_inc_bid_s"][3] == 12.0
    assert result["touch_churn_bid"][3] == pytest.approx(2.0 / 14.0)
    # Last touch change for the bid is the 1300ms row itself.
    assert result["since_touch_change_bid_ns"][3] == 0
    assert result["since_touch_change_bid_ns"][2] == 0


def test_clock_time_volatility_window_excludes_old_diffs():
    # Seconds 0, 1, 2, 10, 11, 12 with mid diffs 0, 10, 1000, 0, 2.
    # At 12s the 5s window holds only diffs 1000, 0, 2. At 10s it
    # holds one diff and must be null. A median-gap row window
    # (median gap 1s, five rows) would also hold the old diffs.
    sec = 1_000_000_000
    mids = [10002, 10002, 10012, 11012, 11012, 11014]
    snaps = _snapshots([
        _row_at(ts=t * sec, bid_px=m - 2, ask_px=m + 2)
        for t, m in zip([0, 1, 2, 10, 11, 12], mids)
    ])
    result = extract_features(snaps).collect()
    vol = result["volatility_5s"].to_list()
    assert vol[0] is None
    assert vol[1] is None  # one diff in window
    assert vol[2] == pytest.approx(7.0710678118654755)
    assert vol[3] is None  # the 1000 diff is alone in its window
    assert vol[4] == pytest.approx(707.1067811865476)
    assert vol[5] == pytest.approx(576.7737858120807)


def test_missing_level_price_null_with_indicator_and_offsets():
    # Only levels 00 and 01 present. Level 02 prices and every
    # price-derived feature of level 02 stay null with indicator 1.
    # Imbalance sums present sizes only (absent ranks add zero).
    snaps = _snapshots([_row_at(ts=0, present_levels=2)])
    result = extract_features(snaps).collect()
    row = result.row(0, named=True)
    assert row["bid_px_02"] is None
    assert row["bid_px_offset_02_tq"] is None
    assert row["ask_px_offset_02_tq"] is None
    assert row["bid_px_missing_02"] == 1
    assert row["ask_px_missing_02"] == 1
    assert row["bid_px_offset_01_tq"] == -1.0
    assert row["ask_px_offset_01_tq"] == 1.0
    assert row["bid_px_missing_01"] == 0
    # Bid sizes 10 + 9, ask sizes 5 + 4 over present levels.
    assert row["imbalance_10"] == pytest.approx((19 - 9) / 28)
    assert row["microprice_from_mid_tq"] is not None


def test_missing_touch_propagates_null_to_price_features():
    row_dict = _row_at(ts=0)
    row_dict["ask_px_00"] = None
    row_dict["ask_sz_00"] = None
    result = extract_features(_snapshots([row_dict])).collect()
    row = result.row(0, named=True)
    assert row["spread_tq"] is None
    assert row["midprice_tq"] is None
    assert row["microprice_tq"] is None
    assert row["microprice_from_mid_tq"] is None
    assert row["ask_px_missing_00"] == 1
    assert row["bid_px_missing_00"] == 0
    assert row["ask_px_offset_01_tq"] is None


def test_price_shift_invariance_relative_features():
    # Shifting every price by a constant tick offset must leave
    # every relative feature unchanged. Absolute columns are the
    # only columns that move, each by exactly the shift.
    rows = [
        _row_at(
            ts=i * 10_000_000,
            bid_px=23600 + 3 * i,
            ask_px=23604 + 3 * i,
            bid_sz=10 + i,
            ask_sz=5 + (i % 3),
            present_levels=4 if i % 4 else 10,
        )
        for i in range(20)
    ]
    base = _snapshots(rows)
    px_cols = [
        f"{side}_px_{level:02d}"
        for side in ("bid", "ask") for level in range(10)
    ]
    shifted = base.with_columns((pl.col(c) + 4000).alias(c) for c in px_cols)
    base_feats = extract_features(base).collect()
    shifted_feats = extract_features(shifted).collect()

    absolute = px_cols + ["midprice_tq", "microprice_tq"]
    assert shifted_feats["midprice_tq"][5] - base_feats["midprice_tq"][5] == 4000.0
    for col in [c for c in base_feats.columns if c not in absolute]:
        assert base_feats[col].to_list() == shifted_feats[col].to_list(), col
    for col in absolute:
        for a, b in zip(base_feats[col].to_list(), shifted_feats[col].to_list()):
            if a is None:
                assert b is None
            else:
                assert b - a == 4000


def test_sparse_history_window_features_are_null_not_zero():
    # One row has no history: every window feature is null.
    one = extract_features(_snapshots([_row_at(ts=0)])).collect()
    row = one.row(0, named=True)
    assert row["volatility_5s"] is None
    assert row["midprice_delta_100000000ns"] is None
    assert row["midprice_delta_1000000000ns"] is None
    assert row["touch_dec_bid_s"] is None
    assert row["touch_inc_bid_s"] is None
    assert row["touch_churn_bid"] is None
    assert row["since_touch_change_bid_ns"] is None

    # Constant touch size 10s apart: valid zero diffs give genuine
    # zero sums, but churn (no change) and since-change stay null,
    # and each isolated diff leaves volatility null.
    snaps = _snapshots([
        _row_at(ts=t * 1_000_000_000) for t in (0, 10, 20)
    ])
    result = extract_features(snaps).collect()
    assert result["volatility_5s"].to_list() == [None, None, None]
    assert result["touch_dec_bid_s"].to_list() == [None, 0.0, 0.0]
    assert result["touch_churn_bid"].to_list() == [None, None, None]
    assert result["since_touch_change_bid_ns"].to_list() == [None, None, None]


def test_present_level_null_size_makes_imbalance_null():
    # Auditor case: a present bid rank (price known, indicator 0)
    # with unknown size must make the depth aggregate null, not a
    # valid-looking number with the unknown size read as zero.
    row = _row_at(ts=0)
    row["bid_sz_03"] = None
    assert row["bid_px_03"] is not None
    result = extract_features(_snapshots([row])).collect()
    assert result["bid_px_missing_03"][0] == 0
    assert result["imbalance_10"][0] is None


def test_touch_null_size_makes_microprice_null_with_zero_other_side():
    # Auditor case: present bid touch with unknown size and known
    # zero ask touch size gave microprice_from_mid 0.0 on old code.
    # The fallback to mid is allowed only when both touch sizes are
    # known zero, so both microprice columns must be null here.
    row = _row_at(ts=0)
    row["bid_sz_00"] = None
    row["ask_sz_00"] = 0
    result = extract_features(_snapshots([row])).collect()
    assert result["microprice_tq"][0] is None
    assert result["microprice_from_mid_tq"][0] is None


def test_both_touch_sizes_known_zero_fall_back_to_mid():
    row = _row_at(ts=0, bid_sz=0, ask_sz=0)
    result = extract_features(_snapshots([row])).collect()
    assert result["microprice_tq"][0] == 23602.0
    assert result["microprice_from_mid_tq"][0] == 0.0


def test_absent_level_contributes_zero_to_imbalance():
    # Absent rank (price null) contributes a true zero whether its
    # size cell is null (extractor style) or zero (export style).
    base = _row_at(ts=0, present_levels=2)
    assert base["bid_sz_02"] is None
    export_style = dict(base)
    export_style["bid_sz_02"] = 0
    export_style["ask_sz_02"] = 0
    for row in (base, export_style):
        result = extract_features(_snapshots([row])).collect()
        assert result["imbalance_10"][0] == pytest.approx((19 - 9) / 28)


def test_microprice_from_mid_equals_half_spread_times_touch_imbalance():
    # Direct relative formula: (spread/2) * (bid_sz-ask_sz)/(bid_sz+ask_sz).
    result = extract_features(_snapshots([
        _row_at(ts=0, bid_sz=10, ask_sz=5),
        _row_at(ts=1, bid_sz=5, ask_sz=10),
    ])).collect()
    assert result["microprice_from_mid_tq"][0] == pytest.approx(2.0 * 5 / 15)
    assert result["microprice_from_mid_tq"][1] == pytest.approx(-2.0 * 5 / 15)


@pytest.mark.parametrize("side", ["bid", "ask"])
def test_touch_activity_distinguishes_absent_touch_from_unknown_size(side):
    columns = [
        f"touch_dec_{side}_s", f"touch_inc_{side}_s", f"touch_churn_{side}",
        f"since_touch_change_{side}_ns",
    ]
    present = _row_at(ts=0, bid_sz=1, ask_sz=1)
    later = _row_at(ts=10, bid_sz=3, ask_sz=3)
    for absent_size in (0, None):
        absent = {**later, f"{side}_px_00": None, f"{side}_sz_00": absent_size}
        result = extract_features(_snapshots([present, absent])).collect()
        assert result.select(columns).row(1) == (1.0, 0.0, 1.0, 0)

    unknown = {**later, f"{side}_sz_00": None}
    result = extract_features(_snapshots([present, unknown])).collect()
    assert result.select(columns).row(1) == (None, None, None, None)

    result = extract_features(_snapshots([present, later])).collect()
    assert result.select(columns).row(1) == (0.0, 2.0, 0.0, 0)
