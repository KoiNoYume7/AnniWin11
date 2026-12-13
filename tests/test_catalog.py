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

"""The shipped catalogs are data; these tests are their schema check."""

import pytest

from anniwin11.catalog import (
    PACKAGE_NAME,
    conflicts,
    debloat_catalog,
    settings_catalog,
)
from anniwin11.models import Restart, Risk


def test_catalogs_load() -> None:
    assert len(settings_catalog()) >= 15
    assert len(debloat_catalog()) >= 15


def test_every_setting_is_documented_and_well_formed() -> None:
    for setting in settings_catalog().values():
        assert setting.title[0].isupper(), setting.id
        assert setting.description.endswith("."), setting.id
        for value in setting.values:
            assert value.hive in ("HKCU", "HKLM"), setting.id
            assert "\\\\" not in value.key, setting.id  # single backslashes only
            if value.default is not None:
                assert value.default != value.data, f"{setting.id}: data equals default"


def test_machine_settings_need_admin() -> None:
    catalog = settings_catalog()
    assert catalog["system.long-paths"].needs_admin
    assert not catalog["theme.dark-mode"].needs_admin


def test_only_documented_conflicts() -> None:
    """Settings sharing a value must be alternatives, never accidents."""
    ids = list(settings_catalog())
    assert conflicts(ids) == [("taskbar.hide-search", "taskbar.search-icon-only")]


def test_debloat_entries_are_safe_names() -> None:
    for app in debloat_catalog().values():
        assert PACKAGE_NAME.match(app.package)
        assert app.description.endswith("."), app.package


@pytest.mark.parametrize("risk", list(Risk))
def test_every_risk_level_is_used(risk: Risk) -> None:
    used = {s.risk for s in settings_catalog().values()} | {
        a.risk for a in debloat_catalog().values()
    }
    assert risk in used


def test_restart_levels_are_ordered() -> None:
    assert [r.rank for r in Restart] == [0, 1, 2, 3]
