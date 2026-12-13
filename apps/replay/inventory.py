"""Discover prepared sessions without decoding event or label columns."""
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pyarrow.parquet as pq

from qsim.frozen_model import load_manifest
from qsim.session import session_open_utc_ns, trading_day

ROOT = Path(__file__).resolve().parents[2] / 'results'
FROZEN = ROOT / 'frozen'
NS = 1_000_000_000
DAY = timedelta(days=1)
DATASETS = {
    'bear': ('bear_session', 'ESH5', 5002),
    'esu24': ('esu24_session', 'ESU4', 118),
    'dataset9': ('dataset9', None, None),
}


def coverage_for(path):
    with pq.ParquetFile(path) as file:
        col = file.schema.names.index('timestamp_ns')
        groups = [file.metadata.row_group(i) for i in range(file.num_row_groups)]
        stats = [group.column(col).statistics for group in groups]
        if stats and all(s and s.has_min_max for s in stats):
            first, last = min(s.min for s in stats), max(s.max for s in stats)
        else:
            # Session exports are chronological. Read only the edge timestamp chunks.
            first = file.read_row_group(0, columns=['timestamp_ns']).column(0)[0].as_py()
            last = file.read_row_group(len(groups)-1, columns=['timestamp_ns']).column(0)[-1].as_py()
        day = trading_day(first)
        if 'trading_day' in file.schema.names:
            key = groups[0].column(file.schema.names.index('trading_day')).statistics
            if key and key.has_min_max:
                day = date.fromisoformat(str(key.min))
        return day, first, last


def utc(ns):
    return datetime.fromtimestamp(ns // NS, UTC).strftime('%Y-%m-%d %H:%M:%S')


@dataclass(frozen=True)
class Session:
    dataset: str
    date: date
    days: tuple[Path, ...]
    files: tuple[Path, ...]
    coverage: tuple[int, int] | None

    @property
    def start(self):
        return session_open_utc_ns(self.date - DAY)

    @property
    def end(self):
        return session_open_utc_ns(self.date)

    def describe(self):
        warning = None
        begin = end = None
        if self.coverage:
            first, last = self.coverage
            begin, end = utc(first), utc(last)
            close = self.end - 3600 * NS
            if first < self.start or last >= self.end:
                warning = 'Outside session'
            elif first > self.start + 60 * NS or last < close - 60 * NS:
                warning = 'Partial coverage'
        converted = bool(self.files) and all(p.is_file() for p in self.files)
        ready = bool(self.days)
        return dict(id=f'{self.dataset}:{self.date}', dataset=self.dataset, date=str(self.date),
                    symbol=DATASETS[self.dataset][1], begin=begin, end=end, warning=warning,
                    session=ready, converted=converted,
                    replay=ready and converted and warning != 'Outside session')


def discover(root=ROOT):
    for dataset, (folder, symbol, _) in DATASETS.items():
        sessions = {}
        for path in (root / folder).glob('day_*.parquet'):
            if not path.stem[4:].isdigit():
                continue
            try:
                day, first, last = coverage_for(path)
            except (OSError, ValueError, IndexError, TypeError, OverflowError):
                # One incomplete export must not hide other prepared sessions.
                continue
            if day:
                sessions[day] = path, (first, last)
        converted = root / f'{dataset}_converted'
        dates = set(sessions)
        if symbol:
            for p in converted.glob('????????.parquet'):
                try:
                    day = date.fromisoformat(p.stem)
                except ValueError:
                    continue
                if day.weekday() < 5:
                    dates.add(day)
        valid = {p for p, _ in sessions.values()}
        for day in sorted(dates):
            files = tuple(converted / f'{d:%Y%m%d}.parquet' for d in (day - DAY, day)) if symbol else ()
            days = ()
            coverage = None
            if day in sessions:
                path, coverage = sessions[day]
                i = int(path.stem[4:])
                prior = [path.with_name(f'day_{n}.parquet') for n in range(i-5, i)]
                days = (*prior, path) if all(p in valid for p in prior) else (path,)
            yield Session(dataset, day, days, files, coverage)


def manifest(root=ROOT):
    """The frozen model manifest, or None when it is missing or incomplete."""
    try:
        return load_manifest(root / 'frozen/manifest.json')
    except (OSError, ValueError, KeyError, TypeError):
        return None


def inventory(root=ROOT):
    try:
        model = manifest(root)['checkpoint']['sha256'][:10]
    except (KeyError, TypeError):
        model = None
    return dict(model=model, days=[s.describe() for s in discover(root)])
