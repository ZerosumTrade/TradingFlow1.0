#requires -Version 5.1
<#
.SYNOPSIS
    启动打包后的绿色版 exe 做端到端冒烟测试（原生窗口启动 + 无界面 API / 行情 / 回测 / Paper 下单）。

.DESCRIPTION
    实际执行 scripts\smoke_test_dist.py：
      A) 以随机端口 + 临时数据目录启动 --no-open 自动化 API，校验 health/bootstrap/快照/
         K 线/盘口/逐笔/缩略图/回测/外部指标 worker/Paper 下单/模式切换；
      B) 再以默认启动方式（原生 PySide6 窗口）启动 exe，确认主窗口/启动日志出现、
         不开放 API 端口，并用 WM_CLOSE 关闭窗口后进程正常退出。
    不联网、不使用真实凭证；测试后自动关闭进程并清理临时数据目录。
    绿色版默认路径为 release\TradingFlow-portable\TradingFlow.exe。
    无交互桌面环境可加 -SkipNative 跳过 B（交互桌面验证由 lead 人工确认）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\smoke_test_dist.ps1
    pwsh -File scripts\smoke_test_dist.ps1 -KeepData
    pwsh -File scripts\smoke_test_dist.ps1 -Exe "C:\Temp\Install\TradingFlow.exe"
#>
[CmdletBinding()]
param(
    [string]$Exe = '',
    [string]$DataDir = '',
    [double]$Timeout = 90,
    [double]$NativeTimeout = 60,
    [switch]$KeepData,
    [switch]$SkipNative
)

. (Join-Path $PSScriptRoot '_common.ps1')

$root = Get-TradingFlowRoot
$python = Get-TradingFlowPython $root
if (-not $Exe) { $Exe = Join-Path $root 'release\TradingFlow-portable\TradingFlow.exe' }
if (-not (Test-Path -LiteralPath $Exe)) {
    throw "找不到要测试的 exe：$Exe。请先运行 scripts\build_portable.ps1（或指定 -Exe）。"
}
$smoke = Join-Path $root 'scripts\smoke_test_dist.py'
$args = @($smoke, '--exe', $Exe, '--timeout', [string]$Timeout, '--native-timeout', [string]$NativeTimeout)
if ($DataDir) { $args += @('--data-dir', $DataDir) }
if ($KeepData) { $args += '--keep-data' }
if ($SkipNative) { $args += '--skip-native' }

Write-TradingFlowBanner '绿色版冒烟测试（原生窗口 + API）'
& $python @args
$code = $LASTEXITCODE
if ($null -eq $code) { $code = 0 }
if ($code -ne 0) { Write-TradingFlowErr "冒烟测试失败（退出码 $code）" } else { Write-Ok '冒烟测试通过' }
exit $code
