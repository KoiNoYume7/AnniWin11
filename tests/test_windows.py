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

import sys

import pytest

from anniwin11.system.windows import WindowsInfo, detect


def test_windows_11_starts_at_build_22000() -> None:
    assert WindowsInfo(build=22000, edition="").is_windows_11
    assert not WindowsInfo(build=19045, edition="").is_windows_11


def test_label() -> None:
    assert WindowsInfo(build=26100, edition="Professional").label == (
        "Windows 11 Professional · build 26100"
    )
    assert WindowsInfo(build=19045, edition="").label == "Windows (not 11) · build 19045"


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_detect_on_windows() -> None:
    info = detect()
    assert info is not None
    assert info.build > 0


def test_detect_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert detect() is None
