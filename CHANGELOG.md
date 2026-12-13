# Changelog

All notable changes to AnniWin11 are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Versions before 0.1.0 of this rewrite (the PowerShell suite, v0.1 to
v0.8) are retired and live only in git history.

## [0.4.0] - Unreleased

The terminal interface works: everything the command line does, in views.

### Added

- The interface checks the PC against the profile as soon as it opens,
  in the background; `r` checks again and re-reads the profile.
- Overview: the profile, a status line per area (apps, settings, debloat),
  whether the terminal is elevated.
- Differences: what is missing, not applied or still installed, and apps
  not in the profile; `t` also shows what is in sync.
- Plan: every change with its admin, risk and restart marks, plus notes
  on skipped admin changes and the restore point.
- Apply: confirm in a dialog (Cancel focused, so Enter never applies),
  restore point first for medium-risk plans (asks if that fails), live
  progress, verified result, restart hint. Quitting is refused while
  changes are applied.
- Logs: this session's log lines as they happen.
- `AnniWin11 tui -p FILE` opens the interface on any profile.
- Profile and system problems (no profile, invalid profile, winget
  missing) show in the views instead of stopping the interface.

## [0.3.0] - 2026-12-13

Windows settings and debloat, on the same engine as apps.

### Added

- `[settings] enable` in the profile: Windows settings from a shipped,
  documented catalog of 18 tweaks (Explorer, taskbar, Start, dark mode,
  mouse, privacy, search, long paths). Each sets registry values and is
  verified by reading them back.
- `[debloat] remove`: 24 preinstalled apps (News, Weather, Clipchamp,
  Copilot, Xbox, Phone Link, ...) kept removed for the current user.
- Both catalogs reject unknown ids with a "did you mean" suggestion;
  settings that change the same value cannot be combined.
- `AnniWin11 catalog [settings|debloat]` lists every entry with its risk
  and notes.
- `capture` also records the catalog settings in effect and the catalog
  apps that are absent; entries are commented with their titles.
- Risk levels: a system restore point is made before medium-risk
  changes. If that fails, `apply` asks; with `--yes` it stops unless
  `--no-restore-point` is given.
- Machine-wide settings need an elevated terminal: without one they are
  marked in `plan`, skipped by `apply` and listed at the end.
- `apply` says whether Explorer, the session or Windows must restart.
- `status` reports each area in its own words (installed / applied /
  removed).

### Changed

- A profile that lists no apps no longer asks winget and no longer
  reports installed apps as "not in the profile".
- The Overview counts settings and debloat entries too.

## [0.2.0] - 2026-12-09

Apps: the first area that works end to end.

### Added

- Profiles: one TOML file (`%APPDATA%\AnniWin11\profile.toml` by default,
  `-p FILE` for any other) with `[profile]` and `[apps]`. Validation
  names the file, the entry and the problem; unknown sections and keys
  are rejected so typos never go unnoticed. Reference: `docs/profile.md`.
- `AnniWin11 capture`: writes a commented profile from the apps installed
  through winget and the Microsoft Store. Runtimes and Windows components
  are left out, using a shipped, documented catalog
  (`catalog/apps.toml`). Never overwrites a file without `--force`.
- `AnniWin11 status`: missing apps, and with `--all` installed apps and
  apps not in the profile. Exit code 1 when something is missing.
- `AnniWin11 plan`: the installs `apply` would run, without running them.
- `AnniWin11 apply`: shows the plan, asks once (or `--yes`), installs
  silently with winget, then checks the PC again. An install only counts
  as done when the app is really there afterwards; a failing app does not
  stop the others; restarts are reported.
- The engine (`inspect -> plan -> apply -> verify`) and the provider
  contract every later area (settings, debloat, backup) will follow.
- Command output in the colours of the current palette.
- Overview shows which profile was found and how many apps it lists.
- Defined exit codes (0, 1, 2, 3, 130).

### Changed

- Requires `anni` 0.2 (shared settings, palette console, UTF-8 output on
  legacy Windows code pages).

## [0.1.0] - 2026-12-09

Complete rewrite in Python. Foundation release: nothing changes the PC yet.

### Added

- `AnniWin11` command with `--version`, `--verbose` and `--help`. The
  commands on the roadmap (`status`, `plan`, `apply`, `capture`, `backup`,
  `restore`) are listed and say which release brings them.
- Terminal interface (Textual): top bar with Windows version and active
  palette, navigation for Overview, Differences, Plan, Apply, Backup and
  Logs, switchable with `1` to `6`.
- Windows 11 detection; the interface warns on other Windows versions.
- Theming through the shared `anni` package: palettes as TOML files,
  `F2` to switch, `F3` to reload edited files, `F4` to preview colours.
- Logging to `%LOCALAPPDATA%\AnniWin11\logs\`.
- Test suite (pytest, Textual pilot), `ruff`, `mypy --strict`, GitHub
  Actions CI on Windows.
- GPL-3.0-or-later license; every source file carries the license header,
  enforced by a test.

### Removed

- The whole PowerShell suite: `setup.bat`, `anni.bat`, `src/`, `modules/`,
  `lib/`, `profile/`, `config/`, `tools/` and their tests.
