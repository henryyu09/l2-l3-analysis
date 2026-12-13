from datetime import date
import hashlib
import os

import numpy as np
import polars as pl
import pytest

from apps.replay import cache
from apps.replay.day import checkpoints, events, fifo_name, predictions, probability_name
from apps.replay.inventory import NS, Session
from apps.replay.sidecar import coverage_gaps, coverage_listing, day_coverage

START = 1741644000 * NS
CLOSE = START + 23 * 3600 * NS
MANIFEST = {'checkpoint': {'file': 'model.pt'}}
SCHEMA = {'ts_event': pl.Int64, 'action': pl.String, 'side': pl.String, 'price_tq': pl.Int64,
          'size': pl.Int64, 'order_id': pl.UInt64, 'flags': pl.Int64}


def session(tmp_path, stamps=(START, START + NS)):
    """One replayable session with its converted files and stored labels in tmp_path."""
    converted = tmp_path / 'bear_converted'
    converted.mkdir(exist_ok=True)
    rows = {'20250310': [(START - 3 * NS, 'A', 'B', 100, 4, 1, 0)],
            '20250311': [(START, 'A', 'B', 100, 2, 2, 0), (START + NS, 'M', 'B', 100, 3, 2, 0)]}
    for name, values in rows.items():
        pl.DataFrame(values, orient='row', schema=SCHEMA).write_parquet(converted / f'{name}.parquet')
    labels = tmp_path / 'day_17.parquet'
    # The stored exports hold one sorted pair of decisions per instant.
    pl.DataFrame({'timestamp_ns': [ts for ts in stamps for _ in ('BID', 'ASK')],
                  'side': ['BID', 'ASK'] * len(stamps)}).write_parquet(labels)
    files = tuple(converted / f'{name}.parquet' for name in rows)
    return Session('bear', date(2025, 3, 11), (labels,), files, (START, START + NS))


def test_sizes_are_the_real_bytes_of_each_artifact_and_their_total(tmp_path):
    day = session(tmp_path)
    root = tmp_path / 'cache'
    paths = cache.artifact_paths(day, MANIFEST, root)
    assert list(paths) == ['probabilities', 'fifo']
    assert paths['probabilities'] == root / probability_name(MANIFEST, day.days)
    assert paths['fifo'] == root / fifo_name(day.files)
    # A day without a manifest has no prediction name, and nothing is written yet.
    assert list(cache.artifact_paths(day, None, root)) == ['fifo']
    assert cache.measure(paths) == ([], 0)
    root.mkdir()
    stamp = 1741644000 * NS
    for kind, size in (('fifo', 1500), ('probabilities', 500)):
        paths[kind].write_bytes(b'x' * size)
        os.utime(paths[kind], ns=(stamp, stamp))
    rows, total = cache.measure(paths)
    assert total == 2000
    assert rows == [
        dict(kind='Fill probabilities', bytes=500, modified='2025-03-10 22:00:00'),
        dict(kind='FIFO checkpoints', bytes=1500, modified='2025-03-10 22:00:00')]
    # A missing artifact is left out instead of counted as zero bytes.
    paths['fifo'].unlink()
    assert cache.measure(paths)[1] == 500


def test_clear_refuses_a_path_outside_the_cache_root(tmp_path):
    root = tmp_path / 'cache'
    root.mkdir()
    source = tmp_path / 'bear_session' / 'day_17.parquet'
    source.parent.mkdir()
    source.write_bytes(b'imported source bundle')
    with pytest.raises(ValueError, match='escapes the cache root'):
        cache.clear({'fifo': source}, root=root)
    assert source.read_bytes() == b'imported source bundle'
    # A path that climbs back into the source directory is refused too.
    with pytest.raises(ValueError, match='escapes the cache root'):
        cache.clear({'fifo': root / '..' / 'bear_session' / 'day_17.parquet'}, root=root)
    assert source.read_bytes() == b'imported source bundle'


def test_clear_refuses_a_symlink_that_points_outside_the_cache_root(tmp_path):
    root = tmp_path / 'cache'
    root.mkdir()
    source = tmp_path / 'source.parquet'
    source.write_bytes(b'imported source bundle')
    link = root / 'fifo-60000-0000000000000000.npz'
    link.symlink_to(source)
    with pytest.raises(ValueError, match='escapes the cache root'):
        cache.clear({'fifo': link}, root=root)
    assert source.read_bytes() == b'imported source bundle' and link.is_symlink()


def test_a_symlinked_cache_root_never_becomes_the_trusted_root(tmp_path):
    day = session(tmp_path)
    external = tmp_path / 'bear_session'
    external.mkdir()
    sentinel = external / 'day_17.parquet'
    sentinel.write_bytes(b'imported source bundle')
    root = tmp_path / 'cache'
    root.symlink_to(external)
    artifact = root / fifo_name(day.files)
    derived = external / artifact.name
    derived.write_bytes(b'derived artifact')
    with pytest.raises(ValueError, match='escapes the cache root'):
        cache.clear({'fifo': artifact}, root=root)
    with pytest.raises(ValueError, match='escapes the cache root'):
        cache.rebuild(day, None, {'fifo': artifact}, lambda stage: None, root)
    # Both builders refuse the same root, and neither writes through the link.
    with pytest.raises(ValueError, match='escapes the cache root'):
        checkpoints(None, day, lambda stage: None, root=root, fresh=True)
    with pytest.raises(ValueError, match='escapes the cache root'):
        predictions({}, day.days, lambda stage: None, root=root, fresh=True)
    assert sentinel.read_bytes() == b'imported source bundle'
    assert derived.read_bytes() == b'derived artifact'


@pytest.fixture
def model(tmp_path, monkeypatch):
    import torch
    from apps.replay import day
    from qsim import ticket10_seq
    from scripts import ticket12_predict as predict

    monkeypatch.setattr(day, 'FROZEN', tmp_path)
    (tmp_path / 'maps.json').write_text('{}')
    monkeypatch.setattr(ticket10_seq, 'load_checkpoint', lambda path: {'model': {}})
    monkeypatch.setattr(ticket10_seq, 'tcn_classifier', torch.nn.Identity)
    monkeypatch.setattr(predict, 'regimes', lambda rv, thresholds: ['unassigned'])
    monkeypatch.setattr(predict, 'feature_block', lambda path, side, columns: (
        pl.read_parquet(path).filter(pl.col('side') == side), None))

    def infer(keys, x, model, state, regime, maps):
        return keys.with_columns(pl.lit(regime).alias('regime'),
                                 *[pl.lit(1/3).alias(k) for k in predict.PROBS + predict.RAW])

    monkeypatch.setattr(predict, 'predict_block', infer)
    return dict(MANIFEST, regime={'thresholds': []}, calibration={'file': 'maps.json'}, features=[])


@pytest.mark.parametrize('kind', ['fifo', 'probabilities'])
def test_a_planted_temporary_symlink_never_captures_a_build(tmp_path, monkeypatch, model, kind):
    day = session(tmp_path)
    root = tmp_path / 'cache'
    root.mkdir()
    sentinel = tmp_path / 'source'
    sentinel.write_bytes(b'imported source bundle')
    artifact = cache.artifact_paths(day, model, root)[kind]
    monkeypatch.setattr(os, 'urandom', lambda n: bytes(n))
    planted = root / f'.{artifact.name}.{bytes(8).hex()}.tmp'
    planted.symlink_to(sentinel)
    with pytest.raises(FileExistsError):
        if kind == 'fifo':
            checkpoints(events(day), day, lambda stage: None, root=root, fresh=True)
        else:
            predictions(model, day.days, lambda stage: None, root=root, fresh=True)
    assert not artifact.exists() and planted.is_symlink()
    assert sentinel.read_bytes() == b'imported source bundle'


def test_clear_frees_the_artifacts_and_leaves_the_day_rebuildable(tmp_path):
    day = session(tmp_path)
    # Every other test reads this session, so its window is stated once here.
    assert day.start == START and START < day.end
    root = tmp_path / 'cache'
    paths = cache.artifact_paths(day, None, root)
    sources = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (*day.files, *day.days)}
    stages = []
    cache.rebuild(day, None, paths, stages.append, root)
    artifact = paths['fifo']
    # The rebuild reports the same stages that a day load reports.
    assert stages[0] == 'Reading the day events' and artifact.is_file()
    built = hashlib.sha256(artifact.read_bytes()).hexdigest()
    _, total = cache.measure(paths)
    assert total == artifact.stat().st_size > 0
    assert cache.clear(paths, stages.append, root) == total
    assert not artifact.exists() and cache.measure(paths) == ([], 0)
    # A clear never reaches a source bundle or a converted day file.
    assert all(path.is_file() for path in (*day.files, *day.days))
    # The day keeps no partial artifact, so a rebuild writes the same bytes.
    cache.rebuild(day, None, paths, stages.append, root)
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == built
    # Neither operation rewrites a source bundle or a converted day file.
    assert {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources} == sources


def test_repeated_rebuild_uses_both_writers_with_existing_artifacts(tmp_path, model):
    day = session(tmp_path)
    root = tmp_path / 'cache'
    paths = cache.artifact_paths(day, model, root)
    cache.rebuild(day, model, paths, lambda stage: None, root)
    first = {path: path.read_bytes() for path in paths.values()}
    assert pl.read_parquet(paths['probabilities'])['side'].to_list() == ['BID'] * 2 + ['ASK'] * 2
    for path in paths.values():
        path.write_bytes(b'stale')
    cache.rebuild(day, model, paths, lambda stage: None, root)
    assert {path: path.read_bytes() for path in root.iterdir()} == first
    with pytest.raises(ValueError, match='No derived cache'):
        cache.rebuild(day, model, {}, lambda stage: None, root)


@pytest.mark.parametrize('stage', ['Predicting bid probabilities', 'Writing the derived cache'])
def test_rebuild_and_cleanup_stay_in_pinned_root(tmp_path, model, stage):
    day = session(tmp_path)
    root, pinned, outside = (tmp_path / name for name in ('cache', 'pinned', 'outside'))
    paths = cache.artifact_paths(day, model, root)
    outside.mkdir()

    def swap(message):
        if message == stage:
            room, = root.glob('.rebuild-*')
            root.rename(pinned)
            root.symlink_to(outside)
            room.mkdir()
            (room / 'source').write_bytes(b'keep')

    cache.rebuild(day, model, paths, swap, root)
    room, = outside.iterdir()
    assert [p.name for p in room.iterdir()] == ['source']
    assert (room / 'source').read_bytes() == b'keep'
    assert {p.name for p in pinned.iterdir()} == {p.name for p in paths.values()}


@pytest.mark.parametrize('existing', [True, False])
def test_failed_second_install_restores_previous_cache(tmp_path, model, monkeypatch, existing):
    day = session(tmp_path)
    root = tmp_path / 'cache'
    root.mkdir()
    paths = cache.artifact_paths(day, model, root)
    if existing:
        paths['probabilities'].write_bytes(b'old predictions')
    paths['fifo'].write_bytes(b'old checkpoints')
    before = {p: p.read_bytes() for p in root.iterdir()}
    replace = os.replace

    def fail_second(src, dst, *, src_dir_fd, dst_dir_fd):
        if dst == paths['fifo'].name and src_dir_fd != dst_dir_fd:
            raise OSError('failed second install')
        replace(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(os, 'replace', fail_second)
    with pytest.raises(OSError, match='failed second install'):
        cache.rebuild(day, model, paths, lambda stage: None, root)
    assert {p: p.read_bytes() for p in root.iterdir()} == before


@pytest.mark.parametrize('cancel_at', [0, 1, 2])
def test_clear_cancellation_boundary(tmp_path, monkeypatch, cancel_at):
    from apps.replay import sidecar
    day = session(tmp_path)
    root = tmp_path / 'cache'
    root.mkdir()
    paths = cache.artifact_paths(day, MANIFEST, root)
    for path in paths.values():
        path.write_bytes(b'old')
    loader = sidecar.Loader()
    loader.cancelled = cancel_at == 0
    monkeypatch.setattr(sidecar, 'discover', lambda: [day])
    monkeypatch.setattr(sidecar, 'manifest', lambda: MANIFEST)
    monkeypatch.setattr(sidecar, 'artifact_paths', lambda *_: paths)
    monkeypatch.setattr(sidecar, 'clear', lambda *args, **kw: cache.clear(*args, root=root, **kw))
    unlink = os.unlink
    deleted = []

    def cancel(name, *, dir_fd):
        unlink(name, dir_fd=dir_fd)
        deleted.append(name)
        if len(deleted) == cancel_at:
            loader.cancelled = True

    monkeypatch.setattr(os, 'unlink', cancel)
    loader.cache_job('clear', day.describe()['id'])
    assert loader.error == ('Cancelled' if cancel_at == 0 else None)
    assert len(deleted) == (0 if cancel_at == 0 else 2)
    assert all(p.exists() == (cancel_at == 0) for p in paths.values())


def test_coverage_rejects_unmatched_decisions(tmp_path):
    day = session(tmp_path)
    pl.DataFrame({'timestamp_ns': [START, START + NS], 'side': ['BID', 'ASK']}).write_parquet(day.days[-1])
    with pytest.raises(ValueError, match='Expected paired spawns'):
        coverage_listing([day])


def test_coverage_states_the_breaks_and_the_covered_share():
    # One decision per second on both sides of a five minute break and of a
    # five hour forty minute break, ending exactly on the session close.
    seconds = np.concatenate([np.arange(0, 20001), np.arange(20300, 40301), np.arange(60700, 62101)])
    stamps = START + seconds * NS
    report = day_coverage(stamps, START, CLOSE)
    assert report['gaps'] == 2 == coverage_gaps(stamps)
    assert report['total'] == 20700.0
    assert report['largest'] == dict(start='2025-03-11 09:11:40.000000000',
                                     end='2025-03-11 14:51:40.000000000')
    # Every break is a range with both ends to the nanosecond, not only the widest.
    assert report['missing'] == [
        dict(start='2025-03-11 03:33:20.000000000', end='2025-03-11 03:38:20.000000000'),
        dict(start='2025-03-11 09:11:40.000000000', end='2025-03-11 14:51:40.000000000')]
    # 62100 covered seconds of 82800, with the two breaks left out.
    assert report['covered'] == 0.5


def test_coverage_has_nothing_for_a_day_without_decisions():
    assert day_coverage(np.array([], dtype=np.int64), START, CLOSE) is None
    assert coverage_gaps(np.array([], dtype=np.int64)) == 0
    assert day_coverage(np.array([START]), START, CLOSE) == dict(
        gaps=0, total=0.0, largest=None, missing=[], covered=0.0)


def test_coverage_listing_reads_the_stored_decisions_and_skips_a_blind_day(tmp_path):
    day = session(tmp_path, stamps=[START, START + 3 * NS])
    blind = Session('dataset9', date(2026, 6, 1), (), (), None)
    report = coverage_listing([day, blind])
    assert [item['id'] for item in report['days']] == ['bear:2025-03-11']
    assert report['days'][0]['gaps'] == 1
    assert report['days'][0]['largest'] == dict(start='2025-03-10 22:00:00.000000000',
                                                end='2025-03-10 22:00:03.000000000')
    assert report['days'][0]['missing'] == [dict(start='2025-03-10 22:00:00.000000000',
                                                 end='2025-03-10 22:00:03.000000000')]


def test_listing_groups_the_days_of_each_dataset_with_totals(tmp_path):
    day = session(tmp_path)
    blind = Session('esu24', date(2024, 6, 17), (), (), None)
    root = tmp_path / 'cache'
    root.mkdir()
    artifact = cache.artifact_paths(day, None, root)['fifo']
    artifact.write_bytes(b'x' * 1200)
    report = cache.listing([day, blind], None, root)
    assert [group['id'] for group in report['datasets']] == ['bear', 'esu24', 'dataset9']
    bear, esu, june = report['datasets']
    assert report['total'] == bear['bytes'] == 1200
    row, = bear['days']
    assert (row['id'], row['dataset'], row['date'], row['bytes'], row['rebuildable']) == (
        'bear:2025-03-11', 'bear', '2025-03-11', 1200, True)
    assert [(item['kind'], item['bytes']) for item in row['artifacts']] == [
        ('FIFO checkpoints', 1200)]
    # A dataset without a tick source has no derived cache and no rebuild action.
    assert (esu['days'][0]['rebuildable'], esu['days'][0]['artifacts'], esu['bytes']) == (False, [], 0)
    assert (june['days'], june['bytes']) == ([], 0)
