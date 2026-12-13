"""Write stride-one ESH5 probabilities from feature projections and frozen files only."""

import json
from pathlib import Path
from time import monotonic

import numpy as np
import polars as pl
import torch

from qsim.esu24_eval import daily_realized_vol, trailing_realized_vol
from qsim.frozen_model import calibrate, frozen_regimes, load_manifest
from qsim.ticket9_eval import OFI, mirror, spawn_ofi
from qsim.ticket10_seq import STEPS, load_checkpoint, tcn_classifier, windows

FROZEN = Path('results/frozen')
SESSION = Path('results/bear_session')
PREDICTIONS = Path('results/bear_predictions')
KEYS = ['timestamp_ns', 'side', 'trading_day']
PROBS = ['p_no_fill', 'p_benign', 'p_toxic']
RAW = ['raw_' + name for name in PROBS]


def regimes(rv, thresholds):
    assigned = frozen_regimes(trailing_realized_vol(rv), thresholds)
    return [r or 'unassigned' for r in assigned]


def feature_block(path, side, columns):
    prices = [f'{s}_px_{i:02d}' for s in ('bid', 'ask') for i in range(10)]
    need = KEYS + prices + [c for c in columns if c not in OFI]
    day = (pl.scan_parquet(path).select(need).filter(pl.col('side') == side)
           .collect().sort('timestamp_ns'))
    if day['timestamp_ns'].n_unique() != len(day) or day['trading_day'].n_unique() != 1:
        raise ValueError(f'Invalid day-side keys: {path} {side}')
    x = day.hstack(spawn_ofi(day)).select(columns)
    if side == 'ASK':
        x = mirror(x)
    return day.select(KEYS), np.ascontiguousarray(x.cast(pl.Float64).to_numpy(), dtype=np.float32)


@torch.inference_mode()
def predict_block(keys, x, model, state, regime, maps):
    z = (x - state['mean'].numpy()) / state['scale'].numpy()
    z[np.isnan(z)] = 0
    idx = np.arange(STEPS, len(x))
    raw = np.empty((len(idx), 3), dtype=np.float32)
    for i in range(0, len(idx), 1024):
        batch = torch.from_numpy(windows(z, idx[i:i + 1024]))
        raw[i:i + len(batch)] = model(batch).softmax(1).numpy()
    p = calibrate(raw, 'pooled' if regime == 'unassigned' else regime, maps)
    return keys.slice(STEPS).with_columns(
        pl.lit(regime).alias('regime'),
        *[pl.Series(name, values) for name, values in zip(PROBS + RAW, [*p.T, *raw.T])])


def main():
    start = monotonic()
    torch.set_num_threads(3)
    manifest = load_manifest(FROZEN / 'manifest.json')
    maps = json.loads((FROZEN / manifest['calibration']['file']).read_text())
    state = load_checkpoint(FROZEN / manifest['checkpoint']['file'])
    model = tcn_classifier()
    model.load_state_dict(state['model'])
    model.eval()
    paths = [SESSION / f'day_{i}.parquet' for i in range(1, 19)]
    rv = []
    for path in paths:
        mids = (pl.read_parquet(path, columns=['timestamp_ns', 'midprice_tq'])
                .unique(subset=['timestamp_ns'], keep='first').sort('timestamp_ns'))
        rv.append(daily_realized_vol(mids['midprice_tq']))
    cache = PREDICTIONS / 'cache'
    cache.mkdir(parents=True)
    rows = short = total = 0
    previous = 0
    for path, regime in zip(paths, regimes(rv, manifest['regime']['thresholds']), strict=True):
        blocks = []
        for side in ('BID', 'ASK'):
            keys, x = feature_block(path, side, manifest['features'])
            day = keys['trading_day'][0]
            np.save(cache / f'{day}-{side}.npy', x)
            blocks.append(predict_block(keys, x, model, state, regime, maps))
            short += min(STEPS, len(keys))
            rows += len(keys)
            del x
        result = pl.concat(blocks)
        total += len(result)
        if day <= previous or result['trading_day'].n_unique() != 1 or total + short != rows:
            raise ValueError(f'Invalid endpoint accounting on {day}')
        previous = day
        result.write_parquet(PREDICTIONS / path.name)
        print(day, regime, len(result), monotonic() - start)
    print(f'{rows=} {short=} {total=}', monotonic() - start)


if __name__ == '__main__':
    main()
