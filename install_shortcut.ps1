<#
.SYNOPSIS
    デスクトップとスタートメニューに A案チーム インジケーターのショートカットを作ります。

.DESCRIPTION
    ショートカットは open_dashboard.ps1 を呼び出します。open_dashboard.ps1 は
    data\server.json のURLを読むため、ポートが8000以外になっても追従します。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install_shortcut.ps1

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install_shortcut.ps1 -StartMenuOnly
#>
[CmdletBinding()]
param([switch]$StartMenuOnly)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = Join-Path $root "open_dashboard.ps1"
$powershell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$target`""
$icon = Join-Path $env:SystemRoot "System32\shell32.dll,13"

if (-not (Test-Path $target)) {
    throw "open_dashboard.ps1 was not found in $root"
}

$folders = @()
if (-not $StartMenuOnly) {
    $folders += [Environment]::GetFolderPath("Desktop")
}
$folders += Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"

$shell = New-Object -ComObject WScript.Shell
foreach ($folder in $folders) {
    if (-not (Test-Path $folder)) { continue }
    $linkPath = Join-Path $folder "A案チーム インジケーター.lnk"
    $shortcut = $shell.CreateShortcut($linkPath)
    $shortcut.TargetPath = $powershell
    $shortcut.Arguments = $arguments
    $shortcut.WorkingDirectory = $root
    $shortcut.IconLocation = $icon
    $shortcut.Description = "A案チーム インジケーターをブラウザで開く"
    $shortcut.Save()
    Write-Output "created $linkPath"
}
