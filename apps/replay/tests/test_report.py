from collections import deque

import numpy as np
import polars as pl
import pytest

from apps.replay.inventory import NS
from apps.replay.sidecar import (Clock, Replay, day_summary, regime_coverage, regime_totals, slice_bounds,
                                 slice_indexes)
from qsim.l3_recon import ActiveLabel, Book

START = 1741644000 * NS
# Four decisions one second apart at most, over one resting order per side.
STAMPS = [START + offset for offset in (0, 100 * 1000000, NS, 2 * NS)]
BOUNDARY = 128


def decisions():
    count = len(STAMPS)
    return pl.DataFrame({
        'timestamp_ns': STAMPS, 'regime': ['mid'] * count, 'spread_tq': [1] * count,
        'bid_sz_00': [5] * count, 'ask_sz_00': [6] * count,
        'bid_px_00': [100] * count, 'ask_px_00': [104] * count,
        # One resolved fill, one resolved adverse move, one prediction gap and one
        # label the export has not settled yet.
        'filled_1000000000ns': [1, 0, 1, None], 'toxic_1000000000ns': [0, 1, None, None],
        'p_no_fill': [0.2, 0.4, None, 0.5], 'p_benign': [0.5] * count, 'p_toxic': [0.3] * count,
        'raw_p_no_fill': [0.5] * count, 'raw_p_benign': [0.3] * count, 'raw_p_toxic': [0.2] * count})


def live(index, fill_time_ns):
    """One live FIFO label, as the replay holds it while the decision is open."""
    label = ActiveLabel(STAMPS[index], 100)
    label.fill_time_ns = fill_time_ns
    return label


def replay(with_ask=True, at=1):
    """A Replay stub with a live cursor, so the export runs as the handler runs it.

    The cursor has consumed the F_LAST row of every decision up to and including
    decision at, and it holds one live label per side for the last decision, which
    the export must read through instead of the stored labels.
    """
    r = Replay.__new__(Replay)
    r.identity = {'id': 'bear:2025-03-11'}
    r.start, r.end, r.symbol, r.instrument, r.interval = START, START + 86400 * NS, 'ESH5', 5002, 1000
    rows = [(STAMPS[0], 'A', 'B', 100, 7, 1, 0)]
    if with_ask:
        rows.append((STAMPS[0], 'A', 'A', 104, 4, 2, 0))
    rows += [(ts, 'N', 'N', 0, 0, 0, BOUNDARY) for ts in STAMPS]
    r.data = pl.DataFrame(rows, orient='row', schema={
        'ts_event': pl.Int64, 'action': pl.String, 'side': pl.String, 'price_tq': pl.Int64,
        'size': pl.Int64, 'order_id': pl.Int64, 'flags': pl.Int64})
    r.ts = r.data['ts_event'].to_numpy()
    r.boundaries = np.flatnonzero(r.data['flags'].to_numpy() & BOUNDARY)
    r.spawns = r.ts[r.boundaries]
    r.sides = {side: decisions() for side in ('BID', 'ASK')}
    r.states = {'0': np.zeros((0, 4), dtype=np.uint64)}
    r.book = Book()
    r.index, r.now, r.next_spawn, r.pinned = int(r.boundaries[at]) + 1, STAMPS[at], at + 1, None
    r.reveal = False
    # The decision at the cursor is still open: its label has not filled yet,
    # though the stored labels say it will.
    r.labels = deque([(side, live(at, -1), 1, None, [[0, 7, 0]]) for side in ('BID', 'ASK')])
    return r


def export(r, **options):
    """One page exported the way the handler does it: snapshot, then export."""
    return r.export_slice(now=r.now - r.start, interval=r.interval, reached=r.next_spawn,
                          outcomes=r.observed(), reveal=r.reveal, **options)


def test_slice_bounds_keep_a_decision_at_each_endpoint_and_stop_at_the_playhead():
    # The playhead is ten seconds from the open. A causal slice with an end past
    # it stops at the playhead itself, which stays inside the slice.
    assert slice_bounds(0, 20 * NS, 10 * NS, False) == (0, 10 * NS)
    assert slice_bounds(4 * NS, 6 * NS, 10 * NS, False) == (4 * NS, 6 * NS)
    assert slice_bounds(9 * NS, 10 * NS, 10 * NS, False) == (9 * NS, 10 * NS)
    # Only the whole-day switch exports the decisions after the cursor.
    assert slice_bounds(0, 20 * NS, 10 * NS, True) == (0, 20 * NS)
    for bad in ((0, 1.5), (-1, 1), (2, 1), (0, 86400 * NS + 1), (True, 1), ('0', 1)):
        with pytest.raises(ValueError):
            slice_bounds(*bad, 86400 * NS, True)
    with pytest.raises(ValueError):
        slice_bounds(11 * NS, 20 * NS, 10 * NS, False)


def test_slice_indexes_keep_a_decision_at_each_endpoint():
    spawns = np.array([0, 10, 20, 30])
    assert slice_indexes(spawns, 10, 20) == (1, 3)
    assert slice_indexes(spawns, 0, 0) == (0, 1)
    assert slice_indexes(spawns, 11, 19) == (2, 2)


def test_export_slice_stops_at_the_playhead_unless_the_whole_day_is_on():
    r = replay(at=2)
    causal = export(r, start=0, end=2 * NS)
    assert causal['end'] == str(START + NS)
    assert [row['ns'] for row in causal['rows'][::2]] == [str(ts) for ts in STAMPS[:3]]
    whole = export(r, start=0, end=2 * NS, whole=True)
    assert whole['end'] == str(START + 2 * NS)
    assert [row['ns'] for row in whole['rows'][::2]] == [str(ts) for ts in STAMPS]


def test_export_slice_stops_at_the_decision_that_the_cursor_reached():
    # An event step stops on the trade print of an instant, before the F_LAST row
    # that closes the same instant, so the playhead time alone would export a
    # decision the replay has not reached.
    r = replay(at=1)
    r.index, r.next_spawn = int(r.boundaries[1]), 1
    causal = export(r, start=0, end=2 * NS)
    assert [row['ns'] for row in causal['rows'][::2]] == [str(STAMPS[0])]
    # The same cursor with the whole-day switch keeps the stored decisions.
    assert len(export(r, start=0, end=2 * NS, whole=True)['rows']) == 8


def test_export_slice_states_only_the_labels_the_replay_has_observed():
    r = replay(at=3)
    r.labels = deque([
        ('BID', live(0, -1), 0, None, []), ('ASK', live(0, START + 1), 1, 1, []),
        ('BID', live(1, STAMPS[1] + 1), 1, 0, []), ('ASK', live(1, -1), 0, None, []),
        ('BID', live(2, STAMPS[2] + 1), 1, 1, []), ('ASK', live(2, -1), 1, 0, []),
        ('BID', live(3, -1), 1, 0, []), ('ASK', live(3, -1), 1, 1, []),
    ])
    rows = export(r, start=0)['rows']
    assert [(row['fill'], row['adverse']) for row in rows] == [
        (0, None), (1, 1), (1, 0), (0, None), (1, None), (None, None), (None, None), (None, None)]
    # The whole-day switch states the stored labels, including the future ones.
    assert [(row['fill'], row['adverse']) for row in export(r, start=0, end=3 * NS, whole=True)['rows']] == [
        pair for pair in [(1, 0), (0, 1), (1, None), (None, None)] for _ in ('BID', 'ASK')]


def test_slice_pages_keep_the_original_day_clock_and_boundary_decisions(monkeypatch):
    monkeypatch.setattr('apps.replay.sidecar.SLICE_PAGE', NS)
    stamps = [START + offset for offset in (0, NS - 1, NS, NS + 1)]
    monkeypatch.setattr(f'{__name__}.STAMPS', stamps)
    r = replay(at=3)
    r.labels[0][1].fill_time_ns = stamps[-1]
    clock = Clock(r)
    pages = clock.slice_pages(r.identity['id'], 0, 2 * NS, 'BOTH', 'both', False)
    first = next(pages)
    assert first['next'] == NS + 1
    assert [row['ns'] for row in first['rows'][::2]] == list(map(str, stamps[:3]))
    r.now, r.interval, r.next_spawn, r.reveal = START, 5000, 0, True
    r.labels.clear()
    clock.day = replay(at=0)
    last, = pages
    assert last['next'] is None and last['end'] == first['end'] == str(stamps[-1])
    assert [(row['ns'], row['side'], row['bar_ns'], row['fill']) for row in last['rows']] == [
        (str(stamps[-1]), 'BID', str(START + NS), 1), (str(stamps[-1]), 'ASK', str(START + NS), None)]


def test_export_slice_carries_one_row_per_side_with_ahead_bar_time_and_labels():
    r = replay(at=3)
    cursor, book = (r.index, r.now, r.next_spawn), r.book.snapshot()
    rows = export(r, start=0)['rows']
    assert [row['side'] for row in rows[:2]] == ['BID', 'ASK']
    assert rows[0] == dict(index=0, ns=str(STAMPS[0]), bar_ns=str(START), side='BID', price=100, ahead=7,
                           spread=1, bid=5, ask=6, regime='mid', raw=[0.5, 0.3, 0.2],
                           calibrated=[0.2, 0.5, 0.3], fill_probability=0.8, fill=1, adverse=0)
    # The ask side measures its own touch queue and price, and the second
    # decision carries the adverse label instead of the first one.
    assert (rows[1]['price'], rows[1]['ahead'], rows[1]['adverse']) == (104, 4, 0)
    assert (rows[3]['fill'], rows[3]['adverse']) == (0, 1)
    # A print one second into the day starts its own bar, and the empty cells stay
    # empty: an unsettled label and a missing prediction are never a zero.
    assert rows[4]['bar_ns'] == str(START + NS) and rows[4]['fill_probability'] is None
    assert rows[4]['fill'] == 1 and rows[6]['fill'] is None
    # The export replays its own book and snapshots its own cursor, so the live
    # replay keeps the cursor and the book that it had.
    assert (r.index, r.now, r.next_spawn) == cursor and r.book.snapshot() == book


def test_export_slice_respects_the_side_and_probability_filters():
    r = replay(at=3)
    ask = export(r, start=0, side='ASK', probability='raw')['rows']
    assert {row['side'] for row in ask} == {'ASK'}
    assert (ask[0]['fill_probability'], ask[0]['raw']) == (0.5, [0.5, 0.3, 0.2])
    # Both series stay in every row; the filter names the one the chart reads.
    assert export(r, start=0, side='BID')['rows'][0]['fill_probability'] == 0.8
    for bad in (dict(side='MID'), dict(probability='toxic'), dict(whole='yes'), dict(start=1.5)):
        with pytest.raises(ValueError):
            export(r, **bad)


def test_export_slice_leaves_a_missing_queue_depth_empty():
    rows = export(replay(with_ask=False, at=3), start=0)['rows']
    assert rows[0]['ahead'] == 7 and rows[1]['ahead'] is None


def test_day_summary_reports_known_prints_ticks_vwap_and_levels():
    sides = {side: pl.DataFrame({'p_no_fill': [0.2, None], 'raw_p_no_fill': [0.5, 0.5],
                                 'filled_1000000000ns': [1, 0]}) for side in ('BID', 'ASK')}
    summary = day_summary(START, START + 23 * 3600 * NS, np.array([100, 104, 108]), np.array([1, 2, 1]),
                          np.array([START, START + 2 * NS]), sides)
    assert summary['session'] == dict(open='2025-03-10 22:00:00', close='2025-03-11 21:00:00')
    assert (summary['prints'], summary['volume']) == (3, 4)
    assert summary['ticks'] == dict(high=108, low=100, span=8)
    # Four contracts weighted at ticks 100, 104 and 108 average to 104 ticks.
    assert summary['vwap'] == 26.0
    assert summary['levels'] == dict(poc=104, vah=108, val=100)
    # Two decisions are four spawns, one per side, and one step over a second.
    assert (summary['spawns'], summary['gaps']) == (4, 1)
    assert summary['brier'] == dict(samples=2, raw=0.25, calibrated=0.04)


def test_day_summary_leaves_a_day_that_cannot_supply_a_value_empty():
    sides = {side: pl.DataFrame({'p_no_fill': [None], 'raw_p_no_fill': [None],
                                 'filled_1000000000ns': [None]}) for side in ('BID', 'ASK')}
    summary = day_summary(START, START + 23 * 3600 * NS, np.array([], dtype=np.int64),
                          np.array([], dtype=np.int64), np.array([], dtype=np.int64), sides)
    assert (summary['prints'], summary['volume']) == (0, 0)
    assert summary['ticks'] == dict(high=None, low=None, span=None)
    assert summary['vwap'] is None and summary['levels'] is None
    assert (summary['spawns'], summary['gaps']) == (0, 0)
    assert summary['brier'] == dict(samples=0, raw=None, calibrated=None)


def test_regime_coverage_counts_named_decisions_and_leaves_the_gaps_out():
    names, totals = regime_totals(['high', 'high', 'unassigned', None, 'mid'])
    assert names == ['high', 'mid']
    assert regime_coverage(names, totals, 2) == dict(named=[['high', 2], ['mid', 0]],
                                                     decisions=2, missing=0)
    assert regime_coverage(names, totals, 5) == dict(named=[['high', 2], ['mid', 1]],
                                                     decisions=5, missing=2)
