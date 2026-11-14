# ============================================================================
#  Log.ps1  --  v2-compatible logging facade over the AnniLog module
#
#  The real engine is lib/AnniLog.psm1 (the shared module, same build as
#  AnniAudio). This file is a thin shim so all existing v2 code can keep
#  calling Write-Log / Write-Section / Initialize-Log / Stop-Log.
#
#  Level mapping (v2 -> AnniLog):  STEP -> INFO,  OK -> SUCCESS,
#                                  WARN -> WARNING, rest pass through.
#
#  Dot-source this file. Compatible with Windows PowerShell 5.1 and pwsh 7+.
# ============================================================================

$script:AnniLogFile      = $null
$script:AnniTranscriptOn = $false

# v2 level -> AnniLog level
$script:AnniLevelMap = @{
    DEBUG = 'DEBUG'
    INFO  = 'INFO'
    STEP  = 'INFO'
    OK    = 'SUCCESS'
    WARN  = 'WARNING'
    ERROR = 'ERROR'
}

function Initialize-Log {
    <#
        Imports AnniLog.psm1, starts the module session on a timestamped file
        inside -LogDir, and optionally starts a console transcript alongside.
    #>
    param(
        [Parameter(Mandatory)][string]$LogDir,
        [string]$MinLevel = 'INFO',
        [switch]$Transcript
    )

    if (-not (Test-Path -LiteralPath $LogDir)) {
        New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
    }

    # -Verbose:$false: when the run is in verbose mode we want OUR DEBUG lines,
    # not PowerShell's "Loading module / Exporting function" import chatter.
    Import-Module (Join-Path $PSScriptRoot 'AnniLog.psm1') -Force -Verbose:$false

    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $script:AnniLogFile = Join-Path $LogDir "anni-$stamp.log"

    $mapped = $script:AnniLevelMap[$MinLevel]
    if (-not $mapped) { $mapped = 'INFO' }
    Initialize-AnniLog -LogFilePath $script:AnniLogFile -LogLevel $mapped -EnableStopwatch

    if ($Transcript) {
        $tpath = Join-Path $LogDir "transcript-$stamp.log"
        try {
            Start-Transcript -Path $tpath -Append -ErrorAction Stop | Out-Null
            $script:AnniTranscriptOn = $true
        } catch {
            $script:AnniTranscriptOn = $false
        }
    }

    Write-Log -Level INFO -Message "Log initialised -> $script:AnniLogFile"
}

function Write-Log {
    <#
        v2 facade: same signature as before. Levels DEBUG, INFO, STEP, OK,
        WARN, ERROR map onto AnniLog's DEBUG/INFO/SUCCESS/WARNING/ERROR.
    #>
    param(
        [ValidateSet('DEBUG','INFO','STEP','OK','WARN','ERROR')]
        [string]$Level = 'INFO',
        [Parameter(Mandatory, Position = 0)][string]$Message
    )

    $prefix = switch ($Level) {
        'STEP'  { '==> ' }
        'OK'    { '  + ' }
        'WARN'  { '  ! ' }
        'ERROR' { '  x ' }
        default { '    ' }
    }

    $mapped = $script:AnniLevelMap[$Level]
    if (-not $mapped) { $mapped = 'INFO' }
    Write-AnniLog -Level $mapped -Message ($prefix + $Message)
}

function Write-Section {
    param([Parameter(Mandatory)][string]$Title)
    Write-Host ''
    Write-Host ("-" * 70) -ForegroundColor DarkGray
    Write-Log -Level STEP -Message $Title
}

function Stop-Log {
    if ($script:AnniTranscriptOn) {
        try { Stop-Transcript | Out-Null } catch { }
        $script:AnniTranscriptOn = $false
    }
    if (Get-Command Close-AnniLog -ErrorAction SilentlyContinue) {
        Close-AnniLog
    }
}
