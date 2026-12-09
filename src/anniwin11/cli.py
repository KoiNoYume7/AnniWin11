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

"""The ``AnniWin11`` command. Without a subcommand it opens the TUI.

Exit codes: 0 success / in sync, 1 differences found or an action failed,
2 usage error or command not available yet, 3 profile or system problem,
130 interrupted.
"""

import argparse
import logging
import platform
import sys
from collections.abc import Sequence
from pathlib import Path

from anni.console import palette_console
from anni.log import setup_logging
from rich.console import Console
from rich.text import Text

from . import APP_NAME, __version__, output
from .engine import Engine
from .models import Action, ActionResult
from .profile import Profile, ProfileError, default_profile_path, load_profile, render_profile
from .providers.apps import AppsProvider
from .system.winget import Winget, WingetError

log = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_DIFFERENCES = 1
EXIT_USAGE = 2
EXIT_ERROR = 3
EXIT_INTERRUPTED = 130

#: Subcommands on the roadmap: name -> (help text, release that adds it).
PLANNED: dict[str, tuple[str, str]] = {
    "backup": ("back up app configs and folders", "0.5.0"),
    "restore": ("restore a backup", "0.5.0"),
}


class CommandError(Exception):
    """A problem to report in one line, without a traceback."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="Describe how a Windows 11 PC should look, then make it so.",
        epilog="Run without a command to open the terminal interface.",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="log debug details")

    profile_option = argparse.ArgumentParser(add_help=False)
    profile_option.add_argument(
        "-p",
        "--profile",
        type=Path,
        metavar="FILE",
        help=f"profile to use (default: {default_profile_path()})",
    )

    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    commands.add_parser("tui", help="open the terminal interface (default)")

    capture = commands.add_parser("capture", help="write a profile from this PC")
    capture.add_argument(
        "-o", "--output", type=Path, metavar="FILE", help="where to write the profile"
    )
    capture.add_argument("--name", help="profile name (default: this PC's name)")
    capture.add_argument("--force", action="store_true", help="overwrite an existing file")

    status = commands.add_parser(
        "status", parents=[profile_option], help="show how this PC differs from the profile"
    )
    status.add_argument(
        "-a", "--all", action="store_true", help="also list what is installed and in sync"
    )

    commands.add_parser(
        "plan", parents=[profile_option], help="list the changes 'apply' would make"
    )

    apply = commands.add_parser(
        "apply", parents=[profile_option], help="bring this PC in line with the profile"
    )
    apply.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")

    for name, (text, release) in PLANNED.items():
        commands.add_parser(name, help=f"{text} (coming in {release})")
    return parser


# ── wiring (replaced in tests) ──────────────────────────────────────────


def build_engine() -> Engine:
    return Engine([AppsProvider(Winget())])


def make_console(*, stderr: bool = False) -> Console:
    return palette_console(stderr=stderr)


def run_tui() -> int:
    from .tui.app import AnniWin11App

    AnniWin11App().run()
    return EXIT_OK


# ── commands ────────────────────────────────────────────────────────────


def _profile(args: argparse.Namespace) -> Profile:
    return load_profile(args.profile or default_profile_path())


def cmd_capture(args: argparse.Namespace, console: Console) -> int:
    target: Path = args.output or default_profile_path()
    if target.exists() and not args.force:
        raise CommandError(
            f"{target} already exists. Use --force to replace it or -o to write elsewhere."
        )
    engine = build_engine()
    with console.status("Reading installed apps from winget …"):
        profile = engine.capture(name=args.name or platform.node())

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_profile(profile), encoding="utf-8")
    console.print(f"[ok]Wrote[/ok] {target}")
    console.print(
        f"[muted]{len(profile.apps.install)} apps. Runtimes and system components "
        "are left out. Review the file, then run 'AnniWin11 status'.[/muted]"
    )
    return EXIT_OK


def cmd_status(args: argparse.Namespace, console: Console) -> int:
    profile = _profile(args)
    engine = build_engine()
    with console.status("Comparing this PC to the profile …"):
        report = engine.inspect(profile)
    output.status_report(console, profile, report, show_all=args.all)
    return EXIT_OK if report.in_sync else EXIT_DIFFERENCES


def cmd_plan(args: argparse.Namespace, console: Console) -> int:
    profile = _profile(args)
    engine = build_engine()
    with console.status("Comparing this PC to the profile …"):
        plan = engine.plan(profile, engine.inspect(profile))
    output.profile_header(console, profile)
    console.print()
    output.plan_listing(console, plan)
    return EXIT_OK


def cmd_apply(args: argparse.Namespace, console: Console) -> int:
    profile = _profile(args)
    engine = build_engine()
    with console.status("Comparing this PC to the profile …"):
        plan = engine.plan(profile, engine.inspect(profile))
    output.profile_header(console, profile)
    console.print()
    output.plan_listing(console, plan)
    if plan.empty:
        return EXIT_OK

    console.print()
    if not args.yes:
        if not sys.stdin.isatty():
            raise CommandError("not asking without a terminal; add --yes to apply anyway")
        try:
            answer = console.input(f"Apply {len(plan)} change(s)? \\[y/N] ").strip().casefold()
        except EOFError:
            answer = ""
            console.print()
        if answer not in ("y", "yes"):
            console.print("[muted]Nothing changed.[/muted]")
            return EXIT_OK

    def progress(index: int, action: Action, result: ActionResult | None) -> None:
        if result is None:
            output.action_started(console, index, len(plan), action)
        else:
            output.action_finished(console, result)

    outcome = engine.apply(profile, plan, progress)
    output.apply_summary(console, outcome)
    return EXIT_OK if outcome.ok else EXIT_DIFFERENCES


COMMANDS = {
    "capture": cmd_capture,
    "status": cmd_status,
    "plan": cmd_plan,
    "apply": cmd_apply,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log_file = setup_logging(APP_NAME, level=logging.DEBUG if args.verbose else logging.INFO)
    log.debug("%s %s, command=%s, log=%s", APP_NAME, __version__, args.command, log_file)

    if args.command in (None, "tui"):
        return run_tui()

    if args.command in PLANNED:
        _, release = PLANNED[args.command]
        print(
            f"{APP_NAME} {args.command}: not available yet, planned for {release}. See ROADMAP.md.",
            file=sys.stderr,
        )
        return EXIT_USAGE

    console = make_console()
    try:
        return COMMANDS[args.command](args, console)
    except (CommandError, ProfileError, WingetError) as error:
        log.error("%s", error)
        make_console(stderr=True).print(
            Text.assemble(("Error: ", "error"), str(error)), soft_wrap=True
        )
        return EXIT_ERROR
    except KeyboardInterrupt:
        console.print("\n[warning]Stopped.[/warning] Run the command again to continue.")
        return EXIT_INTERRUPTED
