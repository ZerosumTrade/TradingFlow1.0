#requires -Version 5.1
<#
.SYNOPSIS
    构建 TradingFlow 绿色版（PyInstaller onedir）并生成便携 zip、SHA256 与安装源目录。

.DESCRIPTION
    步骤：清理 → PyInstaller(packaging\tradingflow.spec) → 校验 PySide6/Qt 运行库与
    qwindows 平台插件 → 组装 release\TradingFlow-portable 与
    release\TradingFlow-installer-src → scripts\verify_dist.py 校验 → 压缩 zip → SHA256。
    产品为 PySide6 原生桌面程序（默认启动原生窗口，--no-open/--api 为无界面自动化 API）；
    旧 Web 静态资源已移除，构建不再依赖/检查 web\。
    绿色版目录带 .portable 标记（数据写 <app>\data）；安装源目录不带 .portable
    （安装版数据写 %LOCALAPPDATA%\TradingFlow）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1
    pwsh -File scripts\build_portable.ps1 -SkipZip
#>
[CmdletBinding()]
param(
    [switch]$SkipZip,
    [switch]$SkipVerify,
    [switch]$KeepBuild
)

. (Join-Path $PSScriptRoot '_common.ps1')

$root = Get-TradingFlowRoot
$python = Get-TradingFlowPython $root
$version = Get-TradingFlowVersion $root
$product = 'TradingFlow'
$zipName = "TradingFlow-$version-win64-portable.zip"
$releaseDir = Join-Path $root 'release'
$portableDir = Join-Path $releaseDir 'TradingFlow-portable'
$installerSrcDir = Join-Path $releaseDir 'TradingFlow-installer-src'
$zipPath = Join-Path $releaseDir $zipName
$distApp = Join-Path $root "dist\$product"
$spec = Join-Path $root 'packaging\tradingflow.spec'
$verifyScript = Join-Path $root 'scripts\verify_dist.py'

Write-TradingFlowBanner "构建绿色版 TradingFlow v$version"

# ---------------------------------------------------------------- 0. 前置检查
Write-Step '检查构建前置条件'
foreach ($required in @(
        (Join-Path $root 'main.py'),
        (Join-Path $root 'tradingflow\version.py'),
        (Join-Path $root 'tradingflow\native\main_window.py'),
        (Join-Path $root 'tradingflow\native\chart.py'),
        (Join-Path $root 'tradingflow\native\studio.py'),
        (Join-Path $root 'tradingflow\native\backtest_view.py'),
        (Join-Path $root 'tradingflow\native\bridge.py'),
        (Join-Path $root 'tradingflow\native\theme.py'),
        (Join-Path $root 'config\ui.json'),
        $spec,
        (Join-Path $root 'packaging\version_info.txt'),
        (Join-Path $root 'assets\tradingflow.ico'),
        $verifyScript,
        (Join-Path $root 'README.md'),
        (Join-Path $root 'QUICKSTART.md'),
        (Join-Path $root '使用说明.txt'),
        (Join-Path $root 'RISK_DISCLOSURE.md')
    )) {
    if (-not (Test-Path -LiteralPath $required)) {
        throw "缺少构建必需文件：$required（请确认代码/文档已就绪）"
    }
}
# 原生版断言：旧 Web 入口不应再存在（存在说明改版不彻底或旧文件回退）
if (Test-Path -LiteralPath (Join-Path $root 'web')) {
    Write-TradingFlowWarn '发现旧 web\ 目录：原生版构建不会打包它（可作为旧文件清理提示）'
}
Write-Ok '前置文件齐全（含原生 UI 模块与 config\ui.json）'

# ---------------------------------------------------------------- 1. 清理
if (-not $KeepBuild) {
    Write-Step '清理旧的构建产物（build / dist / release 目标目录）'
    foreach ($rel in @('build', 'dist', 'release/TradingFlow-portable', 'release/TradingFlow-installer-src')) {
        Remove-TradingFlowArtifact -Root $root -RelativePath $rel
    }
    $oldSourceZip = Join-Path $releaseDir "TradingFlow-$version-source.zip"
    foreach ($old in @($zipPath, ($zipPath + '.sha256'), $oldSourceZip, ($oldSourceZip + '.sha256'))) {
        if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
    }
    Write-Ok '旧产物已清理'
} else {
    Write-TradingFlowWarn '已指定 -KeepBuild：保留 build/ 与 dist/（PyInstaller 仍会使用 --clean）'
}

# ---------------------------------------------------------------- 2. PyInstaller
Write-Step '运行 PyInstaller（onedir / windowed / 图标 / 资源内嵌）'
New-Item -ItemType Directory -Force -Path (Join-Path $root 'build') | Out-Null
$log = Join-Path $root 'build\pyinstaller.log'
$pyiArgs = @(
    '-m', 'PyInstaller', '--noconfirm', '--clean',
    '--distpath', (Join-Path $root 'dist'),
    '--workpath', (Join-Path $root 'build\pyinstaller'),
    $spec
)
$started = Get-Date
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
Push-Location $root
try {
    & $python @pyiArgs *> $log
    $pyiCode = $LASTEXITCODE
} finally {
    Pop-Location
}
$ErrorActionPreference = $prevEap
Write-Host ("        PyInstaller 退出码：$pyiCode，耗时 " + [int]((Get-Date) - $started).TotalSeconds + ' 秒') -ForegroundColor DarkGray
if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 12 | ForEach-Object { Write-Host ("        | " + $_) -ForegroundColor DarkGray } }
if ($pyiCode -ne 0) {
    throw "PyInstaller 失败（退出码 $pyiCode）。完整日志：$log"
}
$exePath = Join-Path $distApp "$product.exe"
$internalDir = Join-Path $distApp '_internal'
if (-not (Test-Path -LiteralPath $exePath)) { throw "PyInstaller 未生成 $exePath" }
if (-not (Test-Path -LiteralPath (Join-Path $internalDir 'config\app.json'))) { throw "PyInstaller 产物缺少 _internal\config\app.json" }
if (-not (Test-Path -LiteralPath (Join-Path $internalDir 'config\ui.json'))) { throw "PyInstaller 产物缺少 _internal\config\ui.json（新 MT5 原生主题配置未打入）" }
if (Test-Path -LiteralPath (Join-Path $internalDir 'web')) { throw "PyInstaller 产物仍包含旧 _internal\web 资源（应已从 spec datas 移除，请检查 packaging\tradingflow.spec）" }

# ---- 原生运行时：PySide6 / Qt 运行库与平台插件必须被收集 ----
if (-not (Test-Path -LiteralPath (Join-Path $internalDir 'PySide6'))) {
    throw "PyInstaller 产物缺少 _internal\PySide6（PySide6 未被打包；请检查 spec 是否排除了 PySide6 或 PySide6 安装不完整）"
}
$qtPlatforms = @(Get-ChildItem -LiteralPath $internalDir -Recurse -Filter 'qwindows.dll' -File -ErrorAction SilentlyContinue)
if ($qtPlatforms.Count -lt 1) {
    throw "PyInstaller 产物缺少 Qt Windows 平台插件 qwindows.dll（原生窗口无法启动；请检查 PyInstaller PySide6 hooks 与 Qt 插件目录）"
}
foreach ($qtDll in @('Qt6Core.dll', 'Qt6Gui.dll', 'Qt6Widgets.dll')) {
    $hit = @(Get-ChildItem -LiteralPath $internalDir -Recurse -Filter $qtDll -File -ErrorAction SilentlyContinue)
    if ($hit.Count -lt 1) { throw "PyInstaller 产物缺少 Qt 运行库 $qtDll（PySide6 未正确收集）" }
}
foreach ($badAddon in @('Qt6WebEngineCore.dll', 'Qt6WebEngineWidgets.dll', 'Qt6WebEngineQuick.dll', 'Qt6Quick.dll', 'Qt6Qml.dll', 'Qt63DCore.dll', 'Qt6Charts.dll')) {
    $bad = @(Get-ChildItem -LiteralPath $internalDir -Recurse -Filter $badAddon -File -ErrorAction SilentlyContinue)
    if ($bad.Count -gt 0) { throw "PyInstaller 产物误打入未使用的 Qt Addon：$badAddon（请检查 packaging\tradingflow.spec 的 excludes）" }
}
$internalSize = [math]::Round((@(Get-ChildItem -LiteralPath $internalDir -Recurse -File -Force) | Measure-Object -Property Length -Sum).Sum / 1MB, 2)
$qtRel = $qtPlatforms[0].FullName.Substring($internalDir.Length + 1)
Write-Ok ('PyInstaller 完成：' + [math]::Round((Get-Item -LiteralPath $exePath).Length / 1MB, 2) + ' MB exe；_internal ' + $internalSize + ' MB；Qt 插件 ' + $qtRel)

# ---------------------------------------------------------------- 2.5 v5.1 TakyTokoya 发行签名
# 必须在 PyInstaller 之后、组装/zip 之前：便携目录、安装源、便携 zip 才会都带签名 exe。
Write-Step 'TakyTokoya 发行签名（Authenticode：TradingFlow.exe）'
& (Join-Path $PSScriptRoot 'sign_release.ps1') -Files @($exePath) -CreateIfMissing
if ($LASTEXITCODE -ne 0) { throw "TakyTokoya 发行签名失败（TradingFlow.exe，退出码 $LASTEXITCODE）" }
Write-Ok 'TradingFlow.exe Authenticode 已签名（TakyTokoya Release Signing；自签名限制见 docs\RELEASE_SIGNATURE.md）'

# ---------------------------------------------------------------- 3. 组装目录
$logsReadme = @"
# logs（占位目录）

本目录是发行包预留的日志占位目录，默认不写入运行日志。

实际运行日志位于**数据目录**的 ``logs`` 子目录：

- 绿色版：``<解压目录>\TradingFlow-portable\data\logs``
- 安装版：``%LOCALAPPDATA%\TradingFlow\logs``

日志文件为 ``*.jsonl``（结构化）与 ``fatal.log``（崩溃信息，仅异常时生成）。
排查问题时请提供最近的日志；日志可能包含交易参数，请勿公开分享包含账户信息的日志。
"@

function Copy-ReleaseDocs {
    param([string]$Target)
    # 顶层用户文档 + 许可 + 品牌资源（README 内嵌 assets/tradingflow.png 需要顶层 assets）
    foreach ($doc in @('README.md', 'QUICKSTART.md', '使用说明.txt', 'RISK_DISCLOSURE.md', 'CHANGELOG.md')) {
        Copy-Item -LiteralPath (Join-Path $root $doc) -Destination (Join-Path $Target $doc) -Force
    }
    Copy-Item -LiteralPath (Join-Path $root 'packaging\LICENSE.txt') -Destination (Join-Path $Target 'LICENSE.txt') -Force
    $assetsTarget = Join-Path $Target 'assets'
    if (Test-Path -LiteralPath $assetsTarget) { Remove-Item -LiteralPath $assetsTarget -Recurse -Force }
    Copy-TradingFlowDirectory -Source (Join-Path $root 'assets') -Destination $assetsTarget
    # docs/（排除内部契约/设计 brief）
    $docsTarget = Join-Path $Target 'docs'
    if (Test-Path -LiteralPath $docsTarget) { Remove-Item -LiteralPath $docsTarget -Recurse -Force }
    Copy-TradingFlowDirectory -Source (Join-Path $root 'docs') -Destination $docsTarget
    foreach ($internal in @('contracts.md', 'ui-brief.md')) {
        $p = Join-Path $docsTarget $internal
        if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force }
    }
    # config_template/（不包含任何密钥/本地私密配置）
    $cfgTarget = Join-Path $Target 'config_template'
    if (Test-Path -LiteralPath $cfgTarget) { Remove-Item -LiteralPath $cfgTarget -Recurse -Force }
    Copy-TradingFlowDirectory -Source (Join-Path $root 'config') -Destination $cfgTarget
    Get-ChildItem -LiteralPath $cfgTarget -Recurse -Force -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like '*secret*' -or $_.Name -like '*.local.json' } |
        Remove-Item -Force -ErrorAction SilentlyContinue
    # examples/
    $examplesTarget = Join-Path $Target 'examples'
    if (Test-Path -LiteralPath $examplesTarget) { Remove-Item -LiteralPath $examplesTarget -Recurse -Force }
    Copy-TradingFlowDirectory -Source (Join-Path $root 'examples') -Destination $examplesTarget
    # logs/ 占位（只放 README.md）
    $logsTarget = Join-Path $Target 'logs'
    New-Item -ItemType Directory -Force -Path $logsTarget | Out-Null
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText((Join-Path $logsTarget 'README.md'), $logsReadme, $utf8NoBom)
    # 内部文档不应出现在 _internal/docs（spec 已排除，这里再兜底一次）
    $internalDocs = Join-Path $Target '_internal\docs'
    if (Test-Path -LiteralPath $internalDocs) {
        foreach ($internal in @('contracts.md', 'ui-brief.md')) {
            $p = Join-Path $internalDocs $internal
            if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force }
        }
    }
}

function Assemble-Release {
    param([string]$Target, [bool]$Portable)
    Write-Step ("组装 " + (Split-Path -Leaf $Target) + $(if ($Portable) { '（绿色版，带 .portable）' } else { '（安装源，不带 .portable）' }))
    if (Test-Path -LiteralPath $Target) {
        try {
            Remove-Item -LiteralPath $Target -Recurse -Force -ErrorAction Stop
        } catch {
            # 目录本身可能被工作目录/句柄占用（Windows 不允许删除空目录）；清空内容后继续组装即可。
            Get-ChildItem -LiteralPath $Target -Force -ErrorAction SilentlyContinue |
                Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
            $left = @(Get-ChildItem -LiteralPath $Target -Force -ErrorAction SilentlyContinue)
            if ($left.Count -gt 0) { throw }
            Write-TradingFlowWarn ("目录本身被占用，已清空内容并继续组装：" + $Target)
        }
    }
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    # exe + _internal（_internal 内含 PySide6/Qt、config/docs/examples/assets 等资源；不再有 web）
    Copy-Item -Path (Join-Path $distApp '*') -Destination $Target -Recurse -Force
    if (-not (Test-Path -LiteralPath (Join-Path $Target "$product.exe"))) { throw "组装失败：缺少 $product.exe" }
    if (-not (Test-Path -LiteralPath (Join-Path $Target '_internal\config\app.json'))) {
        throw "组装失败：缺少 _internal\config\app.json（配置模板未按预期内嵌）"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Target '_internal\config\ui.json'))) {
        throw "组装失败：缺少 _internal\config\ui.json（新 MT5 原生主题配置未按预期内嵌）"
    }
    if (Test-Path -LiteralPath (Join-Path $Target '_internal\web')) {
        throw "组装失败：发行目录仍包含旧 _internal\web 资源（原生版不应携带 Web 页面）"
    }
    $assembledQt = @(Get-ChildItem -LiteralPath (Join-Path $Target '_internal') -Recurse -Filter 'qwindows.dll' -File -ErrorAction SilentlyContinue)
    if ($assembledQt.Count -lt 1) {
        throw "组装失败：缺少 Qt 平台插件 qwindows.dll（原生窗口无法启动）"
    }
    Copy-ReleaseDocs -Target $Target
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $marker = Join-Path $Target '.portable'
    if ($Portable) {
        [System.IO.File]::WriteAllText($marker, "TradingFlow portable marker`r`nData directory: <app>\data`r`nDo not copy this file into an installed build.`r`n", $utf8NoBom)
    } else {
        if (Test-Path -LiteralPath $marker) { Remove-Item -LiteralPath $marker -Force }
    }
    # 防御：发行目录绝不应含 data/ 用户数据
    $dataDir = Join-Path $Target 'data'
    if (Test-Path -LiteralPath $dataDir) { Remove-Item -LiteralPath $dataDir -Recurse -Force }
    $count = @(Get-ChildItem -LiteralPath $Target -Recurse -File -Force).Count
    Write-Ok ("已组装 " + (Split-Path -Leaf $Target) + "：$count 个文件")
}

New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
Assemble-Release -Target $portableDir -Portable $true
Assemble-Release -Target $installerSrcDir -Portable $false

# ---------------------------------------------------------------- 4. 校验
if (-not $SkipVerify) {
    Write-Step '运行 verify_dist.py 校验发布目录（密钥/用户数据/必需文件）'
    & $python $verifyScript $portableDir $installerSrcDir
    if ($LASTEXITCODE -ne 0) { throw "发布目录校验失败（退出码 $LASTEXITCODE），已中止 zip 打包" }
    Write-Ok '发布目录校验通过'
} else {
    Write-TradingFlowWarn '已跳过 verify_dist.py 校验（-SkipVerify）'
}

# ---------------------------------------------------------------- 5. zip
$zipHash = $null
if (-not $SkipZip) {
    Write-Step "压缩绿色版 zip：$zipName（含顶层目录 TradingFlow-portable/）"
    if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
    if (Test-Path -LiteralPath ($zipPath + '.sha256')) { Remove-Item -LiteralPath ($zipPath + '.sha256') -Force }
    $zipStart = Get-Date
    Compress-Archive -Path $portableDir -DestinationPath $zipPath -CompressionLevel Optimal -Force
    if (-not (Test-Path -LiteralPath $zipPath)) { throw "Compress-Archive 未生成 $zipPath" }
    Write-Host ("        zip 耗时 " + [int]((Get-Date) - $zipStart).TotalSeconds + ' 秒') -ForegroundColor DarkGray
    if (-not $SkipVerify) {
        Write-Step '校验 zip 内容（zip 条目 / 必需文件 / 禁止项 / 密钥扫描）'
        & $python $verifyScript $zipPath
        if ($LASTEXITCODE -ne 0) { throw "zip 校验失败（退出码 $LASTEXITCODE）" }
        Write-Ok 'zip 校验通过'
    }
    $zipHash = Write-Sha256File -Path $zipPath
    Write-Ok ("SHA256：" + $zipHash)
} else {
    Write-TradingFlowWarn '已跳过 zip 打包（-SkipZip）：仅生成绿色目录与安装源目录'
}

# ---------------------------------------------------------------- 6. 汇总
$portableSize = [math]::Round((@(Get-ChildItem -LiteralPath $portableDir -Recurse -File -Force) | Measure-Object -Property Length -Sum).Sum / 1MB, 2)
Write-TradingFlowBanner "绿色版构建完成（v$version · PySide6 原生桌面版）"
Write-Host ("  绿色目录 : " + $portableDir + "  (" + $portableSize + " MB)") -ForegroundColor White
Write-Host ("  安装源   : " + $installerSrcDir) -ForegroundColor White
if (-not $SkipZip) {
    $zipSize = [math]::Round((Get-Item -LiteralPath $zipPath).Length / 1MB, 2)
    Write-Host ("  便携 zip : " + $zipPath + "  (" + $zipSize + " MB)") -ForegroundColor White
    Write-Host ("  SHA256   : " + $zipHash) -ForegroundColor White
    Write-Host ("  校验文件 : " + $zipPath + '.sha256') -ForegroundColor White
}
Write-Host ''
Write-Host '下一步：' -ForegroundColor Yellow
Write-Host '  · 运行 scripts\build_installer.ps1 编译 Inno 安装包（需先准备好 ISCC.exe）'
Write-Host '  · 运行 scripts\smoke_test_dist.ps1 对绿色版做原生窗口 + API 启动/接口/回测/Paper 下单冒烟测试'
Write-Host '  · 首次运行原生窗口默认启动（无 Web 页面）；--no-open/--api 仅为无界面自动化 API 模式'
