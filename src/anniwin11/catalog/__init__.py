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

"""Data shipped with AnniWin11: what it knows about apps, settings and tweaks.

The TOML files in this package are the source of truth; this module only
loads and validates them. A mistake in a shipped file is a bug, so it
raises ``CatalogError`` (and the test suite loads every file).
"""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from importlib import resources
from types import MappingProxyType
from typing import Any, TypeVar

from ..models import Restart, Risk

#: Registry value types the catalog may use.
VALUE_TYPES = ("dword", "qword", "string", "expand_string")
HIVES = ("HKCU", "HKLM")

_SETTING_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\.[a-z0-9]+(?:-[a-z0-9]+)*$")
#: AppX package names: letters, digits, dots, dashes. Also keeps them safe
#: to pass to PowerShell.
PACKAGE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]*$")


class CatalogError(ValueError):
    """A shipped catalog file is invalid. Always a bug in AnniWin11."""


RegistryData = int | str
_E = TypeVar("_E", Risk, Restart)


@dataclass(frozen=True)
class RegistryValue:
    key: str
    """Full key path starting with HKCU or HKLM."""
    name: str
    """Value name; empty for the key's default value."""
    type: str
    data: RegistryData
    default: RegistryData | None = None

    @property
    def hive(self) -> str:
        return self.key.split("\\", 1)[0]

    @property
    def location(self) -> tuple[str, str]:
        """Identity of the value, case-insensitive like the registry."""
        return (self.key.casefold(), self.name.casefold())


@dataclass(frozen=True)
class SettingDef:
    id: str
    title: str
    description: str
    risk: Risk
    restart: Restart
    values: tuple[RegistryValue, ...]

    @property
    def needs_admin(self) -> bool:
        return any(value.hive == "HKLM" for value in self.values)


@dataclass(frozen=True)
class DebloatDef:
    package: str
    title: str
    description: str
    risk: Risk

    @property
    def id(self) -> str:
        return self.package


def _read(name: str) -> dict[str, Any]:
    text = resources.files(__name__).joinpath(name).read_text(encoding="utf-8")
    return tomllib.loads(text)


def _text(entry: Mapping[str, Any], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CatalogError(f"{where}: '{key}' must be non-empty text")
    return value


def _enum(kind: type[_E], entry: Mapping[str, Any], key: str, where: str) -> _E:
    value = entry.get(key)
    try:
        return kind(str(value))
    except ValueError:
        options = ", ".join(member.value for member in kind)
        raise CatalogError(f"{where}: '{key}' must be one of {options}") from None


def _registry_value(entry: Mapping[str, Any], where: str) -> RegistryValue:
    key = _text(entry, "key", where)
    if key.split("\\", 1)[0] not in HIVES or "\\" not in key:
        raise CatalogError(f"{where}: key must start with {' or '.join(HIVES)}\\")
    name = entry.get("name")
    if not isinstance(name, str):
        raise CatalogError(f"{where}: 'name' must be text (empty for the default value)")
    value_type = entry.get("type")
    if value_type not in VALUE_TYPES:
        raise CatalogError(f"{where}: 'type' must be one of {', '.join(VALUE_TYPES)}")

    def check(data: object, label: str) -> RegistryData:
        if value_type in ("dword", "qword"):
            limit = 1 << (32 if value_type == "dword" else 64)
            if not isinstance(data, int) or isinstance(data, bool) or not 0 <= data < limit:
                raise CatalogError(f"{where}: '{label}' must be a {value_type} number")
            return data
        if not isinstance(data, str):
            raise CatalogError(f"{where}: '{label}' must be text for type {value_type}")
        return data

    data = check(entry.get("data"), "data")
    default = check(entry["default"], "default") if "default" in entry else None
    return RegistryValue(key=key, name=name, type=value_type, data=data, default=default)


@cache
def settings_catalog() -> Mapping[str, SettingDef]:
    """Every setting AnniWin11 knows, by id, in file order."""
    found: dict[str, SettingDef] = {}
    for position, entry in enumerate(_read("settings.toml").get("setting", []), start=1):
        where = f"settings.toml setting {position}"
        setting_id = _text(entry, "id", where)
        where = f"settings.toml {setting_id}"
        if not _SETTING_ID.match(setting_id):
            raise CatalogError(f"{where}: id must look like 'area.what-it-does'")
        if setting_id in found:
            raise CatalogError(f"{where}: duplicate id")
        raw_values = entry.get("value", [])
        if not raw_values:
            raise CatalogError(f"{where}: needs at least one [[setting.value]]")
        values = tuple(
            _registry_value(value, f"{where} value {index}")
            for index, value in enumerate(raw_values, start=1)
        )
        found[setting_id] = SettingDef(
            id=setting_id,
            title=_text(entry, "title", where),
            description=_text(entry, "description", where),
            risk=_enum(Risk, entry, "risk", where),
            restart=_enum(Restart, entry, "restart", where),
            values=values,
        )
    return MappingProxyType(found)


@cache
def debloat_catalog() -> Mapping[str, DebloatDef]:
    """Every removable app AnniWin11 knows, by package name, in file order."""
    found: dict[str, DebloatDef] = {}
    for position, entry in enumerate(_read("debloat.toml").get("app", []), start=1):
        where = f"debloat.toml app {position}"
        package = _text(entry, "package", where)
        where = f"debloat.toml {package}"
        if not PACKAGE_NAME.match(package):
            raise CatalogError(f"{where}: not a valid package name")
        if package.casefold() in {key.casefold() for key in found}:
            raise CatalogError(f"{where}: duplicate package")
        found[package] = DebloatDef(
            package=package,
            title=_text(entry, "title", where),
            description=_text(entry, "description", where),
            risk=_enum(Risk, entry, "risk", where),
        )
    return MappingProxyType(found)


_ENV_PATH = re.compile(r"^%(USERPROFILE|APPDATA|LOCALAPPDATA)%\\[^%]+$")


@dataclass(frozen=True)
class BackupDef:
    id: str
    title: str
    description: str
    paths: tuple[str, ...]
    """Files or folders, starting with %USERPROFILE%, %APPDATA% or %LOCALAPPDATA%."""
    secret: bool = False


@cache
def backup_catalog() -> Mapping[str, BackupDef]:
    """Every app config AnniWin11 can back up, by id, in file order."""
    found: dict[str, BackupDef] = {}
    for position, entry in enumerate(_read("backup.toml").get("config", []), start=1):
        where = f"backup.toml config {position}"
        config_id = _text(entry, "id", where)
        where = f"backup.toml {config_id}"
        if not _SETTING_ID.match(config_id):
            raise CatalogError(f"{where}: id must look like 'app.what'")
        if config_id in found:
            raise CatalogError(f"{where}: duplicate id")
        paths = entry.get("paths")
        if not isinstance(paths, list) or not paths:
            raise CatalogError(f"{where}: 'paths' must be a non-empty list")
        for path in paths:
            if not isinstance(path, str) or not _ENV_PATH.match(path):
                raise CatalogError(
                    f"{where}: path {path!r} must start with %USERPROFILE%, %APPDATA% "
                    "or %LOCALAPPDATA%"
                )
        secret = entry.get("secret", False)
        if not isinstance(secret, bool):
            raise CatalogError(f"{where}: 'secret' must be true or false")
        found[config_id] = BackupDef(
            id=config_id,
            title=_text(entry, "title", where),
            description=_text(entry, "description", where),
            paths=tuple(paths),
            secret=secret,
        )
    return MappingProxyType(found)


def conflicts(setting_ids: list[str] | tuple[str, ...]) -> list[tuple[str, str]]:
    """Pairs of settings that write the same registry value differently."""
    catalog = settings_catalog()
    claimed: dict[tuple[str, str], tuple[str, RegistryData]] = {}
    pairs: list[tuple[str, str]] = []
    for setting_id in setting_ids:
        for value in catalog[setting_id].values:
            previous = claimed.get(value.location)
            if previous is None:
                claimed[value.location] = (setting_id, value.data)
            elif previous[1] != value.data and (previous[0], setting_id) not in pairs:
                pairs.append((previous[0], setting_id))
    return pairs
