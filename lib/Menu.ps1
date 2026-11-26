# ============================================================================
#  Menu.ps1  --  interactive entry UX for AnniWin11 v2
#  Splash art (AnniLogo module) + top-level run-mode menu. A bare `anni.bat`
#  picks WHAT to do here before any preflight plan is shown; scriptable
#  paths (-Only/-Yes/-Resume/-DryRun) bypass the menu entirely.
# ============================================================================

# ASCII art moved here from v1's src/Main.ps1 so the v2 entry renders the
# same banner. source: patorjk.com/software/taag/ font "Alligator2"
$script:AnniAsciiLines = @(
    "                                                                                                       ",
    "                                                                                                       ",
    "     :::     ::::    ::: ::::    ::: ::::::::::: :::       ::: ::::::::::: ::::    :::   :::     :::   ",
    "   :+: :+:   :+:+:   :+: :+:+:   :+:     :+:     :+:       :+:     :+:     :+:+:   :+: :+:+:   :+:+:   ",
    "  +:+   +:+  :+:+:+  +:+ :+:+:+  +:+     +:+     +:+       +:+     +:+     :+:+:+  +:+   +:+     +:+   ",
    " +#++:++#++: +#+ +:+ +#+ +#+ +:+ +#+     +#+     +#+  +:+  +#+     +#+     +#+ +:+ +#+   +#+     +#+   ",
    " +#+     +#+ +#+  +#+#+# +#+  +#+#+#     +#+     +#+ +#+#+ +#+     +#+     +#+  +#+#+#   +#+     +#+   ",
    " #+#     #+# #+#   #+#+# #+#   #+#+#     #+#      #+#+# #+#+#      #+#     #+#   #+#+#   #+#     #+#   ",
    " ###     ### ###    #### ###    #### ###########   ###   ###   ########### ###    #### ####### ####### ",
    "                                                                                                       ",
    "                                                                                                       ",
    "                                                                                                       "
)
$script:AnniStartColor = @{ R = 0; G = 255; B = 255 }    # Cyan
$script:AnniEndColor   = @{ R = 255; G = 0; B = 0 }      # Red

function Show-AnniBanner {
    <#
        Renders the ASCII splash. Called BEFORE Initialize-Log: the ANSI
        escape codes would otherwise land in the transcript file. Skipped
        entirely when stdout is redirected (logs/pipes get no escape junk).
        Cosmetic only -- any failure is swallowed.
    #>
    param([Parameter(Mandatory)][string]$Root)
    try {
        if ([Console]::IsOutputRedirected) { return }
        Import-Module (Join-Path $Root 'lib\AnniLogo.psd1') -Force -ErrorAction Stop
        Show-AnniLogo -AsciiLines $script:AnniAsciiLines `
            -StartColor $script:AnniStartColor -EndColor $script:AnniEndColor
    } catch { }
}

function Read-RunMode {
    <#
        Top-level menu. Returns @{ Action = 'run'; Phases = @(...) } or
        @{ Action = 'exit' }. Phase lists are intersected with the enabled
        set by the caller, so disabled phases simply never run.
    #>
    param([Parameter(Mandatory)][string[]]$EnabledPhases)

    Write-Host ''
    Write-Host '  What do you want to do?' -ForegroundColor Cyan
    Write-Host ''
    Write-Host '   [1] Backup now          copy state + file archives to the backup drive'
    Write-Host '   [2] Provision machine   install apps, apply Windows settings, debloat, dev env'
    Write-Host '   [3] Full run            every enabled phase, in order'
    Write-Host '   [4] Status only         show config info above, then exit'
    Write-Host '   [0] Quit'
    Write-Host ''

    while ($true) {
        $ans = (Read-Host '  Choose').Trim().ToLower()
        switch ($ans) {
            '1' { return @{ Action = 'run'; Phases = @('Backup') } }
            '2' { return @{ Action = 'run'; Phases = @('Apps', 'WinSettings', 'Debloat', 'DevEnv', 'Accounts') } }
            '3' { return @{ Action = 'run'; Phases = $EnabledPhases } }
            '4' { return @{ Action = 'exit' } }
            { '0', 'q', 'quit', 'exit' -contains $_ } { return @{ Action = 'exit' } }
            default { Write-Host '  Please enter 1-4 or 0.' -ForegroundColor DarkGray }
        }
    }
}
