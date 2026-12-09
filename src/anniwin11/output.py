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

from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .models import Action, ActionResult, ApplyOutcome, Plan, Report, Status
from .profile import Profile

OK_MARK = "[ok]✓[/ok]"
MISSING_MARK = "[warning]✗[/warning]"
EXTRA_MARK = "[muted]+[/muted]"
FAIL_MARK = "[error]✗[/error]"


def profile_header(console: Console, profile: Profile) -> None:
    name = escape(profile.name) if profile.name else "[muted](unnamed)[/muted]"
    console.print(
        f"[muted]Profile[/muted]  [title]{name}[/title]  [faint]{escape(profile.source)}[/faint]"
    )


def status_report(console: Console, profile: Profile, report: Report, *, show_all: bool) -> None:
    profile_header(console, profile)

    ok = report.with_status(Status.OK)
    missing = report.missing
    extra = report.with_status(Status.EXTRA)
    wanted = len(ok) + len(missing)

    parts = [f"{wanted} in profile", f"[ok]{len(ok)} installed[/ok]"]
    if missing:
        parts.append(f"[warning]{len(missing)} missing[/warning]")
    if extra:
        parts.append(f"[muted]{len(extra)} not in profile[/muted]")
    console.print("[muted]Apps[/muted]     " + " · ".join(parts))
    console.print()

    if missing:
        console.print("[heading]Missing[/heading]")
        console.print(_items_table([(MISSING_MARK, item.id, item.detail) for item in missing]))
        console.print()

    if show_all:
        if ok:
            console.print("[heading]Installed[/heading]")
            console.print(_items_table([(OK_MARK, item.id, item.detail) for item in ok]))
            console.print()
        if extra:
            console.print("[heading]Installed, not in the profile[/heading]")
            console.print(_items_table([(EXTRA_MARK, item.id, item.detail) for item in extra]))
            console.print()
    elif extra:
        one = len(extra) == 1
        console.print(
            f"[muted]{len(extra)} installed {'app is' if one else 'apps are'} not in the "
            f"profile; 'AnniWin11 status --all' lists {'it' if one else 'them'}.[/muted]"
        )

    if report.in_sync:
        console.print("[ok]This PC matches the profile.[/ok]")
    else:
        console.print("Run [primary]AnniWin11 apply[/primary] to install what is missing.")


def _items_table(rows: list[tuple[str, str, str]]) -> Table:
    table = Table.grid(padding=(0, 2))
    table.add_column(width=1)
    table.add_column()
    table.add_column(style="muted")
    for mark, item_id, detail in rows:
        table.add_row(mark, escape(item_id), escape(detail))
    return table


def plan_listing(console: Console, plan: Plan) -> None:
    if plan.empty:
        console.print("[ok]Nothing to do: this PC matches the profile.[/ok]")
        return
    noun = "change" if len(plan) == 1 else "changes"
    console.print(f"[heading]{len(plan)} {noun}[/heading]")
    width = len(str(len(plan)))
    for number, action in enumerate(plan.actions, start=1):
        console.print(f"  [muted]{number:>{width}}.[/muted] {escape(action.summary)}")


def action_started(console: Console, index: int, total: int, action: Action) -> None:
    console.print(
        f"[muted][{index + 1}/{total}][/muted] {escape(action.summary)} …",
        end="",
    )


def action_finished(console: Console, result: ActionResult) -> None:
    mark = OK_MARK if result.ok else FAIL_MARK
    console.print(f" {mark} [muted]{escape(result.message)}[/muted]")


def apply_summary(console: Console, outcome: ApplyOutcome) -> None:
    total = len(outcome.results)
    done = total - len(outcome.failed)
    console.print()
    if outcome.ok:
        console.print(f"[ok]{done} of {total} done and verified.[/ok]")
    else:
        console.print(f"[warning]{done} of {total} done and verified.[/warning] Failed:")
        for result in outcome.failed:
            console.print(
                f"  {FAIL_MARK} {escape(result.action.id)}  [muted]{escape(result.message)}[/muted]"
            )
        console.print("[muted]Details are in the log. Run apply again to retry.[/muted]")
    if outcome.reboot_required:
        console.print("[warning]Restart Windows to finish some installs.[/warning]")
