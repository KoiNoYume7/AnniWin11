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

"""The contract every area implements."""

from collections.abc import Sequence
from typing import Protocol

from ..models import Action, ActionResult, ItemState
from ..profile import Profile


class Provider(Protocol):
    #: Short name of the area, e.g. "apps". Shown to the user.
    area: str

    def capture(self, profile: Profile) -> Profile:
        """``profile`` with this area's section filled from the machine."""
        ...

    def inspect(self, profile: Profile) -> list[ItemState]:
        """Compare the machine to this area's section. Never changes anything."""
        ...

    def plan(self, profile: Profile, states: Sequence[ItemState]) -> list[Action]:
        """The actions that would turn every MISSING item into OK."""
        ...

    def apply(self, action: Action) -> ActionResult:
        """Run one action. The engine verifies the result afterwards."""
        ...
