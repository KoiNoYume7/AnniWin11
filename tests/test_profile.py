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
    BackupSection,
    DebloatSection,
    Profile,
    ProfileError,
    SettingsSection,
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
        ({"backup": {}}, "backup init FOLDER"),
        ({"backup": {"destination": "E:\\B"}}, "32-character id"),
        ({"backup": {"destination": "relative", "id": "a" * 32}}, "full path"),
        ({"backup": {"destination": "E:\\B", "id": "a" * 32, "format": "rar"}}, "format"),
        ({"backup": {"destination": "E:\\B", "id": "a" * 32, "keep": 0}}, "keep"),
        ({"backup": {"destination": "E:\\B", "id": "a" * 32, "keep": True}}, "keep"),
        (
            {"backup": {"destination": "E:\\B", "id": "a" * 32, "include": ["ssh.keys"]}},
            "include_secrets",
        ),
        (
            {"backup": {"destination": "E:\\B", "id": "a" * 32, "include_secrets": ["git.config"]}},
            "holds no secrets",
        ),
        (
            {"backup": {"destination": "E:\\B", "id": "a" * 32, "include": ["git.cnfig"]}},
            "did you mean 'git.config'",
        ),
        (
            {"backup": {"destination": "E:\\B", "id": "a" * 32, "paths": ["notes"]}},
            "full path",
        ),
        (
            {"backup": {"destination": "E:\\B", "id": "a" * 32, "paths": ["C:\\x", "c:\\X"]}},
            "listed twice",
        ),
        ({"setings": {}}, "did you mean 'settings'"),
        ({"settings": {"enable": ["explorer.show-file-extension"]}}, "did you mean"),
        ({"settings": {"enable": ["no.such-thing"]}}, "unknown entry 'no.such-thing'"),
        ({"settings": {"enabled": []}}, "unknown key 'enabled'"),
        (
            {"settings": {"enable": ["taskbar.hide-search", "taskbar.search-icon-only"]}},
            "change the same value",
        ),
        ({"settings": {"enable": ["theme.dark-mode", "theme.dark-mode"]}}, "listed twice"),
        ({"debloat": {"remove": ["Microsoft.BingNewz"]}}, "did you mean 'Microsoft.BingNews'"),
        ({"debloat": {"remove": "Microsoft.BingNews"}}, "list of text"),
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


def test_settings_and_debloat_sections() -> None:
    profile = parse_profile(
        {
            "settings": {"enable": ["theme.dark-mode", "taskbar.align-left"]},
            "debloat": {"remove": ["microsoft.bingnews"]},
        }
    )
    assert profile.settings.enable == ("theme.dark-mode", "taskbar.align-left")
    assert profile.debloat.remove == ("Microsoft.BingNews",)  # catalog spelling


def test_render_round_trips_all_sections(tmp_path: Path) -> None:
    profile = Profile(
        name="Desk",
        apps=AppsSection(install=(AppSpec("Git.Git"),)),
        settings=SettingsSection(enable=("theme.dark-mode",)),
        debloat=DebloatSection(remove=("Microsoft.BingNews", "Clipchamp.Clipchamp")),
    )
    text = render_profile(profile)
    assert "# Dark mode" in text
    assert "# Microsoft News" in text
    loaded = load_profile(write(tmp_path, text))
    assert loaded.settings == profile.settings
    assert loaded.debloat == profile.debloat


def test_render_empty_sections(tmp_path: Path) -> None:
    text = render_profile(Profile())
    assert "enable = []" in text and "remove = []" in text
    assert load_profile(write(tmp_path, text)) == Profile(source=str(tmp_path / "profile.toml"))


def test_backup_section_round_trips(tmp_path: Path) -> None:
    profile = Profile(
        backup=BackupSection(
            destination="E:\\AnniBackup",
            id="0123456789abcdef0123456789abcdef",
            format="zip",
            keep=3,
            include=("git.config", "vscode.settings"),
            include_secrets=("ssh.keys",),
            paths=("%USERPROFILE%\\Documents\\Notes",),
        )
    )
    text = render_profile(profile)
    assert "# Git configuration" in text
    loaded = load_profile(write(tmp_path, text))
    assert loaded.backup == profile.backup


def test_profile_without_backup_explains_init() -> None:
    assert "backup init" in render_profile(Profile())
