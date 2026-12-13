"""Immutable inputs for the ESH5 Globex session, including ordered resting queues."""
import hashlib
import json
from pathlib import Path
from time import monotonic

import numpy as np
import polars as pl

from qsim.l3_recon import Book
from qsim.pipeline import L3Event

ROOT = Path(__file__).resolve().parents[2] / 'results'
CACHE = Path(__file__).resolve().parent / '.cache'
FROZEN = ROOT / 'frozen'
FILES = [ROOT / 'bear_converted' / f'{date}.parquet' for date in (20250310, 20250311)]
DAYS = [ROOT / 'bear_session' / f'day_{i}.parquet' for i in range(12, 18)]
NS = 1_000_000_000
START = 1741644000 * NS  # 2025-03-10 22:00 UTC
END = START + 86400 * NS
STRIDE = 60000
ACTIONS = dict(A='ADD', M='MODIFY', C='CANCEL', R='CLEAR_BOOK', T='TRADE', F='FILL', N='NONE')
SIDES = dict(B='BID', A='ASK', N='NONE')


def key(paths):
    stamps = [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in paths]
    return hashlib.sha256(str(stamps).encode()).hexdigest()[:16]


def predictions(manifest):
    stamp = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()[:16]
    cache = CACHE / f'prob-{stamp}-{key(DAYS)}.parquet'
    if cache.exists():
        return pl.read_parquet(cache)
    start = monotonic()
    import torch
    from qsim.esu24_eval import daily_realized_vol
    from qsim.ticket10_seq import load_checkpoint, tcn_classifier
    from scripts.ticket12_predict import feature_block, predict_block, regimes

    torch.set_num_threads(3)
    rv = []
    for path in DAYS[:-1]:
        mids = (pl.read_parquet(path, columns=['timestamp_ns', 'midprice_tq'])
                .unique(subset=['timestamp_ns'], keep='first').sort('timestamp_ns'))
        rv.append(daily_realized_vol(mids['midprice_tq']))
    regime = regimes(rv + [np.nan], manifest['regime']['thresholds'])[-1]
    state = load_checkpoint(FROZEN / manifest['checkpoint']['file'])
    maps = json.loads((FROZEN / manifest['calibration']['file']).read_text())
    model = tcn_classifier()
    model.load_state_dict(state['model'])
    model.eval()
    blocks = []
    for side in ('BID', 'ASK'):
        keys, x = feature_block(DAYS[-1], side, manifest['features'])
        block = predict_block(keys, x, model, state, regime, maps)
        blocks.append(block.select('timestamp_ns', 'side', 'regime', 'p_no_fill', 'p_toxic'))
        del x
    result = pl.concat(blocks)
    result.write_parquet(cache.with_suffix('.tmp'))
    cache.with_suffix('.tmp').replace(cache)
    print(f'Inference + features + calibration: {monotonic()-start:.3f}s')
    return result


def source(path):
    return pl.scan_parquet(path).select('ts_event', 'action', 'side', 'price_tq', 'size',
                                        pl.col('order_id').cast(pl.UInt64), 'flags')


def events():
    return pl.concat([source(p).filter((pl.col('flags') & 32 == 0) &
                                       pl.col('ts_event').is_between(START, END, closed='left'))
                      for p in FILES]).collect()


def event(row):
    ts, action, side, price, size, oid, flags = row
    return L3Event(ts, 'ESH5', SIDES[side], price, oid, ACTIONS[action],
                   size if action in 'AM' else 0, size if action in 'TF' else 0,
                   flags, size if action == 'C' else 0, 5002)


def checkpoint_rows(orders, rows):
    # An insertion-ordered map suffices for checkpoints. No per-price lookups
    # are needed until restore. Reinsert only on loss of time priority.
    for action, side, px, size, oid in rows:
        if action == 'A':
            orders[oid] = (side == 'B', px, size)
        elif action == 'R':
            orders.clear()
        elif action in 'CM' and oid in orders:
            bid, old_px, old_size = orders[oid]
            if action == 'C':
                if not size or size >= old_size:
                    del orders[oid]
                else:
                    orders[oid] = (bid, old_px, old_size - size)
            else:
                if old_px != px or size > old_size:
                    del orders[oid]
                orders[oid] = (bid, px, size)


def checkpoints(data):
    cache = CACHE / f'fifo-{STRIDE}-{key(FILES)}.npz'
    if not cache.exists():
        start = monotonic()
        cols = ['action', 'side', 'price_tq', 'size', 'order_id']
        # Replay Monday's snapshot and all changes through the session open.
        # Tuesday's midnight snapshot must not interrupt the continuous book.
        prior = source(FILES[0]).filter(pl.col('ts_event') < START).select(cols).collect()
        orders = {}
        checkpoint_rows(orders, prior.iter_rows())
        del prior
        states = {}
        for i in range(0, len(data), STRIDE):
            states[str(i)] = np.array([(k, *v) for k, v in orders.items()], dtype=np.uint64)
            checkpoint_rows(orders, data.slice(i, STRIDE).select(cols).iter_rows())
        with cache.with_suffix('.tmp').open('wb') as f:
            np.savez(f, **states)
        cache.with_suffix('.tmp').replace(cache)
        print(f'FIFO checkpoints: {monotonic()-start:.3f}s')
    return np.load(cache, allow_pickle=False)


def restore(states, index):
    offset = index // STRIDE * STRIDE
    book = Book()
    for oid, bid, px, size in states[str(offset)].tolist():
        book.apply(L3Event(START, 'ESH5', 'BID' if bid else 'ASK', px, oid, 'ADD', size, 0,
                           instrument_id=5002))
    return offset, book

