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

"""The manifest: what a backup holds, with a SHA-256 per file.

It is plain JSON (``manifest.json``) so a backup can be understood and
restored by hand. Paths inside a backup always use forward slashes and
are checked on reading, so a damaged or hostile manifest cannot point
outside the backup or the original locations.
"""

import json
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from . import BackupError

MANIFEST = "manifest.json"
FORMAT_VERSION = 1


@dataclass(frozen=True)
class FileRecord:
    rel: str
    """Path below the root, with forward slashes; empty when the root is a file."""
    size: int
    sha256: str


@dataclass(frozen=True)
class RootRecord:
    template: str
    """The path as configured, e.g. ``%APPDATA%\\Code\\User\\snippets``."""
    kind: str
    """file, folder or missing."""
    files: tuple[FileRecord, ...] = ()


@dataclass(frozen=True)
class EntryRecord:
    id: str
    title: str
    roots: tuple[RootRecord, ...]


@dataclass(frozen=True)
class Manifest:
    set_id: str
    created: str
    computer: str
    tool: str
    layout: str
    """folder or zip."""
    entries: tuple[EntryRecord, ...]
    problems: tuple[str, ...] = field(default=())
    """Files that could not be read; a backup with problems is incomplete."""

    @property
    def complete(self) -> bool:
        return not self.problems

    @property
    def files(self) -> int:
        return sum(len(root.files) for entry in self.entries for root in entry.roots)

    @property
    def size(self) -> int:
        return sum(f.size for entry in self.entries for root in entry.roots for f in root.files)

    def to_json(self) -> str:
        data = {
            "format": FORMAT_VERSION,
            "set_id": self.set_id,
            "created": self.created,
            "computer": self.computer,
            "tool": self.tool,
            "layout": self.layout,
            "problems": list(self.problems),
            "entries": [
                {
                    "id": entry.id,
                    "title": entry.title,
                    "roots": [
                        {
                            "template": root.template,
                            "kind": root.kind,
                            "files": [
                                {"rel": f.rel, "size": f.size, "sha256": f.sha256}
                                for f in root.files
                            ],
                        }
                        for root in entry.roots
                    ],
                }
                for entry in self.entries
            ],
        }
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def stored_path(entry_index: int, root_index: int, rel: str) -> str:
    """Where a file lives inside the backup."""
    path = f"files/{entry_index}/{root_index}"
    return f"{path}/{rel}" if rel else f"{path}/file"


def _safe_rel(rel: str) -> str:
    if rel == "":
        return rel
    parts = PurePosixPath(rel).parts
    if (
        "\\" in rel
        or rel.startswith("/")
        or ":" in rel
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise BackupError(f"manifest: unsafe file path {rel!r}")
    return rel


def parse_manifest(text: str) -> Manifest:
    try:
        data = json.loads(text)
        if data.get("format") != FORMAT_VERSION:
            raise BackupError(
                f"manifest format {data.get('format')!r} is not supported by this version"
            )
        entries = tuple(
            EntryRecord(
                id=str(entry["id"]),
                title=str(entry.get("title", "")),
                roots=tuple(
                    RootRecord(
                        template=str(root["template"]),
                        kind=str(root["kind"]),
                        files=tuple(
                            FileRecord(_safe_rel(str(f["rel"])), int(f["size"]), str(f["sha256"]))
                            for f in root["files"]
                        ),
                    )
                    for root in entry["roots"]
                ),
            )
            for entry in data["entries"]
        )
        return Manifest(
            set_id=str(data["set_id"]),
            created=str(data["created"]),
            computer=str(data["computer"]),
            tool=str(data["tool"]),
            layout=str(data["layout"]),
            entries=entries,
            problems=tuple(str(p) for p in data.get("problems", [])),
        )
    except BackupError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise BackupError(f"manifest is damaged: {error}") from error
