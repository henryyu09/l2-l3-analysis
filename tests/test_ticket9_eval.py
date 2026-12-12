"""Integration checks for the paired ESU24 comparisons."""

import numpy as np
import polars as pl
import pytest

from qsim.ticket9_eval import fit, mirror, outcomes, score_sums, spawn_ofi
from scripts.ticket9_evaluate import DMID, FILL, SIDES, TOX, summary, training_set


def test_joint_and_product_use_known_validation_outcomes():
    fill = np.array([0, 1, 1, 1])
    toxic = np.array([np.nan, 0, 1, np.nan])
    y = outcomes(fill, toxic)
    np.testing.assert_array_equal(y, [0, 1, 2, -1])
    X = np.array([[1.], [np.nan], [2.], [999.]])
    known = y >= 0
    for form in ['joint', 'product']:
        p = fit(form, X, y)(X[known])
        np.testing.assert_allclose(p.sum(axis=1), 1)
        if form == 'joint':
            np.testing.assert_allclose(p, fit(form, X[known], y[known])(X[known]))
        sums = score_sums(y[known], p, np.array([np.nan, -1., 1.]))
        assert sums['n'] == 3 and sums['filled'] == 2
        assert sums['markout'] == pytest.approx(p[2, 2] - p[1, 2])
        rows = [dict(form=form, pooling='separate', ofi=False, fold=1, side='BID', **sums)]
        rows.append(dict(form=form, pooling='separate', ofi=False, fold=2, side='ASK',
                         **score_sums(y[:1], np.array([[1., 0., 0.]]), np.array([np.nan]))))
        total = summary(rows).filter((pl.col('side') == 'both') & (pl.col('fold') == 'all'))
        assert total['brier'].item() == pytest.approx(np.square(p - np.eye(3)).sum() / 4)
        assert total['markout'].item() == pytest.approx(sums['markout'] / 2)


def test_reflected_book_and_spawn_flow():
    day = pl.DataFrame({
        'timestamp_ns': [0, 100_000_000, 1_100_000_000, 1_200_000_000],
        'bid_px_00': [10, 10, 11, 10], 'ask_px_00': [12, 12, 13, 12],
        'bid_sz_00': [2, 4, 8, 7], 'ask_sz_00': [4, 3, 6, 1],
    })
    # Equal prices: +2 - (-1). Both rise: +8 +3. Both fall: -8 -1.
    ofi = spawn_ofi(day, levels=1)
    np.testing.assert_allclose(ofi['ofi_00_1s'], [np.nan, 3, 11, 2])
    np.testing.assert_allclose(ofi['ofi_00_5s'], [np.nan, 3, 14, 5])
    book = day.select('bid_sz_00', 'ask_sz_00').hstack(ofi).with_columns(
        imbalance_10=pl.lit(.25), bid_px_offset_01_tq=pl.lit(-1), ask_px_offset_01_tq=pl.lit(3))
    reflected = mirror(book)
    assert reflected['bid_sz_00'].equals(book['ask_sz_00'])
    assert reflected['imbalance_10'][0] == -.25
    assert reflected['bid_px_offset_01_tq'][0] == -3
    assert reflected['ofi_00_1s'][1] == -3
    assert mirror(reflected).equals(book)


def test_mirrored_training_reads_only_train_days_after_sunday_filter(tmp_path):
    path = tmp_path / 'train.parquet'
    pl.DataFrame({
        'timestamp_ns': [1, 2, 3, 4, 5], 'side': ['ASK', 'BID', 'ASK', 'BID', 'ASK'],
        'is_sunday_evening': [1, 0, 0, 0, 0], 'imbalance_10': [9., .25, .75, 8., 7.],
        FILL: [0, 1, 1, 1, 1], TOX: [None, None, 1, 0, 0], DMID: [None, None, 1., 0., 0.],
    }).write_parquet(path)
    fold = dict(train_days=[1], purge_days=[2], val_days=[3], train_max_ts=5, val_min_ts=12_000_000_000)
    paths = {1: path, 2: tmp_path / 'never-read', 3: tmp_path / 'never-read'}
    X, y, counts = training_set(paths, fold, SIDES, ['imbalance_10'])
    np.testing.assert_array_equal(X[:, 0], [.25, -.75])
    np.testing.assert_array_equal(y, [-1, 2])
    assert counts['BID']['train_censored'] == 1
    assert counts['ASK']['train_censored'] == 0
