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

"""The data the engine works on: what the machine looks like, what to do about it."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class Status(StrEnum):
    """How one profile item compares to the machine."""

    OK = "ok"
    """In the profile and on the machine, as described."""

    MISSING = "missing"
    """In the profile, not on the machine. Apply fixes it."""

    EXTRA = "extra"
    """On the machine, not in the profile. Reported only, never removed."""


@dataclass(frozen=True)
class ItemState:
    area: str
    id: str
    status: Status
    detail: str = ""


@dataclass(frozen=True)
class Report:
    """The result of comparing the machine to a profile."""

    items: tuple[ItemState, ...]

    def with_status(self, status: Status) -> tuple[ItemState, ...]:
        return tuple(item for item in self.items if item.status is status)

    @property
    def missing(self) -> tuple[ItemState, ...]:
        return self.with_status(Status.MISSING)

    @property
    def in_sync(self) -> bool:
        """True when apply would have nothing to do."""
        return not self.missing

    def get(self, area: str, item_id: str) -> ItemState | None:
        key = item_id.casefold()
        for item in self.items:
            if item.area == area and item.id.casefold() == key:
                return item
        return None


class ActionKind(StrEnum):
    INSTALL = "install"


@dataclass(frozen=True)
class Action:
    """One change apply would make. Self-contained, so it can be replayed."""

    area: str
    id: str
    kind: ActionKind
    summary: str
    params: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Plan:
    actions: tuple[Action, ...]

    @property
    def empty(self) -> bool:
        return not self.actions

    def __len__(self) -> int:
        return len(self.actions)


@dataclass(frozen=True)
class ActionResult:
    """What happened to one action, after checking the machine again."""

    action: Action
    ok: bool
    message: str
    reboot_required: bool = False


@dataclass(frozen=True)
class ApplyOutcome:
    results: tuple[ActionResult, ...]
    report: Report
    """The machine compared to the profile again, after every action."""

    @property
    def failed(self) -> tuple[ActionResult, ...]:
        return tuple(result for result in self.results if not result.ok)

    @property
    def reboot_required(self) -> bool:
        return any(result.reboot_required for result in self.results)

    @property
    def ok(self) -> bool:
        return not self.failed
