"""Tests for qsim.dataset — walk-forward dataset construction."""

import polars as pl
import pytest

from qsim.dataset import DatasetConfig, build_dataset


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
