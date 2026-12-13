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

from anniwin11.catalog import settings_catalog
from anniwin11.engine import NEEDS_ADMIN, Engine
from anniwin11.models import Restart, Risk, Status
from anniwin11.profile import DebloatSection, Profile, SettingsSection
from anniwin11.providers.debloat import DebloatProvider
from anniwin11.providers.settings import SettingsProvider

from .fakes import FakeAppx, FakeRegistry, FakeRestorePoints

ADVANCED = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"


def settings_profile(*ids: str) -> Profile:
    return Profile(settings=SettingsSection(enable=ids))


def debloat_profile(*names: str) -> Profile:
    return Profile(debloat=DebloatSection(remove=names))


def engine(
    registry: FakeRegistry | None = None,
    appx: FakeAppx | None = None,
    *,
    elevated: bool = True,
    restore: FakeRestorePoints | None = None,
) -> Engine:
    return Engine(
        [SettingsProvider(registry or FakeRegistry()), DebloatProvider(appx or FakeAppx())],
        elevated=elevated,
        restore_points=restore,
    )


# ── settings ───────────────────────────────────────────────────────────


def test_setting_applied_only_when_every_value_matches() -> None:
    registry = FakeRegistry()
    personalize = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    registry.set(personalize, "AppsUseLightTheme", "dword", 0)
    registry.set(personalize, "SystemUsesLightTheme", "dword", 1)
    report = engine(registry).inspect(settings_profile("theme.dark-mode"))
    assert report.items[0].status is Status.MISSING
    registry.set(personalize, "SystemUsesLightTheme", "dword", 0)
    assert engine(registry).inspect(settings_profile("theme.dark-mode")).in_sync


def test_setting_type_must_match() -> None:
    registry = FakeRegistry()
    registry.set(ADVANCED, "HideFileExt", "string", "0")  # wrong type
    report = engine(registry).inspect(settings_profile("explorer.show-file-extensions"))
    assert report.items[0].status is Status.MISSING


def test_capture_settings_finds_applied_ones() -> None:
    registry = FakeRegistry()
    registry.set(ADVANCED, "HideFileExt", "dword", 0)
    registry.set(ADVANCED, "TaskbarAl", "dword", 1)  # Windows default, not the tweak
    registry.set(
        r"HKCU\Software\Microsoft\Windows\CurrentVersion\Search", "SearchboxTaskbarMode", "dword", 0
    )
    captured = engine(registry).capture()
    assert captured.settings.enable == ("explorer.show-file-extensions", "taskbar.hide-search")


def test_apply_settings_writes_and_verifies() -> None:
    registry = FakeRegistry()
    e = engine(registry)
    wanted = settings_profile("mouse.disable-acceleration", "explorer.classic-context-menu")
    plan = e.plan(wanted, e.inspect(wanted))
    assert [a.restart for a in plan.actions] == [Restart.SIGNOUT, Restart.EXPLORER]
    outcome = e.apply(wanted, plan)
    assert outcome.ok and outcome.report.in_sync
    assert outcome.restart is Restart.SIGNOUT
    assert (r"HKCU\Control Panel\Mouse", "MouseSpeed", "0") in registry.writes
    assert (
        registry.read(
            r"HKCU\Software\Classes\CLSID\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}\InprocServer32", ""
        )
        is not None
    )


def test_admin_settings_are_skipped_without_elevation() -> None:
    registry = FakeRegistry()
    e = engine(registry, elevated=False)
    wanted = settings_profile("system.long-paths", "theme.dark-mode")
    plan = e.plan(wanted, e.inspect(wanted))
    assert [a.id for a in e.skipped_for_admin(plan)] == ["system.long-paths"]
    outcome = e.apply(wanted, plan)
    skipped, done = outcome.results
    assert skipped.skipped and not skipped.ok and skipped.message == NEEDS_ADMIN
    assert done.ok
    assert all(not key.startswith("HKLM") for key, _, _ in registry.writes)


def test_access_denied_becomes_a_failed_action() -> None:
    registry = FakeRegistry(denied_hives={"HKLM"})
    e = engine(registry, elevated=True)
    wanted = settings_profile("system.long-paths")
    outcome = e.apply(wanted, e.plan(wanted, e.inspect(wanted)))
    assert not outcome.ok
    assert "access denied" in outcome.failed[0].message


def test_value_that_does_not_stick_is_caught() -> None:
    class Forgetful(FakeRegistry):
        def write(self, key: str, name: str, value_type: str, data: int | str) -> None:
            self.writes.append((key, name, data))  # pretends, stores nothing

    e = engine(Forgetful())
    wanted = settings_profile("taskbar.align-left")
    outcome = e.apply(wanted, e.plan(wanted, e.inspect(wanted)))
    assert "did not stick" in outcome.failed[0].message


# ── debloat ────────────────────────────────────────────────────────────


def test_debloat_status_and_removal() -> None:
    appx = FakeAppx(names={"Microsoft.BingNews", "Microsoft.WindowsCalculator"})
    e = engine(appx=appx)
    wanted = debloat_profile("Microsoft.BingNews", "Microsoft.BingWeather")
    report = e.inspect(wanted)
    assert {(i.id, i.status) for i in report.items} == {
        ("Microsoft.BingNews", Status.MISSING),
        ("Microsoft.BingWeather", Status.OK),
    }
    outcome = e.apply(wanted, e.plan(wanted, report))
    assert outcome.ok
    assert appx.removed == ["Microsoft.BingNews"]
    assert "Microsoft.WindowsCalculator" in appx.names


def test_debloat_skips_query_when_profile_has_none() -> None:
    appx = FakeAppx()
    engine(appx=appx).inspect(Profile())
    assert appx.queries == 0


def test_capture_debloat_lists_absent_catalog_apps() -> None:
    appx = FakeAppx(names={"Microsoft.BingNews", "Microsoft.YourPhone"})
    removed = engine(appx=appx).capture().debloat.remove
    assert "Microsoft.BingNews" not in removed
    assert "Microsoft.BingWeather" in removed


def test_failed_removal_is_reported() -> None:
    appx = FakeAppx(names={"Clipchamp.Clipchamp"}, failing={"Clipchamp.Clipchamp"})
    e = engine(appx=appx)
    wanted = debloat_profile("Clipchamp.Clipchamp")
    outcome = e.apply(wanted, e.plan(wanted, e.inspect(wanted)))
    assert "0x80073CFA" in outcome.failed[0].message


# ── risk and restore points ────────────────────────────────────────────


def test_medium_risk_makes_plan_risky() -> None:
    appx = FakeAppx(names={"Microsoft.YourPhone", "Microsoft.BingNews"})
    e = engine(appx=appx)
    low = debloat_profile("Microsoft.BingNews")
    assert not e.plan(low, e.inspect(low)).risky
    medium = debloat_profile("Microsoft.YourPhone")
    plan = e.plan(medium, e.inspect(medium))
    assert plan.risky and plan.actions[0].risk is Risk.MEDIUM


def test_restore_point_goes_through_the_engine() -> None:
    points = FakeRestorePoints()
    result = engine(restore=points).create_restore_point()
    assert result.ok and points.created and "AnniWin11" in points.created[0]
    assert not engine().create_restore_point().ok  # none configured


def test_every_catalog_setting_round_trips() -> None:
    """Apply every setting (except the documented alternative) to an empty registry."""
    ids = [i for i in settings_catalog() if i != "taskbar.search-icon-only"]
    e = engine(FakeRegistry())
    wanted = settings_profile(*ids)
    outcome = e.apply(wanted, e.plan(wanted, e.inspect(wanted)))
    assert outcome.ok, [r.message for r in outcome.failed]
    assert outcome.report.in_sync
