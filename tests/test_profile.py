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

from datetime import date
from pathlib import Path

import pytest

from anniwin11.profile import (
    AppSpec,
    AppsSection,
    Profile,
    ProfileError,
    load_profile,
    parse_profile,
    render_profile,
)


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "profile.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_full_profile(tmp_path: Path) -> None:
    profile = load_profile(
        write(
            tmp_path,
            """
[profile]
name = "Desk"

[apps]
install = ["Git.Git", { id = "9WZDNCRFJ3PT", source = "msstore" }]
ignore = ["Microsoft.Teams*"]
""",
        )
    )
    assert profile.name == "Desk"
    assert profile.apps.install == (AppSpec("Git.Git"), AppSpec("9WZDNCRFJ3PT", "msstore"))
    assert profile.apps.ignore == ("Microsoft.Teams*",)
    assert profile.source.endswith("profile.toml")


def test_empty_profile_is_valid() -> None:
    assert parse_profile({}) == Profile()


def test_missing_file_suggests_capture(tmp_path: Path) -> None:
    with pytest.raises(ProfileError, match="AnniWin11 capture"):
        load_profile(tmp_path / "nope.toml")


def test_toml_syntax_error_names_file(tmp_path: Path) -> None:
    with pytest.raises(ProfileError, match=r"profile\.toml"):
        load_profile(write(tmp_path, "[apps\n"))


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"aps": {}}, r"unknown section \[aps\]"),
        ({"settings": {}}, r"planned for 0\.3\.0"),
        ({"apps": {"instal": []}}, "unknown key 'instal'"),
        ({"apps": {"install": "Git.Git"}}, "must be a list"),
        ({"apps": {"install": [5]}}, "entry 1 must be an id"),
        ({"apps": {"install": [{"id": "X", "source": "choco"}]}}, "source must be one of"),
        ({"apps": {"install": [{"id": "X", "src": "winget"}]}}, "unknown key 'src'"),
        ({"apps": {"install": ["Git.Git", "git.git"]}}, "already listed as entry 1"),
        ({"apps": {"install": [" Git.Git"]}}, "surrounding spaces"),
        ({"apps": {"ignore": [1]}}, "list of text"),
        ({"profile": {"name": 3}}, "name must be text"),
    ],
)
def test_validation_errors(data: dict[str, object], message: str) -> None:
    with pytest.raises(ProfileError, match=message):
        parse_profile(data)


def test_render_round_trips(tmp_path: Path) -> None:
    profile = Profile(
        name='Anni\'s "Desk"',
        apps=AppsSection(
            install=(AppSpec("Git.Git"), AppSpec("9WZDNCRFJ3PT", "msstore")),
            ignore=("Foo.*",),
        ),
    )
    text = render_profile(profile, today=date(2026, 12, 10))
    assert "2026-12-10" in text
    loaded = load_profile(write(tmp_path, text))
    assert loaded.name == profile.name
    assert loaded.apps == profile.apps
