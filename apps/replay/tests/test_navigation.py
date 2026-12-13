import json
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from apps.replay.inventory import NS
from apps.replay.sidecar import Clock, Replay, navigation, neighbors, regime_spans


def test_navigation_indexes_decisions_not_outcomes_or_bookmarks():
    labels = pl.DataFrame({'timestamp_ns': [3, 1, 1, 2, 4],
                           'filled_1000000000ns': [1, 1, 1, 0, None],
                           'toxic_1000000000ns': [None, 0, 1, None, None]})
    tape = pl.DataFrame({'ts_event': [1, 2, 2, 4], 'size': [49, 50, 51, 60]})
    probs = pl.DataFrame({'timestamp_ns': [3, 1, 1, 2], 'regime': ['high', 'low', 'low', 'high']})
    index = navigation(labels, tape, probs)
    assert {k: v.tolist() for k, v in index.items()} == {
        'Fill': [1, 3], 'Toxic': [1], 'Large Trade': [2, 4], 'Regime Change': [2]}
    assert not navigation(labels, tape, probs.head(1))['Regime Change'].size


def test_regime_spans_keep_missing_regimes_as_gaps():
    probs = pl.DataFrame({'timestamp_ns': [3 * NS, 1 * NS, 1 * NS, 2 * NS],
                          'regime': ['high', 'low', 'low', None]})
    assert regime_spans(probs, 0) == [[1.0, 'low'], [2.0, None], [3.0, 'high']]
    assert regime_spans(pl.DataFrame({'timestamp_ns': [NS], 'regime': ['mid']}), NS) == [[0.0, 'mid']]
    # A leading missing regime adds no edge, so the layer shades nothing there.
    assert regime_spans(pl.DataFrame({'timestamp_ns': [NS], 'regime': [None]}), NS) == []


def test_neighbors_are_strict_and_bounded_at_nanosecond_precision():
    times = np.array([NS, NS+1, NS+2])
    assert neighbors(times, NS+1, (NS, NS+2), NS) == [0, 2e-9]
    assert neighbors(times, NS+1, (NS+1, NS+1), NS) == [None, None]
    assert neighbors(times, NS, (NS, NS+1), NS) == [None, 1e-9]


def test_session_clamp_max_and_backward_seek_restore_gates():
    replay = Replay.__new__(Replay)
    replay.states = {'0': np.array([[1, 1, 100, 1]])}
    replay.start, replay.symbol, replay.instrument = 0, 'ESH5', 5002
    replay.ts = np.array([0, 3, 4, NS+4, NS+4, NS+9])
    replay.coverage, replay.stream = (3, NS+4), (0, NS+9)
    replay.boundaries = np.array([1, 3])
    replay.spawns = replay.ts[replay.boundaries]
    replay.sides = {'BID': pl.DataFrame({'filled_1000000000ns': [1, 0], 'toxic_1000000000ns': [1, None]})}
    replay.data = pl.DataFrame({'ts': replay.ts, 'action': list('NNFNNN'), 'side': 'B', 'px': 100,
                                'size': 2, 'oid': 1, 'flags': 128})
    replay.index, replay.now, replay.pinned = -1, 0, None
    replay.command('session', True)
    assert replay.now == 3
    replay.command('play', True)
    replay.advance_max(float('inf'))
    assert replay.now == NS+4 and replay.index == 5 and not replay.playing
    assert replay.labels[0][1].fill_time_ns == 4
    replay.command('session', False)
    replay.command('event')
    assert replay.now == NS+9
    replay.command('session', True)
    assert replay.now == NS+4
    replay.command('spawn', -1)
    assert replay.index == 4
    replay.command('spawn', -1)
    assert replay.now == 3 and replay.labels[0][1].fill_time_ns < 0


def test_a_move_keeps_the_pinned_spawn_and_the_speed():
    # A bar step uses the move action, which moves the playhead without dropping
    # the pinned spawn, while a plain seek still clears it.
    replay = Replay.__new__(Replay)
    replay.states = {'0': np.array([[1, 1, 100, 1]])}
    replay.start, replay.symbol, replay.instrument = 0, 'ESH5', 5002
    replay.ts = np.array([1, 3, 4, NS + 4])
    replay.data = pl.DataFrame({'ts': replay.ts, 'action': list('NNNN'), 'side': 'B', 'px': 100,
                               'size': 2, 'oid': 1, 'flags': 128})
    replay.limit, replay.bounds = len(replay.ts), (1, NS + 9)
    replay.boundaries = np.array([0])
    replay.spawns = replay.ts[replay.boundaries]
    replay.index, replay.now, replay.pinned = -1, 0, None
    replay.seek(0)
    replay.index, replay.now, replay.next_spawn = 1, 3, 1
    replay.pinned, replay.playing, replay.speed = (0, 'BID'), True, 5
    replay.command('move', 3 / NS)
    assert (replay.now, replay.pinned, replay.speed, replay.playing) == (3, (0, 'BID'), 5, True)
    replay.command('move', (NS + 4) / NS)
    assert (replay.now, replay.index, replay.pinned) == (NS + 4, 4, (0, 'BID'))
    replay.command('seek', (NS + 4) / NS)
    assert replay.pinned is None and replay.playing


def bare(stamps, rows=None):
    """A bare replay over one day of events, with one decision per event."""
    replay = Replay.__new__(Replay)
    # One resting order a side, so every decision samples a queue of its own.
    replay.states = {'0': np.array([[1, 1, 100, 1], [2, 0, 101, 5]])}
    replay.start, replay.symbol, replay.instrument = 0, 'ESH5', 5002
    replay.ts = np.asarray(stamps)
    replay.data = pl.DataFrame({'ts': replay.ts, 'action': ['N'] * len(replay.ts), 'side': 'B', 'px': 100,
                                'size': 2, 'oid': 1, 'flags': 128})
    replay.boundaries = np.arange(len(replay.ts))
    replay.spawns = replay.ts[replay.boundaries]
    if rows is None:
        rows = decisions(replay.spawns.tolist())
    replay.sides = {'BID': rows, 'ASK': rows}
    replay.limit, replay.bounds = len(replay.ts), (int(replay.ts[0]), int(replay.ts[-1]))
    replay.index, replay.now, replay.pinned, replay.next_spawn = -1, 0, None, 0
    replay.session_only, replay.playing, replay.reveal, replay.speed = False, False, False, 1
    replay.seek(int(replay.ts[0]))
    return replay


def decisions(instants, toxic=None):
    """The stored row of each decision, with the columns that a detail reads."""
    count = len(instants)
    return pl.DataFrame({'timestamp_ns': instants, 'filled_1000000000ns': [1] * count,
                         'toxic_1000000000ns': [0] * count if toxic is None else toxic,
                         'bid_px_00': [100] * count, 'ask_px_00': [101] * count,
                         'spread_tq': [1] * count, 'bid_sz_00': [1] * count, 'ask_sz_00': [5] * count,
                         'regime': ['mid'] * count, 'p_no_fill': [.7] * count, 'p_benign': [.2] * count,
                         'p_toxic': [.1] * count, 'raw_p_no_fill': [.8] * count,
                         'raw_p_benign': [.1] * count, 'raw_p_toxic': [.1] * count})


@pytest.mark.parametrize('speed', [5, 'max'])
@pytest.mark.parametrize('start,last', [(2, 5), (3, 5), (4, 5), (2, 3), (3, 3)])
def test_clock_publishes_two_crossings_without_losing_the_pin(monkeypatch, speed, start, last):
    replay = bare([i * NS for i in range(1, last + 1)])
    replay.identity = {'id': 'day'}
    replay.stream = replay.coverage = replay.bounds
    replay.interval, replay.depth, replay.markers = 1000, 5, False
    replay.trades, replay.tape = np.array([]), pl.DataFrame()
    replay.bars = {1000: SimpleNamespace(through=lambda n: [])}
    replay.regimes, replay.auctions, replay.navigation = [], [], {}
    replay.open_price, replay.largest = None, 0
    replay.day_detail = lambda: dict(regime='mid')
    replay.report = lambda: {}
    replay.command('select', dict(event=1, spawn=1, side='ASK'))
    replay.command('move', start)
    now = 0
    monkeypatch.setattr('apps.replay.sidecar.monotonic', lambda: now)
    clock = Clock(replay)
    monkeypatch.setattr(clock.changed, 'wait_for', lambda *args: None)
    clock.control(dict(action='speed', value=speed))
    loop = dict(action='loop', value=dict(day='day', value=[1, 3, True]))
    clock.control(loop)
    clock.control(dict(action='play', value=True))
    stream = clock.stream()

    def read():
        return json.loads(next(stream).removeprefix(b'data: '))

    cycle = [1] if speed == 'max' else [2.25, 1]
    expected = ([2, 1] if start < 3 else [1, *cycle]) + cycle
    for stamp in expected:
        frame = read()
        selection = frame['selection']
        assert (frame['time'], selection['ns']) == (stamp, str(round(stamp * NS)))
        assert (frame['speed'], frame['playing'], selection['pinned']) == (speed, True, True)
        assert (selection['spawn']['index'], selection['spawn']['side']) == (1, 'ASK')
        now += .25
    assert frame['transientCursor']
    clock.control(dict(action='loop', value=dict(day='day', value=None)))
    assert read()['transientCursor']
    clock.control(dict(action='play', value=False))
    assert read()['transientCursor']
    clock.control(dict(action='play', value=True))
    assert read()['transientCursor']
    now += .25
    assert not read()['transientCursor']
    if last > 3:
        clock.control(dict(action='seek', value=3))
        clock.control(dict(action='play', value=True))
        clock.control(loop)
        assert read()['time'] == 1
        clock.control(dict(action='move', value=dict(day='day', value=2)))
        assert not read()['transientCursor']


def test_a_paused_cursor_does_not_wrap_and_a_lost_range_stops_the_loop():
    replay = bare([(i + 1) * NS for i in range(5)])
    replay.command('loop', [1.0, 3.0, True])
    # A pause holds the playhead wherever the user left it.
    replay.seek(4 * NS)
    assert replay.now == 4 * NS
    # A range that the active bounds no longer hold cannot wrap, so the loop
    # stops instead of seeking to an instant outside them.
    replay.coverage = (2 * NS, 4 * NS)
    replay.command('session', True)
    assert replay.loop is None and not replay.looping
    for value in ([1, 3, True], [2, 5, True]):
        replay.command('loop', [2, 4, True])
        replay.command('loop', value)
        assert replay.loop is None and not replay.looping
    # A malformed range states why it is refused and leaves the loop alone.
    for value in ([3.0, 1.0, True], [1.0, 1.0, True], [0.0, 90000.0, True], [1.0, 2.0], 'range'):
        with pytest.raises(ValueError):
            replay.command('loop', value)


def test_delayed_range_clear_and_move_cannot_change_another_days_clock():
    replay = bare([NS, 2 * NS, 3 * NS])
    replay.identity = dict(id='new')
    clock = Clock(replay)
    clock.control(dict(action='loop', value=dict(day='new', value=[1, 3, True])))
    anchor = clock.anchor
    for action, value in [('loop', [1, 2, True]), ('loop', None), ('move', 2)]:
        with pytest.raises(ValueError, match='Replay day changed'):
            clock.control(dict(action=action, value=dict(day='old', value=value)))
        assert (clock.version, clock.anchor, replay.now) == (1, anchor, NS)
        assert replay.loop == (NS, 3 * NS) and replay.looping


def test_a_move_keeps_a_pinned_decision_past_the_rolling_window():
    instants = [(i + 1) * NS for i in range(30)]
    toxic = [0] * 30
    toxic[2] = 1
    replay = bare(instants, decisions(instants, toxic=toxic))
    replay.command('select', dict(event=2, spawn=2, side='BID'))
    assert replay.pinned == (2, 'BID')
    # A bar step of thirty seconds leaves the window that the live labels roll
    # through, and the pinned decision keeps its stored row and observed outcome.
    replay.command('move', 30.0)
    assert replay.pinned == (2, 'BID')
    assert replay.spawn_detail() == dict(index=2, ns=str(3 * NS), side='BID', status='Toxic', price=100,
                                         ahead=None, spread=1, bid=1, ask=5, regime='mid',
                                         raw=[.8, .1, .1], calibrated=[.7, .2, .1])


def test_a_move_before_a_pinned_decision_states_its_identity_alone():
    instants = [(i + 1) * NS for i in range(30)]
    replay = bare(instants, decisions(instants))
    replay.command('select', dict(event=10, spawn=10, side='ASK'))
    assert replay.spawn_detail()['status'] == 'Open'
    # Moving back before the decision keeps it pinned, and its price and outcome
    # stay unstated because the playhead has not reached them again.
    replay.command('move', 2.0)
    assert replay.pinned == (10, 'ASK')
    assert replay.spawn_detail() == dict(index=10, ns=str(11 * NS), side='ASK', status='Pending', price=None,
                                         ahead=None, spread=None, bid=None, ask=None, regime=None,
                                         raw=[None, None, None], calibrated=[None, None, None])
