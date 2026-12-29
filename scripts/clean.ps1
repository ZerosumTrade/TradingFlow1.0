#requires -Version 5.1
<#
.SYNOPSIS
    清理构建产物（build / dist / release 发布目录、安装包与旧校验和），
    不删除 .venv、.tools、源码与当前用户数据。

.DESCRIPTION
    默认保留源码运行数据 var/、.venv、.tools、源码、配置模板、文档（含 docs\images 截图）
    与 release\RELEASE_NOTES-*.md 发布说明。
    使用 -IncludeData 才会同时删除源码运行数据 var/（不可恢复，请先备份方案/回测）。
    使用 -All 还会清理 .pytest_cache 与 tradingflow/、scripts/ 下的 __pycache__。
    本脚本删除 release 下旧 zip / 安装包 / .sha256 / SHA256SUMS.txt 与两个组装目录；
    发布说明由发布收尾流程写入，不随 clean 删除（旧版说明请人工确认后清理）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\clean.ps1
    pwsh -File scripts\clean.ps1 -IncludeData
#>
[CmdletBinding()]
param(
    [switch]$IncludeData,
    [switch]$All
)

. (Join-Path $PSScriptRoot '_common.ps1')

$root = Get-TradingFlowRoot
$releaseDir = Join-Path $root 'release'
$version = Get-TradingFlowVersion $root

Write-TradingFlowBanner '清理 TradingFlow 构建产物'
Write-Host '不会删除：.venv、.tools、docs\images、源码、配置模板、release\RELEASE_NOTES-*.md、用户数据 var/（除非 -IncludeData）。' -ForegroundColor DarkGray

# 构建目录 + 绿色版/安装源目录（原生版仍为 onedir + 安装源）
foreach ($rel in @('build', 'dist', 'release/TradingFlow-portable', 'release/TradingFlow-installer-src')) {
    Remove-TradingFlowArtifact -Root $root -RelativePath $rel
}
# 旧 Web / QA / 截图历史目录（若残留）
foreach ($rel in @('release/screenshots', 'release/qa')) {
    if (Test-Path -LiteralPath (Join-Path $root $rel)) {
        Remove-TradingFlowArtifact -Root $root -RelativePath $rel
    }
}

if ($All) {
    foreach ($rel in @('.pytest_cache')) { Remove-TradingFlowArtifact -Root $root -RelativePath $rel }
    Get-ChildItem -LiteralPath (Join-Path $root 'tradingflow') -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -LiteralPath (Join-Path $root 'scripts') -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Write-Ok '已清理缓存（.pytest_cache / __pycache__）'
}

if (Test-Path -LiteralPath $releaseDir) {
    $releaseFull = [System.IO.Path]::GetFullPath($releaseDir)
    # 只清理 release 根下已知的发布产物/旧说明；其它内容（如最终 notes）由用户/收尾流程确认
    $patterns = @(
        'TradingFlow-*-win64-portable.zip',
        'TradingFlow-*-win64-portable.zip.sha256',
        'TradingFlow-*-source.zip',
        'TradingFlow-*-source.zip.sha256',
        'TradingFlow-Setup-*-win64.exe',
        'TradingFlow-Setup-*-win64.exe.sha256',
        'SHA256SUMS.txt'
    )
    foreach ($pat in $patterns) {
        Get-ChildItem -LiteralPath $releaseFull -Filter $pat -File -ErrorAction SilentlyContinue | ForEach-Object {
            if ($_.FullName.StartsWith($releaseFull, [System.StringComparison]::OrdinalIgnoreCase)) {
                Remove-Item -LiteralPath $_.FullName -Force
                Write-Host ("        已删除 release\" + $_.Name) -ForegroundColor DarkGray
            }
        }
    }
}

if ($IncludeData) {
    Remove-TradingFlowArtifact -Root $root -RelativePath 'var'
    Write-TradingFlowWarn '已删除源码运行数据 var/（含自定义方案、回测结果、日志、插件与 secrets.local.json，如存在）。'
} else {
    Write-Host '        保留源码运行数据 var/（如需清理请加 -IncludeData）' -ForegroundColor DarkGray
}

Write-Ok '清理完成'
