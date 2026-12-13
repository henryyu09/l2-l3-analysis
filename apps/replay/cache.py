"""Derived cache administration for the replay days.

The cache root holds only artifacts that the load path can build again: the fill
probabilities and the FIFO checkpoints of a day. Every path passes the root
check, and every write, replace and delete goes through a cache root descriptor,
so no clear and no rebuild reaches a source bundle, a converted day file or a
file outside the root.
"""
import os
from pathlib import Path
import shutil
from stat import S_ISREG

from .day import CACHE, cache_root, checkpoints, events, fifo_name, predictions, probability_name
from .inventory import DATASETS, utc

KINDS = dict(probabilities='Fill probabilities', fifo='FIFO checkpoints')


def artifact_paths(session, manifest=None, root=CACHE):
    """The derived artifacts of one day, keyed by kind.

    The converted day files supply the FIFO key, so a day without them has no
    name to resolve, which is also how a dataset without a tick source reads. The
    prediction name carries the manifest digest, so a missing manifest leaves the
    checkpoints alone.
    """
    if not session.files or not all(path.is_file() for path in session.files):
        return {}
    paths = {}
    try:
        if manifest and session.days:
            paths['probabilities'] = Path(root) / probability_name(manifest, session.days)
        paths['fifo'] = Path(root) / fifo_name(session.files)
    except OSError:
        # A source file that vanished after discovery has no key to name.
        return {}
    return paths


def contained(path, root=CACHE):
    """The artifact path, proven to be a plain name inside the cache root.

    A root that is a symlink, an artifact that is a symlink, a parent that is not
    the root and a name that climbs out of it are refused, so a delete or a
    replace never reaches a source file or a file outside the cache root,
    whatever path it is handed.
    """
    target = Path(path)
    base = Path(root)
    if base.is_symlink():
        raise ValueError(f'Cache path escapes the cache root: {base.name}')
    resolved = base.resolve()
    if target.is_symlink() or target.parent.resolve() != resolved:
        raise ValueError(f'Cache path escapes the cache root: {target.name}')
    return resolved / target.name


def plain(target, handle):
    """The size of the plain file that one artifact name holds, or None.

    The stat does not follow a symlink, so an artifact that a symlink replaced
    after the path check is refused instead of read, replaced or deleted.
    """
    try:
        info = os.stat(Path(target).name, dir_fd=handle, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not S_ISREG(info.st_mode):
        raise ValueError(f'Cache path escapes the cache root: {Path(target).name}')
    return info.st_size


def measure(paths):
    """The real size and write time of each artifact, with the byte total.

    An artifact that is not written yet is left out instead of counted as zero
    bytes, so the manager states what the disk holds.
    """
    rows, total = [], 0
    for kind, path in paths.items():
        try:
            info = Path(path).stat()
        except FileNotFoundError:
            continue
        rows.append(dict(kind=KINDS[kind], bytes=info.st_size,
                         modified=utc(info.st_mtime_ns)))
        total += info.st_size
    return rows, total


def clear(paths, progress=None, root=CACHE, *, report=None):
    """Delete the derived artifacts of one day and report the bytes freed.

    Every destination is checked before the first delete, so an invalid path
    leaves the cache exactly as it was. Each artifact is unlinked whole through
    the cache root descriptor, so the day keeps no partial file that a load could
    read as complete, and the next load or rebuild writes the artifact again.
    """
    with cache_root(root) as (base, handle):
        targets = [(kind, contained(path, base)) for kind, path in paths.items()]
        sizes = [None] * len(targets) if handle is None else [plain(target, handle) for _, target in targets]
        if progress:
            # The cancel point before the first delete, so a cancelled clear
            # leaves every artifact that the day had.
            progress('Clearing the derived cache')
        freed = 0
        for (kind, target), size in zip(targets, sizes):
            if size is None:
                continue
            if report:
                report(f'Clearing {KINDS[kind].lower()}')
            os.unlink(target.name, dir_fd=handle)
            freed += size
    return freed


def rebuild(session, manifest, paths, progress, root=CACHE):
    """Build the derived artifacts of one day again from its stored inputs.

    Both artifacts build in a private staging directory inside the cache root and
    move into place only after the second one is complete, so a cancelled or
    failed rebuild keeps the artifacts that the day had. The stage before the
    renames is the cancel point, so the commit itself only moves written files.
    """
    if not paths:
        raise ValueError('No derived cache for this day')
    with cache_root(root, create=True) as (base, handle):
        targets = [(kind, contained(path, base)) for kind, path in paths.items()]
        for _, target in targets:
            plain(target, handle)
        staging = f'.rebuild-{os.urandom(8).hex()}'
        os.mkdir(staging, 0o700, dir_fd=handle)
        staged = None
        backups = {}
        installed = []
        try:
            staged = os.open(staging, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=handle)
            if 'probabilities' in paths:
                predictions(manifest, session.days, progress, stage_fd=staged)
            if 'fifo' in paths:
                progress('Reading the day events')
                checkpoints(events(session), session, progress, stage_fd=staged)
            # Keep the old files reachable without copying their contents.
            for _, target in targets:
                if plain(target, handle) is not None:
                    backups[target.name] = f'{target.name}.old'
                    os.link(target.name, backups[target.name], src_dir_fd=handle,
                            dst_dir_fd=staged, follow_symlinks=False)
            progress('Writing the derived cache')
            for _, target in targets:
                os.replace(target.name, target.name, src_dir_fd=staged, dst_dir_fd=handle)
                installed.append(target.name)
            installed.clear()
        except BaseException:
            while installed:
                name = installed[-1]
                if name in backups:
                    os.replace(backups[name], name, src_dir_fd=staged, dst_dir_fd=handle)
                else:
                    os.unlink(name, dir_fd=handle)
                installed.pop()
            raise
        finally:
            if staged is not None:
                os.close(staged)
            # Retain backups if the filesystem also refused rollback.
            if not installed:
                shutil.rmtree(staging, dir_fd=handle, ignore_errors=True)


def listing(sessions, manifest=None, root=CACHE):
    """Per dataset and day: derived sizes, write times and their totals.

    Every discovered day is listed, including a day whose artifacts are absent,
    so the manager can state what a rebuild would write. A day without a tick
    source carries no artifacts and no rebuild action.
    """
    groups = {name: dict(id=name, bytes=0, days=[]) for name in DATASETS}
    total = 0
    for session in sessions:
        paths = artifact_paths(session, manifest, root)
        rows, size = measure(paths)
        groups[session.dataset]['days'].append(
            dict(id=f'{session.dataset}:{session.date}', dataset=session.dataset,
                 date=str(session.date), artifacts=rows, bytes=size, rebuildable=bool(paths)))
        groups[session.dataset]['bytes'] += size
        total += size
    return dict(total=total, datasets=list(groups.values()))
