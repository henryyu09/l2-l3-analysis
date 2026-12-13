import numpy as np
import polars as pl
import pytest

from apps.replay.inventory import NS
from apps.replay.sidecar import Replay, boundary_row, counts, cumulative, instant_row


def test_day_prefix_excludes_future_and_replaces_recent_flags_with_observations():
    rows = pl.DataFrame({'filled_1000000000ns': [1, 1, 1], 'toxic_1000000000ns': [0, 1, 1]})
    prefix = cumulative({'BID': rows, 'ASK': rows})
    assert counts(prefix, 0, []) == dict(spawns=0, fills=0, toxic=0)
    assert counts(prefix, 2, [(True, False), (False, False)]) == dict(spawns=4, fills=3, toxic=0)
    assert counts(prefix, 2, []) == dict(spawns=4, fills=4, toxic=2)


def test_instant_row_prefers_the_print_over_the_fills_beside_it():
    # Two rows share the instant three: the trade print at row 1 and its FILL at
    # row 2. A marker on the instant names the print, and an instant without a
    # print names no row.
    stamps = np.array([1, 3, 3, 4])
    trades = np.array([1])
    assert instant_row(stamps, trades, 3, 3) == 1
    assert instant_row(stamps, trades, 4, 4) is None
    assert instant_row(stamps, np.array([]), 3, 3) is None
    # A print that the playhead has not reached names no row.
    assert instant_row(np.array([1, 3, 4]), np.array([2]), 3, 2) is None


def test_boundary_row_names_the_decision_at_one_instant():
    # The print and the F_LAST decision that closes the interval share an instant,
    # and the decision row follows the print.
    boundaries = np.array([2, 3])
    spawns = np.array([3, 5])
    assert boundary_row(boundaries, spawns, 3) == 2
    assert boundary_row(boundaries, spawns, 5) == 3
    # An instant without a decision names no row.
    assert boundary_row(boundaries, spawns, 1) is None
    assert boundary_row(boundaries, spawns, 4) is None


def test_exact_tick_and_spawn_details_regate_after_backward_selection():
    r = Replay.__new__(Replay)
    r.states = {'0': np.array([[1, 1, 100, 1], [2, 0, 101, 5]])}
    r.start, r.symbol, r.instrument = 0, 'ESH5', 5002
    r.identity = dict(dataset='bear', symbol=r.symbol, date='2025-03-11')
    r.ts = np.array([1, 3, 3, 4, NS+4])
    r.data = pl.DataFrame({'ts': r.ts, 'action': list('NNNFN'), 'side': 'B', 'px': 100,
                           'size': 2, 'oid': [1, 1, 2**53+1, 1, 1], 'flags': 128})
    r.limit, r.bounds = len(r.ts), (1, NS+4)
    r.boundaries = np.array([1])
    r.spawns = r.ts[r.boundaries]
    r.sides = {s: pl.DataFrame({'timestamp_ns': [3], 'filled_1000000000ns': int(s == 'BID'),
                                'toxic_1000000000ns': int(s == 'BID'), 'bid_px_00': 100, 'ask_px_00': 101,
                                'spread_tq': 1, 'bid_sz_00': 1, 'ask_sz_00': 5, 'regime': 'mid',
                                'p_no_fill': .7, 'p_benign': .2, 'p_toxic': .1,
                                'raw_p_no_fill': .8, 'raw_p_benign': .1, 'raw_p_toxic': .1})
               for s in ('BID', 'ASK')}
    r.prefix = cumulative(r.sides)
    r.index, r.reveal, r.pinned = -1, False, None
    r.command('display', [100, 5, True])
    bars = [[0]]
    r.seek(2)
    assert r.bar_markers(bars) == []
    assert r.event_detail() is None and r.spawn_detail() is None and r.day_detail()['regime'] is None
    r.command('select', dict(event=2, spawn=0, side='ASK', source='event'))
    assert r.source == 'event'
    assert r.event_detail() == dict(index=2, ns='3', action='N', side='B', price=100,
                                    size=2, order='9007199254740993', flags=128)
    assert r.spawn_detail() == dict(index=0, ns='3', side='ASK', status='Open', price=101, ahead=5,
                                    spread=1, bid=1, ask=5, regime='mid', raw=[.8, .1, .1], calibrated=[.7, .2, .1])
    r.command('event')
    assert r.spawn_detail()['status'] == 'Filled'
    assert r.bar_markers(bars) == [[0, False]]
    assert r.day_detail() == dict(**r.identity, regime='mid', spawns=2, fills=1, toxic=0)
    r.command('event')
    assert r.spawn_detail()['status'] == 'Toxic' and r.day_detail()['toxic'] == 1
    assert r.bar_markers(bars) == [[0, True]]
    r.command('select', dict(event=1, spawn=0, side='BID'))
    assert r.bar_markers(bars) == []
    assert r.source == 'spawn'
    before = r.day_detail()
    assert r.spawn_detail()['status'] == 'Open' and before['fills'] == 0
    r.command('reveal', True)
    assert r.spawn_detail()['status'] == 'Toxic'
    assert r.day_detail() == before
    assert r.bar_markers(bars) == [[0, True]]
    r.command('display', [100, 5, False])
    assert r.bar_markers(bars) == []
    r.command('seek', 3 / NS)
    assert r.source == 'time' and r.pinned is None

    # A marker names an instant in nanoseconds from the open. The trade print at
    # that instant is the selected row, not the FILL row beside it.
    r.trades = np.array([1])
    r.pinned = (0, 'BID')
    r.command('select', dict(at=3))
    assert (r.now, r.index, r.source, r.pinned) == (3, 2, 'event', None)
    assert r.event_detail()['index'] == 1
    r.command('select', dict(at=0))
    assert (r.now, r.index, r.source) == (1, 1, 'time')
    for bad in (-1, 86400 * NS + 1, 1.5, '3', None):
        with pytest.raises(ValueError):
            r.command('select', dict(at=bad))

    # Restore one of two simultaneous ticks, not the last tick at that time.
    r.stream = r.bounds
    saved = dict(ns='3', event=1, speed='max', source='spawn', sessionOnly=False,
                 pin=dict(index=0, side='ASK', ns='3'))
    r.playing = True
    r.resume(saved)
    assert r.index == 2 and r.pinned == (0, 'ASK') and r.speed == 'max'
    assert not r.playing and not r.reveal and r.day_detail() == before
    r.resume(dict(saved, event=50, pin=dict(index=0, side='ASK', ns='2')))
    assert r.index == 3 and r.pinned is None
    r.resume(dict(saved, ns='0'))
    assert r.now == 1 and r.pinned is None
    r.resume(dict(saved, ns=str(2*NS)))
    assert r.now == NS+4 and r.index == len(r.ts) and r.pinned is None

    # A print marker stops at the print row, so the decision boundary that closes
    # the interval stays unread and the Inspector keeps the previous regime.
    r.boundaries, r.spawns = np.array([2]), np.array([3])
    r.command('seek', 0)
    assert r.next_spawn == 0
    r.command('select', dict(at=3))
    assert (r.index, r.next_spawn) == (2, 0)
    # A regime marker reads the decision boundary at the same instant.
    r.command('select', dict(at=3, kind='regime'))
    assert (r.now, r.index, r.source, r.next_spawn) == (3, 3, 'event', 1)
    assert r.event_detail()['index'] == 2
    with pytest.raises(ValueError):
        r.command('select', dict(at=3, kind='spawn'))


def test_marker_selects_the_archive_print_or_side_less_auction_among_simultaneous_trades():
    r = Replay.__new__(Replay)
    r.start, r.bounds, r.limit = 0, (1, 5), 6
    r.ts = np.array([1, 3, 3, 3, 3, 5])
    r.trades = np.array([0, 2, 3, 4])
    r.data = pl.DataFrame({'side': list('BBBNAB')})
    selected = []
    # A marker names its own instant, so it never asks the seek to wrap a loop.
    r.seek = lambda now, stop, wrap=True: selected.append((now, stop, wrap))
    r.command('select', dict(at=3, kind='large', print=1))
    r.command('select', dict(at=3, kind='auction'))
    assert selected == [(3, 3, False), (3, 4, False)]
    for index in (None, -1, True, 0, 4):
        with pytest.raises(ValueError):
            r.command('select', dict(at=3, kind='large', print=index))
    with pytest.raises(ValueError):
        r.command('select', dict(at=1, kind='auction'))
