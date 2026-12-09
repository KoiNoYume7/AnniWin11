# AnniWin11

Describe how a Windows 11 PC should look, then make it so.

AnniWin11 keeps your setup in one readable profile: the apps you use, the
Windows settings you prefer, the bloat you never want to see, the configs
you back up. It compares the PC to that profile and closes the gap, on a
fresh install or any day after.

> **Status: 0.1.0, pre-alpha.** This release is the foundation: the
> command, the terminal interface and the theming. It does not change
> anything on your PC yet. See the [roadmap](ROADMAP.md) for what lands
> when.

## What it will do

| | Command | |
|---|---|---|
| Capture | `AnniWin11 capture` | Write a profile from this PC. |
| Status | `AnniWin11 status` | Show what differs from the profile. |
| Apply | `AnniWin11 apply` | Fix the differences, after showing the plan and asking once. |
| Backup | `AnniWin11 backup` / `restore` | App configs and folders to a local or external drive, checksummed. |

A fresh install is just `apply` on a new PC. Nothing is changed without a
plan you have seen, and every change is checked again afterwards.

## Install (development)

Requires Windows 11 and Python 3.11 or newer. AnniWin11 builds on the
shared [`anni`](../Anni) package, which is expected next to this folder.

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ..\Anni -e ".[dev]"
AnniWin11
```

A standalone `AnniWin11.exe` that needs no Python arrives with 0.6.0.

## Usage

```
AnniWin11              open the terminal interface
AnniWin11 --help       list the commands
AnniWin11 --version
```

### Keys

| Key | Action |
|---|---|
| `1` to `6` | Switch view |
| `F2` | Next colour palette |
| `F3` | Reload palette files from disk |
| `F4` | Show every colour of the current palette |
| `ctrl+p` | Command palette |
| `ctrl+q` | Quit |

## Colour palettes

Colours are not part of AnniWin11's code. They come from palettes in the
shared `anni` package, and you can add your own:

1. Press `F4` to see the current palette and the file it comes from.
2. Copy that file into `%APPDATA%\Anni\palettes\` and change the hex values
   (or the `name` to make a new palette).
3. Press `F3` to reload; `F2` to switch between palettes.

The chosen palette is remembered and shared by every Anni tool.

## Files

| What | Where |
|---|---|
| Logs | `%LOCALAPPDATA%\AnniWin11\logs\` |
| Shared settings, your palettes | `%APPDATA%\Anni\` |

AnniWin11 never writes into its own folder.

## Development

```powershell
ruff format .           # format
ruff check .            # lint
mypy                    # types (strict)
pytest                  # tests
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## License

Copyright (C) 2026 KoiNoYume7. Licensed under the
[GNU General Public License v3.0 or later](LICENSE).
