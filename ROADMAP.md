# Roadmap

AnniWin11 is being rebuilt from scratch as a Python package
(see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)). The old PowerShell
suite (v0.1 to v0.8) is retired; it remains in git history.

Versioning follows [SemVer](https://semver.org). Every `0.x` release is
alpha. Each milestone below is one version and ends in something that
works and is tested. Each version is reviewed before it is committed.

| Version | Milestone | Done when |
|---|---|---|
| 0.1.0 ✓ | Foundation | Shared `anni` package (palettes, Textual theme, logging, app paths). AnniWin11 package skeleton, `AnniWin11` command, TUI shell with live theme switching, lint + types + tests + CI, GPL-3.0 headers enforced by a test. |
| 0.2.0 ✓ | Apps | `AnniWin11 capture` writes the `[apps]` profile section from this PC; `status` lists missing apps; `apply` installs them with winget and verifies each one. |
| 0.3.0 ✓ | Settings + debloat | Shipped catalog of documented tweaks; capture / status / apply for both; restore point before risky actions. |
| 0.4.0 ✓ | TUI | Overview, Differences, Plan, Apply and Logs views working on 0.2 and 0.3. |
| **0.5.0** | Backup / restore | Local or external drive target, manifest with SHA-256, verify, restore; shown in the TUI. |
| 0.6.0 | Fresh install | `install.ps1` bootstrap, elevation, journal-based resume across reboots, standalone `AnniWin11.exe` release, tested in Windows Sandbox. **First public release.** |
| 1.0.0 | Stable | Used on real machines without surprises; profile format frozen. |

Later, unscheduled: development environment (git identity, SSH keys, WSL),
more catalog entries, more backup targets.

## Shared foundation

Code that more than one Anni project needs lives in the `anni` package
(`..\Anni`): colour palettes and the Textual theme, shared widgets,
logging, application folders. AnniWin11 is its first consumer; AnniZip
and the new AnniAudio TUI are meant to move onto it.
