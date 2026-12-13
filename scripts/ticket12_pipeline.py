"""Run the existing weekly pipeline on the locked ESH5 delivery."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from time import monotonic

import polars as pl

from scripts import esu24_pipeline as pipeline

SOURCE = Path('data/ES-20250216-20250312')
CONVERTED = Path('results/bear_converted')
RAW = Path('results/bear_session_raw')
SESSION = Path('results/bear_session')


def configure():
    pipeline.ESU_DIR = SOURCE
    pipeline.CONVERTED_DIR = CONVERTED
    pipeline.RAW_DIR = RAW
    pipeline.REPORT_DIR = CONVERTED
    pipeline.TARGET_SYMBOL = 'ESH5'


def verify_conversion(files):
    total = selected = 0
    for day, _ in files:
        report = json.loads((CONVERTED / f'convert_{day}.json').read_text())
        rows = pl.scan_parquet(CONVERTED / f'{day}.parquet').select(pl.len()).collect().item()
        if report['selected_instrument_ids'] != [5002] or rows != report['selected_records']:
            raise ValueError(f'Unexpected instrument or row count for {day}')
        total += report['total_records']
        selected += rows
    print(f'{total=} {selected=}')
    if (total, selected) != (390656429, 319409234):
        raise ValueError('Ticket 7 count mismatch')


def main(phase):
    configure()
    files = pipeline.source_files()
    if len(files) != 22:
        raise ValueError('Expected 22 UTC files')
    started = monotonic()
    if phase == 'convert':
        tasks, run = files, pipeline.convert_one
    elif phase == 'export':
        verify_conversion(files)
        tasks, run = pipeline.segments(), pipeline.export_one
    else:
        raise ValueError('Expected convert or export')
    with ProcessPoolExecutor(max_workers=3, initializer=configure) as pool:
        futures = [pool.submit(run, task) for task in reversed(tasks)]
        for i, future in enumerate(as_completed(futures), 1):
            print(i, future.result(), flush=True)
    if phase == 'convert':
        verify_conversion(files)
    print(phase, monotonic() - started)


if __name__ == '__main__':
    main(sys.argv[1])
