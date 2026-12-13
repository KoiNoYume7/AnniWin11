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
| `catalog` | no | Lists the settings and removable apps with their risk and notes. |

AnniWin11 never uninstalls an app you installed. An app that is installed
but not in the profile is only reported.

## Later sections

`[backup]` arrives in 0.5.0. Until then a profile containing it is
rejected with a message saying so, so a typo in a section name never goes
unnoticed.
