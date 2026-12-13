import numpy as np
import polars as pl

from apps.replay.inventory import NS
from apps.replay.sidecar import Replay, navigation, neighbors, regime_spans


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
