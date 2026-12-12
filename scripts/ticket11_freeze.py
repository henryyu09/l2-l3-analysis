"""Freeze the ESU24 TCN from Ticket 10's local mirrored cache and saved OOF rows."""

import argparse
from importlib.metadata import version
import json
import platform
from pathlib import Path
from statistics import median
from time import monotonic

import numpy as np
import polars as pl
import torch
from sklearn.preprocessing import StandardScaler

from qsim.esu24_eval import TRAILING_RV_WINDOW_DAYS, regime_thresholds, trailing_realized_vol
from qsim.frozen_model import CLASSES, artifact, calibrate, load_manifest
from qsim.ticket10_seq import STEPS, load_checkpoint, save_checkpoint, tcn_classifier, windows
from qsim.ticket9_eval import OFI, score_sums
from scripts.ticket11_calibrate import calibration
from scripts.ticket10_evaluate import (BATCH, CACHE, OUT, TRAIN_STRIDE, blocks, day_paths,
                                       prepare, validation_regimes)

FROZEN = Path('results/frozen')
CHECKPOINT = FROZEN / 'tcn-final.pt'


def oof_rows(folds):
    regimes = validation_regimes()
    days = sorted(day for fold in folds for day in fold['val_days'])
    if len(days) != len(set(days)):
        raise ValueError('Repeated validation day')
    fit_days = set(days[::2])
    scores = pl.read_csv(OUT / 'scores.csv').filter(pl.col('model') == 'TCN')
    rows = []
    total = n = 0
    for fold in folds:
        number = fold['fold']
        p = np.load(CACHE / f'TCN-{number}.npy', mmap_mode='r')
        start = 0
        for day, _, _, _, y, adverse, *_ in blocks(fold['val_days'], 1):
            pred = p[start:start + len(y)]
            total += score_sums(y, pred, adverse)['brier']
            rows.append((number, regimes[day], day in fit_days, y, pred))
            start += len(y)
        if start != len(p):
            raise ValueError(f'Fold {number} prediction count mismatch')
        n += start
    ref = scores.filter((pl.col('fold') == 'all') & (pl.col('regime') == 'all')).row(0, named=True)
    if n != ref['n'] or abs(total / n - ref['brier']) > 5e-9 or round(total / n, 6) != 0.358789:
        raise ValueError(f'OOF mismatch: {n} endpoints, Brier {total / n}')
    print('OOF', n, total / n, 'delta', total / n - ref['brier'])
    return rows


def train():
    epochs = pl.read_csv(OUT / 'epochs.csv').filter(pl.col('model') == 'TCN')
    best = [part.sort('tail_brier')['epoch'][0] for part in epochs.sort('fold').partition_by('fold')]
    duration = median(best)
    print('TCN best epochs', best, 'fixed duration', duration)
    start = monotonic()
    torch.set_num_threads(4)
    torch.manual_seed(42)
    _, paths = day_paths()
    days = sorted(paths)
    scaler = StandardScaler()
    rows = eligible = short = censored = 0
    for _, _, x, idx, _, _, skipped, unknown in blocks(days, TRAIN_STRIDE):
        scaler.partial_fit(x[idx])
        rows += len(x)
        eligible += len(idx)
        short += skipped
        censored += unknown
    mean = scaler.mean_.astype(np.float32)
    scale = scaler.scale_.astype(np.float32)
    model = tcn_classifier()
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.002)
    for epoch in range(1, duration + 1):
        rng = np.random.default_rng(42 + epoch)
        for _, _, x, idx, y, *_ in blocks(rng.permutation(days), TRAIN_STRIDE):
            z = (x - mean) / scale
            z[np.isnan(z)] = 0
            order = rng.permutation(len(y))
            for i in range(0, len(order), BATCH):
                take = order[i:i+BATCH]
                optimizer.zero_grad()
                logits = model(torch.from_numpy(windows(z, idx[take])))
                loss = torch.nn.functional.cross_entropy(logits, torch.LongTensor(y[take]))
                loss.backward()
                optimizer.step()
        print('epoch', epoch, monotonic() - start)
    record = dict(seed=42, batch_size=BATCH, optimizer='AdamW', lr=0.002, loss='cross_entropy',
                  stride=TRAIN_STRIDE, days=len(days), rows_after_sunday_filter=rows,
                  short=short, censored=censored, endpoints=eligible, fold_best_epochs=best,
                  epoch_rule='median TCN training-tail Brier minimizer, no early stopping',
                  epochs=duration, wall_seconds=monotonic() - start)
    save_checkpoint(CHECKPOINT, dict(model=model.state_dict(), mean=torch.from_numpy(mean),
                                     scale=torch.from_numpy(scale), training=record))
    print(record)


def export(maps, metrics):
    protocol = json.loads(Path('results/esu24/evaluation_summary.json').read_text())
    accounting, paths = day_paths()
    days = sorted(paths)
    if days != protocol['trading_days'] or len(days) != 63:
        raise ValueError('ESU24 accounting and RV dates must cover the same 63 days')
    rv = trailing_realized_vol([protocol['daily_rv_ticks'][str(d)] for d in days])
    thresholds = regime_thresholds(dict(zip(days, rv)), days)
    features = protocol['feature_columns'] + OFI
    state = load_checkpoint(CHECKPOINT)
    model = tcn_classifier()
    model.load_state_dict(state['model'])
    model.eval()
    with torch.no_grad():
        raw = model(torch.zeros(1, STEPS, len(features))).softmax(1).numpy()
    for regime in ('low', 'mid', 'high'):
        np.testing.assert_allclose(calibrate(raw, regime, maps).sum(axis=1), 1)
    path = FROZEN / 'calibration.json'
    path.write_text(json.dumps(maps, allow_nan=False) + '\n')
    metrics['regime_weighted'] = {
        stage: sum(metrics[r]['held_rows'] * metrics[r][stage] for r in ('mid', 'high'))
        / metrics['pooled']['held_rows'] for stage in ('pre', 'post')}
    manifest = dict(
        checkpoint=artifact(CHECKPOINT), calibration=artifact(path),
        architecture=dict(model='qsim.ticket10_seq.tcn_classifier', channels=24, kernel=2,
                          dilations=[1, 2, 4, 8, 16, 32], residual='GELU', left_pad=14,
                          head='linear to three logits, softmax', sequence_length=STEPS),
        features=features, normalization='float32 (x - checkpoint.mean) / checkpoint.scale, NaN to zero',
        mirror='qsim/ticket9_eval.py:mirror on ASK, pooled without side indicator',
        ofi='qsim/ticket9_eval.py:spawn_ofi per day and side before stride and mirror',
        history='Require 50 prior same-day same-side spawns. Window includes endpoint.',
        outcomes=dict(classes=CLASSES, fill_seconds=1, adverse_seconds=1,
                      toxic='adverse mid move >= 1 tick-quarter', unknown_toxicity='exclude filled endpoint'),
        training=state['training'],
        dataset=dict(path='results/esu24_session', rows=accounting['output_rows'].sum(),
                     first_day=days[0], last_day=days[-1], holidays=True, sunday_evenings=False),
        regime=dict(thresholds=thresholds, window_prior_days=TRAILING_RV_WINDOW_DAYS,
                    finite_days=int(np.isfinite(rv).sum()), quantiles=[1/3, 2/3],
                    units='ticks from stored midprice_tq (points x 4)',
                    rule='qsim.esu24_eval.assign_regime, upper boundaries inclusive'),
        low_fallback='No low OOF days. Use pooled maps for all low days.',
        calibration_protocol='Alternate OOF days A/B. Fit A, choose binary Brier on B, normalize by row sum. Refit all OOF.',
        held_half=metrics,
        dependencies=dict(python=platform.python_version(), **{name: version(name) for name in
                          ('torch', 'numpy', 'polars', 'scipy', 'scikit-learn', 'pyarrow')}))
    path = FROZEN / 'manifest.json'
    path.write_text(json.dumps(manifest, indent=2, allow_nan=False) + '\n')
    load_manifest(path)
    print('thresholds', thresholds, 'manifest', artifact(path))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--train', action='store_true', help='Fit the final checkpoint instead of reusing it')
    args = parser.parse_args()
    rows = oof_rows(prepare())
    if args.train:
        train()
    export(*calibration(rows))
