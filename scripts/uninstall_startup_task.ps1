$ErrorActionPreference = "Stop"
$TaskName = "YT_AI_Agent"
$PopupTaskName = "YT_AI_Agent_Status"

foreach ($Name in @($TaskName, $PopupTaskName)) {
    try {
        Unregister-ScheduledTask -TaskName $Name -Confirm:$false
        Write-Host "Removed startup task: $Name"
    }
    catch {
        Write-Host "Scheduled task was not present: $Name"
    }
}

foreach ($ShortcutName in @("YT_AI_Agent.lnk", "YT_AI_Agent_Status.lnk")) {
    $ShortcutPath = Join-Path ([Environment]::GetFolderPath("Startup")) $ShortcutName
    if (Test-Path $ShortcutPath) {
        Remove-Item -LiteralPath $ShortcutPath -Force
        Write-Host "Removed startup shortcut: $ShortcutPath"
    }
}
