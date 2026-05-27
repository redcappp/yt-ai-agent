$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$LogDir = Join-Path $ProjectRoot "logs"
$TaskName = "YT_AI_Agent"
$PopupTaskName = "YT_AI_Agent_Status"

if (!(Test-Path $Python)) {
    throw "Virtual environment Python not found at $Python. Create it first with: python -m venv .venv"
}

if (!(Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir | Out-Null
}

try {
    $Action = New-ScheduledTaskAction -Execute $Python -Argument "-m yt_ai_agent run" -WorkingDirectory $ProjectRoot
    $PopupAction = New-ScheduledTaskAction -Execute $Python -Argument "-m yt_ai_agent popup" -WorkingDirectory $ProjectRoot
    $Trigger = New-ScheduledTaskTrigger -AtLogOn
    $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5)

    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description "Runs the YouTube AI automation agent at login." -Force | Out-Null
    Register-ScheduledTask -TaskName $PopupTaskName -Action $PopupAction -Trigger $Trigger -Settings $Settings -Description "Shows the YouTube AI automation agent status popup at login." -Force | Out-Null

    Write-Host "Installed startup tasks: $TaskName, $PopupTaskName"
    Write-Host "It will run automatically when you log in."
}
catch {
    Write-Host "Scheduled Task install failed, using Startup folder shortcut instead."
    $StartupDir = [Environment]::GetFolderPath("Startup")
    $ShortcutPath = Join-Path $StartupDir "YT_AI_Agent.lnk"
    $PopupShortcutPath = Join-Path $StartupDir "YT_AI_Agent_Status.lnk"
    $Pythonw = Join-Path $ProjectRoot ".venv\Scripts\pythonw.exe"
    if (!(Test-Path $Pythonw)) {
        $Pythonw = $Python
    }

    $Shell = New-Object -ComObject WScript.Shell
    $Shortcut = $Shell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $Pythonw
    $Shortcut.Arguments = "-m yt_ai_agent run"
    $Shortcut.WorkingDirectory = $ProjectRoot
    $Shortcut.Description = "Runs the YouTube AI automation agent at login."
    $Shortcut.Save()

    $PopupShortcut = $Shell.CreateShortcut($PopupShortcutPath)
    $PopupShortcut.TargetPath = $Pythonw
    $PopupShortcut.Arguments = "-m yt_ai_agent popup"
    $PopupShortcut.WorkingDirectory = $ProjectRoot
    $PopupShortcut.Description = "Shows the YouTube AI automation agent status popup at login."
    $PopupShortcut.Save()

    Write-Host "Installed startup shortcut: $ShortcutPath"
    Write-Host "Installed status popup shortcut: $PopupShortcutPath"
    Write-Host "It will run automatically when you log in."
}
