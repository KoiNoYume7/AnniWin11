@echo off
title AnniWin11
echo.
echo  AnniWin11 -- converged orchestrator
echo  ===================================
echo.

:: ------- UAC ELEVATION ------- ::
:: Check for a high-integrity token (S-1-16-12288). 'net session' depends on
:: the Server service and false-negatives on debloated/paused machines.
whoami /groups | find "S-1-16-12288" >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator privileges...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
    if %errorlevel% neq 0 (
        echo.
        echo  Elevation was declined or failed. Right-click anni.bat -^> Run as administrator.
        echo.
        pause
    )
    exit /b
)

echo Running as Administrator.
echo.

:: ------- LAUNCH V2 BOOTSTRAP (Windows PowerShell 5.1) ------- ::
:: bootstrap.ps1 verifies winget + locates/installs pwsh 7, then hands off to
:: AnniWin11.ps1 (the unified-config orchestrator). Forward any args, e.g.:
::   anni.bat -Status    anni.bat -DryRun    anni.bat -Only Backup
echo Launching bootstrap...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0bootstrap.ps1" -Orchestrator AnniWin11.ps1 %*

pause
