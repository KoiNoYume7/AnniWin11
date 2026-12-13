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

"""Store-style apps (AppX packages) of the current user."""

import json
import logging
from dataclasses import dataclass
from typing import Protocol

from .powershell import PowerShellError, run_script

log = logging.getLogger(__name__)


class AppxError(RuntimeError):
    """The list of installed packages could not be read."""


@dataclass(frozen=True)
class AppxPackage:
    name: str
    non_removable: bool = False

    @property
    def key(self) -> str:
        return self.name.casefold()


@dataclass(frozen=True)
class RemoveResult:
    ok: bool
    message: str


class AppxManager(Protocol):
    def installed(self) -> list[AppxPackage]: ...

    def remove(self, name: str) -> RemoveResult: ...


_LIST = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
    "@(Get-AppxPackage | Select-Object Name, NonRemovable) | ConvertTo-Json -Compress"
)


def parse_packages(text: str) -> list[AppxPackage]:
    try:
        data = json.loads(text) if text.strip() else []
    except ValueError as error:
        raise AppxError(f"unexpected output from Get-AppxPackage: {error}") from error
    if isinstance(data, dict):  # PowerShell 5.1 unwraps a single-item array
        data = [data]
    return [
        AppxPackage(name=str(item["Name"]), non_removable=bool(item.get("NonRemovable")))
        for item in data
        if isinstance(item, dict) and item.get("Name")
    ]


def remove_script(name: str) -> str:
    """The removal command. ``name`` must already be validated (catalog only)."""
    if not name.replace(".", "").replace("-", "").isalnum():
        raise ValueError(f"refusing unsafe package name: {name!r}")
    return f"Get-AppxPackage -Name '{name}' | Remove-AppxPackage"


class WindowsAppx:
    def installed(self) -> list[AppxPackage]:
        try:
            result = run_script(_LIST, timeout=120)
        except PowerShellError as error:
            raise AppxError(str(error)) from error
        if not result.ok:
            raise AppxError(f"Get-AppxPackage failed: {result.error_line}")
        return parse_packages(result.stdout)

    def remove(self, name: str) -> RemoveResult:
        try:
            result = run_script(remove_script(name), timeout=600)
        except PowerShellError as error:
            return RemoveResult(False, str(error))
        log.info("Remove-AppxPackage %s exit %s", name, result.exit_code)
        if result.ok:
            return RemoveResult(True, "removed")
        return RemoveResult(False, result.error_line)
