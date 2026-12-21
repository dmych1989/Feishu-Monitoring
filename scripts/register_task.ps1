$ErrorActionPreference = 'Stop'
$py = 'E:\Soft\feishu\.venv312\Scripts\python.exe'
$script = 'E:\Soft\feishu\scripts\_start_all.py'
$wd = 'E:\Soft\feishu\scripts'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $py -Argument ('"' + $script + '" sync') -WorkingDirectory $wd
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName 'WBBotFallback2347' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName 'WBBotFallback2347'
Start-Sleep -Seconds 3
Get-ScheduledTask -TaskName 'WBBotFallback2347' | Select-Object TaskName,State | Format-List
(Get-ScheduledTask -TaskName 'WBBotFallback2347' | Get-ScheduledTaskInfo).LastRunTime
