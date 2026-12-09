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

"""The AnniWin11 terminal interface.

A top bar, a navigation list on the left and one view at a time on the
right. Colours come only from the active Anni palette (see ``anni.tui``),
so ``F2`` restyles the whole interface.
"""

from typing import Any, ClassVar

from anni.tui import AnniApp
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.theme import Theme
from textual.widgets import ContentSwitcher, Footer, OptionList, Static
from textual.widgets.option_list import Option

from .. import APP_NAME, __version__
from ..system.windows import WindowsInfo, detect
from .views import VIEWS, build_view


class AnniWin11App(AnniApp):
    TITLE = APP_NAME
    SUB_TITLE = f"v{__version__}"
    CSS_PATH = "anniwin11.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [
        *AnniApp.BINDINGS,
        *(Binding(view.key, f"show_view('{view.id}')", view.title, show=False) for view in VIEWS),
    ]

    def __init__(self, *, windows: WindowsInfo | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.windows = windows if windows is not None else detect()

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(f"[b]{APP_NAME}[/b] [dim]v{__version__}[/dim]", id="brand")
            yield Static(self._machine_label(), id="machine")
            yield Static(id="palette-name")
        with Horizontal(id="body"):
            yield OptionList(
                *(Option(f" {view.key}  {view.title}", id=view.id) for view in VIEWS),
                id="nav",
            )
            with ContentSwitcher(initial=VIEWS[0].id, id="views"):
                for view in VIEWS:
                    yield build_view(view, self)
        yield Footer()

    def on_mount(self) -> None:
        super().on_mount()
        self.theme_changed_signal.subscribe(self, self._show_palette_name)
        self._show_palette_name(self.current_theme)
        nav = self.query_one("#nav", OptionList)
        nav.highlighted = 0
        nav.focus()

    # ── navigation ──────────────────────────────────────────────────────

    @property
    def current_view(self) -> str | None:
        return self.query_one("#views", ContentSwitcher).current

    def action_show_view(self, view_id: str) -> None:
        self.query_one("#views", ContentSwitcher).current = view_id
        nav = self.query_one("#nav", OptionList)
        index = nav.get_option_index(view_id)
        if nav.highlighted != index:
            nav.highlighted = index

    @on(OptionList.OptionHighlighted, "#nav")
    def _nav_moved(self, event: OptionList.OptionHighlighted) -> None:
        if event.option.id is not None:
            self.query_one("#views", ContentSwitcher).current = event.option.id

    # ── top bar ─────────────────────────────────────────────────────────

    def _machine_label(self) -> str:
        if self.windows is None:
            return "[$warning]Not running on Windows[/]"
        if not self.windows.is_windows_11:
            return f"[$warning]{self.windows.label}[/]"
        return self.windows.label

    def _show_palette_name(self, theme: Theme) -> None:
        palette = self.palettes.get(theme.name)
        title = palette.title if palette else theme.name
        self.query_one("#palette-name", Static).update(f"◐ {title}")


def main() -> None:
    AnniWin11App().run()
