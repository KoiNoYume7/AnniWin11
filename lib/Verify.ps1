#Requires -Version 5.1
# ============================================================================
#  Verify.ps1  --  the verification interlock (v0.9.0 convergence layer)
#
#  The config is dangerous by design: the fast path can run unattended
#  operations up to and including the wipe pipeline. Verification is the
#  safety interlock that makes that responsible:
#
#    Embedded  : the config carries Verified.Hash (SHA256 of the canonical
#                body) + per-section hashes. ANY manual edit unverifies it.
#                Travels with the config into backups and onto fresh machines.
#    Marker    : config/.verify-marker.json records "reviewed on THIS machine
#                at T" -- the second factor, proving local review happened.
#    Tiers     : changed sections map to L1/L2/L3 (lib/MachineConfig.ps1)
#                and decide how strict re-verification must be.
#
#  Depends on lib/MachineConfig.ps1 -- dot-source it first.
# ============================================================================

function Get-VerifyMarkerPath {
    param([string]$Root = (Split-Path -Parent $PSScriptRoot))
    return (Join-Path $Root 'config\.verify-marker.json')
}

function Get-VerifyMarker {
    param([string]$Path = (Get-VerifyMarkerPath))
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    try {
        return (Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Write-VerifyMarker {
    param(
        [Parameter(Mandatory)]$Config,
        [string]$Path = (Get-VerifyMarkerPath)
    )
    $dir = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    [PSCustomObject]@{
        ConfigHash = $Config.Verified.Hash
        Machine    = $env:COMPUTERNAME
        ReviewedAt = (Get-Date).ToString('o')
        User       = $env:USERNAME
    } | ConvertTo-Json | Set-Content -LiteralPath $Path -Encoding UTF8
    return $Path
}

function Set-MachineConfigVerified {
    # Stamps the Verified block in place and returns the config (caller saves).
    param(
        [Parameter(Mandatory)]$Config,
        [string]$By = $env:USERNAME
    )
    $Config.Verified.At       = (Get-Date).ToString('o')
    $Config.Verified.By       = $By
    $Config.Verified.Sections = Get-MachineConfigSectionHashes -Config $Config
    $Config.Verified.Hash     = Get-MachineConfigHash -Config $Config
    return $Config
}

function Test-MachineConfigIntegrity {
    # True when the embedded hash exists and still matches the current body --
    # i.e. nobody has edited the file since verification.
    param([Parameter(Mandatory)]$Config)
    if (-not $Config.Verified -or -not $Config.Verified.Hash) { return $false }
    return ($Config.Verified.Hash -eq (Get-MachineConfigHash -Config $Config))
}

function Get-MachineConfigDrift {
    # Which sections changed since verification, and the strictest tier hit.
    # Note: this is FILE drift. Environment drift (new apps on the machine)
    # is a separate rescan concern handled by the generator flow.
    param([Parameter(Mandatory)]$Config)
    $changed = @()
    $maxTier = $null
    if ($Config.Verified -and $Config.Verified.Sections -and $Config.Verified.Sections.Count -gt 0) {
        $now = Get-MachineConfigSectionHashes -Config $Config
        foreach ($section in $now.Keys) {
            $was = $Config.Verified.Sections[$section]
            if ($was -ne $now[$section]) {
                $changed += $section
                $tier = Get-MachineConfigTier -Section $section
                if ($tier -eq 'L3') { $maxTier = 'L3' }
                elseif ($tier -eq 'L2' -and $maxTier -ne 'L3') { $maxTier = 'L2' }
                elseif ($tier -eq 'L1' -and -not $maxTier) { $maxTier = 'L1' }
            }
        }
    }
    return @{ Changed = $changed; MaxTier = $maxTier }
}

function Get-VerifyStatus {
    # Full status object. States:
    #   verified          file intact + local marker present and matching
    #   file-edited       embedded hash mismatch -> sections changed (re-verify)
    #   no-local-marker   file intact but never reviewed on THIS machine
    #   unverified        no embedded hash at all
    param(
        [Parameter(Mandatory)]$Config,
        [string]$MarkerPath = (Get-VerifyMarkerPath)
    )
    $status = [PSCustomObject]@{
        EmbeddedOk      = $false
        MarkerOk        = $false
        ChangedSections = @()
        MaxTier         = $null
        State           = 'unverified'
        Reason          = ''
    }
    if (-not $Config.Verified -or -not $Config.Verified.Hash) {
        $status.Reason = 'no embedded verification hash'
        return $status
    }

    $status.EmbeddedOk = Test-MachineConfigIntegrity -Config $Config
    if (-not $status.EmbeddedOk) {
        $drift = Get-MachineConfigDrift -Config $Config
        $status.ChangedSections = $drift.Changed
        $status.MaxTier         = $drift.MaxTier
        $status.State           = 'file-edited'
        $status.Reason          = "config edited since verification ($($drift.Changed -join ', '))"
        return $status
    }

    $marker = Get-VerifyMarker -Path $MarkerPath
    $status.MarkerOk = ($null -ne $marker -and
                        $marker.ConfigHash -eq $Config.Verified.Hash -and
                        $marker.Machine -eq $env:COMPUTERNAME)
    if (-not $status.MarkerOk) {
        $status.State  = 'no-local-marker'
        $status.Reason = 'config intact but not reviewed on this machine'
        return $status
    }

    $status.State = 'verified'
    return $status
}

function Test-FastModeAllowed {
    # The unattended pipeline gate. Requirements, ALL of:
    #   - file intact since verification (hash matches)
    #   - reviewed on this machine (marker present + matching)
    # Strict by design: any file edit, regardless of tier, drops to normal.
    param(
        [Parameter(Mandatory)]$Config,
        [string]$MarkerPath = (Get-VerifyMarkerPath)
    )
    $status = Get-VerifyStatus -Config $Config -MarkerPath $MarkerPath
    return ($status.State -eq 'verified')
}
