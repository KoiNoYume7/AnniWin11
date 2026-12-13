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

"""Finding the backup folder, safely.

The configured path is only a hint. A folder counts as the destination
when its marker file carries the profile's id *and* the volume it sits on
still has the serial number recorded at ``backup init``. The same folder
path is also looked for on every other drive letter, because external
drives change letters. No match, or more than one, stops everything.
"""

import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .. import __version__
from ..profile import BackupSection
from ..system.drives import Drives
from . import DestinationError

MARKER = "anniwin11-backup.json"


@dataclass(frozen=True)
class Marker:
    id: str
    serial: int | None
    created: str
    tool: str

    def to_json(self) -> str:
        data = {
            "id": self.id,
            "volume_serial": self.serial,
            "created": self.created,
            "tool": self.tool,
            "about": "AnniWin11 backup folder. Do not edit; backups only go where this id matches.",
        }
        return json.dumps(data, indent=2) + "\n"


def read_marker(folder: Path) -> Marker | None:
    """The marker in ``folder``, or None if there is no readable one."""
    try:
        data = json.loads((folder / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("id"), str):
        return None
    serial = data.get("volume_serial")
    return Marker(
        id=data["id"],
        serial=serial if isinstance(serial, int) and not isinstance(serial, bool) else None,
        created=str(data.get("created", "")),
        tool=str(data.get("tool", "")),
    )


def _write_marker(folder: Path, marker: Marker) -> None:
    temporary = folder / (MARKER + ".tmp")
    temporary.write_text(marker.to_json(), encoding="utf-8")
    temporary.replace(folder / MARKER)


@dataclass(frozen=True)
class Prepared:
    folder: Path
    marker: Marker
    created: bool
    """False when the folder was already prepared (the same id is reused)."""


def init_destination(
    folder: Path, drives: Drives, *, adopt: bool = False, now: datetime | None = None
) -> Prepared:
    """Prepare ``folder`` as a backup destination, or report the one there."""
    folder = Path(os.path.expandvars(str(folder)))
    if not folder.is_absolute():
        raise DestinationError(f"{folder}: give a full path, like E:\\Backups")
    root, _ = drives.split(folder)
    serial = drives.serial(root)
    existing = read_marker(folder)

    if existing is not None:
        if existing.serial is not None and serial is not None and existing.serial != serial:
            if not adopt:
                raise DestinationError(
                    f"{folder} was prepared on another drive and copied here. If this drive "
                    "is your backup drive now, run 'AnniWin11 backup init --adopt' on it."
                )
            existing = Marker(existing.id, serial, existing.created, existing.tool)
            _write_marker(folder, existing)
        return Prepared(folder, existing, created=False)

    if folder.exists():
        if not folder.is_dir():
            raise DestinationError(f"{folder} is a file, not a folder")
        if any(folder.iterdir()):
            raise DestinationError(
                f"{folder} is not empty. Choose a new or empty folder for backups, so "
                "AnniWin11 never mixes them with other files."
            )
    folder.mkdir(parents=True, exist_ok=True)
    marker = Marker(
        id=secrets.token_hex(16),
        serial=serial,
        created=(now or datetime.now()).isoformat(timespec="seconds"),
        tool=f"AnniWin11 {__version__}",
    )
    _write_marker(folder, marker)
    return Prepared(folder, marker, created=True)


@dataclass(frozen=True)
class Destination:
    folder: Path
    marker: Marker
    moved: bool
    """True when found under another drive letter than the profile says."""


def candidates(configured: Path, drives: Drives) -> list[Path]:
    """The configured folder, then the same folder on every other drive."""
    root, relative = drives.split(configured)
    found = [configured]
    for other in drives.roots():
        if other != root:
            found.append(other / relative)
    return found


def resolve(backup: BackupSection, drives: Drives) -> Destination:
    configured = Path(os.path.expandvars(backup.destination))
    matches: list[tuple[Path, Marker]] = []
    copied: list[Path] = []
    for folder in candidates(configured, drives):
        marker = read_marker(folder)
        if marker is None or marker.id != backup.id:
            continue
        root, _ = drives.split(folder)
        serial = drives.serial(root)
        if marker.serial is not None and serial is not None and marker.serial != serial:
            copied.append(folder)
            continue
        matches.append((folder, marker))

    if len(matches) > 1:
        where = ", ".join(str(folder) for folder, _ in matches)
        raise DestinationError(
            f"The backup folder was found more than once ({where}). Disconnect the drives "
            "that should not be used, then try again."
        )
    if matches:
        folder, marker = matches[0]
        return Destination(folder, marker, moved=folder != configured)
    if copied:
        raise DestinationError(
            f"{copied[0]} has the right marker but sits on another drive than the one it "
            "was prepared on (a copy?). Nothing was written. If this drive is your backup "
            f"drive now, run 'AnniWin11 backup init --adopt \"{copied[0]}\"'."
        )
    other = read_marker(configured)
    if other is not None:
        raise DestinationError(
            f"{configured} is a backup folder, but for another id ({other.id}, the profile "
            f"says {backup.id}). Nothing was written. Check the id in [backup]."
        )
    raise DestinationError(
        f"Backup folder not found: {configured} (or the same folder on another drive). "
        "Connect the backup drive and try again."
    )
