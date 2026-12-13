from datetime import date, timedelta

import polars as pl
import pytest

from apps.replay.inventory import NS, Session
from apps.replay.sidecar import OVERLAYS, overlay_page, overlay_series, overlay_target, read_overlay

DAY = timedelta(days=1)
SCHEMA = {'ts_event': pl.Int64, 'action': pl.String, 'price_tq': pl.Int64, 'size': pl.Int64,
          'flags': pl.Int64}


@pytest.fixture(autouse=True)
def clear_overlays():
    OVERLAYS.clear()
    yield
    OVERLAYS.clear()


def frame(start, prints):
    # One converted export. Each print holds seconds from the open, tick and size.
    return pl.DataFrame({
        'ts_event': [start + round(item[0] * NS) for item in prints],
        'action': ['T'] * len(prints),
        'price_tq': [item[1] for item in prints],
        'size': [item[2] for item in prints],
        'flags': [0] * len(prints)}, schema=SCHEMA)


def stored(root, day, prints, dataset='bear'):
    """One stored session, with its prints in the day file of its pair."""
    files = tuple(root / dataset / f'{item:%Y%m%d}.parquet' for item in (day - DAY, day))
    for path in files:
        path.parent.mkdir(exist_ok=True)
    session = Session(dataset, day, (), files, None)
    frame(session.start, prints).write_parquet(files[1])
    if not files[0].exists():
        frame(session.start, ()).write_parquet(files[0])
    return session


def test_the_overlay_series_states_each_bar_close_against_its_own_open(tmp_path):
    # One print a second, and two prints inside the second bar, so each close is
    # the last print of its bar. The known answer is the change from the 100 open.
    session = stored(tmp_path, date(2025, 3, 10),
                     [(0, 100, 1), (1, 102, 1), (1, 105, 1), (2, 98, 1), (3, 101, 1)])
    assert read_overlay(session) == dict(day='bear:2025-03-10', date='2025-03-10',
                                        bars=[[0, 0.0], [NS, 0.05], [2 * NS, -0.02], [3 * NS, 0.01]])


def test_a_close_carries_its_own_last_print_offset_not_its_bar_start(tmp_path):
    # Two prints inside the first second and two inside the second one, so each
    # close stands at its own print instant. A playhead at 1.1 s therefore keeps
    # the 0.5 s close and never shows the 1.9 s trade.
    session = stored(tmp_path, date(2025, 3, 10),
                     [(0, 100, 1), (0.5, 101, 1), (1.2, 103, 1), (1.9, 105, 1)])
    assert read_overlay(session)['bars'] == [[500_000_000, 0.01], [1_900_000_000, 0.05]]


def test_close_preserves_nanosecond_offset(tmp_path):
    session = stored(tmp_path, date(2025, 3, 10), [(0, 100, 1), (1.1000004, 105, 1)])
    assert read_overlay(session)['bars'][-1] == [1_100_000_400, 0.05]


def test_retry_after_unreadable_export(tmp_path):
    session = stored(tmp_path, date(2025, 3, 10), [(0, 100, 1)])
    path = session.files[1]
    path.write_bytes(b'incomplete')
    assert overlay_series(session) is None
    frame(session.start, [(0, 100, 1)]).write_parquet(path)
    assert overlay_series(session)['bars'] == [[0, 0.0]]


def test_overlay_offsets_across_dst_with_different_lengths(tmp_path):
    prints = [(0, 100, 1), (1800.5, 105, 1)]
    before = stored(tmp_path, date(2025, 3, 7), prints)
    after = stored(tmp_path, date(2025, 3, 10), prints + [(7200, 99, 1)])
    assert after.start - before.start == 71 * 3600 * NS
    short = read_overlay(before)['bars']
    assert short == [[0, 0.0], [1800 * NS + NS // 2, 0.05]]
    assert read_overlay(after)['bars'] == short + [[7200 * NS, -0.01]]


def test_a_short_overlay_session_ends_at_its_own_last_bar(tmp_path):
    # The session holds two minutes of prints, so the series stops at its own
    # close and never reaches the loaded day's tail.
    session = stored(tmp_path, date(2025, 3, 10), [(0, 100, 1), (60, 101, 1), (120, 99, 1)])
    bars = read_overlay(session)['bars']
    assert bars == [[0, 0.0], [60 * NS, 0.01], [120 * NS, -0.01]]
    assert all(at <= 120 * NS for at, _ in bars)


def test_only_an_earlier_day_of_the_same_dataset_can_be_overlaid(tmp_path):
    prior = stored(tmp_path, date(2025, 3, 10), [(0, 100, 1)])
    loaded = stored(tmp_path, date(2025, 3, 11), [(0, 200, 1)])
    later = stored(tmp_path, date(2025, 3, 12), [(0, 300, 1)])
    other = stored(tmp_path, date(2025, 3, 10), [(0, 400, 1)], dataset='esu24')
    sessions = [prior, loaded, later, other]
    assert overlay_target(sessions, loaded, 'bear:2025-03-10') is prior
    assert overlay_page(sessions, loaded, 'bear:2025-03-10')['bars'] == [[0, 0.0]]
    # The loaded day, a later day, another dataset and a date outside the
    # inventory are all refused, so a research view never reads the future.
    for day in ('bear:2025-03-11', 'bear:2025-03-12', 'esu24:2025-03-10',
                'bear:2025-03-09', 'bear', '2025-03-10'):
        with pytest.raises(ValueError):
            overlay_target(sessions, loaded, day)


def test_the_overlay_series_reads_a_session_once_for_the_process(tmp_path):
    prior = stored(tmp_path, date(2025, 3, 10), [(0, 100, 1), (1, 102, 1)])
    first = overlay_series(prior)
    for path in prior.files:
        path.unlink()
    assert overlay_series(prior) == first
    assert OVERLAYS == {('bear', '2025-03-10'): first}


def test_an_overlay_day_without_prints_reports_no_series(tmp_path):
    # A prepared date that holds no stored print, and one whose converted file
    # never arrives, both have nothing to draw.
    silent = stored(tmp_path, date(2025, 3, 10), [])
    loaded = stored(tmp_path, date(2025, 3, 11), [(0, 200, 1)])
    assert read_overlay(silent) is None
    with pytest.raises(ValueError):
        overlay_page([silent, loaded], loaded, 'bear:2025-03-10')
    missing = stored(tmp_path, date(2025, 3, 7), [(0, 100, 1)], dataset='dataset9')
    for path in missing.files:
        path.unlink()
    assert read_overlay(missing) is None
    assert read_overlay(Session('dataset9', date(2025, 3, 6), (), (), None)) is None
