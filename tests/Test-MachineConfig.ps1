#Requires -Version 5.1
# ============================================================================
#  Test-MachineConfig.ps1  --  test bed for the v0.9.0 convergence layer
#  (lib/MachineConfig.ps1 + lib/Verify.ps1). Self-contained: all artifacts
#  land in a temp sandbox, nothing touches the real config.
#
#    pwsh -File tests\Test-MachineConfig.ps1
# ============================================================================
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $root 'lib\MachineConfig.ps1')
. (Join-Path $root 'lib\Verify.ps1')

$pass = 0; $fail = 0
function Check {
    param([string]$Name, [bool]$Cond, [string]$Detail = '')
    if ($Cond) { $script:pass++; Write-Host "  PASS  $Name" -ForegroundColor Green }
    else       { $script:fail++; Write-Host "  FAIL  $Name  $Detail" -ForegroundColor Red }
}

$sandbox = Join-Path $env:TEMP ("anni-mc-test-" + [guid]::NewGuid().ToString('n').Substring(0,8))
New-Item -ItemType Directory -Path $sandbox -Force | Out-Null
$cfgPath    = Join-Path $sandbox 'machine.psd1'
$markerPath = Join-Path $sandbox '.verify-marker.json'

try {
    Write-Host "`n== Schema + round-trip ==" -ForegroundColor Cyan
    $cfg = New-MachineConfigSkeleton
    $cfg.Meta.Name = 'TEST-01'
    $cfg.Apps.Categories['Dev'] = @('Git.Git', 'Microsoft.VisualStudioCode')
    $cfg.Sources   = @(@{ Path = 'C:\Data'; Exclude = @('*.bak', 'node_modules') })
    Save-MachineConfig -Config $cfg -Path $cfgPath | Out-Null
    Check 'save creates file' (Test-Path -LiteralPath $cfgPath)
    $back = Import-MachineConfig -Path $cfgPath
    Check 'reimport parses' ($null -ne $back)
    Check 'nested values survive' ($back.Sources[0].Exclude.Count -eq 2 -and $back.Apps.Categories['Dev'][1] -eq 'Microsoft.VisualStudioCode')
    Check 'body hash stable across round-trip' ((Get-MachineConfigHash $cfg) -eq (Get-MachineConfigHash $back))

    Write-Host "`n== Canonicalization ==" -ForegroundColor Cyan
    $a = @{ X = 1; B = 'two'; Nested = @{ Y = 1; A = 2 } }
    $b = @{ Nested = @{ A = 2; Y = 1 }; B = 'two'; X = 1 }
    $canonA = (ConvertTo-CanonicalValue $a) | ConvertTo-Json -Depth 100 -Compress
    $canonB = (ConvertTo-CanonicalValue $b) | ConvertTo-Json -Depth 100 -Compress
    Check 'key order does not change canonical form' ($canonA -eq $canonB) "$canonA vs $canonB"

    Write-Host "`n== Verification ==" -ForegroundColor Cyan
    $cfg = Set-MachineConfigVerified -Config $cfg -By 'tester'
    Check 'verify stamps hash' ($null -ne $cfg.Verified.Hash)
    Check 'verify stamps per-section hashes' ($cfg.Verified.Sections.Count -gt 0)
    Check 'integrity holds right after verify' (Test-MachineConfigIntegrity $cfg)

    $cfg.Apps.Categories['Dev'] += 'New.App'
    Check 'edit breaks integrity' (-not (Test-MachineConfigIntegrity $cfg))
    $drift = Get-MachineConfigDrift -Config $cfg
    Check 'drift reports Apps' ($drift.Changed -contains 'Apps')
    Check 'drift tier is L1' ($drift.MaxTier -eq 'L1')

    $cfg.Sources[0].Path = 'C:\Other'
    $drift = Get-MachineConfigDrift -Config $cfg
    Check 'L3 section beats L1 tier' ($drift.MaxTier -eq 'L3')

    Write-Host "`n== Marker + gate ==" -ForegroundColor Cyan
    $cfg = New-MachineConfigSkeleton
    $cfg = Set-MachineConfigVerified -Config $cfg
    Save-MachineConfig -Config $cfg -Path $cfgPath | Out-Null
    Write-VerifyMarker -Config $cfg -Path $markerPath | Out-Null
    $status = Get-VerifyStatus -Config $cfg -MarkerPath $markerPath
    Check 'state = verified' ($status.State -eq 'verified') $status.Reason
    Check 'fast mode allowed' (Test-FastModeAllowed -Config $cfg -MarkerPath $markerPath)

    Remove-Item -LiteralPath $markerPath -Force
    $status = Get-VerifyStatus -Config $cfg -MarkerPath $markerPath
    Check 'no marker -> no-local-marker' ($status.State -eq 'no-local-marker') $status.State
    Check 'fast mode denied without marker' (-not (Test-FastModeAllowed -Config $cfg -MarkerPath $markerPath))

    $reimported = Import-MachineConfig -Path $cfgPath
    $reimported.Settings.TaskbarAlignment = 'Left'
    $status = Get-VerifyStatus -Config $reimported -MarkerPath $markerPath
    Check 'edited file -> file-edited' ($status.State -eq 'file-edited') $status.State
    Check 'file-edited denies fast mode' (-not (Test-FastModeAllowed -Config $reimported -MarkerPath $markerPath))

    Write-Host "`n== Serializer edge cases ==" -ForegroundColor Cyan
    $edge = New-MachineConfigSkeleton
    $edge.Meta.Name = "O'Brien"
    $edge.DevEnv.Note = 'say "hi"'
    $edge.DevEnv['pull.rebase'] = 'false'   # dotted key -> must serialize quoted
    $edge.Backup.Remote.Path = 'backups/pc-01'
    Save-MachineConfig -Config $edge -Path $cfgPath | Out-Null
    $edgeBack = Import-MachineConfig -Path $cfgPath
    Check 'single quote round-trips' ($edgeBack.Meta.Name -eq "O'Brien")
    Check 'double quotes round-trip' ($edgeBack.DevEnv.Note -eq 'say "hi"')
    Check 'dotted key round-trips' ($edgeBack.DevEnv['pull.rebase'] -eq 'false')
    Check 'empty categories stay empty' ($edgeBack.Apps.Categories.Count -eq 0)

    Write-Host "`n========================================" -ForegroundColor Cyan
    Write-Host "  $pass passed, $fail failed" -ForegroundColor $(if ($fail -eq 0) { 'Green' } else { 'Red' })
    if ($fail -eq 0) { exit 0 } else { exit 1 }
} finally {
    Remove-Item -LiteralPath $sandbox -Recurse -Force -ErrorAction SilentlyContinue
}
