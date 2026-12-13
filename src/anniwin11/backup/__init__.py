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

"""Backups of app configs and your own files to a local or external drive.

A backup destination is a folder prepared by ``AnniWin11 backup init``:
it holds a marker with a random id and the volume's serial number. A
backup only ever goes to a folder whose marker matches the profile, on
the drive it was prepared on, whatever letter that drive has today.
"""


class BackupError(RuntimeError):
    """A backup or restore cannot go ahead; the message says why."""


class DestinationError(BackupError):
    """The backup folder is missing, ambiguous or not the prepared one."""
