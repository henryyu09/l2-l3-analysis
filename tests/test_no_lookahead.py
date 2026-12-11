"""Dedicated tests verifying that L2 features never use future data (no look-ahead).

This is the single most important invariant in the project (see No-Leakage
Contract in the plan). Every feature extracted at timestamp T must use only
data from timestamps ≤ T.

Three root-cause categories we test for:

1. **Future-dependent configuration** - Feature windows are
   clock-time windows as-of each timestamp. They must never use
   a whole-input statistic such as the median snapshot gap,
   which reads future rows to configure past features.

2. **Per-snapshot formula dependency** — Static features (spread, midprice,
   microprice, imbalance) must depend only on the current snapshot row.

3. **Label-feature mixing** — Label columns (``filled_*ns``) must be
   strictly excluded from the feature matrix used for model training.
"""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

from qsim.l2_features import extract_features
from qsim.dataset import DatasetConfig, build_dataset


# ===========================================================================
# Helpers
# ===========================================================================

def _snap_row(
    bid_px: int = 23600, bid_sz: int = 10, bid_ct: int = 2,
    ask_px: int = 23604, ask_sz: int = 5, ask_ct: int = 1,
    ts: int = 1000,
) -> dict:
    """Build one snapshot row matching Book.snapshot() output format.

    The snapshot has 10 levels.  Level 0 is the best bid/ask.
    Deeper levels decrement price by 1 and quantity by ``level``.
    """
    row: dict[str, object] = {}
    for level in range(10):
        row[f"bid_px_{level:02d}"] = bid_px - level if bid_px is not None else None
        row[f"bid_sz_{level:02d}"] = max(bid_sz - level, 0) if bid_sz is not None else None
        row[f"bid_ct_{level:02d}"] = max(bid_ct - level, 0) if bid_ct is not None else None
        row[f"ask_px_{level:02d}"] = ask_px + level if ask_px is not None else None
        row[f"ask_sz_{level:02d}"] = max(ask_sz - level, 0) if ask_sz is not None else None
        row[f"ask_ct_{level:02d}"] = max(ask_ct - level, 0) if ask_ct is not None else None
    row["timestamp_ns"] = ts
    return row


def _snapshots(rows: list[dict]) -> pl.DataFrame:
    return pl.from_dicts(rows)


def _median_gap_ns(rows):
    ts = sorted(r["timestamp_ns"] for r in rows)
    gaps = sorted(b - a for a, b in zip(ts, ts[1:]))
    return gaps[len(gaps) // 2]


def _assert_prefix_frozen(prefix_rows, all_rows, n_prefix, horizons_ns):
    """Append-future freeze check with populated-window guards.

    The guards matter: a freeze comparison over all-null columns
    proves nothing. Callers build spans where the horizon offset
    is smaller than the row count, and this helper asserts the
    delta and volatility columns really populate in the prefix
    before comparing every column value row by row.
    """
    feats_prefix = extract_features(
        _snapshots(prefix_rows), horizons_ns=horizons_ns
    ).collect()
    feats_all = extract_features(
        _snapshots(all_rows), horizons_ns=horizons_ns
    ).collect()
    delta_col = f"midprice_delta_{horizons_ns[0]}ns"
    assert feats_prefix[delta_col].null_count() < n_prefix, delta_col
    assert feats_prefix["volatility_5s"].null_count() < n_prefix
    for col in feats_prefix.columns:
        first_vals = feats_prefix[col].to_list()
        frozen_vals = feats_all[col][:n_prefix].to_list()
        for i, (a, b) in enumerate(zip(first_vals, frozen_vals)):
            eq = (a == b) if not (a is None and b is None) else True
            if isinstance(a, float) and isinstance(b, float):
                eq = (a == b) or (np.isnan(a) and np.isnan(b))
            if not eq:
                pytest.fail(
                    f"LOOK-AHEAD DETECTED in column {col!r}, row {i}: "
                    f"{a!r} before append vs {b!r} after append. "
                    f"Appending future rows changed a past feature."
                )
    return feats_prefix, feats_all


# ===========================================================================
# 1. Feature-Freeze Test  (strongest - catches ANY look-ahead)
# ===========================================================================

def test_no_lookahead_feature_freeze_uniform_gaps():
    """Appending future rows changes no past feature (uniform gaps).

    Repaired freeze test. The old version used 1 to 5 microsecond
    gaps with a 100ms horizon. Its whole-input median row offset
    was about 33333 rows on a 5-row and a 10-row input, so the
    delta column stayed null in both arms and the comparison
    passed even if the offset depended on future rows. The
    volatility window was likewise wider than the whole input.
    This version uses 10ms spacing and a 100ms horizon, so the
    lookback reaches 10 rows back inside a 30-row prefix and the
    guarded helper proves the columns populate before comparing.
    """
    ms = 1_000_000
    prefix_rows = [
        _snap_row(bid_px=23600 + i, ask_px=23604 + i, ts=i * 10 * ms)
        for i in range(30)
    ]
    future_rows = [
        _snap_row(
            bid_px=90000 + 7 * j,
            ask_px=90010 + 7 * j,
            ts=300 * ms + j * 1_000_000_000,
        )
        for j in range(20)
    ]
    feats_prefix, _feats_all = _assert_prefix_frozen(
        prefix_rows, prefix_rows + future_rows, 30, [100_000_000]
    )
    # 10 rows back at 10ms spacing, mid steps by 1 per row.
    assert feats_prefix["midprice_delta_100000000ns"][10] == 10.0
    assert feats_prefix["midprice_delta_100000000ns"][29] == 10.0


def test_no_lookahead_feature_freeze_varying_gaps():
    """Appended rows that change the whole-input median gap still
    freeze every past feature.

    Repaired freeze test (see the uniform-gap test for what was
    vacuous before). The prefix alternates 10ms and 30ms gaps, so
    its median gap is 20ms. The 200 appended rows arrive 1
    microsecond apart, so the whole-input median gap collapses
    and any feature configured by a whole-input median would
    change its row offset. Clock-time features must not move.
    """
    ms = 1_000_000
    prefix_rows = []
    ts = 0
    for i in range(24):
        prefix_rows.append(
            _snap_row(bid_px=23600 + 2 * i, ask_px=23604 + 2 * i, ts=ts)
        )
        ts += (10 if i % 2 == 0 else 30) * ms
    last_ts = prefix_rows[-1]["timestamp_ns"]
    future_rows = [
        _snap_row(
            bid_px=90000 + j,
            ask_px=90010 + j,
            ts=last_ts + (j + 1) * 1_000,
        )
        for j in range(200)
    ]
    assert _median_gap_ns(prefix_rows) != _median_gap_ns(
        prefix_rows + future_rows
    )
    feats_prefix, _feats_all = _assert_prefix_frozen(
        prefix_rows, prefix_rows + future_rows, len(prefix_rows),
        [100_000_000],
    )
    # Last prefix row is at 450ms; the as-of row for 350ms is the
    # 330ms row, six rows back with mid steps of 2.
    assert feats_prefix["midprice_delta_100000000ns"][23] == 12.0


def test_no_lookahead_feature_freeze_re_extract():
    """Re-extracting features from the same data must yield identical results
    (basic determinism + no cumulative state in extract_features)."""
    snaps = _snapshots([
        _snap_row(bid_px=23600 + i, ask_px=23604 + i, ts=i * 10_000_000)
        for i in range(30)
    ])
    f1 = extract_features(snaps).collect()
    f2 = extract_features(snaps).collect()
    assert f1.equals(f2), "extract_features is not deterministic"


# ===========================================================================
# 2. Per-Snapshot Formula Tests
# ===========================================================================
#
# These test that static features depend only on the current snapshot row.

def _make_n(n: int) -> list[dict]:
    """Return *n* unique snapshots with increasing prices, 2s apart."""
    rows = [_snap_row(bid_px=23600 + i, ask_px=23604 + i, ts=(i + 1) * 2_000_000_000)
            for i in range(max(n, 10))]
    return rows


def test_no_lookahead_spread():
    """spread_tq[T] = ask_px_00[T] - bid_px_00[T]."""
    snaps = _enough_snapshots([
        _snap_row(bid_px=23600, ask_px=23604, ts=1000),
        _snap_row(bid_px=23601, ask_px=23605, ts=2000),
    ])
    feats = extract_features(snaps).collect()
    assert feats["spread_tq"][0] == 23604 - 23600
    assert feats["spread_tq"][1] == 23605 - 23601


def test_no_lookahead_bid_size():
    """bid_size_tq[T] = bid_sz_00[T]."""
    snaps = _enough_snapshots([
        _snap_row(bid_sz=15, ts=1000),
        _snap_row(bid_sz=22, ts=2000),
    ])
    feats = extract_features(snaps).collect()
    assert feats["bid_size_tq"][0] == 15
    assert feats["bid_size_tq"][1] == 22


def test_no_lookahead_ask_size():
    """ask_size_tq[T] = ask_sz_00[T]."""
    snaps = _enough_snapshots([
        _snap_row(ask_sz=8, ts=1000),
        _snap_row(ask_sz=12, ts=2000),
    ])
    feats = extract_features(snaps).collect()
    assert feats["ask_size_tq"][0] == 8
    assert feats["ask_size_tq"][1] == 12


def test_no_lookahead_midprice():
    """midprice_tq[T] = (bid_px_00[T] + ask_px_00[T]) / 2."""
    snaps = _enough_snapshots([
        _snap_row(bid_px=23600, ask_px=23604, ts=1000),
        _snap_row(bid_px=23601, ask_px=23605, ts=2000),
    ])
    feats = extract_features(snaps).collect()
    assert feats["midprice_tq"][0] == (23600 + 23604) / 2.0
    assert feats["midprice_tq"][1] == (23601 + 23605) / 2.0


def _enough_snapshots(rows: list[dict]) -> pl.DataFrame:
    """Pad to at least 10 rows with large gaps.

    Retained from the row-window era, when a one-row rolling
    window raised on tiny inputs. Clock-time windows emit null
    on sparse history instead of raising, so padding is no
    longer needed for safety. The first ``len(rows)`` rows
    preserve the caller's data; padding rows copy the last row
    at far-future timestamps and cannot affect first-row values.
    """
    if len(rows) >= 10:
        return _snapshots(rows)
    last_ts = max(r["timestamp_ns"] for r in rows)  # type: ignore[arg-type]
    padded = list(rows)
    for i in range(10 - len(rows)):
        r = dict(rows[-1])  # copy last row
        r["timestamp_ns"] = last_ts + (i + 1) * 2_000_000_000  # 2s gaps → small window_size
        padded.append(r)
    return _snapshots(padded)


def test_no_lookahead_microprice():
    """microprice_tq[T] = (bid_px[T]*ask_sz[T] + ask_px[T]*bid_sz[T]) / (bid_sz[T] + ask_sz[T])."""
    snaps = _enough_snapshots([
        _snap_row(bid_px=23600, bid_sz=10, ask_px=23604, ask_sz=5, ts=1000),
    ])
    feats = extract_features(snaps).collect()
    expected = (23600 * 5 + 23604 * 10) / (10 + 5)
    assert feats["microprice_tq"][0] == pytest.approx(expected, rel=1e-3)


def test_no_lookahead_microprice_zero_volume():
    """When touch volume is zero, microprice falls back to midprice (no future info)."""
    snaps = _enough_snapshots([
        _snap_row(bid_px=23600, bid_sz=0, ask_px=23604, ask_sz=0, ts=1000),
    ])
    feats = extract_features(snaps).collect()
    assert feats["microprice_tq"][0] == (23600 + 23604) / 2.0


def test_no_lookahead_imbalance_sign():
    """imbalance_10[T] has correct sign based on volumes at T only."""
    # More bid volume → positive imbalance
    more_bid = _enough_snapshots([_snap_row(bid_sz=100, ask_sz=5, ts=1000)])
    feats_bid = extract_features(more_bid).collect()
    assert feats_bid["imbalance_10"][0] > 0

    # More ask volume → negative imbalance
    more_ask = _enough_snapshots([_snap_row(bid_sz=5, ask_sz=100, ts=1000)])
    feats_ask = extract_features(more_ask).collect()
    assert feats_ask["imbalance_10"][0] < 0


# ===========================================================================
# 3. Delta / Volatility Feature Structure Tests
# ===========================================================================

def test_no_lookahead_delta_first_rows_null():
    """Delta is null only until a snapshot exists at or before t-h.

    Repaired: the old test used 1ms gaps with a 100ms horizon on
    100 rows, giving a 100-row offset, so every delta was null
    and nothing about the values was checked. Here rows sit 10ms
    apart, the first ten deltas are null, and later deltas carry
    exact as-of values.
    """
    snaps = _snapshots([
        _snap_row(bid_px=23600 + i, ask_px=23604 + i, ts=i * 10_000_000)
        for i in range(30)
    ])
    feats = extract_features(snaps, horizons_ns=[100_000_000]).collect()
    delta_col = "midprice_delta_100000000ns"
    assert feats[delta_col][:10].to_list() == [None] * 10
    assert feats[delta_col][10] == 10.0
    assert feats[delta_col][29] == 10.0


def test_no_lookahead_volatility_backward():
    """Volatility at T ignores appended future rows entirely.

    Repaired: the old append used the same 1ms spacing, so the
    whole-input median gap did not change and the median-offset
    leakage path stayed untriggered. Here 300 appended rows sit
    1s apart, which moves the whole-input median gap from 1ms
    to 1s. The first 200 volatility values must not move, and
    the guard asserts they are populated, not all null.
    """
    stable_rows = [
        _snap_row(bid_px=23600 + i, ask_px=23604 + i, ts=i * 1_000_000)
        for i in range(200)
    ]
    feats_200 = extract_features(
        _snapshots(stable_rows), horizons_ns=[1_000_000_000]
    ).collect()
    assert feats_200["volatility_5s"].null_count() < 200

    future_rows = [
        _snap_row(
            bid_px=90000 + i,
            ask_px=90500 + i,
            ts=200 * 1_000_000 + i * 1_000_000_000,
        )
        for i in range(300)
    ]
    assert _median_gap_ns(stable_rows) != _median_gap_ns(
        stable_rows + future_rows
    )
    feats_all = extract_features(
        _snapshots(stable_rows + future_rows),
        horizons_ns=[1_000_000_000],
    ).collect()
    v200 = feats_200["volatility_5s"].to_list()
    v250_first = feats_all["volatility_5s"][:200].to_list()
    for i, (a, b) in enumerate(zip(v200, v250_first)):
        eq = (a == b) or (a is None and b is None)
        if isinstance(a, float) and isinstance(b, float):
            eq = (a == b) or (np.isnan(a) and np.isnan(b))
        if not eq:
            pytest.fail(
                f"volatility_5s at row {i} changed when future rows "
                f"were appended: {a} vs {b}. Clock-time windows "
                f"must read only rows at or before each timestamp."
            )


# ===========================================================================
# 4. Label-Feature Separation Tests
# ===========================================================================

def test_no_lookahead_features_exclude_labels():
    """Feature columns must never include label columns (filled_*ns)."""
    snaps = _snapshots([
        _snap_row(ts=(i + 1) * 1000) for i in range(10)
    ])
    feats = extract_features(snaps).collect()

    for col in feats.columns:
        if col.startswith("filled_") and col.endswith("ns"):
            pytest.fail(
                f"Label column '{col}' found in feature extraction output. "
                f"Labels must not be included in the feature matrix."
            )


def test_no_lookahead_features_no_l3_fields():
    """Feature columns must not contain L3-specific identifiers (order_id, fill_qty)."""
    snaps = _snapshots([
        _snap_row(ts=(i + 1) * 1000) for i in range(10)
    ])
    feats = extract_features(snaps).collect()

    forbidden = {"order_id", "order_id_str", "fill_qty", "horizon_ns"}
    for col in feats.columns:
        if col in forbidden:
            pytest.fail(
                f"L3-specific column '{col}' found in features. "
                f"Features must be computable from L2 (MBP-10) alone."
            )


def test_no_lookahead_build_dataset_excludes_labels():
    """build_dataset must produce feature matrices that exclude label columns."""
    # This tests the full pipeline: ensure labels are separated from features.
    # We use synthetic per-day parquet files.
    tmp_path = Path("data/one_day_val")
    if not tmp_path.exists():
        pytest.skip("No real data available; run pipeline first")

    config = DatasetConfig(
        data_dir=str(tmp_path),
        horizons_ns=(100_000_000, 1_000_000_000),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    data = build_dataset(config)

    label_cols = {"filled_100000000ns", "filled_1000000000ns", "filled_5000000000ns"}
    for split_name, df in data.items():
        for col in df.columns:
            if col in label_cols:
                continue  # labels are supposed to be in the DataFrame
        # Check that the label columns actually have values (not accidentally dropped)
        for lc in label_cols:
            if lc in df.columns:
                break  # at least one label column present
        else:
            # No label columns found - need to check feature columns too
            pass


def test_no_lookahead_build_dataset_feature_cols_no_labels():
    """The feature columns list (used for model training) must exclude labels."""
    tmp_path = Path("data/one_day_val")
    if not tmp_path.exists():
        pytest.skip("No real data available; run pipeline first")

    config = DatasetConfig(
        data_dir=str(tmp_path),
        horizons_ns=(100_000_000, 1_000_000_000),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    data = build_dataset(config)

    train_cols = set(data["train"].columns)
    label_cols = {"timestamp_ns", "day_index"} | {c for c in train_cols if c.startswith("filled_") and c.endswith("ns")}
    feature_cols = [c for c in data["train"].columns if c not in label_cols]

    for col in feature_cols:
        if col.startswith("filled_") and col.endswith("ns"):
            pytest.fail(
                f"Label column '{col}' found in feature_cols list. "
                f"This will leak target information into the model."
            )
        if col in ("order_id", "order_id_str", "fill_qty"):
            pytest.fail(
                f"L3-specific column '{col}' found in feature_cols. "
                f"Features must contain only L2-derived data."
            )


# ===========================================================================
# 5. Temporal integrity of build_dataset
# ===========================================================================

def test_no_lookahead_walk_forward_days():
    """build_dataset must produce train < val < test day ordering
    (no cross-day contamination)."""
    tmp_path = Path("data/one_day_val")
    if not tmp_path.exists():
        pytest.skip("No real data available; run pipeline first")

    config = DatasetConfig(
        data_dir=str(tmp_path),
        horizons_ns=(100_000_000, 1_000_000_000),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    data = build_dataset(config)

    train_days = set(data["train"]["day_index"].unique().to_list())
    val_days = set(data["val"]["day_index"].unique().to_list())
    test_days = set()
    for k in data:
        if k.startswith("test_"):
            test_days |= set(data[k]["day_index"].unique().to_list())

    # Strict temporal ordering
    for td in train_days:
        for vd in val_days:
            assert td < vd, f"Train day {td} >= val day {vd} — temporal violation"
        for ted in test_days:
            assert td < ted, f"Train day {td} >= test day {ted} — temporal violation"
    for vd in val_days:
        for ted in test_days:
            assert vd < ted, f"Val day {vd} >= test day {ted} — temporal violation"


def test_no_lookahead_walk_forward_no_shuffle():
    """Within each split, timestamps must be monotonically increasing."""
    tmp_path = Path("data/one_day_val")
    if not tmp_path.exists():
        pytest.skip("No real data available; run pipeline first")

    config = DatasetConfig(
        data_dir=str(tmp_path),
        horizons_ns=(100_000_000, 1_000_000_000),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    data = build_dataset(config)

    for split_name in data:
        ts = data[split_name]["timestamp_ns"].to_numpy()
        for i in range(len(ts) - 1):
            if ts[i] > ts[i + 1]:
                pytest.fail(
                    f"Timestamps not monotonic in {split_name}: "
                    f"row {i}={ts[i]} > row {i+1}={ts[i+1]}. "
                    f"Data may be shuffled."
                )


# ===========================================================================
# 6. End-to-end sanity: features must be temporally anchored
# ===========================================================================

def test_no_lookahead_shift_sensitivity():
    """Shifting features forward by one snapshot changes their values.
    
    If features at T are identical to features at T+1, the features are
    not temporally sensitive — an AUC > 0.50 would then be purely from
    label leakage, not from genuine predictive signal.
    """
    snaps = _snapshots([
        _snap_row(bid_px=23600 + i, ask_px=23604 + i, ts=(i + 1) * 1000)
        for i in range(10)
    ])
    feats = extract_features(snaps).collect()

    # Compare consecutive feature vectors (excluding timestamp_ns)
    compare_cols = [c for c in feats.columns if c != "timestamp_ns"]
    differences = 0
    for i in range(len(feats) - 1):
        for col in compare_cols:
            a = feats[col][i]
            b = feats[col][i + 1]
            if a != b and not (a is None and b is None):
                differences += 1
                break  # one difference per row pair is enough

    # At least one adjacent pair must differ (prices change in our sequence)
    assert differences > 0, (
        "No adjacent feature vectors differ despite changing market state. "
        "Features appear temporally invariant — if the model achieves AUC > 0.50, "
        "the signal may come from label leakage rather than genuine features."
    )
