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

"""Reading and writing registry values (``winreg``)."""

import sys
from dataclasses import dataclass
from typing import Protocol

RegistryData = int | str


class RegistryError(RuntimeError):
    """A registry value could not be written."""


@dataclass(frozen=True)
class RegValue:
    type: str
    """dword, qword, string, expand_string, or 'other' for types the catalog never uses."""
    data: RegistryData | None


class Registry(Protocol):
    def read(self, key: str, name: str) -> RegValue | None:
        """The value, or None when the key or value does not exist."""
        ...

    def write(self, key: str, name: str, value_type: str, data: RegistryData) -> None:
        """Create the key if needed and set the value. Raises RegistryError."""
        ...


class WindowsRegistry:
    """The real registry, always the 64-bit view."""

    def __init__(self) -> None:
        if sys.platform != "win32":  # pragma: no cover - Windows only
            raise RegistryError("the registry exists only on Windows")

    @staticmethod
    def _split(key: str) -> tuple[int, str]:
        import winreg

        hive, _, path = key.partition("\\")
        roots = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}
        if hive not in roots or not path:
            raise RegistryError(f"unsupported registry key: {key}")
        return roots[hive], path

    def read(self, key: str, name: str) -> RegValue | None:
        import winreg

        root, path = self._split(key)
        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as handle:
                data, kind = winreg.QueryValueEx(handle, name)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise RegistryError(f"cannot read {key}\\{name}: {error.strerror}") from error
        types = {
            winreg.REG_DWORD: "dword",
            winreg.REG_QWORD: "qword",
            winreg.REG_SZ: "string",
            winreg.REG_EXPAND_SZ: "expand_string",
        }
        value_type = types.get(kind, "other")
        return RegValue(value_type, data if value_type != "other" else None)

    def write(self, key: str, name: str, value_type: str, data: RegistryData) -> None:
        import winreg

        kinds = {
            "dword": winreg.REG_DWORD,
            "qword": winreg.REG_QWORD,
            "string": winreg.REG_SZ,
            "expand_string": winreg.REG_EXPAND_SZ,
        }
        root, path = self._split(key)
        try:
            with winreg.CreateKeyEx(
                root, path, 0, winreg.KEY_WRITE | winreg.KEY_WOW64_64KEY
            ) as handle:
                winreg.SetValueEx(handle, name, 0, kinds[value_type], data)
        except PermissionError as error:
            raise RegistryError(f"access denied to {key} (needs administrator rights)") from error
        except OSError as error:
            raise RegistryError(f"cannot write {key}\\{name}: {error.strerror}") from error
