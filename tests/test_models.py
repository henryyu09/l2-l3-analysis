"""Tests for qsim.models — fill-probability classifiers."""

import os
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from qsim.models import NaiveBaseline, LR, RF, train_model, predict_fill_probability


# ---------------------------------------------------------------------------
# Synthetic data fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def binary_data():
    """Simple 2-class dataset with 100 samples and 5 features."""
    rng = np.random.RandomState(42)
    X = rng.randn(100, 5)
    # Make labels partially predictable: class 1 when first feature > 0
    y = (X[:, 0] > 0).astype(int)
    return X, y


@pytest.fixture
def pl_data():
    """Polars DataFrame with feature columns and label columns."""
    rng = np.random.RandomState(42)
    n = 50
    data = {
        "spread_tq": rng.randint(1, 10, n).tolist(),
        "bid_size_tq": rng.randint(1, 100, n).tolist(),
        "ask_size_tq": rng.randint(1, 100, n).tolist(),
        "imbalance_10": rng.uniform(-1, 1, n).tolist(),
        "filled_100000000ns": (rng.rand(n) > 0.5).astype(int).tolist(),
        "filled_1000000000ns": (rng.rand(n) > 0.4).astype(int).tolist(),
        "timestamp_ns": list(range(n)),
    }
    return pl.DataFrame(data)


# ===========================================================================
# NaiveBaseline
# ===========================================================================


def test_naive_baseline_fill_rate(binary_data):
    X, y = binary_data
    model = NaiveBaseline()
    model.fit(X, y)
    assert model.fill_rate == pytest.approx(float(np.mean(y)))
    probs = model.predict_proba(X)
    assert np.allclose(probs, model.fill_rate)


# ===========================================================================
# Logistic Regression
# ===========================================================================


def test_lr_fit_predict(binary_data):
    X, y = binary_data
    model = LR()
    model.fit(X, y)
    probs = model.predict_proba(X)
    assert probs.shape == (len(X),)
    assert np.all((probs >= 0) & (probs <= 1))


def test_lr_deterministic(binary_data):
    X, y = binary_data
    m1 = LR(random_state=42)
    m1.fit(X, y)
    m2 = LR(random_state=42)
    m2.fit(X, y)
    assert np.array_equal(m1.predict_proba(X), m2.predict_proba(X))


# ===========================================================================
# Random Forest
# ===========================================================================


def test_rf_fit_predict(binary_data):
    X, y = binary_data
    model = RF(random_state=42)
    model.fit(X, y, feature_names=["f1", "f2", "f3", "f4", "f5"])
    probs = model.predict_proba(X)
    assert probs.shape == (len(X),)
    assert np.all((probs >= 0) & (probs <= 1))


def test_rf_feature_importance(binary_data):
    X, y = binary_data
    model = RF(random_state=42)
    model.fit(X, y, feature_names=["f1", "f2", "f3", "f4", "f5"])
    imp = model.feature_importance()
    assert isinstance(imp, dict)
    assert set(imp.keys()) == {"f1", "f2", "f3", "f4", "f5"}
    for v in imp.values():
        assert v >= 0


def test_rf_feature_importance_no_names(binary_data):
    """feature_importance should return an empty dict when no names are provided."""
    X, y = binary_data
    model = RF(random_state=42)
    model.fit(X, y)  # no feature_names
    imp = model.feature_importance()
    assert isinstance(imp, dict)
    assert len(imp) == 0


def test_rf_deterministic(binary_data):
    X, y = binary_data
    m1 = RF(random_state=42)
    m1.fit(X, y)
    m2 = RF(random_state=42)
    m2.fit(X, y)
    assert np.array_equal(m1.predict_proba(X), m2.predict_proba(X))


# ===========================================================================
# train_model dispatch
# ===========================================================================


def test_train_model_logistic(pl_data, tmp_path):
    X = pl_data.select(["spread_tq", "bid_size_tq", "ask_size_tq", "imbalance_10"])
    y = pl_data.select(["timestamp_ns", "filled_100000000ns"])
    # train_model writes to model/ dir; create it in the project root
    Path("model").mkdir(exist_ok=True)
    try:
        model = train_model(X, y, horizon_ns=100_000_000, model_type="logistic")
        assert isinstance(model, LR)
    finally:
        for f in Path("model").glob("*.joblib"):
            f.unlink()


def test_train_model_random_forest(pl_data, tmp_path):
    X = pl_data.select(["spread_tq", "bid_size_tq", "ask_size_tq", "imbalance_10"])
    y = pl_data.select(["timestamp_ns", "filled_100000000ns"])
    Path("model").mkdir(exist_ok=True)
    try:
        model = train_model(X, y, horizon_ns=100_000_000, model_type="random_forest")
        assert isinstance(model, RF)
    finally:
        for f in Path("model").glob("*.joblib"):
            f.unlink()


def test_train_model_naive(pl_data, tmp_path):
    X = pl_data.select(["spread_tq", "bid_size_tq", "ask_size_tq", "imbalance_10"])
    y = pl_data.select(["timestamp_ns", "filled_100000000ns"])
    Path("model").mkdir(exist_ok=True)
    try:
        model = train_model(X, y, horizon_ns=100_000_000, model_type="naive")
        assert isinstance(model, NaiveBaseline)
    finally:
        for f in Path("model").glob("*.joblib"):
            f.unlink()


def test_train_model_unknown_type(pl_data):
    X = pl_data.select(["spread_tq", "bid_size_tq", "ask_size_tq", "imbalance_10"])
    y = pl_data.select(["timestamp_ns", "filled_100000000ns"])
    with pytest.raises(ValueError, match="Unknown model type"):
        train_model(X, y, horizon_ns=100_000_000, model_type="xgboost")


def test_train_model_missing_label_column(pl_data):
    X = pl_data.select(["spread_tq", "bid_size_tq", "ask_size_tq", "imbalance_10"])
    y = pl_data.select(["timestamp_ns"])  # no filled_ column
    with pytest.raises(ValueError, match="Column filled_999999999ns not in y_train"):
        train_model(X, y, horizon_ns=999_999_999)


# ===========================================================================
# predict_fill_probability
# ===========================================================================


def test_predict_fill_probability(pl_data, tmp_path):
    X = pl_data.select(["spread_tq", "bid_size_tq", "ask_size_tq", "imbalance_10"])
    y = pl_data.select(["timestamp_ns", "filled_100000000ns"])
    Path("model").mkdir(exist_ok=True)
    try:
        model = train_model(X, y, horizon_ns=100_000_000, model_type="logistic")
        preds = predict_fill_probability(model, X)
        assert isinstance(preds, pl.Series)
        assert preds.name == "fill_prob"
        assert len(preds) == len(X)
        assert preds.min() >= 0
        assert preds.max() <= 1
    finally:
        for f in Path("model").glob("*.joblib"):
            f.unlink()
