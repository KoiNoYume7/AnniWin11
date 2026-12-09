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
