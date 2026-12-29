#requires -Version 5.1
<#
.SYNOPSIS
    一键流水线：测试 → 绿色版 → 安装包 → 校验 → 汇总 SHA256。

.DESCRIPTION
    默认执行全部步骤；没有 ISCC.exe 时安装包步骤会失败中止（绿色版与 zip 通常已生成）。
    TradingFlow 为 PySide6 原生桌面程序：绿色版/安装源/zip 均含 Qt 运行库与 qwindows
    平台插件，不再包含旧 web\ 静态资源（构建前置检查也已移除 web\index.html）。
    最后还会生成 TradingFlow-<version>-source.zip 源码包（供日后维护/扩展，不含
    .venv/.tools/build/dist/release/var/用户数据/密钥），并纳入 verify 与 SHA256SUMS。
    无 Inno 环境可加 -SkipInstaller 仅构建/校验绿色版；-SkipTests 可跳过 pytest。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\build_all.ps1
    pwsh -File scripts\build_all.ps1 -SkipInstaller
#>
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SkipInstaller
)

. (Join-Path $PSScriptRoot '_common.ps1')

$root = Get-TradingFlowRoot
$python = Get-TradingFlowPython $root
$version = Get-TradingFlowVersion $root
$releaseDir = Join-Path $root 'release'

Write-TradingFlowBanner "TradingFlow v$version 发布流水线"

foreach ($required in @(
        (Join-Path $root 'main.py'),
        (Join-Path $root 'tradingflow\native\main_window.py'),
        (Join-Path $root 'tradingflow\native\bridge.py'),
        (Join-Path $root 'tradingflow\native\theme.py'),
        (Join-Path $root 'config\ui.json'),
        (Join-Path $root 'packaging\tradingflow.spec'),
        (Join-Path $root 'packaging\TradingFlow.iss'),
        (Join-Path $root 'scripts\build_portable.ps1'),
        (Join-Path $root 'scripts\build_installer.ps1'),
        (Join-Path $root 'scripts\build_source_zip.py')
    )) {
    if (-not (Test-Path -LiteralPath $required)) { throw "缺少必需文件：$required" }
}

# ---------------------------------------------------------------- 1. 测试
if (-not $SkipTests) {
    Write-Step '运行 pytest 离线测试套件'
    $log = Join-Path $root 'build\pytest.log'
    New-Item -ItemType Directory -Force -Path (Join-Path $root 'build') | Out-Null
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    Push-Location $root
    try {
        & $python -m pytest -q *> $log
        $pytestCode = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $ErrorActionPreference = $prevEap
    if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 15 | ForEach-Object { Write-Host ("        | " + $_) -ForegroundColor DarkGray } }
    if ($pytestCode -ne 0) {
        throw "pytest 失败（退出码 $pytestCode）。完整日志：$log。已中止构建。"
    }
    Write-Ok '测试通过'
} else {
    Write-TradingFlowWarn '已跳过 pytest（-SkipTests）'
}

# ---------------------------------------------------------------- 2. 绿色版
Write-Step '构建绿色版 / 安装源 / zip'
& (Join-Path $PSScriptRoot 'build_portable.ps1')
if ($LASTEXITCODE -ne 0) { throw "build_portable.ps1 失败（退出码 $LASTEXITCODE）" }

# ---------------------------------------------------------------- 3. 安装包
$installerBuilt = $false
if (-not $SkipInstaller) {
    Write-Step '编译 Inno 安装包'
    & (Join-Path $PSScriptRoot 'build_installer.ps1')
    if ($LASTEXITCODE -ne 0) { throw "build_installer.ps1 失败（退出码 $LASTEXITCODE）" }
    $installerBuilt = $true
} else {
    Write-TradingFlowWarn '已跳过安装包（-SkipInstaller）：未编译 Inno Setup 安装程序'
}

# ---------------------------------------------------------------- 3.5 源码包
$sourceZipPath = Join-Path $releaseDir "TradingFlow-$version-source.zip"
Write-Step '生成源码包 TradingFlow-<version>-source.zip（保留源代码，供日后维护/扩展）'
$sourceZipScript = Join-Path $root 'scripts\build_source_zip.py'
New-Item -ItemType Directory -Force -Path (Join-Path $root 'build') | Out-Null
$srcLog = Join-Path $root 'build\source_zip.log'
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $python $sourceZipScript *> $srcLog
$srcCode = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if (Test-Path -LiteralPath $srcLog) { Get-Content -LiteralPath $srcLog -Tail 5 | ForEach-Object { Write-Host ("        | " + $_) -ForegroundColor DarkGray } }
if ($srcCode -ne 0) { throw "build_source_zip.py 失败（退出码 $srcCode）。完整日志：$srcLog" }
if (-not (Test-Path -LiteralPath $sourceZipPath)) { throw "源码包未生成：$sourceZipPath" }
$sourceZipHash = Write-Sha256File -Path $sourceZipPath
Write-Ok ("源码包：" + $sourceZipPath + "（" + [math]::Round((Get-Item -LiteralPath $sourceZipPath).Length / 1MB, 2) + " MB）SHA256：" + $sourceZipHash)

# ---------------------------------------------------------------- 4. 最终校验 + 汇总校验和
$zipPath = Join-Path $releaseDir "TradingFlow-$version-win64-portable.zip"
$setupPath = Join-Path $releaseDir "TradingFlow-Setup-$version-win64.exe"
$exePath = Join-Path $releaseDir 'TradingFlow-portable\TradingFlow.exe'
$portableDir = Join-Path $releaseDir 'TradingFlow-portable'
$installerSrcDir = Join-Path $releaseDir 'TradingFlow-installer-src'
$verifyScript = Join-Path $root 'scripts\verify_dist.py'

Write-Step '最终发布校验：verify_dist.py（portable + installer-src + zip + source zip；含 PySide6/Qt 与源码包检查）'
if (-not (Test-Path -LiteralPath $zipPath)) { throw "缺少便携 zip：$zipPath" }
if (-not (Test-Path -LiteralPath $sourceZipPath)) { throw "缺少源码 zip：$sourceZipPath" }
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $python $verifyScript $portableDir $installerSrcDir $zipPath $sourceZipPath
$verifyCode = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($verifyCode -ne 0) { throw "最终发布校验失败（退出码 $verifyCode）；请修复后重新构建" }
Write-Ok '最终发布校验通过（4 个目标：portable 目录 + installer-src 目录 + 便携 zip + 源码 zip）'

Write-Step '汇总发布产物与 SHA256'

$sumPath = Join-Path $releaseDir 'SHA256SUMS.txt'
$lines = New-Object System.Collections.Generic.List[string]
$summary = New-Object System.Collections.Generic.List[object]
$targets = @($zipPath)
if (Test-Path -LiteralPath $setupPath) { $targets += $setupPath }
if (Test-Path -LiteralPath $exePath) { $targets += $exePath }
if (Test-Path -LiteralPath $sourceZipPath) { $targets += $sourceZipPath }
foreach ($t in $targets) {
    $hash = Get-Sha256Hex $t
    $rel = $t.Substring($root.Length).TrimStart('\').Replace('\', '/')
    $lines.Add(($hash + '  ' + $rel))
    $sizeMb = [math]::Round((Get-Item -LiteralPath $t).Length / 1MB, 2)
    $summary.Add([pscustomobject]@{ File = $rel; SizeMB = $sizeMb; SHA256 = $hash })
}
$generatedUtc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$header = @(
    "# TradingFlow v$version — SHA256SUMS",
    ("# 生成时间(UTC): " + $generatedUtc),
    "# 校验方式: Get-FileHash -Algorithm SHA256 <文件>；或使用软件自带 .sha256 文件",
    ""
)
# UTF-8 with BOM：便于 Windows PowerShell 5.1 的 Get-Content 正确显示中文注释
[System.IO.File]::WriteAllLines($sumPath, ($header + $lines), (New-Object System.Text.UTF8Encoding($true)))
Write-Ok ("校验和文件：" + $sumPath)

# ---------------------------------------------------------------- 5. v5.1 TakyTokoya 发行签名清单
if (Test-Path -LiteralPath $setupPath) {
    Write-Step '生成并校验 TakyTokoya 发行签名清单（RSA-SHA256 覆盖 4 产物 + notes + SHA256SUMS）'
    # 注意：必须在独立 powershell.exe 进程中 finalize/verify。与 Set-AuthenticodeSignature
    # 处于同一长进程时，CNG 私钥句柄在部分 Windows 上会报 Access denied（实测）；独立进程稳定。
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'finalize_release_signature.ps1')
    if ($LASTEXITCODE -ne 0) { throw "生成 TakyTokoya 发行签名清单失败（退出码 $LASTEXITCODE）" }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'verify_release_signature.ps1')
    if ($LASTEXITCODE -ne 0) { throw "TakyTokoya 发行签名校验失败（退出码 $LASTEXITCODE）" }
}

# 若存在安装包但本次未编译，提醒可能为旧产物
if (-not $installerBuilt -and (Test-Path -LiteralPath $setupPath)) {
    Write-TradingFlowWarn '已跳过安装包编译；release 中的 Setup exe 可能是之前编译的旧产物，请核对校验和与源码版本。'
}

Write-TradingFlowBanner "发布流水线完成（v$version）"
$summary | ForEach-Object {
    Write-Host ("  " + $_.File) -ForegroundColor White
    Write-Host ("    " + $_.SizeMB + " MB · " + $_.SHA256) -ForegroundColor DarkGray
}
Write-Host ''
Write-Host ("  便携 zip : " + $zipPath) -ForegroundColor Yellow
if (Test-Path -LiteralPath $setupPath) { Write-Host ("  安装包   : " + $setupPath) -ForegroundColor Yellow }
Write-Host ("  源码包   : " + $sourceZipPath) -ForegroundColor Yellow
Write-Host ("  汇总校验 : " + $sumPath) -ForegroundColor Yellow
Write-Host ''
$notesPath = Join-Path $releaseDir "RELEASE_NOTES-$version.md"
if (-not (Test-Path -LiteralPath $notesPath)) {
    Write-TradingFlowWarn ("尚未找到发布说明：" + $notesPath + "（请写入原生改版说明与最终 SHA256）")
}
Write-Host '建议下一步：' -ForegroundColor Yellow
Write-Host '  · pwsh -File scripts\smoke_test_dist.ps1                 # 绿色版：原生窗口启动 + API/回测/Paper 冒烟'
if (Test-Path -LiteralPath $setupPath) {
    Write-Host '  · pwsh -File scripts\test_installer.ps1                 # 静默安装→原生/API 冒烟→卸载/数据保留'
}
Write-Host '  · 查看 docs\07-packaging.md 与发布说明（release\RELEASE_NOTES-1.0.0.md）'
