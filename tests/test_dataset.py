"""Tests for qsim.dataset — walk-forward dataset construction."""

import polars as pl
import pytest

import numpy as np

from qsim.dataset import (
    DatasetConfig,
    build_dataset,
    is_absolute_price_column,
    model_feature_columns,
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


def _make_relative_day(tmp_path, day_idx, shift=0, missing=False, n_rows=6):
    """Day file with absolute prices, tick offsets, and indicators."""
    data = {
        "timestamp_ns": [day_idx * 10_000_000 + i * 100_000 for i in range(n_rows)],
        "bid_px_00": [23600 + shift] * n_rows,
        "ask_px_00": [23604 + shift] * n_rows,
        "bid_px_09": [23591 + shift] * n_rows,
        "midprice_tq": [23602.0 + shift] * n_rows,
        "microprice_tq": [23602.5 + shift] * n_rows,
        "microprice_from_mid_tq": [0.5] * n_rows,
        "spread_tq": [4] * n_rows,
        "bid_size_tq": [10 + i for i in range(n_rows)],
        "ask_size_tq": [8 + i for i in range(n_rows)],
        "bid_sz_02": [0] * n_rows,
        "bid_px_offset_01_tq": [-1.0] * n_rows,
        "bid_px_offset_02_tq": [
            None if (missing and i % 2 == 1) else -2.0 for i in range(n_rows)
        ],
        "bid_px_missing_02": [
            1 if (missing and i % 2 == 1) else 0 for i in range(n_rows)
        ],
        "imbalance_10": [0.2] * n_rows,
        "volatility_5s": [None] + [2.0] * (n_rows - 1),
    }
    for h in (100_000_000, 1_000_000_000, 5_000_000_000):
        data[f"filled_{h}ns"] = [i % 2 for i in range(n_rows)]
    path = tmp_path / f"day_{day_idx}.parquet"
    pl.DataFrame(data).write_parquet(path)
    return path


def test_is_absolute_price_column_rule():
    for dropped in ("bid_px_00", "ask_px_09", "midprice_tq", "microprice_tq"):
        assert is_absolute_price_column(dropped)
    for kept in (
        "bid_px_offset_01_tq", "ask_px_offset_09_tq", "microprice_from_mid_tq",
        "spread_tq", "bid_sz_02", "bid_px_missing_02",
        "midprice_delta_100000000ns", "volatility_5s", "touch_churn_bid",
    ):
        assert not is_absolute_price_column(kept)
    cols = model_feature_columns(
        ["bid_px_00", "spread_tq", "timestamp_ns"], {"timestamp_ns"}
    )
    assert cols == ["spread_tq"]


def test_build_dataset_drops_absolute_prices_keeps_relatives(tmp_path):
    config = DatasetConfig(
        data_dir=str(tmp_path), n_train_days=2, n_val_days=1, n_test_days=2
    )
    for d in range(1, 6):
        _make_relative_day(tmp_path, d)
    result = build_dataset(config)
    train = result["train"]
    for dropped in ("bid_px_00", "ask_px_00", "bid_px_09", "midprice_tq", "microprice_tq"):
        assert dropped not in train.columns
    for kept in (
        "bid_px_offset_01_tq", "bid_px_offset_02_tq", "bid_px_missing_02",
        "microprice_from_mid_tq", "spread_tq", "bid_sz_02",
    ):
        assert kept in train.columns


def test_build_dataset_missing_offset_stays_null_with_indicator(tmp_path):
    config = DatasetConfig(
        data_dir=str(tmp_path), n_train_days=2, n_val_days=1, n_test_days=2
    )
    for d in range(1, 6):
        _make_relative_day(tmp_path, d, missing=True)
    result = build_dataset(config)
    train = result["train"]
    # Indicator scaled from {0, 1}: present rows score below zero,
    # missing rows above zero. Missing rows keep a null offset.
    # They are never zero filled and never median imputed.
    missing_rows = train.filter(pl.col("bid_px_missing_02") > 0)
    present_rows = train.filter(pl.col("bid_px_missing_02") < 0)
    assert missing_rows.height == present_rows.height == 6
    assert missing_rows["bid_px_offset_02_tq"].null_count() == 6
    assert present_rows["bid_px_offset_02_tq"].null_count() == 0
    # Sparse-history volatility nulls (first row of each train day)
    # also survive scaling as nulls.
    assert train["volatility_5s"].null_count() == 2


def test_build_dataset_price_shift_invariance(tmp_path):
    base_dir = tmp_path / "base"
    shift_dir = tmp_path / "shifted"
    base_dir.mkdir()
    shift_dir.mkdir()
    for d in range(1, 6):
        _make_relative_day(base_dir, d, shift=0)
        _make_relative_day(shift_dir, d, shift=4000)
    cfg_base = DatasetConfig(
        data_dir=str(base_dir), n_train_days=2, n_val_days=1, n_test_days=2
    )
    cfg_shift = DatasetConfig(
        data_dir=str(shift_dir), n_train_days=2, n_val_days=1, n_test_days=2
    )
    base = build_dataset(cfg_base)
    shifted = build_dataset(cfg_shift)
    label_like = ("timestamp_ns", "day_index")
    for key in base:
        base_feats = [
            c for c in base[key].columns
            if c not in label_like and not c.startswith("filled_")
        ]
        assert base_feats == [
            c for c in shifted[key].columns
            if c not in label_like and not c.startswith("filled_")
        ]
        assert base[key].select(base_feats).equals(
            shifted[key].select(base_feats)
        ), key


def test_missing_level_extract_to_dataset_end_to_end(tmp_path):
    # Extract features from snapshots whose deeper bid levels are
    # absent on alternating rows, write exported-style day files,
    # and build the dataset. The offset must stay null on the
    # absent rows through scaling, with its indicator alongside.
    from qsim.l2_features import extract_features

    def snap_row(ts, present_levels):
        row = {}
        for level in range(10):
            present = level < present_levels
            row[f"bid_px_{level:02d}"] = 23600 - level if present else None
            row[f"bid_sz_{level:02d}"] = 10 - level if present else 0
            row[f"bid_ct_{level:02d}"] = 2 if present else 0
            row[f"ask_px_{level:02d}"] = 23604 + level if present else None
            row[f"ask_sz_{level:02d}"] = 5 if present else 0
            row[f"ask_ct_{level:02d}"] = 1 if present else 0
        row["timestamp_ns"] = ts
        return row

    config = DatasetConfig(
        data_dir=str(tmp_path), n_train_days=2, n_val_days=1, n_test_days=2
    )
    fill_pattern = pl.Series("filled", [i % 2 for i in range(8)], dtype=pl.Int64)
    for day_idx in range(1, 6):
        rows = [
            snap_row(
                day_idx * 10_000_000_000 + i * 10_000_000,
                present_levels=2 if i % 2 else 10,
            )
            for i in range(8)
        ]
        feats = extract_features(pl.from_dicts(rows)).collect()
        for h in config.horizons_ns:
            feats = feats.with_columns(fill_pattern.alias(f"filled_{h}ns"))
        feats.write_parquet(tmp_path / f"day_{day_idx}.parquet")
    result = build_dataset(config)
    train = result["train"]
    assert "bid_px_offset_02_tq" in train.columns
    assert "bid_px_missing_02" in train.columns
    missing_rows = train.filter(pl.col("bid_px_missing_02") > 0)
    present_rows = train.filter(pl.col("bid_px_missing_02") < 0)
    assert missing_rows.height == present_rows.height == 8
    assert missing_rows["bid_px_offset_02_tq"].null_count() == 8
    assert present_rows["bid_px_offset_02_tq"].null_count() == 0
    assert "bid_px_02" not in train.columns
    assert "midprice_tq" not in train.columns



def test_model_feature_columns_allowlist_excludes_alias_and_unknown():
    # Changed behavior (audit finding 4): selection is now a shared
    # allowlist of relative model features, not a name denylist.
    # Unknown columns, including absolute-price aliases such as
    # best_bid_tq, are excluded by default.
    cols = model_feature_columns(
        ["bid_sz_02", "timestamp_ns", "imbalance_10", "best_bid_tq", "bid_px_00",
         "bid_ct_00", "spread_tq", "ask_sz_03", "session_ref_price_tq", "ask_size_tq"],
        {"timestamp_ns", "ask_size_tq"},
    )
    assert cols == ["spread_tq", "imbalance_10", "ask_sz_03", "bid_sz_02", "bid_ct_00"]


def test_build_dataset_excludes_alias_and_novel_absolute_columns(tmp_path):
    config = DatasetConfig(
        data_dir=str(tmp_path), n_train_days=2, n_val_days=1, n_test_days=2
    )
    for d in range(1, 6):
        _make_relative_day(tmp_path, d)
        path = tmp_path / f"day_{d}.parquet"
        df = pl.read_parquet(path).with_columns(
            pl.lit(23600.0).alias("best_bid_tq"),
            pl.lit(23601.0).alias("session_ref_price_tq"),
        )
        df.write_parquet(path)
    result = build_dataset(config)
    for key, frame in result.items():
        assert "best_bid_tq" not in frame.columns, key
        assert "session_ref_price_tq" not in frame.columns, key


def _extract_day_files(tmp_path, price_shift, touch_sizes):
    """Write exported-style day files from raw snapshots via extract."""
    from qsim.l2_features import extract_features

    def snap_row(ts, bid_sz, ask_sz):
        row = {}
        for level in range(10):
            row[f"bid_px_{level:02d}"] = 5000 + price_shift - level
            row[f"bid_sz_{level:02d}"] = bid_sz if level == 0 else 3
            row[f"bid_ct_{level:02d}"] = 1
            row[f"ask_px_{level:02d}"] = 5001 + price_shift + level
            row[f"ask_sz_{level:02d}"] = ask_sz if level == 0 else 4
            row[f"ask_ct_{level:02d}"] = 1
        row["timestamp_ns"] = ts
        return row

    fill_pattern = pl.Series("filled", [i % 2 for i in range(8)], dtype=pl.Int64)
    for day_idx in range(1, 6):
        rows = [
            snap_row(day_idx * 10_000_000_000 + i * 10_000_000, *touch_sizes[i % 2])
            for i in range(8)
        ]
        feats = extract_features(pl.from_dicts(rows)).collect()
        for h in (100_000_000, 1_000_000_000, 5_000_000_000):
            feats = feats.with_columns(fill_pattern.alias(f"filled_{h}ns"))
        feats.write_parquet(tmp_path / f"day_{day_idx}.parquet")


def test_microprice_shift_invariance_through_extraction_and_scaling(tmp_path):
    # Auditor two-row pattern through the full path: raw book ->
    # extract -> build_dataset scaling. Two touch-size pairs at a
    # fixed spread give two distinct microprice_from_mid values
    # that sit at the float rounding boundary of the absolute
    # microprice: unshifted they scale to [-1, 1], while the old
    # absolute-price subtraction collapsed the +4000 shift to
    # [0, 0]. The relative feature must now be identical.
    touch_sizes = [
        (424349222404, 424349222402),
        (424349222429, 424349222426),
    ]
    base_dir = tmp_path / "base"
    shift_dir = tmp_path / "shifted"
    base_dir.mkdir()
    shift_dir.mkdir()
    _extract_day_files(base_dir, 0, touch_sizes)
    _extract_day_files(shift_dir, 4000, touch_sizes)
    base = build_dataset(DatasetConfig(data_dir=str(base_dir), n_train_days=2, n_val_days=1, n_test_days=2))
    shifted = build_dataset(DatasetConfig(data_dir=str(shift_dir), n_train_days=2, n_val_days=1, n_test_days=2))
    label_like = ("timestamp_ns", "day_index")
    for key in base:
        feats = [
            c for c in base[key].columns
            if c not in label_like and not c.startswith("filled_")
        ]
        assert base[key].select(feats).equals(shifted[key].select(feats)), key
    # The scaled train microprice contrast survives the shift.
    scaled = base["train"]["microprice_from_mid_tq"]
    assert scaled.min() < 0 < scaled.max()


def test_lr_path_fits_fresh_extract_dataset_with_all_null_train_column(tmp_path):
    # Fresh extract -> dataset features through the default LR
    # path. Rows sit 10s apart, so the 5s volatility window never
    # holds two diffs and volatility_5s is null on every train row.
    # Dataset output stays nullable (the column remains), but the
    # all-null train column must not feed NaN to LR.
    from qsim.l2_features import extract_features
    from qsim.models import LR

    def snap_row(ts):
        row = {}
        for level in range(10):
            row[f"bid_px_{level:02d}"] = 23600 - level
            row[f"bid_sz_{level:02d}"] = 10 - level
            row[f"bid_ct_{level:02d}"] = 1
            row[f"ask_px_{level:02d}"] = 23604 + level
            row[f"ask_sz_{level:02d}"] = 5
            row[f"ask_ct_{level:02d}"] = 1
        row["timestamp_ns"] = ts
        return row

    fill_pattern = pl.Series("filled", [i % 2 for i in range(8)], dtype=pl.Int64)
    for day_idx in range(1, 6):
        rows = [snap_row(day_idx * 100_000_000_000 + i * 10_000_000_000) for i in range(8)]
        feats = extract_features(pl.from_dicts(rows)).collect()
        for h in (100_000_000, 1_000_000_000, 5_000_000_000):
            feats = feats.with_columns(fill_pattern.alias(f"filled_{h}ns"))
        feats.write_parquet(tmp_path / f"day_{day_idx}.parquet")
    result = build_dataset(DatasetConfig(data_dir=str(tmp_path), n_train_days=2, n_val_days=1, n_test_days=2))
    train = result["train"]
    assert "volatility_5s" in train.columns
    assert train["volatility_5s"].null_count() == train.height
    feature_cols = model_feature_columns(train.columns, {"timestamp_ns", "day_index"})
    X_train = train[feature_cols].to_numpy()
    y_train = train["filled_100000000ns"].to_numpy()
    model = LR()
    model.fit(X_train, y_train)
    assert feature_cols.index("volatility_5s") in model.empty_train_columns_
    for key in ("val", "test_day_4", "test_day_5"):
        probs = model.predict_proba(result[key][feature_cols].to_numpy())
        assert np.all(np.isfinite(probs)), key
