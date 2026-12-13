"""Immutable inputs for one Globex session, including ordered resting queues."""
import hashlib
import json
from pathlib import Path
from time import monotonic

import numpy as np
import polars as pl

from qsim.l3_recon import Book
from qsim.pipeline import L3Event

from .inventory import FROZEN

CACHE = Path(__file__).resolve().parent / '.cache'
STRIDE = 60000
ACTIONS = dict(A='ADD', M='MODIFY', C='CANCEL', R='CLEAR_BOOK', T='TRADE', F='FILL', N='NONE')
SIDES = dict(B='BID', A='ASK', N='NONE')


def key(paths):
    stamps = [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in paths]
    return hashlib.sha256(str(stamps).encode()).hexdigest()[:16]


def predictions(manifest, days, progress):
    stamp = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()[:16]
    cache = CACHE / f'prob-classes-{stamp}-{key(days)}.parquet'
    if cache.exists():
        return pl.read_parquet(cache)
    start = monotonic()
    import torch
    from qsim.esu24_eval import daily_realized_vol
    from qsim.ticket10_seq import load_checkpoint, tcn_classifier
    from scripts.ticket12_predict import PROBS, RAW, feature_block, predict_block, regimes

    torch.set_num_threads(3)
    rv = []
    for path in days[:-1]:
        progress('Calculating trailing volatility')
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
        progress(f'Predicting {side.lower()} probabilities')
        keys, x = feature_block(days[-1], side, manifest['features'])
        block = predict_block(keys, x, model, state, regime, maps)
        blocks.append(block.select('timestamp_ns', 'side', 'regime', *PROBS, *RAW))
        del x
    result = pl.concat(blocks)
    result.write_parquet(cache.with_suffix('.tmp'))
    cache.with_suffix('.tmp').replace(cache)
    print(f'Inference + features + calibration: {monotonic()-start:.3f}s')
    return result


def source(path):
    return pl.scan_parquet(path).select('ts_event', 'action', 'side', 'price_tq', 'size',
                                        pl.col('order_id').cast(pl.UInt64), 'flags')


def session_rows(session):
    """The session predicate that every reader shares.

    The exports repeat a midnight snapshot whose rows carry flag bit 32, so the
    snapshot never reaches the book, the tape or the stored prior-session levels.
    A print at the next session open belongs to the next session, never this one.
    """
    return (((pl.col('flags') & 32) == 0)
            & pl.col('ts_event').is_between(session.start, session.end, closed='left'))


def events(session):
    return pl.concat([source(p).filter(session_rows(session)) for p in session.files]).collect()


def event(row, symbol, instrument):
    ts, action, side, price, size, oid, flags = row
    return L3Event(ts, symbol, SIDES[side], price, oid, ACTIONS[action],
                   size if action in 'AM' else 0, size if action in 'TF' else 0,
                   flags, size if action == 'C' else 0, instrument)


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


def checkpoints(data, session, progress):
    cache = CACHE / f'fifo-{STRIDE}-{key(session.files)}.npz'
    if not cache.exists():
        start = monotonic()
        cols = ['action', 'side', 'price_tq', 'size', 'order_id']
        # Seed from the previous UTC file, not the redundant midnight snapshot.
        prior = source(session.files[0]).filter(pl.col('ts_event') < session.start).select(cols).collect()
        orders = {}
        for chunk in prior.iter_slices(STRIDE):
            progress('Seeding order book')
            checkpoint_rows(orders, chunk.iter_rows())
        del prior
        states = {}
        for i in range(0, len(data), STRIDE):
            progress(f'Building FIFO checkpoints · {i / len(data):.0%}')
            states[str(i)] = np.array([(k, *v) for k, v in orders.items()], dtype=np.uint64)
            checkpoint_rows(orders, data.slice(i, STRIDE).select(cols).iter_rows())
        with cache.with_suffix('.tmp').open('wb') as f:
            np.savez(f, **states)
        cache.with_suffix('.tmp').replace(cache)
        print(f'FIFO checkpoints: {monotonic()-start:.3f}s')
    return np.load(cache, allow_pickle=False)


def restore(states, index, start, symbol, instrument):
    offset = index // STRIDE * STRIDE
    book = Book()
    for oid, bid, px, size in states[str(offset)].tolist():
        book.apply(L3Event(start, symbol, 'BID' if bid else 'ASK', px, oid, 'ADD', size, 0,
                           instrument_id=instrument))
    return offset, book
