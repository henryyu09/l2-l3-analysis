"""Tests for Ticket 8 ESU24 evaluation helpers."""

import numpy as np
import pytest

from qsim.esu24_eval import (
    PURGE_GAP_NS,
    append_registry,
    assign_regime,
    assert_fold_day_order,
    assert_no_window_overlap,
    daily_realized_vol,
    make_folds,
    regime_thresholds,
    trailing_realized_vol,
)


def test_regime_thresholds_use_train_values_only():
    trailing = {day: float(day) for day in range(1, 10)}
    fold = make_folds(sorted(trailing), initial_train=6)[0]
    lo, hi = regime_thresholds(trailing, fold["train_days"])
    assert lo == pytest.approx(2.6666667)
    assert hi == pytest.approx(4.3333333)
    for day in fold["val_days"]:
        trailing[day] = -1000.0
    assert regime_thresholds(trailing, fold["train_days"]) == (lo, hi)
    assert assign_regime(1.5, (lo, hi)) == "low"
    assert assign_regime(3.5, (lo, hi)) == "mid"
    assert assign_regime(9.0, (lo, hi)) == "high"
    assert assign_regime(float("nan"), (lo, hi)) is None


def test_trailing_rv_excludes_current_day():
    rv = [10.0, 10.0, 10.0, 10.0, 10.0, 100.0, 10.0]
    trailing = trailing_realized_vol(rv, window=5)
    assert np.isnan(trailing[4])
    assert trailing[5] == pytest.approx(10.0)
    assert trailing[6] == pytest.approx(28.0)


def test_daily_realized_vol_ticks():
    # Two 1-tick moves: sqrt(1 + 1) ticks.
    mid_tq = [400.0, 401.0, 400.0]
    assert daily_realized_vol(mid_tq) == pytest.approx(1.41421356)


def test_fold_purge_day_blocks_disjoint_and_gap():
    days = list(range(20240617, 20240617 + 63))
    folds = make_folds(days, initial_train=30, purge_days=1, val_block=10)
    assert len(folds) == 3
    for fold in folds:
        assert set(fold["train_days"]).isdisjoint(fold["val_days"])
        assert set(fold["train_days"]).isdisjoint(fold["purge_days"])
        assert set(fold["purge_days"]).isdisjoint(fold["val_days"])
        assert len(fold["purge_days"]) == 1
        assert_fold_day_order(fold["train_days"], fold["purge_days"], fold["val_days"])
    first, second = folds[:2]
    assert second["train_days"] == first["train_days"] + first["purge_days"] + first["val_days"]


def test_fold_purge_timestamp_assertion():
    val_start = 10_000_000_000_000
    ok_train_max = val_start - PURGE_GAP_NS - 1
    assert_no_window_overlap([val_start - 100 * PURGE_GAP_NS, ok_train_max], val_start)
    with pytest.raises(AssertionError):
        assert_no_window_overlap([val_start - PURGE_GAP_NS], val_start)


@pytest.mark.parametrize("purge", [[], [20240729], [20240731], [20240728], [20240801]])
def test_fold_rejects_missing_overlapping_or_misordered_purge(purge):
    with pytest.raises(ValueError):
        assert_fold_day_order([20240729], purge, [20240731])


def test_registry_append_never_overwrites(tmp_path):
    path = tmp_path / "trial-registry.md"
    append_registry(path, [{"fold": 1, "side": "BID", "stage": "stage1", "fill_horizon_s": 1, "outcome_brier": 0.2, "notes": "first"}])
    first = path.read_text()
    append_registry(path, [{"fold": 1, "side": "ASK", "stage": "stage2", "fill_horizon_s": 1, "adverse_horizon_s": 1, "outcome_brier": 0.25, "notes": "second"}])
    text = path.read_text()
    assert text.startswith(first[:200])
    assert "first" in text and "second" in text
    assert text.count("| stage1 |") == 1
    assert text.count("| stage2 |") == 1
