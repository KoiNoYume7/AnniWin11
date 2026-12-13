# AnniWin11

Describe how a Windows 11 PC should look, then make it so.

AnniWin11 keeps your setup in one readable profile: the apps you use, the
Windows settings you prefer, the bloat you never want to see, the configs
you back up. It compares the PC to that profile and closes the gap, on a
fresh install or any day after.

> **Status: 0.5.0, pre-alpha.** Apps, Windows settings, debloat and
> backups work end to end, from the command line or the terminal
> interface. Next: fresh-install bootstrap and a standalone .exe; see the
> [roadmap](ROADMAP.md).

## What it does

| | Command | |
|---|---|---|
| Capture | `AnniWin11 capture` | Write a profile from this PC. |
| Status | `AnniWin11 status` | Show what differs from the profile. |
| Plan | `AnniWin11 plan` | List the changes `apply` would make. |
| Apply | `AnniWin11 apply` | Make them, after showing the plan and asking once. |
| Catalog | `AnniWin11 catalog` | List the settings and removable apps a profile can use. |
| Backup | `AnniWin11 backup` / `restore` | App configs and folders to a local or external drive, checksummed and verified. |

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

## Quick start

```powershell
AnniWin11 capture          # write %APPDATA%\AnniWin11\profile.toml from this PC
notepad $env:APPDATA\AnniWin11\profile.toml   # review, trim, add apps
AnniWin11 status           # what differs?
AnniWin11 apply            # fix it (asks first)
```

On a new PC: copy your profile over, then `AnniWin11 apply -p profile.toml`.
The profile format is described in [docs/profile.md](docs/profile.md).

## Usage

```
AnniWin11 [tui] [-p FILE]        open the terminal interface
AnniWin11 capture [-o FILE] [--name NAME] [--force]
AnniWin11 status  [-p FILE] [--all]
AnniWin11 plan    [-p FILE]
AnniWin11 apply   [-p FILE] [--yes] [--no-restore-point]
AnniWin11 catalog [settings | debloat | backup]
AnniWin11 backup  [run | list | verify [NAME]] [-p FILE]
AnniWin11 backup  init FOLDER [--adopt]
AnniWin11 restore [NAME | PATH] [-p FILE] [--only ID]... [--yes]
AnniWin11 --help | --version | --verbose
```

Apps are installed with winget, silently, from the `winget` or `msstore`
source. AnniWin11 never uninstalls an app you installed; it only removes
the preinstalled apps you list under `[debloat]`.

Settings and debloat entries come from a shipped, documented catalog
(`AnniWin11 catalog`), never from free-form registry paths. Each entry
has a risk level: before any medium-risk change, `apply` makes a system
restore point and stops if it cannot (unless you say so). Settings for
the whole machine need an elevated terminal; without one they are
skipped and listed, everything else still runs.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Success; for `status`: nothing is missing |
| 1 | `status`: something differs; `apply`: an action failed or was skipped |
| 2 | Wrong usage, or a command that is not available yet |
| 3 | Profile or system problem (no profile, invalid profile, winget missing, no restore point with `--yes`) |
| 130 | Stopped with Ctrl+C |

### Keys

| Key | Action |
|---|---|
| `1` to `6` | Switch view |
| `r` | Check the PC against the profile again (also re-reads the profile) |
| `a` | Apply the plan (Plan and Apply views; asks first) |
| `t` | Differences: also show what is in sync |
| `F2` | Next colour palette |
| `F3` | Reload palette files from disk |
| `F4` | Show every colour of the current palette |
| `ctrl+p` | Command palette |
| `ctrl+q` | Quit |

## Backups

```powershell
AnniWin11 backup init E:\AnniBackup   # once: prepares the folder, prints the profile lines
AnniWin11 backup                      # make a backup (checked before it counts)
AnniWin11 backup list                 # what is there
AnniWin11 restore                     # restore the newest one (lists every file, asks first)
```

- **The right drive, every time.** `backup init` writes a marker with a
  random id and the drive's volume serial number. A backup only goes to a
  folder whose marker matches the profile, on that same drive; if the
  drive comes back under another letter, the same folder is found there.
  No match, or two matches, and nothing is written.
- **Plain folder or one .zip** (`format = "zip"`), each with a
  `manifest.json` holding a SHA-256 for every file. The .zip is a standard
  ZIP64 file: Explorer, 7-Zip or AnniZip can open it.
- **Checked twice.** Every new backup is read back and compared with its
  checksums before it counts; `backup verify` checks again any time.
- **Dated backups**, `keep = 5` by default. Older ones are removed only
  after a new complete backup exists, and only ones in this folder that
  carry its id.
- **Restore never destroys.** A file that differs from the backup is kept
  next to it as `<name>.anniwin11-old`; identical files are left alone;
  every restored file is checked against the manifest first.
- **Secrets stay out by default.** SSH keys and token files can only be
  backed up when listed under `include_secrets`: backups are not
  encrypted.

## Terminal interface

`AnniWin11` without a command opens it and checks the PC right away, in
the background (read-only: winget, registry, Store apps).

| View | Shows |
|---|---|
| Overview | The profile, a status line per area, whether the terminal is elevated |
| Differences | What is missing, not applied or still installed; apps not in the profile |
| Plan | Every change `apply` would make, marked admin / risk / restart |
| Apply | One button: confirm in a dialog, then live progress and the verified result |
| Backup | The backup folder, its backups; `b` backs up, `v` checks the newest |
| Logs | What AnniWin11 is doing, as it happens |

The confirm dialog has Cancel focused, so Enter alone never applies.
AnniWin11 refuses to quit while changes are being applied.

## Colour palettes

Colours are not part of AnniWin11's code. They come from palettes in the
shared `anni` package, for the interface and the command output alike.
You can add your own:

1. Press `F4` to see the current palette and the file it comes from.
2. Copy that file into `%APPDATA%\Anni\palettes\` and change the hex values
   (or the `name` to make a new palette).
3. Press `F3` to reload; `F2` to switch between palettes.

The chosen palette is remembered and shared by every Anni tool.

## Files

| What | Where |
|---|---|
| Your profile (default) | `%APPDATA%\AnniWin11\profile.toml` |
| Logs | `%LOCALAPPDATA%\AnniWin11\logs\` |
| Backups | The folder you prepared with `AnniWin11 backup init` |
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
