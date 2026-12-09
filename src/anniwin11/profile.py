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

"""Profiles: one human-editable TOML file describing how a PC should look.

```toml
[profile]
name = "Desktop"

[apps]
install = [
  "Git.Git",
  { id = "9WZDNCRFJ3PT", source = "msstore" },
]
ignore = ["Microsoft.Teams*"]   # never report these as extra
```

Errors name the file and the exact key, so a typo is quick to find.
"""

import tomllib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from anni.paths import app_paths

from . import APP_NAME, __version__

#: Package sources AnniWin11 can install from.
SOURCES = ("winget", "msstore")
DEFAULT_SOURCE = "winget"

#: Sections a later release will understand, and which release that is.
FUTURE_SECTIONS = {"settings": "0.3.0", "debloat": "0.3.0", "backup": "0.5.0"}

PROFILE_FILE = "profile.toml"


class ProfileError(ValueError):
    """A profile is missing, malformed or contains an invalid value."""


_Fail = Callable[[str], ProfileError]


@dataclass(frozen=True)
class AppSpec:
    id: str
    source: str = DEFAULT_SOURCE

    @property
    def key(self) -> str:
        """Package ids are case-insensitive."""
        return self.id.casefold()


@dataclass(frozen=True)
class AppsSection:
    install: tuple[AppSpec, ...] = ()
    ignore: tuple[str, ...] = ()
    """Glob patterns of installed apps that are never reported as extra."""


@dataclass(frozen=True)
class Profile:
    name: str = ""
    apps: AppsSection = field(default_factory=AppsSection)
    source: str = ""
    """Where the profile was loaded from, for messages."""


def default_profile_path() -> Path:
    return app_paths(APP_NAME).config / PROFILE_FILE


# ── reading ─────────────────────────────────────────────────────────────


def load_profile(path: Path) -> Profile:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ProfileError(
            f"{path}: no profile here. Create one with 'AnniWin11 capture'."
        ) from error
    except OSError as error:
        raise ProfileError(f"{path}: cannot read ({error.strerror})") from error
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ProfileError(f"{path}: {error}") from error
    return parse_profile(data, source=str(path))


def parse_profile(data: Mapping[str, object], source: str = "") -> Profile:
    where = f"{source}: " if source else ""

    def fail(message: str) -> ProfileError:
        return ProfileError(f"{where}{message}")

    for section in data:
        if section in ("profile", "apps"):
            continue
        if section in FUTURE_SECTIONS:
            raise fail(
                f"[{section}] is not supported yet (planned for {FUTURE_SECTIONS[section]}); "
                "remove it for now"
            )
        raise fail(f"unknown section [{section}]; valid sections: [profile], [apps]")

    meta = _table(data, "profile", fail)
    _only_keys(meta, "profile", ("name",), fail)
    name = meta.get("name", "")
    if not isinstance(name, str):
        raise fail("[profile] name must be text")

    apps = _table(data, "apps", fail)
    _only_keys(apps, "apps", ("install", "ignore"), fail)
    install = _parse_install(apps.get("install", []), fail)
    ignore = _string_list(apps.get("ignore", []), "[apps] ignore", fail)

    return Profile(name=name, apps=AppsSection(install=install, ignore=ignore), source=source)


def _table(data: Mapping[str, object], name: str, fail: _Fail) -> Mapping[str, object]:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise fail(f"[{name}] must be a table")
    return value


def _only_keys(table: Mapping[str, object], name: str, allowed: Iterable[str], fail: _Fail) -> None:
    allowed = tuple(allowed)
    for key in table:
        if key not in allowed:
            raise fail(f"[{name}] has unknown key '{key}'; valid keys: {', '.join(allowed)}")


def _string_list(value: object, where: str, fail: _Fail) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise fail(f"{where} must be a list of text values")
    return tuple(value)


def _parse_install(value: object, fail: _Fail) -> tuple[AppSpec, ...]:
    if not isinstance(value, list):
        raise fail("[apps] install must be a list")

    specs: list[AppSpec] = []
    seen: dict[str, int] = {}
    for position, entry in enumerate(value, start=1):
        where = f"[apps] install entry {position}"
        if isinstance(entry, str):
            spec = AppSpec(id=entry)
        elif isinstance(entry, dict):
            unknown = set(entry) - {"id", "source"}
            if unknown:
                raise fail(
                    f"{where} has unknown key '{sorted(unknown)[0]}'; valid keys: id, source"
                )
            app_id = entry.get("id")
            app_source = entry.get("source", DEFAULT_SOURCE)
            if not isinstance(app_id, str) or not isinstance(app_source, str):
                raise fail(f"{where}: id and source must be text")
            spec = AppSpec(id=app_id, source=app_source)
        else:
            raise fail(f"{where} must be an id or {{ id = ..., source = ... }}")

        if not spec.id.strip() or spec.id != spec.id.strip():
            raise fail(f"{where}: id {spec.id!r} is empty or has surrounding spaces")
        if spec.source not in SOURCES:
            raise fail(f"{where} ({spec.id}): source must be one of {', '.join(SOURCES)}")
        if spec.key in seen:
            raise fail(f"{where}: {spec.id} is already listed as entry {seen[spec.key]}")
        seen[spec.key] = position
        specs.append(spec)
    return tuple(specs)


# ── writing ─────────────────────────────────────────────────────────────


def render_profile(profile: Profile, *, today: date | None = None) -> str:
    """The profile as commented TOML, ready to save and edit by hand."""
    stamp = (today or date.today()).isoformat()
    lines = [
        f"# AnniWin11 profile, written by AnniWin11 {__version__} on {stamp}.",
        "# Edit freely: this file is yours. Reference: docs/profile.md",
        "",
        "[profile]",
        f"name = {_toml_string(profile.name)}",
        "",
        "[apps]",
        '# Installed with winget. Use { id = "...", source = "msstore" } for Store apps.',
        "install = [",
    ]
    for spec in profile.apps.install:
        if spec.source == DEFAULT_SOURCE:
            lines.append(f"  {_toml_string(spec.id)},")
        else:
            lines.append(
                f"  {{ id = {_toml_string(spec.id)}, source = {_toml_string(spec.source)} }},"
            )
    lines.append("]")
    lines += [
        "",
        "# Installed apps matching these patterns are never reported as extra.",
        "ignore = [" + ", ".join(_toml_string(p) for p in profile.apps.ignore) + "]",
        "",
    ]
    return "\n".join(lines)


def _toml_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
