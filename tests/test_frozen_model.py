import json

import numpy as np
import pytest

from qsim.frozen_model import CLASSES, artifact, calibrate, frozen_regimes, load_manifest
from scripts.ticket11_calibrate import calibrate_group, select_map


def test_held_days_score_independent_labels_and_refit_uses_both_halves():
    # Each probability occurs 30 times per half. B reverses A's class frequencies.
    p = np.repeat([[.6, .3, .1], [.1, .3, .6]], 30, axis=0)
    a = np.repeat([0, 1, 2, 0, 1, 2], [18, 9, 3, 3, 9, 18])
    b = a[::-1]
    maps, metrics = calibrate_group([(1, 'mid', True, a, p), (1, 'mid', False, b, p)], 'mid')
    expected = np.square(p - np.eye(3)[b]).sum(axis=1).mean()
    assert metrics['pre'] == pytest.approx(expected)
    assert metrics['post'] == pytest.approx(expected, abs=1e-3)
    assert metrics['classes']['no_fill']['candidates']['isotonic'] == pytest.approx(
        np.mean((p[:, 0] - (b == 0)) ** 2))
    # The refit on A+B sees identical frequencies at both scores.
    frozen = calibrate(p, 'mid', {'mid': maps})
    np.testing.assert_allclose(frozen, np.tile([.35, .30, .35], (60, 1)), atol=1e-3)


def test_brier_selects_isotonic_for_plateaus_and_platt_for_extrapolation():
    p = np.repeat([.1, .4, .6, .9], 100)
    y = np.repeat([0, 1] * 4, [90, 10, 90, 10, 10, 90, 10, 90])
    held_p = np.repeat([.2, .3, .7, .8], 100)
    held_y = np.repeat([0, 1] * 4, [89, 11, 91, 9, 9, 91, 11, 89])
    iso, scores = select_map(y, p, held_y, held_p)
    assert iso['method'] == 'isotonic'
    assert scores['isotonic'] < scores['platt']
    platt, scores = select_map(y, p, np.array([0, 1]), np.array([.001, .999]))
    assert platt['method'] == 'platt'
    assert scores['platt'] < scores['isotonic']


def test_low_uses_pooled_and_normalizes_each_row():
    pooled = {name: dict(method='isotonic', x=[.1, .9], y=[0, .8]) for name in CLASSES}
    pooled['no_fill'] = dict(method='platt', slope=0, intercept=0)
    p = calibrate([[1, 0, 0], [0, .5, .5]], 'low', {'pooled': pooled})
    np.testing.assert_allclose(p, [[1, 0, 0], [5/13, 4/13, 4/13]])
    np.testing.assert_allclose(p.sum(axis=1), 1)
    assert ((p >= 0) & (p <= 1)).all()


def test_frozen_boundaries_include_upper_endpoint():
    assert frozen_regimes([None, np.nan, 1, 1.01, 2, 2.01], [1, 2]) == [
        None, None, 'low', 'mid', 'mid', 'high']


@pytest.mark.parametrize('tamper', ['checkpoint', 'calibration'])
def test_verify_artifacts_before_loading(tmp_path, tamper):
    manifest = {}
    for key in ('checkpoint', 'calibration'):
        path = tmp_path / key
        path.write_bytes(b'original')
        manifest[key] = artifact(path)
    path = tmp_path / 'manifest.json'
    path.write_text(json.dumps(manifest))
    assert load_manifest(path) == manifest
    (tmp_path / tamper).write_bytes(b'modified')
    with pytest.raises(ValueError, match=tamper):
        load_manifest(path)
