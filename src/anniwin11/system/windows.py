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

"""Which Windows this is."""

import platform
import sys
from dataclasses import dataclass

#: First build number of Windows 11 (21H2).
WINDOWS_11_FIRST_BUILD = 22000


@dataclass(frozen=True)
class WindowsInfo:
    build: int
    edition: str

    @property
    def is_windows_11(self) -> bool:
        return self.build >= WINDOWS_11_FIRST_BUILD

    @property
    def label(self) -> str:
        name = "Windows 11" if self.is_windows_11 else "Windows (not 11)"
        edition = f" {self.edition}" if self.edition else ""
        return f"{name}{edition} · build {self.build}"


def detect() -> WindowsInfo | None:
    """The running Windows version, or ``None`` on any other system."""
    if sys.platform != "win32":
        return None
    version = sys.getwindowsversion()
    return WindowsInfo(build=version.build, edition=platform.win32_edition() or "")


def is_admin() -> bool:
    """True when this process runs elevated (as administrator)."""
    if sys.platform != "win32":
        return False
    import ctypes

    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:  # pragma: no cover - shell32 always exists on Windows
        return False
