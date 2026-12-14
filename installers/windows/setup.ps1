<#
.SYNOPSIS
AGX 4.0 Interactive First-Run Setup Wizard for Windows 10/11.
#>
[CmdletBinding()]
param(
    [switch]$WithVoice,
    [switch]$WithBrowser,
    [switch]$WithDesktop
)

$ErrorActionPreference = "Stop"
& "$PSScriptRoot\install.ps1" -WithVoice:$WithVoice -WithBrowser:$WithBrowser -WithDesktop:$WithDesktop
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host ""
Write-Host "Next steps on Windows 10/11:" -ForegroundColor Cyan
Write-Host "  1. Start AGX Dashboard : .\installers\windows\agx.cmd up"
Write-Host "  2. Launch Floating Orb : .\installers\windows\agx.cmd hud --gui"
Write-Host "  3. Terminal Assistant  : .\installers\windows\agx.cmd"
Write-Host "  4. Health Diagnostics  : .\installers\windows\diagnose.ps1"
