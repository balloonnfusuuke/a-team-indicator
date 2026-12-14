<#
.SYNOPSIS
    A案チーム インジケーターをブラウザで開きます。

.DESCRIPTION
    data\server.json に記録されたURLを読み、応答がなければ run_server.ps1 で
    サーバーを起動してから開きます。ポートが変わっていても追従します。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\open_dashboard.ps1

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\open_dashboard.ps1 -Print
#>
[CmdletBinding()]
param([switch]$Print)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$stateFile = Join-Path $root "data\server.json"
$fallback = "http://127.0.0.1:8000/"

function Get-DashboardUrl {
    if (Test-Path $stateFile) {
        try {
            $state = Get-Content -Path $stateFile -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($state.url) { return [string]$state.url }
        } catch {
        }
    }
    return $fallback
}

function Test-Health {
    param([string]$Url)
    try {
        $request = [System.Net.WebRequest]::Create($Url.TrimEnd("/") + "/api/health")
        $request.Timeout = 2000
        $request.ReadWriteTimeout = 2000
        $request.Proxy = $null
        $response = $request.GetResponse()
        $status = [int]$response.StatusCode
        $response.Close()
        return ($status -eq 200)
    } catch {
        return $false
    }
}

$url = Get-DashboardUrl
if (-not (Test-Health $url)) {
    try {
        & (Join-Path $root "run_server.ps1") | Out-Null
    } catch {
        Write-Warning "server start failed: $($_.Exception.Message)"
    }
    $url = Get-DashboardUrl
}

if ($Print) {
    Write-Output $url
    exit 0
}

Start-Process $url
