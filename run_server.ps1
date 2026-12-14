<#
.SYNOPSIS
    A案チーム インジケーターのサーバーをバックグラウンドで起動します。

.DESCRIPTION
    空きポートを選び、二重起動を防ぎ、選んだURLを data\server.json に記録します。
    起動・エラー・データ取得時刻は logs\server.log に残ります。
    コンソールウィンドウは表示しません（pythonw.exe を優先）。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\run_server.ps1

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\run_server.ps1 -PreferredPort 8100 -MaxPort 8110
#>
[CmdletBinding()]
param(
    [int]$PreferredPort = 8000,
    [int]$MaxPort = 8010,
    [string]$Python = "",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $root "logs"
$logFile = Join-Path $logDir "server.log"
$stateFile = Join-Path $root "data\server.json"
$appScript = Join-Path $root "a_team.py"

New-Item -ItemType Directory -Force -Path $logDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $root "data") | Out-Null

function Write-Log {
    param([string]$Message)
    $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    [System.IO.File]::AppendAllText($logFile, $line + [Environment]::NewLine, (New-Object System.Text.UTF8Encoding($false)))
}

function Get-Health {
    param([string]$Url)
    try {
        $request = [System.Net.WebRequest]::Create($Url.TrimEnd("/") + "/api/health")
        $request.Timeout = 2000
        $request.ReadWriteTimeout = 2000
        $request.Proxy = $null
        $response = $request.GetResponse()
        $reader = New-Object System.IO.StreamReader($response.GetResponseStream())
        $body = $reader.ReadToEnd()
        $reader.Close()
        $response.Close()
        return ($body | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Test-Health {
    param([string]$Url)
    $payload = Get-Health $Url
    return ($null -ne $payload -and $payload.status -eq "ok")
}

function Test-PortFree {
    param([int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync("127.0.0.1", $Port)
        if ($task.Wait(400)) { return $false }
        return $true
    } catch {
        return $true
    } finally {
        $client.Dispose()
    }
}

function Find-RunningInstance {
    param([int]$From, [int]$To)
    for ($candidate = $From; $candidate -le $To; $candidate++) {
        if (Test-PortFree $candidate) { continue }
        $probe = "http://127.0.0.1:$candidate/"
        $payload = Get-Health $probe
        if ($null -ne $payload -and $payload.status -eq "ok" -and $payload.pid) {
            return [pscustomobject]@{ url = $probe; port = $candidate; pid = [int]$payload.pid }
        }
    }
    return $null
}

function Save-State {
    param([string]$Url, [int]$Port, [int]$ProcessId)
    $state = [ordered]@{
        url        = $Url
        port       = $Port
        pid        = $ProcessId
        started_at = (Get-Date).ToString("o")
        script     = $appScript
    }
    $json = $state | ConvertTo-Json
    [System.IO.File]::WriteAllText($stateFile, $json, (New-Object System.Text.UTF8Encoding($false)))
}

if (-not (Test-Path $appScript)) {
    Write-Log "a_team.py was not found in $root"
    throw "a_team.py was not found in $root"
}

# 1. 二重起動防止: 記録済みプロセスが生きていて、URLが応答するなら何もしない
if (-not $Force -and (Test-Path $stateFile)) {
    try {
        $state = Get-Content -Path $stateFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $alive = $false
        if ($state.pid) {
            $alive = [bool](Get-Process -Id $state.pid -ErrorAction SilentlyContinue)
        }
        if ($alive -and (Test-Health $state.url)) {
            Write-Log "already running: $($state.url) pid=$($state.pid)"
            Write-Output $state.url
            exit 0
        }
        Write-Log "stale state ignored: url=$($state.url) pid=$($state.pid) alive=$alive"
    } catch {
        Write-Log "state file unreadable: $($_.Exception.Message)"
    }
}

# 1b. 状態ファイルがなくても、既に起動中のインスタンスがあればそれを使う
#     優先ポートが空いているときは走査しない（起動を速くするため）
if (-not $Force -and -not (Test-PortFree $PreferredPort)) {
    $running = Find-RunningInstance -From $PreferredPort -To $MaxPort
    if ($running) {
        Save-State -Url $running.url -Port $running.port -ProcessId $running.pid
        Write-Log "already running (discovered): $($running.url) pid=$($running.pid)"
        Write-Output $running.url
        exit 0
    }
}

# 2. 空きポートを選ぶ
$port = $PreferredPort
while ($port -le $MaxPort -and -not (Test-PortFree $port)) {
    Write-Log "port $port is in use"
    $port++
}
if ($port -gt $MaxPort) {
    Write-Log "no free port between $PreferredPort and $MaxPort"
    throw "No free port between $PreferredPort and $MaxPort"
}

# 3. Python を探す
if (-not $Python) {
    $candidate = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
    if (-not $candidate) {
        $candidate = (Get-Command python.exe -ErrorAction SilentlyContinue).Source
    }
    $Python = $candidate
}
if (-not $Python -or -not (Test-Path $Python)) {
    Write-Log "python interpreter not found"
    throw "python.exe / pythonw.exe was not found on PATH. Pass -Python <path>."
}

# 4. バックグラウンド起動
$arguments = @($appScript, "--serve", "--port", "$port")
try {
    $process = Start-Process -FilePath $Python -ArgumentList $arguments -WorkingDirectory $root -WindowStyle Hidden -PassThru
} catch {
    Write-Log "start failed: $($_.Exception.Message)"
    throw
}
Write-Log "started pid=$($process.Id) port=$port python=$Python"

$url = "http://127.0.0.1:$port/"
$ready = $false
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    Start-Sleep -Milliseconds 500
    if (Test-Health $url) { $ready = $true; break }
    if ($process.HasExited) { break }
}
if (-not $ready) {
    Write-Log "server did not become healthy on $url (exited=$($process.HasExited))"
    throw "The server did not answer on $url. See logs\server.log."
}

Save-State -Url $url -Port $port -ProcessId $process.Id
Write-Log "ready: $url"
Write-Output $url
