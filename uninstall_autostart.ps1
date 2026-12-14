<#
.SYNOPSIS
    A案チーム インジケーターの自動起動を解除します。

.DESCRIPTION
    タスクスケジューラの「ATeamIndicator」と、スタートアップフォルダの
    ショートカットを削除します。サーバーを止める場合は README の停止手順を
    参照してください。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall_autostart.ps1
#>
[CmdletBinding()]
param([string]$TaskName = "ATeamIndicator")

$removed = $false

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Output "removed scheduled task $TaskName"
    $removed = $true
}

$startup = [Environment]::GetFolderPath("Startup")
$linkPath = Join-Path $startup "A案チーム インジケーター.lnk"
if (Test-Path $linkPath) {
    Remove-Item $linkPath -Force
    Write-Output "removed startup shortcut $linkPath"
    $removed = $true
}

if (-not $removed) {
    Write-Output "nothing to remove"
}
