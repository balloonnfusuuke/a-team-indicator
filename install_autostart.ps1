<#
.SYNOPSIS
    Windows ログオン時に A案チーム インジケーターを自動起動するタスクを登録します。

.DESCRIPTION
    タスクスケジューラに「ATeamIndicator」を登録し、ログオン時に run_server.ps1 を
    非表示で実行します。登録に失敗した場合はスタートアップフォルダのショートカットに
    切り替えます。管理者権限は不要です（現在のユーザーのログオン時タスク）。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install_autostart.ps1

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install_autostart.ps1 -StartupFolder
#>
[CmdletBinding()]
param(
    [string]$TaskName = "ATeamIndicator",
    [switch]$StartupFolder
)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $root "run_server.ps1"
$powershell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""

if (-not (Test-Path $script)) {
    throw "run_server.ps1 was not found in $root"
}

# ログオン時のタスクは対話シェルとPATHが違うことがあるため、今のPythonを固定して渡す
$python = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $python) {
    $python = (Get-Command python.exe -ErrorAction SilentlyContinue).Source
}
if ($python) {
    $arguments = $arguments + " -Python `"$python`""
}

function Install-StartupShortcut {
    $startup = [Environment]::GetFolderPath("Startup")
    $linkPath = Join-Path $startup "A案チーム インジケーター.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($linkPath)
    $shortcut.TargetPath = $powershell
    $shortcut.Arguments = $arguments
    $shortcut.WorkingDirectory = $root
    $shortcut.Description = "A案チーム インジケーターをログオン時に起動"
    $shortcut.Save()
    Write-Output "created startup shortcut $linkPath"
}

if ($StartupFolder) {
    Install-StartupShortcut
    exit 0
}

try {
    $action = New-ScheduledTaskAction -Execute $powershell -Argument $arguments -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description "A案チーム インジケーターをログオン時にバックグラウンドで起動" -Force | Out-Null
    Write-Output "registered scheduled task $TaskName"
} catch {
    Write-Warning "scheduled task registration failed: $($_.Exception.Message)"
    Write-Warning "falling back to the Startup folder shortcut"
    Install-StartupShortcut
}
