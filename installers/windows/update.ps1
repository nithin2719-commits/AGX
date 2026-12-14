<#
.SYNOPSIS
Safe AGX 4.0 Windows updater — backs up state/memory/config before refreshing code & venv deps.
#>
[CmdletBinding()]
param(
    [switch]$SkipPull
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)

# Windows PowerShell 5.1: with $ErrorActionPreference = "Stop", a native command whose stderr is
# redirected (2>$null) raises a terminating NativeCommandError as soon as it writes to stderr, so
# exit-code checks never run. Native git calls therefore run with "Continue" and are judged only by
# their exit code.
function Invoke-GitQuiet {
    param([Parameter(Mandatory = $true)][string[]]$GitArgs)
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & git -C $root @GitArgs 2>$null
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
    $text = if ($null -eq $out) { "" } else { (@($out) -join "`n").Trim() }
    return [pscustomobject]@{ Code = $code; Out = $text }
}
$stateDir = if ($env:AGX_STATE_DIR) { $env:AGX_STATE_DIR } else { Join-Path $root "state" }
$backupDir = Join-Path $stateDir ("backups\pre-update-" + (Get-Date -Format "yyyyMMdd-HHmmss"))

New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
Write-Host "[agx-win] Creating pre-update backup at $backupDir..." -ForegroundColor Cyan

foreach ($rel in @("config.env", "settings.json")) {
    $src = Join-Path $root $rel
    if (Test-Path $src) { Copy-Item $src (Join-Path $backupDir $rel) -Force }
}
foreach ($dbName in @("memory_os.db", "memory.db")) {
    $memDb = Join-Path $stateDir $dbName
    if (Test-Path $memDb) { Copy-Item $memDb (Join-Path $backupDir $dbName) -Force }
}

$pidFile = Join-Path $stateDir "dashboard.pid"
if (Test-Path $pidFile) {
    $rawPid = (Get-Content -Raw -Path $pidFile -ErrorAction SilentlyContinue).Trim()
    if ($rawPid -match '^\d+$') {
        Stop-Process -Id ([int]$rawPid) -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
}

if ((-not $SkipPull) -and (Get-Command git -ErrorAction SilentlyContinue) -and (Test-Path (Join-Path $root ".git"))) {
    $status = Invoke-GitQuiet -GitArgs @("status", "--porcelain")
    if ($status.Code -ne 0) {
        throw "Failed to inspect git status in $root (exit code $($status.Code))"
    }
    if ($status.Out) {
        Write-Warning "[agx-win] Local uncommitted changes detected; preserving workspace without git pull."
        Write-Host $status.Out
    } else {
        $prevRev = (Invoke-GitQuiet -GitArgs @("rev-parse", "HEAD")).Out
        $fetch = Invoke-GitQuiet -GitArgs @("fetch", "--quiet")
        if ($fetch.Code -ne 0) { throw "git fetch failed during update (exit code $($fetch.Code))." }
        $upstream = Invoke-GitQuiet -GitArgs @("rev-parse", "--abbrev-ref", "--symbolic-full-name", '@{u}')
        if ($upstream.Code -eq 0 -and $upstream.Out) {
            Write-Host "[agx-win] Pulling fast-forward updates from $($upstream.Out)..." -ForegroundColor Cyan
            $pull = Invoke-GitQuiet -GitArgs @("pull", "--ff-only")
            if ($pull.Code -ne 0) {
                throw "git pull --ff-only failed. Previous commit was $prevRev; rollback via: git -C `"$root`" checkout $prevRev"
            }
        } else {
            Write-Host "[agx-win] No upstream tracking branch configured; skipping remote pull."
        }
    }
}

& "$PSScriptRoot\install.ps1"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[agx-win] Update finished cleanly. Rollback copy saved in $backupDir" -ForegroundColor Green
