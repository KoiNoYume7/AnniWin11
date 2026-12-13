# AnniWin11 - declarative Windows 11 setup, sync and backup
# Copyright (C) 2026 KoiNoYume7
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Running Windows PowerShell 5.1 for the few things only it does well.

PowerShell 7's AppX module is unreliable, and restore points need the
built-in ``Checkpoint-Computer``; both are always present in Windows
PowerShell 5.1, which ships with every Windows 11.
"""

import logging
import subprocess
from dataclasses import dataclass

log = logging.getLogger(__name__)

EXECUTABLE = "powershell.exe"


class PowerShellError(RuntimeError):
    """PowerShell could not be started or did not finish."""


@dataclass(frozen=True)
class ScriptResult:
    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    @property
    def error_line(self) -> str:
        """The most useful line of the error output, for one-line messages."""
        for line in self.stderr.splitlines():
            text = line.strip()
            if text and not text.startswith(
                ("At line:", "+", "CategoryInfo", "FullyQualifiedErrorId")
            ):
                return text.removeprefix("Exception: ")
        return self.stdout.strip().splitlines()[-1] if self.stdout.strip() else "no output"


def run_script(script: str, timeout: float = 300) -> ScriptResult:
    """Run ``script`` in Windows PowerShell 5.1 without profile or prompts."""
    command = [
        EXECUTABLE,
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        "$ProgressPreference = 'SilentlyContinue'; $ErrorActionPreference = 'Stop'; " + script,
    ]
    log.debug("powershell: %s", script)
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise PowerShellError(f"PowerShell did not finish within {timeout:.0f} s") from error
    except OSError as error:
        raise PowerShellError(f"could not start PowerShell: {error}") from error
    result = ScriptResult(completed.returncode, completed.stdout, completed.stderr)
    log.debug("powershell exit %s\n%s%s", result.exit_code, result.stdout, result.stderr)
    return result
