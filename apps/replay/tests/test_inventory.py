import json

import polars as pl

from apps.replay.inventory import NS, inventory
from qsim.frozen_model import artifact


def test_inventory_pairs_utc_files_and_checks_frozen_artifacts(tmp_path):
    session = tmp_path / 'bear_session'
    session.mkdir()
    start = 1741644000 * NS
    pl.DataFrame({'timestamp_ns': [start, start + 23 * 3600 * NS]}).write_parquet(
        session / 'day_17.parquet', row_group_size=1)
    (session / 'test_day_17.parquet').touch()
    (session / 'day_18.parquet').touch()
    converted = tmp_path / 'bear_converted'
    converted.mkdir()
    (converted / '20250311.parquet').touch()
    result = inventory(tmp_path)
    assert result['model'] is None
    assert len(result['days']) == 1
    assert not result['days'][0]['replay']
    (converted / '20250310.parquet').touch()
    frozen = tmp_path / 'frozen'
    frozen.mkdir()
    manifest = {}
    for name in ('checkpoint', 'calibration'):
        (frozen / name).write_text(name)
        manifest[name] = artifact(frozen / name)
    (frozen / 'manifest.json').write_text(json.dumps(manifest))
    result = inventory(tmp_path)
    assert result['model'] == manifest['checkpoint']['sha256'][:10]
    missing, ready = result['days']
    assert not missing['session'] and not missing['replay']
    assert ready['replay'] and ready['converted'] and not ready['warning']
    assert ready['date'] == '2025-03-11'
    assert ready['begin'] == '2025-03-10 22:00:00'
    assert ready['end'] == '2025-03-11 21:00:00'
    (frozen / 'checkpoint').write_text('changed')
    assert inventory(tmp_path)['model'] is None


def test_inventory_edge_reads_partial_and_cross_session_coverage(tmp_path):
    june = tmp_path / 'dataset9'
    june.mkdir()
    start = 1780272000 * NS
    pl.DataFrame({'timestamp_ns': [start, start + NS]}).write_parquet(
        june / 'day_1.parquet', statistics=False, row_group_size=1)
    es = tmp_path / 'esu24_session'
    es.mkdir()
    pl.DataFrame({'timestamp_ns': [1718575200 * NS, 1718661600 * NS]}).write_parquet(es / 'day_1.parquet')
    converted = tmp_path / 'esu24_converted'
    converted.mkdir()
    for day in ('20240616', '20240617'):
        (converted / f'{day}.parquet').touch()
    outside, partial = inventory(tmp_path)['days']
    assert outside['converted'] and not outside['replay'] and outside['warning'] == 'Outside session'
    assert partial['begin'] == '2026-06-01 00:00:00' and partial['end'] == '2026-06-01 00:00:01'
    assert partial['warning'] == 'Partial coverage' and partial['session'] and not partial['replay']
