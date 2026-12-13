# AnniWin11 - declarative Windows 11 setup, sync and backup
# Copyright (C) 2026 KoiNoYume7
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Making, listing, verifying and pruning backups.

Layout of one backup (a folder, or the same inside a .zip)::

    2026-12-13_140512_DESKTOP/
        manifest.json
        files/<entry>/<root>/<path inside the root>

A backup is written under a ``.partial`` name, read back and checked
against its hashes, and only then renamed. Older backups are removed only
after a new complete one exists, and only ones whose manifest carries
this destination's id.
"""

import hashlib
import os
import re
import shutil
import stat
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Protocol

from .. import __version__
from ..catalog import backup_catalog
from ..profile import BackupSection
from . import BackupError
from .destination import Destination
from .manifest import (
    MANIFEST,
    EntryRecord,
    FileRecord,
    Manifest,
    RootRecord,
    parse_manifest,
    stored_path,
)

CHUNK = 1024 * 1024
NAME = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}_[A-Za-z0-9-]{1,40}$")
PARTIAL = ".partial"
ZIP_SUFFIX = ".zip"
PATHS_ENTRY = "paths"
#: Space left free on the destination beyond the backup itself.
SPACE_MARGIN = 64 * 1024 * 1024

Progress = Callable[[int, int, str], None]
"""(files done, files in total, what is being copied)."""


class BackupCancelledError(BackupError):
    pass


# ── what to back up ────────────────────────────────────────────────────


@dataclass(frozen=True)
class Source:
    entry_id: str
    title: str
    templates: tuple[str, ...]


def sources(backup: BackupSection) -> list[Source]:
    catalog = backup_catalog()
    found = [
        Source(entry_id, catalog[entry_id].title, catalog[entry_id].paths)
        for entry_id in (*backup.include, *backup.include_secrets)
    ]
    if backup.paths:
        found.append(Source(PATHS_ENTRY, "Your files and folders", backup.paths))
    return found


def expand(template: str) -> Path:
    path = Path(os.path.expandvars(template))
    if not path.is_absolute() or "%" in str(path):
        raise BackupError(f"cannot resolve {template} on this PC")
    return path


def _is_link(path: Path) -> bool:
    """Symlinks and junctions are never followed or copied."""
    try:
        info = path.lstat()
    except OSError:
        return False
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & reparse)


@dataclass(frozen=True)
class Planned:
    entry: int
    root: int
    rel: str
    source: Path
    size: int


@dataclass
class Scan:
    files: list[Planned] = field(default_factory=list)
    roots: list[list[tuple[str, str]]] = field(default_factory=list)
    """Per entry: (template, kind) per root."""
    problems: list[str] = field(default_factory=list)

    @property
    def size(self) -> int:
        return sum(item.size for item in self.files)


def _same_or_inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except ValueError:
        return False
    return True


def scan(found: list[Source], destination: Path) -> Scan:
    result = Scan()
    for entry_index, source in enumerate(found):
        kinds: list[tuple[str, str]] = []
        for root_index, template in enumerate(source.templates):
            path = expand(template)
            if _same_or_inside(path, destination):
                raise BackupError(f"{template} is inside the backup folder; remove it from paths")
            if _is_link(path) or not path.exists():
                kinds.append((template, "missing"))
                continue
            if path.is_file():
                kinds.append((template, "file"))
                result.files.append(Planned(entry_index, root_index, "", path, path.stat().st_size))
                continue
            kinds.append((template, "folder"))
            for directory, folders, files in os.walk(path, onerror=None):
                here = Path(directory)
                folders[:] = sorted(
                    name
                    for name in folders
                    if not _is_link(here / name) and not _same_or_inside(here / name, destination)
                )
                for name in sorted(files):
                    file = here / name
                    if _is_link(file):
                        continue
                    try:
                        size = file.stat().st_size
                    except OSError as error:
                        result.problems.append(f"{file}: {error.strerror}")
                        continue
                    rel = file.relative_to(path).as_posix()
                    result.files.append(Planned(entry_index, root_index, rel, file, size))
        result.roots.append(kinds)
    return result


# ── containers: a folder or a zip ──────────────────────────────────────


class _Writer(Protocol):
    def add(self, stored: str, source: Path) -> tuple[int, str]: ...

    def add_bytes(self, stored: str, data: bytes) -> None: ...

    def close(self) -> None: ...


def _copy(read: BinaryIO, write: BinaryIO) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    while chunk := read.read(CHUNK):
        write.write(chunk)
        digest.update(chunk)
        size += len(chunk)
    return size, digest.hexdigest()


class _FolderWriter:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir()

    def add(self, stored: str, source: Path) -> tuple[int, str]:
        target = self.path / stored
        target.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as read, target.open("wb") as write:
            result = _copy(read, write)
        shutil.copystat(source, target, follow_symlinks=False)
        return result

    def add_bytes(self, stored: str, data: bytes) -> None:
        (self.path / stored).write_bytes(data)

    def close(self) -> None:
        pass


class _ZipWriter:
    def __init__(self, path: Path) -> None:
        self.zip = zipfile.ZipFile(
            path,
            "x",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
            allowZip64=True,
            strict_timestamps=False,
        )

    def add(self, stored: str, source: Path) -> tuple[int, str]:
        info = zipfile.ZipInfo.from_file(source, stored, strict_timestamps=False)
        info.compress_type = zipfile.ZIP_DEFLATED
        with (
            source.open("rb") as read,
            self.zip.open(info, "w", force_zip64=info.file_size >= 2**31) as write,
        ):
            return _copy(read, write)  # type: ignore[arg-type]

    def add_bytes(self, stored: str, data: bytes) -> None:
        self.zip.writestr(stored, data)

    def close(self) -> None:
        self.zip.close()


class BackupReader:
    """Read access to one backup, folder or zip."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.zip: zipfile.ZipFile | None = None
        try:
            if path.is_dir():
                text = (path / MANIFEST).read_text(encoding="utf-8")
            else:
                self.zip = zipfile.ZipFile(path)
                text = self.zip.read(MANIFEST).decode("utf-8")
        except (OSError, KeyError, zipfile.BadZipFile) as error:
            self.close()
            raise BackupError(f"{path.name}: cannot read the manifest ({error})") from error
        self.manifest = parse_manifest(text)

    @contextmanager
    def open(self, stored: str) -> Iterator[BinaryIO]:
        if self.zip is not None:
            with self.zip.open(stored) as handle:
                yield handle  # type: ignore[misc]
        else:
            with (self.path / stored).open("rb") as handle:
                yield handle

    def close(self) -> None:
        if self.zip is not None:
            self.zip.close()
            self.zip = None

    def __enter__(self) -> "BackupReader":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def hash_stream(handle: BinaryIO) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    while chunk := handle.read(CHUNK):
        digest.update(chunk)
        size += len(chunk)
    return size, digest.hexdigest()


# ── listing and verifying ──────────────────────────────────────────────


@dataclass(frozen=True)
class BackupInfo:
    name: str
    path: Path
    layout: str
    manifest: Manifest | None
    error: str | None = None


def backup_name(path: Path) -> str | None:
    """The backup name for a backup path, or None if it is not one of ours."""
    name = path.name.removesuffix(ZIP_SUFFIX) if path.name.endswith(ZIP_SUFFIX) else path.name
    return name if NAME.match(name) else None


def list_backups(folder: Path, set_id: str) -> list[BackupInfo]:
    """Every finished backup in ``folder`` that belongs to this destination, oldest first."""
    found = []
    for path in sorted(folder.iterdir()):
        name = backup_name(path)
        if name is None:
            continue
        layout = "zip" if path.suffix == ZIP_SUFFIX else "folder"
        try:
            with BackupReader(path) as reader:
                manifest = reader.manifest
        except BackupError as error:
            found.append(BackupInfo(name, path, layout, None, str(error)))
            continue
        if manifest.set_id != set_id:
            continue
        found.append(BackupInfo(name, path, layout, manifest))
    return sorted(found, key=lambda info: info.name)


@dataclass(frozen=True)
class VerifyResult:
    checked: int
    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.problems


def verify_backup(path: Path, progress: Progress | None = None) -> VerifyResult:
    problems: list[str] = []
    checked = 0
    with BackupReader(path) as reader:
        manifest = reader.manifest
        total = manifest.files
        for entry_index, entry in enumerate(manifest.entries):
            for root_index, root in enumerate(entry.roots):
                for record in root.files:
                    stored = stored_path(entry_index, root_index, record.rel)
                    try:
                        with reader.open(stored) as handle:
                            size, digest = hash_stream(handle)
                    except (OSError, KeyError, zipfile.BadZipFile) as error:
                        problems.append(f"{stored}: cannot read ({error})")
                    else:
                        if size != record.size or digest != record.sha256:
                            problems.append(f"{stored}: content differs from the manifest")
                    checked += 1
                    if progress:
                        progress(checked, total, root.template)
    return VerifyResult(checked, tuple(problems))


# ── making one ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BackupResult:
    name: str
    path: Path
    manifest: Manifest
    removed: tuple[str, ...]
    seconds: float


def _safe_computer(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9-]+", "-", name).strip("-")[:40]
    return cleaned or "PC"


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def make_backup(
    backup: BackupSection,
    destination: Destination,
    *,
    computer: str,
    now: datetime | None = None,
    progress: Progress | None = None,
    cancel: threading.Event | None = None,
) -> BackupResult:
    started = time.monotonic()
    folder = destination.folder
    now = now or datetime.now()
    name = f"{now:%Y-%m-%d_%H%M%S}_{_safe_computer(computer)}"
    final = folder / (name + (ZIP_SUFFIX if backup.format == "zip" else ""))
    partial = final.with_name(final.name + PARTIAL)
    if final.exists() or partial.exists():
        raise BackupError(f"{final.name} already exists; try again in a second")

    found = sources(backup)
    if not found:
        raise BackupError("[backup] lists nothing to back up: add include or paths")
    plan = scan(found, folder)

    if backup.format == "folder":
        free = shutil.disk_usage(folder).free
        if plan.size + SPACE_MARGIN > free:
            raise BackupError(
                f"Not enough space on the backup drive: {plan.size:,} bytes needed, {free:,} free."
            )

    # Leftovers of an interrupted backup into this folder: ours by name.
    for leftover in folder.iterdir():
        if leftover.name.endswith(PARTIAL) and backup_name(
            leftover.with_name(leftover.name.removesuffix(PARTIAL))
        ):
            _remove(leftover)

    writer: _Writer = _ZipWriter(partial) if backup.format == "zip" else _FolderWriter(partial)
    problems = list(plan.problems)
    records: dict[tuple[int, int], list[FileRecord]] = {}
    try:
        try:
            for done, item in enumerate(plan.files, start=1):
                if cancel is not None and cancel.is_set():
                    raise BackupCancelledError("Backup cancelled; nothing was kept.")
                stored = stored_path(item.entry, item.root, item.rel)
                try:
                    size, digest = writer.add(stored, item.source)
                except PermissionError as error:
                    problems.append(f"{item.source}: {error.strerror}")
                    continue
                except OSError as error:
                    if error.errno == 28 or getattr(error, "winerror", 0) in (39, 112):
                        raise BackupError("The backup drive is full; nothing was kept.") from error
                    problems.append(f"{item.source}: {error.strerror or error}")
                    continue
                records.setdefault((item.entry, item.root), []).append(
                    FileRecord(item.rel, size, digest)
                )
                if progress:
                    progress(done, len(plan.files), found[item.entry].templates[item.root])

            manifest = Manifest(
                set_id=destination.marker.id,
                created=now.isoformat(timespec="seconds"),
                computer=computer,
                tool=f"AnniWin11 {__version__}",
                layout=backup.format,
                entries=tuple(
                    EntryRecord(
                        id=source.entry_id,
                        title=source.title,
                        roots=tuple(
                            RootRecord(template, kind, tuple(records.get((e, r), [])))
                            for r, (template, kind) in enumerate(plan.roots[e])
                        ),
                    )
                    for e, source in enumerate(found)
                ),
                problems=tuple(problems),
            )
            writer.add_bytes(MANIFEST, manifest.to_json().encode("utf-8"))
        finally:
            writer.close()

        check = verify_backup(partial)
        if not check.ok:
            raise BackupError(
                "The backup did not read back correctly (" + check.problems[0] + "); "
                "nothing was kept. The backup drive may be failing."
            )
        partial.rename(final)
    except BaseException:
        _remove(partial)
        raise

    removed: tuple[str, ...] = ()
    if manifest.complete:
        removed = prune(folder, destination.marker.id, backup.keep)
    return BackupResult(name, final, manifest, removed, time.monotonic() - started)


def prune(folder: Path, set_id: str, keep: int) -> tuple[str, ...]:
    """Remove backups older than the newest ``keep`` complete ones."""
    backups = [info for info in list_backups(folder, set_id) if info.manifest is not None]
    complete = [info for info in backups if info.manifest and info.manifest.complete]
    if len(complete) <= keep:
        return ()
    oldest_kept = complete[-keep].name
    doomed = [info for info in backups if info.name < oldest_kept]
    for info in doomed:
        _remove(info.path)
    return tuple(info.name for info in doomed)
