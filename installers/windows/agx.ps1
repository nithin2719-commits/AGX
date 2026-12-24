<#
.SYNOPSIS
PowerShell launcher wrapper for AGX on Windows 10/11.
#>
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
$py = if (Test-Path $venvPy) { $venvPy } else { "python" }
& $py (Join-Path $root "src\agx.py") @args
exit $LASTEXITCODE
