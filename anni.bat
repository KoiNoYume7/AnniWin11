@echo off
title AnniWin11
echo.
echo  AnniWin11 -- converged orchestrator
echo  ===================================
echo.

:: ------- UAC ELEVATION ------- ::
:: Check if running as admin. If not, relaunch elevated (forwarding args).
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator privileges...
    powershell -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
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
