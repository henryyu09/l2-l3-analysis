"""Synthetic bundle import tests. No real bundle file is opened or written here."""
from datetime import date, timedelta
from types import SimpleNamespace

import polars as pl
import pytest

from apps.replay import bundles, sidecar
from apps.replay.day import events as session_events
from apps.replay.inventory import NS, discover, inventory
from apps.replay.sidecar import Loader, paired_decisions

BASE = 1741564800 * NS  # 2025-03-10 00:00:00 UTC, one UTC day before the prototype day
OPEN = 22 * 3600 * NS   # the 2025-03-11 Globex open in UTC, 2025-03-10 22:00:00
PRIOR, DAY = date(2025, 3, 10), date(2025, 3, 11)
ID = 5002
BID = 22450 * 250_000_000
ASK = BID + 250_000_000
NAMES = {PRIOR: 'glbx-mdp3-20250310.mbo.dbn.zst', DAY: 'glbx-mdp3-20250311.mbo.dbn.zst'}
REPLAY_COLUMNS = {'timestamp_ns', 'side', 'filled_1000000000ns', 'toxic_1000000000ns', 'spread_tq',
                  'bid_px_00', 'ask_px_00', 'bid_sz_00', 'ask_sz_00'}


def specs(day):
    """One UTC day of MBO records: a bootstrap snapshot, both sides and F_LAST decisions."""
    if day == PRIOR:
        return [(0, 'R', 'N', None, 0, 1, 32), (0, 'A', 'B', BID, 5, 11, 32),
                (0, 'A', 'A', ASK, 5, 12, 32), (NS, 'A', 'B', BID, 3, 21, 128),
                (2 * NS, 'T', 'A', ASK, 1, 23, 0), (OPEN, 'A', 'B', BID, 4, 31, 0),
                (OPEN, 'A', 'A', ASK, 4, 32, 0), (OPEN + NS, 'A', 'A', ASK + 250_000_000, 2, 33, 0),
                (OPEN + 2 * NS, 'A', 'B', BID, 2, 34, 128)]
    return [(0, 'A', 'B', BID, 5, 51, 0), (0, 'A', 'A', ASK, 5, 52, 0),
            (NS, 'A', 'A', ASK + 250_000_000, 3, 53, 0), (2 * NS, 'A', 'B', BID, 1, 54, 128),
            (3600 * NS, 'T', 'A', ASK, 1, 55, 0), (7200 * NS, 'A', 'A', ASK, 1, 56, 128)]


def encode(records, day, days=1, symbol='ESH5', mappings=None, next_id=None):
    """GLBX MBO bytes for one instrument, with the intervals that name its dataset."""
    from databento_dbn import Action, MBOMsg, Metadata, Schema, SType, Side
    from qsim.dbn_ingest import UNDEF_PRICE

    actions = {'A': Action.ADD, 'M': Action.MODIFY, 'C': Action.CANCEL, 'R': Action.CLEAR,
               'T': Action.TRADE, 'F': Action.FILL, 'N': Action.NONE}
    sides = {'B': Side.BID, 'A': Side.ASK, 'N': Side.NONE}
    start = BASE + (day - PRIOR).days * 86400 * NS
    pairs = mappings or [(symbol, ID)]
    metadata = Metadata(dataset='GLBX.MDP3', start=start, end=start + days * 86400 * NS,
                        stype_in=SType.PARENT, stype_out=SType.INSTRUMENT_ID, schema=Schema.MBO,
                        symbols=['ES.FUT'],
                        mappings=[SimpleNamespace(raw_symbol=pair, intervals=[SimpleNamespace(
                            start_date=day, end_date=day + timedelta(days=days), symbol=str(identifier))]
                            if next_id is None else [SimpleNamespace(start_date=d, end_date=d + bundles.DAY,
                                                                      symbol=str(i))
                                                     for d, i in ((PRIOR, ID), (DAY, next_id))])
                            for pair, identifier in pairs])
    chunks = [metadata.encode()]
    for offset, action, side, price, size, order, flags in records:
        chunks.append(bytes(MBOMsg(publisher_id=1, instrument_id=(next_id if next_id and offset >= 86400 * NS
                                                                    else pairs[0][1]), ts_event=start + offset,
                                   order_id=order, price=UNDEF_PRICE if price is None else price,
                                   size=size, action=actions[action], side=sides[side],
                                   ts_recv=start + offset, flags=flags)))
    return b''.join(chunks)


def bundle(tmp_path, day, name=None, records=None, **kwargs):
    """A compressed bundle file with the zstd header that a real delivery carries."""
    import zstandard as zstd

    path = tmp_path / (name or NAMES[day])
    path.write_bytes(zstd.ZstdCompressor().compress(encode(records or specs(day), day, **kwargs)))
    return path


def test_validate_refuses_the_extension_a_missing_file_and_the_magic_header(tmp_path):
    good = tmp_path / NAMES[DAY]
    good.write_bytes(b'\x28\xb5\x2f\xfd' + b'frame')
    assert bundles.validate(good) == good
    plain = tmp_path / 'plain.dbn.zst'
    plain.write_bytes(encode(specs(DAY), DAY))
    with pytest.raises(ValueError, match='Not a zstd bundle: plain.dbn.zst'):
        bundles.validate(plain)
    with pytest.raises(ValueError, match='Not a .dbn.zst bundle: day.dbn'):
        bundles.validate(tmp_path / 'day.dbn')
    with pytest.raises(ValueError, match='Bundle not found: absent.dbn.zst'):
        bundles.validate(tmp_path / 'absent.dbn.zst')
    # A refused bundle produces no converted day and no staging anywhere.
    root = tmp_path / 'results'
    root.mkdir()
    assert [(row['status'], row['day'], row['reason']) for row in bundles.probe([str(plain)], root)] == [
        ('invalid', None, 'Not a zstd bundle: plain.dbn.zst')]
    assert list(root.iterdir()) == []
    # A request that names no list of paths is refused, not guessed at.
    for paths in ('plain.dbn.zst', [1], ['a.dbn.zst'] * (bundles.LIMIT + 1)):
        with pytest.raises(ValueError, match='Invalid bundle list'):
            bundles.probe(paths, root)


def test_probe_names_the_day_and_refuses_a_day_that_already_exists(tmp_path):
    root = tmp_path / 'results'
    root.mkdir()
    path = bundle(tmp_path, DAY)
    row, = bundles.probe([str(path)], root)
    assert (row['day'], row['dataset'], row['symbol'], row['status'], row['reason']) == (
        '2025-03-11', 'bear', 'ESH5', 'ready', None)
    # A different expiry names no dataset, so it states why it cannot convert.
    other, = bundles.probe([str(bundle(tmp_path, DAY, name='esh6.dbn.zst', symbol='ESH6'))], root)
    assert (other['status'], other['dataset']) == ('invalid', None)
    assert other['reason'] == 'No dataset for the instruments in esh6.dbn.zst on 2025-03-11'
    # The day that is already converted is refused and the file is left alone.
    target = bundles.converted(root, 'bear', DAY)
    target.parent.mkdir()
    target.write_bytes(b'already converted')
    duplicate, = bundles.probe([str(path)], root)
    assert (duplicate['status'], duplicate['dataset'], duplicate['day']) == ('duplicate', 'bear',
                                                                            '2025-03-11')
    assert target.read_bytes() == b'already converted'


def test_a_bundle_that_names_both_supported_expiries_is_refused(tmp_path):
    root = tmp_path / 'results'
    root.mkdir()
    path = bundle(tmp_path, DAY, name='both.dbn.zst', mappings=[('ESH5', ID), ('ESU4', 118)])
    row, = bundles.probe([str(path)], root)
    # Two shipped expiries would convert the wrong instrument, so the file says so.
    assert (row['status'], row['dataset']) == ('invalid', None)
    assert row['reason'] == ('both.dbn.zst holds bear, esu24 instruments on 2025-03-11, '
                             'so import one instrument per file')
    assert not bundles.converted(root, 'bear', DAY).exists()


def test_a_two_day_bundle_lists_both_days_and_converts_only_the_picked_one(tmp_path):
    root = tmp_path / 'results'
    root.mkdir()
    records = specs(PRIOR) + [(offset + 86400 * NS, *rest) for offset, *rest in specs(DAY)]
    path = bundle(tmp_path, PRIOR, name='two-days.dbn.zst', records=records, days=2, next_id=5003)
    rows = bundles.probe([str(path)], root)
    assert [(row['day'], row['status']) for row in rows] == [('2025-03-10', 'ready'),
                                                            ('2025-03-11', 'ready')]
    # The picked day of the bundle converts alone, under its own UTC day name.
    outcomes, cancelled = bundles.import_days(
        bundles.choose(rows, [{'path': str(path), 'day': '2025-03-11'}]), root)
    assert (cancelled, [(day['id'], day['status']) for day in outcomes]) == (
        False, [('bear:2025-03-11', 'imported')])
    assert not bundles.converted(root, 'bear', PRIOR).exists()
    converted = pl.read_parquet(bundles.converted(root, 'bear', DAY))
    assert converted['ts_event'].min() >= BASE + 86400 * NS
    # The picked day names the previous UTC day that it still needs to replay.
    day, = outcomes
    assert (day['replay'], day['reason']) == (False, 'bear 2025-03-11 needs 20250310.parquet, '
                                                     'the previous UTC day, to build its session')


def test_export_failure_retries_without_reconversion(tmp_path, monkeypatch):
    root = tmp_path / 'results'
    paths = [str(bundle(tmp_path, d)) for d in (PRIOR, DAY)]

    def full(*args):
        raise OSError('Disk full')

    with monkeypatch.context() as patch:
        patch.setattr(bundles, 'export_days', full)
        results, _ = bundles.import_days(bundles.probe(paths, root), root)
    assert results[-1]['status'] == 'failed' and 'Disk full' in results[-1]['reason']
    monkeypatch.setattr(bundles, 'convert_dbn_file', full)
    row, = bundles.probe(paths[1:], root)
    assert row['status'] == 'session'
    results, _ = bundles.import_days([row], root)
    assert results[0]['replay']


def test_out_of_order_import_repairs_the_next_session_and_uses_only_earlier_dates(tmp_path):
    root = tmp_path / 'results'
    for d in (DAY, PRIOR):
        bundles.import_days(bundles.probe([str(bundle(tmp_path, d))], root), root)
    assert bundles.stored(root, 'bear', DAY).describe()['replay']
    folder = root / 'bear_session'
    for i, delta in enumerate([1, 2, 3, 4, -1], 2):
        pl.DataFrame({'timestamp_ns': [BASE + (delta + 1) * 86400 * NS]}).write_parquet(
            folder / f'day_{i}.parquet')
    assert len(bundles.stored(root, 'bear', PRIOR).days) == 1
    assert [p.stem for p in bundles.stored(root, 'bear', DAY + 4 * bundles.DAY).days] == [
        'day_6', 'day_1', 'day_2', 'day_3', 'day_4', 'day_5']


def test_a_pair_of_days_builds_a_session_that_opens_for_replay(tmp_path):
    root = tmp_path / 'results'
    rows = bundles.probe([str(bundle(tmp_path, PRIOR)), str(bundle(tmp_path, DAY))], root)
    outcomes, cancelled = bundles.import_days(rows, root)
    assert cancelled is False
    assert [(day['id'], day['status'], day['replay']) for day in outcomes] == [
        ('bear:2025-03-10', 'imported', False), ('bear:2025-03-11', 'imported', True)]
    # The imported day that the pair covers opens, and the earlier one names what it needs.
    assert '20250309.parquet' in outcomes[0]['reason']
    info = {day['id']: day for day in inventory(root)['days']}['bear:2025-03-11']
    assert (info['session'], info['converted'], info['replay']) == (True, True, True)
    # The stored export is the pipeline's own file, with the columns that a replay reads.
    exports = sorted((root / 'bear_session').glob('day_*.parquet'))
    assert [path.name for path in exports] == ['day_1.parquet']
    export = pl.read_parquet(exports[0])
    assert REPLAY_COLUMNS <= set(export.columns)
    _, stamps = paired_decisions(export.select('timestamp_ns', 'side'))
    assert len(stamps) == 3
    session = next(item for item in discover(root) if str(item.date) == '2025-03-11')
    assert [path.name for path in session.files] == ['20250310.parquet', '20250311.parquet']
    assert len(session_events(session)) == 10
    # No staging directory and no temporary file survives a finished import.
    assert sorted(path.name for path in root.glob('.*')) == []


def test_a_failed_conversion_leaves_no_partial_day_and_no_staging_directory(tmp_path, monkeypatch):
    root = tmp_path / 'results'
    root.mkdir()
    rows = bundles.probe([str(bundle(tmp_path, DAY))], root)

    def half_written(source, target, **kwargs):
        from pathlib import Path
        Path(target).write_bytes(b'partial day')
        raise OSError('Disk full')

    monkeypatch.setattr(bundles, 'convert_dbn_file', half_written)
    outcomes, cancelled = bundles.import_days(rows, root)
    assert (cancelled, [(day['id'], day['status'], day['reason']) for day in outcomes]) == (
        False, [('bear:2025-03-11', 'failed', 'Disk full')])
    assert not bundles.converted(root, 'bear', DAY).exists()
    assert list(root.iterdir()) == []


def test_recovery_removes_only_staging_owned_by_dead_processes(tmp_path):
    from pathlib import Path

    abandoned = tmp_path / '.session-99999999-abcd0123'
    abandoned.mkdir()
    (abandoned / 'unfinished.parquet').touch()
    unrelated = tmp_path / '.import-backup'
    unrelated.mkdir()
    link = tmp_path / '.import-99999999-abcd0123'
    link.symlink_to(unrelated)
    with bundles.staging(tmp_path, 'import') as active:
        bundles.recover_staging(tmp_path)
        assert Path(active).is_dir() and link.is_symlink() and unrelated.is_dir()
        assert not abandoned.exists()


def test_a_cancel_during_the_final_write_publishes_no_converted_day(tmp_path, monkeypatch):
    """The cancel lands after the decode and before the link, so it must publish nothing."""
    root = tmp_path / 'results'
    root.mkdir()
    loader = Loader()
    loader.job = 'import'
    real = bundles.convert_dbn_file

    def stopped(*args, **kwargs):
        reply = real(*args, **kwargs)
        # The stop lands during the last write, so no stage follows the file.
        loader.shutdown()
        return reply

    monkeypatch.setattr(bundles, 'convert_dbn_file', stopped)
    rows = bundles.probe([str(bundle(tmp_path, DAY))], root)
    outcomes, cancelled = bundles.import_days(rows, root, progress=loader.update,
                                              publish=loader.publish)
    assert (cancelled, outcomes) == (True, [])
    assert not list(root.glob('.import-*'))
    assert not bundles.converted(root, 'bear', DAY).exists()


def test_a_cancel_keeps_the_days_that_finished_and_writes_no_leftover(tmp_path):
    root = tmp_path / 'results'
    rows = bundles.probe([str(bundle(tmp_path, PRIOR)), str(bundle(tmp_path, DAY))], root)

    def stop(stage):
        if stage.startswith('Converting bear 2025-03-11'):
            raise InterruptedError

    outcomes, cancelled = bundles.import_days(rows, root, progress=stop)
    assert cancelled is True
    assert [(day['id'], day['status']) for day in outcomes] == [('bear:2025-03-10', 'imported')]
    assert bundles.converted(root, 'bear', PRIOR).is_file()
    assert not bundles.converted(root, 'bear', DAY).exists()
    # A stopped import runs no session export and leaves no staging directory.
    assert not (root / 'bear_session').exists()
    assert sorted(path.name for path in root.glob('.*')) == []


def test_a_regular_file_where_the_converted_folder_belongs_is_a_failure(tmp_path):
    root = tmp_path / 'results'
    root.mkdir()
    rows = bundles.probe([str(bundle(tmp_path, DAY))], root)
    (root / 'bear_converted').write_bytes(b'not a folder')
    outcomes, cancelled = bundles.import_days(rows, root)
    day, = outcomes
    # A refused file system is a failure with its own reason, never a duplicate day.
    assert (cancelled, day['status']) == (False, 'failed')
    assert 'already converted' not in day['reason']
    assert 'File exists' in day['reason']


def test_a_day_without_its_previous_utc_day_states_the_file_it_needs(tmp_path):
    root = tmp_path / 'results'
    outcomes, cancelled = bundles.import_days(bundles.probe([str(bundle(tmp_path, DAY))], root), root)
    day, = outcomes
    assert (cancelled, day['status'], day['replay']) == (False, 'imported', False)
    assert day['reason'] == ('bear 2025-03-11 needs 20250310.parquet, the previous UTC day, '
                             'to build its session')
    # A day without that file writes no partial session and no empty folder.
    assert not (root / 'bear_session').exists()


def test_an_imported_day_is_detected_and_not_converted_again(tmp_path):
    root = tmp_path / 'results'
    path = bundle(tmp_path, DAY)
    assert [day['status'] for day in bundles.import_days(bundles.probe([str(path)], root), root)[0]] == [
        'imported']
    target = bundles.converted(root, 'bear', DAY)
    before = (target.read_bytes(), target.stat().st_mtime_ns)
    rows = bundles.probe([str(path)], root)
    assert [row['status'] for row in rows] == ['duplicate']
    again, cancelled = bundles.import_days(rows, root)
    assert cancelled is False
    # The converted day is skipped, and it states the session export that it needs.
    assert [(day['id'], day['status'], day['reason']) for day in again] == [
        ('bear:2025-03-11', 'skipped', 'Already converted, but it needs 20250310.parquet, the '
                                       'previous UTC day, to build its session')]
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
    # Nothing to convert opens no staging directory, so the root holds no dot entry.
    assert sorted(path.name for path in root.glob('.*')) == []


def test_a_day_that_lands_while_it_converts_is_not_replaced(tmp_path, monkeypatch):
    root = tmp_path / 'results'
    root.mkdir()
    rows = bundles.probe([str(bundle(tmp_path, DAY))], root)
    target = bundles.converted(root, 'bear', DAY)
    target.parent.mkdir(parents=True)
    real = bundles.convert_dbn_file

    def raced(source, staged, **kwargs):
        reply = real(source, staged, **kwargs)
        # Another writer publishes the same day before this import links its file.
        target.write_bytes(b'first writer')
        return reply

    monkeypatch.setattr(bundles, 'convert_dbn_file', raced)
    outcomes, cancelled = bundles.import_days(rows, root)
    # The taken destination refuses the link and keeps the published bytes.
    assert (cancelled, [(day['id'], day['status']) for day in outcomes]) == (
        False, [('bear:2025-03-11', 'skipped')])
    assert outcomes[0]['reason'].startswith('Already converted, but it needs 20250310.parquet')
    assert target.read_bytes() == b'first writer'


def test_a_retry_builds_the_session_of_a_day_that_is_already_converted(tmp_path):
    root = tmp_path / 'results'
    rows = bundles.probe([str(bundle(tmp_path, PRIOR)), str(bundle(tmp_path, DAY))], root)

    def stop(stage):
        if stage.startswith('Building the session'):
            raise InterruptedError

    outcomes, cancelled = bundles.import_days(rows, root, progress=stop)
    # The stop keeps both converted days, which it must, and writes no session.
    assert (cancelled, [day['status'] for day in outcomes]) == (True, ['imported', 'imported'])
    assert not (root / 'bear_session').exists()
    # A second run finds both days converted and still builds the missing session.
    again, cancelled = bundles.import_days(
        bundles.probe([str(bundle(tmp_path, PRIOR)), str(bundle(tmp_path, DAY))], root), root)
    assert (cancelled, [(day['id'], day['status'], day['replay']) for day in again]) == (
        False, [('bear:2025-03-10', 'skipped', False), ('bear:2025-03-11', 'skipped', True)])
    assert (root / 'bear_session' / 'day_1.parquet').is_file()


def test_the_import_job_refuses_bad_picks_and_a_busy_loader():
    loader = Loader()
    for days in (None, [], ['/tmp/day.dbn.zst'], [1],
                 [{'path': '/tmp/day.parquet', 'day': '2025-03-11'}],
                 [{'path': '/tmp/day.dbn.zst', 'day': '20250311'}],
                 [{'path': '/tmp/day.dbn.zst', 'day': '2025-03-11'}] * (bundles.LIMIT + 1)):
        with pytest.raises(ValueError, match='Invalid import'):
            loader.start_import(days)
    # One job at a time, as a load or a cache action takes the same slot.
    loader.loading = 'bear:2025-03-11'
    with pytest.raises(ValueError, match='Another job is running'):
        loader.start_import([{'path': '/tmp/day.dbn.zst', 'day': '2025-03-11'}])
    assert (loader.job, loader.imported) == (None, None)


def test_a_job_report_names_the_days_it_converted_and_its_own_job(tmp_path, monkeypatch):
    root = tmp_path / 'results'
    paths = [bundle(tmp_path, PRIOR), bundle(tmp_path, DAY)]
    picks = [{'path': str(path), 'day': str(day)} for path, day in zip(paths, (PRIOR, DAY))]
    loader = Loader()
    monkeypatch.setattr(sidecar, 'probe', lambda paths: bundles.probe(paths, root))
    monkeypatch.setattr(sidecar, 'import_days',
                        lambda rows, progress, publish: bundles.import_days(rows, root, progress,
                                                                           publish))
    loader.import_job(picks, 7)
    report = loader.imported
    assert (report['job'], report['cancelled'], report['error']) == (7, False, None)
    assert [(day['id'], day['status'], day['replay']) for day in report['days']] == [
        ('bear:2025-03-10', 'imported', False), ('bear:2025-03-11', 'imported', True)]
    assert (loader.job, loader.loading, loader.progress) == (None, None, None)


def test_a_cancelled_import_job_reports_the_stop_and_no_outcome(tmp_path, monkeypatch):
    root = tmp_path / 'results'
    path = str(bundle(tmp_path, DAY))
    loader = Loader()
    monkeypatch.setattr(sidecar, 'probe', lambda paths: bundles.probe(paths, root))
    monkeypatch.setattr(sidecar, 'import_days',
                        lambda rows, progress, publish: bundles.import_days(rows, root, progress,
                                                                           publish))
    loader.cancelled = True
    loader.import_job([{'path': path, 'day': str(DAY)}], 3)
    assert loader.imported == dict(days=[], cancelled=True, error=None, job=3)
    assert (loader.error, loader.job, loader.loading, loader.progress, loader.cancelled) == (
        None, None, None, None, False)
    assert not bundles.converted(root, 'bear', DAY).exists()
