"""One local clock, one authenticated consumer. Run with python -m apps.replay.sidecar."""
from collections import deque
from datetime import UTC, datetime
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import signal
from threading import Condition, Lock, Thread
from time import monotonic

import numpy as np
import polars as pl

from qsim.frozen_model import load_manifest
from qsim.l3_recon import RollingEventTracker, spawn_label
from .bundles import LIMIT, choose, import_days, probe, recover_staging
from .cache import artifact_paths, clear, listing, rebuild
from .day import STRIDE, checkpoints, event, events, prepare, predictions, restore, session_rows
from .inventory import DATASETS, FROZEN, NS, discover, inventory, manifest

FPS = 30
HISTORY = 24
PICKED_DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
LARGE_TRADE = 50
INTERVALS = (100, 1000, 5000, 15000, 60000)


def navigation(labels, tape, probs):
    # Exports carry horizon flags, not fill timestamps. Index decision instants.
    fill = pl.col('filled_1000000000ns') == 1
    toxic = pl.col('toxic_1000000000ns') == 1
    regimes = probs.select('timestamp_ns', 'regime').sort('timestamp_ns')
    changes = regimes.filter(pl.col('regime') != pl.col('regime').shift())
    return {
        'Fill': np.unique(labels.filter(fill)['timestamp_ns'].to_numpy()),
        'Toxic': np.unique(labels.filter(fill & toxic)['timestamp_ns'].to_numpy()),
        'Large Trade': np.unique(tape.filter(pl.col('size') >= LARGE_TRADE)['ts_event'].to_numpy()),
        'Regime Change': np.unique(changes['timestamp_ns'].to_numpy()),
    }


def regime_spans(sides, start):
    """Regime transitions for the band layer, in seconds from the session open.

    Includes the leading decision and null edges, so a missing regime ends the
    band instead of bridging it. Navigation keeps its own change list, because
    an edge at the first decision is not a jump target.
    """
    rows = (sides.select('timestamp_ns', 'regime').sort('timestamp_ns')
            .filter(pl.col('regime').ne_missing(pl.col('regime').shift())))
    return [[(int(ts) - start) / NS, regime] for ts, regime in rows.iter_rows()]


def neighbors(times, now, bounds, start):
    before = int(times.searchsorted(now)) - 1
    after = int(times.searchsorted(now, side='right'))
    return [(int(times[i])-start)/NS if 0 <= i < len(times) and bounds[0] <= times[i] <= bounds[1] else None
            for i in (before, after)]


class Bars:
    def __init__(self, timestamps, prices, interval, volume=None):
        # volume is the shared cumulative traded size with a leading zero,
        # indexed by trade position. It stays None for OHLC-only callers.
        self.px = prices
        self.volume = volume
        buckets = timestamps // (interval * 1000000)
        self.first = np.flatnonzero(np.diff(buckets, prepend=-1))
        self.times = buckets[self.first] * interval / 1000
        self.high = np.maximum.reduceat(self.px, self.first)
        self.low = np.minimum.reduceat(self.px, self.first)

    def preceding_closes(self, count, visible):
        # Each preceding close is the print just before the next bar starts.
        begin = int(self.first.searchsorted(count)) - visible
        starts = self.first[max(1, begin - 58):begin + 1]
        return self.px[starts - 1].tolist()

    def through(self, count, limit=150):
        if not count:
            return []
        last = int(self.first.searchsorted(count)) - 1
        begin = max(0, last-limit+1)
        rows = [[float(self.times[i]), self.px[self.first[i]], self.high[i], self.low[i],
                 self.px[self.first[i+1]-1]] for i in range(begin, last)]
        partial = self.px[self.first[last]:count]
        rows.append([float(self.times[last]), partial[0], partial.max(), partial.min(), partial[-1]])
        if self.volume is not None:
            starts = [int(self.first[i]) for i in range(begin, last)] + [int(self.first[last])]
            stops = [int(self.first[i]) for i in range(begin+1, last+1)] + [count]
            for row, start, stop in zip(rows, starts, stops):
                row.extend([int(self.volume[stop]-self.volume[start]), stop-start])
        return rows


PROFILE_ROWS = 30
PROFILE_ROWS_MIN = 10
PROFILE_ROWS_MAX = 120


def empty_profile():
    return dict(rows=[], levels=None, total=0)


def valid_profile_rows(target_rows):
    return type(target_rows) is int and PROFILE_ROWS_MIN <= target_rows <= PROFILE_ROWS_MAX


def tick_volumes(prices, sizes):
    # Traded volume per tick, counted from the lowest traded tick. The histogram
    # is the one binning input, so the live profile and the stored prior-session
    # levels read the same volumes.
    px = np.asarray(prices).astype(np.int64, copy=False)
    sz = np.asarray(sizes).astype(np.int64, copy=False)
    first = int(px.min())
    return np.bincount(px - first, weights=sz,
                       minlength=int(px.max()) - first + 1).astype(np.int64), first


def row_bins(ticks, first_tq, target_rows):
    # Group the exact tick volumes into rows and find the POC and the Value Area.
    # One binning path serves the live profile and the stored prior-session
    # levels, so a carry line groups ticks exactly as the profile panel does.
    if not valid_profile_rows(target_rows):
        raise ValueError('Invalid profile target rows')
    ticks = np.asarray(ticks, dtype=np.int64)
    active = np.flatnonzero(ticks)
    if not len(active):
        return None
    lo, hi = int(active[0]), int(active[-1])
    ticks, first_tq = ticks[lo:hi+1], int(first_tq) + lo
    total = int(ticks.sum())
    width = max(1, round(len(ticks) / target_rows))
    volumes = np.add.reduceat(ticks, np.arange(0, len(ticks), width))
    count = len(volumes)
    poc = int(np.argmax(volumes))
    va_lo = va_hi = poc
    included = int(volumes[poc])
    while included * 100 < 70 * total and (va_lo > 0 or va_hi < count - 1):
        left = int(volumes[va_lo-1]) if va_lo > 0 else -1
        right = int(volumes[va_hi+1]) if va_hi < count - 1 else -1
        if left > right:
            va_lo -= 1
            included += left
        elif right > left:
            va_hi += 1
            included += right
        else:
            if va_lo > 0:
                va_lo -= 1
                included += left
            if va_hi < count - 1:
                va_hi += 1
                included += right
    # A row at either end of the block that holds no trades adds no volume, so the
    # block ends on rows that traded and every bound can name a traded tick.
    while va_lo < poc and not volumes[va_lo]:
        va_lo += 1
    while va_hi > poc and not volumes[va_hi]:
        va_hi -= 1
    return dict(ticks=ticks, first_tq=first_tq, width=width, volumes=volumes,
                poc=poc, va_lo=va_lo, va_hi=va_hi, total=total)


def profile_from_ticks(ticks, first_tq, target_rows=PROFILE_ROWS):
    # ticks holds traded volume per tick from first_tq. One ES tick is one
    # price_tq unit (0.25 points), so row boundaries offset by half a tick.
    # Grouping runs at frame build time from the exact tick volumes, so the
    # target row count changes binning only and never the stored volumes. The
    # completed profile matches the carry levels at the default 30 rows.
    bins = row_bins(ticks, first_tq, target_rows)
    if bins is None:
        return empty_profile()
    poc, vah, val = level_ticks(bins)
    rows = []
    for i, volume in enumerate(bins['volumes']):
        low_tq = bins['first_tq'] + i * bins['width']
        high_tq = min(bins['first_tq'] + len(bins['ticks']) - 1, low_tq + bins['width'] - 1)
        rows.append([low_tq / 4 - 0.125, high_tq / 4 + 0.125, int(volume),
                     1 if bins['va_lo'] <= i <= bins['va_hi'] else 0, 1 if i == bins['poc'] else 0])
    return dict(rows=rows, levels=dict(poc=poc, vah=vah, val=val), total=bins['total'])


def volume_profile(prices, sizes, count=None, target_rows=PROFILE_ROWS):
    # Build the profile from the first count trades only. Callers pass the
    # trade count at the playhead, so later trades never enter the result.
    prices = np.asarray(prices)
    sizes = np.asarray(sizes)
    if count is None:
        count = len(prices)
    if not 0 <= count <= len(prices):
        raise ValueError('Profile count outside trades')
    if not valid_profile_rows(target_rows):
        raise ValueError('Invalid profile target rows')
    if not count:
        return empty_profile()
    ticks, first = tick_volumes(prices[:count], sizes[:count])
    return profile_from_ticks(ticks, first, target_rows)


class VolumeProfile:
    # Tick volumes for the loaded day, adjusted to the playhead trade count.
    # Forward steps add only new trades and backward steps subtract only the
    # trades after the new playhead, so seeks never rescan the whole prefix.
    # The full-day price extent only sizes the tick array. Returned rows use
    # only the active prefix range, as volume_profile does.
    def __init__(self, prices, sizes):
        self.prices = np.asarray(prices, dtype=np.int64)
        self.sizes = np.asarray(sizes, dtype=np.int64)
        self.count = 0
        if len(self.prices):
            self.base = int(self.prices.min())
            self.ticks = np.zeros(int(self.prices.max()) - self.base + 1, dtype=np.int64)
        else:
            self.base, self.ticks = 0, np.zeros(0, dtype=np.int64)

    def through(self, count, target_rows=PROFILE_ROWS):
        if not 0 <= count <= len(self.prices):
            raise ValueError('Profile count outside trades')
        if not valid_profile_rows(target_rows):
            raise ValueError('Invalid profile target rows')
        if count > self.count:
            seg = self.prices[self.count:count] - self.base
            self.ticks += np.bincount(seg, weights=self.sizes[self.count:count],
                                       minlength=len(self.ticks)).astype(np.int64)
        elif count < self.count:
            seg = self.prices[count:self.count] - self.base
            self.ticks -= np.bincount(seg, weights=self.sizes[count:self.count],
                                       minlength=len(self.ticks)).astype(np.int64)
        self.count = count
        return profile_from_ticks(self.ticks, self.base, target_rows)


def level_ticks(bins):
    """Integer tick prices of the POC and the Value Area bounds.

    Rows group ticks, so a row edge sits half a tick past the last tick it holds.
    The POC names the most traded tick of the POC row and each bound names the
    outer traded tick of its own row, so every level sits on a price that traded
    and no float drift can move one. The legend and carry lines use this rule
    but can differ if the profile uses a different row count.
    """
    def traded(row):
        start = row * bins['width']
        ticks = bins['ticks'][start:start+bins['width']]
        found = np.flatnonzero(ticks)
        return bins['first_tq'] + start + found, ticks[found]
    at, sizes = traded(bins['poc'])
    low, _ = traded(bins['va_lo'])
    high, _ = traded(bins['va_hi'])
    return int(at[sizes == sizes.max()][0]), int(high[-1]), int(low[0])


def read_levels(session):
    """Prior-session POC and Value Area in integer ticks, or None.

    The levels come from that session's own stored exports, never from the
    loaded day, so a print of today can never move a carry line. The rows use the
    default profile row target, because the levels are computed once per stored
    session and never follow the live rows setting. The scan shares the session
    predicate of the replay, so a repeated snapshot row and a print at the next
    session open stay out of the levels exactly as they stay out of the profile.
    """
    if not session.files or not all(path.is_file() for path in session.files):
        return None
    try:
        trades = pl.concat([
            pl.scan_parquet(path).select('ts_event', 'action', 'price_tq', 'size', 'flags')
            .filter(session_rows(session) & (pl.col('action') == 'T'))
            .select('price_tq', 'size')
            for path in session.files]).collect()
    except (OSError, pl.exceptions.PolarsError):
        return None
    if not len(trades):
        return None
    ticks, first = tick_volumes(trades['price_tq'].to_numpy(), trades['size'].to_numpy())
    bins = row_bins(ticks, first, PROFILE_ROWS)
    if bins is None:
        return None
    poc, vah, val = level_ticks(bins)
    return dict(poc=poc, vah=vah, val=val)


PRIOR = {}


def stored_levels(session):
    # One read per dataset, day and process, so playback and seeks never read a
    # stored session again.
    key = session.dataset, str(session.date)
    if key not in PRIOR:
        PRIOR[key] = read_levels(session)
    return PRIOR[key]


def prior_sessions(sessions, session):
    # The same dataset's earlier stored dates, nearest first. The inventory lists
    # prepared day files and weekday converted dates, so a Monday follows the
    # previous Friday and a weekday without a stored session is skipped.
    return sorted((item for item in sessions
                   if item.dataset == session.dataset and item.date < session.date),
                  key=lambda item: item.date, reverse=True)


def prior_carry(sessions, session):
    """The previous session's POC and Value Area for the carry lines, or None.

    Skip missing files and empty sessions until an earlier session in the same
    dataset has stored trades. Return None if no such session exists.
    """
    for prior in prior_sessions(sessions, session):
        levels = stored_levels(prior)
        if levels:
            return dict(date=str(prior.date), **levels)
    return None


OVERLAY_INTERVAL = 1000
OVERLAYS = {}
OVERLAY_LOCK = Lock()


def read_overlay(session):
    """One stored session as a normalized close series, or None.

    Every bar close is stated as a fraction of that session's own first traded
    price, so two sessions of different price compare by shape alone. Each close
    carries the offset of its own last print from the session open, which is what
    aligns the series with the loaded day: the wall clock of the second day never
    enters it, and a playhead inside a second cannot see that second's close.
    """
    if not session.files or not all(path.is_file() for path in session.files):
        return None
    try:
        # Ties keep the export order, so simultaneous prints stay chronological.
        trades = pl.concat([
            pl.scan_parquet(path).select('ts_event', 'action', 'price_tq', 'flags')
            .filter(session_rows(session) & (pl.col('action') == 'T'))
            .select('ts_event', 'price_tq')
            for path in session.files]).collect().sort('ts_event', maintain_order=True)
    except (OSError, pl.exceptions.PolarsError):
        return None
    if not len(trades):
        return None
    stamps = trades['ts_event'].to_numpy() - int(session.start)
    prices = trades['price_tq'].to_numpy()
    bars = Bars(stamps, prices, OVERLAY_INTERVAL)
    # Each bar closes on the last print before the next bar starts, and that print
    # carries the close's own instant. Using the bar start would show it too early.
    stops = np.r_[bars.first[1:], len(prices)] - 1
    open_tq = float(prices[0])
    return dict(day=f'{session.dataset}:{session.date}', date=str(session.date),
                bars=[[int(stamps[stop]), round(float(prices[stop]) / open_tq - 1, 6)]
                      for stop in stops])


def overlay_series(session):
    # Serialize cache misses across request threads. Retry failed reads on reselection.
    key = session.dataset, str(session.date)
    with OVERLAY_LOCK:
        if key not in OVERLAYS:
            series = read_overlay(session)
            if series is None:
                return None
            OVERLAYS[key] = series
        return OVERLAYS[key]


def overlay_target(sessions, loaded, day):
    """The earlier stored session that one overlay request names.

    Only an earlier date of the same dataset can be overlaid. The loaded day
    itself and every later date are refused, because their data has not been
    reached in a research view.
    """
    if not isinstance(day, str) or ':' not in day:
        raise ValueError('Invalid overlay day')
    dataset, date = day.split(':', 1)
    if dataset != loaded.dataset or not date < str(loaded.date):
        raise ValueError('Overlay day is not an earlier session')
    session = next((item for item in sessions
                    if item.dataset == dataset and str(item.date) == date), None)
    if session is None:
        raise ValueError('Unknown overlay day')
    return session


def overlay_page(sessions, loaded, day):
    """The reply for one overlay request: the normalized series of one day."""
    series = overlay_series(overlay_target(sessions, loaded, day))
    if series is None:
        raise ValueError('Overlay day has no stored prints')
    return series


def outcome(label, filled, toxic, now, last_event, reveal):
    if not reveal:
        if label.fill_time_ns < 0:
            if now <= label.timestamp_ns + NS:
                return 'Open'
            if filled:
                return 'Unknown'
        elif last_event < label.fill_time_ns + NS:
            return 'Filled'
    if not filled:
        return 'Expired' if filled == 0 else 'Unknown'
    return 'Unknown' if toxic is None else ('Toxic' if toxic else 'Benign')


# One exported label pair per observed outcome class. A decision still inside
# the one-second window names no class, so its cells stay empty.
OBSERVED = dict(Open=(None, None), Unknown=(None, None), Expired=(0, None),
                Filled=(1, None), Benign=(1, 0), Toxic=(1, 1))


def cumulative(sides):
    # Paired spawns are at least 100 ms apart. Everything outside the FIFO
    # window has passed both one-second horizons at the last observed event.
    totals = []
    for rows in sides.values():
        fill = (rows['filled_1000000000ns'] == 1).fill_null(False)
        toxic = (rows['toxic_1000000000ns'] == 1).fill_null(False)
        totals.append(np.cumsum([fill.to_numpy(), (fill & toxic).to_numpy()], axis=1))
    return np.pad(sum(totals), ((0, 0), (1, 0)))


def counts(prefix, past, recent):
    fills, toxic = prefix[:, past - len(recent)//2]
    return dict(spawns=2*past, fills=int(fills) + sum(f for f, _ in recent),
                toxic=int(toxic) + sum(t for _, t in recent))


def instant(ns):
    """A UTC clock for one instant, in the shape the inventory shows coverage."""
    return datetime.fromtimestamp(ns // NS, UTC).strftime('%Y-%m-%d %H:%M:%S')


def precise(ns):
    """A UTC clock for one instant with all nine fractional digits.

    A break between two decisions is a range, so both of its ends name the exact
    decision instant and never a rounded second.
    """
    at = int(ns)
    return f'{datetime.fromtimestamp(at // NS, UTC).strftime("%Y-%m-%d %H:%M:%S")}.{at % NS:09d}'


def breaks(timestamps):
    """Indexes of the decisions that follow a step of more than one second."""
    return np.flatnonzero(np.diff(np.asarray(timestamps)) > NS)


def coverage_gaps(timestamps):
    """Decision instants that follow a step of more than one second.

    The exports carry one decision per 100 ms while the market trades, so a
    longer step marks a break in the decision stream, whether the market paused
    or the stored decisions are missing.
    """
    return int(len(breaks(timestamps)))


def day_coverage(timestamps, start, close):
    """Coverage of one session, read from its sorted decision instants.

    The session is covered wherever two decisions are at most one second apart,
    which is the break that coverage_gaps counts. Every break states the interval
    between its two decisions, so a day shows each missing range and not only the
    widest one, and the covered span is the stored span minus those breaks as a
    fraction of the session from its open to its close. A day without a decision
    states nothing. The session report counts its gaps from the same paired
    decision instants.
    """
    stamps = np.asarray(timestamps)
    if not len(stamps):
        return None
    index = breaks(stamps)
    lengths = np.diff(stamps)[index] / NS
    total = float(lengths.sum())
    missing = [dict(start=precise(stamps[i]), end=precise(stamps[i + 1])) for i in index]
    largest = None
    if missing:
        at = int(np.argmax(lengths))
        largest = dict(start=precise(stamps[index[at]]), end=precise(stamps[index[at] + 1]))
    covered = (int(stamps[-1]) - int(stamps[0]) - total * NS) / (close - start)
    return dict(gaps=len(missing), total=round(total, 3), largest=largest, missing=missing,
                covered=round(min(1.0, max(0.0, covered)), 4))


COVERAGE = {}


def paired_decisions(frame):
    ordered = frame.sort('timestamp_ns')
    sides = {s: ordered.filter(pl.col('side') == s) for s in ('BID', 'ASK')}
    stamps = sides['BID']['timestamp_ns'].to_numpy()
    if not np.array_equal(stamps, sides['ASK']['timestamp_ns'].to_numpy()):
        raise ValueError('Expected paired spawns')
    return sides, stamps


def session_coverage(session):
    """Coverage diagnostics of one day, read once per stored label file."""
    path = session.days[-1] if session.days else None
    try:
        info = path.stat()
    except (AttributeError, OSError):
        return None
    memo = str(path), info.st_size, info.st_mtime_ns
    if memo not in COVERAGE:
        try:
            frame = pl.read_parquet(path, columns=['timestamp_ns', 'side'])
        except (OSError, pl.exceptions.PolarsError):
            return None
        _, stamps = paired_decisions(frame)
        # The close is the normal end of the session, one hour before the next
        # open, as the report and the coverage warning state it.
        COVERAGE[memo] = day_coverage(stamps, session.start, session.end - 3600 * NS)
    return COVERAGE[memo]


def coverage_listing(sessions):
    """Per day coverage diagnostics, without the days that hold no decisions."""
    days = []
    for session in sessions:
        day = session_coverage(session)
        if day:
            days.append(dict(id=f'{session.dataset}:{session.date}', **day))
    return dict(days=days)


def brier_scores(sides, outcome='filled_1000000000ns'):
    """Raw and calibrated Brier scores for the one-second fill probability.

    A decision enters a score only when it carries both a prediction and a
    settled label, so the sample count states what each score covers. A day
    without either reports no score at all.
    """
    rows = pl.concat([frame.select((1 - pl.col('p_no_fill')).alias('calibrated'),
                                   (1 - pl.col('raw_p_no_fill')).alias('raw'),
                                   pl.col(outcome).cast(pl.Float64).alias('observed'))
                      for frame in sides.values()]).drop_nulls()
    if not len(rows):
        return dict(samples=0, raw=None, calibrated=None)
    raw, calibrated = rows.select(*[((pl.col(name) - pl.col('observed')) ** 2).mean().alias(name)
                                    for name in ('raw', 'calibrated')]).row(0)
    return dict(samples=len(rows), raw=round(raw, 6), calibrated=round(calibrated, 6))


def regime_totals(names):
    """Per-regime cumulative decision counts, with a leading zero.

    A decision without a named regime counts in no row, so the rows and the
    decision count state how much of the day carries a regime.
    """
    codes = np.asarray(names, dtype=object)
    named = sorted({name for name in codes if isinstance(name, str) and name != 'unassigned'})
    totals = np.array([np.concatenate(([0], np.cumsum(codes == name))) for name in named], dtype=np.int64)
    return named, totals.reshape(len(named), len(codes) + 1)


def regime_coverage(names, totals, past):
    """Regime coverage up to the playhead: one count per regime, plus the misses."""
    named = [[name, int(row[past])] for name, row in zip(names, totals)]
    return dict(named=named, decisions=past, missing=past - sum(count for _, count in named))


def day_summary(open_ns, close_ns, prices, sizes, spawns, sides):
    """Day-scoped values for the session report.

    A value that the loaded day cannot supply stays None, so the report shows a
    dash and never a fabricated zero. The profile levels come from the same
    binning path as the profile panel and the carry lines, and the spawn count
    covers both sides, as the Inspector Day tab counts them.
    """
    px = np.asarray(prices, dtype=np.int64)
    sz = np.asarray(sizes, dtype=np.int64)
    volume = int(sz.sum())
    traded = bool(len(px))
    return dict(
        session=dict(open=instant(open_ns), close=instant(close_ns)),
        prints=int(len(px)), volume=volume,
        ticks=dict(high=int(px.max()) if traded else None, low=int(px.min()) if traded else None,
                   span=int(px.max() - px.min()) if traded else None),
        vwap=float(px @ sz) / volume / 4 if volume else None,
        levels=volume_profile(px, sz)['levels'] if traded else None,
        spawns=2 * int(len(spawns)), gaps=coverage_gaps(spawns),
        brier=brier_scores(sides))


def outcome_markers(bars, interval, spawns, prefix, past, recent):
    # Only use export flags beyond the FIFO window, as for observed Day counts.
    starts = np.array([round(b[0] * 1000) for b in bars], dtype=np.int64)
    settled = past - len(recent)//2
    bounds = np.minimum(settled, spawns.searchsorted(
        np.array([starts, starts + interval]) * 1000000))
    flags = prefix[:, bounds[1]] > prefix[:, bounds[0]]
    for ts, fill, toxic in recent:
        ms = ts // 1000000
        i = starts.searchsorted(ms - ms % interval)
        if i < len(starts) and starts[i] == ms - ms % interval:
            flags[0, i] |= fill
            flags[1, i] |= toxic
    return [[bars[i][0], bool(flags[1, i])] for i in np.flatnonzero(flags[0])]


def print_archive(timestamps, prices, sizes, start):
    """Interleaved int32 quads for the causal indicator overlays.

    Each print holds milliseconds from the session open, price in tick quarters,
    traded size and the nanoseconds inside that millisecond, in execution order.
    The renderer fetches the archive once and applies its own playhead, so no
    frame carries the tape, and the nanosecond remainder keeps a sample at one
    instant from reading a print that the instant has not reached.
    """
    offsets = np.asarray(timestamps, dtype=np.int64) - start
    archive = np.empty((len(offsets), 4), dtype='<i4')
    archive[:, 0] = offsets // 1_000_000
    archive[:, 1] = np.asarray(prices, dtype=np.int64)
    archive[:, 2] = np.asarray(sizes, dtype=np.int64)
    archive[:, 3] = offsets % 1_000_000
    return archive.tobytes()


def instant_row(timestamps, trades, now, stop):
    """The row of the trade print at one instant, or None.

    A print and the FILL rows it produces share the timestamp, so the print row
    is the one that a marker on a print names. Rows at the instant fill the range
    up to stop, and trades holds the row indices of the trade prints.
    """
    trade = int(trades.searchsorted(stop)) - 1
    return int(trades[trade]) if trade >= 0 and timestamps[trades[trade]] == now else None


def boundary_row(boundaries, spawns, now):
    """The F_LAST decision row at one instant, or None.

    A regime change belongs to the decision boundary, and the F_LAST event that
    closes the interval can follow the trade print of the same timestamp. The row
    is the one that makes the new regime the Inspector's own decision.
    """
    spawn = int(spawns.searchsorted(now))
    if spawn >= len(spawns) or spawns[spawn] != now:
        return None
    return int(boundaries[spawn])


def auction_instants(timestamps, actions, sides, start):
    """Instants of the side-less auction trade prints, in seconds from the open.

    A side-less execution marks an auction. CME reports one trade print for the
    auction and one FILL row per resting order at the same instant, so unique
    instants collapse the burst to the single print that the chart marks.
    """
    market = (np.asarray(actions) == 'T') & (np.asarray(sides) == 'N')
    return [float(at) for at in np.unique((np.asarray(timestamps)[market] - start) / NS)]


# One export page stays a bounded object and a bounded string across the bridge,
# so a whole day crosses it as several pages instead of one huge transfer.
SLICE_PAGE = 1800 * NS
EXPORT_SIDES = ('BOTH', 'BID', 'ASK')
EXPORT_SERIES = ('raw', 'calibrated', 'both')
CLASSES = dict(calibrated=('p_no_fill', 'p_benign', 'p_toxic'),
               raw=('raw_p_no_fill', 'raw_p_benign', 'raw_p_toxic'))


def slice_bounds(start, end, now, whole):
    """The exported slice in nanoseconds from the session open.

    A causal slice stops at the playhead, and only the whole-day switch passes
    it. A range that would end before it starts is refused, so no request
    exports an empty file in place of the range it asked for.
    """
    if type(start) is not int or type(end) is not int or not 0 <= start <= end <= 86400 * NS:
        raise ValueError('Invalid slice bounds')
    end = end if whole else min(end, now)
    if start > end:
        raise ValueError('Slice starts after the cursor')
    return start, end


def slice_indexes(spawns, begin, stop):
    """Decision indexes inside one slice, keeping a decision at each endpoint."""
    return int(spawns.searchsorted(begin)), int(spawns.searchsorted(stop, side='right'))


def outcome_cells(row, index, side, future, observed):
    """The fill and adverse cells of one exported row.

    A decision outside the FIFO window, and every row of a whole-day export,
    states the stored labels. A decision inside the window states only what the
    replay has observed, so a causal export never states a future outcome, and a
    decision without an observed label stays empty instead of guessing.
    """
    if future or index < observed[0]:
        return dict(fill=row['filled_1000000000ns'], adverse=row['toxic_1000000000ns'])
    fill, adverse = observed[1].get((index, side), (None, None))
    return dict(fill=fill, adverse=adverse)


def series(row, names):
    """One probability series, rounded as the frames carry it, null classes kept."""
    return [None if row[name] is None else round(float(row[name]), 6) for name in names]


def fill_p(row, series):
    """The active series' fill probability, as the chart's numeric values read it."""
    name = CLASSES['raw' if series == 'raw' else 'calibrated'][0]
    return None if row[name] is None else round(1 - float(row[name]), 6)


class Replay:
    # A loop that the transport marks: the two session instants that playback
    # repeats, or None, and whether it repeats them now. The class defaults keep
    # a bare Replay usable where no transport ever marks a range.
    loop = None
    looping = False
    transient_cursor = False

    def __init__(self, session, progress, cursor=None, sessions=()):
        self.start, self.end = session.start, session.end
        # The day keeps its own session and the discovered sessions, so an
        # overlay request resolves an earlier day without a second inventory scan.
        self.session, self.sessions = session, tuple(sessions)
        _, self.symbol, self.instrument = DATASETS[session.dataset]
        progress('Verifying frozen model')
        start = monotonic()
        prepare()
        # Prior-session levels are read once here and cached for the process, so
        # no frame, seek or replay step ever computes them again.
        progress('Loading prior session levels')
        self.carry = prior_carry(sessions, session)
        manifest = load_manifest(FROZEN / 'manifest.json')
        probs = predictions(manifest, session.days, progress)
        progress('Matching outcomes')
        self.identity = session.describe()
        self.pinned = None
        labels = pl.read_parquet(session.days[-1], columns=[
            'timestamp_ns', 'side', 'filled_1000000000ns', 'toxic_1000000000ns',
            'spread_tq', 'bid_sz_00', 'ask_sz_00', 'bid_px_00', 'ask_px_00'])
        joined = labels.join(probs, on=['timestamp_ns', 'side'], how='left')
        self.sides, self.spawns = paired_decisions(joined)
        self.regimes = regime_spans(self.sides['BID'], self.start)
        if np.any(self.spawns[HISTORY:] - self.spawns[:-HISTORY] < 2*NS):
            raise ValueError('Spawn cadence exceeds outcome window')
        self.prefix = cumulative(self.sides)
        progress('Reading tick data')
        self.data = events(session)
        progress('Loading order book')
        self.states = checkpoints(self.data, session, progress)
        progress('Indexing spawns and trades')
        self.ts = self.data['ts_event'].to_numpy()
        last = np.flatnonzero(self.data['flags'].to_numpy() & 128)
        self.boundaries = last[np.searchsorted(self.ts[last], self.spawns)]
        if not np.array_equal(self.ts[self.boundaries], self.spawns):
            raise ValueError('Missing F_LAST boundary')
        self.trades = np.flatnonzero((self.data['action'] == 'T').to_numpy())
        self.auctions = auction_instants(self.ts, self.data['action'], self.data['side'], self.start)
        self.tape = self.data[self.trades].select('ts_event', 'side', 'price_tq', 'size')
        self.archive = None
        self.interval, self.depth, self.markers = 1000, 10, False
        self.volume_profile = False
        self.profile_rows = PROFILE_ROWS
        timestamps = self.tape['ts_event'].to_numpy()
        prices = self.tape['price_tq'].to_numpy() / 4
        trade_sizes = self.tape['size'].cast(pl.Int64).to_numpy()
        # The largest print of the day decides whether the large-trade class can
        # ever fire, so the header offers no toggle that cannot produce a mark.
        self.largest = int(trade_sizes.max()) if trade_sizes.size else 0
        # The first traded price of the session, which an overlay day's change
        # maps onto. A day without a print has no origin and draws no overlay.
        self.open_price = int(self.tape['price_tq'][0]) if len(self.tape) else None
        self.volume = np.r_[0, trade_sizes.cumsum()]
        self.profile = VolumeProfile(
            self.tape['price_tq'].to_numpy(), trade_sizes)
        # The report is day scoped, so it is computed once here from the same
        # trade prefix and profile code as the panels, never on every frame.
        self.summary = day_summary(self.start, self.end - 3600 * NS, self.tape['price_tq'].to_numpy(),
                                   trade_sizes, self.spawns, self.sides)
        self.regime_names, self.regime_totals = regime_totals(self.sides['BID']['regime'].to_list())
        self.bars = {1000: Bars(timestamps, prices, 1000, self.volume)}
        then = monotonic()
        for interval in INTERVALS:
            if interval != 1000:
                self.bars[interval] = Bars(timestamps, prices, interval, self.volume)
        print(f'Additional bar indexes: {monotonic()-then:.3f}s')
        self.tape = self.tape.with_columns(acc=pl.col('size').cast(pl.Int64).cum_sum().over(
            pl.col('ts_event') // NS, 'price_tq'))
        progress('Indexing navigation')
        then = monotonic()
        self.navigation = navigation(labels, self.tape, probs)
        print(f'Navigation index: {monotonic()-then:.3f}s')
        self.coverage = session.coverage
        self.stream = int(self.ts[0]), int(self.ts[-1])
        self.bounds = self.stream
        self.limit = len(self.ts)
        self.session_only = self.playing = self.reveal = False
        self.loop, self.looping = None, False
        self.speed = 1
        self.index = -1
        midnight = self.end - self.end % (86400 * NS)
        if cursor:
            self.resume(cursor)
        else:
            self.seek(self.clamp(midnight + 14 * 3600 * NS))
        print(f'Day loaded: {monotonic()-start:.3f}s, {len(self.ts)} events')

    def set_range(self, session_only):
        self.session_only = bool(session_only)
        self.bounds = self.coverage if self.session_only else self.stream
        self.limit = int(self.ts.searchsorted(self.bounds[1], side='right'))
        if self.loop and not self.bounds[0] <= self.loop[0] < self.loop[1] <= self.bounds[1]:
            self.loop, self.looping = None, False

    def set_loop(self, value):
        if value is None:
            self.loop, self.looping = None, False
            return
        if (not isinstance(value, (list, tuple)) or len(value) != 3 or type(value[2]) is not bool
                or not all(type(edge) in (int, float) for edge in value[:2])
                or not 0 <= value[0] < value[1] <= 86400):
            raise ValueError('Invalid loop')
        begin, end = (self.start + round(edge * NS) for edge in value[:2])
        if not self.bounds[0] <= begin < end <= self.bounds[1]:
            self.loop, self.looping = None, False
            return
        self.loop, self.looping = (begin, end), value[2]
        if self.playing:
            self.restart_loop()

    def restart_loop(self):
        if self.looping and self.now >= self.loop[1]:
            self.seek(self.loop[0], wrap=False)
            self.transient_cursor = True

    def resume(self, cursor):
        self.playing = self.reveal = False
        self.pinned = None
        self.command('speed', cursor['speed'])
        self.set_range(cursor['sessionOnly'])
        saved = int(cursor['ns'])
        now = self.clamp(saved)
        i = cursor['event']
        # A timestamp alone loses the exact row within a group of simultaneous ticks.
        exact = type(i) is int and 0 <= i < self.limit and self.ts[i] == now == saved
        self.seek(now, i+1 if exact else None, wrap=False)
        if exact and cursor['source'] == 'time':
            self.source = 'time'
        pin = cursor['pin']
        if pin and saved == now:
            j, side = pin['index'], pin['side']
            # A saved pin is restored from its stored identity, so the window
            # that the live labels roll through never decides it.
            if (type(j) is int and 0 <= j < len(self.spawns)
                    and side in self.sides and str(self.spawns[j]) == pin['ns']
                    and self.bounds[0] <= self.spawns[j] <= now):
                self.pinned = j, side
                self.source = 'event' if cursor['source'] == 'event' else 'spawn'

    def seek(self, now, stop=None, wrap=True):
        # Resolve clock crossings before replaying rows. Explicit seeks keep their target.
        if wrap and (self.looping or self.transient_cursor) and self.playing:
            if self.looping and now >= self.loop[1]:
                now, stop = self.loop[0], None
            if self.looping or now != self.now or (stop is not None and stop != self.index):
                self.transient_cursor = self.looping
        source = 'time' if stop is None else 'event'
        if stop is None:
            stop = int(self.ts.searchsorted(now, side='right'))
        past = int(self.boundaries.searchsorted(stop))
        first = max(0, past - HISTORY)
        warm = min(stop, int(self.boundaries[first]))
        if stop < self.index or warm // STRIDE * STRIDE > self.index:
            self.index, self.book = restore(self.states, warm, self.start, self.symbol, self.instrument)
            self.labels = deque(maxlen=HISTORY * 2)
            self.next_spawn = first
        elif first >= self.next_spawn:
            # A forward jump need not track queues that will leave the frame.
            self.labels.clear()
            self.next_spawn = first
        for i, row in enumerate(self.data.slice(self.index, stop-self.index).iter_rows(), self.index):
            e = event(row, self.symbol, self.instrument)
            if i % STRIDE == 0:
                # Book records rolling statistics that the replay never queries or prunes.
                self.book._events = RollingEventTracker()
            if e.action not in ('ADD', 'NONE'):
                for _, label, _, _, trace in reversed(self.labels):
                    if e.timestamp_ns > label.timestamp_ns + NS:
                        break
                    label.on_event(e, self.book)
                    if e.action in ('CANCEL', 'MODIFY', 'FILL') and trace[-1][1] != label.remaining_ahead:
                        trace.append([(e.timestamp_ns - label.timestamp_ns) / 1000000, label.remaining_ahead, i])
            self.book.apply(e)
            if self.next_spawn < past and i == self.boundaries[self.next_spawn]:
                for side, rows in self.sides.items():
                    label = spawn_label(self.book, e.timestamp_ns, side)
                    self.labels.append((side, label, rows['filled_1000000000ns'][self.next_spawn],
                                        rows['toxic_1000000000ns'][self.next_spawn],
                                        [[0, label.total_queue_depth_ahead, i]]))
                self.next_spawn += 1
        self.index, self.now = stop, now
        # A moved cursor keeps the pinned decision while that decision stays in
        # the active bounds, so a bar step or a wrap never drops the row that the
        # Inspector shows, even after the rolling window has released it.
        if self.pinned and not self.bounds[0] <= self.spawns[self.pinned[0]] <= self.bounds[1]:
            self.pinned = None
        if not self.pinned:
            self.source = source
        if now >= self.bounds[1] and stop >= self.limit:
            self.playing = False

    def clamp(self, now):
        return min(self.bounds[1], max(self.bounds[0], now))

    def advance_max(self, deadline):
        # Spend the frame budget on consecutive MBO rows, not simulated seconds.
        while self.index < self.limit:
            stop = min(self.limit, self.index + 256)
            target = int(self.ts[stop-1])
            self.seek(target, stop)
            # The batch that crossed a playing loop's end is spent, so the frame
            # that follows it starts at the range start.
            if self.now < target:
                break
            if monotonic() >= deadline:
                break

    def select_instant(self, at, kind=None, print_index=None):
        """Resolve a marker to its archive print, auction or decision row."""
        if type(at) is not int or not 0 <= at <= 86400 * NS:
            raise ValueError('Invalid selection instant')
        if kind not in (None, 'fill', 'toxic', 'large', 'auction', 'regime'):
            raise ValueError('Invalid selection kind')
        now = self.clamp(self.start + at)
        if kind == 'regime':
            row = boundary_row(self.boundaries, self.spawns, now)
        elif kind == 'large':
            if type(print_index) is not int or not 0 <= print_index < len(self.trades):
                raise ValueError('Invalid print index')
            row = int(self.trades[print_index])
            if row >= self.limit or self.ts[row] != now or now != self.start + at:
                raise ValueError('Print outside selection')
        elif kind == 'auction':
            first, stop = self.trades.searchsorted([self.ts.searchsorted(now), self.ts.searchsorted(now, side='right')])
            row = next((int(i) for i in self.trades[first:stop] if self.data['side'][int(i)] == 'N'), None)
            if row is None or now != self.start + at:
                raise ValueError('No auction at selection')
        else:
            row = instant_row(self.ts, self.trades, now, int(self.ts.searchsorted(now, side='right')))
        self.pinned = None
        # One seek covers both shapes, so a marker never rebuilds the book twice,
        # and the marker is the instant that the user asked for.
        self.seek(now, row + 1 if row is not None else None, wrap=False)

    def command(self, action, value=None):
        if action == 'select':
            if not isinstance(value, dict):
                raise ValueError('Invalid selection')
            if 'at' in value:
                return self.select_instant(value['at'], value.get('kind'), value.get('print'))
            i, j, side = value.get('event'), value.get('spawn'), value.get('side')
            if type(i) is not int or not 0 <= i < self.limit or self.ts[i] < self.bounds[0]:
                raise ValueError('Event outside range')
            if j is not None and (type(j) is not int or not 0 <= j < len(self.spawns)
                                  or side not in self.sides or self.boundaries[j] > i
                                  or self.ts[i] > self.spawns[j] + NS):
                raise ValueError('Invalid spawn')
            self.pinned = None if j is None else (j, side)
            self.seek(int(self.ts[i]), i+1, wrap=False)
            # A queue trace selects a tick but keeps its parent spawn in the Inspector.
            if self.pinned:
                self.source = 'event' if value.get('source') == 'event' else 'spawn'
        elif action == 'display':
            if not isinstance(value, (list, tuple)) or len(value) not in (3, 4, 5):
                raise ValueError('Invalid display settings')
            interval, depth, markers = value[:3]
            # Legacy-shape rules: a 3-element command has no profile field, so it defaults profile
            # off. Commands shorter than five elements carry no target row count, so they use 30.
            profile = value[3] if len(value) >= 4 else False
            profile_rows = value[4] if len(value) == 5 else PROFILE_ROWS
            if (type(interval) is not int or interval not in INTERVALS or type(depth) is not int
                    or depth not in (5, 10, 25, 0) or type(markers) is not bool
                    or type(profile) is not bool or not valid_profile_rows(profile_rows)):
                raise ValueError('Invalid display settings')
            self.interval, self.depth, self.markers = interval, depth, markers
            self.volume_profile = profile
            self.profile_rows = profile_rows
        elif action == 'play':
            if value:
                self.restart_loop()
            self.playing = bool(value) and self.index < self.limit
        elif action == 'speed' and value in (0.1, 0.25, 0.5, 1, 2, 5, 10, 'max'):
            self.speed = value
        elif action == 'reveal':
            self.reveal = bool(value)
        elif action == 'session':
            self.set_range(value)
            target = self.clamp(self.now)
            if target != self.now or self.index >= self.limit:
                self.seek(target, wrap=False)
        elif action == 'seek' and 0 <= value <= 86400:
            self.pinned = None
            self.seek(self.clamp(self.start + round(value * NS)), wrap=False)
        elif action == 'move' and 0 <= value <= 86400:
            # A bar step moves the playhead and keeps the pinned spawn, so a
            # linked panel keeps the row that it shows. The pin survives the
            # history window too, and only leaves the active bounds.
            self.seek(self.clamp(self.start + round(value * NS)), wrap=False)
        elif action == 'loop':
            self.set_loop(value)
        elif action in ('event', 'spawn'):
            self.pinned = None
            self.source = 'event'
            self.playing = False
            back = value == -1
            i = self.index
            between = i > 0 and self.ts[i-1] < self.now
            if action == 'spawn':
                j = self.next_spawn
                if back:
                    j = int(self.boundaries.searchsorted(i if between else i-1)) - 1
                i = int(self.boundaries[j]) if 0 <= j < len(self.spawns) else (-1 if back else self.limit)
            elif back:
                i -= 1 if between else 2
            if i < 0 or (i < self.limit and self.ts[i] < self.bounds[0]):
                if self.now > self.bounds[0]:
                    self.seek(self.bounds[0])
            elif i >= self.limit:
                self.seek(self.bounds[1])
            else:
                self.seek(int(self.ts[i]), i+1)
        else:
            raise ValueError('Invalid command')

    def event_detail(self):
        if not self.index or self.ts[self.index-1] != self.now:
            return None
        ts, action, side, px, size, oid, flags = self.data.row(self.index-1)
        return dict(index=self.index-1, ns=str(ts), action=action, side=side, price=px,
                    size=size, order=None if oid is None else str(oid), flags=flags)

    def status(self, item):
        _, label, fill, toxic, _ = item
        return outcome(label, fill, toxic, self.now, int(self.ts[self.index-1]), self.reveal)

    def spawn_item(self, j, side):
        """The live label of one decision while the rolling window still holds it."""
        first = self.next_spawn - len(self.labels)//2
        if not first <= j < self.next_spawn:
            return None
        return self.labels[2*(j-first) + int(side == 'ASK')]

    def dropped(self, j, side):
        """The observed outcome of a decision that the rolling window released.

        The stored flags name the class, and the decision's own horizons still
        gate it, so a released decision never states its adverse class early.
        """
        row = self.sides[side].row(j, named=True)
        ts = int(row['timestamp_ns'])
        filled, toxic = row['filled_1000000000ns'], row['toxic_1000000000ns']
        last = int(self.ts[self.index-1]) if self.index else int(self.start)
        if last < ts + NS:
            return 'Open'
        if filled is None:
            return 'Unknown'
        if not filled:
            return 'Expired'
        if toxic is None:
            return 'Unknown'
        if not self.reveal and last < ts + 2*NS:
            return 'Filled'
        return 'Toxic' if toxic else 'Benign'

    def spawn_detail(self):
        if self.pinned:
            j, side = self.pinned
        elif self.next_spawn:
            j, side = self.next_spawn-1, 'BID'
        else:
            return None
        row = self.sides[side].row(j, named=True)
        classes = ('p_no_fill', 'p_benign', 'p_toxic')
        # A pinned decision that the playhead has not reached states its identity
        # alone, because its price and its outcome are still in the future.
        if j >= self.next_spawn:
            return dict(index=j, ns=str(row['timestamp_ns']), side=side, status='Pending', price=None,
                        ahead=None, spread=None, bid=None, ask=None, regime=None,
                        raw=[None, None, None], calibrated=[None, None, None])
        item = self.spawn_item(j, side)
        return dict(index=j, ns=str(row['timestamp_ns']), side=side,
                    status=self.status(item) if item else self.dropped(j, side),
                    price=row[side.lower()+'_px_00'],
                    ahead=None if item is None else item[1].total_queue_depth_ahead,
                    spread=row['spread_tq'], bid=row['bid_sz_00'], ask=row['ask_sz_00'], regime=row['regime'],
                    raw=[row['raw_'+k] for k in classes], calibrated=[row[k] for k in classes])

    def print_archive(self):
        # Built once per load and only when the renderer asks for the overlays.
        if self.archive is None:
            self.archive = print_archive(self.tape['ts_event'].to_numpy(), self.tape['price_tq'].to_numpy(),
                                         self.tape['size'].to_numpy(), int(self.start))
        return self.archive

    def bar_markers(self, bars):
        if not self.markers:
            return []
        recent = []
        for item in self.labels:
            _, label, fill, _, _ = item
            filled = fill == 1 and (self.reveal or label.fill_time_ns >= 0)
            recent.append((label.timestamp_ns, filled, self.status(item) == 'Toxic'))
        return outcome_markers(bars, self.interval, self.spawns, self.prefix, self.next_spawn, recent)

    def report(self):
        """The session report: day values once per load, coverage at the playhead."""
        return dict(self.summary, regimes=regime_coverage(
            self.regime_names, self.regime_totals, self.next_spawn))

    def observed(self):
        """The fill and adverse labels that the replay has observed, by decision.

        A decision inside the FIFO window still carries a live label, so its fill
        counts only once the label fills and its adverse move only after the
        further one-second horizon. The floor names the first decision that needs
        this answer, because every older decision has passed both horizons at the
        last observed event. Indices without a live label stay absent, so an
        export states nothing that the replay did not see.
        """
        last = int(self.ts[self.index-1]) if self.index > 0 else int(self.start)
        first = self.next_spawn - len(self.labels)//2
        return first, {
            (first + k//2, side): OBSERVED[outcome(label, fill, toxic, self.now, last, self.reveal)]
            for k, (side, label, fill, toxic, _) in enumerate(self.labels)}

    def slice_ahead(self, first, last, names):
        """Queue depth ahead of the touch at each decision of one slice.

        The export replays a book of its own from the nearest FIFO checkpoint,
        so it never moves the live replay, and a whole-day slice costs one pass
        of the same loop that a seek uses. Only the exported sides are labelled.
        """
        depth = {name: [] for name in names}
        if last <= first:
            return depth
        warm = int(self.boundaries[first])
        stop = int(self.boundaries[last-1]) + 1
        offset, book = restore(self.states, warm, self.start, self.symbol, self.instrument)
        following = first
        for i, row in enumerate(self.data.slice(offset, stop - offset).iter_rows(), offset):
            e = event(row, self.symbol, self.instrument)
            if i % STRIDE == 0:
                book._events = RollingEventTracker()
            book.apply(e)
            if following < last and i == self.boundaries[following]:
                for side in depth:
                    label = spawn_label(book, e.timestamp_ns, side)
                    depth[side].append(None if label is None else int(label.total_queue_depth_ahead))
                following += 1
        return depth

    def export_slice(self, now, interval, start=0, end=86400 * NS, side='BOTH',
                     probability='both', whole=False, reached=None, outcomes=None, reveal=False):
        """One bounded page of spawns in the slice, with the depth ahead of each touch.

        now, interval and the observed labels come from a clock snapshot taken
        under the lock, so the export runs without that lock and a causal slice
        still ends at the playhead the request saw. The reached index caps the
        exclusive end, because a cursor between a print and the F_LAST of the same
        instant has not reached that decision. next names the first instant of the
        following page, so a whole day crosses the bridge as bounded pages.
        """
        if side not in EXPORT_SIDES or probability not in EXPORT_SERIES or type(whole) is not bool:
            raise ValueError('Invalid slice filter')
        begin, stop = slice_bounds(start, end, now, whole)
        span = min(stop, begin + SLICE_PAGE)
        first, last = slice_indexes(self.spawns, self.start + begin, self.start + span)
        if not whole and reached is not None:
            last = max(first, min(last, reached))
        names = [name for name in ('BID', 'ASK') if side in ('BOTH', name)]
        ahead = self.slice_ahead(first, last, names)
        future, observed = whole or reveal, (0, {}) if outcomes is None else outcomes
        rows = {}
        for name in names:
            px = 'bid_px_00' if name == 'BID' else 'ask_px_00'
            rows[name] = [dict(index=j, ns=str(row['timestamp_ns']),
                               bar_ns=str(row['timestamp_ns'] - row['timestamp_ns'] % (interval * 1000000)),
                               side=name, price=row[px], ahead=ahead[name][j - first],
                               spread=row['spread_tq'], bid=row['bid_sz_00'], ask=row['ask_sz_00'],
                               regime=row['regime'], raw=series(row, CLASSES['raw']),
                               calibrated=series(row, CLASSES['calibrated']),
                               fill_probability=fill_p(row, probability),
                               **outcome_cells(row, j, name, future, observed))
                          for j, row in enumerate(self.sides[name].slice(first, last - first)
                                                  .iter_rows(named=True), first)]
        # Paired decisions keep one chronological order, bid before ask.
        return dict(start=str(self.start + begin), end=str(self.start + stop),
                    next=span + 1 if span < stop else None,
                    rows=rows[names[0]] if len(names) == 1
                    else [row for pair in zip(*rows.values()) for row in pair])

    def day_detail(self):
        recent = []
        # Reveal applies to individual orders, not the observed Day totals.
        for _, label, fill, toxic, _ in self.labels:
            filled = fill == 1 and label.fill_time_ns >= 0
            observed = outcome(label, fill, toxic, self.now, int(self.ts[self.index-1]), False)
            recent.append((filled, filled and observed == 'Toxic'))
        regime = self.sides['BID']['regime'][self.next_spawn-1] if self.next_spawn else None
        return dict(**self.identity, regime=regime, **counts(self.prefix, self.next_spawn, recent))

    def frame(self):
        depth = {}
        for side, levels in (('bid', self.book.bids), ('ask', self.book.asks)):
            count = min(self.depth or len(levels), len(levels))
            depth[side] = [self.book._level_info(levels, i) for i in range(count)]
        n = int(self.trades.searchsorted(self.index))
        tape = [[ts // 1000000, side, px, size, acc, int(self.trades[i])]
                for i, (ts, side, px, size, acc) in enumerate(self.tape.slice(max(0, n-48), min(n, 48)).iter_rows(), max(0, n-48))]
        index = self.bars[self.interval]
        bars = index.through(n)
        profile = (self.profile.through(n, getattr(self, 'profile_rows', PROFILE_ROWS))
                   if getattr(self, 'volume_profile', False) else None)
        queue = []
        for k, item in enumerate(reversed(self.labels)):
            side, label, _, _, trace = item
            j = self.next_spawn-1-k//2
            row = self.sides[side]
            queue.append([side, label.timestamp_ns // 1000000, label.price_tq, label.total_queue_depth_ahead,
                          label.remaining_ahead, self.status(item), trace, min(1000, (self.now-label.timestamp_ns)/1000000),
                          j, row['p_no_fill'][j], row['p_toxic'][j]])
        day = self.day_detail()
        first = int(self.spawns.searchsorted(self.now - 30 * NS))
        curves = {}
        for side, rows in self.sides.items():
            curves[side] = [[(ts-self.now)/NS, round(1-p, 5), round(t, 5), int(self.boundaries[first+j]), first+j,
                             round(1-raw, 5), round(raw_t, 5)]
                            for j, (ts, p, t, raw, raw_t) in enumerate(
                            rows.slice(first, self.next_spawn-first).select('timestamp_ns', 'p_no_fill',
                                                                          'p_toxic', 'raw_p_no_fill', 'raw_p_toxic').iter_rows())
                            if p is not None]
        frame = dict(time=(self.now-self.start)/NS, ms=self.now//1000000, index=self.index, prints=n,
                    playing=self.playing, reveal=self.reveal, speed=self.speed, regime=day['regime'],
                    regimeChanges=self.regimes, auctions=self.auctions, carry=getattr(self, 'carry', None),
                    openPrice=self.open_price,
                    selection=dict(ns=str(self.now), source=self.source, pinned=self.pinned is not None,
                                   spawn=self.spawn_detail(), event=self.event_detail()), day=day,
                    report=self.report(),
                    sessionOnly=self.session_only, largeTrade=LARGE_TRADE, largestTrade=self.largest,
                    firstEvent=int(self.ts.searchsorted(self.bounds[0])),
                    coverage=[(t-self.start)/NS for t in self.coverage],
                    stream=[(t-self.start)/NS for t in self.stream],
                    jumps={k: neighbors(v, self.now, self.bounds, self.start) for k, v in self.navigation.items()},
                    interval=self.interval, markers=self.bar_markers(bars), depth=self.depth,
                    bars=bars, warmup=index.preceding_closes(n, len(bars)) if bars else [],
                    tape=tape, queue=queue, curves=curves, **depth)
        if profile is not None:
            frame['profile'] = profile
        return frame


class Clock:
    def __init__(self, replay):
        self.day = replay
        self.changed = Condition()
        self.version = 0
        self.anchor = monotonic()

    def slice_pages(self, day, start, end, side, probability, whole):
        # Keep the original replay and clock values for this response. Building
        # each page uses only the day's immutable data and a private FIFO book.
        with self.changed:
            replay = self.day
            if replay.identity['id'] != day:
                raise ValueError('Replay day changed')
            snapshot = dict(now=replay.now - replay.start, interval=replay.interval, reached=replay.next_spawn,
                            outcomes=replay.observed(), reveal=replay.reveal)
        while True:
            page = replay.export_slice(**snapshot, start=start, end=end, side=side, probability=probability, whole=whole)
            yield page
            start = page['next']
            if start is None:
                return

    def control(self, command):
        with self.changed:
            action, value = command['action'], command.get('value')
            if action in ('loop', 'move'):
                if not isinstance(value, dict) or 'value' not in value or value.get('day') != self.day.identity['id']:
                    raise ValueError('Replay day changed')
                value = value['value']
            self.day.command(action, value)
            if action in ('seek', 'move', 'event', 'spawn', 'select'):
                self.day.transient_cursor = False
            self.anchor = monotonic()
            self.version += 1
            self.changed.notify_all()
            return self.version

    def stream(self):
        seen = -1
        deadline = monotonic()
        while True:
            with self.changed:
                if seen == self.version:
                    timeout = max(0, deadline - monotonic()) if self.day.playing else 5
                    self.changed.wait_for(lambda: seen != self.version, timeout)
                if seen != self.version or self.day.playing:
                    if self.day.playing:
                        now = monotonic()
                        deadline = (now if seen != self.version or now-deadline > 1/FPS else deadline) + 1/FPS
                        if seen == self.version:
                            if self.day.speed == 'max':
                                self.day.advance_max(now + 0.8/FPS)
                            else:
                                delta = int((now-self.anchor)*NS*self.day.speed)
                                self.day.seek(self.day.clamp(self.day.now+delta))
                        self.anchor = now
                    seen = self.version
                    frame = dict(version=seen, transientCursor=self.day.transient_cursor, **self.day.frame())
                    data = b'data: ' + json.dumps(frame, separators=(',', ':')).encode() + b'\n\n'
                else:
                    data = b': heartbeat\n\n'
            yield data


class Loader:
    def __init__(self):
        self.lock = Lock()
        self.clock = self.current = self.loading = self.progress = self.error = self.job = None
        self.cancelled = False
        # The report of the last import job and the id that names it, so the
        # wizard reads the result of the job that it started and no earlier one.
        self.imported, self.jobs = None, 0
        self.stopping = False

    def status(self):
        with self.lock:
            return dict(current=self.current, loading=self.loading, job=self.job, error=self.error,
                        progress='Cancelling' if self.cancelled else self.progress)

    def start(self, day, cursor=None):
        with self.lock:
            if self.loading or not isinstance(day, str) or not day:
                raise ValueError('Invalid load')
            self.job, self.loading, self.progress, self.error = 'load', day, 'Checking coverage', None
            Thread(target=self.load, args=(day, cursor), daemon=True).start()

    def start_cache(self, action, day):
        """Start one cache job for a day: clear or rebuild its derived artifacts."""
        if action not in ('clear', 'rebuild') or not isinstance(day, str) or not day:
            raise ValueError('Invalid cache action')
        with self.lock:
            if self.loading:
                raise ValueError('Another job is running')
            self.job, self.loading, self.progress, self.error = action, day, 'Reading the cache', None
            Thread(target=self.cache_job, args=(action, day), daemon=True).start()

    def cache_job(self, action, day):
        error = None
        try:
            sessions = list(discover())
            session = next((item for item in sessions if item.describe()['id'] == day), None)
            if session is None:
                raise ValueError('Unknown day')
            model = manifest()
            paths = artifact_paths(session, model)
            if action == 'clear':
                clear(paths, self.update, report=self.report)
            else:
                rebuild(session, model, paths, self.update)
        except InterruptedError:
            # The job stopped at a stage that changes nothing, so it states the stop.
            error = 'Cancelled'
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        with self.lock:
            # A cancel that arrives after the last stage changes nothing, so it
            # never reports a cache job that did write its artifacts as cancelled.
            self.error = error
            self.job = self.loading = self.progress = None
            self.cancelled = False

    def start_import(self, days):
        """Start one import job for the picked days of the picked bundles."""
        if (not isinstance(days, list) or not days or len(days) > LIMIT
                or not all(isinstance(pick, dict) and isinstance(pick.get('path'), str)
                           and pick['path'].endswith('.dbn.zst')
                           and isinstance(pick.get('day'), str) and PICKED_DAY.fullmatch(pick['day'])
                           for pick in days)):
            raise ValueError('Invalid import')
        with self.lock:
            if self.loading or self.stopping:
                raise ValueError('Another job is running')
            self.jobs += 1
            job = self.jobs
            self.job, self.loading, self.progress = 'import', 'bundle', 'Reading the bundle'
            self.error = self.imported = None
            # Non-daemon so normal shutdown waits for staging cleanup.
            Thread(target=self.import_job, args=(days, job), daemon=False).start()

    def shutdown(self):
        with self.lock:
            self.stopping = True
            if self.job == 'import':
                self.cancelled = True

    def publish(self, staged, target):
        """Publish one finished day, unless a cancel owns the job.

        The check and the link run under the loader lock, so a cancel that lands
        before the publish keeps the day off the disk and a cancel that lands
        after it states the day as imported, never as cancelled.
        """
        with self.lock:
            if self.cancelled:
                raise InterruptedError
            os.link(staged, target)

    def import_job(self, days, job):
        """Convert the picked days and build the stored session of each one."""
        try:
            outcomes, cancelled = import_days(
                choose(probe([pick['path'] for pick in days]), days),
                progress=self.update, publish=self.publish)
            report = dict(days=outcomes, cancelled=cancelled, error=None, job=job)
        except InterruptedError:
            # A stop before the first day leaves the disk unchanged, so the
            # report states the stop and no outcome.
            report = dict(days=[], cancelled=True, error=None, job=job)
        except Exception as exc:
            report = dict(days=[], cancelled=False, error=str(exc) or type(exc).__name__, job=job)
        with self.lock:
            # A cancel that arrives after the last day changes nothing, so the
            # report states the work that the disk holds and not a cancellation.
            self.error = report['error']
            self.imported = report
            self.job = self.loading = self.progress = None
            self.cancelled = False

    def report(self, progress):
        with self.lock:
            self.progress = progress

    def update(self, progress):
        with self.lock:
            if self.cancelled:
                raise InterruptedError
            self.progress = progress

    def load(self, day, cursor):
        clock = error = None
        try:
            sessions = list(discover())
            session = next((s for s in sessions if s.describe()['id'] == day), None)
            if not session or not session.describe()['replay']:
                raise ValueError('Tick replay unavailable for this session')
            clock = Clock(Replay(session, self.update, cursor, sessions))
        except InterruptedError:
            pass
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        with self.lock:
            if self.cancelled:
                self.error = 'Load cancelled'
            else:
                self.error = error
                if clock:
                    self.clock, self.current = clock, day
            self.job = self.loading = self.progress = None
            self.cancelled = False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def authorized(self):
        if hmac.compare_digest(self.headers.get('X-Replay-Key', ''), self.server.secret):
            return True
        self.send_error(403)
        return False

    def respond(self, value):
        data = json.dumps(value).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == '/health':
            self.respond(self.server.loader.status())
        elif self.path == '/inventory':
            self.respond(inventory())
        elif self.path == '/cache':
            self.respond(listing(list(discover()), manifest()))
        elif self.path == '/import':
            self.respond(self.server.loader.imported
                         or dict(days=[], cancelled=False, error=None, job=0))
        elif self.path == '/gaps':
            try:
                self.respond(coverage_listing(list(discover())))
            except ValueError as exc:
                self.send_error(422, str(exc))
        elif self.path in ('/spawn', '/event', '/day') and self.server.loader.clock:
            clock = self.server.loader.clock
            with clock.changed:
                day = clock.day
                detail = {'/spawn': day.spawn_detail, '/event': day.event_detail, '/day': day.day_detail}[self.path]()
            self.respond(detail)
        elif self.path == '/prints' and self.server.loader.clock:
            clock = self.server.loader.clock
            with clock.changed:
                archive = clock.day.print_archive()
                day = clock.day.identity['id']
                start = clock.day.start // 1_000_000
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Length', str(len(archive)))
            self.send_header('X-Replay-Day', day)
            self.send_header('X-Replay-Start', str(start))
            self.end_headers()
            self.wfile.write(archive)
        elif self.path == '/frames' and self.server.loader.clock:
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                for data in self.server.loader.clock.stream():
                    self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.authorized():
            return
        loader = self.server.loader
        if self.path == '/cancel':
            with loader.lock:
                if loader.loading:
                    loader.cancelled = True
            return self.respond(loader.status())
        try:
            size = int(self.headers.get('Content-Length', '0'))
            # A bundle request carries the path of every picked file, so it needs
            # more room than a command that names one day.
            limit = 262144 if self.path in ('/bundle', '/import') else 512
            if not 0 < size <= limit:
                raise ValueError
            command = json.loads(self.rfile.read(size))
            if self.path == '/bundle':
                return self.respond(dict(days=probe(**command)))
            if self.path == '/import':
                loader.start_import(**command)
                return self.respond(loader.status())
            if self.path == '/load':
                loader.start(**command)
                return self.respond(loader.status())
            if self.path == '/cache':
                loader.start_cache(**command)
                return self.respond(loader.status())
            if self.path == '/slice':
                clock = loader.clock
                if not clock:
                    return self.send_error(404)
                pages = clock.slice_pages(**command)
                try:
                    for i, page in enumerate(pages):
                        if i == 0:
                            self.send_response(200)
                            self.send_header('Content-Type', 'application/x-ndjson')
                            self.end_headers()
                        self.wfile.write(json.dumps(page).encode() + b'\n')
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            if self.path == '/overlay':
                clock = loader.clock
                if not clock:
                    return self.send_error(404)
                # Resolve the earlier day under the clock lock, then read its
                # stored exports without it, so a frame is never held back.
                with clock.changed:
                    loaded, sessions = clock.day.session, clock.day.sessions
                return self.respond(overlay_page(sessions, loaded, **command))
            if self.path != '/control' or not loader.clock:
                return self.send_error(404)
            version = loader.clock.control(command)
        except (ValueError, TypeError):
            return self.send_error(400)
        self.respond(version)


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        server.secret = os.environ['REPLAY_KEY']
        server.loader = Loader()
        recover_staging()

        def stop(signum, frame):
            server.loader.shutdown()
            raise SystemExit

        signal.signal(signal.SIGTERM, stop)
        print(f'PORT {server.server_port}', flush=True)
        server.serve_forever()
