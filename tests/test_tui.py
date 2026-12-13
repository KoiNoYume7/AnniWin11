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

"""The terminal interface, driven with Textual's pilot and fake system parts."""

from dataclasses import dataclass, field
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import Button, ContentSwitcher, Log, OptionList, Static

from anniwin11.backup.destination import init_destination
from anniwin11.engine import Engine
from anniwin11.providers.apps import AppsProvider
from anniwin11.providers.debloat import DebloatProvider
from anniwin11.providers.settings import SettingsProvider
from anniwin11.system.windows import WindowsInfo
from anniwin11.tui.app import AnniWin11App
from anniwin11.tui.dialogs import ConfirmDialog
from anniwin11.tui.views import VIEWS

from .fakes import FakeAppx, FakeDrives, FakeRegistry, FakeRestorePoints, FakeWinget

WIN11 = WindowsInfo(build=26100, edition="Professional")

PROFILE = """
[profile]
name = "Test PC"

[apps]
install = ["Git.Git", "7zip.7zip"]

[settings]
enable = ["theme.dark-mode"]

[debloat]
remove = ["Microsoft.BingNews"]
"""


@dataclass
class Machine:
    """The fake PC behind one app instance."""

    winget: FakeWinget = field(default_factory=lambda: FakeWinget.with_ids("Git.Git", "Extra.App"))
    registry: FakeRegistry = field(default_factory=FakeRegistry)
    appx: FakeAppx = field(default_factory=lambda: FakeAppx(names={"Microsoft.BingNews"}))
    points: FakeRestorePoints = field(default_factory=FakeRestorePoints)
    elevated: bool = True
    engines_built: int = 0
    drives: FakeDrives = field(default_factory=FakeDrives)

    def engine(self) -> Engine:
        self.engines_built += 1
        return Engine(
            [
                AppsProvider(self.winget),
                SettingsProvider(self.registry),
                DebloatProvider(self.appx),
            ],
            elevated=self.elevated,
            restore_points=self.points,
        )


def make_app(
    tmp_path: Path,
    profile: str | None = PROFILE,
    machine: Machine | None = None,
    **kwargs: object,
) -> tuple[AnniWin11App, Machine]:
    path = tmp_path / "profile.toml"
    if profile is not None:
        path.write_text(profile, encoding="utf-8")
    machine = machine or Machine()
    app = AnniWin11App(
        windows=WIN11,
        profile_path=path,
        engine_factory=machine.engine,
        drives_factory=lambda: machine.drives,
        **kwargs,  # type: ignore[arg-type]
    )
    return app, machine


async def settle(app: AnniWin11App, pilot: Pilot[None]) -> None:
    """Let workers (and the workers they start) finish."""
    for _ in range(5):
        await app.workers.wait_for_complete()
        await pilot.pause()


def text(app: AnniWin11App, selector: str) -> str:
    return str(app.query_one(selector, Static).render())


def card(app: AnniWin11App, card_id: str) -> str:
    return str(app.query_one(f"#{card_id} .card-body", Static).render())


# ── shell ──────────────────────────────────────────────────────────────


async def test_opens_on_overview_with_machine_info(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    async with app.run_test():
        assert app.current_view == "overview"
        assert "Windows 11 Professional" in text(app, "#machine")


async def test_number_keys_switch_views(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    async with app.run_test() as pilot:
        for view in VIEWS:
            await pilot.press(view.key)
            await pilot.pause()
            assert app.current_view == view.id
            assert app.query_one("#nav", OptionList).highlighted == VIEWS.index(view)


async def test_arrow_keys_in_nav_switch_views(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.press("down")
        await pilot.pause()
        assert app.current_view == VIEWS[1].id


async def test_every_view_exists(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    async with app.run_test():
        switcher = app.query_one("#views", ContentSwitcher)
        for view in VIEWS:
            assert switcher.query_one(f"#{view.id}")


async def test_palette_switch_updates_top_bar(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    async with app.run_test() as pilot:
        before = text(app, "#palette-name")
        await pilot.press("f2")
        await pilot.pause()
        assert text(app, "#palette-name") != before


async def test_warns_when_not_windows_11(tmp_path: Path) -> None:
    app = AnniWin11App(
        windows=WindowsInfo(build=19045, edition=""),
        profile_path=tmp_path / "none.toml",
        check_on_start=False,
    )
    async with app.run_test():
        assert "not 11" in text(app, "#machine")


# ── checking ───────────────────────────────────────────────────────────


async def test_checks_on_start_and_fills_every_view(tmp_path: Path) -> None:
    app, machine = make_app(tmp_path)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        assert machine.engines_built == 1
        assert "Test PC" in card(app, "ov-profile")
        status = card(app, "ov-status")
        assert "1 missing" in status
        assert "1 not applied" in status
        assert "1 still installed" in status
        assert "3 changes to make" in status
        assert "Checked at" in status

        diff = text(app, "#diff-body")
        assert "7zip.7zip" in diff
        assert "Extra.App" in diff  # installed, not in the profile
        assert "Git.Git" not in diff  # in sync: hidden until t

        plan = text(app, "#plan-body")
        assert "3 changes" in plan
        assert "Install" in plan or "7zip" in plan


async def test_check_does_not_run_when_disabled(tmp_path: Path) -> None:
    app, machine = make_app(tmp_path, check_on_start=False)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        assert machine.engines_built == 0
        assert "Not checked yet" in card(app, "ov-status")
        await pilot.press("r")
        await settle(app, pilot)
        assert "1 missing" in card(app, "ov-status")


async def test_t_shows_in_sync_items(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        await pilot.press("2", "t")
        await pilot.pause()
        assert "Git.Git" in text(app, "#diff-body")


async def test_missing_profile_explains_capture(tmp_path: Path) -> None:
    app, machine = make_app(tmp_path, profile=None)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        assert "No profile yet" in card(app, "ov-status")
        assert "AnniWin11 capture" in card(app, "ov-status")
        assert machine.engines_built == 0


async def test_profile_error_is_shown_with_brackets_intact(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path, profile="[settings]\nenable = ['no.such-thing']\n")
    async with app.run_test() as pilot:
        await settle(app, pilot)
        status = card(app, "ov-status")
        assert "[settings] enable" in status
        assert "no.such-thing" in status


async def test_system_error_is_shown_and_r_recovers(tmp_path: Path) -> None:
    machine = Machine()
    broken = {"on": True}

    def flaky() -> Engine:
        if broken["on"]:
            raise RuntimeError("winget is not installed")
        return machine.engine()

    app = AnniWin11App(windows=WIN11, profile_path=tmp_path / "p.toml", engine_factory=flaky)
    (tmp_path / "p.toml").write_text(PROFILE, encoding="utf-8")
    async with app.run_test() as pilot:
        await settle(app, pilot)
        assert "winget is not installed" in card(app, "ov-status")
        broken["on"] = False
        await pilot.press("r")
        await settle(app, pilot)
        assert "1 missing" in card(app, "ov-status")


async def test_logs_view_receives_log_lines(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        lines = "\n".join(app.query_one("#log", Log).lines)
        assert "check done" in lines


# ── applying ───────────────────────────────────────────────────────────


async def test_apply_asks_then_applies_and_verifies(tmp_path: Path) -> None:
    app, machine = make_app(tmp_path)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        await pilot.press("4")
        await pilot.pause()
        button = app.query_one("#apply-button", Button)
        assert not button.disabled and "3" in str(button.label)

        await pilot.press("a")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmDialog)
        await pilot.press("y")
        await settle(app, pilot)

        assert machine.winget.installs == [("7zip.7zip", "winget")]
        assert machine.appx.removed == ["Microsoft.BingNews"]
        assert machine.points.created == []  # nothing medium-risk
        progress = text(app, "#apply-progress")
        assert "3 of 3 done and verified" in progress
        assert app.state.plan is not None and app.state.plan.empty
        assert "matches the profile" in card(app, "ov-status")


async def test_enter_on_dialog_cancels(tmp_path: Path) -> None:
    """Cancel has the focus: Enter alone must never apply."""
    app, machine = make_app(tmp_path)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        await pilot.press("3", "a")
        await pilot.pause()
        await pilot.press("enter")
        await settle(app, pilot)
        assert machine.winget.installs == []
        assert not app.state.applying


async def test_apply_key_only_on_plan_and_apply_views(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        await pilot.press("1", "a")
        await pilot.pause()
        assert not isinstance(app.screen, ConfirmDialog)


async def test_nothing_to_apply_disables_button(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path, profile='[apps]\ninstall = ["Git.Git"]\n')
    async with app.run_test() as pilot:
        await settle(app, pilot)
        await pilot.press("4")
        await pilot.pause()
        assert app.query_one("#apply-button", Button).disabled
        assert "Nothing to do" in text(app, "#apply-intro")


RISKY = '[debloat]\nremove = ["Microsoft.YourPhone"]\n'


async def test_risky_plan_makes_restore_point_first(tmp_path: Path) -> None:
    machine = Machine(appx=FakeAppx(names={"Microsoft.YourPhone"}))
    app, _ = make_app(tmp_path, profile=RISKY, machine=machine)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        await pilot.press("4", "a", "y")
        await settle(app, pilot)
        assert len(machine.points.created) == 1
        assert machine.appx.removed == ["Microsoft.YourPhone"]
        assert "restore point created" in text(app, "#apply-progress")


async def test_failed_restore_point_asks_and_no_changes_nothing(tmp_path: Path) -> None:
    machine = Machine(
        appx=FakeAppx(names={"Microsoft.YourPhone"}),
        points=FakeRestorePoints(ok=False, message="System Protection is off"),
    )
    app, _ = make_app(tmp_path, profile=RISKY, machine=machine)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        await pilot.press("4", "a", "y")
        await settle(app, pilot)
        assert isinstance(app.screen, ConfirmDialog)  # continue without one?
        await pilot.press("n")
        await settle(app, pilot)
        assert machine.appx.removed == []
        assert not app.state.applying
        assert "Nothing changed" in text(app, "#apply-progress")


async def test_failed_restore_point_can_continue(tmp_path: Path) -> None:
    machine = Machine(
        appx=FakeAppx(names={"Microsoft.YourPhone"}),
        points=FakeRestorePoints(ok=False, message="needs administrator rights"),
    )
    app, _ = make_app(tmp_path, profile=RISKY, machine=machine)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        await pilot.press("4", "a", "y")
        await settle(app, pilot)
        await pilot.press("y")
        await settle(app, pilot)
        assert machine.appx.removed == ["Microsoft.YourPhone"]


async def test_not_elevated_skips_admin_settings(tmp_path: Path) -> None:
    machine = Machine(elevated=False)
    profile = '[settings]\nenable = ["system.long-paths", "theme.dark-mode"]\n'
    app, _ = make_app(tmp_path, profile=profile, machine=machine)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        assert "Not elevated" in card(app, "ov-machine")
        await pilot.press("3")
        await pilot.pause()
        assert "will be skipped" in text(app, "#plan-notes")
        await pilot.press("a", "y")
        await settle(app, pilot)
        progress = text(app, "#apply-progress")
        assert "1 of 2 done and verified" in progress
        assert "1 skipped" in progress
        assert all(not key.startswith("HKLM") for key, _, _ in machine.registry.writes)


async def test_quit_is_refused_while_applying(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path, check_on_start=False)
    async with app.run_test() as pilot:
        app.state.applying = True
        await app.action_quit()
        await pilot.pause()
        assert app.is_running
        app.state.applying = False


# ── backup ─────────────────────────────────────────────────────────────


def backup_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, Machine]:
    home = tmp_path / "home"
    (home / "notes").mkdir(parents=True)
    (home / "notes" / "a.txt").write_text("hello", encoding="utf-8")
    monkeypatch.setenv("USERPROFILE", str(home))
    (tmp_path / "E").mkdir()
    machine = Machine(drives=FakeDrives({tmp_path / "E": 7}))
    folder = tmp_path / "E" / "AnniBackup"
    marker = init_destination(folder, machine.drives).marker
    profile = (
        f"[backup]\ndestination = '{folder}'\nid = \"{marker.id}\"\n"
        "paths = ['%USERPROFILE%\\notes']\n"
    )
    return profile, machine


async def test_backup_view_backs_up_and_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile, machine = backup_profile(tmp_path, monkeypatch)
    app, _ = make_app(tmp_path, profile=profile, machine=machine)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        await pilot.press("5")
        await pilot.pause()
        assert "AnniBackup" in card(app, "bk-dest")
        assert "No backups yet" in card(app, "bk-list")

        await pilot.press("b")
        await settle(app, pilot)
        assert "1 files" in card(app, "bk-list")
        assert "checked" in text(app, "#bk-progress")

        await pilot.press("v")
        await settle(app, pilot)
        assert "all 1 files match" in text(app, "#bk-progress")


async def test_backup_view_without_drive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    profile, machine = backup_profile(tmp_path, monkeypatch)
    machine.drives = FakeDrives({})
    (tmp_path / "E" / "AnniBackup" / "anniwin11-backup.json").unlink()
    app, _ = make_app(tmp_path, profile=profile, machine=machine)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        assert "Connect the backup drive" in card(app, "bk-dest")
        assert app.query_one("#backup-button", Button).disabled


async def test_backup_view_without_section(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    async with app.run_test() as pilot:
        await settle(app, pilot)
        assert "backup init" in card(app, "bk-dest")
