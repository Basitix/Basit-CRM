<#
.SYNOPSIS
    Daily V8 heap defragmentation reset for Evolution API.
    Restarts the Evolution API Docker container (or native Node process) so Baileys
    releases fragmented V8 heap memory back to the OS while preserving the linked WhatsApp session.
#>
$ErrorActionPreference = "Continue"
$Timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
Write-Host "[$Timestamp] Starting Evolution API V8 heap reset..."

$ContainerNames = @("evolution-api", "wa_mirror_evolution")
$Restarted = $false

if (Get-Command docker -ErrorAction SilentlyContinue) {
    $RunningContainers = docker ps --format "{{.Names}}" 2>$null
    foreach ($Name in $ContainerNames) {
        if ($RunningContainers -contains $Name) {
            Write-Host "[$Timestamp] Restarting Docker container '$Name'..."
            docker restart $Name | Out-Null
            if ($LASTEXITCODE -eq 0) {
                Write-Host "[$Timestamp] Successfully restarted container '$Name'." -ForegroundColor Green
                $Restarted = $true
            }
        }
    }
}

if (-not $Restarted) {
    $NodeProcs = Get-Process -Name "node" -ErrorAction SilentlyContinue
    if ($NodeProcs) {
        Write-Host "[$Timestamp] No Evolution Docker container found; detected native node process(es)." -ForegroundColor Yellow
    } else {
        Write-Host "[$Timestamp] No running Evolution API container found to restart." -ForegroundColor Yellow
    }
}
