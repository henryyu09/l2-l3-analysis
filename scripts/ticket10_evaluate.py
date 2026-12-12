"""Evaluate paired ESU24 joint models. Run from the repository root."""

import copy
import json
from pathlib import Path
import signal
import time
from time import monotonic

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingClassifier

from qsim.esu24_eval import (assert_fold_day_order, assert_no_window_overlap,
                             calibration_slope_intercept, reliability_bins)
from qsim.ticket10_seq import endpoints
from qsim.ticket9_eval import OFI, score_sums
from scripts.esu24_evaluate import TRAIN_STRIDE, day_paths, feature_columns_for
from scripts.ticket9_evaluate import SIDES, read_day

OUT = Path('results/ticket10')
CACHE = OUT / 'cache'
CHECKPOINTS = OUT / 'checkpoints'
BUDGET = 4 * 3600
EPOCHS = 6
BATCH = 1024


def prepare():
    protocol = json.loads(Path('results/esu24/evaluation_summary.json').read_text())
    _, paths = day_paths()
    columns = feature_columns_for(next(iter(paths.values())))
    assert columns == protocol['feature_columns'] and TRAIN_STRIDE == protocol['train_stride']
    for fold in protocol['folds']:
        assert_fold_day_order(fold['train_days'], fold['purge_days'], fold['val_days'])
        assert_no_window_overlap([fold['train_max_ts']], fold['val_min_ts'])
    CACHE.mkdir(parents=True, exist_ok=True)
    for day, path in sorted(paths.items()):
        for side in SIDES:
            base = CACHE / f'{day}-{side}'
            if base.with_suffix('.npz').exists():
                continue
            x, y, adverse = read_day(path, side, columns + OFI, pooled=True, training=False)
            np.save(base, np.ascontiguousarray(x, dtype=np.float32))
            temp = base.with_suffix('.tmp.npz')
            np.savez(temp, y=y, adverse=adverse)
            temp.replace(base.with_suffix('.npz'))
            del x
            print('prepared', day, side, len(y))
    return protocol['folds']


def blocks(days, stride):
    for day in days:
        for side in SIDES:
            base = CACHE / f'{day}-{side}'
            x = np.load(base.with_suffix('.npy'), mmap_mode='r')
            with np.load(base.with_suffix('.npz')) as labels:
                y = labels['y']
                idx, short, censored = endpoints(y, stride)
                yield day, side, x, idx, y[idx], labels['adverse'][idx], short, censored


def tabular(days):
    xs, ys = [], []
    for _, _, x, idx, y, *_ in blocks(days, TRAIN_STRIDE):
        xs.append(x[idx])
        ys.append(y)
    return np.concatenate(xs), np.concatenate(ys)


def evaluate(fold, name, predict):
    path = CACHE / f"{name}-{fold['fold']}.npy"
    predictions = []
    total = n = 0
    start = monotonic()
    for day, side, x, idx, y, adverse, *_ in blocks(fold['val_days'], 1):
        p = predict(x, idx)
        predictions.append(p)
        total += score_sums(y, p, adverse)['brier']
        n += len(y)
        print(name, fold['fold'], day, side, n, total / n, monotonic() - start)
    temp = path.with_suffix('.tmp.npy')
    np.save(temp, np.concatenate(predictions))
    temp.replace(path)
    return total / n, monotonic() - start


def bar(fold):
    start = monotonic()
    train = fold['train_days']
    x, y = tabular(train[:-1])
    tail, labels = tabular(train[-1:])
    model = HistGradientBoostingClassifier(random_state=42, early_stopping=True)
    model.fit(x, y, X_val=tail, y_val=labels)
    del x, y, tail, labels
    fit = monotonic() - start
    print('GBT fit', fold['fold'], model.n_iter_, fit)
    score, inference = evaluate(fold, 'GBT', lambda x, idx: model.predict_proba(x[idx]))
    return dict(model='GBT', fold=fold['fold'], iterations=model.n_iter_, fit_s=fit,
                inference_s=inference, brier=score)


def start_clock():
    clock = CACHE / 'start'
    if not clock.exists():
        clock.write_text(str(time.time()))
    remaining = float(clock.read_text()) + BUDGET - time.time()
    if remaining <= 1:
        raise SystemExit('Four-hour budget exhausted')
    signal.alarm(int(remaining))


def run_once(fold, name, train):
    record = CACHE / f"{name}-{fold['fold']}.json"
    if not record.exists():
        result = train(fold)
        temp = record.with_suffix('.tmp')
        temp.write_text(json.dumps(result))
        temp.replace(record)
    result = json.loads(record.read_text())
    print(result)
    return result


def standardizer(days):
    from sklearn.preprocessing import StandardScaler

    scaler = StandardScaler()
    for _, _, x, idx, *_ in blocks(days, TRAIN_STRIDE):
        scaler.partial_fit(x[idx])
    mean = scaler.mean_.astype(np.float32)
    scale = scaler.scale_.astype(np.float32)

    def normalize(x):
        z = x - mean
        z /= scale
        z[np.isnan(z)] = 0
        return z

    return normalize


def reservoir(fold):
    from qsim.ticket10_seq import EchoState

    start = monotonic()
    train = fold['train_days']
    normalize = standardizer(train)
    model = EchoState(115)
    xs, ys = [], []
    for _, _, x, idx, y, *_ in blocks(train, TRAIN_STRIDE):
        xs.append(model.states(normalize(x), idx))
        ys.append(y)
    model.readout.fit(np.concatenate(xs), np.concatenate(ys))
    fit = monotonic() - start
    print('ESN fit', fold['fold'], fit)
    score, inference = evaluate(fold, 'ESN', lambda x, idx: model.readout.predict_proba(
        model.states(normalize(x), idx)))
    return dict(model='ESN', fold=fold['fold'], iterations=int(model.readout.n_iter_[0]),
                fit_s=fit, inference_s=inference, brier=score)


def neural(fold, name):
    import torch
    from qsim.ticket10_seq import gru_classifier, load_checkpoint, save_checkpoint, tcn_classifier, windows

    start = monotonic()
    torch.set_num_threads(4)
    torch.manual_seed(42)
    number = fold['fold']
    train, tail = fold['train_days'][:-1], fold['train_days'][-1:]
    normalize = standardizer(train)
    model = {'GRU': gru_classifier, 'TCN': tcn_classifier}[name]()
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.002)
    path = CHECKPOINTS / f'{name.lower()}-{number}.pt'
    state = dict(epoch=0, best_epoch=0, best_loss=float('inf'), history=[])
    if path.exists():
        state = load_checkpoint(path)
        model.load_state_dict(state['model'])
        optimizer.load_state_dict(state['optimizer'])

    def logits(z, idx):
        return model(torch.from_numpy(windows(z, idx)))

    @torch.no_grad()
    def predict(x, idx):
        z = normalize(x)
        return np.concatenate([logits(z, idx[i:i+BATCH]).softmax(1).numpy()
                               for i in range(0, len(idx), BATCH)])

    for epoch in range(state['epoch'] + 1, EPOCHS + 1):
        if state['epoch'] - state['best_epoch'] >= 2:
            break
        t = monotonic()
        rng = np.random.default_rng(42 + epoch)
        model.train()
        for _, _, x, idx, y, *_ in blocks(rng.permutation(train), TRAIN_STRIDE):
            z = normalize(x)
            order = rng.permutation(len(y))
            for i in range(0, len(order), BATCH):
                take = order[i:i+BATCH]
                optimizer.zero_grad()
                loss = torch.nn.functional.cross_entropy(logits(z, idx[take]), torch.LongTensor(y[take]))
                loss.backward()
                optimizer.step()
        model.eval()
        n = total = 0
        for _, _, x, idx, y, *_ in blocks(tail, TRAIN_STRIDE):
            total += np.square(predict(x, idx) - np.eye(3)[y]).sum()
            n += len(y)
        total = float(total)
        if total / n < state['best_loss']:
            state.update(best_loss=total / n, best_epoch=epoch, best=copy.deepcopy(model.state_dict()))
        state['history'].append(dict(model=name, fold=number, epoch=epoch, tail_brier=total / n,
                                     epoch_s=monotonic() - t))
        state.update(epoch=epoch, model=model.state_dict(), optimizer=optimizer.state_dict())
        save_checkpoint(path, state)
        print('checkpoint', path, state['history'][-1])
    model.load_state_dict(state['best'])
    model.eval()
    fit = monotonic() - start
    score, inference = evaluate(fold, name, predict)
    return dict(model=name, fold=number, iterations=state['epoch'], best_epoch=state['best_epoch'],
                fit_s=fit, inference_s=inference, brier=score)


def validation_regimes():
    table = pl.read_csv('results/esu24/regime_by_day.csv')
    return dict(zip(table['trading_day'], table['regime']))


def population(folds):
    regimes = validation_regimes()
    counts = []
    for fold in folds:
        for split, stride in [('train', TRAIN_STRIDE), ('val', 1)]:
            for day, side, _, _, y, _, short, censored in blocks(fold[split + '_days'], stride):
                counts.append(dict(fold=fold['fold'], split=split, day=day, side=side,
                                   regime=regimes[day] if split == 'val' else None,
                                   n=len(y), short=short, censored=censored))
    table = pl.DataFrame(counts)
    table.write_csv(OUT / 'population.csv')
    return table


def summarize(folds, name):
    """Pool predictions, not fold-level coefficients or probability-bin means."""
    regimes = validation_regimes()
    scores, bins = [], []
    parts = []
    for fold in folds:
        number = fold['fold']
        p = np.load(CACHE / f'{name}-{number}.npy', mmap_mode='r')
        start = 0
        for day, _, _, _, y, adverse, *_ in blocks(fold['val_days'], 1):
            parts.append((str(number), regimes[day], y, p[start:start+len(y)], adverse))
            start += len(y)
        assert start == len(p)
    groups = [str(f['fold']) for f in folds]
    if len(folds) == 3:
        # Put the string key first for CSV readers with bounded type inference.
        groups.insert(0, 'all')
    for number in groups:
        for regime in ('all', 'mid', 'high'):
            selected = [(y, p, a) for f, r, y, p, a in parts
                        if number in ('all', f) and regime in ('all', r)]
            if not selected:
                continue
            y, p, adverse = map(np.concatenate, zip(*selected))
            keys = dict(model=name, fold=number, regime=regime)
            row = score_sums(y, p, adverse)
            for metric in ('brier', 'fill_brier', 'toxic_fill_brier'):
                row[metric] /= len(y)
            row['markout'] /= row['filled']
            for target, labels, prob in [('fill', y > 0, 1. - p[:, 0]), ('toxic_fill', y == 2, p[:, 2])]:
                slope, intercept = calibration_slope_intercept(labels, prob)
                row[target + '_slope'] = slope
                row[target + '_intercept'] = intercept
                bins.extend(dict(**keys, target=target, **b) for b in reliability_bins(labels, prob))
            print(keys, row['brier'])
            scores.append(dict(**keys, **row))
    return scores, bins


def project(screen, table):
    # Include actual time spent on the comparators. Budget all six epochs in
    # each remaining fold even if early stopping shortened the screen.
    def ratio(split):
        rows = table.filter(pl.col('split') == split)
        return rows.filter(pl.col('fold') > 1)['n'].sum() / rows.filter(pl.col('fold') == 1)['n'].sum()

    elapsed = time.time() - float((CACHE / 'start').read_text())
    training = screen['fit_s'] * EPOCHS / screen['iterations'] * ratio('train')
    validation = screen['inference_s'] * ratio('val')
    projected = elapsed + training + validation
    print('Screen elapsed, remaining train, remaining validation, projected total (s):',
          elapsed, training, validation, projected)
    return projected


def export(folds):
    from qsim.ticket10_seq import load_checkpoint

    records, scores, bins, epochs = [], [], [], []
    for name in ('GBT', 'ESN', 'GRU', 'TCN'):
        completed = []
        for fold in folds:
            number = fold['fold']
            record = CACHE / f'{name}-{number}.json'
            if record.exists():
                records.append(json.loads(record.read_text()))
                completed.append(fold)
            checkpoint = CHECKPOINTS / f'{name.lower()}-{number}.pt'
            if checkpoint.exists():
                epochs.extend(dict(row, model=name) for row in load_checkpoint(checkpoint)['history'])
        if completed:
            rows, reliability = summarize(completed, name)
            scores.extend(rows)
            bins.extend(reliability)
    for file, rows in [('timings', records), ('scores', scores), ('reliability_bins', bins), ('epochs', epochs)]:
        if rows:
            pl.DataFrame(rows).write_csv(OUT / f'{file}.csv')


def main():
    folds = prepare()
    table = population(folds)
    start_clock()
    bars = [run_once(f, 'GBT', bar) for f in folds]
    for fold in folds:
        run_once(fold, 'ESN', reservoir)
    for name in ('GRU', 'TCN'):
        def fit(fold):
            return neural(fold, name)

        screen = run_once(folds[0], name, fit)
        gate = CACHE / ('projection' if name == 'GRU' else 'tcn-projection')
        if not gate.exists():
            gate.write_text(str(project(screen, table)))
        if float(gate.read_text()) > BUDGET:
            print('Projected time exceeds four hours. Stop at the screen.')
            break
        for fold in folds[1:]:
            run_once(fold, name, fit)
        if name == 'GRU' and screen['brier'] >= bars[0]['brier']:
            print('No TCN signal on fold 1.')
            break
    signal.alarm(0)
    export(folds)


if __name__ == '__main__':
    main()
