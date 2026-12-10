<#
.SYNOPSIS
PowerShell launcher wrapper for AGX 4.0 on Windows 10/11.
#>
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
$py = if (Test-Path $venvPy) { $venvPy } else { "python" }
& $py (Join-Path $root "agx.py") @args
exit $LASTEXITCODE
