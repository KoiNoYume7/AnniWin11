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

"""The views behind the navigation list.

In 0.1.0 only the Overview has content; the others say what they will do
and which release brings them, so the interface already shows its shape.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from anni.paths import app_paths, shared_paths
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Static

from .. import APP_NAME
from ..profile import ProfileError, default_profile_path, load_profile

if TYPE_CHECKING:
    from .app import AnniWin11App


@dataclass(frozen=True)
class View:
    id: str
    title: str
    key: str
    summary: str
    release: str | None = None


VIEWS: tuple[View, ...] = (
    View("overview", "Overview", "1", "Health of this PC against your profile, per area."),
    View(
        "differences",
        "Differences",
        "2",
        "Every app, setting and tweak that is missing or has drifted from the profile.",
        "0.4.0",
    ),
    View(
        "plan",
        "Plan",
        "3",
        "The exact changes an apply would make, with risk and reboot flags. "
        "Switch single actions off before applying.",
        "0.4.0",
    ),
    View(
        "apply",
        "Apply",
        "4",
        "Live progress for every action, each one verified against the machine.",
        "0.4.0",
    ),
    View(
        "backup",
        "Backup",
        "5",
        "Back up app configs and folders to a local or external drive, "
        "verify them and restore them.",
        "0.5.0",
    ),
    View("logs", "Logs", "6", "What AnniWin11 did, step by step.", "0.4.0"),
)


class Card(Vertical):
    """A titled panel."""

    def __init__(self, title: str, body: str, *, classes: str = "") -> None:
        super().__init__(classes=f"card {classes}".strip())
        self._title = title
        self._body = body

    def compose(self) -> ComposeResult:
        yield Static(self._title, classes="card-title")
        yield Static(self._body, classes="card-body", markup=False)


def build_view(view: View, app: "AnniWin11App") -> Widget:
    if view.id == "overview":
        cards: list[Widget] = list(overview_cards(app))
    else:
        cards = [Card(f"Coming in {view.release}", view.summary, classes="coming-soon")]
    return VerticalScroll(
        Static(view.title, classes="view-title"),
        *cards,
        id=view.id,
        classes="view",
    )


def profile_summary() -> str:
    """What the default profile contains. Reads the file only, never winget."""
    path = default_profile_path()
    if not path.exists():
        return (
            f"No profile yet at {path}\n"
            "Run 'AnniWin11 capture' to write one from this PC, then "
            "'AnniWin11 status' to compare."
        )
    try:
        profile = load_profile(path)
    except ProfileError as error:
        return f"The profile has a problem:\n{error}"
    name = profile.name or "(unnamed)"
    counts = (
        f"{len(profile.apps.install)} apps, {len(profile.settings.enable)} settings, "
        f"{len(profile.debloat.remove)} preinstalled apps kept removed"
    )
    return (
        f"{name}: {counts}\n{path}\n"
        "Compare with 'AnniWin11 status'; this view shows it live from 0.4.0."
    )


def overview_cards(app: "AnniWin11App") -> list[Card]:
    windows = app.windows
    if windows is None:
        machine = "Not running on Windows. AnniWin11 can only inspect a Windows 11 PC."
    elif not windows.is_windows_11:
        machine = f"{windows.label}\nAnniWin11 is built for Windows 11 only."
    else:
        machine = windows.label

    paths = app_paths(APP_NAME)
    return [
        Card(
            "Profile",
            "No profile loaded yet.\n"
            "From 0.2.0, 'AnniWin11 capture' writes one from this PC and this "
            "view shows how the PC compares to it.",
        ),
        Card("This PC", machine),
        Card(
            "Look and feel",
            "F2 next palette   F3 reload palette files   F4 show palette colours\n"
            f"Your own palettes: {shared_paths().palettes}\\*.toml",
        ),
        Card("Files", f"Logs: {paths.logs}"),
    ]
