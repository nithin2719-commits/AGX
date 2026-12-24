<#
.SYNOPSIS
Print AGX cross-platform & Windows 10/11 diagnostics cleanly.
#>
[CmdletBinding()]
param()

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
$py = if (Test-Path $venvPy) { $venvPy } else { "python" }

& "$PSScriptRoot\requirements-check.ps1" -Json
Write-Host ""
Write-Host "--- AGX Runtime Diagnostics ---" -ForegroundColor Cyan
& $py (Join-Path $root "src\agx.py") diagnose
