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

"""System restore points, made before risky changes."""

from dataclasses import dataclass
from typing import Protocol

from .powershell import PowerShellError, run_script


@dataclass(frozen=True)
class RestorePointResult:
    ok: bool
    message: str


class RestorePoints(Protocol):
    def create(self, description: str) -> RestorePointResult: ...


def create_script(description: str) -> str:
    safe = description.replace("'", "''")
    return (
        "$w = $null; "
        f"Checkpoint-Computer -Description '{safe}' -RestorePointType MODIFY_SETTINGS "
        "-WarningVariable w -WarningAction SilentlyContinue; "
        "if ($w) { 'RECENT' } else { 'CREATED' }"
    )


def interpret(exit_code: int, stdout: str, error_line: str) -> RestorePointResult:
    if exit_code != 0:
        if "administrator" in error_line.casefold() or "access" in error_line.casefold():
            return RestorePointResult(False, "needs administrator rights")
        return RestorePointResult(False, error_line)
    if "RECENT" in stdout:
        # Windows allows one restore point per 24 hours by default.
        return RestorePointResult(True, "a restore point from the last 24 hours already exists")
    return RestorePointResult(True, "restore point created")


class WindowsRestorePoints:
    def create(self, description: str) -> RestorePointResult:
        try:
            result = run_script(create_script(description), timeout=600)
        except PowerShellError as error:
            return RestorePointResult(False, str(error))
        return interpret(result.exit_code, result.stdout, result.error_line)
