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

import json

import pytest

from anniwin11.system.winget import (
    NO_APPLICABLE_UPGRADE,
    NO_PACKAGE_FOUND,
    REBOOT_REQUIRED_TO_FINISH,
    REBOOT_REQUIRED_TO_INSTALL,
    InstalledPackage,
    InstallResult,
    WingetError,
    install_command,
    parse_export,
)

EXPORT = {
    "$schema": "https://aka.ms/winget-packages.schema.2.0.json",
    "Sources": [
        {
            "SourceDetails": {"Name": "winget", "Identifier": "Microsoft.Winget.Source"},
            "Packages": [
                {"PackageIdentifier": "Git.Git", "Version": "2.50.0"},
                {"PackageIdentifier": "7zip.7zip"},
            ],
        },
        {
            "SourceDetails": {"Name": "msstore"},
            "Packages": [{"PackageIdentifier": "9WZDNCRFJ3PT", "Version": "11.2"}],
        },
    ],
}


def test_parse_export() -> None:
    assert parse_export(json.dumps(EXPORT)) == [
        InstalledPackage("Git.Git", "winget", "2.50.0"),
        InstalledPackage("7zip.7zip", "winget", ""),
        InstalledPackage("9WZDNCRFJ3PT", "msstore", "11.2"),
    ]


def test_parse_export_rejects_garbage() -> None:
    with pytest.raises(WingetError, match="invalid JSON"):
        parse_export("Failed to export")


def test_parse_export_without_sources() -> None:
    assert parse_export("{}") == []


def test_install_command_is_silent_exact_and_non_interactive() -> None:
    command = install_command("winget", "Git.Git", "winget")
    assert command[:4] == ["winget", "install", "--id", "Git.Git"]
    for flag in ("--exact", "--silent", "--disable-interactivity", "--accept-package-agreements"):
        assert flag in command
    assert command[command.index("--source") + 1] == "winget"


@pytest.mark.parametrize(
    ("code", "succeeded", "reboot", "message"),
    [
        (0, True, False, "installed"),
        (NO_APPLICABLE_UPGRADE, True, False, "already installed"),
        (REBOOT_REQUIRED_TO_FINISH, True, True, "restart Windows to finish"),
        (REBOOT_REQUIRED_TO_INSTALL, False, False, "restart Windows, then apply"),
        (NO_PACKAGE_FOUND, False, False, "no package with this id"),
        (-1, False, False, "0xFFFFFFFF"),
    ],
)
def test_install_result(code: int, succeeded: bool, reboot: bool, message: str) -> None:
    result = InstallResult(code)
    assert result.succeeded is succeeded
    assert result.reboot_required is reboot
    assert message in result.message
