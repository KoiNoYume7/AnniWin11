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

"""The views behind the navigation list.

Every view renders the shared :class:`TuiState`; the app calls ``show``
on all of them whenever the state changes. Text uses Textual markup with
theme variables only ($success, $warning, ...), and anything coming from
a profile or the PC is escaped.
"""

import logging
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from anni.paths import app_paths, shared_paths
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.markup import escape
from textual.widgets import Button, Log, Static

from .. import APP_NAME
from ..backup.store import BackupResult, VerifyResult
from ..models import Action, ActionResult, ApplyOutcome, ItemState, Report, Restart, Risk, Status
from ..output import AREAS, RESTART_HINTS, AreaWords, format_size
from .state import TuiState

if TYPE_CHECKING:
    from ..system.windows import WindowsInfo

OK = "[$success]✓[/]"
MISSING = "[$warning]✗[/]"
EXTRA = "[$text-muted]+[/]"
FAILED = "[$error]✗[/]"
SKIPPED = "[$warning]○[/]"


@dataclass(frozen=True)
class View:
    id: str
    title: str
    key: str
    summary: str
    release: str | None = None


VIEWS: tuple[View, ...] = (
    View("overview", "Overview", "1", "Health of this PC against your profile, per area."),
    View("differences", "Differences", "2", "Everything that differs from the profile."),
    View("plan", "Plan", "3", "The exact changes an apply would make."),
    View("apply", "Apply", "4", "Make the changes, each one verified afterwards."),
    View("backup", "Backup", "5", "Back up app configs and folders, and check the backups."),
    View("logs", "Logs", "6", "What AnniWin11 did, step by step."),
)


def words(area: str) -> AreaWords:
    return AREAS.get(area, AreaWords(area.title(), "ok", "missing"))


def areas_in(report: Report) -> list[str]:
    seen = [item.area for item in report.items]
    return [area for area in AREAS if area in seen] + sorted(set(seen) - set(AREAS))


def item_lines(items: Sequence[ItemState], mark: str) -> str:
    width = max((len(item.id) for item in items), default=0)
    return "\n".join(
        f"{mark}  {escape(item.id.ljust(width))}  [$text-muted]{escape(item.detail)}[/]"
        for item in items
    )


def area_summary(report: Report) -> str:
    """One line per area: '40 in profile · 40 installed · 2 missing'."""
    areas = areas_in(report)
    if not areas:
        return "[$text-muted]The profile lists nothing yet.[/]"
    width = max(len(words(area).title) for area in areas)
    lines = []
    for area in areas:
        w = words(area)
        items = [item for item in report.items if item.area == area]
        ok = sum(item.status is Status.OK for item in items)
        missing = sum(item.status is Status.MISSING for item in items)
        extra = sum(item.status is Status.EXTRA for item in items)
        parts = [f"{ok + missing} in profile", f"[$success]{ok} {w.ok}[/]"]
        if missing:
            parts.append(f"[$warning]{missing} {w.missing}[/]")
        if extra:
            parts.append(f"[$text-muted]{extra} not in profile[/]")
        lines.append(f"[$text-muted]{w.title.ljust(width)}[/]  " + " · ".join(parts))
    return "\n".join(lines)


def action_flags(action: Action, elevated: bool) -> str:
    flags = []
    if action.needs_admin:
        flags.append("[$warning]admin[/]" if not elevated else "[$text-muted]admin[/]")
    if action.risk is not Risk.LOW:
        flags.append(f"[$warning]{action.risk.value} risk[/]")
    if action.restart is not Restart.NONE:
        flags.append(f"[$text-muted]{action.restart.value}[/]")
    return "  " + " · ".join(flags) if flags else ""


def plan_notes(state: TuiState) -> str:
    notes = []
    if state.skipped:
        count = len(state.skipped)
        notes.append(
            f"[$warning]{count} {'change needs' if count == 1 else 'changes need'} "
            "administrator rights and will be skipped.[/] [$text-muted]Start AnniWin11 "
            "from an elevated terminal to include "
            f"{'it' if count == 1 else 'them'}.[/]"
        )
    if state.plan is not None and state.plan.risky:
        notes.append("[$text-muted]A system restore point is made first (medium-risk changes).[/]")
    return "\n".join(notes)


def waiting_text(state: TuiState) -> str | None:
    """What to show instead of results, or None when results are there."""
    if state.profile_missing:
        return (
            f"No profile yet at {escape(str(state.profile_path))}\n"
            "[$text-muted]Run 'AnniWin11 capture' in a terminal to write one from this PC, "
            "then press r.[/]"
        )
    if state.error is not None:
        return f"[$error]{escape(state.error)}[/]\n[$text-muted]Fix it, then press r.[/]"
    if state.report is None:
        return (
            "[$text-muted]Checking this PC: apps, settings and preinstalled apps …[/]"
            if state.checking
            else "[$text-muted]Not checked yet. Press r.[/]"
        )
    return None


def checked_line(state: TuiState) -> str:
    if state.checking:
        return "[$text-muted]Checking …[/]"
    if state.checked_at is None:
        return ""
    return f"[$text-muted]Checked at {state.checked_at:%H:%M:%S} · r checks again[/]"


# ── building blocks ────────────────────────────────────────────────────


class Card(Vertical):
    """A titled panel whose body can change."""

    def __init__(self, title: str, body: str = "", *, id: str | None = None, classes: str = ""):
        super().__init__(id=id, classes=f"card {classes}".strip())
        self._title = title
        self._body = body

    def compose(self) -> ComposeResult:
        yield Static(self._title, classes="card-title", markup=False)
        yield Static(self._body, classes="card-body")

    def set_body(self, body: str) -> None:
        self.query_one(".card-body", Static).update(body)


class StateView(VerticalScroll):
    """A view that renders the shared state."""

    def __init__(self, view: View) -> None:
        super().__init__(id=view.id, classes="view")
        self.view = view

    def show(self, state: TuiState) -> None:
        """Render ``state``. Views without live content ignore it."""


class ComingSoonView(StateView):
    def compose(self) -> ComposeResult:
        yield Static(self.view.title, classes="view-title")
        yield Card(
            f"Coming in {self.view.release}", escape(self.view.summary), classes="coming-soon"
        )


# ── Overview ───────────────────────────────────────────────────────────


class OverviewView(StateView):
    def __init__(self, view: View, windows: "WindowsInfo | None") -> None:
        super().__init__(view)
        self.windows = windows

    def compose(self) -> ComposeResult:
        paths = app_paths(APP_NAME)
        yield Static(self.view.title, classes="view-title")
        yield Card("Profile", id="ov-profile")
        yield Card("Status", id="ov-status")
        yield Card("This PC", id="ov-machine")
        yield Card(
            "Look and feel",
            "F2 next palette   F3 reload palette files   F4 show palette colours\n"
            f"[$text-muted]Your own palettes: {escape(str(shared_paths().palettes))}\\*.toml[/]",
        )
        yield Card("Files", f"Logs: {escape(str(paths.logs))}")

    def show(self, state: TuiState) -> None:
        self.query_one("#ov-profile", Card).set_body(self._profile(state))
        waiting = waiting_text(state)
        if waiting is None and state.report is not None:
            status = area_summary(state.report)
            if state.report.in_sync:
                status += "\n\n[$success]This PC matches the profile.[/]"
            elif state.plan is not None and not state.plan.empty:
                count = len(state.plan)
                status += (
                    f"\n\n[$warning]{count} {'change' if count == 1 else 'changes'} "
                    "to make.[/] [$text-muted]3 shows the plan, 4 applies it.[/]"
                )
            line = checked_line(state)
            status += f"\n{line}" if line else ""
        else:
            status = waiting or ""
        self.query_one("#ov-status", Card).set_body(status)
        self.query_one("#ov-machine", Card).set_body(self._machine(state))

    @staticmethod
    def _profile(state: TuiState) -> str:
        path = escape(str(state.profile_path))
        if state.profile is None:
            return f"[$text-muted]{path}[/]"
        profile = state.profile
        name = escape(profile.name) if profile.name else "[$text-muted](unnamed)[/]"
        return (
            f"[b]{name}[/b]  {len(profile.apps.install)} apps · "
            f"{len(profile.settings.enable)} settings · "
            f"{len(profile.debloat.remove)} preinstalled apps kept removed\n"
            f"[$text-muted]{path}[/]"
        )

    def _machine(self, state: TuiState) -> str:
        windows = self.windows
        if windows is None:
            text = (
                "[$warning]Not running on Windows.[/] AnniWin11 can only inspect a Windows 11 PC."
            )
        elif not windows.is_windows_11:
            text = f"[$warning]{escape(windows.label)}[/]\nAnniWin11 is built for Windows 11 only."
        else:
            text = escape(windows.label)
        if state.elevated is True:
            text += "\n[$text-muted]Running as administrator.[/]"
        elif state.elevated is False:
            text += "\n[$text-muted]Not elevated: machine-wide settings are skipped on apply.[/]"
        return text


# ── Differences ────────────────────────────────────────────────────────


class DifferencesView(StateView):
    show_all = False

    def compose(self) -> ComposeResult:
        yield Static(self.view.title, classes="view-title")
        yield Static(id="diff-checked", classes="hint")
        yield Static(id="diff-body")

    def show(self, state: TuiState) -> None:
        self.query_one("#diff-checked", Static).update(
            checked_line(state) + ("  · t shows what is in sync" if state.report else "")
        )
        waiting = waiting_text(state)
        body = self.query_one("#diff-body", Static)
        if waiting is not None or state.report is None:
            body.update(waiting or "")
            return
        body.update(self.render_report(state.report, show_all=self.show_all))

    @staticmethod
    def render_report(report: Report, *, show_all: bool) -> str:
        sections = []
        for area in areas_in(report):
            w = words(area)
            items = [item for item in report.items if item.area == area]
            missing = [i for i in items if i.status is Status.MISSING]
            ok = [i for i in items if i.status is Status.OK]
            extra = [i for i in items if i.status is Status.EXTRA]
            if missing:
                sections.append(f"[b]{w.title}: {w.missing}[/b]\n" + item_lines(missing, MISSING))
            if extra:
                sections.append(
                    f"[b]{w.title}: installed, not in the profile[/b]\n" + item_lines(extra, EXTRA)
                )
            if show_all and ok:
                sections.append(f"[b]{w.title}: {w.ok}[/b]\n" + item_lines(ok, OK))
        if not any(item.status is Status.MISSING for item in report.items):
            sections.insert(0, "[$success]Nothing is missing: this PC matches the profile.[/]")
        return "\n\n".join(sections)


# ── Plan ───────────────────────────────────────────────────────────────


class PlanView(StateView):
    def compose(self) -> ComposeResult:
        yield Static(self.view.title, classes="view-title")
        yield Static(id="plan-body")
        yield Static(id="plan-notes", classes="notes")

    def show(self, state: TuiState) -> None:
        waiting = waiting_text(state)
        body = self.query_one("#plan-body", Static)
        notes = self.query_one("#plan-notes", Static)
        if waiting is not None or state.plan is None:
            body.update(waiting or "")
            notes.update("")
            return
        body.update(self.render_plan(state))
        notes.update(
            plan_notes(state) + ("\n\n[$text-muted]4 or a: apply[/]" if state.can_apply else "")
        )

    @staticmethod
    def render_plan(state: TuiState) -> str:
        plan = state.plan
        if plan is None or plan.empty:
            return "[$success]Nothing to do: this PC matches the profile.[/]"
        width = len(str(len(plan)))
        lines = [f"[b]{len(plan)} {'change' if len(plan) == 1 else 'changes'}[/b]"]
        for number, action in enumerate(plan.actions, start=1):
            flags = action_flags(action, state.elevated is not False)
            lines.append(f"[$text-muted]{number:>{width}}.[/] {escape(action.summary)}{flags}")
        return "\n".join(lines)


# ── Apply ──────────────────────────────────────────────────────────────


class ApplyView(StateView):
    def __init__(self, view: View) -> None:
        super().__init__(view)
        self._lines: list[str] = []

    def compose(self) -> ComposeResult:
        yield Static(self.view.title, classes="view-title")
        yield Static(id="apply-intro")
        yield Button("Apply", id="apply-button", variant="primary", disabled=True)
        yield Static(id="apply-progress")

    def show(self, state: TuiState) -> None:
        intro = self.query_one("#apply-intro", Static)
        button = self.query_one("#apply-button", Button)
        button.disabled = not state.can_apply
        if state.applying:
            intro.update(
                "[$text-muted]Applying … AnniWin11 stays open until every change is checked.[/]"
            )
            button.label = "Applying …"
            return
        waiting = waiting_text(state)
        if waiting is not None or state.plan is None:
            intro.update(waiting or "")
            button.label = "Apply"
            return
        if state.plan.empty:
            intro.update("[$success]Nothing to do: this PC matches the profile.[/]")
            button.label = "Apply"
            return
        count = len(state.plan)
        noun = "change" if count == 1 else "changes"
        notes = plan_notes(state)
        intro.update(
            f"{count} {noun} from the plan (3 lists them). You confirm once; every change is "
            "checked against the PC afterwards." + (f"\n{notes}" if notes else "")
        )
        button.label = f"Apply {count} {noun}"

    # Progress, called by the app while applying.

    def begin(self) -> None:
        self._lines = []
        self._redraw()

    def note(self, text: str) -> None:
        self._lines.append(text)
        self._redraw()

    def started(self, index: int, total: int, action: Action) -> None:
        self._lines.append(
            f"[$text-muted]{escape(f'[{index + 1}/{total}]')}[/] {escape(action.summary)} …"
        )
        self._redraw()

    def finished(self, result: ActionResult) -> None:
        mark = SKIPPED if result.skipped else OK if result.ok else FAILED
        line = self._lines.pop().removesuffix(" …") if self._lines else ""
        self._lines.append(f"{line} {mark} [$text-muted]{escape(result.message)}[/]")
        self._redraw()

    def summary(self, outcome: ApplyOutcome) -> None:
        total = len(outcome.results)
        skipped = [r for r in outcome.results if r.skipped]
        failed = [r for r in outcome.failed if not r.skipped]
        done = total - len(skipped) - len(failed)
        style = "$success" if not failed and not skipped else "$warning"
        self._lines.append("")
        self._lines.append(f"[{style}]{done} of {total} done and verified.[/]")
        if failed:
            self._lines.append(
                f"[$error]{len(failed)} failed.[/] [$text-muted]Details are in Logs (6). "
                "Apply again to retry.[/]"
            )
        if skipped:
            self._lines.append(
                f"[$warning]{len(skipped)} skipped: they need administrator rights.[/]"
            )
        hint = RESTART_HINTS.get(outcome.restart)
        if hint:
            self._lines.append(f"[$warning]{escape(hint)}[/]")
        self._redraw()

    def _redraw(self) -> None:
        self.query_one("#apply-progress", Static).update("\n".join(self._lines))


# ── Backup ─────────────────────────────────────────────────────────────


class BackupView(StateView):
    def __init__(self, view: View) -> None:
        super().__init__(view)
        self._lines: list[str] = []

    def compose(self) -> ComposeResult:
        yield Static(self.view.title, classes="view-title")
        yield Card("Destination", id="bk-dest")
        yield Card("Backups", id="bk-list")
        yield Button("Back up now", id="backup-button", variant="primary", disabled=True)
        yield Static(id="bk-progress")
        yield Static(
            "[$text-muted]b backs up · v checks the newest backup · "
            "restore with 'AnniWin11 restore' in a terminal: it lists every file it "
            "would change and asks first.[/]",
            classes="notes",
        )

    def show(self, state: TuiState) -> None:
        self.query_one("#backup-button", Button).disabled = not state.can_back_up
        self.query_one("#backup-button", Button).label = (
            "Backing up …" if state.backing_up else "Back up now"
        )
        dest = self.query_one("#bk-dest", Card)
        listing = self.query_one("#bk-list", Card)
        if state.profile is None:
            dest.set_body(waiting_text(state) or "")
            listing.set_body("")
            return
        backup = state.profile.backup
        if backup is None:
            dest.set_body(
                "No \\[backup] section in the profile.\n[$text-muted]Run 'AnniWin11 backup init "
                "FOLDER' in a terminal (for example E:\\AnniBackup on an external drive) and "
                "add the lines it prints.[/]"
            )
            listing.set_body("")
            return
        if state.backup_error is not None:
            dest.set_body(f"[$warning]{escape(state.backup_error)}[/]")
            listing.set_body("[$text-muted]Connect the backup drive, then press r.[/]")
            return
        if state.backup_destination is None:
            dest.set_body("[$text-muted]Looking for the backup folder …[/]")
            listing.set_body("")
            return
        destination = state.backup_destination
        text = escape(str(destination.folder))
        if destination.moved:
            text += (
                f"\n[$warning]On another drive letter[/] [$text-muted](the profile says "
                f"{escape(backup.destination)}; marker and drive match)[/]"
            )
        text += (
            f"\n[$text-muted]{backup.format} · keeps {backup.keep} · "
            f"{len(backup.include) + len(backup.include_secrets)} app configs · "
            f"{len(backup.paths)} own paths[/]"
        )
        dest.set_body(text)
        listing.set_body(self.render_list(state))

    @staticmethod
    def render_list(state: TuiState) -> str:
        if not state.backups:
            return "[$text-muted]No backups yet.[/]"
        lines = []
        for info in reversed(state.backups):
            if info.manifest is None:
                lines.append(
                    f"{FAILED}  {escape(info.name)}  [$error]{escape(info.error or '')}[/]"
                )
                continue
            mark = OK if info.manifest.complete else MISSING
            note = "" if info.manifest.complete else "  [$warning]incomplete[/]"
            lines.append(
                f"{mark}  {escape(info.name)}  [$text-muted]{info.manifest.files} files · "
                f"{format_size(info.manifest.size)} · {info.layout}[/]{note}"
            )
        return "\n".join(lines)

    def note(self, text: str) -> None:
        self._lines.append(text)
        self.query_one("#bk-progress", Static).update("\n".join(self._lines[-8:]))

    def done(self, result: BackupResult) -> None:
        manifest = result.manifest
        self.note(
            f"{OK} {escape(result.name)}  [$text-muted]{manifest.files} files · "
            f"{format_size(manifest.size)} · checked[/]"
        )
        if manifest.problems:
            self.note(
                f"[$warning]{len(manifest.problems)} files could not be read; the backup is "
                "marked incomplete.[/] [$text-muted]Logs (6) lists them.[/]"
            )
        for name in result.removed:
            self.note(f"[$text-muted]Removed old backup {escape(name)} (keep limit)[/]")

    def verified(self, name: str, result: VerifyResult) -> None:
        if result.ok:
            self.note(f"{OK} {escape(name)}: all {result.checked} files match.")
        else:
            self.note(f"{FAILED} {escape(name)}: {len(result.problems)} problems")
            for problem in result.problems[:5]:
                self.note(f"   [$text-muted]{escape(problem)}[/]")


# ── Logs ───────────────────────────────────────────────────────────────


class LogsView(StateView):
    def compose(self) -> ComposeResult:
        yield Static(self.view.title, classes="view-title")
        yield Static(
            f"[$text-muted]This session, INFO and above. Full log: "
            f"{escape(str(app_paths(APP_NAME).logs))}[/]",
            classes="hint",
        )
        yield Log(id="log", highlight=False, auto_scroll=True)

    def write(self, line: str) -> None:
        self.query_one("#log", Log).write_line(line)


class LogForwarder(logging.Handler):
    """Copies log records into the Logs view (thread-safe)."""

    def __init__(self, view: LogsView) -> None:
        super().__init__(level=logging.INFO)
        self.view = view
        self.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
            if threading.current_thread() is threading.main_thread():
                self.view.write(line)
            else:
                self.view.app.call_from_thread(self.view.write, line)
        except Exception:  # never let logging break the interface
            self.handleError(record)


def build_view(view: View, windows: "WindowsInfo | None") -> StateView:
    if view.id == "overview":
        return OverviewView(view, windows)
    if view.id == "differences":
        return DifferencesView(view)
    if view.id == "plan":
        return PlanView(view)
    if view.id == "apply":
        return ApplyView(view)
    if view.id == "backup":
        return BackupView(view)
    if view.id == "logs":
        return LogsView(view)
    return ComingSoonView(view)
