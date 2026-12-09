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

"""The ``AnniWin11`` command. Without a subcommand it opens the TUI."""

import argparse
import logging
import sys
from collections.abc import Sequence

from anni.log import setup_logging

from . import APP_NAME, __version__

log = logging.getLogger(__name__)

#: Exit code for a command that exists in the plan but not yet in code.
EXIT_NOT_AVAILABLE = 2

#: Subcommands on the roadmap: name -> (help text, release that adds it).
PLANNED: dict[str, tuple[str, str]] = {
    "status": ("show how this PC differs from the profile", "0.2.0"),
    "plan": ("list the changes 'apply' would make", "0.2.0"),
    "apply": ("bring this PC in line with the profile", "0.2.0"),
    "capture": ("write a profile from this PC", "0.2.0"),
    "backup": ("back up app configs and folders", "0.5.0"),
    "restore": ("restore a backup", "0.5.0"),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="Describe how a Windows 11 PC should look, then make it so.",
        epilog="Run without a command to open the terminal interface.",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="log debug details")

    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    commands.add_parser("tui", help="open the terminal interface (default)")
    for name, (text, release) in PLANNED.items():
        commands.add_parser(name, help=f"{text} (coming in {release})")
    return parser


def run_tui() -> int:
    from .tui.app import AnniWin11App

    AnniWin11App().run()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log_file = setup_logging(APP_NAME, level=logging.DEBUG if args.verbose else logging.INFO)
    log.debug("%s %s, command=%s, log=%s", APP_NAME, __version__, args.command, log_file)

    if args.command in (None, "tui"):
        return run_tui()

    _, release = PLANNED[args.command]
    print(
        f"{APP_NAME} {args.command}: not available yet, planned for {release}. See ROADMAP.md.",
        file=sys.stderr,
    )
    return EXIT_NOT_AVAILABLE
