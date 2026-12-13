import numpy as np
import polars as pl
import pytest

from apps.replay.inventory import NS
from apps.replay.sidecar import INTERVALS, Bars, Replay, VolumeProfile, volume_profile

START = 1741644000 * NS


def test_profile_poc_and_tied_value_area_expansion():
    prices = np.array([100, 101, 102, 103, 104, 105, 106])
    sizes = np.array([10, 20, 40, 10, 10, 5, 5])
    profile = volume_profile(prices, sizes)
    assert [row[2] for row in profile['rows']] == [10, 20, 40, 10, 10, 5, 5]
    assert [i for i, row in enumerate(profile['rows']) if row[4]] == [2] and profile['total'] == 100
    # 40 at the POC, then 20 on the larger left side gives 60.
    # Equal neighbours of 10 expand to both sides, giving 80 of 100.
    assert [row[3] for row in profile['rows']] == [1, 1, 1, 1, 0, 0, 0]
    assert [row[4] for row in profile['rows']] == [0, 0, 1, 0, 0, 0, 0]
    # The levels name traded ticks: the POC at 102 and the bounds at 103 and 100.
    assert profile['levels'] == dict(poc=102, vah=103, val=100)
    assert all(profile['rows'][i][1] == profile['rows'][i + 1][0]
               for i in range(len(profile['rows']) - 1))
    assert profile['rows'][0][0] == 24.875 and profile['rows'][-1][1] == 26.625


def test_profile_groups_ticks_into_about_thirty_rows():
    profile = volume_profile(np.arange(100, 161), np.ones(61, dtype=int))
    # 61 ticks at width round(61 / 30) = 2 give 30 full rows and one row of 1.
    assert len(profile['rows']) == 31
    assert [row[2] for row in profile['rows']] == [2] * 30 + [1]
    assert profile['rows'][-1][0] == 39.875 and profile['rows'][-1][1] == 40.125


def test_profile_prefix_excludes_larger_future_trades():
    prices = np.array([100, 101, 102, 102, 200])
    sizes = np.array([10, 30, 10, 999, 999])
    prefix = volume_profile(prices, sizes, 3)
    assert prefix == volume_profile(prices[:3], sizes[:3])
    assert prefix['total'] == 50 and prefix['levels'] == dict(poc=101, vah=102, val=100)
    assert [row[2] for row in prefix['rows']] == [10, 30, 10]
    assert prefix['rows'][-1][1] == 25.625
    assert VolumeProfile(prices, sizes).through(3) == prefix
    full = volume_profile(prices, sizes)
    # At full range the row width is 3 ticks, so row 0 holds prices 100 to 102.
    assert full['total'] == 2048 and full['levels']['poc'] == 102


def test_profile_rewind_shrinks_and_matches_fresh_prefixes():
    prices = np.array([100, 104, 101, 102, 103])
    sizes = np.array([5, 5, 10, 20, 10])
    profile = VolumeProfile(prices, sizes)
    seen = {}
    for count in (5, 2, 5, 3, 0, 4, 1, 5):
        seen[count] = profile.through(count)
        assert seen[count] == volume_profile(prices, sizes, count)
    assert [seen[count]['total'] for count in (5, 4, 2, 0)] == [50, 40, 10, 0]
    assert seen[0] == dict(rows=[], levels=None, total=0)
    # Counts 5, 4 and 2 share the 100 to 104 range, so rows compare directly.
    for earlier, later in zip((2, 4), (4, 5)):
        assert all(a[2] <= b[2] for a, b in zip(seen[earlier]['rows'], seen[later]['rows']))
    with pytest.raises(ValueError):
        volume_profile(prices, sizes, 6)
    with pytest.raises(ValueError):
        profile.through(-1)


def test_volume_bars_attribute_boundaries_and_show_partial_bar():
    sizes = np.array([2, 3, 5, 7, 11, 13])
    bars = Bars(np.array([0, 1, NS - 1, NS, NS + 1, 2 * NS]),
                np.array([10., 12, 11, 20, 19, 30]), 1000,
                np.r_[0, np.cumsum(sizes)])
    assert bars.through(0) == []
    assert bars.through(3) == [[0, 10, 12, 10, 11, 10, 3]]
    # The trade at exactly NS opens the next bar.
    assert bars.through(4) == [[0, 10, 12, 10, 11, 10, 3], [1, 20, 20, 20, 20, 7, 1]]
    # The current bar holds only trades through the playhead count.
    assert bars.through(5) == [[0, 10, 12, 10, 11, 10, 3], [1, 20, 20, 19, 19, 18, 2]]
    assert bars.through(6)[-1] == [2, 30, 30, 30, 30, 13, 1]
    assert bars.through(6, 2) == [[1, 20, 20, 19, 19, 18, 2], [2, 30, 30, 30, 30, 13, 1]]


def test_volume_bars_at_every_interval_boundaries():
    for interval in INTERVALS:
        width = interval * 1000000
        sizes = np.array([5, 6, 7, 8])
        bars = Bars(np.array([START, START + width - 1, START + width, START + width + 1]),
                    np.array([1., 2, 3, 4]), interval, np.r_[0, np.cumsum(sizes)])
        assert bars.through(3) == [[START / NS, 1, 2, 1, 2, 11, 2],
                                   [(START + width) / NS, 3, 3, 3, 3, 7, 1]]
        assert bars.through(4, 1) == [[(START + width) / NS, 3, 4, 3, 4, 15, 2]]


def test_profile_target_rows_group_large_and_small_spans():
    prices, sizes = np.arange(100, 700), np.ones(600, dtype=int)
    assert len(volume_profile(prices, sizes, target_rows=120)['rows']) == 120
    assert len(volume_profile(prices, sizes, target_rows=10)['rows']) == 10
    assert len(volume_profile(prices, sizes, target_rows=30)['rows']) == 30
    assert volume_profile(prices, sizes) == volume_profile(prices, sizes, target_rows=30)
    # A span below the target keeps one tick per row instead of padding rows.
    small = volume_profile(np.arange(100, 107), np.ones(7, dtype=int), target_rows=120)
    assert len(small['rows']) == 7 and [row[2] for row in small['rows']] == [1] * 7
    for bad in (9, 121, 0, 30.0, '30', True, None):
        with pytest.raises(ValueError):
            volume_profile(prices, sizes, target_rows=bad)


def test_profile_row_width_rounds_half_spans_to_even():
    # 25 ticks at target 10 is 2.5 ticks per row and 35 ticks is 3.5. Python
    # round sends 2.5 down to 2 and 3.5 up to 4, so row volumes show the width.
    narrow = volume_profile(np.arange(100, 125), np.ones(25, dtype=int), target_rows=10)
    assert [row[2] for row in narrow['rows']] == [2] * 12 + [1]
    wide = volume_profile(np.arange(100, 135), np.ones(35, dtype=int), target_rows=10)
    assert [row[2] for row in wide['rows']] == [4] * 8 + [3]


def test_profile_poc_and_value_area_recompute_on_grouped_rows():
    # Forty ticks at target 10 group by four ticks per row. Per-tick volume
    # peaks in the second row, but grouping merges the third block, so the
    # grouped POC is row 2 and the Value Area recomputes on grouped rows.
    sizes = np.array([10, 10, 10, 10, 15, 15, 0, 0, 12, 12, 12, 12] + [1] * 28)
    grouped = volume_profile(np.arange(100, 140), sizes, target_rows=10)
    assert len(grouped['rows']) == 10
    assert [row[2] for row in grouped['rows']][:3] == [40, 30, 48]
    assert [i for i, row in enumerate(grouped['rows']) if row[4]] == [2] and grouped['total'] == 146
    assert [row[3] for row in grouped['rows']] == [1, 1, 1] + [0] * 7
    assert [row[4] for row in grouped['rows']] == [0, 0, 1] + [0] * 7
    assert grouped['levels'] == dict(poc=108, vah=111, val=100)
    tied = volume_profile(np.array([100, 101, 102]), np.array([20, 20, 10]), target_rows=120)
    assert tied['levels']['poc'] == 100


def test_profile_causal_at_non_default_granularity():
    # The prefix spans 150 ticks, so target 10 groups 15 ticks per row and
    # target 120 keeps one tick per row. The two later trades dwarf it.
    prices = np.r_[np.arange(100, 250), [900, 900]]
    sizes = np.r_[np.ones(150, dtype=int), [999, 999]]
    tracker = VolumeProfile(prices, sizes)
    small = tracker.through(150, 10)
    assert small == volume_profile(prices, sizes, 150, target_rows=10)
    assert len(small['rows']) == 10 and small['total'] == 150
    # Seek past the two later trades and back with a target of 120 rows.
    forward = tracker.through(152, 120)
    assert forward == volume_profile(prices, sizes, 152, target_rows=120)
    assert forward['total'] == 2148 and forward['levels']['poc'] == 900
    back = tracker.through(150, 120)
    assert back == volume_profile(prices, sizes, 150, target_rows=120)
    assert len(back['rows']) == 150 and back['total'] == 150
    assert back['rows'][-1][1] == 62.375
    # Return to a target of 10 rows to restore the original prefix profile.
    assert tracker.through(150, 10) == small


def test_display_command_toggles_profile_and_legacy_shape_defaults_off():
    replay = Replay.__new__(Replay)
    replay.command('display', [100, 5, True, True, 120])
    assert replay.volume_profile is True and replay.profile_rows == 120
    replay.command('display', [100, 5, False])
    # Legacy-shape rule: a 3-element command has no profile field, so it defaults profile off.
    # It also carries no target row count, so the granularity falls back to 30.
    assert replay.volume_profile is False and replay.markers is False and replay.profile_rows == 30
    replay.command('display', [100, 5, False, True])
    assert replay.volume_profile is True and replay.profile_rows == 30
    replay.command('display', [100, 5, False, False])
    assert replay.volume_profile is False
    replay.command('display', [100, 5, False, True, 45])
    assert replay.profile_rows == 45
    for bad in (9, 121, 30.5, '120', True, None):
        with pytest.raises(ValueError):
            replay.command('display', [100, 5, False, True, bad])
    assert replay.profile_rows == 45
    with pytest.raises(ValueError):
        replay.command('display', [100, 5, False, 'yes'])
    with pytest.raises(ValueError):
        replay.command('display', [100, 5, False, True, True, 30])


def test_frame_omits_profile_when_disabled_and_includes_it_when_enabled():
    class Book:
        bids = []
        asks = []

        def _level_info(self, levels, i):
            return []

    class BarsStub:
        def through(self, n):
            return []

    replay = Replay.__new__(Replay)
    replay.book = Book()
    replay.start, replay.now, replay.index = 0, 999, 3
    replay.ts, replay.bounds = np.array([0, 1, 2]), (0, 2)
    replay.trades = np.array([0, 1, 2])
    replay.tape = pl.DataFrame({'ts_event': [0, 1, 2], 'side': ['B', 'A', 'B'],
                                'price_tq': [100, 250, 399], 'size': [1, 2, 1], 'acc': [1, 1, 2]})
    # The largest print of the day, which the header reads for the large-trade class.
    replay.largest = int(replay.tape['size'].max())
    # The first traded price of the session, which an overlay day maps onto.
    replay.open_price = int(replay.tape['price_tq'][0])
    replay.profile = VolumeProfile(np.array([100, 250, 399]), np.array([1, 2, 1]))
    replay.bars = {1000: BarsStub()}
    replay.interval, replay.depth, replay.markers, replay.volume_profile = 1000, 5, False, False
    replay.labels, replay.next_spawn = [], 0
    replay.prefix = np.zeros((2, 1), dtype=int)
    replay.identity = dict(dataset='bear', symbol='ESH5', date='2025-03-11', begin='0', end='1')
    replay.sides = {s: pl.DataFrame({'timestamp_ns': [0], 'p_no_fill': [.7], 'p_toxic': [.1],
                                     'raw_p_no_fill': [.8], 'raw_p_toxic': [.2], 'regime': ['mid']})
                    for s in ('BID', 'ASK')}
    replay.spawns = np.array([0])
    replay.playing, replay.reveal, replay.speed = False, False, 1
    replay.source, replay.pinned, replay.session_only = 'time', None, False
    replay.coverage, replay.stream, replay.navigation = [], [], {}
    replay.regimes, replay.auctions = [], []
    # The frame carries the session report, which a loaded day computes once.
    replay.summary = {}
    replay.regime_names, replay.regime_totals = [], np.zeros((0, 1), dtype=int)

    frame = replay.frame()
    assert 'profile' not in frame
    assert frame['openPrice'] == 100
    assert replay.profile.count == 0
    replay.volume_profile = True
    # Three trades span 300 ticks, so the two targets group them differently.
    frame = replay.frame()
    assert frame['profile']['total'] == 4
    assert len(frame['profile']['rows']) == 30
    assert frame['profile']['rows'][15][2] == 2 and frame['profile']['levels']['poc'] == 250
    assert replay.profile.count == 3
    replay.profile_rows = 120
    frame = replay.frame()
    assert len(frame['profile']['rows']) == 150
    assert frame['profile']['rows'][75][2] == 2 and frame['profile']['levels']['poc'] == 250

