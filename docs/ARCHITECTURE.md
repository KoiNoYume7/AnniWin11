# Architecture

## Idea

A **profile** describes how a Windows 11 machine should look. AnniWin11
compares the machine to it and closes the gap.

| Job | Command | How it works |
|---|---|---|
| Capture | `AnniWin11 capture` | Scan this PC and write a profile from it. |
| Sync | `AnniWin11 status`, `AnniWin11 apply` | Show what differs from the profile, then fix it. |
| Fresh install | `AnniWin11 apply` on a new PC | The same sync, starting from a bare machine. No separate code path. |
| Backup / restore | `AnniWin11 backup`, `AnniWin11 restore` | Copy app configs and chosen folders to a local or external drive, with a manifest and checksums. |

Because a fresh install is a sync from an empty machine, there is one
engine to make reliable instead of several.

## Principles

1. **One entry point.** `AnniWin11` with a subcommand is the CLI;
   without one it opens the Textual TUI. `install.ps1` only exists to get
   the tool onto a fresh machine.
2. **Nothing changes without asking.** `status` and `plan` never write.
   `apply` shows the full plan and asks once.
3. **Pure core, thin system layer.** Everything that touches Windows
   (winget, registry, AppX, services, scheduled tasks, elevation) lives
   behind small interfaces in `anniwin11/system/`. The core works on data
   only, so it is tested with in-memory fakes on any machine, without
   admin rights.
4. **Every change is verified.** An action counts as done only once a
   fresh check of the machine confirms it.
5. **Resumable.** A journal records every step, so a reboot, crash or
   Ctrl+C continues where it stopped.
6. **Tweaks are data.** Windows settings and debloat entries live in a
   shipped catalog (id, description, registry values, risk, reversible or
   not). A profile only lists catalog ids, so people can review and extend
   the catalog without reading Python.
7. **Nothing written into the repository at runtime.** Logs, state and
   journals go to `%LOCALAPPDATA%\AnniWin11\`. Profiles live wherever the
   user keeps them.

## Profile format

One human-editable TOML file, validated with readable error messages.

```toml
[profile]
name = "Desktop"

[apps]
install = [
  "Microsoft.PowerShell",
  "Git.Git",
  { id = "9NKSQGP7F2NH", source = "msstore" },
]

[settings]
enable = ["explorer.show-file-extensions", "taskbar.align-left"]

[debloat]
remove = ["Microsoft.BingNews"]

[backup]
destination = "E:\\AnniBackup"
id = "3f9c0e1a5b7d4c2e8f6a1b3c5d7e9f01"
include = ["git.config", "vscode.settings"]
paths = ["%USERPROFILE%\\Documents\\Notes"]
```

## Layout

```
src/anniwin11/
    cli.py             argparse front-end; no subcommand opens the TUI
    output.py          how the CLI presents reports, plans, results
    models.py          Status, ItemState, Report, Action, Plan, ApplyOutcome
    profile.py         load, validate, write TOML profiles
    engine.py          inspect -> plan -> apply -> verify
    journal.py         resumable step log                         (0.6)
    providers/         one per area, same contract (base.Provider):
        capture() -> profile section filled from the machine
        inspect() -> item statuses (ok / missing / extra)
        plan()    -> actions for the missing items
        apply()   -> one action; the engine verifies it by inspecting again
        apps.py            winget / msstore
        settings.py        registry values from catalog/settings.toml
        debloat.py         AppX packages from catalog/debloat.toml
    catalog/           shipped data: apps.toml, settings.toml, debloat.toml
    backup/            not a provider: backups are snapshots, not a desired state
        destination.py     marker + volume serial; finds the folder on any letter
        manifest.py        manifest.json, SHA-256 per file, path safety
        store.py           scan, write (folder / zip), read back, list, prune
        restore.py         plan, verified copy, keep .anniwin11-old
    system/            the only code that touches Windows
        winget.py          `winget export` JSON + silent installs
        registry.py        winreg, 64-bit view
        powershell.py      Windows PowerShell 5.1 runner
        appx.py            Get-AppxPackage / Remove-AppxPackage
        restore_point.py   Checkpoint-Computer
        drives.py          drive letters, volume serials (no 'insert disk' popups)
        windows.py         version detection, elevation check
    tui/               Textual app, views, stylesheet
        app.py             state + workers (check, restore point, apply)
        state.py           TuiState, what every view renders
        views.py           Overview, Differences, Plan, Apply, Logs
        dialogs.py         confirm dialog
tests/                 pytest; fakes for every system interface
```

## The shared `anni` package

Lives in `..\Anni`, imported as `anni`. AnniWin11 uses:

- `anni.palette`: colour palettes as plain TOML files, one per palette.
  Changing a colour means editing one hex value in one file.
- `anni.tui`: `AnniApp`, a Textual `App` base class that registers every
  palette as a theme, remembers the last one used, and cycles through
  them with `F2`. Stylesheets refer only to theme variables, never to hex
  values, so a palette change restyles everything.
- `anni.paths`: per-app folders under `%LOCALAPPDATA%`.
- `anni.log`: logging set up the same way in every Anni tool.

## Quality bar

- Python 3.11+, Textual, `tomllib` / `tomli-w`.
- `ruff` (lint and format), `mypy --strict`, `pytest` with
  `pytest-asyncio`; Textual views tested with `App.run_test()`.
- GitHub Actions on `windows-latest` runs all three on every push.
- Every source file carries the GPL-3.0 header; a test enforces it.
- Keep a Changelog, SemVer, conventional commits.
