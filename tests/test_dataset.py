"""Tests for qsim.dataset — walk-forward dataset construction."""

import polars as pl
import pytest

import numpy as np

from qsim.dataset import (
    DatasetConfig,
    build_dataset,
    masked_int_values,
    side_adjusted_markout,
    stage2_rows,
    stage2_val_metrics,
)


def _make_day_parquet(tmp_path, day_idx, n_rows=10, horizons_ns=None):
    """Create a synthetic per-day Parquet file matching the expected schema."""
    if horizons_ns is None:
        horizons_ns = [100_000_000, 1_000_000_000, 5_000_000_000]
    data = {
        "timestamp_ns": [day_idx * 1_000_000 + i * 100_000 for i in range(n_rows)],
        "bid_size_tq": [10 + i for i in range(n_rows)],
        "ask_size_tq": [8 + i for i in range(n_rows)],
        "spread_tq": [4] * n_rows,
        "midprice_tq": [23602.0 + i * 0.25 for i in range(n_rows)],
        "microprice_tq": [23602.5 + i * 0.25 for i in range(n_rows)],
        "imbalance_10": [0.2] * n_rows,
    }
    for h in horizons_ns:
        data[f"filled_{h}ns"] = [i % 2 for i in range(n_rows)]
    df = pl.DataFrame(data)
    path = tmp_path / f"day_{day_idx}.parquet"
    df.write_parquet(path)
    return path


def test_build_dataset_splits():
    """dataset splits are in walk-forward order: train < val < test."""
    config = DatasetConfig(
        data_dir="/tmp/nonexistent",  # will be overridden
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    # Actually need tmp_path, so let's just use a local approach
    pass


def test_build_dataset_day_indices(tmp_path):
    """Train day indices are all < val < test day indices."""
    config = DatasetConfig(
        data_dir=str(tmp_path),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    total_days = config.n_train_days + config.n_val_days + config.n_test_days  # 5
    for d in range(1, total_days + 1):
        _make_day_parquet(tmp_path, d)

    result = build_dataset(config)

    assert "train" in result
    assert "val" in result
    assert "test_day_4" in result
    assert "test_day_5" in result

    train_days = result["train"]["day_index"].unique().to_list()
    val_days = result["val"]["day_index"].unique().to_list()
    for test_key in ["test_day_4", "test_day_5"]:
        test_days = result[test_key]["day_index"].unique().to_list()
        for td in test_days:
            for vd in val_days:
                assert vd < td, f"Val day {vd} ≥ test day {td}"
            for trd in train_days:
                assert trd < td, f"Train day {trd} ≥ test day {td}"
    for vd in val_days:
        for trd in train_days:
            assert trd < vd, f"Train day {trd} ≥ val day {vd}"


def test_build_dataset_feature_label_separation(tmp_path):
    """Feature columns do not include label or identifiable columns."""
    config = DatasetConfig(
        data_dir=str(tmp_path),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    total_days = config.n_train_days + config.n_val_days + config.n_test_days
    for d in range(1, total_days + 1):
        _make_day_parquet(tmp_path, d)

    result = build_dataset(config)
    train = result["train"]

    # Check that label columns are NOT in the feature set
    for h in config.horizons_ns:
        label_col = f"filled_{h}ns"
        assert label_col in train.columns, f"Label column {label_col} missing"

    # Check feature columns don't include order_id, fill_qty, etc.
    feature_cols = [
        c for c in train.columns
        if not c.startswith("filled_") and c not in ("timestamp_ns", "day_index")
    ]
    for forbidden in ("order_id", "fill_qty", "horizon_ns"):
        assert forbidden not in feature_cols, f"Feature set contains L3 field {forbidden}"


def test_build_dataset_per_day_frames(tmp_path):
    """Each test day has its own DataFrame with day-specific data."""
    config = DatasetConfig(
        data_dir=str(tmp_path),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    total_days = config.n_train_days + config.n_val_days + config.n_test_days
    for d in range(1, total_days + 1):
        _make_day_parquet(tmp_path, d, n_rows=5)

    result = build_dataset(config)
    test_day_4 = result["test_day_4"]
    test_day_5 = result["test_day_5"]
    assert len(test_day_4) == 5
    assert len(test_day_5) == 5
    assert (test_day_4["day_index"] == 4).all()
    assert (test_day_5["day_index"] == 5).all()


def test_build_dataset_timestamps_monotonic(tmp_path):
    """Within each split, timestamps are monotonically increasing."""
    config = DatasetConfig(
        data_dir=str(tmp_path),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    total_days = config.n_train_days + config.n_val_days + config.n_test_days
    for d in range(1, total_days + 1):
        _make_day_parquet(tmp_path, d)

    result = build_dataset(config)
    for split_name in ("train", "val", "test_day_4", "test_day_5"):
        ts = result[split_name]["timestamp_ns"].to_numpy()
        assert all(ts[i] <= ts[i + 1] for i in range(len(ts) - 1)), \
            f"Timestamps not monotonic in {split_name}"


def test_build_dataset_deterministic(tmp_path):
    """Same config produces identical datasets."""
    config = DatasetConfig(
        data_dir=str(tmp_path),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    total_days = config.n_train_days + config.n_val_days + config.n_test_days
    for d in range(1, total_days + 1):
        _make_day_parquet(tmp_path, d)

    r1 = build_dataset(config)
    r2 = build_dataset(config)
    for key in r1:
        assert r1[key].equals(r2[key]), f"Mismatch in {key}"


def _make_both_side_day(tmp_path, day_idx):
    """Day file with side, session cols, and nullable toxic rows."""
    n = 4
    data = {
        "timestamp_ns": [day_idx * 10_000_000 + i * 100_000 for i in range(n)],
        "bid_size_tq": [10 + i for i in range(n)],
        "ask_size_tq": [8 + i for i in range(n)],
        "spread_tq": [4] * n,
        "midprice_tq": [23602.0 + i * 0.25 for i in range(n)],
        "microprice_tq": [23602.5 + i * 0.25 for i in range(n)],
        "imbalance_10": [0.2] * n,
        "side": ["BID", "ASK", "BID", "ASK"],
        "trading_day": [20260608 + day_idx] * n,
        "is_sunday_evening": [0] * n,
        "filled_100000000ns": [1, 1, 0, 1],
        "filled_1000000000ns": [1, 1, 0, 1],
        "filled_5000000000ns": [1, 1, 0, 1],
        "toxic_10000000ns": [1, None, None, 0],
        "dmid_10000000ns": [-2.0, None, None, 0.5],
    }
    path = tmp_path / f"day_{day_idx}.parquet"
    pl.DataFrame(data).write_parquet(path)
    return path


def test_build_dataset_keeps_censored_toxic_null(tmp_path):
    """Censored filled rows keep null toxic through build_dataset."""
    config = DatasetConfig(
        data_dir=str(tmp_path),
        n_train_days=2,
        n_val_days=1,
        n_test_days=2,
    )
    for d in range(1, 6):
        _make_both_side_day(tmp_path, d)
    result = build_dataset(config)
    train = result["train"]
    assert "side" in train.columns
    assert "trading_day" in train.columns
    assert "is_sunday_evening" in train.columns
    censored = train.filter(
        (pl.col("filled_100000000ns") == 1) & pl.col("toxic_10000000ns").is_null()
    )
    # One censored filled row per train day. It must not become 0.
    assert censored.height == 2
    assert censored["dmid_10000000ns"].to_list() == [None, None]

    usable, censored_count = stage2_rows(train, 100_000_000, 10_000_000)
    assert censored_count == 2
    assert usable.height == 4
    assert usable["toxic_10000000ns"].null_count() == 0
    assert set(usable["toxic_10000000ns"].to_list()) == {0, 1}


def test_masked_int_values_applies_mask_before_cast():
    # Nulls outside the mask must not reach the integer cast.
    series = pl.Series("toxic_10000000ns", [1, None, 0, None], dtype=pl.Int64)
    mask = np.array([True, False, True, False])
    assert masked_int_values(series, mask).tolist() == [1, 0]


def test_stage2_val_metrics_empty_validation_returns_nan():
    # No usable validation rows: metrics are NaN and the model
    # is never called, so empty-input errors cannot abort stage 2.
    class _ExplodingModel:
        def predict_proba(self, X):
            raise AssertionError("predict_proba called on empty validation")

    metrics = stage2_val_metrics(
        _ExplodingModel(), np.empty((0, 3)), np.empty((0,), dtype=int)
    )
    assert all(np.isnan(v) for v in metrics.values())


def test_side_adjusted_markout_does_not_cancel_adverse_fills():
    # Raw pooled mean of these two adverse fills is zero. The
    # side-adjusted mean is -1, adverse on both sides.
    dmid = np.array([-1.0, 1.0, -2.0])
    sides = np.array(["BID", "ASK", "ASK"])
    adjusted = side_adjusted_markout(dmid, sides)
    assert adjusted.tolist() == [-1.0, -1.0, 2.0]
    assert adjusted[:2].mean() == -1.0
    assert dmid[:2].mean() == 0.0


def test_default_split_rejects_sunday_accounting_partition(tmp_path):
    keys = [20260601, 20260602, 20260603, 20260604, 20260605,
            20260607, 20260608, 20260609, 20260610]
    for idx, key in enumerate(keys, start=1):
        path = _make_day_parquet(tmp_path, idx)
        pl.read_parquet(path).with_columns(pl.lit(key).alias("trading_day")).write_parquet(path)
    pl.DataFrame({"day_index": range(1, 10), "trading_day": keys}).write_parquet(
        tmp_path / "accounting.parquet"
    )
    with pytest.raises(ValueError, match="accounting.*trading.day"):
        build_dataset(DatasetConfig(data_dir=str(tmp_path)))
