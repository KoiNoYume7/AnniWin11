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

"""Installed packages and installs, through winget.

What is installed comes from ``winget export`` (structured JSON), never
from parsing the table ``winget list`` prints for humans.
"""

import json
import logging
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

# winget result codes (HRESULTs, as signed 32-bit exit codes).
NO_APPLICABLE_UPGRADE = -1978335189  # 0x8A15002B: installed, nothing newer
PACKAGE_ALREADY_INSTALLED = -1978335135  # 0x8A150061
NO_PACKAGE_FOUND = -1978335212  # 0x8A150014
REBOOT_REQUIRED_TO_FINISH = -1978334967  # 0x8A150109
REBOOT_REQUIRED_TO_INSTALL = -1978334966  # 0x8A15010A
INSTALLER_HASH_MISMATCH = -1978335215  # 0x8A150011
ALREADY_INSTALLED = frozenset({NO_APPLICABLE_UPGRADE, PACKAGE_ALREADY_INSTALLED})
REBOOT = frozenset({REBOOT_REQUIRED_TO_FINISH, REBOOT_REQUIRED_TO_INSTALL, 3010})

_MESSAGES = {
    0: "installed",
    NO_APPLICABLE_UPGRADE: "already installed",
    PACKAGE_ALREADY_INSTALLED: "already installed",
    NO_PACKAGE_FOUND: "no package with this id in the source",
    REBOOT_REQUIRED_TO_FINISH: "installed, restart Windows to finish",
    REBOOT_REQUIRED_TO_INSTALL: "restart Windows, then apply again",
    INSTALLER_HASH_MISMATCH: "installer hash does not match the manifest",
    3010: "installed, restart Windows to finish",
}


class WingetError(RuntimeError):
    """winget is missing or could not produce a usable answer."""


@dataclass(frozen=True)
class InstalledPackage:
    id: str
    source: str
    version: str = ""

    @property
    def key(self) -> str:
        return self.id.casefold()


@dataclass(frozen=True)
class InstallResult:
    exit_code: int
    output: str = ""

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0 or self.exit_code in ALREADY_INSTALLED or self.reboot_required

    @property
    def reboot_required(self) -> bool:
        return self.exit_code in REBOOT and self.exit_code != REBOOT_REQUIRED_TO_INSTALL

    @property
    def message(self) -> str:
        known = _MESSAGES.get(self.exit_code)
        if known:
            return known
        return f"winget failed with code 0x{self.exit_code & 0xFFFFFFFF:08X}"


class PackageManager(Protocol):
    """What the apps area needs from a package manager. Tests use a fake."""

    def installed(self) -> list[InstalledPackage]: ...

    def install(self, package_id: str, source: str) -> InstallResult: ...


def parse_export(text: str) -> list[InstalledPackage]:
    """Packages from a ``winget export`` JSON document."""
    try:
        document = json.loads(text)
    except ValueError as error:
        raise WingetError(f"winget export produced invalid JSON: {error}") from error

    packages: list[InstalledPackage] = []
    for source in document.get("Sources", []):
        name = str(source.get("SourceDetails", {}).get("Name", ""))
        for package in source.get("Packages", []):
            package_id = package.get("PackageIdentifier")
            if isinstance(package_id, str) and package_id:
                packages.append(
                    InstalledPackage(
                        id=package_id, source=name, version=str(package.get("Version", ""))
                    )
                )
    return packages


def install_command(executable: str, package_id: str, source: str) -> list[str]:
    return [
        executable,
        "install",
        "--id",
        package_id,
        "--exact",
        "--source",
        source,
        "--silent",
        "--accept-package-agreements",
        "--accept-source-agreements",
        "--disable-interactivity",
    ]


class Winget:
    """The real package manager."""

    def __init__(self, executable: str | None = None) -> None:
        found = executable or shutil.which("winget")
        if not found:
            raise WingetError(
                "winget was not found. Install 'App Installer' from the Microsoft Store."
            )
        self.executable = found

    def _run(self, arguments: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        log.debug("run: %s", " ".join(arguments))
        try:
            return subprocess.run(
                arguments,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise WingetError(f"winget did not finish within {timeout:.0f} s") from error
        except OSError as error:
            raise WingetError(f"could not start winget: {error}") from error

    def installed(self) -> list[InstalledPackage]:
        with tempfile.TemporaryDirectory(prefix="anniwin11-") as directory:
            target = Path(directory) / "export.json"
            result = self._run(
                [
                    self.executable,
                    "export",
                    "--output",
                    str(target),
                    "--include-versions",
                    "--accept-source-agreements",
                    "--disable-interactivity",
                ],
                timeout=300,
            )
            log.debug("winget export exit %s:\n%s", result.returncode, result.stdout)
            if not target.exists():
                raise WingetError(
                    f"winget export failed (code {result.returncode}): "
                    f"{_last_line(result.stdout + result.stderr)}"
                )
            return parse_export(target.read_text(encoding="utf-8"))

    def install(self, package_id: str, source: str) -> InstallResult:
        result = self._run(install_command(self.executable, package_id, source), timeout=3600)
        output = result.stdout + result.stderr
        log.info("winget install %s (%s) exit %s", package_id, source, result.returncode)
        log.debug("winget output:\n%s", output)
        return InstallResult(exit_code=_signed(result.returncode), output=output)


def _signed(code: int) -> int:
    """Exit codes may arrive unsigned; winget's constants are signed."""
    return code - (1 << 32) if code >= 1 << 31 else code


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else "no output"
