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

"""In-memory stand-ins for the system layer."""

from dataclasses import dataclass, field
from pathlib import Path

from anniwin11.system.appx import AppxPackage, RemoveResult
from anniwin11.system.registry import RegistryData, RegistryError, RegValue
from anniwin11.system.restore_point import RestorePointResult
from anniwin11.system.winget import InstalledPackage, InstallResult


@dataclass
class FakeWinget:
    """A package manager whose installs change its own installed list.

    ``outcomes`` maps a package id to the exit code its install returns.
    ``lies`` lists ids whose install reports success but installs nothing.
    """

    packages: list[InstalledPackage] = field(default_factory=list)
    outcomes: dict[str, int] = field(default_factory=dict)
    lies: set[str] = field(default_factory=set)
    installs: list[tuple[str, str]] = field(default_factory=list)

    @classmethod
    def with_ids(cls, *ids: str, source: str = "winget") -> "FakeWinget":
        return cls(packages=[InstalledPackage(i, source, "1.0") for i in ids])

    def installed(self) -> list[InstalledPackage]:
        return list(self.packages)

    def install(self, package_id: str, source: str) -> InstallResult:
        self.installs.append((package_id, source))
        code = self.outcomes.get(package_id, 0)
        result = InstallResult(exit_code=code)
        if result.succeeded and package_id not in self.lies:
            self.packages.append(InstalledPackage(package_id, source, "1.0"))
        return result


@dataclass
class FakeRegistry:
    """An in-memory registry; keys and names are case-insensitive."""

    values: dict[tuple[str, str], RegValue] = field(default_factory=dict)
    denied_hives: set[str] = field(default_factory=set)
    writes: list[tuple[str, str, RegistryData]] = field(default_factory=list)

    def set(self, key: str, name: str, value_type: str, data: RegistryData) -> None:
        self.values[(key.casefold(), name.casefold())] = RegValue(value_type, data)

    def read(self, key: str, name: str) -> RegValue | None:
        return self.values.get((key.casefold(), name.casefold()))

    def write(self, key: str, name: str, value_type: str, data: RegistryData) -> None:
        if key.split("\\", 1)[0] in self.denied_hives:
            raise RegistryError(f"access denied to {key} (needs administrator rights)")
        self.writes.append((key, name, data))
        self.set(key, name, value_type, data)


@dataclass
class FakeAppx:
    names: set[str] = field(default_factory=set)
    failing: set[str] = field(default_factory=set)
    removed: list[str] = field(default_factory=list)
    queries: int = 0

    def installed(self) -> list[AppxPackage]:
        self.queries += 1
        return [AppxPackage(name) for name in sorted(self.names)]

    def remove(self, name: str) -> RemoveResult:
        if name in self.failing:
            return RemoveResult(False, "Deployment failed with HRESULT: 0x80073CFA")
        self.removed.append(name)
        self.names.discard(name)
        return RemoveResult(True, "removed")


@dataclass
class FakeRestorePoints:
    ok: bool = True
    message: str = "restore point created"
    created: list[str] = field(default_factory=list)

    def create(self, description: str) -> RestorePointResult:
        self.created.append(description)
        return RestorePointResult(self.ok, self.message)


@dataclass
class FakeDrives:
    """Drive roots are ordinary folders; each has a volume serial."""

    serials: dict[Path, int] = field(default_factory=dict)

    def roots(self) -> list[Path]:
        return list(self.serials)

    def split(self, path: Path) -> tuple[Path, Path]:
        for root in sorted(self.serials, key=lambda r: len(str(r)), reverse=True):
            try:
                return root, path.relative_to(root)
            except ValueError:
                continue
        anchor = Path(path.anchor)
        return anchor, path.relative_to(anchor)

    def serial(self, root: Path) -> int | None:
        return self.serials.get(root)
