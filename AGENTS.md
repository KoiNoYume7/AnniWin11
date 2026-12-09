# AGENTS.md

Operating manual for AnniWin11. Read this before changing anything.

## What this is

A Python tool that describes how a Windows 11 PC should look (a TOML
profile) and closes the gap: capture, status, apply, backup / restore.
Rewritten from scratch in December 2026; the old PowerShell suite is gone
from the tree and lives only in git history. Design: `docs/ARCHITECTURE.md`.
Milestones: `ROADMAP.md`. Current version: 0.1.0 (foundation only, makes
no changes to the PC).

## Layout

```
src/anniwin11/
    cli.py            `AnniWin11` command; no subcommand -> TUI
    system/           the ONLY code that touches Windows
    tui/              Textual app, views, anniwin11.tcss
tests/                pytest; conftest isolates %APPDATA% / %LOCALAPPDATA%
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

## Gotchas

- `NO_COLOR=1` in the environment makes Textual render greyscale; that is
  correct behaviour, not a theme bug.
- A modal screen blocks app-level key bindings; forward them with
  `app.<action>` bindings on the screen (see `anni.tui.preview`).
- Textual's colour system may round a palette channel by one step;
  compare against `app.current_theme`, not generated CSS variables.
- Repo may warn "dubious ownership" when the Windows account differs from
  the repo owner: use `git -c safe.directory=...`, don't edit git config.
