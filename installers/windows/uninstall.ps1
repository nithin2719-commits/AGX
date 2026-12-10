<#
.SYNOPSIS
AGX 4.0 Windows uninstaller — preserves user data (state/config) by default unless explicitly requested.
#>
[CmdletBinding()]
param(
    [switch]$RemoveVenv,
    [switch]$PurgeUserData
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)

Write-Host "[agx-win] Stopping running AGX processes..." -ForegroundColor Cyan
Get-Process -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -like "*dashboard.py*" -or $_.CommandLine -like "*agx_hud_win.py*"
} | Stop-Process -Force -ErrorAction SilentlyContinue

if ($RemoveVenv) {
    $venvDir = Join-Path $root ".venv"
    if (Test-Path $venvDir) {
        Remove-Item -Recurse -Force $venvDir
        Write-Host "[agx-win] Removed Python virtual environment ($venvDir)"
    }
}

if ($PurgeUserData) {
    $ans = Read-Host "Type DELETE-AGX-DATA to permanently remove state/ and config.env (anything else cancels)"
    if ($ans -eq "DELETE-AGX-DATA") {
        foreach ($p in @((Join-Path $root "state"), (Join-Path $root "config.env"))) {
            if (Test-Path $p) { Remove-Item -Recurse -Force $p }
        }
        Write-Host "[agx-win] User data purged." -ForegroundColor Yellow
    } else {
        Write-Host "[agx-win] User data preserved safely."
    }
} else {
    Write-Host "[agx-win] User state, memory DB, and config.env were PRESERVED." -ForegroundColor Green
}
