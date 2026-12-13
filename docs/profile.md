# Profile reference

A profile is one TOML file that describes how a PC should look. AnniWin11
compares the PC to it (`status`), shows what it would change (`plan`) and
changes it (`apply`). `capture` writes a profile from the current PC.

Default location: `%APPDATA%\AnniWin11\profile.toml`. Every command takes
`-p FILE` to use another one, so you can keep profiles anywhere: in a
dotfiles repository, on a USB stick, one per PC.

## Example

```toml
[profile]
name = "Desktop"

[apps]
install = [
  "Git.Git",
  "Microsoft.PowerShell",
  "Mozilla.Firefox",
  { id = "9WZDNCRFJ3PT", source = "msstore" },
]
ignore = ["Microsoft.Teams*", "Logitech.*"]

[settings]
enable = [
  "explorer.show-file-extensions",
  "taskbar.align-left",
  "theme.dark-mode",
]

[debloat]
remove = ["Microsoft.BingNews", "Clipchamp.Clipchamp"]
```

## `[profile]`

| Key | Type | Meaning |
|---|---|---|
| `name` | text | Shown in `status` and in the interface. Optional. |

## `[apps]`

| Key | Type | Meaning |
|---|---|---|
| `install` | list | Apps that must be installed. |
| `ignore` | list of patterns | Installed apps that are never reported as "not in the profile". |

### `install` entries

Each entry is either a **winget package id** as text, or a table with an
id and a source:

```toml
"Git.Git"                                    # from the winget source
{ id = "Git.Git", source = "winget" }        # the same, spelled out
{ id = "9WZDNCRFJ3PT", source = "msstore" }  # from the Microsoft Store
```

- Ids are the ones `winget search` and `winget export` show. They are not
  case-sensitive, and each may appear only once.
- Sources: `winget` (default) and `msstore`.

### `ignore` patterns

`*` matches any text, `?` one character; case is ignored. A shipped list
already hides runtimes and Windows components (Visual C++ and .NET
runtimes, UI frameworks, App Installer, Edge); see
`src/anniwin11/catalog/apps.toml`. Your patterns add to it.

A profile without apps in `install` does not manage apps at all: winget
is not asked and nothing is reported as "not in the profile".

## `[settings]`

| Key | Type | Meaning |
|---|---|---|
| `enable` | list of catalog ids | Windows settings that must be in effect. |

Each id names one entry of the shipped settings catalog
(`AnniWin11 catalog settings`, source: `src/anniwin11/catalog/settings.toml`).
An entry sets one or more registry values; it counts as applied only
when every value matches. Ids are not case-sensitive, a typo gets a
"did you mean" suggestion, and two entries that change the same value
(`taskbar.hide-search` and `taskbar.search-icon-only`) cannot both be
listed.

Some entries carry notes, shown by `catalog` and `plan`:

- **admin**: the value is machine-wide (`HKLM`). `apply` needs an
  elevated terminal for it; without one it is skipped and reported.
- **explorer / signout / reboot**: when the change becomes visible.
  `apply` says what to restart at the end.

Settings left out of the profile are not touched: AnniWin11 does not
switch a setting back.

## `[debloat]`

| Key | Type | Meaning |
|---|---|---|
| `remove` | list of package names | Preinstalled apps that must stay removed. |

Names come from the shipped debloat catalog (`AnniWin11 catalog debloat`,
source: `src/anniwin11/catalog/debloat.toml`). Removal is for the current
user (`Remove-AppxPackage`); a Windows feature update may bring an app
back, and the next `status` will show it. Apps outside the catalog cannot
be listed, so a profile can never remove something by accident.

## Risk and restore points

Every catalog entry is **low** or **medium** risk. Medium means: harder
to undo, or it may affect something you use (Phone Link, Xbox, Teams,
the telemetry level). When a plan contains a medium-risk change, `apply`
first creates a system restore point. If that fails (System Protection
off, no elevation), `apply` asks whether to continue; with `--yes` it
stops instead, unless `--no-restore-point` is given. Windows allows one
restore point per 24 hours; a recent one counts.

## What each command does with it

| Command | Changes the PC? | Result |
|---|---|---|
| `status` | no | Per area: apps **missing**, settings **not applied**, apps **still installed** that should be removed; with `--all` also what is in sync and apps not in the profile. Exit code 0 when nothing differs, 1 otherwise. |
| `plan` | no | Lists the changes `apply` would make, marked admin / risk / restart. |
| `apply` | yes, after asking | Installs, sets and removes, then checks everything again: a change counts as done only if the fresh check agrees. `-y` skips the question. |
| `capture` | no | Writes a profile with every installed winget / msstore app (minus the shipped ignore list), every catalog setting currently in effect, and every catalog app currently absent. |
| `catalog` | no | Lists the settings, removable apps and app configs with their risk and notes. |
| `backup` | no (writes to the backup drive) | Backs up `[backup]`, checks the copy, removes backups beyond `keep`. |
| `restore` | yes, after asking | Restores files from a backup; differing files are kept as `.anniwin11-old`. |

AnniWin11 never uninstalls an app you installed. An app that is installed
but not in the profile is only reported.

## `[backup]`

```toml
[backup]
destination = "E:\\AnniBackup"                 # prepared by 'AnniWin11 backup init'
id = "3f9c0e1a5b7d4c2e8f6a1b3c5d7e9f01"         # printed by backup init
format = "folder"                               # or "zip"
keep = 5                                        # dated backups to keep
include = ["git.config", "vscode.settings"]     # app configs from the catalog
include_secrets = ["ssh.keys"]                  # opt-in: keys and tokens
paths = ["%USERPROFILE%\\Documents\\Notes"]     # your own files and folders
```

| Key | Type | Meaning |
|---|---|---|
| `destination` | path | The folder `AnniWin11 backup init` prepared. Required. |
| `id` | text | The id `backup init` printed. Required. |
| `format` | `folder` / `zip` | Default `folder`. |
| `keep` | 1 to 100 | How many dated backups stay; default 5. |
| `include` | list of catalog ids | App configs (`AnniWin11 catalog backup`). |
| `include_secrets` | list of catalog ids | Entries marked secret (SSH keys, npm tokens). Listing one under `include` is an error, so a secret is never backed up by accident. |
| `paths` | list of paths | Files or folders of your own. Use `%USERPROFILE%`, `%APPDATA%` or `%LOCALAPPDATA%` so a restore on another PC or user name lands in the right place. |

### How the destination is found

The destination is a hint, the marker decides. `backup init` writes
`anniwin11-backup.json` into the folder: a random id and the serial
number of the volume. Before every backup, list, verify or restore,
AnniWin11 looks at the configured folder and the same folder on every
other drive letter. A folder counts only if its marker has the profile's
id and it sits on the volume it was prepared on.

- Found once: used (and if under another letter, AnniWin11 says so).
- Found twice (two clones plugged in): stops, names both.
- Found, but on another volume (the folder was copied): stops. If that
  drive really is your backup drive now, `backup init --adopt FOLDER`
  accepts it.
- Not found: stops and asks you to connect the drive.

`backup init` only prepares a new or empty folder, so backups never mix
with other files. Folders and files in it that are not AnniWin11 backups
with this id are never touched, not even by `keep`.

### Paths and missing files

Catalog paths that do not exist on a PC are recorded as missing and
skipped; that is not an error. A file that exists but cannot be read
(locked, no permission) is listed as a problem: the backup is kept but
marked incomplete, the command exits with 1, and older backups are not
removed. Symbolic links and junctions are never followed.

### Restore

`AnniWin11 restore` (newest backup), `restore NAME`, or `restore PATH` to
a backup folder or .zip directly. `--only ID` restricts it to entries
(catalog ids, or `paths` for your own). It lists every file first:
missing here (`+`), different (`~`, the current one is kept as
`<name>.anniwin11-old`), identical (left alone); then asks once.

## Later sections

None at the moment. A profile with a section AnniWin11 does not know is
rejected with a "did you mean" hint, so a typo never goes unnoticed.
