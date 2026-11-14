@{
    # =======================================================================
    #  setup.psd1  --  top-level control for an AnniWin11 v2 run
    #  Edit this to turn phases on/off and set global options.
    # =======================================================================

    # Which phases run, and in what order. A phase only runs if it is $true
    # here AND appears in PhaseOrder.
    Phases = @{
        Apps        = $true
        WinSettings = $true
        Debloat     = $true
        DevEnv      = $true
        Accounts    = $false   # optional: create the school standard account
        Backup      = $true
    }

    PhaseOrder = @('Apps', 'WinSettings', 'Debloat', 'DevEnv', 'Accounts', 'Backup')

    # Lowest log level shown on the console (file always gets everything).
    MinLogLevel = 'INFO'

    # Where the Backup phase writes an export of the configured state.
    Backup = @{
        # USB stick (Samsung Type-C, label KNY-21) — unified with v1's
        # backup_store.json target so both generations write to one place.
        LocalPath = 'D:\AnniWin11Backup'

        # Push archives to a remote host over SSH (e.g. the RPi4 on Tailscale).
        # Path is relative to the remote user's home directory.
        # Offsite target DISABLED: yme-04 (RPi4) is decommissioned -- archives
        # are written to LocalPath\backup-<stamp>\archives instead. Flip
        # Enabled to $true and update Host/KeyPath when a new server exists.
        Remote = @{
            Enabled = $false
            User    = 'akira'
            Host    = 'yme-04'            # Tailscale MagicDNS name
            Path    = 'backups/yme-02'
            # '~' stays literal in the psd1 (Import-PowerShellDataFile rejects
            # $env: interpolation); Get-BackupSshBase expands it at run time.
            KeyPath = '~/.ssh/anni_backup_ed25519'                # tools/Deploy-BackupKey.ps1
        }

        # File-level backup: each source tree is streamed as tar.gz to Remote.
        # Exclude patterns match a path SEGMENT at any depth, so 'node_modules'
        # removes every node_modules dir and '*.bak' removes AnniAudio.bak etc.
        Sources = @(
            @{
                Path    = 'C:\MyFolder'
                Exclude = @('*.bak', 'node_modules', 'build', 'bin', 'obj',
                            'dist', 'out', '__pycache__', 'target', '.venv')
            }
        )
    }
}
