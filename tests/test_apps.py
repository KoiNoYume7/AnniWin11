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

from anniwin11.engine import Engine
from anniwin11.models import ActionKind, Status
from anniwin11.profile import AppSpec, AppsSection, Profile
from anniwin11.providers.apps import AppsProvider, default_ignore_patterns, matches_any
from anniwin11.system.winget import NO_PACKAGE_FOUND, REBOOT_REQUIRED_TO_FINISH, InstalledPackage

from .fakes import FakeWinget


def profile(*ids: str, ignore: tuple[str, ...] = ()) -> Profile:
    return Profile(
        name="test",
        apps=AppsSection(install=tuple(AppSpec(i) for i in ids), ignore=ignore),
    )


def engine_for(fake: FakeWinget) -> Engine:
    return Engine([AppsProvider(fake, ignore_patterns=["Microsoft.VCRedist.*"])])


# ── catalog ────────────────────────────────────────────────────────────


def test_shipped_ignore_list_covers_runtimes() -> None:
    patterns = default_ignore_patterns()
    assert matches_any("Microsoft.VCRedist.2015+.x64", patterns)
    assert matches_any("microsoft.ui.xaml.2.8", patterns)
    assert not matches_any("Git.Git", patterns)
    assert not matches_any("Microsoft.PowerShell", patterns)


# ── capture ────────────────────────────────────────────────────────────


def test_capture_sorts_skips_ignored_and_unknown_sources() -> None:
    fake = FakeWinget.with_ids("Zed.Zed", "Git.Git", "Microsoft.VCRedist.2013.x64")
    fake.packages += FakeWinget.with_ids("9WZDNCRFJ3PT", source="msstore").packages
    fake.packages += FakeWinget.with_ids("Odd.Thing", source="some-private-source").packages
    captured = engine_for(fake).capture(name="Desk")
    assert captured.name == "Desk"
    assert captured.apps.install == (
        AppSpec("Git.Git"),
        AppSpec("Zed.Zed"),
        AppSpec("9WZDNCRFJ3PT", "msstore"),
    )


# ── inspect ────────────────────────────────────────────────────────────


def test_inspect_reports_ok_missing_and_extra() -> None:
    fake = FakeWinget.with_ids("git.git", "Extra.App", "Microsoft.VCRedist.2013.x64")
    report = engine_for(fake).inspect(profile("Git.Git", "Missing.App"))
    assert {(i.id, i.status) for i in report.items} == {
        ("Git.Git", Status.OK),
        ("Missing.App", Status.MISSING),
        ("Extra.App", Status.EXTRA),
    }
    assert not report.in_sync


def test_profile_ignore_hides_extras() -> None:
    fake = FakeWinget.with_ids("Extra.App")
    report = engine_for(fake).inspect(profile(ignore=("extra.*",)))
    assert report.items == ()
    assert report.in_sync


# ── plan ───────────────────────────────────────────────────────────────


def test_plan_installs_only_missing_with_their_source() -> None:
    fake = FakeWinget.with_ids("Git.Git", "Extra.App")
    wanted = Profile(
        apps=AppsSection(install=(AppSpec("Git.Git"), AppSpec("9WZDNCRFJ3PT", "msstore")))
    )
    engine = engine_for(fake)
    plan = engine.plan(wanted, engine.inspect(wanted))
    assert len(plan) == 1
    action = plan.actions[0]
    assert (action.id, action.kind, action.params["source"]) == (
        "9WZDNCRFJ3PT",
        ActionKind.INSTALL,
        "msstore",
    )
    assert "msstore" in action.summary


def test_plan_is_empty_in_sync() -> None:
    fake = FakeWinget.with_ids("Git.Git")
    engine = engine_for(fake)
    assert engine.plan(profile("Git.Git"), engine.inspect(profile("Git.Git"))).empty


# ── apply + verify ─────────────────────────────────────────────────────


def test_apply_installs_and_verifies() -> None:
    fake = FakeWinget()
    engine = engine_for(fake)
    wanted = profile("Git.Git", "Zed.Zed")
    events: list[tuple[int, str, bool | None]] = []
    outcome = engine.apply(
        wanted,
        engine.plan(wanted, engine.inspect(wanted)),
        lambda i, a, r: events.append((i, a.id, None if r is None else r.ok)),
    )
    assert outcome.ok
    assert outcome.report.in_sync
    assert fake.installs == [("Git.Git", "winget"), ("Zed.Zed", "winget")]
    assert events == [
        (0, "Git.Git", None),
        (0, "Git.Git", True),
        (1, "Zed.Zed", None),
        (1, "Zed.Zed", True),
    ]


def test_apply_twice_does_nothing_the_second_time() -> None:
    fake = FakeWinget()
    engine = engine_for(fake)
    wanted = profile("Git.Git")
    engine.apply(wanted, engine.plan(wanted, engine.inspect(wanted)))
    assert engine.plan(wanted, engine.inspect(wanted)).empty


def test_failure_does_not_stop_the_rest() -> None:
    fake = FakeWinget(outcomes={"Bad.App": NO_PACKAGE_FOUND})
    engine = engine_for(fake)
    wanted = profile("Bad.App", "Git.Git")
    outcome = engine.apply(wanted, engine.plan(wanted, engine.inspect(wanted)))
    assert [r.ok for r in outcome.results] == [False, True]
    assert "no package with this id" in outcome.failed[0].message


def test_success_without_the_app_counts_as_failure() -> None:
    fake = FakeWinget(lies={"Liar.App"})
    engine = engine_for(fake)
    wanted = profile("Liar.App")
    outcome = engine.apply(wanted, engine.plan(wanted, engine.inspect(wanted)))
    assert not outcome.ok
    assert "not found afterwards" in outcome.failed[0].message


def test_reboot_pending_install_is_trusted_and_flagged() -> None:
    fake = FakeWinget(outcomes={"Driver.App": REBOOT_REQUIRED_TO_FINISH}, lies={"Driver.App"})
    engine = engine_for(fake)
    wanted = profile("Driver.App")
    outcome = engine.apply(wanted, engine.plan(wanted, engine.inspect(wanted)))
    assert outcome.ok
    assert outcome.reboot_required


def test_exception_in_one_action_is_contained() -> None:
    class Exploding(FakeWinget):
        def install(self, package_id: str, source: str):  # type: ignore[no-untyped-def]
            if package_id == "Boom.App":
                raise OSError("disk on fire")
            return super().install(package_id, source)

    fake = Exploding()
    engine = engine_for(fake)
    wanted = profile("Boom.App", "Git.Git")
    outcome = engine.apply(wanted, engine.plan(wanted, engine.inspect(wanted)))
    assert [r.ok for r in outcome.results] == [False, True]
    assert "disk on fire" in outcome.results[0].message


def test_profile_without_apps_does_not_query_winget() -> None:
    class Unreachable(FakeWinget):
        def installed(self) -> list[InstalledPackage]:
            raise AssertionError("winget must not be asked")

    assert AppsProvider(Unreachable()).inspect(Profile()) == []
