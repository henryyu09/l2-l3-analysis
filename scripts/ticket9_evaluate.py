"""Run with python -m scripts.ticket9_evaluate from the repo root."""

from collections import Counter
import json
from pathlib import Path
from time import monotonic

import numpy as np
import polars as pl

from qsim.esu24_eval import assert_fold_day_order, assert_no_window_overlap
from qsim.ticket9_eval import OFI, fit, mirror, outcomes, score_sums, spawn_ofi
from scripts.esu24_evaluate import CHUNK_ROWS, TRAIN_STRIDE, day_paths, feature_columns_for

OUT = Path('results/ticket9')
SIDES = ('BID', 'ASK')
FILL, TOX, DMID = ('filled_1000000000ns', 'toxic_1000000000ns', 'dmid_1000000000ns')


def read_day(path, side, columns, pooled, training):
    need = ['side', 'timestamp_ns', 'is_sunday_evening', FILL, TOX, DMID]
    need += [name for name in columns if name not in OFI]
    if OFI[0] in columns:
        need += [f'{s}_px_{i:02d}' for s in ('bid', 'ask') for i in range(10)]
    day = (pl.scan_parquet(path).select(need)
           .filter((pl.col('side') == side) & (pl.col('is_sunday_evening') == 0))
           .collect().sort('timestamp_ns'))
    if OFI[0] in columns:
        day = day.hstack(spawn_ofi(day))
    if training:
        day = day.gather_every(TRAIN_STRIDE)
    x = day.select(columns)
    if pooled and side == 'ASK':
        x = mirror(x)
    y = outcomes(day[FILL].to_numpy(), day[TOX].to_numpy())
    adverse = day[DMID].to_numpy() * (-1 if side == 'BID' else 1)
    return x.cast(pl.Float32 if training else pl.Float64).to_numpy(), y, adverse


def training_set(paths, fold, sides, columns):
    assert_fold_day_order(fold['train_days'], fold['purge_days'], fold['val_days'])
    assert_no_window_overlap([fold['train_max_ts']], fold['val_min_ts'])
    xs, ys, counts = [], [], {}
    for side in sides:
        count = Counter()
        for day in fold['train_days']:
            x, y, _ = read_day(paths[day], side, columns, len(sides) == 2, True)
            xs.append(x)
            ys.append(y)
            count.update(train_rows=len(y), train_censored=int((y < 0).sum()))
        counts[side] = count
    return np.concatenate(xs), np.concatenate(ys), counts


def evaluate(paths, folds, columns, forms, pooled=False):
    rows = []
    times = {}
    for fold in folds:
        for sides in ([SIDES] if pooled else [('BID',), ('ASK',)]):
            start = monotonic()
            X, y, counts = training_set(paths, fold, sides, columns)
            models = {}
            for form in forms:
                t = monotonic()
                models[form] = fit(form, X, y)
                elapsed = monotonic() - t
                print(f"fold {fold['fold']} {sides} {form} fit {elapsed:.2f}s", flush=True)
                if len(forms) > 1 and form not in times:
                    times[form] = elapsed
                    # Two sides, scaled by train days. Allow a further two passes
                    # at the slower LR cost plus 25% for OFI and 40 min for I/O/scoring.
                    scale = 2 * sum(len(f['train_days']) for f in folds) / len(folds[0]['train_days'])
                    slower = max(times['product'], times.get('joint', 0))
                    projected = 2400 + scale * (sum(times.values()) + 2.5 * slower)
                    print(f'Projected total {projected:.0f}s', flush=True)
                    if projected > 10800:
                        raise SystemExit('Projection exceeds three hours')
            del X, y
            for side in sides:
                sums = {form: Counter() for form in forms}
                for day in fold['val_days']:
                    x, labels, adverse = read_day(paths[day], side, columns, pooled, False)
                    counts[side]['val_censored'] += int((labels < 0).sum())
                    for i in range(0, len(x), CHUNK_ROWS):
                        chunk = slice(i, i + CHUNK_ROWS)
                        known = labels[chunk] >= 0
                        features = x[chunk][known]
                        for form, predict in models.items():
                            sums[form].update(score_sums(labels[chunk][known], predict(features), adverse[chunk][known]))
                    del x, features
                for form, metrics in sums.items():
                    rows.append(dict(form=form, pooling='mirror' if pooled else 'separate',
                                     ofi=OFI[0] in columns, fold=fold['fold'], side=side,
                                     **counts[side], **metrics))
                    print(form, side, metrics['brier'] / metrics['n'], flush=True)
            print(f'Block {monotonic() - start:.1f}s', flush=True)
    return rows


def summary(rows):
    raw = pl.DataFrame(rows).cast({'fold': pl.String})
    keys = ['form', 'pooling', 'ofi', 'fold', 'side']
    both = raw.group_by(keys[:-1]).agg(pl.exclude(keys).sum()).with_columns(side=pl.lit('both'))
    by_fold = pl.concat([raw, both.select(raw.columns)])
    overall = by_fold.group_by(keys[:3] + ['side']).agg(pl.exclude(keys).sum()).with_columns(fold=pl.lit('all'))
    return (pl.concat([by_fold, overall.select(raw.columns)])
            .with_columns(pl.col('brier', 'fill_brier', 'toxic_fill_brier') / pl.col('n'),
                          pl.col('markout') / pl.col('filled')).sort(keys))


def main():
    start = monotonic()
    OUT.mkdir(exist_ok=True)
    protocol = json.loads(Path('results/esu24/evaluation_summary.json').read_text())
    folds = protocol['folds']
    _, paths = day_paths()
    columns = feature_columns_for(next(iter(paths.values())))
    assert columns == protocol['feature_columns'] and TRAIN_STRIDE == protocol['train_stride']
    rows = evaluate(paths, folds, columns, ['product', 'joint', 'gbt'])
    table = summary(rows)
    table.write_csv(OUT / 'scores.csv')
    overall = table.filter((pl.col('fold') == 'all') & (pl.col('side') == 'both'))
    scores = dict(zip(overall['form'], overall['brier']))
    winner = 'joint' if scores['joint'] < scores['product'] else 'product'
    mirrored = evaluate(paths, folds, columns, [winner], pooled=True)
    rows.extend(mirrored)
    summary(rows).write_csv(OUT / 'scores.csv')
    mirror_score = summary(mirrored).filter((pl.col('fold') == 'all') & (pl.col('side') == 'both'))['brier'].item()
    pooled = mirror_score - scores[winner] < 0.001
    rows.extend(evaluate(paths, folds, columns + OFI, [winner], pooled=pooled))
    summary(rows).write_csv(OUT / 'scores.csv')
    print(f'Total {monotonic() - start:.1f}s')


if __name__ == '__main__':
    main()
