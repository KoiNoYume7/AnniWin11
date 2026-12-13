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

"""Apps: installed with winget, from the winget or Microsoft Store source."""

import dataclasses
import tomllib
from collections.abc import Iterable, Sequence
from fnmatch import fnmatchcase
from importlib import resources

from ..models import Action, ActionKind, ActionResult, ItemState, Status
from ..profile import SOURCES, AppSpec, AppsSection, Profile
from ..system.winget import InstalledPackage, PackageManager

AREA = "apps"


def default_ignore_patterns() -> tuple[str, ...]:
    """Patterns from the shipped catalog (``catalog/apps.toml``)."""
    text = resources.files("anniwin11.catalog").joinpath("apps.toml").read_text(encoding="utf-8")
    return tuple(entry["pattern"] for entry in tomllib.loads(text).get("ignore", []))


def matches_any(package_id: str, patterns: Iterable[str]) -> bool:
    key = package_id.casefold()
    return any(fnmatchcase(key, pattern.casefold()) for pattern in patterns)


class AppsProvider:
    area = AREA

    def __init__(
        self,
        manager: PackageManager,
        ignore_patterns: Sequence[str] | None = None,
    ) -> None:
        self.manager = manager
        self.ignore_patterns = (
            tuple(ignore_patterns) if ignore_patterns is not None else default_ignore_patterns()
        )

    def _installed(self) -> dict[str, InstalledPackage]:
        return {package.key: package for package in self.manager.installed()}

    def capture(self, profile: Profile) -> Profile:
        specs = [
            AppSpec(id=package.id, source=package.source)
            for package in self._installed().values()
            if package.source in SOURCES and not matches_any(package.id, self.ignore_patterns)
        ]
        specs.sort(key=lambda spec: (SOURCES.index(spec.source), spec.key))
        section = AppsSection(install=tuple(specs), ignore=profile.apps.ignore)
        return dataclasses.replace(profile, apps=section)

    def inspect(self, profile: Profile) -> list[ItemState]:
        if not profile.apps.install:
            return []  # a profile without apps does not manage apps: no extras, no winget call
        installed = self._installed()
        states: list[ItemState] = []
        for spec in profile.apps.install:
            package = installed.get(spec.key)
            if package is None:
                states.append(ItemState(AREA, spec.id, Status.MISSING, spec.source))
            else:
                states.append(ItemState(AREA, spec.id, Status.OK, package.version))

        wanted = {spec.key for spec in profile.apps.install}
        ignored = (*self.ignore_patterns, *profile.apps.ignore)
        for package in sorted(installed.values(), key=lambda p: p.key):
            if package.key not in wanted and not matches_any(package.id, ignored):
                states.append(ItemState(AREA, package.id, Status.EXTRA, package.source))
        return states

    def plan(self, profile: Profile, states: Sequence[ItemState]) -> list[Action]:
        sources = {spec.key: spec.source for spec in profile.apps.install}
        actions = []
        for state in states:
            if state.area != AREA or state.status is not Status.MISSING:
                continue
            source = sources.get(state.id.casefold(), state.detail)
            actions.append(
                Action(
                    area=AREA,
                    id=state.id,
                    kind=ActionKind.INSTALL,
                    summary=f"Install {state.id}" + ("" if source == "winget" else f" ({source})"),
                    params={"source": source},
                )
            )
        return actions

    def apply(self, action: Action) -> ActionResult:
        result = self.manager.install(action.id, action.params.get("source", "winget"))
        return ActionResult(
            action=action,
            ok=result.succeeded,
            message=result.message,
            reboot_required=result.reboot_required,
        )
