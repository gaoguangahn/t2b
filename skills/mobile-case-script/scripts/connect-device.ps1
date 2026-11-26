# 准备当前用户专用环境，并输出后台桥接的会话信息。
param(
    [string]$Server = $env:ATEST_BRIDGE_SERVER,
    [string]$Serial,
    [string]$Python,
    [string]$StateDir = (Join-Path (Split-Path -Parent $PSScriptRoot) ".device-bridge")
)
$ErrorActionPreference = "Stop"
if (-not $Server) { $Server = "ws://127.0.0.1:9091/ws/device" }
$venvDir = Join-Path $StateDir "venv"
$runtime = Join-Path $venvDir "Scripts/python.exe"
$requirements = Join-Path $PSScriptRoot "requirements.txt"
$stamp = Join-Path $venvDir "bridge-requirements.sha256"
$digest = (Get-FileHash $requirements -Algorithm SHA256).Hash

function Find-BridgePython {
    if ($Python) { return $Python }

    $systemPython = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($systemPython -and $systemPython.Source -notlike '*\Microsoft\WindowsApps\*') {
        & $systemPython.Source -I -c 'import sys; sys.exit(sys.version_info < (3, 11))'
        if ($LASTEXITCODE -eq 0) { return $systemPython.Source }
    }

    $uv = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue
    if (-not $uv) { throw "请安装 uv，或用 -Python 指定 Python 3.11+ 可执行文件。" }

    $cache = Join-Path $StateDir "uv-cache"
    $originalInstallDir = $env:UV_PYTHON_INSTALL_DIR
    if (-not $originalInstallDir) {
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $StateDir "python"
    }
    try {
        $managed = & $uv.Source python find --managed-python --no-python-downloads --cache-dir $cache ">=3.11,<3.15" 2>$null
        if ($LASTEXITCODE -ne 0) {
            & $uv.Source python install 3.12 --no-bin --cache-dir $cache | Out-Host
            if ($LASTEXITCODE -ne 0) { throw "uv 安装 Python 失败。" }
            $managed = & $uv.Source python find --managed-python --no-python-downloads --cache-dir $cache 3.12
            if ($LASTEXITCODE -ne 0) { throw "uv 未找到已安装的 Python。" }
        }
        return $managed
    } finally {
        $env:UV_PYTHON_INSTALL_DIR = $originalInstallDir
    }
}

# 同时连接多台手机时，共用同一环境，只允许一个安装进程修改它。
$mutex = New-Object System.Threading.Mutex($false, "Local\ATestDeviceBridgeSetup")
try {
    try { $null = $mutex.WaitOne() } catch [System.Threading.AbandonedMutexException] {}
    if (-not (Test-Path -LiteralPath $runtime)) {
        $basePython = Find-BridgePython
        & $basePython -I -m venv $venvDir
        if ($LASTEXITCODE -ne 0) { throw "创建专用 Python 环境失败，请用 -Python 指定 Python 3.11+ 可执行文件。" }
    }
    if (-not (Test-Path -LiteralPath $stamp) -or (Get-Content -Raw $stamp).Trim() -ne $digest) {
        & $runtime -I -m pip --isolated install --no-cache-dir --disable-pip-version-check -r $requirements | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "桥接专用环境依赖安装失败。" }
        Set-Content -LiteralPath $stamp -Value $digest -Encoding ascii
    }
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
$bridgeArgs = @("--server", $Server, "--state-dir", $StateDir)
if ($Serial) { $bridgeArgs += @("--serial", $Serial) }
& $runtime -E -s -X utf8 (Join-Path $PSScriptRoot "device_bridge.py") @bridgeArgs
exit $LASTEXITCODE
