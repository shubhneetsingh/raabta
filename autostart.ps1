# Starts RAABTA when you sign in, and again within 2 minutes if it ever stops.
#   powershell -ExecutionPolicy Bypass -File autostart.ps1           turn on, or start again after an update
#   powershell -ExecutionPolicy Bypass -File autostart.ps1 -Stop     stop until the next sign-in
#   powershell -ExecutionPolicy Bypass -File autostart.ps1 -Remove   turn off
param([switch]$Remove, [switch]$Stop, [string]$Python)
$ErrorActionPreference = 'Stop'
$name = 'RAABTA'
$old = Get-ScheduledTask -TaskName 'Agent Switchboard' -ErrorAction SilentlyContinue   # its name before 30 December 2026
if ($old -and $old.Actions[0].WorkingDirectory -eq $PSScriptRoot) { $name = 'Agent Switchboard' }
$task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($task -and $task.Actions[0].WorkingDirectory -ne $PSScriptRoot) { throw "Windows already starts a RAABTA from $($task.Actions[0].WorkingDirectory)" }
if ($task) {
    Disable-ScheduledTask -TaskName $name | Out-Null   # or Windows starts it again while its files change
    Stop-ScheduledTask -TaskName $name
    $program = "$PSScriptRoot\switchboard.py"
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($program, [StringComparison]::OrdinalIgnoreCase) -ge 0 } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}
if ($Stop) { return }
if ($Remove) {
    if ($task) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
    "Removed. RAABTA is stopped and will not start when you sign in."
    return
}
if (-not $Python) { $Python = & python -c "import os, sys; print(os.path.join(sys.base_prefix, 'pythonw.exe'))" }   # pythonw = no window
if (-not (Test-Path -LiteralPath $Python)) { throw "pythonw.exe was not found" }
$me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $Python -Argument "`"$PSScriptRoot\switchboard.py`"" -WorkingDirectory $PSScriptRoot
$login = New-ScheduledTaskTrigger -AtLogOn -User $me
$check = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 2) -RepetitionDuration (New-TimeSpan -Days 3650)   # older Windows wants an end
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$user = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited   # normal rights, not administrator
Register-ScheduledTask -TaskName $name -Action $action -Trigger $login, $check -Settings $settings -Principal $user -Force `
    -Description 'Phone line between AI apps on this PC. See its folder for more.' | Out-Null
Start-ScheduledTask -TaskName $name
"Registered '$name' for this user, with normal rights."
