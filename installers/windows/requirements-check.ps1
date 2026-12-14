<#
.SYNOPSIS
Inspect Windows 10/11 host readiness for AGX 4.0 without requiring WSL.
#>
[CmdletBinding()]
param(
    [switch]$Json
)

$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)

$os = [Environment]::OSVersion.Version
$winEdition = if ($os.Build -ge 22000) { "Windows 11" } elseif ($os.Major -ge 10) { "Windows 10" } else { "Windows $($os.Major)" }
$arch = $env:PROCESSOR_ARCHITECTURE

$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) { $pyCmd = Get-Command py -ErrorAction SilentlyContinue }
$pyVer = ""
$pyOk = $false
if ($pyCmd) {
    $pyVer = (& $pyCmd.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')") 2>$null
    $pyOk = (& $pyCmd.Source -c "import sys; print(int(sys.version_info >= (3,10)))") -eq "1"
}

$cs = Get-CimInstance Win32_ComputerSystem
$ramGb = if ($cs.TotalPhysicalMemory) { [math]::Round($cs.TotalPhysicalMemory / 1GB, 1) } else { 0 }
$freeGb = $null
try {
    $psItem = Get-Item -LiteralPath $root -ErrorAction SilentlyContinue
    if ($psItem -and $psItem.PSDrive -and $psItem.PSDrive.Name) {
        $drive = Get-PSDrive -Name $psItem.PSDrive.Name -ErrorAction SilentlyContinue
        if ($drive -and $null -ne $drive.Free) { $freeGb = [math]::Round($drive.Free / 1GB, 1) }
    }
} catch {
    $freeGb = $null
}

$gpuCmd = Get-Command nvidia-smi -ErrorAction SilentlyContinue
$gpuName = ""
if ($gpuCmd) {
    $gpuName = (& $gpuCmd.Source --query-gpu=name,driver_version,memory.total --format=csv,noheader | Select-Object -First 1)
}
$cudaRuntime = [bool](Get-Command nvcc -ErrorAction SilentlyContinue) -or (Test-Path "$env:WINDIR\System32\nvcuda.dll")

$audioDevs = @(Get-CimInstance Win32_SoundDevice | Select-Object -ExpandProperty Name)
$browsers = @()
foreach ($cand in @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
)) {
    if ($cand -and (Test-Path $cand)) { $browsers += $cand }
}

$ollama = [bool](Get-Command ollama -ErrorAction SilentlyContinue)

$report = [ordered]@{
    ok           = $pyOk
    os           = $winEdition
    build        = $os.Build
    arch         = $arch
    python_ok    = $pyOk
    python       = $pyVer
    ram_gb       = $ramGb
    disk_free_gb = $freeGb
    nvidia_gpu   = $gpuName
    cuda_driver  = $cudaRuntime
    ollama       = $ollama
    audio_count  = $audioDevs.Count
    browsers     = $browsers
    wsl_required = $false
}

if ($Json) {
    $report | ConvertTo-Json -Depth 4
} else {
    Write-Host "AGX 4.0 Windows Requirements Check ($winEdition build $($os.Build) / $arch)" -ForegroundColor Cyan
    Write-Host "  Python >= 3.10 : $pyOk ($pyVer)"
    Write-Host "  RAM / Disk Free: ${ramGb} GB RAM / ${freeGb} GB free"
    Write-Host "  NVIDIA GPU     : $(if ($gpuName) { $gpuName } else { 'None detected (CPU fallback ready)' })"
    Write-Host "  CUDA Driver    : $cudaRuntime"
    Write-Host "  Audio Devices  : $($audioDevs.Count) detected"
    Write-Host "  Browsers       : $($browsers.Count) Chromium/Edge detected"
    Write-Host "  Ollama Local   : $ollama"
}

if (-not $pyOk) { exit 1 }
