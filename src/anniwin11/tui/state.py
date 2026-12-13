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

"""What the interface knows about this PC, shared by every view."""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ..backup.destination import Destination
from ..backup.store import BackupInfo
from ..models import Action, Plan, Report
from ..profile import Profile


@dataclass
class TuiState:
    profile_path: Path
    profile: Profile | None = None
    profile_missing: bool = False
    error: str | None = None
    """A profile or system problem that stopped the last check."""
    report: Report | None = None
    plan: Plan | None = None
    checking: bool = False
    applying: bool = False
    checked_at: datetime | None = None
    elevated: bool | None = None
    """None until the engine exists (after the first check)."""
    skipped: tuple[Action, ...] = field(default_factory=tuple)
    """Plan actions apply would skip for lack of administrator rights."""
    backup_destination: Destination | None = None
    backup_error: str | None = None
    backups: tuple[BackupInfo, ...] = ()
    backing_up: bool = False

    @property
    def busy(self) -> bool:
        return self.checking or self.applying or self.backing_up

    @property
    def can_back_up(self) -> bool:
        return (
            not self.busy
            and self.profile is not None
            and self.profile.backup is not None
            and self.backup_destination is not None
        )

    @property
    def can_apply(self) -> bool:
        return (
            not self.busy
            and self.error is None
            and self.profile is not None
            and self.plan is not None
            and not self.plan.empty
        )
