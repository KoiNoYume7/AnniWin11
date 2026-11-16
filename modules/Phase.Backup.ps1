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
        $title = 'Backup :: state export + remote archive'
    } else {
        $items += "local archives: $($b.LocalPath)\backup-<stamp>\archives\  (chunked tar.gz, tar -tf verified)"
        foreach ($s in @($b.Sources) | Where-Object { $_ -and $_.Path }) {
            $items += "archive source $($s.Path) -> local, chunked per top-level dir + retried (excl: $($s.Exclude -join ', '))"
        }
        $title = 'Backup :: state export + local archives'
    }
    return @{ Title = $title; Items = $items; Risk = $false }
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
        # A line longer than the window wraps; the next \r then rewinds only
        # the wrapped row and fragments pile up. Clamp instead.
        if ($Text.Length -gt ($w - 1)) { $Text = $Text.Substring(0, $w - 1) }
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
        [long]$ExpectedRawBytes = 0, # uncompressed hint for context lines
        # Overall-run context so the live line shows "chunk 3/6, 2.5/15.1 GB"
        # instead of only this chunk's own numbers -- the thing that tells you
        # a one-hour transfer is actually advancing.
        [int]$Index           = 0,
        [int]$Count           = 0,
        [long]$OverallDoneRaw = 0,
        [long]$OverallTotalRaw = 0
    )
    # cmd.exe pipeline, not PowerShell -- PS pipelines can corrupt binary data.
    # tar's stderr goes to a temp file (not the console): on a live tree tar
    # prints a line per vanished source file, which would otherwise shred the
    # in-place status line. We summarise the file after the push instead.
    $tarErr  = Join-Path $env:TEMP ("anni-tarerr-" + [guid]::NewGuid().ToString('N') + ".log")
    $cmdLine = "tar $TarArgs 2>`"$tarErr`" | ssh $SshPrefix `"cat > '$RemoteFile'`""
    $ctx = if ($ExpectedRawBytes -gt 0) { " (~{0:n2} GB raw)" -f ($ExpectedRawBytes / 1GB) } else { '' }
    $pos = if ($Count -gt 0) { "[$Index/$Count] " } else { '' }
    Write-Log -Level STEP -Message "pushing $pos-> $RemoteFile$ctx"
    Write-Log -Level DEBUG -Message "pipeline: $cmdLine"
    # Poll the remote file size so a multi-GB push has a visible heartbeat.
    $proc = Start-Process -FilePath cmd.exe -ArgumentList '/c', $cmdLine -NoNewWindow -PassThru
    Write-Log -Level DEBUG -Message ("push process started (pid {0}); remote probe every 10s; status line: {1}" -f $proc.Id, $(if ([Console]::IsOutputRedirected) { 'appended (stdout redirected)' } else { 'in-place, 1s tick' }))

    # Overall suffix is constant for this chunk; completed-chunk granularity.
    $overall = if ($OverallTotalRaw -gt 0) {
        "  |  overall {0:n1}/{1:n1} GB" -f ($OverallDoneRaw / 1GB), ($OverallTotalRaw / 1GB)
    } else { '' }

    $pollEvery  = 10            # seconds between remote stat probes
    $spin       = '|/-\'
    $tick       = 0
    $lastSize   = -1L
    $rate       = 0.0           # MB/s from the last observed growth window
    $lastGrowth = Get-Date
    $started    = Get-Date
    $maxStall   = 0
    $lastPerm   = Get-Date

    # Decoupled display: tick the line every 1s (so it visibly moves and never
    # looks frozen) but only touch the network on the 10s probe. Fewer SSH
    # connections competing with the upload, livelier line.
    while (-not $proc.HasExited) {
        Start-Sleep -Seconds 1
        $tick++
        $now = Get-Date
        $el  = ($now - $started).ToString('mm\:ss')
        $sp  = $spin[$tick % $spin.Length]

        if ($tick % $pollEvery -eq 0) {
            $r  = Invoke-SshCommand -SshArgs $SshArgs -Spec $Spec -RemoteCommand "stat -c%s '$RemoteFile'" -TimeoutSec 15
            $sz = if (-not $r.TimedOut -and $r.Exit -eq 0 -and $r.Output) { "$($r.Output[0])" } else { '' }
            Write-Log -Level DEBUG -Message ("{0}: probe -> {1}" -f $Label, $(if ($sz) { "$sz bytes" } elseif ($r.TimedOut) { 'timed out' } else { "no size (exit $($r.Exit))" }))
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
                } else {
                    $maxStall = [Math]::Max($maxStall, [int]($now - $lastGrowth).TotalSeconds)
                }
            }
        }

        # Build the line every tick from the latest known numbers.
        if ($lastSize -le 0) {
            # No bytes on the remote yet: tar is still scanning + compressing
            # and buffering before the first flush. This is NORMAL at the start
            # of every chunk (text/code can take 20-40s) -- say so, don't cry
            # "unreachable" and make a healthy push look dead.
            $waited = [int]($now - $started).TotalSeconds
            $s = "  {0}{1} {2}  |  compressing + buffering ({3}s, no bytes flushed yet)  |  {4} elapsed{5}" -f $pos, $sp, $Label, $waited, $el, $overall
        } else {
            $stalled = [int]($now - $lastGrowth).TotalSeconds
            if ($stalled -ge 30) {
                $s = "  {0}{1} {2}  |  holding {3:n2} GB  |  STALLED {4}s (auto-kill ~240s)  |  {5} elapsed{6}" -f $pos, $sp, $Label, ($lastSize / 1GB), $stalled, $el, $overall
            } else {
                $rateStr = if ($rate -gt 0) { "{0:n1} MB/s" -f $rate } else { '-- MB/s' }
                $s = "  {0}{1} {2}  |  {3:n2} GB sent  |  {4}  |  {5} elapsed{6}" -f $pos, $sp, $Label, ($lastSize / 1GB), $rateStr, $el, $overall
            }
        }
        Write-StatusLine $s
        # Same periodic-permanent guarantee as the local push: proof of life
        # in the log + any console even if the in-place line can't render.
        if (($now - $lastPerm).TotalSeconds -ge 25) {
            Clear-StatusLine
            Write-Log -Level INFO -Message ($s.Trim())
            $lastPerm = $now
        }

        # Backstop kill: if the session never established (pre-auth stall the
        # keepalives can't cover), the remote file stays at 0 bytes and the
        # local ssh can hang forever. Give growth a hard ceiling.
        if ($lastSize -le 0 -and ($now - $started).TotalSeconds -gt 240) {
            Clear-StatusLine
            Write-Log -Level WARN -Message ("{0}: no remote bytes after 240s -- killing stalled push process" -f $Label)
            try { $proc.Kill() } catch {}
            Remove-Item -LiteralPath $tarErr -Force -ErrorAction SilentlyContinue
            throw "push stalled before first byte -- link dead"
        }
    }
    $proc.WaitForExit()
    Clear-StatusLine
    $took = ((Get-Date) - $started).ToString('mm\:ss')
    if ($lastSize -gt 0) {
        Write-Log -Level INFO -Message ("push exited (code {0}) after {1}; {2:n2} GB landed remote (confirmed at verify)" -f $proc.ExitCode, $took, ($lastSize / 1GB))
    } else {
        # Small/fast archives finish before the first 10s probe -- that's fine,
        # verify reports the real size next.
        Write-Log -Level INFO -Message ("push exited (code {0}) after {1}; size confirmed at verify" -f $proc.ExitCode, $took)
    }

    # Summarise tar's stderr: on a live tree it's one "vanished/couldn't stat"
    # line per source file that disappeared between scan and read -- benign
    # (verify re-counts what actually made it in). Collapse to a count + a
    # sample; dump the lot only in verbose. Real tar failures still surface
    # here AND fail the integrity check in Test-RemoteArchive.
    $tarWarnings = @(Get-Content -LiteralPath $tarErr -ErrorAction SilentlyContinue |
                     Where-Object { $_ -and $_ -notmatch 'Error exit delayed' })
    if ($tarWarnings.Count -gt 0) {
        $sample = ($tarWarnings[0] -replace '^tar:\s*', '').Trim()
        Write-Log -Level WARN -Message ("{0}: tar reported {1} source warning(s) (e.g. '{2}') -- usually files that vanished mid-archive; archive integrity is checked next" -f $Label, $tarWarnings.Count, $sample)
        foreach ($w in $tarWarnings) { Write-Log -Level DEBUG -Message "  tar: $w" }
    }
    Remove-Item -LiteralPath $tarErr -Force -ErrorAction SilentlyContinue

    if ($proc.ExitCode -ne 0) { throw "tar|ssh push failed (exit $($proc.ExitCode))" }
}

function Test-RemoteArchive {
    # Prove the uploaded archive is complete, not just present: tar -tzf reads
    # the WHOLE gzip stream remotely, and we capture tar's REAL exit code, so a
    # truncated/corrupt upload fails here. The entry count is informational --
    # a count below the pre-scan means source files vanished mid-archive (live
    # tree), which is warned, not failed, unless it's a gross (>50%) shortfall.
    param(
        [string[]]$SshArgs,
        [string]$Spec,
        [string]$RemoteFile,
        [long]$ExpectedEntries = -1
    )
    # --warning=no-unknown-keyword: Windows bsdtar writes PAX headers
    # (SCHILY.fflags) that make GNU tar warn on every entry -- thousands of
    # stderr lines that are pure noise and, under EAP=Stop, fatal.
    #
    # tar -tzf reads the WHOLE gzip stream, so truncation/corruption makes it
    # exit non-zero -- but we must SEE that exit. The old form
    #   tar -tzf F | wc -l && wc -c < F
    # reported wc's exit (always 0), hiding a truncated upload; the entry count
    # was then the only truncation signal, which also (wrongly) failed backups
    # when a few source files vanished mid-archive on a live tree. Instead:
    # list to a temp file in ONE pass, capture tar's real exit as TAR:$?, then
    # cheap counts (wc -c on a regular file is an fstat, not a second read).
    $tmp = '/tmp/anni-verify.$$'   # single-quoted: literal $$ (remote shell PID)
    $rc  = "tar --warning=no-unknown-keyword -tzf '$RemoteFile' >$tmp 2>/dev/null; echo TAR:`$?; wc -l <$tmp; wc -c <'$RemoteFile'; rm -f $tmp"
    Write-Log -Level INFO -Message "verifying -> $RemoteFile (remote tar -tzf reads the whole stream)"
    $job = Start-Job -ScriptBlock {
        param($a, $s, $c)
        $ErrorActionPreference = 'Continue'
        $PSNativeCommandUseErrorActionPreference = $false
        & ssh @a $s $c 2>&1
        "SSH-EXIT:$LASTEXITCODE"
    } -ArgumentList $SshArgs, $Spec, $rc
    $t0   = Get-Date
    $spin = '|/-\'
    $tick = 0
    $permAt = 0
    while ($job.State -eq 'Running') {
        Start-Sleep -Seconds 1
        $tick++
        $elapsed = ((Get-Date) - $t0).TotalSeconds
        if ($job.State -eq 'Running') {
            Write-StatusLine ("  {0} verifying {1} ... {2:n0}s (reading whole gzip stream)" -f $spin[$tick % $spin.Length], (Split-Path $RemoteFile -Leaf), $elapsed)
            if ($elapsed - $permAt -ge 25) {
                Clear-StatusLine
                Write-Log -Level INFO -Message ("still verifying {0}... {1:n0}s" -f (Split-Path $RemoteFile -Leaf), $elapsed)
                $permAt = $elapsed
            }
        }
        # 600s ceiling: a 10 GB archive on the Pi already reads in ~256s, so
        # 300s risked false-failing a good archive on a slow decompress. This
        # is only a dead-link backstop, not a performance target.
        if ($elapsed -gt 600) {
            Clear-StatusLine
            Stop-Job $job
            Remove-Job $job -Force
            throw "remote verify timed out after 600s for $RemoteFile -- link dead"
        }
    }
    Clear-StatusLine
    $raw = @(Receive-Job $job)
    Remove-Job $job -Force
    $exitLine = @($raw | Where-Object { "$_" -match '^SSH-EXIT:' })[-1]
    $exit = if ($exitLine) { [int]("$exitLine" -replace '^SSH-EXIT:', '') } else { -1 }
    $tarLine = @($raw | Where-Object { "$_" -match '^TAR:' })[-1]
    $tarExit = if ($tarLine) { [int]("$tarLine" -replace '^TAR:', '') } else { -1 }
    $errs = @($raw | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] } |
              ForEach-Object { $_.Exception.Message })
    $out  = @($raw | Where-Object { "$_" -match '^\d+$' })
    # Integrity gate: ssh must have run (SSH-EXIT 0) AND tar must have read the
    # whole gzip without error (TAR 0). A truncated/corrupt upload fails here.
    if ($exit -ne 0 -or $tarExit -ne 0 -or $out.Count -lt 2) {
        $detail = if ($errs.Count -gt 0) { " ($($errs -join '; '))" } else { '' }
        throw "remote integrity check failed for $RemoteFile (ssh=$exit tar=$tarExit)$detail"
    }
    $entries = [long]$out[0].Trim(); $bytes = [long]$out[1].Trim()
    # The stream verified intact above. A count below the pre-scan is NOT
    # corruption -- it means source files vanished between scan and tar's read
    # (normal on a live tree: build output, logs, or this tool's own run
    # writing under the source root). Warn, don't fail... unless the shortfall
    # is gross (>50%), which means the source changed drastically / wrong dir,
    # and the archive, though valid, isn't a backup worth trusting.
    if ($ExpectedEntries -ge 0 -and $entries -lt $ExpectedEntries) {
        $missing = $ExpectedEntries - $entries
        if ($entries -lt [long][Math]::Floor($ExpectedEntries * 0.5)) {
            throw "archive lists $entries entries, scanned $ExpectedEntries ($missing missing, >50% short) -- source changed drastically; not trusting this archive"
        }
        Write-Log -Level WARN -Message ("  {0}: {1:n0} entries archived, {2:n0} scanned ({3:n0} source file(s) vanished during archiving -- stream verified intact)" -f (Split-Path $RemoteFile -Leaf), $entries, $ExpectedEntries, $missing)
    }
    Write-Log -Level INFO -Message ("  remote verify finished in {0:n0}s" -f ((Get-Date) - $t0).TotalSeconds)
    return @{ Entries = $entries; Bytes = $bytes }
}

function Invoke-TarLocalPush {
    # Local-mode sibling of the SSH push: tar writes the archive file directly
    # and we poll the LOCAL file size for the same live status line. No ssh,
    # no remote stat -- the target file itself is the progress signal.
    param(
        [string]$LocalFile,
        [string]$TarArgs,            # -czf - -C "<root>" -T "<list>" (stdout)
        [string]$Label,
        [long]$ExpectedRawBytes = 0,
        [int]$Index = 0, [int]$Count = 0,
        [long]$OverallDoneRaw = 0, [long]$OverallTotalRaw = 0
    )
    $tarErr  = Join-Path $env:TEMP ("anni-tarerr-" + [guid]::NewGuid().ToString('N') + ".log")
    # stdout redirect, not -f "D:\file": the drive letter would be parsed as
    # an rmt host and --force-local is missing on older System32 bsdtar.
    $cmdLine = "tar $TarArgs 2>`"$tarErr`" > `"$LocalFile`""
    $ctx = if ($ExpectedRawBytes -gt 0) { " (~{0:n2} GB raw)" -f ($ExpectedRawBytes / 1GB) } else { '' }
    $pos = if ($Count -gt 0) { "[$Index/$Count] " } else { '' }
    Write-Log -Level STEP -Message "archiving $pos-> $LocalFile$ctx"
    Write-Log -Level DEBUG -Message "pipeline: $cmdLine"
    $proc = Start-Process -FilePath cmd.exe -ArgumentList '/c', $cmdLine -NoNewWindow -PassThru
    Write-Log -Level DEBUG -Message "archive process started (pid $($proc.Id))"

    $overall = if ($OverallTotalRaw -gt 0) {
        "  |  overall {0:n1}/{1:n1} GB" -f ($OverallDoneRaw / 1GB), ($OverallTotalRaw / 1GB)
    } else { '' }
    $spin = '|/-\'; $tick = 0
    $lastSize = -1L; $rate = 0.0; $lastGrowth = Get-Date; $started = Get-Date; $maxStall = 0
    $lastPerm = Get-Date
    while (-not $proc.HasExited) {
        Start-Sleep -Seconds 1; $tick++
        $now = Get-Date
        $el  = ($now - $started).ToString('mm\:ss')
        $sp  = $spin[$tick % $spin.Length]
        $sz  = (Get-Item -LiteralPath $LocalFile -ErrorAction SilentlyContinue).Length
        if ($null -eq $sz) { $sz = 0 }
        if ($sz -gt $lastSize) {
            $gap  = [Math]::Max(($now - $lastGrowth).TotalSeconds, 1)
            $rate = ($sz - [Math]::Max($lastSize, 0)) / $gap / 1MB
            $lastSize = $sz; $lastGrowth = $now; $maxStall = 0
            $s = "  {0}{1} {2}  |  {3:n2} GB written  |  {4:n1} MB/s  |  {5} elapsed{6}" -f $pos, $sp, $Label, ($sz / 1GB), $rate, $el, $overall
        } else {
            $stalled  = [int]($now - $lastGrowth).TotalSeconds
            $maxStall = [Math]::Max($maxStall, $stalled)
            if ($lastSize -le 0) {
                $s = "  {0}{1} {2}  |  compressing + buffering ({3}s)  |  {4} elapsed{5}" -f $pos, $sp, $Label, $stalled, $el, $overall
            } elseif ($stalled -ge 30) {
                $s = "  {0}{1} {2}  |  holding {3:n2} GB  |  STALLED {4}s (auto-kill ~240s)  |  {5} elapsed{6}" -f $pos, $sp, $Label, ($lastSize / 1GB), $stalled, $el, $overall
            } else {
                $rateStr = if ($rate -gt 0) { "{0:n1} MB/s" -f $rate } else { '-- MB/s' }
                $s = "  {0}{1} {2}  |  {3:n2} GB written  |  {4}  |  {5} elapsed{6}" -f $pos, $sp, $Label, ($lastSize / 1GB), $rateStr, $el, $overall
            }
        }
        Write-StatusLine $s
        # Permanent progress line every 25s: if the in-place line can't render
        # in this console at all, these still prove the push is alive -- and
        # they land in the log file either way.
        if (($now - $lastPerm).TotalSeconds -ge 25) {
            Clear-StatusLine
            Write-Log -Level INFO -Message ($s.Trim())
            $lastPerm = $now
        }
        # A hung USB target shows as zero growth; kill rather than wait forever.
        if (($now - $lastGrowth).TotalSeconds -gt 240) {
            Clear-StatusLine
            Write-Log -Level WARN -Message ("{0}: no archive growth in 240s -- killing (target drive gone?)" -f $Label)
            try { $proc.Kill() } catch {}
            Remove-Item -LiteralPath $tarErr -Force -ErrorAction SilentlyContinue
            throw "local archive stalled -- target drive unresponsive"
        }
    }
    $proc.WaitForExit()
    Clear-StatusLine
    $took = ((Get-Date) - $started).ToString('mm\:ss')
    Write-Log -Level INFO -Message ("archive process exited (code {0}) after {1}; {2:n2} GB written" -f $proc.ExitCode, $took, ([Math]::Max($lastSize, 0) / 1GB))
    # Same tar-stderr summary as the SSH push: vanished source files are
    # benign noise, real failures also fail the integrity check next.
    $tarWarnings = @(Get-Content -LiteralPath $tarErr -ErrorAction SilentlyContinue |
                     Where-Object { $_ -and $_ -notmatch 'Error exit delayed' })
    if ($tarWarnings.Count -gt 0) {
        $sample = ($tarWarnings[0] -replace '^tar:\s*', '').Trim()
        Write-Log -Level WARN -Message ("{0}: tar reported {1} source warning(s) (e.g. '{2}') -- usually files that vanished mid-archive; archive integrity is checked next" -f $Label, $tarWarnings.Count, $sample)
        foreach ($w in $tarWarnings) { Write-Log -Level DEBUG -Message "  tar: $w" }
    }
    Remove-Item -LiteralPath $tarErr -Force -ErrorAction SilentlyContinue
    if ($proc.ExitCode -ne 0) { throw "tar archive failed (exit $($proc.ExitCode))" }
}

function Test-LocalArchive {
    # Local mirror of Test-RemoteArchive: bsdtar -tf reads the whole stream
    # and reports its OWN exit code, so a truncated/corrupt write fails here.
    # Same vanished-source tolerance as the remote verify (live tree).
    param([string]$File, [long]$ExpectedEntries = -1)
    Write-Log -Level INFO -Message "verifying -> $File (tar -tf reads the whole stream)"
    $job = Start-Job -ScriptBlock {
        param($f)
        $PSNativeCommandUseErrorActionPreference = $false
        # Leaf-name relative read: -f/-tf 'D:\file' would be parsed as an rmt
        # host on bsdtar (and --force-local is missing on some builds).
        Push-Location (Split-Path $f -Parent)
        $n = @(& tar -tf (Split-Path $f -Leaf) 2>$null).Count
        $code = $LASTEXITCODE
        Pop-Location
        "ENTRIES:$n"
        "TAR-EXIT:$code"
    } -ArgumentList $File
    $t0 = Get-Date; $spin = '|/-\'; $tick = 0; $permAt = 0
    while ($job.State -eq 'Running') {
        Start-Sleep -Seconds 1; $tick++
        $elapsed = ((Get-Date) - $t0).TotalSeconds
        if ($job.State -eq 'Running') {
            Write-StatusLine ("  {0} verifying {1} ... {2:n0}s (reading whole gzip stream)" -f $spin[$tick % $spin.Length], (Split-Path $File -Leaf), $elapsed)
            if ($elapsed - $permAt -ge 25) {
                Clear-StatusLine
                Write-Log -Level INFO -Message ("still verifying {0}... {1:n0}s" -f (Split-Path $File -Leaf), $elapsed)
                $permAt = $elapsed
            }
        }
        if ($elapsed -gt 600) {
            Clear-StatusLine
            Stop-Job $job; Remove-Job $job -Force
            throw "local verify timed out after 600s for $File"
        }
    }
    Clear-StatusLine
    $raw = @(Receive-Job $job)
    Remove-Job $job -Force
    $tarLine  = @($raw | Where-Object { "$_" -match '^TAR-EXIT:' })[-1]
    $tarExit  = if ($tarLine) { [int]("$tarLine" -replace '^TAR-EXIT:', '') } else { -1 }
    $entLine  = @($raw | Where-Object { "$_" -match '^ENTRIES:' })[-1]
    $entries  = if ($entLine) { [long]("$entLine" -replace '^ENTRIES:', '') } else { 0 }
    if ($tarExit -ne 0) { throw "local archive failed integrity (tar exit $tarExit): $File" }
    $bytes = (Get-Item -LiteralPath $File).Length
    if ($ExpectedEntries -ge 0 -and $entries -lt $ExpectedEntries) {
        $missing = $ExpectedEntries - $entries
        if ($entries -lt [long][Math]::Floor($ExpectedEntries * 0.5)) {
            throw "archive lists $entries entries, scanned $ExpectedEntries ($missing missing, >50% short) -- source changed drastically; not trusting this archive"
        }
        Write-Log -Level WARN -Message ("  {0}: {1:n0} entries archived, {2:n0} scanned ({3:n0} source file(s) vanished during archiving -- stream verified intact)" -f (Split-Path $File -Leaf), $entries, $ExpectedEntries, $missing)
    }
    Write-Log -Level INFO -Message ("  local verify finished in {0:n0}s" -f ((Get-Date) - $t0).TotalSeconds)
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
        } else {
            Write-Log -Level WARN -Message "[dry-run] would write local archives to $dest\archives\"
        }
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

    # --- 2. archive push + verify ----------------------------------------------
    # Remote (SSH) when enabled AND reachable; otherwise archives are written
    # into the local backup dir. A dead remote degrades to local with a loud
    # banner -- the sources still get archived somewhere instead of nowhere.
    $remoteOn = [bool]$b.Remote.Enabled
    $r      = $b.Remote
    $conn   = $null; $spec = $null; $sshPre = $null
    if ($remoteOn) {
        try {
            $conn   = Invoke-BackupRemotePreflight -Remote $r   # throws on failure
            $spec   = $conn.Spec
            $sshPre = ConvertTo-CmdArgs (@($conn.SshArgs) + $spec)
        } catch {
            Write-Log -Level WARN -Message '=================================================================='
            Write-Log -Level WARN -Message "REMOTE UNREACHABLE -- degrading to local archives: $($_.Exception.Message)"
            Write-Log -Level WARN -Message "  Sources will be archived on LOCAL disk instead of pushed offsite."
            Write-Log -Level WARN -Message '=================================================================='
            $remoteOn = $false
        }
    }

    $archDir = $null
    if (-not $remoteOn) {
        if (-not $localOk) {
            Write-Log -Level WARN -Message 'No remote AND no local target (LocalPath unavailable) -- sources skipped entirely.'
            return
        }
        $archDir = Join-Path $dest 'archives'
        New-Item -ItemType Directory -Path $archDir -Force | Out-Null
        Write-Log -Level INFO -Message "local archive mode -> $archDir"
    }

    $pushes = @()

    # 2a. the state export itself, when it was written
    if ($localOk) {
        if ($remoteOn) {
            $pushes += @{
                Mode            = 'remote'
                RemoteFile      = "$($r.Path)/state-export-$stamp.tar.gz"
                TarArgs         = "-czf - -C `"$($b.LocalPath)`" `"backup-$stamp`""
                Label           = 'state export'
                ExpectedEntries = -1
            }
        } else {
            $lf = Join-Path $archDir "state-export-$stamp.tar.gz"
            # --exclude keeps the archives dir out of its own export tar.
            # tar writes to STDOUT (-f -) and cmd redirects to the file: a
            # drive-letter -f arg gets parsed as an rmt host ("D") on bsdtar,
            # and --force-local isn't supported on every Windows build.
            $pushes += @{
                Mode            = 'local'
                LocalFile       = $lf
                TarArgs         = "-czf - --exclude `"backup-$stamp/archives`" -C `"$($b.LocalPath)`" `"backup-$stamp`""
                Label           = 'state export'
                ExpectedEntries = -1
                RawBytes        = 0
            }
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
                $arcName  = "$leaf-$safe-$stamp.tar.gz"
                if ($remoteOn) {
                    $pushes += @{
                        Mode            = 'remote'
                        RemoteFile      = "$($r.Path)/$arcName"
                        TarArgs         = "-czf - -C `"$($s.Path)`" -T `"$listPath`""
                        Label           = "$($s.Path)\$suffix"
                        ExpectedEntries = [long]$part.Count
                        RawBytes        = $partBytes
                    }
                } else {
                    $lf = Join-Path $archDir $arcName
                    $pushes += @{
                        Mode            = 'local'
                        LocalFile       = $lf
                        TarArgs         = "-czf - -C `"$($s.Path)`" -T `"$listPath`""
                        Label           = "$($s.Path)\$suffix"
                        ExpectedEntries = [long]$part.Count
                        RawBytes        = $partBytes
                    }
                }
                Write-Log -Level INFO -Message ("  chunk {0,-14} {1,7:n0} files, ~{2:n2} GB -> {3}" -f $suffix, $part.Count, ($partBytes / 1GB), $arcName)
                # A part over the cap means a few very large files that can't be
                # sub-split (tar -T is file-granular). Set expectations: it's a
                # long single stream and a mid-transfer link drop re-sends it whole.
                if ($partBytes -gt [long]($maxPartBytes * 1.5)) {
                    Write-Log -Level WARN -Message ("  {0} is {1:n2} GB in one archive ({2} large file(s), not sub-splittable) -- long single push, re-sent whole on a drop" -f $suffix, ($partBytes / 1GB), $part.Count)
                }
            }
        }
    }

    $failures = @()
    $archives = @()
    $maxTries = 3
    $overallTotalRaw = [long](@($pushes | ForEach-Object { [long]$_.RawBytes }) | Measure-Object -Sum).Sum
    $overallDoneRaw  = 0L
    $idx = 0
    try {
        foreach ($p in $pushes) {
            $idx++
            $done = $false
            for ($attempt = 1; $attempt -le $maxTries -and -not $done; $attempt++) {
                try {
                    $arcDest = if ($p.Mode -eq 'remote') { $p.RemoteFile } else { $p.LocalFile }
                    $v = $null
                    if ($attempt -gt 1) {
                        # A failed attempt may have completed the upload and
                        # only died during verify -- if the file already
                        # validates, don't re-write it.
                        Write-Log -Level INFO -Message 'checking whether the previous attempt left a complete archive...'
                        try {
                            if ($p.Mode -eq 'remote') {
                                $v = Test-RemoteArchive -SshArgs $conn.SshArgs -Spec $spec `
                                        -RemoteFile $p.RemoteFile -ExpectedEntries $p.ExpectedEntries
                            } else {
                                $v = Test-LocalArchive -File $p.LocalFile -ExpectedEntries $p.ExpectedEntries
                            }
                            Write-Log -Level OK -Message "previous attempt's archive verifies -- skipping re-write"
                        } catch {
                            Write-Log -Level INFO -Message "archive incomplete -- re-writing"
                            $v = $null
                        }
                    }
                    if (-not $v) {
                        if ($p.Mode -eq 'remote') {
                            Invoke-TarSshPush -SshPrefix $sshPre -RemoteFile $p.RemoteFile -TarArgs $p.TarArgs `
                                    -SshArgs $conn.SshArgs -Spec $spec -Label $p.Label `
                                    -ExpectedRawBytes ([long]$p.RawBytes) `
                                    -Index $idx -Count $pushes.Count `
                                    -OverallDoneRaw $overallDoneRaw -OverallTotalRaw $overallTotalRaw
                            $v = Test-RemoteArchive -SshArgs $conn.SshArgs -Spec $spec `
                                    -RemoteFile $p.RemoteFile -ExpectedEntries $p.ExpectedEntries
                        } else {
                            Invoke-TarLocalPush -LocalFile $p.LocalFile -TarArgs $p.TarArgs -Label $p.Label `
                                    -ExpectedRawBytes ([long]$p.RawBytes) `
                                    -Index $idx -Count $pushes.Count `
                                    -OverallDoneRaw $overallDoneRaw -OverallTotalRaw $overallTotalRaw
                            $v = Test-LocalArchive -File $p.LocalFile -ExpectedEntries $p.ExpectedEntries
                        }
                    }
                    $archives += [PSCustomObject]@{
                        file     = (Split-Path $arcDest -Leaf)
                        source   = $p.Label
                        bytes    = $v.Bytes
                        entries  = $v.Entries
                        verified = $true
                    }
                    Write-Log -Level OK -Message ("verified {0}/{1}: {2}  ({3:n0} entries, {4:n1} MB)" -f $idx, $pushes.Count, (Split-Path $arcDest -Leaf), $v.Entries, ($v.Bytes / 1MB))
                    $overallDoneRaw += [long]$p.RawBytes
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

    if ($remoteOn) {
        if ($archives.Count -gt 0) {
            Send-BackupManifest -SshPrefix $sshPre -RemoteDir $r.Path -Stamp $stamp -Archives $archives
        }
    } elseif ($archives.Count -gt 0) {
        # Same manifest shape as the remote upload, kept next to the archives.
        $man = [PSCustomObject]@{
            createdAt = (Get-Date).ToString('o')
            machine   = $env:COMPUTERNAME
            user      = $env:USERNAME
            mode      = 'local'
            archives  = @($archives)
        }
        $manPath = Join-Path $dest "backup-manifest-$stamp.json"
        $man | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manPath -Encoding UTF8
        Write-Log -Level OK -Message "manifest -> $manPath"
    }
    if ($failures.Count -gt 0) {
        throw "Backup incomplete -- $($failures.Count) of $($pushes.Count) archives failed: $($failures -join ' | ')"
    }
    if ($pushes.Count -gt 0) {
        if ($remoteOn) {
            Write-Log -Level OK -Message "Remote backup complete + verified ($($archives.Count) archives): $spec`:$($r.Path)/"
        } else {
            Write-Log -Level OK -Message "Local backup complete + verified ($($archives.Count) archives): $archDir"
        }
    }
}
