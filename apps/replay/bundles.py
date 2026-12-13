"""Import of Databento MBO bundles as converted dataset days.

A bundle is one .dbn.zst file of a GLBX MBO delivery and it holds one UTC day or
more. An import proves each file, names every UTC day that it holds and the
dataset that takes its instrument, converts the picked days with the converter
that the ESU24 pipeline uses, and builds the stored decision export of each
converted day with the export pipeline, so the day joins the inventory with the
same contract as a shipped day. A finished day links into place from a private
staging directory, so a failed or cancelled day leaves no converted day, no
partial file and no temporary file inside a converted directory.
"""
from datetime import UTC, date, datetime, timedelta
import os
from pathlib import Path
import re
import shutil
import tempfile

from qsim.dbn_ingest import classify_symbol, convert_dbn_file, instrument_map_from_metadata

from .inventory import DATASETS, ROOT, discover

MAGIC = b'\x28\xb5\x2f\xfd'
NS = 1_000_000_000
SUFFIX = '.dbn.zst'
READY = 'ready'
SESSION = 'session'
DUPLICATE = 'duplicate'
INVALID = 'invalid'
LIMIT = 256
DAY = timedelta(days=1)
IMPORTED = 'imported'
FAILED = 'failed'
SKIPPED = 'skipped'


def staging(root, kind):
    return tempfile.TemporaryDirectory(prefix=f'.{kind}-{os.getpid()}-', dir=root)


def recover_staging(root=ROOT):
    """Only remove our private temporary directories after their owner has exited."""
    for path in Path(root).glob('.*-*'):
        match = re.fullmatch(r'\.(?:import|session)-([1-9][0-9]{0,8})-[a-z0-9_]{8}', path.name)
        if not match or path.is_symlink() or not path.is_dir():
            continue
        try:
            os.kill(int(match[1]), 0)
        except ProcessLookupError:
            shutil.rmtree(path, ignore_errors=True)
        except PermissionError:
            continue


def validate(path):
    """The bundle path, proven to exist, to name a .dbn.zst file and to start a zstd frame."""
    bundle = Path(path)
    if not bundle.name.endswith(SUFFIX):
        raise ValueError(f'Not a .dbn.zst bundle: {bundle.name}')
    if not bundle.is_file():
        raise ValueError(f'Bundle not found: {bundle.name}')
    with bundle.open('rb') as handle:
        if handle.read(len(MAGIC)) != MAGIC:
            raise ValueError(f'Not a zstd bundle: {bundle.name}')
    return bundle


def metadata(bundle):
    """The DBN metadata of one proven bundle, without decoding an event."""
    import databento

    return databento.DBNStore.from_file(str(bundle)).metadata


def span(meta):
    """UTC dates declared by the delivery, not proof of records on each date.

    The instants divide as integers, because a nanosecond count above 2**53 loses
    the last digits as a float and a day boundary is exactly where that decides
    the day.
    """
    first = datetime.fromtimestamp(int(meta.start) // NS, tz=UTC).date()
    last = int(meta.end) - 1
    if last <= int(meta.start):
        return [first]
    end = datetime.fromtimestamp(last // NS, tz=UTC).date()
    return [first + index * DAY for index in range((end - first).days + 1)]


def datasets_for(meta, day):
    """Every shipped dataset whose instrument trades in one day of one delivery."""
    symbols = {symbol for symbol in instrument_map_from_metadata(meta.mappings, on_date=day).values()
               if classify_symbol(symbol) == 'outright'}
    return [name for name, (_, symbol, _) in DATASETS.items() if symbol and symbol in symbols]


def plan(path, root):
    """One row per UTC day that one bundle holds: its day, its dataset and its state.

    A file that cannot be read states one row with no day and the reason, and a
    day that it holds states its own row, so a bundle of several days offers
    every one of them and never names only its first day.
    """
    name = Path(path).name
    try:
        meta = metadata(validate(path))
        days = span(meta)
        if len(days) > LIMIT:
            raise ValueError(f'{name} holds more than {LIMIT} days')
    except Exception as exc:
        return [dict(path=str(path), name=name, day=None, dataset=None, symbol=None,
                     status=INVALID, reason=str(exc) or type(exc).__name__)]
    rows = []
    for day in days:
        row = dict(path=str(path), name=name, day=str(day), dataset=None, symbol=None,
                   status=INVALID, reason=None)
        try:
            found = datasets_for(meta, day)
            if not found:
                row['reason'] = f'No dataset for the instruments in {name} on {day}'
            elif len(found) > 1:
                # Two shipped expiries in one file would convert the wrong
                # instrument, so the file states both instead of picking one.
                row['reason'] = (f'{name} holds {", ".join(found)} instruments on {day}, '
                                 'so import one instrument per file')
            else:
                row.update(dataset=found[0], symbol=DATASETS[found[0]][1])
                if converted(root, found[0], day).is_file():
                    row['status'] = DUPLICATE
                    if not stored(root, found[0], day):
                        prior = converted(root, found[0], day - DAY)
                        if prior.is_file():
                            row['status'] = SESSION
                        else:
                            row['reason'] = f'Converted. Needs {prior.name} for replay'
                else:
                    row['status'] = READY
        except Exception as exc:
            row['reason'] = str(exc) or type(exc).__name__
        rows.append(row)
    return rows


def probe(paths, root=ROOT):
    """One row per UTC day of every picked bundle, proven before any work starts.

    No row changes the disk, so a bundle that fails validation leaves no artifact
    anywhere. A pick names one day of one bundle, so the rows are the days that
    the import can convert and never the whole file.
    """
    if not isinstance(paths, (list, tuple)) or len(paths) > LIMIT:
        raise ValueError('Invalid bundle list')
    if not all(isinstance(path, str) for path in paths):
        raise ValueError('Invalid bundle list')
    return [row for path in dict.fromkeys(paths) for row in plan(path, root)]


def choose(rows, picks):
    """The probe rows of the picked days, and a row that names a day no bundle holds."""
    found = {(row['path'], row['day']): row for row in rows if row['day']}
    # A picked file that failed as a whole names its own reason for every day.
    failed = {row['path']: row['reason'] for row in rows if not row['day']}
    chosen = []
    for pick in picks:
        name = Path(pick['path']).name
        chosen.append(found.get((pick['path'], pick['day']),
                                dict(path=pick['path'], name=name, day=pick['day'], dataset=None,
                                     symbol=None, status=INVALID,
                                     reason=failed.get(pick['path'])
                                     or f'{name} holds no day {pick["day"]}')))
    return chosen


def converted_folder(root, dataset):
    """The folder of the converted UTC days of one dataset."""
    return Path(root) / f'{dataset}_converted'


def converted(root, dataset, day):
    """The converted day file that one dataset day owns."""
    return converted_folder(root, dataset) / f'{day:%Y%m%d}.parquet'


def session_folder(root, dataset):
    """The folder of the stored decision exports of one dataset."""
    return Path(root) / DATASETS[dataset][0]


def session_index(folder):
    """One free day index after every stored export that the folder holds."""
    indices = [int(path.stem[4:]) for path in Path(folder).glob('day_*.parquet')
               if path.stem[4:].isdigit()]
    return max(indices, default=0) + 1


def stored(root, dataset, day):
    """The stored decision export of one trading day, from the inventory."""
    return next((session for session in discover(root)
                 if session.dataset == dataset and session.date == day and session.days), None)


def outcome(row, status, reason=None):
    """One reported day: the inventory id it lands on, its status and its reason."""
    key = f"{row['dataset']}:{row['day']}" if row['dataset'] and row['day'] else row['name']
    return dict(id=key, name=row['name'], dataset=row['dataset'], day=row['day'],
                status=status, reason=reason, replay=False)


def convert_row(row, index, total, room, root, stage, publish):
    """Convert one ready day into its dataset, or state why that day cannot land."""
    name = f"{row['dataset']} {row['day']}"
    day = date.fromisoformat(row['day'])
    target = converted(root, row['dataset'], day)
    if target.is_file():
        return outcome(row, SKIPPED, f'{name} is already converted')
    # The cancel point before the decode, so a stop here writes nothing at all.
    stage(f'Converting {name} · day {index} of {total}')
    staged = Path(room) / target.name
    try:
        convert_dbn_file(row['path'], str(staged), target_symbol=row['symbol'],
                         progress=lambda message: stage(f'{name} · {message}'), day=day)
        # The finished day links under its real name. The gate holds the cancel
        # check together with the link, so a stop never publishes a day.
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            publish(staged, target)
        except FileExistsError:
            if target.is_file():
                return outcome(row, SKIPPED, f'{name} is already converted')
            raise
    except InterruptedError:
        raise
    except Exception as exc:
        return outcome(row, FAILED, str(exc) or type(exc).__name__)
    return outcome(row, IMPORTED)


def export_days(dates, index, source, room):
    """Run the stored export pipeline over UTC day files into one staging folder."""
    from scripts.export_days import _process_files

    return _process_files(dates, day_start_idx=index, input_dir=source, out_dir=room)


def session_export(day, root, stage, publish):
    """Build the stored decision export of one converted day, or state what it needs.

    The export runs the label pipeline that ships every stored session over the
    two UTC days that the Globex session spans, into a private staging directory,
    and it publishes only the partition of the imported trading day. A day
    without its previous UTC day states that prerequisite instead of writing a
    session that starts at midnight.
    """
    dataset = day['dataset']
    trading = date.fromisoformat(day['day'])
    if stored(root, dataset, trading):
        return None
    prior = converted(root, dataset, trading - DAY)
    if not prior.is_file():
        return f'needs {prior.name}, the previous UTC day, to build its session'
    # The cancel point before the export, so a stop here writes nothing at all.
    stage(f'Building the session of {dataset} {trading}')
    folder = session_folder(root, dataset)
    index = session_index(folder)
    target = folder / f'day_{index}.parquet'
    with staging(root, 'session') as room:
        accounting = export_days([f'{trading - DAY:%Y%m%d}', f'{trading:%Y%m%d}'], index,
                                 converted_folder(root, dataset), Path(room))
        key = trading.year * 10000 + trading.month * 100 + trading.day
        built = next((row for row in accounting if row['trading_day'] == key), None)
        if built is None:
            return 'falls on no trading day of its own UTC days'
        if not built['output_rows']:
            return 'holds no decision on its own UTC days'
        staged = Path(room) / f"day_{built['day_index']}.parquet"
        target.parent.mkdir(parents=True, exist_ok=True)
        publish(staged, target)
    return None


def import_days(rows, root=ROOT, progress=None, publish=None):
    """Convert each picked day, then build the stored session of each converted day.

    Report picked days and any later sessions that their arrival can complete.
    Each day converts into its own staging name and links into place, so one
    failed day never touches another, and a stopped import removes the staging
    directory that held the unfinished file. A day that is already converted is
    skipped, so a repeated import never replaces a converted day, and an import
    with nothing to convert opens no staging directory at all. A day that is
    already converted still gains the session export that it is missing, because a
    stopped import or an earlier one can leave that file without a session. The
    outcomes state whether each day opens for replay, so a day that still needs a
    file states that prerequisite instead of claiming a replay.
    """
    stage = progress or (lambda message: None)
    link = publish or os.link
    cancelled = False
    ready = [row for row in rows if row['status'] == READY]
    outcomes = []
    if ready:
        # The staging directory lives beside the folders that the days land in.
        Path(root).mkdir(parents=True, exist_ok=True)
        with staging(root, 'import') as room:
            for index, row in enumerate(ready, 1):
                try:
                    outcomes.append(convert_row(row, index, len(ready), room, root, stage, link))
                except InterruptedError:
                    cancelled = True
                    break
    for row in rows:
        if row['status'] in (DUPLICATE, SESSION):
            outcomes.append(outcome(row, SKIPPED, 'Already converted'))
        elif row['status'] == INVALID:
            outcomes.append(outcome(row, FAILED, row['reason']))
    # A later UTC file may have arrived before its prerequisite. Include it
    # on retries too, so an export failure can retry the original request.
    covered = {item['id'] for item in outcomes}
    for item in list(outcomes):
        if cancelled or item['status'] == FAILED:
            continue
        dataset = item['dataset']
        following = date.fromisoformat(item['day']) + DAY
        target = converted(root, dataset, following)
        key = f'{dataset}:{following}'
        if key not in covered and target.is_file() and not stored(root, dataset, following):
            outcomes.append(outcome(dict(dataset=dataset, day=str(following), name=target.name), SKIPPED))
            covered.add(key)
    for day in outcomes:
        # A day that was already converted still needs its session, because a
        # stopped or an earlier import can leave the converted file alone.
        if cancelled or day['status'] not in (IMPORTED, SKIPPED):
            continue
        try:
            needed = session_export(day, root, stage, link)
        except InterruptedError:
            # The export wrote only inside its staging directory, so the stop
            # keeps the converted day and discards the unfinished session.
            cancelled = True
            day['reason'] = 'Cancelled. This day needs its session export to open for replay'
            break
        except Exception as exc:
            day.update(status=FAILED, reason=f'Session export failed: {exc or type(exc).__name__}')
            continue
        if not needed:
            continue
        # A day that a first import skipped states that fact before the file it
        # still needs, so the reason never hides either half of the state.
        day['reason'] = (f"{day['dataset']} {day['day']} {needed}" if day['status'] == IMPORTED
                         else f'Already converted, but it {needed}')
    # The inventory states whether each day that the disk holds opens, so the
    # report never claims a replay that the disk cannot start.
    watch = [day for day in outcomes if day['status'] in (IMPORTED, SKIPPED)]
    replay = {session.describe()['id']: session.describe()['replay']
              for session in discover(root)} if watch else {}
    for day in watch:
        day['replay'] = replay.get(day['id'], False)
        if day['replay'] and day['status'] == SKIPPED:
            day['reason'] = 'Already converted. Opens for replay'
        if cancelled and not day['replay']:
            prior = converted(root, day['dataset'], date.fromisoformat(day['day']) - DAY)
            day['sessionPending'] = prior.is_file()
            if not day['sessionPending']:
                day['reason'] = f'Converted. Needs {prior.name} for replay'
        if not day['replay'] and not day['reason']:
            day['reason'] = (f"{day['dataset']} {day['day']} needs its stored session "
                             'to open for replay')
    return outcomes, cancelled
