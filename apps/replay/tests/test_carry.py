from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from apps.replay.inventory import NS, Session
from apps.replay.sidecar import PRIOR, level_ticks, prior_carry, row_bins, stored_levels, volume_profile

DAY = timedelta(days=1)
SCHEMA = {'ts_event': pl.Int64, 'action': pl.String, 'price_tq': pl.Int64, 'size': pl.Int64,
          'flags': pl.Int64}
# One print per tick from 100, so a 10 tick span bins one tick per row.
PRINTS = [(at, 100 + at, size) for at, size in enumerate([1, 2, 4, 8, 16, 8, 4, 2, 1, 1])]


@pytest.fixture(autouse=True)
def clear_prior():
    PRIOR.clear()
    yield
    PRIOR.clear()


def frame(start, prints):
    # One converted export. Each print holds seconds from the open, tick and size,
    # and may add the flag bits that mark a repeated snapshot row.
    return pl.DataFrame({
        'ts_event': [start + item[0] * NS for item in prints],
        'action': ['T'] * len(prints),
        'price_tq': [item[1] for item in prints],
        'size': [item[2] for item in prints],
        'flags': [item[3] if len(item) > 3 else 0 for item in prints]}, schema=SCHEMA)


def write(path, start, prints):
    frame(start, prints).write_parquet(path)


def append(path, start, prints):
    pl.concat([pl.read_parquet(path), frame(start, prints)]).write_parquet(path)


def stored(root, day, prints, dataset='bear'):
    """One stored session, with its prints in the day file of the pair.

    Sessions are built oldest first, as the inventory does. The earlier file is
    created only when it is absent, so the previous session keeps its prints in
    the file that the next session also scans.
    """
    files = tuple(root / dataset / f'{item:%Y%m%d}.parquet' for item in (day - DAY, day))
    for path in files:
        path.parent.mkdir(exist_ok=True)
    session = Session(dataset, day, (), files, None)
    write(files[1], session.start, prints)
    if not files[0].exists():
        write(files[0], session.start, ())
    return session


def test_prior_carry_reads_the_stored_previous_session_and_never_the_loaded_one(tmp_path):
    prior = stored(tmp_path, date(2025, 3, 10), PRINTS)
    loaded = stored(tmp_path, date(2025, 3, 11), [])
    # Today's opening print lands in the shared UTC file that the prior scan also
    # opens, so only the session time filter keeps it out of the levels.
    append(prior.files[1], loaded.start, [(60, 900, 5000)])
    # The known answer: the POC row holds 16 at tick 104 and the 70 percent
    # expansion takes rows 2 through 6, so the bounds are ticks 102 and 106.
    assert prior_carry([prior, loaded], loaded) == dict(date='2025-03-10', poc=104, vah=106, val=102)
    levels = prior_carry([prior, loaded], loaded)
    assert [type(levels[key]) for key in ('poc', 'vah', 'val')] == [int, int, int]


def test_prior_levels_skip_snapshot_rows_and_the_next_session_open(tmp_path):
    # A repeated snapshot row carries flag bit 32, and the UTC file of the prior
    # day also holds the first print of the next session at exactly its open.
    # Neither row belongs to the prior session, so neither may move a level.
    prior = stored(tmp_path, date(2025, 3, 10), PRINTS)
    loaded = stored(tmp_path, date(2025, 3, 11), [])
    append(prior.files[1], prior.start, [(5, 400, 9000, 32)])
    append(prior.files[1], prior.end, [(0, 500, 9000)])
    assert prior_carry([prior, loaded], loaded) == dict(date='2025-03-10', poc=104, vah=106, val=102)


def test_carry_levels_equal_the_profile_the_prior_day_shows(tmp_path):
    # A print every two ticks over 240 ticks makes each row hold eight ticks, so
    # a row edge sits half a tick past a traded price and the centre of the POC
    # row sits several ticks away from the traded tick. The panel legend and the
    # carry line must still name the same integer tick.
    prints = [(at, 100 + 2 * at, (at * 7) % 11 + 1) for at in range(120)]
    prior = stored(tmp_path, date(2025, 3, 10), prints)
    loaded = stored(tmp_path, date(2025, 3, 11), [])
    shown = volume_profile(np.array([item[1] for item in prints]),
                           np.array([item[2] for item in prints]))
    carry = prior_carry([prior, loaded], loaded)
    assert carry == dict(date='2025-03-10', **shown['levels'])
    assert [type(carry[key]) for key in ('poc', 'vah', 'val')] == [int, int, int]
    # The level is the traded tick inside the POC row and not the row centre, so
    # the fixture would fail on a panel label that read the centre.
    row = next(item for item in shown['rows'] if item[4])
    assert row[0] < carry['poc'] / 4 < row[1] and carry['poc'] / 4 != (row[0] + row[1]) / 2


def test_monday_carries_friday_because_the_weekend_is_not_a_session(tmp_path):
    thursday = stored(tmp_path, date(2025, 3, 6), [(1, 200, 40)])
    friday = stored(tmp_path, date(2025, 3, 7), [(1, 100, 5), (2, 101, 9)])
    monday = stored(tmp_path, date(2025, 3, 10), [])
    levels = prior_carry([thursday, friday, monday], monday)
    # A wrong resolution reaches Thursday's price of 200, or a weekend date.
    assert levels == dict(date='2025-03-07', poc=101, vah=101, val=100)


def test_a_holiday_without_a_stored_session_carries_the_last_earlier_one(tmp_path):
    # Good Friday 2025-04-18 has no session, and the inventory lists no date for
    # it, so Monday carries Thursday and never a date that holds no session.
    thursday = stored(tmp_path, date(2025, 4, 17), [(1, 300, 40)])
    monday = stored(tmp_path, date(2025, 4, 21), [])
    assert prior_carry([thursday, monday], monday) == dict(date='2025-04-17', poc=300, vah=300, val=300)


def test_dataset_first_day_has_no_prior_levels_and_draws_no_line(tmp_path):
    first = stored(tmp_path, date(2025, 2, 18), PRINTS)
    assert prior_carry([first], first) is None


def test_a_previous_session_without_stored_files_leaves_no_levels(tmp_path):
    prior = stored(tmp_path, date(2025, 3, 10), PRINTS)
    loaded = stored(tmp_path, date(2025, 3, 11), [])
    for path in prior.files:
        path.unlink()
    assert prior_carry([prior, loaded], loaded) is None


def test_a_previous_session_with_a_missing_file_falls_back_to_the_earlier_one(tmp_path):
    earlier = stored(tmp_path, date(2025, 3, 4), [(1, 200, 40)])
    broken = stored(tmp_path, date(2025, 3, 7), [(1, 210, 40)])
    monday = stored(tmp_path, date(2025, 3, 10), [])
    broken.files[0].unlink()
    assert prior_carry([earlier, broken, monday], monday) == dict(
        date='2025-03-04', poc=200, vah=200, val=200)


def test_a_previous_session_without_prints_falls_back_to_the_earlier_one(tmp_path):
    earlier = stored(tmp_path, date(2025, 3, 4), [(1, 200, 40)])
    silent = stored(tmp_path, date(2025, 3, 7), [])
    monday = stored(tmp_path, date(2025, 3, 10), [])
    assert prior_carry([earlier, silent, monday], monday)['date'] == '2025-03-04'


def test_a_dataset_never_carries_another_dataset_on_the_same_date(tmp_path):
    other = stored(tmp_path, date(2025, 3, 10), [(1, 900, 5000)], dataset='esu24')
    loaded = stored(tmp_path, date(2025, 3, 11), [])
    assert prior_carry([other, loaded], loaded) is None
    same_day = stored(tmp_path, date(2025, 3, 10), [(1, 200, 40)])
    assert prior_carry([other, same_day, loaded], loaded) == dict(
        date='2025-03-10', poc=200, vah=200, val=200)


def test_value_area_expansion_stops_at_exactly_seventy_percent():
    # Seven of ten contracts in the POC row already hold 70 percent, so the area
    # keeps one row. Six of ten fall short, so it takes the next row.
    at_boundary = row_bins(np.array([7, 3]), 100, 30)
    assert (at_boundary['va_lo'], at_boundary['va_hi']) == (0, 0)
    below = row_bins(np.array([6, 4]), 100, 30)
    assert (below['va_lo'], below['va_hi']) == (0, 1)


def test_carry_levels_stay_on_traded_integer_ticks_inside_their_rows():
    # Forty ticks at a ten row target group four ticks per row. The last tick of
    # the top Value Area row never traded, so the bound is the price that did.
    bins = row_bins(np.array([10] * 4 + [1] * 15 + [0] + [1] * 20), 100, 10)
    assert bins['width'] == 4 and len(bins['volumes']) == 10
    assert level_ticks(bins) == (100, 118, 100)


def test_stored_levels_read_a_session_once_for_the_process(tmp_path):
    prior = stored(tmp_path, date(2025, 3, 10), PRINTS)
    first = stored_levels(prior)
    for path in prior.files:
        path.unlink()
    assert first == dict(poc=104, vah=106, val=102)
    assert stored_levels(prior) == first
    assert PRIOR == {('bear', '2025-03-10'): first}
