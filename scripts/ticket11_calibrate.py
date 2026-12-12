"""Select maps on alternate OOF days, score held days, then refit for deployment."""

import numpy as np
from sklearn.isotonic import IsotonicRegression

from qsim.esu24_eval import calibration_slope_intercept, reliability_bins
from qsim.frozen_model import CLASSES, apply_map, calibrate


def fit_map(method, y, p):
    if method == 'platt':
        slope, intercept = calibration_slope_intercept(y, p)
        if not np.isfinite([slope, intercept]).all():
            raise ValueError('Insufficient data for Platt fit')
        return dict(method=method, slope=slope, intercept=intercept)
    fit = IsotonicRegression(out_of_bounds='clip').fit(p.astype(float), y)
    return dict(method=method, x=fit.X_thresholds_.tolist(), y=fit.y_thresholds_.tolist())


def select_map(y_fit, p_fit, y_held, p_held):
    candidates = {method: fit_map(method, y_fit, p_fit) for method in ('platt', 'isotonic')}
    scores = {method: float(np.mean((apply_map(p_held, mapping) - y_held) ** 2))
              for method, mapping in candidates.items()}
    return candidates[min(scores, key=scores.get)], scores


def diagnostics(y, p):
    slope, intercept = calibration_slope_intercept(y, p)
    bins = reliability_bins(y, p)
    ece = sum(b['count'] * abs(b['mean_predicted'] - b['observed_rate'])
              for b in bins if b['count']) / len(y)
    return dict(brier=float(np.mean((p.astype(float) - y) ** 2)), slope=slope,
                intercept=intercept, ece=ece, mean=float(p.mean(dtype=float)))


def calibrate_group(rows, regime):
    def split(fit):
        parts = [(y, p) for _, r, a, y, p in rows if a == fit and regime in (r, 'pooled')]
        return map(np.concatenate, zip(*parts))

    ya, pa = split(True)
    yb, pb = split(False)
    metrics = dict(fit_rows=len(ya), held_rows=len(yb), classes={})
    selected = {}
    for i, name in enumerate(CLASSES):
        selected[name], scores = select_map(ya == i, pa[:, i], yb == i, pb[:, i])
        metrics['classes'][name] = dict(method=selected[name]['method'], candidates=scores,
                                        observed=float(np.mean(yb == i)))
    post = calibrate(pb, regime, {regime: selected})
    for stage, p in [('pre', pb), ('post', post)]:
        for i, name in enumerate(CLASSES):
            metrics['classes'][name][stage] = diagnostics(yb == i, p[:, i])
        metrics[stage] = sum(c[stage]['brier'] for c in metrics['classes'].values())
    print(regime, metrics['held_rows'], metrics['pre'], metrics['post'])
    maps = {}
    for i, name in enumerate(CLASSES):
        maps[name] = fit_map(selected[name]['method'], np.concatenate((ya == i, yb == i)),
                             np.concatenate((pa[:, i], pb[:, i])))
    return maps, metrics


def calibration(rows):
    counts = {}
    for fold, regime, _, y, _ in rows:
        group = counts.setdefault(f'{fold}-{regime}', np.zeros(3, dtype=int))
        group += np.bincount(y, minlength=3)
    maps = {}
    metrics = {'counts': {key: value.tolist() for key, value in counts.items()}}
    for regime in ('mid', 'high', 'pooled'):
        maps[regime], metrics[regime] = calibrate_group(rows, regime)
    return maps, metrics
