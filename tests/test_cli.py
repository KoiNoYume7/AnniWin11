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

import io
import re
from pathlib import Path

import pytest

from anniwin11 import __version__, cli
from anniwin11.engine import Engine
from anniwin11.profile import default_profile_path, load_profile
from anniwin11.providers.apps import AppsProvider
from anniwin11.providers.debloat import DebloatProvider
from anniwin11.providers.settings import SettingsProvider
from anniwin11.system.winget import NO_PACKAGE_FOUND, WingetError

from .fakes import FakeAppx, FakeDrives, FakeRegistry, FakeRestorePoints, FakeWinget


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeWinget:
    """Every command runs against an in-memory winget."""
    winget = FakeWinget.with_ids("Git.Git", "Extra.App", "Microsoft.VCRedist.2015+.x64")
    monkeypatch.setattr(cli, "build_engine", lambda: Engine([AppsProvider(winget)]))
    return winget


def write_profile(tmp_path: Path, *ids: str) -> Path:
    path = tmp_path / "p.toml"
    entries = ", ".join(f'"{i}"' for i in ids)
    path.write_text(f'[profile]\nname = "Test"\n[apps]\ninstall = [{entries}]\n', encoding="utf-8")
    return path


# ── basics ─────────────────────────────────────────────────────────────


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"AnniWin11 {__version__}"


def test_help_lists_every_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert out.startswith("usage: AnniWin11")
    for name in ("tui", "capture", "status", "plan", "apply", "catalog", "backup", "restore"):
        assert name in out


@pytest.mark.parametrize("argv", [[], ["tui"]])
def test_no_command_opens_tui(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[bool] = []
    monkeypatch.setattr(cli, "run_tui", lambda profile=None: opened.append(True) or 0)
    assert cli.main(argv) == 0
    assert opened == [True]


def test_unknown_command_is_rejected() -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["explode"])
    assert exit_info.value.code == 2


# ── capture ────────────────────────────────────────────────────────────


def test_capture_writes_default_profile(
    fake: FakeWinget, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["capture", "--name", "Desk"]) == 0
    profile = load_profile(default_profile_path())
    assert profile.name == "Desk"
    assert [s.id for s in profile.apps.install] == ["Extra.App", "Git.Git"]  # runtime left out
    assert "Wrote" in capsys.readouterr().out


def test_capture_refuses_to_overwrite(fake: FakeWinget, tmp_path: Path) -> None:
    target = tmp_path / "mine.toml"
    target.write_text("keep me", encoding="utf-8")
    assert cli.main(["capture", "-o", str(target)]) == cli.EXIT_ERROR
    assert target.read_text(encoding="utf-8") == "keep me"
    assert cli.main(["capture", "-o", str(target), "--force"]) == 0
    assert "Git.Git" in target.read_text(encoding="utf-8")


# ── status / plan ──────────────────────────────────────────────────────


def test_status_in_sync(
    fake: FakeWinget, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_profile(tmp_path, "Git.Git", "Extra.App")
    assert cli.main(["status", "-p", str(path)]) == 0
    assert "matches the profile" in capsys.readouterr().out


def test_status_reports_missing_and_extra(
    fake: FakeWinget, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_profile(tmp_path, "Git.Git", "Zed.Zed")
    assert cli.main(["status", "-p", str(path)]) == cli.EXIT_DIFFERENCES
    out = capsys.readouterr().out
    assert "1 missing" in out
    assert "Zed.Zed" in out
    assert "Extra.App" not in out  # only with --all
    assert cli.main(["status", "-p", str(path), "--all"]) == cli.EXIT_DIFFERENCES
    assert "Extra.App" in capsys.readouterr().out


def test_status_without_profile_explains(
    capsys: pytest.CaptureFixture[str], fake: FakeWinget
) -> None:
    assert cli.main(["status"]) == cli.EXIT_ERROR
    assert "AnniWin11 capture" in capsys.readouterr().err


def test_broken_profile_is_one_clear_line(
    fake: FakeWinget, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "p.toml"
    path.write_text("[apps]\ninstall = [5]\n", encoding="utf-8")
    assert cli.main(["plan", "-p", str(path)]) == cli.EXIT_ERROR
    err = capsys.readouterr().err
    assert "entry 1" in err
    assert "Traceback" not in err


def test_missing_winget_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_winget() -> Engine:
        raise WingetError("winget was not found")

    monkeypatch.setattr(cli, "build_engine", no_winget)
    assert cli.main(["status", "-p", str(write_profile(tmp_path, "Git.Git"))]) == cli.EXIT_ERROR
    assert "winget was not found" in capsys.readouterr().err


def test_plan_lists_changes_without_making_them(
    fake: FakeWinget, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_profile(tmp_path, "Zed.Zed")
    assert cli.main(["plan", "-p", str(path)]) == 0
    assert "Install Zed.Zed" in capsys.readouterr().out
    assert fake.installs == []


# ── apply ──────────────────────────────────────────────────────────────


def test_apply_with_yes(
    fake: FakeWinget, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_profile(tmp_path, "Git.Git", "Zed.Zed")
    assert cli.main(["apply", "-p", str(path), "--yes"]) == 0
    assert fake.installs == [("Zed.Zed", "winget")]
    assert "1 of 1 done and verified" in capsys.readouterr().out


def test_apply_reports_failures(
    fake: FakeWinget, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.outcomes["Bad.App"] = NO_PACKAGE_FOUND
    path = write_profile(tmp_path, "Bad.App")
    assert cli.main(["apply", "-p", str(path), "-y"]) == cli.EXIT_DIFFERENCES
    assert "Failed" in capsys.readouterr().out


def test_apply_refuses_without_terminal_or_yes(
    fake: FakeWinget, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    path = write_profile(tmp_path, "Zed.Zed")
    assert cli.main(["apply", "-p", str(path)]) == cli.EXIT_ERROR
    assert fake.installs == []


@pytest.mark.parametrize(("answer", "installed"), [("y\n", True), ("\n", False), ("no\n", False)])
def test_apply_asks_first(
    answer: str,
    installed: bool,
    fake: FakeWinget,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stdin = io.StringIO(answer)
    stdin.isatty = lambda: True  # type: ignore[method-assign]
    monkeypatch.setattr("sys.stdin", stdin)
    path = write_profile(tmp_path, "Zed.Zed")
    assert cli.main(["apply", "-p", str(path)]) == 0
    assert bool(fake.installs) is installed


def test_apply_nothing_to_do(
    fake: FakeWinget, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_profile(tmp_path, "Git.Git")
    assert cli.main(["apply", "-p", str(path)]) == 0
    assert "Nothing to do" in capsys.readouterr().out


def test_apply_treats_closed_input_as_no(
    fake: FakeWinget,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stdin = io.StringIO("")  # EOF straight away
    stdin.isatty = lambda: True  # type: ignore[method-assign]
    monkeypatch.setattr("sys.stdin", stdin)
    path = write_profile(tmp_path, "Zed.Zed")
    assert cli.main(["apply", "-p", str(path)]) == 0
    assert fake.installs == []
    out = capsys.readouterr().out
    assert "[y/N]" in out
    assert "Nothing changed" in out


# ── 0.3: settings, debloat, restore points ─────────────────────────────


@pytest.fixture
def full(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """All three areas, not elevated, with a working restore point."""
    parts: dict[str, object] = {
        "registry": FakeRegistry(),
        "appx": FakeAppx(names={"Microsoft.YourPhone", "Microsoft.BingNews"}),
        "points": FakeRestorePoints(),
        "elevated": False,
    }

    def build() -> Engine:
        return Engine(
            [
                AppsProvider(FakeWinget.with_ids("Git.Git")),
                SettingsProvider(parts["registry"]),  # type: ignore[arg-type]
                DebloatProvider(parts["appx"]),  # type: ignore[arg-type]
            ],
            elevated=bool(parts["elevated"]),
            restore_points=parts["points"],  # type: ignore[arg-type]
        )

    monkeypatch.setattr(cli, "build_engine", build)
    return parts


def write_full_profile(tmp_path: Path, settings: list[str], debloat: list[str]) -> Path:
    path = tmp_path / "full.toml"
    path.write_text(
        "[settings]\nenable = [" + ", ".join(f'"{s}"' for s in settings) + "]\n"
        "[debloat]\nremove = [" + ", ".join(f'"{d}"' for d in debloat) + "]\n",
        encoding="utf-8",
    )
    return path


def test_catalog_lists_both_areas(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["catalog"]) == 0
    out = capsys.readouterr().out
    assert "explorer.show-file-extensions" in out
    assert "Microsoft.BingNews" in out
    assert "[debloat] remove" in out
    assert cli.main(["catalog", "debloat"]) == 0
    assert "explorer.show-file-extensions" not in capsys.readouterr().out


def test_status_shows_every_area(
    full: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_full_profile(tmp_path, ["theme.dark-mode"], ["Microsoft.BingNews"])
    assert cli.main(["status", "-p", str(path)]) == cli.EXIT_DIFFERENCES
    out = capsys.readouterr().out
    assert "1 not applied" in out
    assert "1 still installed" in out
    assert "Dark mode" in out


def test_plan_warns_about_admin_and_restore_point(
    full: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_full_profile(tmp_path, ["system.long-paths"], ["Microsoft.YourPhone"])
    assert cli.main(["plan", "-p", str(path)]) == 0
    out = capsys.readouterr().out
    assert "admin" in out
    assert "medium risk" in out
    assert "will be skipped" in out
    assert "restore point" in out


def test_apply_makes_restore_point_then_changes(
    full: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_full_profile(tmp_path, ["theme.dark-mode"], ["Microsoft.YourPhone"])
    assert cli.main(["apply", "-p", str(path), "-y"]) == 0
    points = full["points"]
    assert isinstance(points, FakeRestorePoints) and len(points.created) == 1
    appx = full["appx"]
    assert isinstance(appx, FakeAppx) and appx.removed == ["Microsoft.YourPhone"]
    assert "2 of 2 done and verified" in capsys.readouterr().out


def test_no_restore_point_for_low_risk(full: dict[str, object], tmp_path: Path) -> None:
    path = write_full_profile(tmp_path, ["theme.dark-mode"], ["Microsoft.BingNews"])
    assert cli.main(["apply", "-p", str(path), "-y"]) == 0
    points = full["points"]
    assert isinstance(points, FakeRestorePoints) and points.created == []


def test_failed_restore_point_stops_yes_runs(
    full: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    full["points"] = FakeRestorePoints(ok=False, message="needs administrator rights")
    path = write_full_profile(tmp_path, [], ["Microsoft.YourPhone"])
    assert cli.main(["apply", "-p", str(path), "-y"]) == cli.EXIT_ERROR
    appx = full["appx"]
    assert isinstance(appx, FakeAppx) and appx.removed == []
    assert "--no-restore-point" in capsys.readouterr().err
    assert cli.main(["apply", "-p", str(path), "-y", "--no-restore-point"]) == 0
    assert appx.removed == ["Microsoft.YourPhone"]


@pytest.mark.parametrize(("answer", "removed"), [("y\ny\n", True), ("y\n\n", False)])
def test_failed_restore_point_asks_interactively(
    answer: str,
    removed: bool,
    full: dict[str, object],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    full["points"] = FakeRestorePoints(ok=False, message="System Protection is off")
    stdin = io.StringIO(answer)
    stdin.isatty = lambda: True  # type: ignore[method-assign]
    monkeypatch.setattr("sys.stdin", stdin)
    path = write_full_profile(tmp_path, [], ["Microsoft.YourPhone"])
    assert cli.main(["apply", "-p", str(path)]) == 0
    appx = full["appx"]
    assert isinstance(appx, FakeAppx) and bool(appx.removed) is removed


def test_apply_reports_admin_skips(
    full: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_full_profile(tmp_path, ["system.long-paths", "explorer.compact-view"], [])
    assert cli.main(["apply", "-p", str(path), "-y"]) == cli.EXIT_DIFFERENCES
    out = capsys.readouterr().out
    assert "1 of 2 done and verified" in out
    assert "1 skipped" in out
    assert "Restart Explorer" in out


def test_tui_takes_a_profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    opened: list[Path | None] = []
    monkeypatch.setattr(cli, "run_tui", lambda profile=None: opened.append(profile) or 0)
    assert cli.main(["tui", "-p", str(tmp_path / "p.toml")]) == 0
    assert opened == [tmp_path / "p.toml"]


# ── 0.5: backup and restore ────────────────────────────────────────────


@pytest.fixture
def backup_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[Path, Path]:
    """A fake home, a fake E: drive with a prepared folder, and a profile using it."""
    home = tmp_path / "home"
    (home / "notes").mkdir(parents=True)
    (home / "notes" / "a.txt").write_text("hello", encoding="utf-8")
    monkeypatch.setenv("USERPROFILE", str(home))
    (tmp_path / "E").mkdir()
    drives = FakeDrives({tmp_path / "E": 4242})
    monkeypatch.setattr(cli, "build_drives", lambda: drives)

    folder = tmp_path / "E" / "AnniBackup"
    assert cli.main(["backup", "init", str(folder)]) == 0
    out = capsys.readouterr().out
    backup_id = re.search(r'id = "([0-9a-f]{32})"', out)
    assert backup_id is not None
    profile = tmp_path / "profile.toml"
    profile.write_text(
        "[backup]\n"
        f"destination = '{folder}'\n"
        f'id = "{backup_id.group(1)}"\n'
        "keep = 2\n"
        "paths = ['%USERPROFILE%\\notes']\n",
        encoding="utf-8",
    )
    return profile, home


def test_backup_list_verify_restore(
    backup_setup: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    profile, home = backup_setup
    assert cli.main(["backup", "-p", str(profile)]) == 0
    assert "1 files" in capsys.readouterr().out

    assert cli.main(["backup", "list", "-p", str(profile)]) == 0
    assert "1 files" in capsys.readouterr().out
    assert cli.main(["backup", "verify", "-p", str(profile)]) == 0
    assert "all 1 files match" in capsys.readouterr().out

    (home / "notes" / "a.txt").write_text("edited", encoding="utf-8")
    assert cli.main(["restore", "-p", str(profile), "-y"]) == 0
    out = capsys.readouterr().out
    assert "1 files restored and checked" in out
    assert (home / "notes" / "a.txt").read_text(encoding="utf-8") == "hello"
    assert (home / "notes" / "a.txt.anniwin11-old").read_text(encoding="utf-8") == "edited"


def test_restore_asks_and_no_changes_nothing(
    backup_setup: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    profile, home = backup_setup
    assert cli.main(["backup", "-p", str(profile)]) == 0
    (home / "notes" / "a.txt").write_text("edited", encoding="utf-8")
    stdin = io.StringIO("n\n")
    stdin.isatty = lambda: True  # type: ignore[method-assign]
    monkeypatch.setattr("sys.stdin", stdin)
    assert cli.main(["restore", "-p", str(profile)]) == 0
    assert (home / "notes" / "a.txt").read_text(encoding="utf-8") == "edited"


def test_backup_without_drive_is_an_error(
    backup_setup: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile, _ = backup_setup
    monkeypatch.setattr(cli, "build_drives", lambda: FakeDrives({}))
    marker = next(profile.parent.glob("E/AnniBackup/anniwin11-backup.json"))
    marker.rename(marker.with_suffix(".moved"))  # as if the drive were unplugged
    assert cli.main(["backup", "-p", str(profile)]) == cli.EXIT_ERROR
    assert "Connect the backup drive" in capsys.readouterr().err


def test_backup_without_section_explains_init(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "p.toml"
    path.write_text("[profile]\nname = 'x'\n", encoding="utf-8")
    assert cli.main(["backup", "-p", str(path)]) == cli.EXIT_ERROR
    assert "backup init" in capsys.readouterr().err


def test_catalog_backup_marks_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["catalog", "backup"]) == 0
    out = capsys.readouterr().out
    assert "ssh.keys" in out and "include_secrets" in out
