<#
.SYNOPSIS
  Creates (or removes) the weekly Windows scheduled task that runs run-weekly.ps1.

.DESCRIPTION
  Runs as the current user, only while signed in, so Git Credential Manager and the
  Claude Code sign-in are available. If the PC is off at the scheduled time, the task
  runs at the next opportunity (StartWhenAvailable). No administrator rights needed.

.EXAMPLE
  .\register-weekly-task.ps1                         # Sundays at 18:00
  .\register-weekly-task.ps1 -Day Saturday -At 09:30
  .\register-weekly-task.ps1 -Unregister
#>
[CmdletBinding()]
param(
    [ValidateSet('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')]
    [string]$Day = 'Sunday',
    [string]$At = '18:00',
    [switch]$Unregister
)

$ErrorActionPreference = 'Stop'
$TaskName = 'Pigeon Racing weekly maintenance'

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed scheduled task '$TaskName' (if it existed)."
    return
}

$runner = Join-Path $PSScriptRoot 'run-weekly.ps1'
if (-not (Test-Path -LiteralPath $runner)) { throw "Runner not found: $runner" }
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runner`"" `
    -WorkingDirectory $repoRoot
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Cleanup, vulnerability scan, code review and push for dove-racing-clocking-system. Reports: reports\weekly\<date>\' -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
$next = (Get-ScheduledTaskInfo -TaskName $TaskName).NextRunTime
Write-Output "Registered '$TaskName': every $Day at $At. Next run: $next. State: $($task.State)."
