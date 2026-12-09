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

## What each command does with it

| Command | Changes the PC? | Result |
|---|---|---|
| `status` | no | Lists apps that are **missing**; with `--all` also those **installed** and those **not in the profile**. Exit code 0 when nothing is missing, 1 otherwise. |
| `plan` | no | Lists the installs `apply` would run. |
| `apply` | yes, after asking | Installs every missing app with winget (silently), then checks again: an app counts as done only if it is really installed afterwards. `-y` skips the question. |
| `capture` | no | Writes a profile with every installed app from the winget and msstore sources, minus the shipped ignore list. |

AnniWin11 never uninstalls anything. An app that is installed but not in
the profile is only reported.

## Later sections

`[settings]` and `[debloat]` arrive in 0.3.0, `[backup]` in 0.5.0. Until
then a profile containing them is rejected with a message saying so, so a
typo in a section name never goes unnoticed.
