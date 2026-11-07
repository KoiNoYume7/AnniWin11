#Requires -Version 5.1
# ============================================================================
#  Deploy-BackupKey.ps1 -- one-time SSH key bootstrap for Backup.Remote
#
#  Copies the local public key into the remote's authorized_keys (asks for
#  the SSH password ONCE), verifies BatchMode auth, and records the key path
#  in config/machine.psd1 as Backup.Remote.KeyPath so the Backup phase can
#  run non-interactively -- a hard requirement for unattended/fast mode.
#
#    pwsh -File tools\Deploy-BackupKey.ps1
#    pwsh -File tools\Deploy-BackupKey.ps1 -KeyPath ~\.ssh\id_ed25519_yme-04
#
#  Editing machine.psd1 invalidates its verification hash by design --
#  re-run `AnniWin11.ps1 -Verify` after this script.
# ============================================================================
[CmdletBinding()]
param(
    [string]$KeyPath,
    [string]$Spec      # override "user@host"; default = machine.psd1 Backup.Remote
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

. (Join-Path $root 'lib\MachineConfig.ps1')

$cfgPath = Get-MachineConfigPath -Root $root
$cfg = $null
if (Test-Path -LiteralPath $cfgPath) { $cfg = Import-MachineConfig -Path $cfgPath }

if (-not $Spec) {
    if (-not $cfg -or -not $cfg.Backup.Remote.Enabled) {
        throw "No -Spec given and machine.psd1 Backup.Remote is missing/disabled."
    }
    $Spec = "$($cfg.Backup.Remote.User)@$($cfg.Backup.Remote.Host)"
}

# --- resolve the key pair ----------------------------------------------------
if (-not $KeyPath) {
    if ($cfg -and $cfg.Backup.Remote.KeyPath) {
        $KeyPath = $cfg.Backup.Remote.KeyPath
    } else {
        $found = Get-ChildItem "$env:USERPROFILE\.ssh\id_*.pub" -ErrorAction SilentlyContinue |
                 Select-Object -First 1
        if (-not $found) {
            throw "No -KeyPath given, none in machine.psd1, and no ~/.ssh/id_*.pub found. Generate one first (DevEnv phase or ssh-keygen)."
        }
        $KeyPath = $found.FullName -replace '\.pub$',''
    }
}
$KeyPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($KeyPath)
$pub = "$KeyPath.pub"
if (-not (Test-Path -LiteralPath $pub)) { throw "Public key not found: $pub" }

# --- passphrase probe ---------------------------------------------------------
# An encrypted private key is useless for unattended runs: without an unlocked
# agent there is nobody to answer the prompt. We detect it by parsing the
# OpenSSH private-key header (magic "openssh-key-v1\0" + uint32-BE ciphername;
# 'none' = unencrypted) -- ssh-keygen -y reads /dev/tty and would hang or
# prompt at the wrong moment.
function Test-SshKeyUnusable {
    param([string]$Path)
    try {
        $lines = Get-Content -LiteralPath $Path -ErrorAction Stop |
                 Where-Object { $_ -notmatch '-----' -and $_.Trim() }
        $blob  = [Convert]::FromBase64String(($lines -join ''))
        if ([Text.Encoding]::ASCII.GetString($blob, 0, 14) -ne 'openssh-key-v1') { return $true }
        $clen = [System.Net.IPAddress]::NetworkToHostOrder([BitConverter]::ToInt32($blob, 15))
        return ([Text.Encoding]::ASCII.GetString($blob, 19, $clen) -ne 'none')
    } catch { return $true }
}

if (-not (Test-Path -LiteralPath $KeyPath) -or (Test-SshKeyUnusable -Path $KeyPath)) {
    Write-Host "Key is passphrase-protected or unreadable -- cannot serve unattended runs." -ForegroundColor Yellow
    $KeyPath = Join-Path "$env:USERPROFILE\.ssh" 'anni_backup_ed25519'
    $pub     = "$KeyPath.pub"
    if (-not (Test-Path -LiteralPath $pub)) {
        Write-Host "Generating dedicated backup key: $KeyPath (no passphrase)" -ForegroundColor Cyan
        # -N '': PS 5.1 drops the empty arg (needs '""'), pwsh 7 needs ''.
        $kgArgs = @('-t','ed25519','-f',$KeyPath,'-C',"anni-backup@$env:COMPUTERNAME",'-q')
        if ($PSVersionTable.PSVersion.Major -ge 7) { $kgArgs += @('-N','') } else { $kgArgs += @('-N','""') }
        & ssh-keygen @kgArgs | Out-Null
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $pub)) {
            throw "key generation failed: $KeyPath"
        }
    } else {
        Write-Host "Reusing existing dedicated backup key: $KeyPath" -ForegroundColor Cyan
    }
}

Write-Host "Key  : $pub" -ForegroundColor Gray
Write-Host "Host : $Spec" -ForegroundColor Gray
Write-Host ''
Write-Host 'Adding key to authorized_keys (SSH password will be asked once)...' -ForegroundColor Cyan

# Text payload via PowerShell stdin is safe; corruption risk is binary stdout.
# Stage to a .new file then sort-merge: appending directly can weld the key
# onto a line without a trailing newline (dead line, key never works).
$pubText = (Get-Content -LiteralPath $pub -Raw).Trim()
$pubText | & ssh $Spec "umask 077; mkdir -p ~/.ssh; touch ~/.ssh/authorized_keys; cat > ~/.ssh/ak.anni-new; sort -u ~/.ssh/authorized_keys ~/.ssh/ak.anni-new > ~/.ssh/ak.merged && mv ~/.ssh/ak.merged ~/.ssh/authorized_keys && rm -f ~/.ssh/ak.anni-new; chmod 600 ~/.ssh/authorized_keys"
if ($LASTEXITCODE -ne 0) { throw "key deploy failed (ssh exit $LASTEXITCODE)" }

Write-Host ''
Write-Host 'Verifying BatchMode auth...' -ForegroundColor Cyan
# IdentitiesOnly pins THE configured key -- without it an agent-held key can
# mask a failed deploy and report a false OK.
& ssh -i $KeyPath -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=8 $Spec "echo anni-key-ok" *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Deployed but auth still fails. Check the key matches ~/.ssh/authorized_keys on $Spec."
}
Write-Host '  OK -- non-interactive SSH works.' -ForegroundColor Green

# --- record the key path in machine.psd1 --------------------------------------
if ($cfg) {
    if ($cfg.Backup.Remote.KeyPath -ne $KeyPath) {
        $cfg.Backup.Remote.KeyPath = $KeyPath
        Save-MachineConfig -Config $cfg -Path $cfgPath | Out-Null
        Write-Host ''
        Write-Host "machine.psd1 updated: Backup.Remote.KeyPath = $KeyPath" -ForegroundColor Yellow
        Write-Host 'NOTE: config changed -> run AnniWin11.ps1 -Verify to re-stamp it.' -ForegroundColor Yellow
    } else {
        Write-Host "machine.psd1 already records this key." -ForegroundColor DarkGray
    }
} else {
    Write-Host "No machine.psd1 to update; remember the key path: $KeyPath" -ForegroundColor Yellow
}
