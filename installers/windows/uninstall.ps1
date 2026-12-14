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
$stateDir = if ($env:AGX_STATE_DIR) { $env:AGX_STATE_DIR } else { Join-Path $root "state" }

Write-Host "[agx-win] Stopping running AGX processes..." -ForegroundColor Cyan
$pidFile = Join-Path $stateDir "dashboard.pid"
if (Test-Path $pidFile) {
    $rawPid = (Get-Content -Raw -Path $pidFile -ErrorAction SilentlyContinue).Trim()
    if ($rawPid -match '^\d+$') {
        Stop-Process -Id ([int]$rawPid) -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
}
# Only processes started from THIS install (their command line names a script under $root) are
# stopped; another AGX checkout or an unrelated agx.py elsewhere is left alone. -like is
# case-insensitive; [WildcardPattern]::Escape keeps [ ] in the install path literal.
$rootPattern = [System.Management.Automation.WildcardPattern]::Escape($root.TrimEnd('\'))
$selfPid = $PID
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessId -ne $selfPid -and $_.CommandLine -and (
        $_.CommandLine -like "*$rootPattern*dashboard.py*" -or
        $_.CommandLine -like "*$rootPattern*agx_hud_win.py*" -or
        $_.CommandLine -like "*$rootPattern*agx.py*"
    )
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}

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
