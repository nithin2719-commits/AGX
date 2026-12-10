<#
.SYNOPSIS
AGX 4.0 native Windows 10/11 installer (no WSL required; preserves existing state/config).
#>
[CmdletBinding()]
param(
    [switch]$WithVoice,
    [switch]$WithBrowser,
    [switch]$WithDesktop,
    [switch]$CreateShortcut
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)

& "$PSScriptRoot\requirements-check.ps1"
if ($LASTEXITCODE -ne 0) {
    throw "Python >= 3.10 is required on Windows. Install from https://www.python.org/downloads/windows/ and re-run."
}

$venvDir = Join-Path $root ".venv"
$venvPy = Join-Path $venvDir "Scripts\python.exe"
$venvPip = Join-Path $venvDir "Scripts\pip.exe"

if (-not (Test-Path $venvPy)) {
    Write-Host "[agx-win] Creating virtual environment at $venvDir..." -ForegroundColor Cyan
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -m venv $venvDir
    } else {
        & python -m venv $venvDir
    }
}

Write-Host "[agx-win] Installing core dependencies..." -ForegroundColor Cyan
& $venvPy -m pip install --upgrade pip | Out-Null
& $venvPip install -r (Join-Path $root "requirements.txt")

if ($WithVoice) {
    Write-Host "[agx-win] Installing optional local Voice dependencies (sounddevice, soundfile, faster-whisper, kokoro-onnx)..." -ForegroundColor Cyan
    & $venvPip install sounddevice soundfile faster-whisper kokoro-onnx
}
if ($WithBrowser) {
    Write-Host "[agx-win] Installing optional Playwright browser automation..." -ForegroundColor Cyan
    & $venvPip install playwright pillow
}
if ($WithDesktop) {
    Write-Host "[agx-win] Installing Windows Desktop UIA & tray helpers (uiautomation, pystray, pillow)..." -ForegroundColor Cyan
    & $venvPip install uiautomation pystray pillow
}

$stateDir = if ($env:AGX_STATE_DIR) { $env:AGX_STATE_DIR } else { Join-Path $root "state" }
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

$cfgEnv = Join-Path $root "config.env"
if (-not (Test-Path $cfgEnv)) {
    New-Item -ItemType File -Path $cfgEnv | Out-Null
    Write-Host "[agx-win] Created $cfgEnv (preserving secrets privately)."
} else {
    Write-Host "[agx-win] Preserving existing $cfgEnv"
}

Write-Host "[agx-win] Initializing database and running environment diagnostics..." -ForegroundColor Cyan
$env:AGX_STATE_DIR = $stateDir
& $venvPy (Join-Path $root "agx.py") diagnose | Out-Null

if ($CreateShortcut) {
    try {
        $desktop = [Environment]::GetFolderPath("Desktop")
        $lnkPath = Join-Path $desktop "AGX 4.0.lnk"
        $wsh = New-Object -ComObject WScript.Shell
        $sc = $wsh.CreateShortcut($lnkPath)
        $sc.TargetPath = Join-Path $PSScriptRoot "agx.cmd"
        $sc.Arguments = "up"
        $sc.WorkingDirectory = $root
        $sc.Save()
        Write-Host "[agx-win] Created Desktop shortcut: $lnkPath"
    } catch {
        Write-Warning "Could not create desktop shortcut: $_"
    }
}

Write-Host "[agx-win] AGX 4.0 Windows setup completed cleanly! Run installers\windows\agx.cmd up" -ForegroundColor Green
