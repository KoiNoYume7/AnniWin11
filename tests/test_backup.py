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

"""Backup destinations, backups, verification, pruning and restore."""

import json
import shutil
import threading
from datetime import datetime
from pathlib import Path

import pytest

from anniwin11.backup import BackupError, DestinationError
from anniwin11.backup.destination import MARKER, init_destination, read_marker, resolve
from anniwin11.backup.manifest import parse_manifest
from anniwin11.backup.restore import OLD_SUFFIX, RestoreState, apply_restore, plan_restore
from anniwin11.backup.store import (
    BackupCancelledError,
    BackupReader,
    list_backups,
    make_backup,
    prune,
    verify_backup,
)
from anniwin11.profile import BackupSection

from .fakes import FakeDrives


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fake user folder with a git config and a notes folder."""
    folder = tmp_path / "home"
    (folder / "notes" / "sub").mkdir(parents=True)
    (folder / "notes" / "a.txt").write_text("hello", encoding="utf-8")
    (folder / "notes" / "sub" / "b.txt").write_text("deep", encoding="utf-8")
    (folder / ".gitconfig").write_text("[user]\n\tname = Anni\n", encoding="utf-8")
    monkeypatch.setenv("USERPROFILE", str(folder))
    return folder


@pytest.fixture
def drives(tmp_path: Path) -> FakeDrives:
    for letter in "EF":
        (tmp_path / letter).mkdir()
    return FakeDrives({tmp_path / "E": 1111, tmp_path / "F": 2222})


def prepared(tmp_path: Path, drives: FakeDrives, **options: object) -> BackupSection:
    folder = tmp_path / "E" / "AnniBackup"
    marker = init_destination(folder, drives).marker
    settings: dict[str, object] = {
        "include": ("git.config",),
        "paths": ("%USERPROFILE%\\notes",),
        **options,
    }
    return BackupSection(destination=str(folder), id=marker.id, **settings)  # type: ignore[arg-type]


def at(second: int) -> datetime:
    return datetime(2026, 12, 13, 14, 0, second)


# ── destination ────────────────────────────────────────────────────────


def test_init_writes_marker_with_serial(tmp_path: Path, drives: FakeDrives) -> None:
    result = init_destination(tmp_path / "E" / "Backups", drives)
    assert result.created
    marker = read_marker(tmp_path / "E" / "Backups")
    assert marker is not None and marker.id == result.marker.id and marker.serial == 1111
    assert len(marker.id) == 32


def test_init_twice_keeps_the_id(tmp_path: Path, drives: FakeDrives) -> None:
    first = init_destination(tmp_path / "E" / "Backups", drives)
    second = init_destination(tmp_path / "E" / "Backups", drives)
    assert not second.created and second.marker.id == first.marker.id


def test_init_refuses_a_folder_with_other_files(tmp_path: Path, drives: FakeDrives) -> None:
    (tmp_path / "E" / "Photos").mkdir()
    (tmp_path / "E" / "Photos" / "cat.jpg").write_bytes(b"meow")
    with pytest.raises(DestinationError, match="not empty"):
        init_destination(tmp_path / "E" / "Photos", drives)
    assert not (tmp_path / "E" / "Photos" / MARKER).exists()


def test_resolve_finds_configured_folder(tmp_path: Path, drives: FakeDrives) -> None:
    backup = prepared(tmp_path, drives)
    found = resolve(backup, drives)
    assert found.folder == tmp_path / "E" / "AnniBackup" and not found.moved


def test_resolve_follows_drive_letter_change(tmp_path: Path, drives: FakeDrives) -> None:
    backup = prepared(tmp_path, drives)
    # The drive comes back as F: (same volume, same serial).
    shutil.move(tmp_path / "E" / "AnniBackup", tmp_path / "F" / "AnniBackup")
    drives.serials = {tmp_path / "E": 9999, tmp_path / "F": 1111}
    found = resolve(backup, drives)
    assert found.folder == tmp_path / "F" / "AnniBackup" and found.moved


def test_resolve_ignores_folder_with_another_id(tmp_path: Path, drives: FakeDrives) -> None:
    backup = prepared(tmp_path, drives)
    other = BackupSection(destination=backup.destination, id="0" * 32)
    with pytest.raises(DestinationError, match="for another id"):
        resolve(other, drives)


def test_resolve_refuses_copied_folder(tmp_path: Path, drives: FakeDrives) -> None:
    backup = prepared(tmp_path, drives)
    shutil.move(tmp_path / "E" / "AnniBackup", tmp_path / "F" / "AnniBackup")
    # F: is a different volume (serial 2222): a copy, not the prepared drive.
    with pytest.raises(DestinationError, match="--adopt"):
        resolve(backup, drives)
    init_destination(tmp_path / "F" / "AnniBackup", drives, adopt=True)
    assert resolve(backup, drives).folder == tmp_path / "F" / "AnniBackup"


def test_resolve_refuses_two_matches(tmp_path: Path, drives: FakeDrives) -> None:
    backup = prepared(tmp_path, drives)
    shutil.copytree(tmp_path / "E" / "AnniBackup", tmp_path / "F" / "AnniBackup")
    drives.serials[tmp_path / "F"] = 1111  # a sector-level clone keeps the serial
    with pytest.raises(DestinationError, match="more than once"):
        resolve(backup, drives)


def test_resolve_when_drive_is_missing(tmp_path: Path, drives: FakeDrives) -> None:
    backup = prepared(tmp_path, drives)
    shutil.rmtree(tmp_path / "E" / "AnniBackup")
    with pytest.raises(DestinationError, match="Connect the backup drive"):
        resolve(backup, drives)


# ── making and checking backups ────────────────────────────────────────


@pytest.mark.parametrize("layout", ["folder", "zip"])
def test_backup_round_trip(tmp_path: Path, drives: FakeDrives, home: Path, layout: str) -> None:
    backup = prepared(tmp_path, drives, format=layout)
    destination = resolve(backup, drives)
    result = make_backup(backup, destination, computer="Desk PC", now=at(1))
    assert result.name == "2026-12-13_140001_Desk-PC"
    assert result.path.exists() and result.path.name.endswith(".zip") == (layout == "zip")
    assert result.manifest.files == 3 and result.manifest.complete
    assert verify_backup(result.path).ok
    names = [info.name for info in list_backups(destination.folder, backup.id)]
    assert names == [result.name]
    assert not list(destination.folder.glob("*.partial"))


def test_missing_catalog_paths_are_recorded_not_failed(
    tmp_path: Path, drives: FakeDrives, home: Path
) -> None:
    backup = prepared(tmp_path, drives, include=("git.config", "vscode.settings"))
    result = make_backup(backup, resolve(backup, drives), computer="pc", now=at(1))
    kinds = {root.template: root.kind for e in result.manifest.entries for root in e.roots}
    assert kinds["%APPDATA%\\Code\\User\\settings.json"] == "missing"
    assert result.manifest.complete


def test_verify_detects_tampering(tmp_path: Path, drives: FakeDrives, home: Path) -> None:
    backup = prepared(tmp_path, drives)
    result = make_backup(backup, resolve(backup, drives), computer="pc", now=at(1))
    victim = next(p for p in (result.path / "files").rglob("*") if p.is_file())
    victim.write_text("changed", encoding="utf-8")
    check = verify_backup(result.path)
    assert not check.ok and "differs" in check.problems[0]


def test_keep_removes_only_older_backups_of_this_destination(
    tmp_path: Path, drives: FakeDrives, home: Path
) -> None:
    backup = prepared(tmp_path, drives, keep=2)
    destination = resolve(backup, drives)
    unrelated = destination.folder / "2020-01-01_000000_Other"
    unrelated.mkdir()
    (unrelated / "manifest.json").write_text("{}", encoding="utf-8")  # not ours: unreadable
    (destination.folder / "holiday-photos").mkdir()

    for second in (1, 2, 3):
        result = make_backup(backup, destination, computer="pc", now=at(second))
    assert result.removed == ("2026-12-13_140001_pc",)
    names = [i.name for i in list_backups(destination.folder, backup.id) if i.manifest]
    assert names == ["2026-12-13_140002_pc", "2026-12-13_140003_pc"]
    assert unrelated.exists() and (destination.folder / "holiday-photos").exists()


def test_prune_needs_complete_backups(tmp_path: Path, drives: FakeDrives, home: Path) -> None:
    backup = prepared(tmp_path, drives, keep=1)
    destination = resolve(backup, drives)
    make_backup(backup, destination, computer="pc", now=at(1))
    assert prune(destination.folder, backup.id, keep=5) == ()


def test_unreadable_file_marks_backup_incomplete_and_keeps_old_ones(
    tmp_path: Path, drives: FakeDrives, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup = prepared(tmp_path, drives, keep=1)
    destination = resolve(backup, drives)
    make_backup(backup, destination, computer="pc", now=at(1))

    from anniwin11.backup import store

    real_add = store._FolderWriter.add

    def locked(self: store._FolderWriter, stored: str, source: Path) -> tuple[int, str]:
        if source.name == "a.txt":
            raise PermissionError(13, "The process cannot access the file")
        return real_add(self, stored, source)

    monkeypatch.setattr(store._FolderWriter, "add", locked)
    result = make_backup(backup, destination, computer="pc", now=at(2))
    assert not result.manifest.complete and "a.txt" in result.manifest.problems[0]
    assert result.removed == ()
    assert len(list_backups(destination.folder, backup.id)) == 2


def test_cancel_keeps_nothing(tmp_path: Path, drives: FakeDrives, home: Path) -> None:
    backup = prepared(tmp_path, drives)
    destination = resolve(backup, drives)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(BackupCancelledError):
        make_backup(backup, destination, computer="pc", now=at(1), cancel=cancel)
    assert [p.name for p in destination.folder.iterdir()] == [MARKER]


def test_stale_partial_is_cleaned(tmp_path: Path, drives: FakeDrives, home: Path) -> None:
    backup = prepared(tmp_path, drives)
    destination = resolve(backup, drives)
    stale = destination.folder / "2026-12-12_101010_pc.partial"
    stale.mkdir()
    make_backup(backup, destination, computer="pc", now=at(1))
    assert not stale.exists()


def test_not_enough_space_stops_before_writing(
    tmp_path: Path, drives: FakeDrives, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup = prepared(tmp_path, drives)
    destination = resolve(backup, drives)
    usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(
        "anniwin11.backup.store.shutil.disk_usage", lambda _: usage._replace(free=1000)
    )
    with pytest.raises(BackupError, match="Not enough space"):
        make_backup(backup, destination, computer="pc", now=at(1))
    assert [p.name for p in destination.folder.iterdir()] == [MARKER]


def test_source_inside_destination_is_refused(
    tmp_path: Path, drives: FakeDrives, home: Path
) -> None:
    backup = prepared(tmp_path, drives, include=(), paths=(str(tmp_path / "E" / "AnniBackup"),))
    with pytest.raises(BackupError, match="inside the backup folder"):
        make_backup(backup, resolve(backup, drives), computer="pc", now=at(1))


def test_manifest_with_escaping_path_is_rejected() -> None:
    data = {
        "format": 1,
        "set_id": "x",
        "created": "",
        "computer": "",
        "tool": "",
        "layout": "folder",
        "entries": [
            {
                "id": "paths",
                "title": "",
                "roots": [
                    {
                        "template": "%USERPROFILE%\\x",
                        "kind": "folder",
                        "files": [{"rel": "../../evil.exe", "size": 1, "sha256": "0"}],
                    }
                ],
            }
        ],
    }
    with pytest.raises(BackupError, match="unsafe"):
        parse_manifest(json.dumps(data))


# ── restore ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("layout", ["folder", "zip"])
def test_restore_keeps_changed_files_and_brings_back_missing_ones(
    tmp_path: Path, drives: FakeDrives, home: Path, layout: str
) -> None:
    backup = prepared(tmp_path, drives, format=layout)
    result = make_backup(backup, resolve(backup, drives), computer="pc", now=at(1))
    (home / "notes" / "a.txt").write_text("edited since", encoding="utf-8")
    (home / ".gitconfig").unlink()

    with BackupReader(result.path) as reader:
        items = plan_restore(reader)
        states = {item.target.name: item.state for item in items}
        assert states == {
            ".gitconfig": RestoreState.NEW,
            "a.txt": RestoreState.DIFFERS,
            "b.txt": RestoreState.SAME,
        }
        restored = apply_restore(reader, items)

    assert restored.ok and len(restored.restored) == 2
    assert (home / "notes" / "a.txt").read_text(encoding="utf-8") == "hello"
    assert (home / "notes" / f"a.txt{OLD_SUFFIX}").read_text(encoding="utf-8") == "edited since"
    assert (home / ".gitconfig").exists()


def test_restore_never_overwrites_an_older_kept_copy(
    tmp_path: Path, drives: FakeDrives, home: Path
) -> None:
    backup = prepared(tmp_path, drives)
    result = make_backup(backup, resolve(backup, drives), computer="pc", now=at(1))
    for edit in ("first edit", "second edit"):
        (home / "notes" / "a.txt").write_text(edit, encoding="utf-8")
        with BackupReader(result.path) as reader:
            apply_restore(reader, plan_restore(reader), now=at(30 if edit == "first edit" else 40))
    kept = sorted(
        p.read_text(encoding="utf-8") for p in (home / "notes").glob(f"a.txt{OLD_SUFFIX}*")
    )
    assert kept == ["first edit", "second edit"]


def test_restore_refuses_a_damaged_copy(tmp_path: Path, drives: FakeDrives, home: Path) -> None:
    backup = prepared(tmp_path, drives, include=(), paths=("%USERPROFILE%\\notes",))
    result = make_backup(backup, resolve(backup, drives), computer="pc", now=at(1))
    for stored in (result.path / "files").rglob("a.txt"):
        stored.write_text("corrupted", encoding="utf-8")
    (home / "notes" / "a.txt").write_text("mine", encoding="utf-8")
    with BackupReader(result.path) as reader:
        outcome = apply_restore(reader, plan_restore(reader))
    assert not outcome.ok and "damaged" in outcome.failed[0][1]
    assert (home / "notes" / "a.txt").read_text(encoding="utf-8") == "mine"
    assert not list((home / "notes").glob("*.anniwin11-*"))


def test_restore_only_unknown_entry(tmp_path: Path, drives: FakeDrives, home: Path) -> None:
    backup = prepared(tmp_path, drives)
    result = make_backup(backup, resolve(backup, drives), computer="pc", now=at(1))
    with (
        BackupReader(result.path) as reader,
        pytest.raises(BackupError, match="not in this backup"),
    ):
        plan_restore(reader, ["ssh.keys"])
