# AGENTS.md

Operating manual for AnniWin11. Read this before changing anything.

## What this is

A Python tool that describes how a Windows 11 PC should look (a TOML
profile) and closes the gap: capture, status, apply, backup / restore.
Rewritten from scratch in December 2026; the old PowerShell suite is gone
from the tree and lives only in git history. Design: `docs/ARCHITECTURE.md`.
Milestones: `ROADMAP.md`. Current version: 0.5.0 (apps via winget, Windows
settings via the registry, debloat via AppX, backup / restore; TUI). Profile format: `docs/profile.md`.

## Layout

```
src/anniwin11/
    cli.py            `AnniWin11` command; no subcommand -> TUI; exit codes
    output.py         CLI rendering (named palette styles only)
    models.py         Status, ItemState, Report, Action, Plan, results
    profile.py        load / validate / render TOML profiles
    engine.py         inspect -> plan -> apply -> verify across providers
    providers/        base.py (contract), apps.py, settings.py, debloat.py
    backup/           destination (marker), manifest, store, restore
    catalog/          shipped data: apps.toml (capture ignore list),
                      settings.toml (tweaks), debloat.toml (removable apps),
                      backup.toml (app configs)
    system/           the ONLY code that touches Windows: winget, registry,
                      appx + restore_point (via powershell.py), drives,
                      windows
    tui/              Textual app (workers: check, restore point, apply),
                      state.py (TuiState), views.py, dialogs.py, anniwin11.tcss
tests/                pytest; conftest isolates %APPDATA% / %LOCALAPPDATA%;
                      fakes.py has FakeWinget, FakeRegistry, FakeAppx,
                      FakeRestorePoints, FakeDrives, used instead of the
                      real ones
```

Shared code lives in the sibling repo `..\Anni` (package `anni`):
palettes, `AnniApp` theming base class, palette preview, paths, logging.
Anything a second Anni project could use belongs there, not here.

## Run / verify

```powershell
.venv\Scripts\Activate.ps1
pip install -e ..\Anni -e ".[dev]"   # once
AnniWin11                            # TUI
ruff format . ; ruff check . ; mypy ; pytest
```

## Rules

- The user reviews every version before committing. **Do not commit,
  tag or push** unless asked.
- Only `anniwin11/system/` may import Windows-specific modules or run
  external programs. Everything else is pure and tested with fakes.
- No hex colours in `.py` or `.tcss` files. Use Textual theme variables;
  palettes live in `anni/palettes/*.toml`.
- Every `.py`, `.tcss`, `.toml` (under `src/`) and `.ps1` file starts
  with the GPL-3.0 header naming KoiNoYume7. `tests/test_headers.py`
  enforces it.
- Nothing writes into the repository at runtime: logs and state go to
  `%LOCALAPPDATA%\AnniWin11\`, shared settings to `%APPDATA%\Anni\`.
- `mypy --strict`, `ruff`, `pytest` must pass before a version is done.
- SemVer, Keep a Changelog, conventional commit prefixes.

## Adding an area (settings, debloat, ...)

Implement `providers.base.Provider` (`capture`, `inspect`, `plan`,
`apply`), put shipped data in `catalog/`, Windows access in `system/`
behind a Protocol with a fake in `tests/fakes.py`, register the provider
in `cli.build_engine`, extend `profile.py` and `docs/profile.md`. The
engine verifies every action by inspecting again; never report success
from the action's own result alone.

## Gotchas

- Catalog entries are data checked by `tests/test_catalog.py`: titles
  capitalised, descriptions end with a full stop, two settings may share
  a registry value only if listed as a known conflict.
- TUI views never call the engine: the app runs it in thread workers,
  stores results in `TuiState` and calls `show(state)` on every view.
  Tests pass `engine_factory=` with fakes; never let a TUI test build
  the real engine.
- Backups must never be written anywhere but a folder whose marker id and
  volume serial match (`backup.destination.resolve`). Never weaken that,
  never auto-create a destination, never delete anything in it that is
  not a backup carrying its id. Tests use `FakeDrives` with tmp folders.
- Backup tests set `USERPROFILE` to a tmp folder; never back up or
  restore real user files in tests.
- Don't name a widget method `_render`: it overrides Textual's own.
- Admin-only actions (HKLM settings) are skipped, not failed, in a
  non-elevated process; the engine marks them `skipped`.

- Never run `AnniWin11 apply` against the real machine to test: it
  installs software, writes the registry and removes apps. Use the fakes; `capture`, `status` and `plan` are
  read-only and safe.
- Rich treats `[...]` as markup: escape user text with `rich.markup.escape`
  and write a literal bracket as `\[` in the markup (`"\\["` in Python
  source). Textual `Static` likewise: use `markup=False` for text that may
  contain brackets (profile errors).
- `NO_COLOR=1` in the environment makes Textual render greyscale; that is
  correct behaviour, not a theme bug.
- A modal screen blocks app-level key bindings; forward them with
  `app.<action>` bindings on the screen (see `anni.tui.preview`).
- Textual's colour system may round a palette channel by one step;
  compare against `app.current_theme`, not generated CSS variables.
- Repo may warn "dubious ownership" when the Windows account differs from
  the repo owner: use `git -c safe.directory=...`, don't edit git config.
