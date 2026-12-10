<#
.SYNOPSIS
Safe AGX 4.0 Windows updater — backs up state/memory/config before refreshing code & venv deps.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$stateDir = if ($env:AGX_STATE_DIR) { $env:AGX_STATE_DIR } else { Join-Path $root "state" }
$backupDir = Join-Path $stateDir ("backups\pre-update-" + (Get-Date -Format "yyyyMMdd-HHmmss"))

New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
Write-Host "[agx-win] Creating pre-update backup at $backupDir..." -ForegroundColor Cyan

foreach ($rel in @("config.env", "settings.json")) {
    $src = Join-Path $root $rel
    if (Test-Path $src) { Copy-Item $src (Join-Path $backupDir $rel) -Force }
}
$memDb = Join-Path $stateDir "memory_os.db"
if (Test-Path $memDb) { Copy-Item $memDb (Join-Path $backupDir "memory_os.db") -Force }

if (Get-Command git -ErrorAction SilentlyContinue) {
    Write-Host "[agx-win] Checking git status (preserving local changes)..." -ForegroundColor Cyan
    & git -C $root status --short
}

& "$PSScriptRoot\install.ps1"
Write-Host "[agx-win] Update finished safely. Rollback copy saved in $backupDir" -ForegroundColor Green
