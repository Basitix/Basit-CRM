<#
.SYNOPSIS
    Registers a daily 04:00 AM Windows Scheduled Task that runs restart-evolution.ps1
    to clear gradual Baileys V8 heap fragmentation on 8 GB Windows hosts.
#>
$ErrorActionPreference = "Stop"

$TaskName = "EvolutionAPI-Daily-V8-Heap-Reset"
$ScriptPath = Join-Path $PSScriptRoot "restart-evolution.ps1"

if (-not (Test-Path $ScriptPath)) {
    Write-Error "Script not found: $ScriptPath"
}

$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$ScriptPath`""

$Trigger = New-ScheduledTaskTrigger -Daily -At "04:00AM"

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Restarts the Evolution API container daily at 04:00 AM to release Node.js V8 heap fragmentation." `
    -Force | Out-Null

Write-Host "[OK] Scheduled task '$TaskName' registered to run daily at 04:00 AM." -ForegroundColor Green
Write-Host "     Script: $ScriptPath"
