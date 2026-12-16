<#
.SYNOPSIS
    Applies strict WSL2 memory limits (5GB RAM, 2GB Swap, gradual autoMemoryReclaim)
    for 8 GB RAM Windows hosts running Docker Desktop + Evolution API.
#>
$ErrorActionPreference = "Stop"

$SourceConfig = Join-Path $PSScriptRoot ".wslconfig"
$TargetConfig = Join-Path $env:USERPROFILE ".wslconfig"

if (-not (Test-Path $SourceConfig)) {
    Write-Error "Could not find source .wslconfig at $SourceConfig"
}

if (Test-Path $TargetConfig) {
    $BackupPath = "$TargetConfig.bak.$(Get-Date -Format 'yyyyMMddHHmmss')"
    Copy-Item -Path $TargetConfig -Destination $BackupPath -Force
    Write-Host "[OK] Backed up existing .wslconfig to $BackupPath" -ForegroundColor Cyan
}

Copy-Item -Path $SourceConfig -Destination $TargetConfig -Force
Write-Host "[OK] Installed WSL2 memory cap config to $TargetConfig" -ForegroundColor Green
Get-Content $TargetConfig | ForEach-Object { Write-Host "     $_" }

Write-Host "`nNOTE: Run 'wsl --shutdown' and restart Docker Desktop for the new 5GB WSL2 cap to take effect." -ForegroundColor Yellow
