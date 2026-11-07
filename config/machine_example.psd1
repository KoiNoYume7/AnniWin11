# ============================================================================
#  machine_example.psd1  --  TEMPLATE for the unified machine config
#
#  The real file is config/machine.psd1 -- GENERATED locally by the setup
#  flow (scan -> propose -> confirm), never required to be hand-authored,
#  and gitignored. Hand edits invalidate the embedded verification hash.
#
#  Section tiers decide how strict re-verification is when they change:
#    L3 destructive   Sources / Debloat / Wipe        (can lose data)
#    L2 consequential Settings / Accounts / DevEnv / Backup / Script
#    L1 benign        Apps / ConfigPaths              (detected data)
# ============================================================================
@{
    Schema      = 1
    Meta        = @{
        Name      = 'MY-PC'                    # friendly machine name
        CreatedAt = '2026-01-01T00:00:00.0000000+01:00'
        Tool      = 'AnniWin11'
    }

    # ---- L1: detected data (drift reported, not gated) ----
    Apps        = @{
        # Free-form install buckets: category name -> @( 'Winget.Id' |
        # @{ Id; Args } | detected app objects ). The generator writes
        # these; v1 buckets (MainApps/AdditionalApps/Tools) map here too.
        Categories = @{
            Dev       = @('Git.Git', 'Microsoft.VisualStudioCode')
            Browsers  = @('Brave.Brave')
        }
        Ignore     = @()
    }
    ConfigPaths = @{
        # detected config stores per app, e.g.:
        # 'Microsoft.VisualStudioCode' = @('%APPDATA%\Code\User\settings.json')
    }

    # ---- L2: consequential (diff-shown re-verify) ----
    Settings    = @{
        # OS settings, e.g.: TaskbarAlignment = 'Left'
    }
    Accounts    = @{ School = @{ Create = $false; UserName = 'School' } }
    DevEnv      = @{
        # GitUser = 'name'; GitEmail = 'mail'; SshKey = $true
    }
    Backup      = @{
        LocalPath = 'D:\AnniWin11Backup'
        Remote    = @{
            Enabled = $true
            User    = 'user'            # SSH user on the remote host
            Host    = 'myserver'        # Tailscale MagicDNS / IP
            Path    = 'backups/this-pc' # relative to remote $HOME
            KeyPath = ''                # set by tools/Deploy-BackupKey.ps1
        }
    }
    Script      = @{
        MinLogLevel = 'INFO'
        Phases      = @{ Apps = $true; WinSettings = $true; Debloat = $true; DevEnv = $true; Accounts = $false; Backup = $true }
        PhaseOrder  = @('Apps', 'WinSettings', 'Debloat', 'DevEnv', 'Accounts', 'Backup')
    }

    # ---- L3: destructive (strict re-verify on any change) ----
    Sources     = @(
        @{ Path = 'C:\Users\me\Documents'; Exclude = @('*.bak', 'node_modules', 'build', 'bin', 'obj', 'dist', 'out', '__pycache__', 'target', '.venv') }
    )
    Debloat     = @{
        # AppX names to remove + deprovision
    }
    Wipe        = @{ Enabled = $false; Iso = ''; Media = 'setup' }   # v2.0 pipeline

    # ---- written by the verification layer -- never fill by hand ----
    Verified    = @{
        At       = $null
        By       = $null
        Hash     = $null
        Sections = @{}
    }
}
