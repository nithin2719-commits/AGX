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

function Invoke-NativeChecked {
    param(
        [Parameter(Mandatory = $true)][string]$Exe,
        [Parameter(Mandatory = $true)][string[]]$CmdArgs,
        [Parameter(Mandatory = $true)][string]$StepName
    )
    & $Exe @CmdArgs
    if ($LASTEXITCODE -ne 0) {
        throw "AGX Windows setup failed during '$StepName' (exit code $LASTEXITCODE)."
    }
}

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
        Invoke-NativeChecked -Exe "py" -CmdArgs @("-3", "-m", "venv", $venvDir) -StepName "create virtualenv via py"
    } else {
        Invoke-NativeChecked -Exe "python" -CmdArgs @("-m", "venv", $venvDir) -StepName "create virtualenv via python"
    }
}

Write-Host "[agx-win] Installing core dependencies..." -ForegroundColor Cyan
Invoke-NativeChecked -Exe $venvPy -CmdArgs @("-m", "pip", "install", "--upgrade", "pip") -StepName "upgrade pip"
Invoke-NativeChecked -Exe $venvPip -CmdArgs @("install", "-r", (Join-Path $root "requirements.txt")) -StepName "install requirements.txt"
Invoke-NativeChecked -Exe $venvPip -CmdArgs @("install", "--no-deps", "-e", $root) -StepName "install agx package entrypoint"

if ($WithVoice) {
    Write-Host "[agx-win] Installing optional local Voice dependencies (sounddevice, soundfile, faster-whisper, kokoro-onnx)..." -ForegroundColor Cyan
    Invoke-NativeChecked -Exe $venvPip -CmdArgs @("install", "sounddevice", "soundfile", "faster-whisper", "kokoro-onnx") -StepName "install voice extras"
}
if ($WithBrowser) {
    Write-Host "[agx-win] Installing optional Playwright browser automation..." -ForegroundColor Cyan
    Invoke-NativeChecked -Exe $venvPip -CmdArgs @("install", "playwright", "pillow") -StepName "install browser extras"
}
if ($WithDesktop) {
    Write-Host "[agx-win] Installing Windows Desktop UIA & tray helpers (uiautomation, pystray, pillow)..." -ForegroundColor Cyan
    Invoke-NativeChecked -Exe $venvPip -CmdArgs @("install", "uiautomation", "pystray", "pillow") -StepName "install desktop extras"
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
Invoke-NativeChecked -Exe $venvPy -CmdArgs @((Join-Path $root "agx.py"), "diagnose") -StepName "run agx diagnose"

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
