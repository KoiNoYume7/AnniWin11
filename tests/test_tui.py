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

from textual.widgets import ContentSwitcher, OptionList, Static

from anniwin11.system.windows import WindowsInfo
from anniwin11.tui.app import AnniWin11App
from anniwin11.tui.views import VIEWS

WIN11 = WindowsInfo(build=26100, edition="Professional")


async def test_opens_on_overview_with_machine_info() -> None:
    app = AnniWin11App(windows=WIN11)
    async with app.run_test():
        assert app.current_view == "overview"
        machine = str(app.query_one("#machine", Static).render())
        assert "Windows 11 Professional" in machine


async def test_number_keys_switch_views() -> None:
    app = AnniWin11App(windows=WIN11)
    async with app.run_test() as pilot:
        for view in VIEWS:
            await pilot.press(view.key)
            await pilot.pause()
            assert app.current_view == view.id
            assert app.query_one("#nav", OptionList).highlighted == VIEWS.index(view)


async def test_arrow_keys_in_nav_switch_views() -> None:
    app = AnniWin11App(windows=WIN11)
    async with app.run_test() as pilot:
        await pilot.press("down")
        await pilot.pause()
        assert app.current_view == VIEWS[1].id


async def test_every_view_exists() -> None:
    app = AnniWin11App(windows=WIN11)
    async with app.run_test():
        switcher = app.query_one("#views", ContentSwitcher)
        for view in VIEWS:
            assert switcher.query_one(f"#{view.id}")


async def test_palette_switch_updates_top_bar() -> None:
    app = AnniWin11App(windows=WIN11)
    async with app.run_test() as pilot:
        label = app.query_one("#palette-name", Static)
        before = str(label.render())
        await pilot.press("f2")
        await pilot.pause()
        assert str(label.render()) != before


async def test_warns_when_not_windows_11() -> None:
    app = AnniWin11App(windows=WindowsInfo(build=19045, edition=""))
    async with app.run_test():
        assert "not 11" in str(app.query_one("#machine", Static).render())
