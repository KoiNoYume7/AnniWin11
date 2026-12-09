# Changelog

All notable changes to AnniWin11 are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Versions before 0.1.0 of this rewrite (the PowerShell suite, v0.1 to
v0.8) are retired and live only in git history.

## [0.2.0] - Unreleased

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
