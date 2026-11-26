# 用已确认的用例启动设备桥接，并输出结构化探索结果。
param(
    [Parameter(Mandatory)]
    [string]$StepsFile,
    [string]$Server = $env:ATEST_SERVICE_URL,
    [string]$Serial,
    [string]$Python,
    [string]$StateDir,
    [ValidateRange(1, 86400)]
    [int]$TimeoutSec = 900
)
$ErrorActionPreference = "Stop"
if (-not $Server) { $Server = "http://127.0.0.1:9091" }
$address = [uri]$Server
if (-not $address.IsAbsoluteUri -or $address.Scheme -notin @("http", "https") -or
    $address.UserInfo -or $address.Query -or $address.Fragment) {
    throw "请提供服务根地址，例如 http://127.0.0.1:9091。"
}
if ($address.Scheme -eq "http" -and -not $address.IsLoopback) {
    throw "远程服务请使用 https:// 地址。"
}
$base = $address.AbsoluteUri.TrimEnd("/")
$mcpUrl = "$base/mcp/"
$bridgeUrl = ($base -replace '^http', 'ws') + "/ws/device"
$request = Get-Content -LiteralPath $StepsFile -Raw -Encoding utf8 | ConvertFrom-Json
if ($null -eq $request.steps -or $request.steps -isnot [array] -or $request.steps.Count -eq 0) {
    throw "用例文件须包含非空的 steps 数组。"
}

$headers = @{ Accept = "application/json, text/event-stream" }
if ($env:ATEST_BRIDGE_TOKEN) { $headers.Authorization = "Bearer $env:ATEST_BRIDGE_TOKEN" }

function Invoke-ExploreRequest($Message, [int]$WaitSeconds) {
    $body = [Text.Encoding]::UTF8.GetBytes(($Message | ConvertTo-Json -Depth 20 -Compress))
    Invoke-RestMethod -Method Post -Uri $mcpUrl -Headers $headers -ContentType "application/json" `
        -Body $body -TimeoutSec $WaitSeconds
}

# 先确认远程入口可用，再占用本地手机。
$hello = Invoke-ExploreRequest @{
    jsonrpc = "2.0"; id = 1; method = "initialize"
    params = @{
        protocolVersion = "2025-03-26"; capabilities = @{}
        clientInfo = @{ name = "mobile-case-script"; version = "1.0" }
    }
} 15
if ($hello.error -or -not $hello.result.protocolVersion) {
    throw "服务端未确认探索接口：$($hello.error.message)"
}
$headers["MCP-Protocol-Version"] = $hello.result.protocolVersion
$null = Invoke-ExploreRequest @{ jsonrpc = "2.0"; method = "notifications/initialized" } 15

$bridgeArgs = @{ Server = $bridgeUrl }
if ($Serial) { $bridgeArgs.Serial = $Serial }
if ($Python) { $bridgeArgs.Python = $Python }
if ($StateDir) { $bridgeArgs.StateDir = $StateDir }
$connection = & (Join-Path $PSScriptRoot "connect-device.ps1") @bridgeArgs
if ($LASTEXITCODE -ne 0 -or -not $connection) { throw "设备桥接启动失败。" }
$session = ($connection | ConvertFrom-Json).session_id
if (-not $session) { throw "设备桥接没有返回会话 ID。" }

try {
    $reply = Invoke-ExploreRequest @{
        jsonrpc = "2.0"; id = 2; method = "tools/call"
        params = @{
            name = "explore_case"
            arguments = @{ steps = $request.steps; session_id = $session }
        }
    } $TimeoutSec
} catch {
    throw "没有收到完整探索结果。重新探索前请先确认手机当前状态。$($_.Exception.Message)"
}
if ($reply.error) { throw "探索接口调用失败：$($reply.error.message)" }
if ($reply.result.isError) {
    $message = $reply.result.content | ForEach-Object { $_.text }
    throw "探索工具调用失败：$message"
}
if ($null -eq $reply.result.structuredContent) { throw "服务端未返回探索轨迹。" }
$reply.result.structuredContent | ConvertTo-Json -Depth 100
