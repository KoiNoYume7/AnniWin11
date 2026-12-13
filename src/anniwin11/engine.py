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

"""The engine: inspect -> plan -> apply -> verify, across every area.

It never decides on its own to change something: callers get a Plan to
show the user, and only a Plan they pass back in is applied.
"""

import dataclasses
import logging
from collections.abc import Callable, Sequence

from . import __version__
from .models import Action, ActionKind, ActionResult, ApplyOutcome, Plan, Report, Status
from .profile import Profile
from .providers.base import Provider
from .system.restore_point import RestorePointResult, RestorePoints

log = logging.getLogger(__name__)

#: Called before an action starts (result None) and after it finished.
ProgressCallback = Callable[[int, Action, ActionResult | None], None]

#: How to say that the fresh check contradicts an action that reported success.
_DISAGREES = {
    ActionKind.INSTALL: "but not found afterwards",
    ActionKind.SET: "but the setting did not stick",
    ActionKind.REMOVE: "but it is still installed afterwards",
}

NEEDS_ADMIN = "skipped: needs administrator rights (run AnniWin11 from an elevated terminal)"


class Engine:
    def __init__(
        self,
        providers: Sequence[Provider],
        *,
        elevated: bool = True,
        restore_points: RestorePoints | None = None,
    ) -> None:
        self.providers = {provider.area: provider for provider in providers}
        self.elevated = elevated
        self.restore_points = restore_points

    def skipped_for_admin(self, plan: Plan) -> tuple[Action, ...]:
        """Actions apply will skip because this process is not elevated."""
        return () if self.elevated else plan.needs_admin

    def create_restore_point(self) -> RestorePointResult:
        if self.restore_points is None:
            return RestorePointResult(False, "restore points are not available")
        result = self.restore_points.create(f"AnniWin11 {__version__}: before apply")
        log.info("restore point: %s (%s)", result.ok, result.message)
        return result

    def capture(self, name: str = "") -> Profile:
        profile = Profile(name=name)
        for provider in self.providers.values():
            profile = provider.capture(profile)
        return profile

    def inspect(self, profile: Profile) -> Report:
        items = []
        for provider in self.providers.values():
            items.extend(provider.inspect(profile))
        return Report(items=tuple(items))

    def plan(self, profile: Profile, report: Report) -> Plan:
        actions: list[Action] = []
        for area, provider in self.providers.items():
            states = [item for item in report.items if item.area == area]
            actions.extend(provider.plan(profile, states))
        return Plan(actions=tuple(actions))

    def apply(
        self,
        profile: Profile,
        plan: Plan,
        progress: ProgressCallback | None = None,
    ) -> ApplyOutcome:
        """Run every action, then check the machine again.

        An action only counts as done when the fresh check agrees: an
        installer reporting success is not enough.
        """
        results: list[ActionResult] = []
        for index, action in enumerate(plan.actions):
            if progress:
                progress(index, action, None)
            if action.needs_admin and not self.elevated:
                result = ActionResult(action, ok=False, message=NEEDS_ADMIN, skipped=True)
                results.append(result)
                if progress:
                    progress(index, action, result)
                continue
            try:
                result = self.providers[action.area].apply(action)
            except Exception as error:  # one failing action must not stop the rest
                log.exception("action %s %s failed", action.kind, action.id)
                result = ActionResult(action, ok=False, message=f"error: {error}")
            log.info("%s %s: %s", action.kind, action.id, result.message)
            results.append(result)
            if progress:
                progress(index, action, result)

        report = self.inspect(profile)
        verified = tuple(self._verify(result, report) for result in results)
        return ApplyOutcome(results=verified, report=report)

    @staticmethod
    def _verify(result: ActionResult, report: Report) -> ActionResult:
        state = report.get(result.action.area, result.action.id)
        present = state is not None and state.status is Status.OK
        if result.ok and not present:
            if result.reboot_required:
                return result  # some installers only finish after the restart
            return dataclasses.replace(
                result, ok=False, message=f"{result.message}, {_DISAGREES[result.action.kind]}"
            )
        if not result.ok and present:
            return dataclasses.replace(result, ok=True, message=f"present ({result.message})")
        return result
