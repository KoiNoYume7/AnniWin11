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

"""Mounted drives: which exist, and the serial number of each volume."""

import sys
from pathlib import Path
from typing import Protocol


class Drives(Protocol):
    def roots(self) -> list[Path]:
        """Root folders of every ready volume, like ``C:\\``."""
        ...

    def split(self, path: Path) -> tuple[Path, Path]:
        """``path`` as (volume root, path relative to that root)."""
        ...

    def serial(self, root: Path) -> int | None:
        """The volume serial number, or None if it cannot be read."""
        ...


_DRIVE_UNKNOWN = 0
_DRIVE_NO_ROOT_DIR = 1
_SEM_FAILCRITICALERRORS = 0x0001
_SEM_NOOPENFILEERRORBOX = 0x8000


class WindowsDrives:
    """Drive letters via the Win32 API.

    Empty card readers and disconnected drives are skipped without the
    "insert a disk" dialog Windows would otherwise show.
    """

    def roots(self) -> list[Path]:
        if sys.platform != "win32":  # pragma: no cover - Windows only
            return []
        import ctypes

        kernel32 = ctypes.windll.kernel32
        mask = kernel32.GetLogicalDrives()
        found = []
        for index in range(26):
            if not mask & (1 << index):
                continue
            root = f"{chr(ord('A') + index)}:\\"
            if kernel32.GetDriveTypeW(root) in (_DRIVE_UNKNOWN, _DRIVE_NO_ROOT_DIR):
                continue
            if self.serial(Path(root)) is not None:  # not ready: no media
                found.append(Path(root))
        return found

    def split(self, path: Path) -> tuple[Path, Path]:
        root = Path(path.anchor)
        return root, path.relative_to(root)

    def serial(self, root: Path) -> int | None:
        if sys.platform != "win32":  # pragma: no cover - Windows only
            return None
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        old_mode = wintypes.DWORD()
        kernel32.SetThreadErrorMode(
            _SEM_FAILCRITICALERRORS | _SEM_NOOPENFILEERRORBOX, ctypes.byref(old_mode)
        )
        try:
            serial = wintypes.DWORD()
            name = str(root)
            if not name.endswith("\\"):
                name += "\\"
            ok = kernel32.GetVolumeInformationW(
                name, None, 0, ctypes.byref(serial), None, None, None, 0
            )
            return int(serial.value) if ok else None
        finally:
            kernel32.SetThreadErrorMode(old_mode.value, None)
