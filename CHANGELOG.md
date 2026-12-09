# Changelog

All notable changes to AnniWin11 are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Versions before 0.1.0 of this rewrite (the PowerShell suite, v0.1 to
v0.8) are retired and live only in git history.

## [0.1.0] - Unreleased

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
