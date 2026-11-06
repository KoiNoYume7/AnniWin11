#Requires -Version 5.1
# ============================================================================
#  ConvertTo-MachineConfig.ps1  --  bridge the old configs into the unified
#  machine config (v0.9.0 convergence layer).
#
#  Reads the current v2 profile/*.psd1 set and the v1 config/*.json files
#  that exist on this machine, maps them into the unified schema, and writes
#  config/machine.psd1. Run once per machine during migration.
#
#  Usage:
#    pwsh -File tools\ConvertTo-MachineConfig.ps1            # write machine.psd1
#    pwsh -File tools\ConvertTo-MachineConfig.ps1 -WhatIf    # preview only
# ============================================================================
[CmdletBinding()]
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [switch]$WhatIf
)

$ErrorActionPreference = 'Stop'
. (Join-Path $Root 'lib\MachineConfig.ps1')

function Import-DataFile {
    param([string]$Path)
    if (Test-Path -LiteralPath $Path) {
        return Import-PowerShellDataFile -Path $Path
    }
    return $null
}

function Import-JsonFile {
    param([string]$Path)
    if (Test-Path -LiteralPath $Path) {
        try { return (Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json) }
        catch { Write-Warning "could not parse $Path : $($_.Exception.Message)" }
    }
    return $null
}

$cfg = New-MachineConfigSkeleton
$cfg.Meta.Name      = $env:COMPUTERNAME
$cfg.Meta.CreatedAt = (Get-Date).ToString('o')

# --- v2 profile manifests -----------------------------------------------------
$setup = Import-DataFile (Join-Path $Root 'profile\setup.psd1')
if ($setup) {
    if ($setup.MinLogLevel) { $cfg.Script.MinLogLevel = $setup.MinLogLevel }
    if ($setup.Phases)      { $cfg.Script.Phases      = $setup.Phases }
    if ($setup.PhaseOrder)  { $cfg.Script.PhaseOrder  = @($setup.PhaseOrder) }
    if ($setup.Backup) {
        if ($setup.Backup.LocalPath) { $cfg.Backup.LocalPath = $setup.Backup.LocalPath }
        if ($setup.Backup.Remote)    { $cfg.Backup.Remote    = $setup.Backup.Remote }
        if ($setup.Backup.Sources)   { $cfg.Sources          = @($setup.Backup.Sources) }
    }
}

$apps = Import-DataFile (Join-Path $Root 'profile\apps.psd1')
if ($apps -and $apps.Categories) {
    $cfg.Apps.Categories = $apps.Categories
}

$settings = Import-DataFile (Join-Path $Root 'profile\settings.psd1')
if ($settings) { $cfg.Settings = $settings }

$debloat = Import-DataFile (Join-Path $Root 'profile\debloat.psd1')
if ($debloat) { $cfg.Debloat = $debloat }

$devenv = Import-DataFile (Join-Path $Root 'profile\devenv.psd1')
if ($devenv) { $cfg.DevEnv = $devenv }

$accounts = Import-DataFile (Join-Path $Root 'profile\accounts.psd1')
if ($accounts) { $cfg.Accounts = $accounts }

# --- v1 generated configs (machine-specific; fill what exists) -----------------
$appsJson = Import-JsonFile (Join-Path $Root 'config\apps.json')
if ($appsJson) {
    # v1 buckets (MainApps/AdditionalApps/Tools/Deprecated) -> Categories.
    # Whole objects are kept (they carry source/executable detection info).
    foreach ($p in $appsJson.PSObject.Properties) {
        if (-not $cfg.Apps.Categories.Contains($p.Name)) {
            $cfg.Apps.Categories[$p.Name] = @($p.Value)
        }
    }
}

$ignoredJson = Import-JsonFile (Join-Path $Root 'config\ignored_apps.json')
if ($ignoredJson -and $ignoredJson.ignored) {
    $cfg.Apps.Ignore = @($ignoredJson.ignored)
}

$appCfgs = Import-JsonFile (Join-Path $Root 'config\app_configs.json')
if ($appCfgs) {
    foreach ($p in $appCfgs.PSObject.Properties) {
        $paths = @()
        if ($p.Value.paths) { $paths = @($p.Value.paths) }
        elseif ($p.Value -is [array]) { $paths = @($p.Value) }
        if ($paths.Count -gt 0) { $cfg.ConfigPaths[$p.Name] = $paths }
    }
}

$settingsJson = Import-JsonFile (Join-Path $Root 'config\settings.json')
if ($settingsJson -and $cfg.Settings.Count -eq 0) {
    foreach ($p in $settingsJson.PSObject.Properties) { $cfg.Settings[$p.Name] = $p.Value }
}

# --- Write ---------------------------------------------------------------------
$dest = Get-MachineConfigPath -Root $Root
if ($WhatIf) {
    Write-Host "[whatif] would write $dest" -ForegroundColor Yellow
    Write-Host ($cfg | ConvertTo-Json -Depth 8)
    exit 0
}
Save-MachineConfig -Config $cfg -Path $dest | Out-Null
Write-Host "Machine config written: $dest" -ForegroundColor Green
Write-Host 'Review it, then run the verify step once the verification flow lands.'
