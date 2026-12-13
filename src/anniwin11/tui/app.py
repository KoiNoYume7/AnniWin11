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

"""The AnniWin11 terminal interface.

A top bar, a navigation list on the left and one view at a time on the
right. Colours come only from the active Anni palette (see ``anni.tui``),
so ``F2`` restyles the whole interface.

Checking and applying run in worker threads; their results come back to
the interface thread and every view renders the shared :class:`TuiState`.
"""

import logging
import platform
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from anni.tui import AnniApp
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal
from textual.markup import escape
from textual.theme import Theme
from textual.widgets import Button, ContentSwitcher, Footer, OptionList, Static
from textual.widgets.option_list import Option

from .. import APP_NAME, __version__
from ..backup import BackupError
from ..backup.destination import Destination, resolve
from ..backup.store import (
    BackupInfo,
    BackupResult,
    VerifyResult,
    list_backups,
    make_backup,
    verify_backup,
)
from ..engine import Engine
from ..models import Action, ActionResult, ApplyOutcome, Plan, Report
from ..profile import Profile, ProfileError, default_profile_path, load_profile
from ..system.drives import Drives
from ..system.restore_point import RestorePointResult
from ..system.windows import WindowsInfo, detect
from .dialogs import ConfirmDialog
from .state import TuiState
from .views import (
    VIEWS,
    ApplyView,
    BackupView,
    DifferencesView,
    LogForwarder,
    LogsView,
    StateView,
    build_view,
)

log = logging.getLogger(__name__)

EngineFactory = Callable[[], Engine]
DrivesFactory = Callable[[], Drives]


def _default_engine() -> Engine:
    from ..cli import build_engine

    return build_engine()


def _default_drives() -> Drives:
    from ..cli import build_drives

    return build_drives()


class AnniWin11App(AnniApp):
    TITLE = APP_NAME
    SUB_TITLE = f"v{__version__}"
    CSS_PATH = "anniwin11.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [
        *AnniApp.BINDINGS,
        *(Binding(view.key, f"show_view('{view.id}')", view.title, show=False) for view in VIEWS),
        Binding("r", "check", "Check again"),
        Binding("a", "apply", "Apply"),
        Binding("t", "toggle_in_sync", "In sync"),
        Binding("b", "back_up", "Back up"),
        Binding("v", "verify_backup", "Verify"),
    ]

    def __init__(
        self,
        *,
        windows: WindowsInfo | None = None,
        profile_path: Path | None = None,
        engine_factory: EngineFactory | None = None,
        drives_factory: DrivesFactory | None = None,
        check_on_start: bool = True,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.windows = windows if windows is not None else detect()
        self.state = TuiState(profile_path=profile_path or default_profile_path())
        self._engine_factory = engine_factory or _default_engine
        self._drives_factory = drives_factory or _default_drives
        self._engine: Engine | None = None
        self._check_on_start = check_on_start
        self._log_handler: LogForwarder | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(f"[b]{APP_NAME}[/b] [dim]v{__version__}[/dim]", id="brand")
            yield Static(self._machine_label(), id="machine")
            yield Static(id="palette-name")
        with Horizontal(id="body"):
            yield OptionList(
                *(Option(f" {view.key}  {view.title}", id=view.id) for view in VIEWS),
                id="nav",
            )
            with ContentSwitcher(initial=VIEWS[0].id, id="views"):
                for view in VIEWS:
                    yield build_view(view, self.windows)
        yield Footer()

    def on_mount(self) -> None:
        super().on_mount()
        self.theme_changed_signal.subscribe(self, self._show_palette_name)
        self._show_palette_name(self.current_theme)
        nav = self.query_one("#nav", OptionList)
        nav.highlighted = 0
        nav.focus()

        self._log_handler = LogForwarder(self.query_one(LogsView))
        package_log = logging.getLogger("anniwin11")
        package_log.addHandler(self._log_handler)
        if package_log.getEffectiveLevel() > logging.INFO:
            package_log.setLevel(logging.INFO)  # logging not set up (tests, embedding)

        self._render_state()
        if self._check_on_start:
            self.action_check()

    def on_unmount(self) -> None:
        if self._log_handler is not None:
            logging.getLogger("anniwin11").removeHandler(self._log_handler)

    # ── navigation ──────────────────────────────────────────────────────

    @property
    def current_view(self) -> str | None:
        return self.query_one("#views", ContentSwitcher).current

    def action_show_view(self, view_id: str) -> None:
        self.query_one("#views", ContentSwitcher).current = view_id
        nav = self.query_one("#nav", OptionList)
        index = nav.get_option_index(view_id)
        if nav.highlighted != index:
            nav.highlighted = index
        self.refresh_bindings()

    @on(OptionList.OptionHighlighted, "#nav")
    def _nav_moved(self, event: OptionList.OptionHighlighted) -> None:
        if event.option.id is not None:
            self.query_one("#views", ContentSwitcher).current = event.option.id
            self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Show each key only where it does something."""
        if action == "check":
            return not self.state.busy
        if action == "apply":
            if self.current_view not in ("plan", "apply"):
                return False
            return True if self.state.can_apply else None  # None: shown, disabled
        if action == "toggle_in_sync":
            return self.current_view == "differences"
        if action == "back_up":
            if self.current_view != "backup":
                return False
            return True if self.state.can_back_up else None
        if action == "verify_backup":
            if self.current_view != "backup":
                return False
            return True if self.state.backups and not self.state.busy else None
        return True

    # ── state ───────────────────────────────────────────────────────────

    def _render_state(self) -> None:
        for view in self.query(StateView):
            view.show(self.state)
        self.refresh_bindings()

    def _engine_now(self) -> Engine:
        if self._engine is None:
            self._engine = self._engine_factory()
        return self._engine

    # ── checking ────────────────────────────────────────────────────────

    def action_check(self) -> None:
        if self.state.busy:
            return
        self.state.checking = True
        self._render_state()
        self._check_worker()

    @work(thread=True, exclusive=True, group="check", exit_on_error=False)
    def _check_worker(self) -> None:
        path = self.state.profile_path
        if not path.exists():
            self.call_from_thread(self._checked, None, None, None, None, missing=True)
            return
        try:
            profile = load_profile(path)
        except ProfileError as error:
            self.call_from_thread(self._checked, None, None, None, str(error))
            return
        self._find_backups(profile)
        try:
            engine = self._engine_now()
            log.info("checking this PC against %s", path)
            report = engine.inspect(profile)
            plan = engine.plan(profile, report)
        except Exception as error:  # system problems: show them, keep running
            log.exception("check failed")
            self.call_from_thread(self._checked, profile, None, None, f"Could not check: {error}")
            return
        self.call_from_thread(self._checked, profile, report, plan, None)

    def _checked(
        self,
        profile: Profile | None,
        report: Report | None,
        plan: Plan | None,
        error: str | None,
        *,
        missing: bool = False,
    ) -> None:
        state = self.state
        state.checking = False
        state.profile = profile
        state.profile_missing = missing
        state.error = error
        state.report = report
        state.plan = plan
        state.checked_at = datetime.now() if report is not None else None
        if self._engine is not None:
            state.elevated = self._engine.elevated
            state.skipped = self._engine.skipped_for_admin(plan) if plan else ()
        if report is not None and plan is not None:
            log.info(
                "check done: %d differences, %d changes planned", len(report.missing), len(plan)
            )
        self._render_state()

    def _find_backups(self, profile: Profile) -> None:
        """Runs in the check worker: locate the backup folder and list its backups."""
        destination: Destination | None = None
        backups: list[BackupInfo] = []
        error: str | None = None
        if profile.backup is not None:
            try:
                destination = resolve(profile.backup, self._drives_factory())
                backups = list_backups(destination.folder, destination.marker.id)
            except (BackupError, OSError) as problem:
                error = str(problem)
        self.call_from_thread(self._backups_found, destination, tuple(backups), error)

    def _backups_found(
        self,
        destination: Destination | None,
        backups: tuple[BackupInfo, ...],
        error: str | None,
    ) -> None:
        self.state.backup_destination = destination
        self.state.backups = backups
        self.state.backup_error = error
        self._render_state()

    # ── backing up ──────────────────────────────────────────────────────

    def action_back_up(self) -> None:
        if not self.state.can_back_up:
            return
        self.state.backing_up = True
        self.query_one(BackupView).note("[$text-muted]Backing up …[/]")
        self._render_state()
        self._backup_worker()

    @on(Button.Pressed, "#backup-button")
    def _backup_button(self) -> None:
        self.action_back_up()

    @work(thread=True, exclusive=True, group="backup", exit_on_error=False)
    def _backup_worker(self) -> None:
        state = self.state
        assert state.profile is not None and state.profile.backup is not None
        assert state.backup_destination is not None
        backup, destination = state.profile.backup, state.backup_destination
        view = self.query_one(BackupView)
        last = [0.0]

        def progress(done: int, total: int, what: str) -> None:
            import time

            now = time.monotonic()
            if now - last[0] > 0.25 or done == total:
                last[0] = now
                self.call_from_thread(view.note, f"[$text-muted]{done}/{total} {escape(what)}[/]")

        try:
            log.info("backing up to %s", destination.folder)
            result = make_backup(backup, destination, computer=platform.node(), progress=progress)
            for problem in result.manifest.problems:
                log.warning("not backed up: %s", problem)
            backups = list_backups(destination.folder, destination.marker.id)
        except (BackupError, OSError) as error:
            log.error("backup failed: %s", error)
            self.call_from_thread(self._backup_failed, str(error))
            return
        log.info("backup %s done: %d files", result.name, result.manifest.files)
        self.call_from_thread(self._backed_up, result, tuple(backups))

    def _backed_up(self, result: BackupResult, backups: tuple[BackupInfo, ...]) -> None:
        self.query_one(BackupView).done(result)
        self.state.backing_up = False
        self.state.backups = backups
        self._render_state()

    def _backup_failed(self, message: str) -> None:
        self.query_one(BackupView).note(f"[$error]Backup failed:[/] {escape(message)}")
        self.state.backing_up = False
        self._render_state()

    def action_verify_backup(self) -> None:
        if self.state.busy or not self.state.backups:
            return
        newest = self.state.backups[-1]
        self.state.backing_up = True
        self.query_one(BackupView).note(f"[$text-muted]Checking {escape(newest.name)} …[/]")
        self._render_state()
        self._verify_worker(newest)

    @work(thread=True, exclusive=True, group="backup", exit_on_error=False)
    def _verify_worker(self, info: BackupInfo) -> None:
        try:
            result = verify_backup(info.path)
        except (BackupError, OSError) as error:
            self.call_from_thread(self._backup_failed, str(error))
            return
        log.info(
            "verified %s: %d files, %d problems", info.name, result.checked, len(result.problems)
        )
        self.call_from_thread(self._verified, info.name, result)

    def _verified(self, name: str, result: VerifyResult) -> None:
        self.query_one(BackupView).verified(name, result)
        self.state.backing_up = False
        self._render_state()

    # ── applying ────────────────────────────────────────────────────────

    def action_apply(self) -> None:
        state = self.state
        if not state.can_apply or state.plan is None:
            return
        count = len(state.plan)
        lines = [f"AnniWin11 will make {count} {'change' if count == 1 else 'changes'} to this PC."]
        if state.skipped:
            lines.append(
                f"[$warning]{len(state.skipped)} will be skipped: "
                "they need administrator rights.[/]"
            )
        if state.plan.risky:
            lines.append("A system restore point is made first.")
        lines.append(
            "[$text-muted]Every change is checked afterwards. This cannot be undone here.[/]"
        )
        self.push_screen(
            ConfirmDialog("Apply the plan?", "\n".join(lines), yes=f"Apply {count}"),
            self._apply_confirmed,
        )

    @on(Button.Pressed, "#apply-button")
    def _apply_button(self) -> None:
        self.action_apply()

    def _apply_confirmed(self, yes: bool | None) -> None:
        if not yes or not self.state.can_apply or self.state.plan is None:
            return
        self.state.applying = True
        self._render_state()
        self.action_show_view("apply")
        apply_view = self.query_one(ApplyView)
        apply_view.begin()
        if self.state.plan.risky:
            apply_view.note("[$text-muted]Creating a system restore point …[/]")
            self._restore_point_worker()
        else:
            self._apply_worker()

    @work(thread=True, exclusive=True, group="apply", exit_on_error=False)
    def _restore_point_worker(self) -> None:
        try:
            result = self._engine_now().create_restore_point()
        except Exception as error:
            log.exception("restore point failed")
            result = RestorePointResult(False, str(error))
        self.call_from_thread(self._restore_point_done, result)

    def _restore_point_done(self, result: RestorePointResult) -> None:
        apply_view = self.query_one(ApplyView)
        if result.ok:
            apply_view.note(f"[$success]✓[/] [$text-muted]{escape(result.message)}[/]")
            self._apply_worker()
            return
        apply_view.note(f"[$warning]Could not create a restore point:[/] {escape(result.message)}")
        self.push_screen(
            ConfirmDialog(
                "Continue without a restore point?",
                "Medium-risk changes are planned and no restore point could be made.\n"
                f"[$text-muted]{escape(result.message)}[/]",
                yes="Continue",
            ),
            self._continue_without_restore_point,
        )

    def _continue_without_restore_point(self, yes: bool | None) -> None:
        if yes:
            self._apply_worker()
            return
        self.query_one(ApplyView).note("[$text-muted]Nothing changed.[/]")
        self.state.applying = False
        self._render_state()

    @work(thread=True, exclusive=True, group="apply", exit_on_error=False)
    def _apply_worker(self) -> None:
        state = self.state
        assert state.profile is not None and state.plan is not None
        profile, plan = state.profile, state.plan
        apply_view = self.query_one(ApplyView)

        def progress(index: int, action: Action, result: ActionResult | None) -> None:
            if result is None:
                self.call_from_thread(apply_view.started, index, len(plan), action)
            else:
                self.call_from_thread(apply_view.finished, result)

        try:
            engine = self._engine_now()
            outcome = engine.apply(profile, plan, progress)
            next_plan = engine.plan(profile, outcome.report)
        except Exception as error:
            log.exception("apply failed")
            self.call_from_thread(self._apply_failed, str(error))
            return
        self.call_from_thread(self._applied, outcome, next_plan)

    def _applied(self, outcome: ApplyOutcome, next_plan: Plan) -> None:
        self.query_one(ApplyView).summary(outcome)
        state = self.state
        state.applying = False
        state.report = outcome.report
        state.plan = next_plan
        state.checked_at = datetime.now()
        if self._engine is not None:
            state.skipped = self._engine.skipped_for_admin(next_plan)
        self._render_state()

    def _apply_failed(self, message: str) -> None:
        self.query_one(ApplyView).note(f"[$error]Apply stopped:[/] {escape(message)}")
        self.state.applying = False
        self._render_state()
        self.action_check()

    # ── other keys ──────────────────────────────────────────────────────

    def action_toggle_in_sync(self) -> None:
        view = self.query_one(DifferencesView)
        view.show_all = not view.show_all
        view.show(self.state)

    async def action_quit(self) -> None:
        if self.state.applying or self.state.backing_up:
            self.notify(
                "AnniWin11 is still applying or backing up. It can close once that is done.",
                severity="warning",
            )
            return
        await super().action_quit()

    # ── top bar ─────────────────────────────────────────────────────────

    def _machine_label(self) -> str:
        if self.windows is None:
            return "[$warning]Not running on Windows[/]"
        if not self.windows.is_windows_11:
            return f"[$warning]{self.windows.label}[/]"
        return self.windows.label

    def _show_palette_name(self, theme: Theme) -> None:
        palette = self.palettes.get(theme.name)
        title = palette.title if palette else theme.name
        self.query_one("#palette-name", Static).update(f"◐ {title}")


def main() -> None:
    AnniWin11App().run()
