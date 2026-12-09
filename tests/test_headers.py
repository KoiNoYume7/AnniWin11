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
"""Every source file carries the author's name and the GPL-3.0 notice."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = (
    "src/**/*.py",
    "src/**/*.toml",
    "src/**/*.tcss",
    "tests/**/*.py",
    "*.ps1",
)
REQUIRED = (
    "Copyright (C) 2026 KoiNoYume7",
    "SPDX-License-Identifier: GPL-3.0-or-later",
)

FILES = sorted({path for pattern in PATTERNS for path in ROOT.glob(pattern)})


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_license_header(path: Path) -> None:
    head = path.read_text(encoding="utf-8")[:1500]
    for line in REQUIRED:
        assert line in head, f"{path.name} is missing: {line}"
