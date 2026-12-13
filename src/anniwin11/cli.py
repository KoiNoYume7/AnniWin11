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
from rich.markup import escape
from rich.text import Text

from . import APP_NAME, __version__, output
from .backup import BackupError
from .backup.destination import Destination, init_destination, resolve
from .backup.restore import RestoreState, apply_restore, plan_restore
from .backup.store import BackupReader, list_backups, make_backup, verify_backup
from .catalog import backup_catalog, debloat_catalog, settings_catalog
from .engine import Engine
from .models import Action, ActionResult, Plan
from .profile import Profile, ProfileError, default_profile_path, load_profile, render_profile
from .providers.apps import AppsProvider
from .providers.debloat import DebloatProvider
from .providers.settings import SettingsProvider
from .system.appx import AppxError, WindowsAppx
from .system.drives import Drives, WindowsDrives
from .system.powershell import PowerShellError
from .system.registry import RegistryError, WindowsRegistry
from .system.restore_point import WindowsRestorePoints
from .system.windows import is_admin
from .system.winget import Winget, WingetError

log = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_DIFFERENCES = 1
EXIT_USAGE = 2
EXIT_ERROR = 3
EXIT_INTERRUPTED = 130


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
    commands.add_parser(
        "tui", parents=[profile_option], help="open the terminal interface (default)"
    )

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
    apply.add_argument(
        "--no-restore-point",
        action="store_true",
        help="do not make a restore point before medium-risk changes",
    )

    catalog = commands.add_parser(
        "catalog", help="list the settings and removable apps a profile can use"
    )
    catalog.add_argument(
        "area", nargs="?", choices=("settings", "debloat", "backup"), help="only one area"
    )

    # 'backup' alone makes a backup; its subcommands manage the destination.
    # Their -p is stored separately: argparse would reset a shared one.
    backup_profile = argparse.ArgumentParser(add_help=False)
    backup_profile.add_argument(
        "-p", "--profile", dest="sub_profile", type=Path, metavar="FILE", help="profile to use"
    )
    backup = commands.add_parser(
        "backup", parents=[profile_option], help="back up app configs and folders"
    )
    backup_commands = backup.add_subparsers(dest="backup_command", metavar="ACTION")
    backup_commands.add_parser("run", parents=[backup_profile], help="make a backup (default)")
    init = backup_commands.add_parser("init", help="prepare a folder (e.g. on a drive) for backups")
    init.add_argument("folder", type=Path, help="new or empty folder, like E:\\AnniBackup")
    init.add_argument(
        "--adopt", action="store_true", help="accept a prepared folder copied to another drive"
    )
    backup_commands.add_parser("list", parents=[backup_profile], help="list the backups")
    verify = backup_commands.add_parser(
        "verify", parents=[backup_profile], help="check a backup against its checksums"
    )
    verify.add_argument("name", nargs="?", help="backup to check (default: the newest)")

    restore = commands.add_parser(
        "restore", parents=[profile_option], help="restore a backup onto this PC"
    )
    restore.add_argument("name", nargs="?", help="backup name or path (default: the newest)")
    restore.add_argument(
        "--only", action="append", default=[], metavar="ID", help="restore only this entry"
    )
    restore.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    return parser


# ── wiring (replaced in tests) ──────────────────────────────────────────


def build_engine() -> Engine:
    return Engine(
        [
            AppsProvider(Winget()),
            SettingsProvider(WindowsRegistry()),
            DebloatProvider(WindowsAppx()),
        ],
        elevated=is_admin(),
        restore_points=WindowsRestorePoints(),
    )


def build_drives() -> Drives:
    return WindowsDrives()


def make_console(*, stderr: bool = False) -> Console:
    return palette_console(stderr=stderr)


def run_tui(profile: Path | None = None) -> int:
    from .tui.app import AnniWin11App

    AnniWin11App(profile_path=profile, engine_factory=build_engine).run()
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
    with console.status("Reading apps, settings and preinstalled apps …"):
        profile = engine.capture(name=args.name or platform.node())

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_profile(profile), encoding="utf-8")
    console.print(f"[ok]Wrote[/ok] {target}")
    console.print(
        f"[muted]{len(profile.apps.install)} apps, {len(profile.settings.enable)} settings, "
        f"{len(profile.debloat.remove)} preinstalled apps kept removed. Runtimes and system "
        "components are left out. Review the file, then run 'AnniWin11 status'.[/muted]"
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
    output.plan_listing(console, plan, elevated=engine.elevated)
    if not plan.empty:
        console.print()
        output.plan_notes(console, plan, engine.skipped_for_admin(plan))
    return EXIT_OK


def _ask(console: Console, question: str) -> bool:
    """A yes/no question; closed input counts as no."""
    try:
        answer = console.input(f"{escape(question)} \\[y/N] ").strip().casefold()
    except EOFError:
        console.print()
        return False
    return answer in ("y", "yes")


def _restore_point(args: argparse.Namespace, console: Console, engine: Engine, plan: Plan) -> bool:
    """Make a restore point when the plan needs one. False means: stop."""
    if not plan.risky or args.no_restore_point:
        return True
    with console.status("Creating a system restore point …"):
        result = engine.create_restore_point()
    if result.ok:
        console.print(f"[ok]✓[/ok] [muted]{escape(result.message)}[/muted]")
        return True
    console.print(f"[warning]Could not create a restore point:[/warning] {escape(result.message)}")
    if args.yes:
        raise CommandError(
            "stopped before changing anything. Add --no-restore-point to apply without one."
        )
    return _ask(console, "Continue without a restore point?")


def cmd_apply(args: argparse.Namespace, console: Console) -> int:
    profile = _profile(args)
    engine = build_engine()
    with console.status("Comparing this PC to the profile …"):
        plan = engine.plan(profile, engine.inspect(profile))
    output.profile_header(console, profile)
    console.print()
    output.plan_listing(console, plan, elevated=engine.elevated)
    if plan.empty:
        return EXIT_OK

    console.print()
    output.plan_notes(console, plan, engine.skipped_for_admin(plan))
    if not args.yes:
        if not sys.stdin.isatty():
            raise CommandError("not asking without a terminal; add --yes to apply anyway")
        if not _ask(console, f"Apply {len(plan)} change(s)?"):
            console.print("[muted]Nothing changed.[/muted]")
            return EXIT_OK

    if not _restore_point(args, console, engine, plan):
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


def cmd_catalog(args: argparse.Namespace, console: Console) -> int:
    def what(title: str, description: str) -> str:
        return f"{escape(title)}\n[muted]{escape(description)}[/muted]"

    if args.area in (None, "settings"):
        rows = []
        for setting in settings_catalog().values():
            notes = ["admin"] if setting.needs_admin else []
            if setting.restart.value != "none":
                notes.append(setting.restart.value)
            rows.append(
                (
                    setting.id,
                    what(setting.title, setting.description),
                    setting.risk.value,
                    " · ".join(notes),
                )
            )
        output.catalog_table(console, "Settings  [settings] enable = [...]", rows)
        console.print()
    if args.area in (None, "debloat"):
        rows = [
            (app.package, what(app.title, app.description), app.risk.value, "")
            for app in debloat_catalog().values()
        ]
        output.catalog_table(console, "Removable apps  [debloat] remove = [...]", rows)
        console.print()
    if args.area in (None, "backup"):
        rows = [
            (
                entry.id,
                what(entry.title, entry.description),
                "secret" if entry.secret else "low",
                "include_secrets" if entry.secret else "",
            )
            for entry in backup_catalog().values()
        ]
        output.catalog_table(console, "App configs  [backup] include = [...]", rows)
    return EXIT_OK


# ── backup and restore ──────────────────────────────────────────────────


def _backup_profile(args: argparse.Namespace) -> tuple[Profile, Destination]:
    path = getattr(args, "sub_profile", None) or args.profile or default_profile_path()
    profile = load_profile(path)
    if profile.backup is None:
        raise CommandError(
            f"{path} has no [backup] section. Run 'AnniWin11 backup init FOLDER' to prepare "
            "a backup folder; it prints the lines to add."
        )
    destination = resolve(profile.backup, build_drives())
    return profile, destination


def _show_destination(console: Console, profile: Profile, destination: Destination) -> None:
    output.profile_header(console, profile)
    console.print(f"[muted]Backups[/muted]  {escape(str(destination.folder))}")
    if destination.moved and profile.backup is not None:
        console.print(
            f"[warning]Found on another drive letter[/warning] [muted](the profile says "
            f"{escape(profile.backup.destination)}; the marker and drive match).[/muted]"
        )
    console.print()


def cmd_backup(args: argparse.Namespace, console: Console) -> int:
    action = args.backup_command or "run"
    if action == "init":
        return _backup_init(args, console)
    profile, destination = _backup_profile(args)
    assert profile.backup is not None
    if action == "list":
        return _backup_list(console, profile, destination)
    if action == "verify":
        return _backup_verify(args, console, profile, destination)

    _show_destination(console, profile, destination)
    with console.status("Backing up …") as status:

        def progress(done: int, total: int, what: str) -> None:
            status.update(f"Backing up {done}/{total} [muted]{escape(what)}[/muted]")

        result = make_backup(
            profile.backup, destination, computer=platform.node(), progress=progress
        )
    output.backup_done(console, result)
    return EXIT_OK if result.manifest.complete else EXIT_DIFFERENCES


def _backup_init(args: argparse.Namespace, console: Console) -> int:
    prepared = init_destination(args.folder, build_drives(), adopt=args.adopt)
    if prepared.created:
        console.print(f"[ok]Prepared[/ok] {escape(str(prepared.folder))}", soft_wrap=True)
    else:
        console.print(
            f"[muted]Already prepared:[/muted] {escape(str(prepared.folder))}", soft_wrap=True
        )
    console.print("\nAdd this to your profile (or update the \\[backup] section there):\n")
    console.print(
        escape(
            "[backup]\n"
            f'destination = "{str(prepared.folder).replace(chr(92), chr(92) * 2)}"\n'
            f'id = "{prepared.marker.id}"\n'
            "include = [\"git.config\"]   # 'AnniWin11 catalog backup' lists more\n"
            "paths = []                 # your own files and folders"
        ),
        highlight=False,
        soft_wrap=True,
    )
    console.print(
        "\n[muted]Backups go only to this folder, on this drive, whatever letter it has.[/muted]"
    )
    return EXIT_OK


def _backup_list(console: Console, profile: Profile, destination: Destination) -> int:
    _show_destination(console, profile, destination)
    backups = list_backups(destination.folder, destination.marker.id)
    output.backup_listing(console, backups)
    return EXIT_OK


def _pick(destination: Destination, name: str | None) -> Path:
    if name and (Path(name).is_absolute() or "\\" in name or "/" in name):
        return Path(name)
    backups = [b for b in list_backups(destination.folder, destination.marker.id) if b.manifest]
    if not backups:
        raise CommandError(f"There are no backups in {destination.folder} yet.")
    if name is None:
        return backups[-1].path
    for info in backups:
        if info.name == name:
            return info.path
    raise CommandError(f"No backup named {name}. 'AnniWin11 backup list' shows them.")


def _backup_verify(
    args: argparse.Namespace, console: Console, profile: Profile, destination: Destination
) -> int:
    _show_destination(console, profile, destination)
    path = _pick(destination, args.name)
    with console.status(f"Checking {path.name} …"):
        result = verify_backup(path)
    output.verify_done(console, path.name, result)
    return EXIT_OK if result.ok else EXIT_DIFFERENCES


def cmd_restore(args: argparse.Namespace, console: Console) -> int:
    name: str | None = args.name
    if name and Path(name).exists() and (Path(name).is_absolute() or "\\" in name or "/" in name):
        path = Path(name)  # a backup folder or zip given directly
        console.print(f"[muted]Backup[/muted]  {escape(str(path))}\n")
    else:
        profile, destination = _backup_profile(args)
        _show_destination(console, profile, destination)
        path = _pick(destination, name)

    with BackupReader(path) as reader:
        with console.status("Comparing the backup with this PC …"):
            items = plan_restore(reader, args.only)
        output.restore_plan(console, path.name, reader.manifest, items)
        todo = [item for item in items if item.state is not RestoreState.SAME]
        if not todo:
            return EXIT_OK
        console.print()
        if not args.yes:
            if not sys.stdin.isatty():
                raise CommandError("not asking without a terminal; add --yes to restore anyway")
            if not _ask(console, f"Restore {len(todo)} file(s)?"):
                console.print("[muted]Nothing changed.[/muted]")
                return EXIT_OK
        with console.status("Restoring …") as status:

            def progress(done: int, total: int, what: str) -> None:
                status.update(f"Restoring {done}/{total} [muted]{escape(what)}[/muted]")

            result = apply_restore(reader, items, progress=progress)
    output.restore_done(console, result)
    return EXIT_OK if result.ok else EXIT_DIFFERENCES


COMMANDS = {
    "catalog": cmd_catalog,
    "capture": cmd_capture,
    "status": cmd_status,
    "plan": cmd_plan,
    "apply": cmd_apply,
    "backup": cmd_backup,
    "restore": cmd_restore,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log_file = setup_logging(APP_NAME, level=logging.DEBUG if args.verbose else logging.INFO)
    log.debug("%s %s, command=%s, log=%s", APP_NAME, __version__, args.command, log_file)

    if args.command in (None, "tui"):
        return run_tui(getattr(args, "profile", None))

    console = make_console()
    try:
        return COMMANDS[args.command](args, console)
    except (
        CommandError,
        ProfileError,
        WingetError,
        AppxError,
        RegistryError,
        PowerShellError,
        BackupError,
    ) as error:
        log.error("%s", error)
        make_console(stderr=True).print(
            Text.assemble(("Error: ", "error"), str(error)), soft_wrap=True
        )
        return EXIT_ERROR
    except KeyboardInterrupt:
        console.print("\n[warning]Stopped.[/warning] Run the command again to continue.")
        return EXIT_INTERRUPTED
