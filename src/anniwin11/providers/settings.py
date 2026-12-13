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

"""Settings: registry-backed Windows settings from the shipped catalog."""

import dataclasses
from collections.abc import Mapping, Sequence

from ..catalog import RegistryValue, SettingDef, settings_catalog
from ..models import Action, ActionKind, ActionResult, ItemState, Status
from ..profile import Profile, SettingsSection
from ..system.registry import Registry, RegistryError

AREA = "settings"


class SettingsProvider:
    area = AREA

    def __init__(
        self,
        registry: Registry,
        catalog: Mapping[str, SettingDef] | None = None,
    ) -> None:
        self.registry = registry
        self.catalog = catalog if catalog is not None else settings_catalog()

    def _matches(self, value: RegistryValue) -> bool:
        current = self.registry.read(value.key, value.name)
        if current is None:
            return False
        if value.type in ("dword", "qword"):
            return current.type in ("dword", "qword") and current.data == value.data
        return current.type in ("string", "expand_string") and current.data == value.data

    def is_applied(self, setting: SettingDef) -> bool:
        try:
            return all(self._matches(value) for value in setting.values)
        except RegistryError:
            return False

    def capture(self, profile: Profile) -> Profile:
        applied = tuple(
            setting_id for setting_id, setting in self.catalog.items() if self.is_applied(setting)
        )
        # Two catalog settings may share a value (hide search / icon only);
        # only one of them can match, so the capture never conflicts.
        return dataclasses.replace(profile, settings=SettingsSection(enable=applied))

    def inspect(self, profile: Profile) -> list[ItemState]:
        states = []
        for setting_id in profile.settings.enable:
            setting = self.catalog[setting_id]
            status = Status.OK if self.is_applied(setting) else Status.MISSING
            states.append(ItemState(AREA, setting_id, status, setting.title))
        return states

    def plan(self, profile: Profile, states: Sequence[ItemState]) -> list[Action]:
        actions = []
        for state in states:
            if state.area != AREA or state.status is not Status.MISSING:
                continue
            setting = self.catalog[state.id]
            actions.append(
                Action(
                    area=AREA,
                    id=setting.id,
                    kind=ActionKind.SET,
                    summary=f"Set: {setting.title}",
                    risk=setting.risk,
                    needs_admin=setting.needs_admin,
                    restart=setting.restart,
                )
            )
        return actions

    def apply(self, action: Action) -> ActionResult:
        setting = self.catalog[action.id]
        try:
            for value in setting.values:
                self.registry.write(value.key, value.name, value.type, value.data)
        except RegistryError as error:
            return ActionResult(action, ok=False, message=str(error))
        return ActionResult(action, ok=True, message="set")
