"""One-shot join and evaluation. Never feed these diagnostics to prediction."""

import json
from time import monotonic

import numpy as np
import polars as pl
from sklearn.metrics import roc_auc_score

from qsim.esu24_eval import calibration_slope_intercept, reliability_bins
from qsim.ticket9_eval import outcomes
from scripts.ticket12_predict import FROZEN, KEYS, PREDICTIONS, PROBS, RAW, SESSION, STEPS

FILL = 'filled_1000000000ns'
TOX = 'toxic_1000000000ns'
REGIMES = ('low', 'mid', 'high', 'unassigned')


def join_day(session, predictions):
    labels = pl.read_parquet(session, columns=KEYS + [FILL, TOX]).sort('timestamp_ns')
    eligible = labels.filter(pl.int_range(pl.len()).over('side') >= STEPS)
    pred = pl.read_parquet(predictions)
    if pred.columns != KEYS + ['regime'] + PROBS + RAW or len(pred) != len(eligible):
        raise ValueError('Prediction schema or endpoint count mismatch')
    if pred['regime'].n_unique() != 1 or pred['regime'][0] not in REGIMES:
        raise ValueError('Invalid regime')
    joined = pred.join(eligible, on=KEYS, validate='1:1')
    if len(joined) != len(pred) or joined[FILL].null_count():
        raise ValueError('Incomplete prediction join')
    for cols in (PROBS, RAW):
        p = joined.select(cols).to_numpy()
        if not ((0 <= p) & (p <= 1)).all() or not np.allclose(p.sum(1), 1, rtol=1e-6):
            raise ValueError('Invalid probabilities')
    y = outcomes(joined[FILL].to_numpy(), joined[TOX].to_numpy())
    keep = y >= 0
    return (joined['trading_day'][0], joined['regime'][0], len(labels), len(labels) - len(pred),
            int((~keep).sum()), y[keep], joined.select(PROBS).to_numpy()[keep])


def climatology(y, prior=None):
    rates = np.bincount(y, minlength=3) / len(y)
    p = rates if prior is None else prior
    return float(1 + p @ p - 2 * (rates @ p))


def gates(brier, baseline, slope):
    return bool(brier < baseline), bool(slope is not None and 0.8 <= slope <= 1.25)


def joint(y, p):
    return float(sum(np.mean((p[:, i] - (y == i)) ** 2) for i in range(3)))


def diagnostics(y, p):
    result = {}
    for i, name in enumerate(['no_fill', 'benign', 'toxic', 'fill']):
        actual, prob = (y == i, p[:, i]) if i < 3 else (y != 0, 1 - p[:, 0])
        slope, intercept = calibration_slope_intercept(actual, prob)
        auc = roc_auc_score(actual, prob) if actual.any() and not actual.all() else None
        result[name] = dict(slope=slope if np.isfinite(slope) else None,
                            intercept=intercept if np.isfinite(intercept) else None, auc=auc,
                            brier=float(np.mean((prob - actual) ** 2)))
    return dict(n=len(y), brier=joint(y, p), classes=result)


def evaluate(days, prior):
    daily = []
    for day, regime, rows, short, censored, y, p in days:
        if rows != short + censored + len(y):
            raise ValueError('Endpoint reconciliation failed')
        daily.append(dict(day=day, regime=regime, rows=rows, short=short, censored=censored,
                          n=len(y), brier=joint(y, p)))
    y = np.concatenate([d[-2] for d in days])
    p = np.concatenate([d[-1] for d in days])
    pooled = diagnostics(y, p)
    baseline = climatology(y)
    verdict = gates(pooled['brier'], baseline, pooled['classes']['toxic']['slope'])
    bins = reliability_bins(y == 2, p[:, 2])
    for row in bins:
        if not row['count']:
            row.update(mean_predicted=None, observed_rate=None)
    groups = {}
    for regime in REGIMES:
        group = [d for d in days if d[1] == regime]
        groups[regime] = diagnostics(np.concatenate([d[-2] for d in group]),
                                     np.concatenate([d[-1] for d in group])) if group else None
    regular = [r for r in daily if r['day'] != 20250217]
    without = sum(r['brier'] * r['n'] for r in regular) / sum(r['n'] for r in regular)
    return dict(pooled=pooled, counts=np.bincount(y, minlength=3).tolist(), bear=baseline,
                esu24=climatology(y, prior), gates=verdict, reliability=bins, regimes=groups,
                daily=daily, without_holiday=without)


def main():
    start = monotonic()
    counts = json.loads((FROZEN / 'manifest.json').read_text())['held_half']['counts']
    prior = np.sum(list(counts.values()), axis=0)
    names = [f'day_{i}.parquet' for i in range(1, 19)]
    for folder in (SESSION, PREDICTIONS):
        if {f.name for f in folder.glob('day_*.parquet')} != set(names):
            raise ValueError('Missing or extra day files')
    output = PREDICTIONS / 'score.json'
    if output.exists():
        raise FileExistsError('One-shot evaluation already started')
    days = [join_day(SESSION / name, PREDICTIONS / name) for name in names]
    if [d[0] for d in days] != sorted(set(d[0] for d in days)):
        raise ValueError('Days out of order or duplicated')
    with output.open('x') as destination:
        result = evaluate(days, prior / prior.sum())
        result['seconds'] = monotonic() - start
        json.dump(result, destination, indent=2, allow_nan=False)
    print(output, result['seconds'])


if __name__ == '__main__':
    main()
