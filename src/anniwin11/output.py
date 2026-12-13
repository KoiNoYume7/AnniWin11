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

"""How the command line presents reports, plans and results.

Only named styles from ``anni.console`` are used (ok, warning, error,
muted, ...), so the output follows the user's palette.
"""

from dataclasses import dataclass

from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .backup.manifest import Manifest
from .backup.restore import RestoreItem, RestoreResult, RestoreState
from .backup.store import BackupInfo, BackupResult, VerifyResult
from .models import Action, ActionResult, ApplyOutcome, Plan, Report, Restart, Risk, Status
from .profile import Profile

OK_MARK = "[ok]✓[/ok]"
MISSING_MARK = "[warning]✗[/warning]"
EXTRA_MARK = "[muted]+[/muted]"
FAIL_MARK = "[error]✗[/error]"
SKIP_MARK = "[warning]○[/warning]"


@dataclass(frozen=True)
class AreaWords:
    title: str
    ok: str
    missing: str


AREAS = {
    "apps": AreaWords("Apps", "installed", "missing"),
    "settings": AreaWords("Settings", "applied", "not applied"),
    "debloat": AreaWords("Debloat", "removed", "still installed"),
}

RESTART_HINTS = {
    Restart.EXPLORER: "Restart Explorer (or sign out) to see some changes.",
    Restart.SIGNOUT: "Sign out and back in for some changes to take effect.",
    Restart.REBOOT: "Restart Windows for some changes to take effect.",
}


def _words(area: str) -> AreaWords:
    return AREAS.get(area, AreaWords(area.title(), "ok", "missing"))


def profile_header(console: Console, profile: Profile) -> None:
    name = escape(profile.name) if profile.name else "[muted](unnamed)[/muted]"
    console.print(
        f"[muted]Profile[/muted]  [title]{name}[/title]  [faint]{escape(profile.source)}[/faint]"
    )


def _areas(report: Report) -> list[str]:
    seen = [item.area for item in report.items]
    return [area for area in AREAS if area in seen] + sorted(set(seen) - set(AREAS))


def status_report(console: Console, profile: Profile, report: Report, *, show_all: bool) -> None:
    profile_header(console, profile)
    console.print()

    areas = _areas(report)
    width = max((len(_words(area).title) for area in areas), default=0)
    for area in areas:
        words = _words(area)
        items = [item for item in report.items if item.area == area]
        ok = [item for item in items if item.status is Status.OK]
        missing = [item for item in items if item.status is Status.MISSING]
        extra = [item for item in items if item.status is Status.EXTRA]
        parts = [f"{len(ok) + len(missing)} in profile", f"[ok]{len(ok)} {words.ok}[/ok]"]
        if missing:
            parts.append(f"[warning]{len(missing)} {words.missing}[/warning]")
        if extra:
            parts.append(f"[muted]{len(extra)} not in profile[/muted]")
        console.print(f"[muted]{words.title:<{width}}[/muted]  " + " · ".join(parts))
    if not areas:
        console.print("[muted]The profile lists nothing yet.[/muted]")
    console.print()

    for area in areas:
        words = _words(area)
        items = [item for item in report.items if item.area == area]
        missing = [item for item in items if item.status is Status.MISSING]
        if missing:
            console.print(f"[heading]{words.title}: {words.missing}[/heading]")
            console.print(_items_table([(MISSING_MARK, i.id, i.detail) for i in missing]))
            console.print()
        if show_all:
            ok = [item for item in items if item.status is Status.OK]
            extra = [item for item in items if item.status is Status.EXTRA]
            if ok:
                console.print(f"[heading]{words.title}: {words.ok}[/heading]")
                console.print(_items_table([(OK_MARK, i.id, i.detail) for i in ok]))
                console.print()
            if extra:
                console.print(f"[heading]{words.title}: installed, not in the profile[/heading]")
                console.print(_items_table([(EXTRA_MARK, i.id, i.detail) for i in extra]))
                console.print()

    extra_count = len(report.with_status(Status.EXTRA))
    if extra_count and not show_all:
        one = extra_count == 1
        console.print(
            f"[muted]{extra_count} installed {'app is' if one else 'apps are'} not in the "
            f"profile; 'AnniWin11 status --all' lists {'it' if one else 'them'}.[/muted]"
        )

    if report.in_sync:
        console.print("[ok]This PC matches the profile.[/ok]")
    else:
        console.print("Run [primary]AnniWin11 apply[/primary] to fix the differences.")


def _items_table(rows: list[tuple[str, str, str]]) -> Table:
    table = Table.grid(padding=(0, 2))
    table.add_column(width=1)
    table.add_column()
    table.add_column(style="muted")
    for mark, item_id, detail in rows:
        table.add_row(mark, escape(item_id), escape(detail))
    return table


def _flags(action: Action, elevated: bool) -> str:
    flags = []
    if action.needs_admin:
        flags.append("[warning]admin[/warning]" if not elevated else "[muted]admin[/muted]")
    if action.risk is not Risk.LOW:
        flags.append(f"[warning]{action.risk.value} risk[/warning]")
    if action.restart is not Restart.NONE:
        flags.append(f"[muted]{action.restart.value}[/muted]")
    return "  " + " · ".join(flags) if flags else ""


def plan_listing(console: Console, plan: Plan, *, elevated: bool = True) -> None:
    if plan.empty:
        console.print("[ok]Nothing to do: this PC matches the profile.[/ok]")
        return
    noun = "change" if len(plan) == 1 else "changes"
    console.print(f"[heading]{len(plan)} {noun}[/heading]")
    width = len(str(len(plan)))
    for number, action in enumerate(plan.actions, start=1):
        flags = _flags(action, elevated)
        console.print(f"  [muted]{number:>{width}}.[/muted] {escape(action.summary)}{flags}")


def plan_notes(console: Console, plan: Plan, skipped: tuple[Action, ...]) -> None:
    """What the user should know before saying yes."""
    if skipped:
        count = len(skipped)
        console.print(
            f"[warning]{count} {'change needs' if count == 1 else 'changes need'} "
            "administrator rights and will be skipped.[/warning] "
            "[muted]Run AnniWin11 from an elevated terminal to include "
            f"{'it' if count == 1 else 'them'}.[/muted]"
        )
    if plan.risky:
        console.print("[muted]A system restore point is made first (medium-risk changes).[/muted]")


def action_started(console: Console, index: int, total: int, action: Action) -> None:
    console.print(
        f"[muted]{escape(f'[{index + 1}/{total}]')}[/muted] {escape(action.summary)} …",
        end="",
    )


def action_finished(console: Console, result: ActionResult) -> None:
    mark = SKIP_MARK if result.skipped else OK_MARK if result.ok else FAIL_MARK
    console.print(f" {mark} [muted]{escape(result.message)}[/muted]")


def apply_summary(console: Console, outcome: ApplyOutcome) -> None:
    total = len(outcome.results)
    skipped = [result for result in outcome.results if result.skipped]
    failed = [result for result in outcome.failed if not result.skipped]
    done = total - len(skipped) - len(failed)
    console.print()
    style = "ok" if not failed and not skipped else "warning"
    console.print(f"[{style}]{done} of {total} done and verified.[/{style}]")
    if failed:
        console.print("[heading]Failed[/heading]")
        for result in failed:
            console.print(
                f"  {FAIL_MARK} {escape(result.action.id)}  [muted]{escape(result.message)}[/muted]"
            )
        console.print("[muted]Details are in the log. Run apply again to retry.[/muted]")
    if skipped:
        console.print(
            f"[warning]{len(skipped)} skipped: they need administrator rights.[/warning] "
            "[muted]Run apply again from an elevated terminal.[/muted]"
        )
    hint = RESTART_HINTS.get(outcome.restart)
    if hint:
        console.print(f"[warning]{hint}[/warning]")


def catalog_table(console: Console, title: str, rows: list[tuple[str, str, str, str]]) -> None:
    """rows: (id, title + description, risk, notes)."""
    table = Table(
        title=escape(title), title_style="heading", title_justify="left", box=None, pad_edge=False
    )
    table.add_column("Id", style="primary", no_wrap=True)
    table.add_column("What it does")
    table.add_column("Risk", no_wrap=True)
    table.add_column("Notes", style="muted", no_wrap=True)
    for entry_id, what, risk, notes in rows:
        risk_style = "warning" if risk != Risk.LOW.value else "muted"
        table.add_row(escape(entry_id), what, f"[{risk_style}]{risk}[/{risk_style}]", notes)
    console.print(table)


# ── backup and restore ──────────────────────────────────────────────────


def format_size(size: int) -> str:
    """812 B, 4.2 MiB, 80.0 GiB."""
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GiB"  # pragma: no cover


def _missing_roots(manifest: Manifest) -> list[str]:
    return [
        root.template
        for entry in manifest.entries
        for root in entry.roots
        if root.kind == "missing"
    ]


def backup_done(console: Console, result: BackupResult) -> None:
    manifest = result.manifest
    console.print(
        f"[ok]✓[/ok] {escape(result.path.name)}  [muted]{manifest.files} files · "
        f"{format_size(manifest.size)} · {manifest.layout} · checked · "
        f"{result.seconds:.1f} s[/muted]"
    )
    missing = _missing_roots(manifest)
    if missing:
        console.print(f"[muted]Not on this PC, skipped: {escape(', '.join(missing))}[/muted]")
    if manifest.problems:
        console.print(f"[warning]{len(manifest.problems)} files could not be read:[/warning]")
        for problem in manifest.problems[:10]:
            console.print(f"  {FAIL_MARK} [muted]{escape(problem)}[/muted]")
        console.print(
            "[muted]The backup is kept but marked incomplete; older backups were not "
            "removed.[/muted]"
        )
    for name in result.removed:
        console.print(f"[muted]Removed old backup {escape(name)} (keep limit)[/muted]")


def backup_listing(console: Console, backups: list[BackupInfo]) -> None:
    if not backups:
        console.print("[muted]No backups yet. 'AnniWin11 backup' makes one.[/muted]")
        return
    table = Table.grid(padding=(0, 2))
    for _ in range(5):
        table.add_column()
    for info in reversed(backups):
        if info.manifest is None:
            table.add_row(
                FAIL_MARK, escape(info.name), "", "", f"[error]{escape(info.error or '')}[/error]"
            )
            continue
        state = OK_MARK if info.manifest.complete else MISSING_MARK
        note = "" if info.manifest.complete else "[warning]incomplete[/warning]"
        table.add_row(
            state,
            escape(info.name),
            f"[muted]{info.manifest.files} files[/muted]",
            f"[muted]{format_size(info.manifest.size)} · {info.layout}[/muted]",
            note,
        )
    console.print(table)


def verify_done(console: Console, name: str, result: VerifyResult) -> None:
    if result.ok:
        console.print(f"[ok]✓ {escape(name)}: all {result.checked} files match.[/ok]")
        return
    console.print(f"[error]{escape(name)}: {len(result.problems)} problems[/error]")
    for problem in result.problems[:20]:
        console.print(f"  {FAIL_MARK} [muted]{escape(problem)}[/muted]")


def restore_plan(console: Console, name: str, manifest: Manifest, items: list[RestoreItem]) -> None:
    console.print(
        f"[heading]{escape(name)}[/heading]  [muted]from {escape(manifest.computer)}, "
        f"{escape(manifest.created)}[/muted]"
    )
    if not manifest.complete:
        console.print("[warning]This backup is incomplete: some files could not be read.[/warning]")
    new = [item for item in items if item.state is RestoreState.NEW]
    differs = [item for item in items if item.state is RestoreState.DIFFERS]
    same = len(items) - len(new) - len(differs)
    console.print(
        f"[muted]{len(items)} files: {len(new)} missing here, {len(differs)} different, "
        f"{same} already identical[/muted]"
    )
    if not new and not differs:
        console.print("[ok]Nothing to restore: this PC already has every file.[/ok]")
        return
    for item in new:
        console.print(f"  [ok]+[/ok] {escape(str(item.target))}")
    for item in differs:
        console.print(
            f"  [warning]~[/warning] {escape(str(item.target))}  "
            "[muted]current kept as .anniwin11-old[/muted]"
        )


def restore_done(console: Console, result: RestoreResult) -> None:
    console.print()
    style = "ok" if result.ok else "warning"
    console.print(f"[{style}]{len(result.restored)} files restored and checked.[/{style}]")
    if result.kept_old:
        console.print(
            f"[muted]{len(result.kept_old)} previous "
            f"{'version' if len(result.kept_old) == 1 else 'versions'} kept next to "
            "the restored files as *.anniwin11-old.[/muted]"
        )
    for target, message in result.failed:
        console.print(f"  {FAIL_MARK} {escape(str(target))}  [muted]{escape(message)}[/muted]")
