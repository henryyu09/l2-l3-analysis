"""Immutable inputs for one Globex session, including ordered resting queues."""
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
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


def cache_dir(root=CACHE):
    """The cache root as a plain path, refusing a root that is a symlink.

    A root that resolves to some other directory would make that directory the
    trusted root, so every writer and every delete refuses it instead.
    """
    base = Path(root)
    if base.is_symlink():
        raise ValueError(f'Cache path escapes the cache root: {base.name}')
    return base


@contextmanager
def cache_root(root=CACHE, create=False):
    """An open descriptor for the cache root, for every write and delete.

    The descriptor pins the directory, so a rename or a symlink later in the path
    cannot redirect an operation into a source bundle, and the root itself is
    refused when it is a symlink.
    """
    base = cache_dir(root)
    if create:
        base.mkdir(parents=True, exist_ok=True)
    elif not base.exists():
        yield base, None
        return
    handle = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield base, handle
    finally:
        os.close(handle)


@contextmanager
def staged(root, name, stage_fd):
    """A temporary file that replaces one artifact when the block ends.

    The temporary name is random and the file is created exclusively through the
    cache root descriptor, so no planted symlink is followed and two writers
    never share a name. The artifact keeps its old bytes until the replacement,
    and a block that raises removes its temporary file and changes nothing.
    """
    directory = cache_root(root, create=True) if stage_fd is None else nullcontext((None, stage_fd))
    with directory as (_, handle):
        temp = f'.{name}.{os.urandom(8).hex()}.tmp'
        file = os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 0o644, dir_fd=handle), 'wb')
        try:
            yield file
            file.close()
            os.replace(temp, name, src_dir_fd=handle, dst_dir_fd=handle)
        except BaseException:
            file.close()
            try:
                os.unlink(temp, dir_fd=handle)
            except FileNotFoundError:
                pass
            raise


def prepare(root=CACHE):
    """Create the cache root, refusing one that is a symlink."""
    with cache_root(root, create=True):
        pass


def key(paths):
    stamps = [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in paths]
    return hashlib.sha256(str(stamps).encode()).hexdigest()[:16]


def probability_name(manifest, days):
    """The cache name of one day's fill probabilities, keyed by its inputs."""
    stamp = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()[:16]
    return f'prob-classes-{stamp}-{key(days)}.parquet'


def fifo_name(files):
    """The cache name of one day's FIFO checkpoints, keyed by its inputs."""
    return f'fifo-{STRIDE}-{key(files)}.npz'


def predictions(manifest, days, progress, root=CACHE, fresh=False, *, stage_fd=None):
    name = probability_name(manifest, days)
    if stage_fd is None:
        cache = cache_dir(root) / name
        if not fresh and cache.exists():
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
    with staged(root, name, stage_fd) as file:
        result.write_parquet(file)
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


def checkpoints(data, session, progress, root=CACHE, fresh=False, *, stage_fd=None):
    name = fifo_name(session.files)
    cache = cache_dir(root) / name if stage_fd is None else None
    if cache is None or fresh or not cache.exists():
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
        with staged(root, name, stage_fd) as file:
            np.savez(file, **states)
        print(f'FIFO checkpoints: {monotonic()-start:.3f}s')
    if cache is not None:
        return np.load(cache, allow_pickle=False)


def restore(states, index, start, symbol, instrument):
    offset = index // STRIDE * STRIDE
    book = Book()
    for oid, bid, px, size in states[str(offset)].tolist():
        book.apply(L3Event(start, symbol, 'BID' if bid else 'ASK', px, oid, 'ADD', size, 0,
                           instrument_id=instrument))
    return offset, book
