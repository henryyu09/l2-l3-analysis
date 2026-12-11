"""Tests for qsim.evaluate — model evaluation metrics and per-day analysis."""

import numpy as np
import polars as pl
import pytest

from qsim.evaluate import (
    evaluate_model,
    evaluate_per_day,
    error_analysis,
    plot_roc_curves,
    plot_calibration_curves,
    plot_per_day_auc,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _DummyModel:
    """Minimal model stub that returns fixed probabilities."""
    feature_names = ["spread_tq", "bid_size_tq"]

    def __init__(self, probs=None):
        self._probs = probs

    def predict_proba(self, X):
        if self._probs is not None:
            return np.full(len(X), self._probs)
        return np.full(len(X), 0.5)


# ===========================================================================
# evaluate_model
# ===========================================================================


def test_evaluate_model_perfect_auc():
    """Perfect predictions yield AUC = 1.0."""
    y_true = np.array([0, 0, 1, 1])
    y_pred = np.array([0.0, 0.0, 1.0, 1.0])
    result = evaluate_model(y_true, y_pred, model_name="perfect")
    assert result["auc"] == 1.0
    assert result["brier"] == 0.0


def test_evaluate_model_random_auc():
    """Random predictions yield AUC ≈ 0.5."""
    rng = np.random.RandomState(42)
    y_true = rng.randint(0, 2, 1000)
    y_pred = rng.rand(1000)
    result = evaluate_model(y_true, y_pred, model_name="random")
    assert result["auc"] == pytest.approx(0.5, abs=0.05)
    assert 0.2 <= result["brier"] <= 0.35  # Brier ≈ variance of random preds


def test_evaluate_model_output_keys():
    """Result dict has all expected metric keys."""
    y_true = np.array([0, 0, 1, 1])
    y_pred = np.array([0.1, 0.2, 0.8, 0.9])
    result = evaluate_model(y_true, y_pred, model_name="test")
    expected_keys = {"model", "auc", "brier", "precision_at_10pct_recall",
                     "calibration_slope", "calibration_intercept"}
    assert set(result.keys()) == expected_keys


def test_evaluate_model_auc_range():
    """AUC is always between 0.0 and 1.0."""
    rng = np.random.RandomState(42)
    for _ in range(10):
        y_true = rng.randint(0, 2, 200)
        y_pred = rng.rand(200)
        result = evaluate_model(y_true, y_pred)
        assert 0.0 <= result["auc"] <= 1.0


def test_evaluate_model_brier_range():
    """Brier score is always between 0.0 and 1.0."""
    rng = np.random.RandomState(42)
    for _ in range(10):
        y_true = rng.randint(0, 2, 200)
        y_pred = rng.rand(200)
        result = evaluate_model(y_true, y_pred)
        assert 0.0 <= result["brier"] <= 1.0


def test_evaluate_model_single_class():
    """Single-class targets return NaN metrics."""
    y_true = np.zeros(100)
    y_pred = np.random.rand(100)
    result = evaluate_model(y_true, y_pred)
    assert np.isnan(result["auc"])
    assert np.isnan(result["brier"])
    assert np.isnan(result["precision_at_10pct_recall"])


def test_evaluate_model_calibration():
    """Calibration slope and intercept are computed (not NaN) for varied data."""
    y_true = np.array([0, 0, 0, 1, 1, 1])
    y_pred = np.array([0.1, 0.2, 0.3, 0.7, 0.8, 0.9])
    result = evaluate_model(y_true, y_pred)
    assert not np.isnan(result["calibration_slope"])
    assert not np.isnan(result["calibration_intercept"])


# ===========================================================================
# evaluate_per_day
# ===========================================================================


def test_evaluate_per_day_basic():
    """Per-day evaluation returns a result for each test day."""
    # Create test data: one day with 100 samples, one with 50
    rng = np.random.RandomState(42)
    feature_cols = ["spread_tq", "bid_size_tq"]
    day1 = pl.DataFrame({
        "spread_tq": rng.rand(100).tolist(),
        "bid_size_tq": rng.rand(100).tolist(),
        "filled_100000000ns": (rng.rand(100) > 0.5).astype(int).tolist(),
        "timestamp_ns": list(range(100)),
    })
    day2 = pl.DataFrame({
        "spread_tq": rng.rand(50).tolist(),
        "bid_size_tq": rng.rand(50).tolist(),
        "filled_100000000ns": (rng.rand(50) > 0.5).astype(int).tolist(),
        "timestamp_ns": list(range(100, 150)),
    })
    test_days = {"test_day_8": day1, "test_day_9": day2}
    model = _DummyModel(probs=0.5)
    results = evaluate_per_day(model, test_days, horizon_ns=100_000_000, model_name="dummy")
    assert "test_day_8" in results
    assert "test_day_9" in results
    assert results["test_day_8"]["model"] == "dummy"
    assert results["test_day_9"]["model"] == "dummy"


# ===========================================================================
# error_analysis
# ===========================================================================


def test_error_analysis_basic():
    """error_analysis returns a DataFrame with one row per (feature, quartile)."""
    rng = np.random.RandomState(42)
    y_true = rng.randint(0, 2, 200)
    y_pred = rng.rand(200)
    features = pl.DataFrame({
        "spread_tq": rng.rand(200).tolist(),
        "bid_size_tq": rng.rand(200).tolist(),
    })
    result = error_analysis(y_true, y_pred, features, output_path="/tmp/test_error_analysis.csv")
    assert isinstance(result, pl.DataFrame)
    assert len(result) > 0
    assert "feature" in result.columns
    assert "quartile" in result.columns
    assert "auc" in result.columns
    assert "mean_abs_error" in result.columns


def test_error_analysis_constant_feature():
    """Constant features are skipped (no rows for them)."""
    y_true = np.array([0, 0, 1, 1])
    y_pred = np.array([0.1, 0.2, 0.8, 0.9])
    features = pl.DataFrame({
        "constant_col": [1.0, 1.0, 1.0, 1.0],
        "normal_col": [1.0, 2.0, 3.0, 4.0],
    })
    result = error_analysis(y_true, y_pred, features, output_path="/tmp/test_const_feat.csv")
    assert isinstance(result, pl.DataFrame)


def test_error_analysis_handles_small_quantile():
    """Small quartile bins (<10 samples) are skipped."""
    y_true = np.array([0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1])
    y_pred = np.array([0.1, 0.2, 0.8, 0.9, 0.1, 0.2, 0.8, 0.9, 0.1, 0.2, 0.8, 0.9])
    features = pl.DataFrame({"feat": list(range(12))})
    result = error_analysis(y_true, y_pred, features, output_path="/tmp/test_small_q.csv")
    assert isinstance(result, pl.DataFrame)
    if result.height > 0:
        assert "feature" in result.columns


# ===========================================================================
# Plotting functions (smoke tests — just check they don't crash)
# ===========================================================================


def test_plot_roc_curves(tmp_path):
    y_true = np.array([0, 0, 1, 1])
    y_pred_by_model = {"test_model": np.array([0.1, 0.2, 0.8, 0.9])}
    results = {"test_model": {"auc": 1.0}}
    out = str(tmp_path / "roc.png")
    # Should not raise
    plot_roc_curves(results, y_true, y_pred_by_model, out)
    assert (tmp_path / "roc.png").exists()


def test_plot_calibration_curves(tmp_path):
    y_true = np.array([0, 0, 1, 1])
    y_pred_by_model = {"test_model": np.array([0.1, 0.2, 0.8, 0.9])}
    out = str(tmp_path / "calibration.png")
    plot_calibration_curves(y_true, y_pred_by_model, out)
    assert (tmp_path / "calibration.png").exists()


def test_plot_per_day_auc(tmp_path):
    per_day = {
        "test_day_8_test_model": {"model": "test_model", "auc": 0.6},
        "test_day_9_test_model": {"model": "test_model", "auc": 0.7},
    }
    out = str(tmp_path / "per_day_auc.png")
    plot_per_day_auc(per_day, out)
    assert (tmp_path / "per_day_auc.png").exists()


def test_evaluate_per_day_default_excludes_session_and_label_cols():
    # Default feature selection must match training: no side,
    # trading_day, is_sunday_evening, toxic, or dmid columns.
    captured = {}

    class _RecordingModel:
        feature_names = ["spread_tq", "bid_size_tq"]

        def predict_proba(self, X):
            captured["n_cols"] = X.shape[1]
            return np.full(len(X), 0.5)

    rng = np.random.RandomState(42)
    df = pl.DataFrame({
        "spread_tq": rng.rand(10).tolist(),
        "bid_size_tq": rng.rand(10).tolist(),
        "filled_100000000ns": (rng.rand(10) > 0.5).astype(int).tolist(),
        "timestamp_ns": list(range(10)),
        "day_index": [8] * 10,
        "side": ["BID"] * 10,
        "trading_day": [20260609] * 10,
        "is_sunday_evening": [0] * 10,
        "toxic_10000000ns": [0] * 10,
        "dmid_10000000ns": [0.0] * 10,
    })
    evaluate_per_day(_RecordingModel(), {"d": df}, horizon_ns=100_000_000, model_name="rec")
    assert captured["n_cols"] == 2


def test_evaluate_per_day_inference_uses_shared_allowlist():
    # Default inference must use the same relative-feature allowlist
    # as training: an absolute-price alias (best_bid_tq) and a novel
    # absolute-sounding column must not enter the model matrix even
    # when they arrive in a raw frame.
    captured = {}

    class _RecordingModel:
        feature_names = ["spread_tq", "bid_size_tq"]

        def predict_proba(self, X):
            captured["n_cols"] = X.shape[1]
            return np.full(len(X), 0.5)

    rng = np.random.RandomState(42)
    n = 10
    df = pl.DataFrame({
        "spread_tq": rng.rand(n).tolist(),
        "bid_size_tq": rng.rand(n).tolist(),
        "best_bid_tq": [23600.0] * n,
        "session_ref_price_tq": [23601.0] * n,
        "filled_100000000ns": (rng.rand(n) > 0.5).astype(int).tolist(),
        "timestamp_ns": list(range(n)),
    })
    evaluate_per_day(_RecordingModel(), {"d": df}, horizon_ns=100_000_000, model_name="rec")
    assert captured["n_cols"] == 2


def test_feature_profile_difference_nan_aware_and_omits_unobserved():
    from qsim.evaluate import feature_profile_difference

    # feat_a has one missing value per group: means use observed only.
    # feat_b is unobserved in Q3, feat_c unobserved in Q4: both omitted.
    q3 = np.array([[1.0, np.nan, 1.0, 0.0], [3.0, np.nan, 3.0, 2.0], [np.nan, np.nan, 5.0, 4.0]])
    q4 = np.array([[2.0, 5.0, np.nan, 10.0], [4.0, 7.0, np.nan, 12.0]])
    profile, omitted = feature_profile_difference(q3, q4, ["feat_a", "feat_b", "feat_c", "feat_d"])
    assert omitted == ["feat_b", "feat_c"]
    rows = {r["feature"]: r for r in profile.rows(named=True)}
    assert set(rows) == {"feat_a", "feat_d"}
    assert rows["feat_a"]["q3_mean"] == pytest.approx(2.0)
    assert rows["feat_a"]["q4_mean"] == pytest.approx(3.0)
    assert rows["feat_a"]["q3_n"] == 2
    assert rows["feat_a"]["q4_n"] == 2
    assert rows["feat_d"]["diff_q4_minus_q3"] == pytest.approx(9.0)
    # Ranking is by absolute nan-aware difference.
    assert profile["feature"].to_list()[0] == "feat_d"


@pytest.mark.parametrize("explicit", [False, True], ids=["fitted", "override"])
def test_evaluate_per_day_lr_predictions_ignore_column_order(tmp_path, monkeypatch, explicit):
    from qsim.dataset import DatasetConfig, build_dataset, model_feature_columns
    from qsim.models import LR

    raw = pl.DataFrame({
        "bid_size_tq": [4.0, 3.0, 2.0, 1.0],
        "spread_tq": [1.0, 2.0, 3.0, 4.0],
        "timestamp_ns": [0, 1, 2, 3],
        "filled_1ns": [0, 0, 1, 1],
    })
    for day in range(1, 4):
        raw.write_parquet(tmp_path / f"day_{day}.parquet")
    config = DatasetConfig(str(tmp_path), (1,), 1, 1, 1)
    data = build_dataset(config)
    train = data["train"]
    features = model_feature_columns(train.columns)
    model = LR()
    model.fit(train.select(features).to_numpy(), train["filled_1ns"].to_numpy(), feature_names=features)

    day = data["test_day_3"]
    shuffled = day.select(*reversed(features), "filled_1ns")
    predictions = []
    predict = model.predict_proba

    def record_predictions(X):
        result = predict(X)
        predictions.append(result)
        return result

    monkeypatch.setattr(model, "predict_proba", record_predictions)
    original = evaluate_per_day(model, {"d": day}, 1, "LR")
    override = features[::-1] if explicit else None
    reordered = evaluate_per_day(model, {"d": shuffled}, 1, "LR", feature_cols=override)
    assert original["d"]["auc"] == reordered["d"]["auc"] == 1.0
    np.testing.assert_array_equal(*predictions)
    for frame in data.values():
        assert frame.columns[:2] == ["spread_tq", "bid_size_tq"]


@pytest.mark.parametrize("override", [None, ["bid_size_tq", "spread_tq"]], ids=["fitted", "override"])
def test_evaluate_per_day_rejects_missing_training_feature(override):
    from qsim.models import LR

    frame = pl.DataFrame({
        "spread_tq": [1.0, 2.0],
        "bid_size_tq": [3.0, 4.0],
        "filled_1ns": [0, 1],
    })
    features = ["spread_tq", "bid_size_tq"]
    model = LR()
    model.fit(frame.select(features).to_numpy(), frame["filled_1ns"].to_numpy(), feature_names=features)
    day = frame.drop("bid_size_tq").with_columns(ask_size_tq=pl.lit(5.0))
    with pytest.raises(ValueError, match="incomplete.*missing model features: bid_size_tq"):
        evaluate_per_day(model, {"incomplete": day}, 1, "LR", feature_cols=override)

    with pytest.raises(ValueError, match="override differs from training: missing.*bid_size_tq"):
        evaluate_per_day(model, {"incomplete": day}, 1, "LR", feature_cols=["spread_tq", "ask_size_tq"])


def test_evaluate_per_day_rejects_non_model_override():
    df = pl.DataFrame({"spread_tq": [1.0, 2.0], "best_bid_tq": [10.0, 11.0], "filled_1ns": [0, 1]})
    with pytest.raises(ValueError, match="best_bid_tq"):
        evaluate_per_day(_DummyModel(), {"d": df}, 1, "dummy", ["spread_tq", "best_bid_tq"])
