# ============================================================================
#  Phase.Backup.ps1  --  export configured state + push archives to remote
#
#  Two jobs:
#    a) Local state export (winget list, profile manifests, registry snaps)
#       -> Backup.LocalPath\backup-<stamp>\
#    b) Remote archive push over SSH when Backup.Remote.Enabled: the state
#       export plus every entry in Backup.Sources is streamed as tar.gz to
#       <User>@<Host>:<Path>/ .
#
#  Streaming goes through cmd.exe ("tar -czf - | ssh cat > file") because
#  PowerShell pipelines can corrupt binary stdout. Path lists are written
#  UTF-8 *without* BOM so GNU tar -T parses the first entry correctly.
#  Source archives keep .git (local history survives) and drop directories
#  matched by Exclude at ANY depth (*.bak, node_modules, build outputs).
# ============================================================================

function Get-BackupPlan {
    param([Parameter(Mandatory)]$Manifest)
    $b = $Manifest.Backup
    $items = @(
        "export winget app list + profile/*.psd1 + registry snapshots"
        "local target : $($b.LocalPath)"
    )
    if ($b.Remote.Enabled) {
        $r = $b.Remote
        $items += "remote target: $($r.User)@$($r.Host):$($r.Path)/  (tar.gz over SSH)"
        $items += 'push state export archive to remote'
        $items += 'verify each remote archive (tar -tzf stream + byte/entry count)'
        foreach ($s in @($b.Sources) | Where-Object { $_ -and $_.Path }) {
            $items += "archive source $($s.Path) -> remote, chunked per top-level dir + retried (excl: $($s.Exclude -join ', '))"
        }
    }
    elseif (@($b.Sources | Where-Object { $_ -and $_.Path }).Count -gt 0) {
        $items += 'NOTE: Backup.Sources is set but Remote.Enabled=$false -- sources skipped'
    }
    return @{ Title = 'Backup :: state export + remote archive'; Items = $items; Risk = $false }
}

# --- internal helpers --------------------------------------------------------

function Test-BackupExcluded {
    # A path is excluded when ANY relative segment matches a pattern, so
    # 'node_modules' kills node_modules anywhere in the tree and '*.bak'
    # kills AnniAudio.bak directories at any depth.
    param([string]$RelativePath, [string[]]$Exclude)
    foreach ($seg in ($RelativePath -split '[\\/]')) {
        foreach ($pat in $Exclude) {
            if ($seg -like $pat) { return $true }
        }
    }
    return $false
}

function Get-BackupSourceFiles {
    param([string]$Root, [string[]]$Exclude)
    $files = New-Object System.Collections.Generic.List[object]
    Get-ChildItem -LiteralPath $Root -Recurse -File -Force -ErrorAction SilentlyContinue |
        ForEach-Object {
            $rel = $_.FullName.Substring($Root.Length).TrimStart('\', '/')
            if (-not (Test-BackupExcluded -RelativePath $rel -Exclude $Exclude)) {
                $files.Add(@{ Rel = ($rel -replace '\\', '/'); Length = $_.Length })
            }
        }
    return $files
}

function Get-BackupChunks {
    # Partitions a source into per-top-level-directory chunks (+ '_root' for
    # loose files). One big tar stream dies wholesale on a link drop; a
    # dropped chunk only invalidates itself and is retryable. Scanning is
    # per-dir on purpose: each dir prints its own progress line instead of
    # one silent 11k-file enumeration.
    param([string]$Root, [string[]]$Exclude)
    $groups = [ordered]@{}
    Write-Log -Level INFO -Message "scanning $Root (each top-level dir = one chunk)..."
    foreach ($top in (Get-ChildItem -LiteralPath $Root -Force -ErrorAction SilentlyContinue | Sort-Object Name)) {
        if (Test-BackupExcluded -RelativePath $top.Name -Exclude $Exclude) { continue }
        if ($top.PSIsContainer) {
            $files = @(Get-BackupSourceFiles -Root $top.FullName -Exclude $Exclude |
                ForEach-Object { @{ Rel = "$($top.Name)/$($_.Rel)"; Length = $_.Length } })
            $gb = (($files | Measure-Object -Property Length -Sum).Sum / 1GB)
            Write-Log -Level INFO -Message ("  {0,-22} {1,7:n0} files, ~{2:n2} GB" -f $top.Name, $files.Count, $gb)
            if ($files.Count -gt 0) { $groups[$top.Name] = $files }
        } else {
            if (-not $groups.Contains('_root')) { $groups['_root'] = @() }
            $groups['_root'] += @{ Rel = $top.Name; Length = $top.Length }
        }
    }
    if ($groups['_root']) {
        $gb = (($groups['_root'] | Measure-Object -Property Length -Sum).Sum / 1GB)
        Write-Log -Level INFO -Message ("  {0,-22} {1,7:n0} files, ~{2:n2} GB" -f '_root', $groups['_root'].Count, $gb)
    }
    return $groups
}

function New-BackupFileList {
    # BOM-free UTF-8 -- a BOM makes GNU tar -T misread the first entry.
    # LF-only newlines: WriteAllLines emits CRLF on Windows and tar -T would
    # treat the literal \r as part of every filename ("file\r: Cannot stat").
    param([object[]]$Files, [string]$ListPath)
    $paths = $Files | ForEach-Object { $_.Rel }
    [System.IO.File]::WriteAllText($ListPath, (($paths -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
}

function Get-BackupSshBase {
    # Option set reused by every ssh call in this run:
    #   -i <key> + IdentitiesOnly  when Backup.Remote.KeyPath is set + on disk
    #   ConnectTimeout             unreachable hosts fail instead of hanging
    param($Remote)
    $opts = @()
    if ($Remote.KeyPath) {
        $kp = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath("$($Remote.KeyPath)")
        if (Test-Path -LiteralPath $kp) {
            # IdentitiesOnly pins THE configured key; an agent-held key must
            # not silently substitute and mask a broken deploy.
            $opts += @('-i', $kp, '-o', 'IdentitiesOnly=yes')
        }
        else { Write-Log -Level WARN -Message "Backup.Remote.KeyPath not on disk: $kp" }
    }
    # NOTE: no ControlMaster mux -- Win32-OpenSSH's mux is unreliable
    # ("getsockname failed: Not a socket" kills the connection), and the
    # design is key auth anyway. Keepalives ride out NAT/idle drops.
    $opts += @('-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=30',
               '-o', 'ServerAliveCountMax=6')
    return $opts
}

function ConvertTo-CmdArgs {
    # Quote each arg for embedding inside a cmd.exe /c line.
    param([string[]]$ArgList)
    ($ArgList | ForEach-Object { '"' + ($_ -replace '"', '""') + '"' }) -join ' '
}

function Write-StatusLine {
    # In-place console status update for ongoing operations. Deliberately
    # bypasses the transcript ([Console]::Write isn't captured): the screen
    # gets a live line, the log file keeps only permanent Write-Log events.
    param([string]$Text)
    try {
        if ([Console]::IsOutputRedirected) { Write-Host $Text; return }
        $w = [Console]::WindowWidth
        [Console]::Write("`r{0}{1}" -f $Text, (' ' * [Math]::Max(0, ($w - $Text.Length - 1))))
    } catch { }   # cosmetics must never break a push
}

function Clear-StatusLine {
    try {
        if ([Console]::IsOutputRedirected) { return }
        [Console]::Write("`r{0}`r" -f (' ' * ([Console]::WindowWidth - 1)))
    } catch { }
}

function Invoke-SshCommand {
    # ssh call with a HARD timeout. ConnectTimeout only covers the TCP
    # handshake and ServerAlive* only applies once the SSH session is up --
    # a blackholed Tailscale path between the two hangs ssh forever
    # (observed: probe alive 10+ min). Kill the process when it overstays.
    param(
        [string[]]$SshArgs,
        [string]$Spec,
        [string]$RemoteCommand,
        [int]$TimeoutSec = 30
    )
    $argStr = (@($SshArgs) + $Spec + $RemoteCommand | ForEach-Object {
        if ($_ -match '\s' -and $_ -notmatch '^".*"$') { '"{0}"' -f $_ } else { $_ }
    }) -join ' '
    $outF = Join-Path $env:TEMP "anni-ssh-$([guid]::NewGuid().ToString('N')).out"
    $proc = Start-Process -FilePath ssh.exe -ArgumentList $argStr -NoNewWindow -PassThru `
            -RedirectStandardOutput $outF -RedirectStandardError "$outF.err"
    if (-not $proc.WaitForExit($TimeoutSec * 1000)) {
        try { $proc.Kill() } catch {}
        Remove-Item $outF, "$outF.err" -Force -ErrorAction SilentlyContinue
        return @{ TimedOut = $true; Exit = -1; Output = @() }
    }
    $out = @(Get-Content $outF -ErrorAction SilentlyContinue)
    Remove-Item $outF, "$outF.err" -Force -ErrorAction SilentlyContinue
    return @{ TimedOut = $false; Exit = $proc.ExitCode; Output = $out }
}

function Invoke-BackupRemotePreflight {
    param($Remote)
    if (-not ($Remote.User -and $Remote.Host -and $Remote.Path)) {
        throw 'Backup.Remote is enabled but User/Host/Path is incomplete.'
    }
    $spec = "$($Remote.User)@$($Remote.Host)"
    # Raw socket probe -- Test-NetConnection leaves a ghost "Attempting TCP
    # connect" progress frame on the console and can hang for 20+s.
    $tcp = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $tcp.BeginConnect($Remote.Host, 22, $null, $null)
        if (-not $iar.AsyncWaitHandle.WaitOne(8000)) { throw 'connect timeout' }
        $tcp.EndConnect($iar)
        Write-Log -Level OK -Message "$($Remote.Host):22 reachable"
    } catch {
        throw "$($Remote.Host):22 unreachable ($($_.Exception.Message)) -- is Tailscale up?"
    } finally { $tcp.Close() }

    $base = Get-BackupSshBase -Remote $Remote

    # If key auth already works, pin BatchMode: the run can never prompt --
    # a hard requirement for unattended/fast mode.
    Write-Log -Level INFO -Message 'probing SSH auth (BatchMode, 20s timeout)...'
    $probe = Invoke-SshCommand -SshArgs (@($base) + @('-o', 'BatchMode=yes')) -Spec $spec -RemoteCommand 'true' -TimeoutSec 20
    if (-not $probe.TimedOut -and $probe.Exit -eq 0) {
        $base += @('-o', 'BatchMode=yes')
        Write-Log -Level OK -Message 'SSH key auth OK -- fully non-interactive'
    } elseif ($probe.TimedOut) {
        Write-Log -Level WARN -Message 'SSH auth probe timed out after 20s -- link unstable; continuing anyway'
    } else {
        Write-Log -Level WARN -Message 'SSH key auth failed -- password-capable remotes will prompt per call; pubkey-only remotes need tools/Deploy-BackupKey.ps1'
    }

    Write-Log -Level INFO -Message 'checking remote dir + free space...'
    $res = Invoke-SshCommand -SshArgs $base -Spec $spec -RemoteCommand "mkdir -p '$($Remote.Path)' && df -h '$($Remote.Path)' | tail -1" -TimeoutSec 30
    if ($res.TimedOut) { throw "SSH preflight timed out after 30s for $spec -- Tailscale link unstable; retry the run" }
    if ($res.Exit -ne 0) { throw "SSH preflight failed for $spec (exit $($res.Exit))" }
    if ($res.Output) { Write-Log -Level INFO -Message "remote df: $($res.Output[-1].ToString().Trim())" }
    return @{ Spec = $spec; SshArgs = $base }
}

function Invoke-TarSshPush {
    param(
        [string]$SshPrefix,
        [string]$RemoteFile,
        [string]$TarArgs,
        [string[]]$SshArgs,          # ssh argv (auth opts) for remote stat
        [string]$Spec,
        [string]$Label,
        [long]$ExpectedRawBytes = 0  # uncompressed hint for context lines
    )
    # cmd.exe pipeline, not PowerShell -- PS pipelines can corrupt binary data.
    $cmdLine = "tar $TarArgs | ssh $SshPrefix `"cat > '$RemoteFile'`""
    $ctx = if ($ExpectedRawBytes -gt 0) { " (~{0:n2} GB raw)" -f ($ExpectedRawBytes / 1GB) } else { '' }
    Write-Log -Level STEP -Message "pushing -> $RemoteFile$ctx"
    Write-Log -Level INFO -Message "pipeline: $cmdLine"
    # Start-Process keeps tar stderr on the console; we poll the remote file
    # size so a multi-GB push has a visible heartbeat instead of silence.
    $proc = Start-Process -FilePath cmd.exe -ArgumentList '/c', $cmdLine -NoNewWindow -PassThru
    Write-Log -Level INFO -Message ("push process started (pid {0}); polling every 10s; status line: {1}" -f $proc.Id, $(if ([Console]::IsOutputRedirected) { 'appended (stdout redirected)' } else { 'in-place' }))
    $pollSec    = 10
    $lastSize   = -1L
    $lastGrowth = Get-Date
    $started    = Get-Date
    $maxStall   = 0
    Write-StatusLine ("  {0}  |  connecting + streaming..." -f $Label)
    while (-not $proc.HasExited) {
        Start-Sleep -Seconds $pollSec
        $now = Get-Date
        $el  = ($now - $started).ToString('mm\:ss')
        $r   = Invoke-SshCommand -SshArgs $SshArgs -Spec $Spec -RemoteCommand "stat -c%s '$RemoteFile'" -TimeoutSec 15
        $sz  = if (-not $r.TimedOut -and $r.Exit -eq 0 -and $r.Output) { "$($r.Output[0])" } else { '' }
        if ("$sz" -match '^\d+$') {
            $bytes = [long]"$sz"
            if ($bytes -gt $lastSize) {
                if ($maxStall -ge 60) {
                    Clear-StatusLine
                    Write-Log -Level INFO -Message ("{0}: recovered after {1}s stall" -f $Label, $maxStall)
                }
                $maxStall   = 0
                $gap        = [Math]::Max(($now - $lastGrowth).TotalSeconds, 1)
                $rate       = ($bytes - [Math]::Max($lastSize, 0)) / $gap / 1MB
                $lastSize   = $bytes
                $lastGrowth = $now
                Write-StatusLine ("  {0}  |  {1:n2} GB pushed  |  {2:n1} MB/s  |  {3} elapsed" -f $Label, ($bytes / 1GB), $rate, $el)
            } else {
                $stalled  = [int]($now - $lastGrowth).TotalSeconds
                $maxStall = [Math]::Max($maxStall, $stalled)
                if ($stalled -ge 30) {
                    Write-StatusLine ("  {0}  |  holding {1:n2} GB  |  STALLED {2}s  |  keepalive/kill ~240s" -f $Label, ([Math]::Max($lastSize, 0) / 1GB), $stalled)
                } else {
                    Write-StatusLine ("  {0}  |  {1:n2} GB pushed  |  -- MB/s  |  {2} elapsed" -f $Label, ([Math]::Max($lastSize, 0) / 1GB), $el)
                }
            }
        } else {
            Write-StatusLine ("  {0}  |  remote stat unreachable  |  {1} elapsed  |  push still running" -f $Label, $el)
        }
        # Backstop kill: if the session never established (pre-auth stall the
        # keepalives can't cover), the remote file stays at 0 bytes and the
        # local ssh can hang forever. Give growth a hard ceiling.
        if ($lastSize -le 0 -and ($now - $started).TotalSeconds -gt 240) {
            Clear-StatusLine
            Write-Log -Level WARN -Message ("{0}: no remote bytes after 240s -- killing stalled push process" -f $Label)
            try { $proc.Kill() } catch {}
            throw "push stalled before first byte -- link dead"
        }
    }
    $proc.WaitForExit()
    Clear-StatusLine
    $took = ((Get-Date) - $started).ToString('mm\:ss')
    Write-Log -Level INFO -Message ("push process exited (code {0}) after {1}; {2:n2} GB landed remote" -f $proc.ExitCode, $took, ([Math]::Max($lastSize, 0) / 1GB))
    if ($proc.ExitCode -ne 0) { throw "tar|ssh push failed (exit $($proc.ExitCode))" }
}

function Test-RemoteArchive {
    # Prove the uploaded archive is complete, not just present: tar -tzf reads
    # the WHOLE gzip stream, so truncation/corruption fails; then we report
    # byte size + entry count (entries >= local file count expected).
    param(
        [string[]]$SshArgs,
        [string]$Spec,
        [string]$RemoteFile,
        [long]$ExpectedEntries = -1
    )
    # --warning=no-unknown-keyword: Windows bsdtar writes PAX headers
    # (SCHILY.fflags) that make GNU tar warn on every entry -- thousands of
    # stderr lines that are pure noise and, under EAP=Stop, fatal.
    $rc = "tar --warning=no-unknown-keyword -tzf '$RemoteFile' | wc -l && wc -c < '$RemoteFile'"
    Write-Log -Level INFO -Message "verifying -> $RemoteFile (remote tar -tzf reads the whole stream)"
    $job = Start-Job -ScriptBlock {
        param($a, $s, $c)
        $ErrorActionPreference = 'Continue'
        $PSNativeCommandUseErrorActionPreference = $false
        & ssh @a $s $c 2>&1
        "SSH-EXIT:$LASTEXITCODE"
    } -ArgumentList $SshArgs, $Spec, $rc
    $t0 = Get-Date
    while ($job.State -eq 'Running') {
        Start-Sleep -Seconds 15
        if ($job.State -eq 'Running') {
            Write-StatusLine ("  verifying remote archive... {0:n0}s elapsed" -f ((Get-Date) - $t0).TotalSeconds)
        }
        if (((Get-Date) - $t0).TotalSeconds -gt 300) {
            Clear-StatusLine
            Stop-Job $job
            Remove-Job $job -Force
            throw "remote verify timed out after 300s for $RemoteFile -- link dead"
        }
    }
    Clear-StatusLine
    $raw = @(Receive-Job $job)
    Remove-Job $job -Force
    $exitLine = @($raw | Where-Object { "$_" -match '^SSH-EXIT:' })[-1]
    $exit = if ($exitLine) { [int]("$exitLine" -replace '^SSH-EXIT:', '') } else { -1 }
    $errs = @($raw | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] } |
              ForEach-Object { $_.Exception.Message })
    $out  = @($raw | Where-Object { "$_" -match '^\d+$' })
    if ($exit -ne 0 -or $out.Count -lt 2) {
        $detail = if ($errs.Count -gt 0) { " ($($errs -join '; '))" } else { '' }
        throw "remote integrity check failed for $RemoteFile$detail"
    }
    $entries = [long]$out[0].Trim(); $bytes = [long]$out[1].Trim()
    if ($ExpectedEntries -ge 0 -and $entries -lt $ExpectedEntries) {
        throw "archive lists $entries entries, expected >= $ExpectedEntries"
    }
    Write-Log -Level INFO -Message ("  remote verify finished in {0:n0}s" -f ((Get-Date) - $t0).TotalSeconds)
    return @{ Entries = $entries; Bytes = $bytes }
}

function Send-BackupManifest {
    # Small JSON inventory of the backup set -- the future restore flow reads
    # this to know what exists before touching anything.
    param(
        [string]$SshPrefix, [string]$RemoteDir, [string]$Stamp,
        [object[]]$Archives
    )
    $json = [PSCustomObject]@{
        createdAt = (Get-Date).ToString('o')
        machine   = $env:COMPUTERNAME
        user      = $env:USERNAME
        archives  = @($Archives)
    } | ConvertTo-Json -Depth 5
    $tmp = Join-Path $env:TEMP "anni-backup-manifest-$Stamp.json"
    [System.IO.File]::WriteAllText($tmp, $json, (New-Object System.Text.UTF8Encoding($false)))
    $remoteFile = "$RemoteDir/backup-manifest-$Stamp.json"
    & cmd.exe /c "ssh $SshPrefix `"cat > '$remoteFile'`" < `"$tmp`""
    Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    if ($LASTEXITCODE -ne 0) { Write-Log -Level WARN -Message "manifest upload failed (non-fatal): $remoteFile" }
    else { Write-Log -Level OK -Message "manifest -> $remoteFile" }
}

# --- phase entry point ---------------------------------------------------------

function Invoke-BackupPhase {
    param(
        [Parameter(Mandatory)]$Manifest,
        [switch]$DryRun
    )
    $repoRoot = Split-Path -Parent $PSScriptRoot
    $b        = $Manifest.Backup
    $stamp    = Get-Date -Format 'yyyyMMdd-HHmmss'
    # Path::Combine, not Join-Path: Join-Path resolves the drive and would
    # throw on a missing/absent LocalPath even in -DryRun.
    $dest     = [System.IO.Path]::Combine($b.LocalPath, "backup-$stamp")

    if ($DryRun) {
        Write-Log -Level WARN -Message "[dry-run] would export state to $dest"
        if ($b.Remote.Enabled) {
            $r = $b.Remote
            Write-Log -Level WARN -Message "[dry-run] would push archives to $($r.User)@$($r.Host):$($r.Path)/"
            foreach ($s in @($b.Sources) | Where-Object { $_ -and $_.Path }) {
                if (Test-Path -LiteralPath $s.Path) {
                    $chunks = Get-BackupChunks -Root $s.Path -Exclude ([string[]]$s.Exclude)
                    $files  = $chunks.Values | ForEach-Object { $_ }
                    $bytes  = ($files | Measure-Object -Property Length -Sum).Sum
                    Write-Log -Level WARN -Message ("[dry-run]   {0}: {1:n0} files, ~{2:n1} GB in {3} chunk(s)" -f $s.Path, @($files).Count, ($bytes / 1GB), $chunks.Count)
                } else {
                    Write-Log -Level WARN -Message "[dry-run]   $($s.Path): NOT FOUND (skipped at run time)"
                }
            }
        }
        return
    }

    # --- 1. local state export (warn + continue if LocalPath unavailable) ------
    $localOk = $false
    try {
        New-Item -ItemType Directory -Path $dest -Force | Out-Null
        New-Item -ItemType Directory -Path (Join-Path $dest 'profile') -Force | Out-Null
        New-Item -ItemType Directory -Path (Join-Path $dest 'reg') -Force | Out-Null

        try {
            & winget export --output (Join-Path $dest 'apps.json') --accept-source-agreements | Out-Null
            Write-Log -Level OK -Message 'winget app list exported.'
        } catch {
            Write-Log -Level WARN -Message "winget export failed: $($_.Exception.Message)"
        }

        Copy-Item -Path (Join-Path $repoRoot 'profile\*.psd1') -Destination (Join-Path $dest 'profile') -Force
        Write-Log -Level OK -Message 'profile manifests copied.'

        $regKeys = @{
            'explorer-advanced.reg' = 'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced'
            'personalize.reg'       = 'HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
            'search.reg'            = 'HKCU\Software\Microsoft\Windows\CurrentVersion\Search'
        }
        foreach ($file in $regKeys.Keys) {
            & reg.exe export $regKeys[$file] (Join-Path $dest "reg\$file") /y *> $null
        }
        Write-Log -Level OK -Message 'registry keys exported.'

        [PSCustomObject]@{
            createdAt = (Get-Date).ToString('o')
            machine   = $env:COMPUTERNAME
            user      = $env:USERNAME
            contents  = @('apps.json', 'profile/*.psd1', 'reg/*.reg')
        } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $dest 'manifest.json') -Encoding UTF8

        Write-Log -Level OK -Message "State export written to $dest"
        $localOk = $true
    } catch {
        Write-Log -Level WARN -Message "Local export to $($b.LocalPath) failed: $($_.Exception.Message) -- continuing."
    }

    # --- 2. remote archive push + verify ---------------------------------------
    if (-not $b.Remote.Enabled) { return }

    $r      = $b.Remote
    $conn   = Invoke-BackupRemotePreflight -Remote $r   # throws on failure
    $spec   = $conn.Spec
    $sshPre = ConvertTo-CmdArgs (@($conn.SshArgs) + $spec)

    $pushes = @()

    # 2a. the state export itself, when it was written
    if ($localOk) {
        $pushes += @{
            RemoteFile      = "$($r.Path)/state-export-$stamp.tar.gz"
            TarArgs         = "-czf - -C `"$($b.LocalPath)`" `"backup-$stamp`""
            Label           = 'state export'
            ExpectedEntries = -1
        }
    }

    # 2b. configured sources -- chunked per top-level dir, each retryable
    $listPaths = @{}
    foreach ($s in @($b.Sources) | Where-Object { $_ -and $_.Path }) {
        if (-not (Test-Path -LiteralPath $s.Path)) {
            Write-Log -Level WARN -Message "source not found, skipping: $($s.Path)"
            continue
        }
        $leaf   = ((Split-Path $s.Path -Leaf) -replace '[^\w.-]', '_').ToLower()
        $chunks = Get-BackupChunks -Root $s.Path -Exclude ([string[]]$s.Exclude)
        $totalBytes = 0; $totalFiles = 0
        foreach ($cn in $chunks.Keys) {
            $totalFiles += $chunks[$cn].Count
            $totalBytes += ($chunks[$cn] | Measure-Object -Property Length -Sum).Sum
        }
        Write-Log -Level INFO -Message ("{0}: {1:n0} files, ~{2:n1} GB in {3} top-level chunk(s)" -f $s.Path, $totalFiles, ($totalBytes / 1GB), $chunks.Count)
        # Sub-split oversized chunks into ~2 GB parts: Vault is 10 files /
        # 10.5 GB -- one retry there would cost the whole chunk. A dropped
        # part only re-sends ~2 GB (~8 min at 4 MB/s).
        $maxPartBytes = 2GB
        foreach ($cn in ($chunks.Keys | Sort-Object)) {
            $parts = @(); $cur = @(); $curBytes = 0L
            foreach ($f in $chunks[$cn]) {
                if ($curBytes -ge $maxPartBytes -and $cur.Count -gt 0) { $parts += ,$cur; $cur = @(); $curBytes = 0L }
                $cur += $f; $curBytes += $f.Length
            }
            if ($cur.Count -gt 0) { $parts += ,$cur }
            for ($i = 0; $i -lt $parts.Count; $i++) {
                $part     = $parts[$i]
                $suffix   = if ($parts.Count -gt 1) { '{0}-{1:d2}' -f $cn, ($i + 1) } else { $cn }
                $safe     = ($suffix -replace '[^\w.-]', '_')
                $listPath = Join-Path $env:TEMP "anni-backup-$leaf-$safe-$stamp.txt"
                New-BackupFileList -Files $part -ListPath $listPath
                $listPaths["$leaf-$safe"] = $listPath
                $partBytes = [long]($part | Measure-Object -Property Length -Sum).Sum
                $pushes += @{
                    RemoteFile      = "$($r.Path)/$leaf-$safe-$stamp.tar.gz"
                    TarArgs         = "-czf - -C `"$($s.Path)`" -T `"$listPath`""
                    Label           = "$($s.Path)\$suffix"
                    ExpectedEntries = [long]$part.Count
                    RawBytes        = $partBytes
                }
                Write-Log -Level INFO -Message ("  chunk {0,-14} {1,7:n0} files, ~{2:n2} GB -> {3}" -f $suffix, $part.Count, ($partBytes / 1GB), "$leaf-$safe-$stamp.tar.gz")
            }
        }
    }

    $failures = @()
    $archives = @()
    $maxTries = 3
    try {
        foreach ($p in $pushes) {
            $done = $false
            for ($attempt = 1; $attempt -le $maxTries -and -not $done; $attempt++) {
                try {
                    $v = $null
                    if ($attempt -gt 1) {
                        # A failed attempt may have completed the upload and
                        # only died during verify -- if the remote file already
                        # validates, don't re-stream it.
                        Write-Log -Level INFO -Message 'checking whether the previous attempt left a complete remote archive...'
                        try {
                            $v = Test-RemoteArchive -SshArgs $conn.SshArgs -Spec $spec `
                                    -RemoteFile $p.RemoteFile -ExpectedEntries $p.ExpectedEntries
                            Write-Log -Level OK -Message "previous attempt's archive verifies -- skipping re-push"
                        } catch {
                            Write-Log -Level INFO -Message "remote archive incomplete -- re-pushing"
                            $v = $null
                        }
                    }
                    if (-not $v) {
                        Invoke-TarSshPush -SshPrefix $sshPre -RemoteFile $p.RemoteFile -TarArgs $p.TarArgs `
                                -SshArgs $conn.SshArgs -Spec $spec -Label $p.Label `
                                -ExpectedRawBytes ([long]$p.RawBytes)
                        $v = Test-RemoteArchive -SshArgs $conn.SshArgs -Spec $spec `
                                -RemoteFile $p.RemoteFile -ExpectedEntries $p.ExpectedEntries
                    }
                    $archives += [PSCustomObject]@{
                        file     = (Split-Path $p.RemoteFile -Leaf)
                        source   = $p.Label
                        bytes    = $v.Bytes
                        entries  = $v.Entries
                        verified = $true
                    }
                    Write-Log -Level OK -Message ("verified: {0}  ({1:n0} entries, {2:n1} MB)" -f $p.RemoteFile, $v.Entries, ($v.Bytes / 1MB))
                    $done = $true
                } catch {
                    if ($attempt -lt $maxTries) {
                        Write-Log -Level WARN -Message "push attempt $attempt/$maxTries failed for $($p.Label): $($_.Exception.Message) -- retrying"
                        Start-Sleep -Seconds 5
                    } else {
                        $failures += "$($p.Label): $($_.Exception.Message)"
                        Write-Log -Level WARN -Message "push failed for $($p.Label) after $maxTries attempts."
                    }
                }
            }
        }
    } finally {
        foreach ($lp in $listPaths.Values) {
            Remove-Item -LiteralPath $lp -Force -ErrorAction SilentlyContinue
        }
    }

    if ($archives.Count -gt 0) {
        Send-BackupManifest -SshPrefix $sshPre -RemoteDir $r.Path -Stamp $stamp -Archives $archives
    }
    if ($failures.Count -gt 0) {
        throw "Backup incomplete -- $($failures.Count) of $($pushes.Count) archives failed: $($failures -join ' | ')"
    }
    if ($pushes.Count -gt 0) {
        Write-Log -Level OK -Message "Remote backup complete + verified ($($archives.Count) archives): $spec`:$($r.Path)/"
    }
}
