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

import pytest

from anniwin11.system.appx import AppxError, AppxPackage, parse_packages, remove_script
from anniwin11.system.powershell import ScriptResult
from anniwin11.system.restore_point import create_script, interpret


def test_parse_packages_list_and_single() -> None:
    assert parse_packages(
        '[{"Name":"A.B","NonRemovable":false},{"Name":"C","NonRemovable":true}]'
    ) == [
        AppxPackage("A.B"),
        AppxPackage("C", non_removable=True),
    ]
    assert parse_packages('{"Name":"Only.One","NonRemovable":false}') == [AppxPackage("Only.One")]
    assert parse_packages("") == []


def test_parse_packages_rejects_garbage() -> None:
    with pytest.raises(AppxError):
        parse_packages("Get-AppxPackage : not recognized")


def test_remove_script_refuses_injection() -> None:
    assert remove_script("Microsoft.BingNews") == (
        "Get-AppxPackage -Name 'Microsoft.BingNews' | Remove-AppxPackage"
    )
    with pytest.raises(ValueError):
        remove_script("x'; Remove-Item C:\\ -Recurse; '")


def test_restore_point_script_quotes_description() -> None:
    assert "-Description 'Anni''s point'" in create_script("Anni's point")


@pytest.mark.parametrize(
    ("code", "stdout", "error", "ok", "message"),
    [
        (0, "CREATED\n", "", True, "restore point created"),
        (0, "RECENT\n", "", True, "last 24 hours"),
        (1, "", "This command requires administrator privileges.", False, "administrator"),
        (1, "", "The service cannot be started", False, "service cannot be started"),
    ],
)
def test_restore_point_results(code: int, stdout: str, error: str, ok: bool, message: str) -> None:
    result = interpret(code, stdout, error)
    assert result.ok is ok
    assert message in result.message


def test_error_line_skips_powershell_noise() -> None:
    stderr = (
        "Remove-AppxPackage : Deployment failed with HRESULT: 0x80073CFA\n"
        "At line:1 char:40\n+ Get-AppxPackage ...\n    + CategoryInfo : ...\n"
    )
    assert ScriptResult(1, "", stderr).error_line.startswith("Remove-AppxPackage : Deployment")
