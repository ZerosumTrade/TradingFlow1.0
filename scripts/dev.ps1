#requires -Version 5.1
<#
.SYNOPSIS
    源码模式启动 TradingFlow（PySide6 原生桌面窗口；默认数据目录 var/）。

.DESCRIPTION
    使用 .venv\Scripts\python.exe 启动 main.py。默认打开 **PySide6 原生桌面窗口**
    （Qt Widgets；关闭窗口即退出）；默认数据目录为源码旁的 var/（可用 -DataDir 覆盖）。
    加 -Headless（别名 -Api / -NoOpen）则不启动原生窗口，只启动本地自动化 API
    （--no-open），用于脚本/接口测试/无头调试；此时可配合 -Port / -BindHost。
    旧 Web/浏览器界面已移除：源码启动不再打开 Edge/Chrome。
    依赖：.venv 已安装 requirements.txt（含 PySide6==6.8.3）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
    pwsh -File scripts\dev.ps1 -Headless -Port 8765
    pwsh -File scripts\dev.ps1 -Api -DataDir E:\Temp\tradingflow-dev
#>
[CmdletBinding()]
param(
    [Alias('NoOpen', 'Api')]
    [switch]$Headless,
    [int]$Port = 0,
    [string]$DataDir = '',
    [string]$BindHost = '',
    [switch]$DebugLog
)

. (Join-Path $PSScriptRoot '_common.ps1')

$root = Get-TradingFlowRoot
$python = Get-TradingFlowPython $root
$main = Join-Path $root 'main.py'
if (-not (Test-Path -LiteralPath $main)) { throw "缺少入口文件：$main" }

$runArgs = @($main)
if ($Headless) { $runArgs += '--no-open' }
if ($Port -gt 0) { $runArgs += @('--port', [string]$Port) }
if ($DataDir) { $runArgs += @('--data-dir', $DataDir) }
if ($BindHost) { $runArgs += @('--host', $BindHost) }
if ($DebugLog) { $runArgs += '--debug' }

if (-not $Headless) {
    $pysideOk = $false
    try {
        & $python -c "import PySide6" 2>$null | Out-Null
        $pysideOk = ($LASTEXITCODE -eq 0)
    } catch { }
    if (-not $pysideOk) {
        throw '当前 .venv 缺少 PySide6（原生桌面界面必需）。请运行：.venv\Scripts\python.exe -m pip install -r requirements.txt'
    }
    if ($Port -gt 0 -or $BindHost) {
        Write-TradingFlowWarn '-Port / -BindHost 仅在 -Headless（--no-open/--api）自动化 API 模式下生效；原生窗口模式会忽略它们。'
    }
}

Write-TradingFlowBanner '源码启动 TradingFlow（PySide6 原生桌面版）'
Write-Host ("  Python   : " + $python) -ForegroundColor DarkGray
Write-Host ("  入口     : " + $main) -ForegroundColor DarkGray
if ($DataDir) { Write-Host ("  数据目录 : " + $DataDir) -ForegroundColor DarkGray } else { Write-Host ("  数据目录 : " + (Join-Path $root 'var') + "（默认）") -ForegroundColor DarkGray }
if ($Headless) {
    $urlPort = if ($Port -gt 0) { $Port } else { 8765 }
    Write-Host ("  启动后访问 : http://127.0.0.1:" + $urlPort + "/api/health  （--no-open：无界面 API 模式，不启动原生窗口；Ctrl+C 停止）") -ForegroundColor Yellow
} else {
    Write-Host '  启动后将打开原生桌面窗口（PySide6/Qt Widgets；无浏览器/Web 页面）。' -ForegroundColor Yellow
}
Write-Host '  首次运行会生成 var\config 并自动执行一次回测种子；按 Ctrl+C 可优雅退出。' -ForegroundColor DarkGray
Write-Host ''

$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'   # 应用日志/警告走 stderr 时不中断（PS 5.1 行为差异）
& $python @runArgs
$code = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($null -eq $code) { $code = 0 }
if ($code -ne 0) { Write-TradingFlowErr "程序退出码：$code" }
exit $code
