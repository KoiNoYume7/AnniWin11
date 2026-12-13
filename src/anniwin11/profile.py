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

[settings]
enable = ["explorer.show-file-extensions", "theme.dark-mode"]

[debloat]
remove = ["Microsoft.BingNews"]
```

Settings and debloat entries must exist in the shipped catalogs
(``AnniWin11 catalog`` lists them).

Errors name the file and the exact key, so a typo is quick to find.
"""

import difflib
import os
import re
import tomllib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PureWindowsPath

from anni.paths import app_paths

from . import APP_NAME, __version__
from .catalog import (
    BackupDef,
    DebloatDef,
    SettingDef,
    backup_catalog,
    conflicts,
    debloat_catalog,
    settings_catalog,
)

#: Package sources AnniWin11 can install from.
SOURCES = ("winget", "msstore")
DEFAULT_SOURCE = "winget"

SECTIONS = ("profile", "apps", "settings", "debloat", "backup")

BACKUP_FORMATS = ("folder", "zip")
DEFAULT_KEEP = 5
MAX_KEEP = 100
#: Identifies a backup destination; written into its marker by 'backup init'.
BACKUP_ID = re.compile(r"^[0-9a-f]{32}$")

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
class SettingsSection:
    enable: tuple[str, ...] = ()
    """Catalog ids of the settings to apply."""


@dataclass(frozen=True)
class DebloatSection:
    remove: tuple[str, ...] = ()
    """Catalog package names of the apps to keep removed."""


@dataclass(frozen=True)
class BackupSection:
    destination: str
    """The folder 'AnniWin11 backup init' prepared, as written in the profile."""
    id: str
    """The id in that folder's marker; the folder only counts when it matches."""
    format: str = "folder"
    keep: int = DEFAULT_KEEP
    include: tuple[str, ...] = ()
    """Catalog ids of app configs."""
    include_secrets: tuple[str, ...] = ()
    """Catalog ids of entries holding keys or tokens, opted in one by one."""
    paths: tuple[str, ...] = ()
    """Your own files and folders."""


@dataclass(frozen=True)
class Profile:
    name: str = ""
    apps: AppsSection = field(default_factory=AppsSection)
    settings: SettingsSection = field(default_factory=SettingsSection)
    debloat: DebloatSection = field(default_factory=DebloatSection)
    backup: BackupSection | None = None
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
        if section in SECTIONS:
            continue
        valid = ", ".join(f"[{name}]" for name in SECTIONS)
        raise fail(f"unknown section [{section}]{_suggest(section, SECTIONS)}; valid: {valid}")

    meta = _table(data, "profile", fail)
    _only_keys(meta, "profile", ("name",), fail)
    name = meta.get("name", "")
    if not isinstance(name, str):
        raise fail("[profile] name must be text")

    apps = _table(data, "apps", fail)
    _only_keys(apps, "apps", ("install", "ignore"), fail)
    install = _parse_install(apps.get("install", []), fail)
    ignore = _string_list(apps.get("ignore", []), "[apps] ignore", fail)

    settings = _table(data, "settings", fail)
    _only_keys(settings, "settings", ("enable",), fail)
    enable = _catalog_ids(
        settings.get("enable", []), "[settings] enable", list(settings_catalog()), fail
    )
    clashes = conflicts(enable)
    if clashes:
        first, second = clashes[0]
        raise fail(f"[settings] {first} and {second} change the same value; keep one of them")

    debloat = _table(data, "debloat", fail)
    _only_keys(debloat, "debloat", ("remove",), fail)
    remove = _catalog_ids(
        debloat.get("remove", []), "[debloat] remove", list(debloat_catalog()), fail
    )

    backup = _parse_backup(data["backup"], fail) if "backup" in data else None

    return Profile(
        name=name,
        apps=AppsSection(install=install, ignore=ignore),
        settings=SettingsSection(enable=enable),
        debloat=DebloatSection(remove=remove),
        backup=backup,
        source=source,
    )


def _parse_backup(value: object, fail: _Fail) -> BackupSection:
    if not isinstance(value, dict):
        raise fail("[backup] must be a table")
    keys = ("destination", "id", "format", "keep", "include", "include_secrets", "paths")
    _only_keys(value, "backup", keys, fail)

    destination = value.get("destination")
    if not isinstance(destination, str) or not destination.strip():
        raise fail(
            "[backup] destination is missing. Run 'AnniWin11 backup init FOLDER' to prepare "
            "a backup folder; it prints the lines to add here"
        )
    if not PureWindowsPath(os.path.expandvars(destination)).is_absolute():
        raise fail(f"[backup] destination must be a full path, like E:\\Backups: {destination}")

    backup_id = value.get("id")
    if not isinstance(backup_id, str) or not BACKUP_ID.match(backup_id):
        raise fail(
            "[backup] id must be the 32-character id 'AnniWin11 backup init' printed; "
            "it makes sure backups only ever go to that folder"
        )

    backup_format = value.get("format", "folder")
    if backup_format not in BACKUP_FORMATS:
        raise fail(f"[backup] format must be one of {', '.join(BACKUP_FORMATS)}")

    keep = value.get("keep", DEFAULT_KEEP)
    if not isinstance(keep, int) or isinstance(keep, bool) or not 1 <= keep <= MAX_KEEP:
        raise fail(f"[backup] keep must be a whole number from 1 to {MAX_KEEP}")

    catalog = backup_catalog()
    plain = [entry_id for entry_id, entry in catalog.items() if not entry.secret]
    secret = [entry_id for entry_id, entry in catalog.items() if entry.secret]

    raw_include = _string_list(value.get("include", []), "[backup] include", fail)
    for entry in raw_include:
        if entry.casefold() in {item.casefold() for item in secret}:
            raise fail(
                f"[backup] include: '{entry}' holds keys or tokens and backups are not "
                "encrypted. To back it up anyway, list it under include_secrets"
            )
    include = _catalog_ids(list(raw_include), "[backup] include", plain, fail)

    raw_secrets = _string_list(value.get("include_secrets", []), "[backup] include_secrets", fail)
    for entry in raw_secrets:
        if entry.casefold() in {item.casefold() for item in plain}:
            raise fail(
                f"[backup] include_secrets: '{entry}' holds no secrets; list it under include"
            )
    include_secrets = _catalog_ids(list(raw_secrets), "[backup] include_secrets", secret, fail)

    paths = _string_list(value.get("paths", []), "[backup] paths", fail)
    seen: set[str] = set()
    for path in paths:
        if not PureWindowsPath(os.path.expandvars(path)).is_absolute():
            raise fail(
                f"[backup] paths: '{path}' must be a full path, like "
                "%USERPROFILE%\\Documents\\Notes"
            )
        if path.casefold() in seen:
            raise fail(f"[backup] paths: '{path}' is listed twice")
        seen.add(path.casefold())

    return BackupSection(
        destination=destination,
        id=backup_id,
        format=backup_format,
        keep=keep,
        include=include,
        include_secrets=include_secrets,
        paths=paths,
    )


def _suggest(word: str, options: Iterable[str]) -> str:
    by_folded = {option.casefold(): option for option in options}
    close = difflib.get_close_matches(word.casefold(), list(by_folded), n=1, cutoff=0.6)
    return f" (did you mean '{by_folded[close[0]]}'?)" if close else ""


def _catalog_ids(value: object, where: str, known: list[str], fail: _Fail) -> tuple[str, ...]:
    """Validate ids against a catalog; returns them in the catalog's spelling."""
    entries = _string_list(value, where, fail)
    canonical = {item.casefold(): item for item in known}
    result: list[str] = []
    for entry in entries:
        match = canonical.get(entry.casefold())
        if match is None:
            raise fail(
                f"{where}: unknown entry '{entry}'{_suggest(entry, known)}. "
                "'AnniWin11 catalog' lists every entry"
            )
        if match in result:
            raise fail(f"{where}: '{entry}' is listed twice")
        result.append(match)
    return tuple(result)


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
        "[settings]",
        "# Windows settings to apply. 'AnniWin11 catalog settings' lists them all.",
        *_id_list("enable", profile.settings.enable, _titles(settings_catalog())),
        "",
        "[debloat]",
        "# Preinstalled apps to keep removed. 'AnniWin11 catalog debloat' lists them all.",
        *_id_list("remove", profile.debloat.remove, _titles(debloat_catalog())),
        "",
        *_render_backup(profile.backup),
    ]
    return "\n".join(lines)


def _render_backup(backup: BackupSection | None) -> list[str]:
    if backup is None:
        return [
            "# Backups: run 'AnniWin11 backup init FOLDER' (for example on an external",
            "# drive) and add the [backup] lines it prints. Reference: docs/profile.md",
            "",
        ]
    titles = _titles(backup_catalog())
    return [
        "[backup]",
        f"destination = {_toml_string(backup.destination)}",
        f"id = {_toml_string(backup.id)}",
        f'format = {_toml_string(backup.format)}   # or "zip" / "folder"',
        f"keep = {backup.keep}   # dated backups to keep; older ones are removed",
        "# App configs. 'AnniWin11 catalog backup' lists them all.",
        *_id_list("include", backup.include, titles),
        *_id_list("include_secrets", backup.include_secrets, titles),
        "# Your own files and folders.",
        "paths = [" + ", ".join(_toml_string(p) for p in backup.paths) + "]",
        "",
    ]


def _titles(
    catalog: Mapping[str, SettingDef] | Mapping[str, DebloatDef] | Mapping[str, BackupDef],
) -> dict[str, str]:
    return {entry_id: entry.title for entry_id, entry in catalog.items()}


def _id_list(key: str, ids: tuple[str, ...], titles: Mapping[str, str]) -> list[str]:
    """A TOML list with one entry per line and the entry's title as comment."""
    if not ids:
        return [f"{key} = []"]
    width = max(len(_toml_string(item)) for item in ids) + 1
    lines = [f"{key} = ["]
    for item in ids:
        entry = f"{_toml_string(item)},"
        lines.append(f"  {entry:<{width}}  # {titles.get(item, '')}".rstrip())
    lines.append("]")
    return lines


def _toml_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
