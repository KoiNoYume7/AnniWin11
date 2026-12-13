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

"""Debloat: preinstalled apps from the shipped catalog, kept removed."""

import dataclasses
from collections.abc import Mapping, Sequence

from ..catalog import DebloatDef, debloat_catalog
from ..models import Action, ActionKind, ActionResult, ItemState, Restart, Status
from ..profile import DebloatSection, Profile
from ..system.appx import AppxManager

AREA = "debloat"


class DebloatProvider:
    area = AREA

    def __init__(
        self,
        appx: AppxManager,
        catalog: Mapping[str, DebloatDef] | None = None,
    ) -> None:
        self.appx = appx
        self.catalog = catalog if catalog is not None else debloat_catalog()

    def _installed(self) -> set[str]:
        return {package.key for package in self.appx.installed()}

    def capture(self, profile: Profile) -> Profile:
        """Every catalog app that is absent now: keep it that way."""
        installed = self._installed()
        absent = tuple(name for name in self.catalog if name.casefold() not in installed)
        return dataclasses.replace(profile, debloat=DebloatSection(remove=absent))

    def inspect(self, profile: Profile) -> list[ItemState]:
        if not profile.debloat.remove:
            return []
        installed = self._installed()
        states = []
        for name in profile.debloat.remove:
            entry = self.catalog[name]
            status = Status.MISSING if name.casefold() in installed else Status.OK
            states.append(ItemState(AREA, name, status, entry.title))
        return states

    def plan(self, profile: Profile, states: Sequence[ItemState]) -> list[Action]:
        actions = []
        for state in states:
            if state.area != AREA or state.status is not Status.MISSING:
                continue
            entry = self.catalog[state.id]
            actions.append(
                Action(
                    area=AREA,
                    id=entry.package,
                    kind=ActionKind.REMOVE,
                    summary=f"Remove: {entry.title}",
                    risk=entry.risk,
                    restart=Restart.NONE,
                )
            )
        return actions

    def apply(self, action: Action) -> ActionResult:
        result = self.appx.remove(action.id)
        return ActionResult(action, ok=result.ok, message=result.message)
