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

import pytest

from anniwin11 import __version__, cli


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"AnniWin11 {__version__}"


def test_help_lists_every_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert out.startswith("usage: AnniWin11")
    for name in ("tui", *cli.PLANNED):
        assert name in out


@pytest.mark.parametrize("command", sorted(cli.PLANNED))
def test_planned_commands_say_when_they_arrive(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main([command]) == cli.EXIT_NOT_AVAILABLE
    err = capsys.readouterr().err
    assert "not available yet" in err
    assert cli.PLANNED[command][1] in err


@pytest.mark.parametrize("argv", [[], ["tui"]])
def test_no_command_opens_tui(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[bool] = []
    monkeypatch.setattr(cli, "run_tui", lambda: opened.append(True) or 0)
    assert cli.main(argv) == 0
    assert opened == [True]


def test_unknown_command_is_rejected() -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["explode"])
    assert exit_info.value.code == 2
