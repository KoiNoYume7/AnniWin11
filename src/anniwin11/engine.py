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

from .models import Action, ActionResult, ApplyOutcome, Plan, Report, Status
from .profile import Profile
from .providers.base import Provider

log = logging.getLogger(__name__)

#: Called before an action starts (result None) and after it finished.
ProgressCallback = Callable[[int, Action, ActionResult | None], None]


class Engine:
    def __init__(self, providers: Sequence[Provider]) -> None:
        self.providers = {provider.area: provider for provider in providers}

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
                result, ok=False, message=f"{result.message}, but not found afterwards"
            )
        if not result.ok and present:
            return dataclasses.replace(result, ok=True, message=f"present ({result.message})")
        return result
