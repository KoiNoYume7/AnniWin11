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

"""Restoring a backup onto this PC.

Every file is first written next to its target under a temporary name and
checked against the manifest's SHA-256. Only then does it take the
target's place; a different file already there is kept as
``<name>.anniwin11-old`` (never silently overwritten). Files that are
already identical are left alone.
"""

import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path

from . import BackupError
from .manifest import stored_path
from .store import CHUNK, BackupReader, Progress, expand, hash_stream

OLD_SUFFIX = ".anniwin11-old"
TEMP_SUFFIX = ".anniwin11-tmp"


class RestoreState(Enum):
    NEW = "new"
    SAME = "same"
    DIFFERS = "differs"


@dataclass(frozen=True)
class RestoreItem:
    entry_id: str
    stored: str
    target: Path
    size: int
    sha256: str
    state: RestoreState


def plan_restore(reader: BackupReader, only: Sequence[str] = ()) -> list[RestoreItem]:
    manifest = reader.manifest
    known = {entry.id for entry in manifest.entries}
    unknown = [entry_id for entry_id in only if entry_id not in known]
    if unknown:
        raise BackupError(
            f"not in this backup: {', '.join(unknown)}. It holds: {', '.join(sorted(known))}"
        )
    items = []
    for entry_index, entry in enumerate(manifest.entries):
        if only and entry.id not in only:
            continue
        for root_index, root in enumerate(entry.roots):
            base = expand(root.template)
            for record in root.files:
                target = base / Path(*record.rel.split("/")) if record.rel else base
                items.append(
                    RestoreItem(
                        entry_id=entry.id,
                        stored=stored_path(entry_index, root_index, record.rel),
                        target=target,
                        size=record.size,
                        sha256=record.sha256,
                        state=_state(target, record.size, record.sha256),
                    )
                )
    return items


def _state(target: Path, size: int, sha256: str) -> RestoreState:
    try:
        if not target.is_file():
            return RestoreState.DIFFERS if target.exists() else RestoreState.NEW
        if target.stat().st_size != size:
            return RestoreState.DIFFERS
        with target.open("rb") as handle:
            return RestoreState.SAME if hash_stream(handle)[1] == sha256 else RestoreState.DIFFERS
    except OSError:
        return RestoreState.DIFFERS


@dataclass(frozen=True)
class RestoreResult:
    restored: tuple[Path, ...]
    kept_old: tuple[Path, ...]
    failed: tuple[tuple[Path, str], ...]

    @property
    def ok(self) -> bool:
        return not self.failed


def _old_name(target: Path, now: datetime) -> Path:
    old = target.with_name(target.name + OLD_SUFFIX)
    if not old.exists():
        return old
    return target.with_name(f"{target.name}{OLD_SUFFIX}-{now:%Y%m%d-%H%M%S}")


def apply_restore(
    reader: BackupReader,
    items: Sequence[RestoreItem],
    *,
    now: datetime | None = None,
    progress: Progress | None = None,
) -> RestoreResult:
    now = now or datetime.now()
    restored: list[Path] = []
    kept: list[Path] = []
    failed: list[tuple[Path, str]] = []
    todo = [item for item in items if item.state is not RestoreState.SAME]
    for done, item in enumerate(todo, start=1):
        target = item.target
        temporary = target.with_name(target.name + TEMP_SUFFIX)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with reader.open(item.stored) as source, temporary.open("wb") as out:
                while chunk := source.read(CHUNK):
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            with temporary.open("rb") as check:
                size, digest = hash_stream(check)
            if size != item.size or digest != item.sha256:
                raise BackupError("the copy in the backup is damaged (checksum differs)")
            if target.exists() or target.is_symlink():
                if target.is_dir() and not target.is_symlink():
                    raise BackupError("a folder is in the way")
                old = _old_name(target, now)
                target.replace(old)
                kept.append(old)
            temporary.replace(target)
            restored.append(target)
        except (OSError, KeyError, BackupError) as error:
            message = (
                error.strerror if isinstance(error, OSError) and error.strerror else str(error)
            )
            failed.append((target, message))
            temporary.unlink(missing_ok=True)
        if progress:
            progress(done, len(todo), str(target))
    return RestoreResult(tuple(restored), tuple(kept), tuple(failed))
