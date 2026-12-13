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

"""The real system adapters, read-only, on the machine running the tests."""

import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


def test_registry_reads_current_build() -> None:
    from anniwin11.system.registry import WindowsRegistry

    value = WindowsRegistry().read(
        r"HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuild"
    )
    assert value is not None and value.type == "string" and str(value.data).isdigit()


def test_registry_missing_value_is_none() -> None:
    from anniwin11.system.registry import WindowsRegistry

    assert WindowsRegistry().read(r"HKCU\Software\AnniWin11-does-not-exist", "x") is None


def test_is_admin_returns_a_bool() -> None:
    from anniwin11.system.windows import is_admin

    assert isinstance(is_admin(), bool)
