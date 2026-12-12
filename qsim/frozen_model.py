"""Apply the frozen ESU24 regime rule and one-vs-rest TCN calibration."""

import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.special import expit, logit

from qsim.esu24_eval import assign_regime

CLASSES = ('no_fill', 'benign_fill', 'toxic_fill')


def frozen_regimes(trailing_rv, thresholds):
    """Use prior-day trailing RV, not the current day's realized volatility."""
    return [assign_regime(value, thresholds) for value in trailing_rv]


def apply_map(p, mapping):
    p = np.asarray(p, dtype=float)
    if mapping['method'] == 'platt':
        return expit(mapping['slope'] * logit(np.clip(p, 1e-9, 1 - 1e-9)) + mapping['intercept'])
    if mapping['method'] == 'isotonic':
        return np.interp(p, mapping['x'], mapping['y'])
    raise ValueError('Unknown calibration method')


def calibrate(probabilities, regime, maps):
    """Calibrate one day of three-column predictions in CLASSES order."""
    p = np.asarray(probabilities, dtype=float)
    if p.ndim != 2 or p.shape[1] != len(CLASSES) or not np.isfinite(p).all():
        raise ValueError('Expected finite N x 3 probabilities')
    selected = maps['pooled' if regime == 'low' else regime]
    out = np.column_stack([apply_map(p[:, i], selected[name]) for i, name in enumerate(CLASSES)])
    mass = out.sum(axis=1, keepdims=True)
    if np.any(mass <= 0):
        raise ValueError('Calibration produced zero probability mass')
    return out / mass


def artifact(path):
    data = path.read_bytes()
    return dict(file=path.name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def load_manifest(path):
    """Verify both local artifacts against a trusted manifest before use."""
    path = Path(path)
    manifest = json.loads(path.read_text())
    for key in ('checkpoint', 'calibration'):
        expected = manifest[key]
        if artifact(path.parent / expected['file']) != expected:
            raise ValueError(f'{key} size or SHA-256 mismatch')
    return manifest
