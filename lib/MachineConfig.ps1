#Requires -Version 5.1
# ============================================================================
#  MachineConfig.ps1  --  unified machine config (v0.9.0 convergence layer)
#
#  One generated artifact describes the whole machine: apps, config stores,
#  OS settings, file sources, backup destinations, script options. Written by
#  the setup/scan flow -- never required to be hand-authored. The repo ships
#  config/machine_example.psd1 as the template; the real machine.psd1 is
#  generated locally and gitignored.
#
#  This lib provides: the schema skeleton, load/save (psd1 serializer),
#  canonical hashing for the verification layer, per-section hashes, and the
#  tier map that decides how strict re-verification must be per section.
#
#  Dot-sourced. PS 5.1 + 7 safe: no ternary, no ??, no class syntax.
# ============================================================================

# --- Tier map ---------------------------------------------------------------
# Which top-level section drives which re-verify strictness when it changes.
#   L3 destructive   -- could lose or destroy data (wipe, sources, debloat)
#   L2 consequential -- changes machine state or backup target
#   L1 benign        -- detected data; drift is reported, not gated hard
# 'meta' sections are structural, not user-meaningful.
$script:MachineConfigTiers = [ordered]@{
    L3 = @('Sources', 'Debloat', 'Wipe')
    L2 = @('Settings', 'Accounts', 'DevEnv', 'Backup', 'Script')
    L1 = @('Apps', 'ConfigPaths')
}

function Get-MachineConfigTier {
    param([Parameter(Mandatory)][string]$Section)
    foreach ($tier in $script:MachineConfigTiers.Keys) {
        if ($script:MachineConfigTiers[$tier] -contains $Section) { return $tier }
    }
    return 'meta'
}

# --- Schema -------------------------------------------------------------------

function New-MachineConfigSkeleton {
    [ordered]@{
        Schema      = 1
        Meta        = [ordered]@{
            Name      = ''
            CreatedAt = ''
            Tool      = 'AnniWin11'
        }

        # L1 -- benign: detected data
        Apps        = [ordered]@{
            # Free-form install buckets: name -> @( 'Winget.Id' | @{Id;Args}
            # | v1-style @{id;name;source;...} objects ). v2 manifests and
            # v1 buckets (MainApps/AdditionalApps/Tools) both land here.
            Categories = [ordered]@{}
            Ignore     = @()          # never-install entries (v1 ignored_apps)
        }
        ConfigPaths = [ordered]@{}    # app name -> @( config store paths )

        # L2 -- consequential
        Settings    = [ordered]@{}
        Accounts    = [ordered]@{ School = [ordered]@{ Create = $false } }
        DevEnv      = [ordered]@{}
        Backup      = [ordered]@{
            LocalPath = ''
            Remote    = [ordered]@{ Enabled = $false; User = ''; Host = ''; Path = ''; KeyPath = '' }
        }
        Script      = [ordered]@{
            MinLogLevel = 'INFO'
            Phases      = [ordered]@{}
            PhaseOrder  = @()
        }

        # L3 -- destructive
        Sources     = @()             # @{ Path; Exclude[] } file-backup trees
        Debloat     = [ordered]@{}
        Wipe        = [ordered]@{ Enabled = $false; Iso = ''; Media = 'setup' }

        # Written by the verification layer (lib/Verify.ps1), never by hand.
        Verified    = [ordered]@{
            At       = $null
            By       = $null
            Hash     = $null
            Sections = [ordered]@{}
        }
    }
}

# --- Paths ---------------------------------------------------------------------

function Get-MachineConfigPath {
    param([string]$Root = (Split-Path -Parent $PSScriptRoot))
    return (Join-Path $Root 'config\machine.psd1')
}

function Get-MachineConfigDir {
    param([string]$Root = (Split-Path -Parent $PSScriptRoot))
    return (Join-Path $Root 'config')
}

# --- Canonical serialization (the basis of hashing) ----------------------------

function ConvertTo-CanonicalValue {
    # Rebuilds a value with deterministic shape: hashtables -> ordered by key
    # (ordinal, case-insensitive), arrays kept in order, scalars as-is.
    param($Value)
    if ($null -eq $Value) { return $null }
    if ($Value -is [System.Collections.IDictionary]) {
        $sorted = [ordered]@{}
        foreach ($k in ($Value.Keys | Sort-Object -Culture ([System.Globalization.CultureInfo]::InvariantCulture))) {
            $sorted[$k] = ConvertTo-CanonicalValue -Value $Value[$k]
        }
        return $sorted
    }
    if ($Value -is [pscustomobject]) {
        $sorted = [ordered]@{}
        foreach ($p in ($Value.PSObject.Properties.Name | Sort-Object -Culture ([System.Globalization.CultureInfo]::InvariantCulture))) {
            $sorted[$p] = ConvertTo-CanonicalValue -Value $Value.$p
        }
        return $sorted
    }
    if ($Value -is [System.Collections.IEnumerable] -and $Value -isnot [string]) {
        $list = @()
        foreach ($item in $Value) { $list += , (ConvertTo-CanonicalValue -Value $item) }
        Write-Output -NoEnumerate $list
        return
    }
    return $Value
}

function Get-Sha256Hex {
    param([Parameter(Mandatory)][string]$Text)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Text)
        return ([System.BitConverter]::ToString($sha.ComputeHash($bytes)) -replace '-', '').ToLower()
    } finally {
        $sha.Dispose()
    }
}

function Get-MachineConfigHash {
    # Hash of the whole config BODY -- Verified is excluded by definition
    # (it cannot hash its own hash).
    param([Parameter(Mandatory)]$Config)
    $body = [ordered]@{}
    foreach ($k in $Config.Keys) {
        if ($k -ne 'Verified') { $body[$k] = $Config[$k] }
    }
    $canon = ConvertTo-CanonicalValue -Value $body
    $json  = $canon | ConvertTo-Json -Depth 100 -Compress
    if ($null -eq $json) { $json = 'null' }
    return Get-Sha256Hex -Text $json
}

function Get-MachineConfigSectionHashes {
    # Per-section hashes for tier-aware drift reporting. Skips Verified.
    param([Parameter(Mandatory)]$Config)
    $hashes = [ordered]@{}
    foreach ($k in $Config.Keys) {
        if ($k -eq 'Verified') { continue }
        $canon = ConvertTo-CanonicalValue -Value $Config[$k]
        $json  = $canon | ConvertTo-Json -Depth 100 -Compress
        if ($null -eq $json) { $json = 'null' }
        $hashes[$k] = Get-Sha256Hex -Text $json
    }
    return $hashes
}

# --- psd1 writer -----------------------------------------------------------------

function ConvertTo-Psd1Literal {
    # Serializes a value into PowerShell data-file syntax.
    param($Value, [int]$Indent = 0)
    $pad  = '    ' * $Indent
    $pad1 = '    ' * ($Indent + 1)

    if ($null -eq $Value) { return '$null' }
    if ($Value -is [bool]) { return ('${0}' -f $Value.ToString().ToLower()) }
    if ($Value -is [int] -or $Value -is [long] -or $Value -is [double] -or $Value -is [decimal]) {
        return $Value.ToString([System.Globalization.CultureInfo]::InvariantCulture)
    }
    if ($Value -is [string]) { return "'" + ($Value -replace "'", "''") + "'" }
    if ($Value -is [datetime]) { return "'" + $Value.ToString('o') + "'" }

    if ($Value -is [System.Collections.IDictionary] -or $Value -is [pscustomobject]) {
        $keys = @()
        if ($Value -is [System.Collections.IDictionary]) { $keys = @($Value.Keys) }
        else { $keys = @($Value.PSObject.Properties.Name) }
        if ($keys.Count -eq 0) { return '@{}' }
        $lines = @('@{')
        foreach ($k in $keys) {
            # NOTE: no if-expression here -- it would enumerate arrays and lose
            # @() wrappers (single-element arrays unroll, empty arrays -> $null).
            if ($Value -is [System.Collections.IDictionary]) { $v = $Value[$k] } else { $v = $Value.$k }
            # Keys that are not bare identifiers must be quoted in psd1
            # syntax (e.g. git config keys like 'pull.rebase').
            if ("$k" -match '^[A-Za-z_][A-Za-z0-9_-]*$') { $keyLit = "$k" }
            else { $keyLit = "'" + ("$k" -replace "'", "''") + "'" }
            $lines += "$pad1$keyLit = $(ConvertTo-Psd1Literal -Value $v -Indent ($Indent + 1))"
        }
        $lines += "$pad}"
        return ($lines -join "`n")
    }

    if ($Value -is [System.Collections.IEnumerable]) {
        $items = @($Value)
        if ($items.Count -eq 0) { return '@()' }
        $parts = $items | ForEach-Object { ConvertTo-Psd1Literal -Value $_ -Indent ($Indent + 1) }
        return '@(' + ($parts -join ', ') + ')'
    }

    # Fallback: stringify and quote (enums, guids, etc.)
    return "'" + ("$Value" -replace "'", "''") + "'"
}

function Save-MachineConfig {
    param(
        [Parameter(Mandatory)]$Config,
        [string]$Path = (Get-MachineConfigPath)
    )
    $dir = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    $body = ConvertTo-Psd1Literal -Value $Config
    $text = "# AnniWin11 machine config -- generated, do not hand-edit`n" +
            "# (hand edits invalidate the embedded verification hash)`n" +
            $body + "`n"
    # UTF-8 without BOM for predictable hashing/diffing across tools.
    [System.IO.File]::WriteAllText($Path, $text, (New-Object System.Text.UTF8Encoding($false)))
    return $Path
}

function Import-MachineConfig {
    param([string]$Path = (Get-MachineConfigPath))
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    return Import-PowerShellDataFile -Path $Path
}
