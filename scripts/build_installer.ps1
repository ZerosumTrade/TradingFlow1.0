#requires -Version 5.1
<#
.SYNOPSIS
    使用 Inno Setup 6 编译 TradingFlow 安装包，并生成 SHA256。

.DESCRIPTION
    前提：已运行 scripts\build_portable.ps1 生成 release\TradingFlow-installer-src；
    安装源为 PySide6 原生桌面程序（含 _internal\PySide6 下的 Qt 运行库与 qwindows 平台插件，
    不再有旧 Web 静态资源），安装向导/描述均为原生桌面版，不涉及浏览器。
    本机有可用的 ISCC.exe（可放在 .tools\InnoSetup\ISCC.exe，或通过 -Iscc / ISCC_PATH
    / PATH / 标准安装目录提供）。脚本不会自动下载或安装 Inno Setup；若尚未安装，请先运行
    scripts\setup_innosetup.ps1（便携安装官方安装器）或手动安装 Inno Setup 6。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
    pwsh -File scripts\build_installer.ps1 -Iscc "D:\Tools\InnoSetup\ISCC.exe"
#>
[CmdletBinding()]
param(
    [string]$Iscc = '',
    [switch]$SkipVerify
)

. (Join-Path $PSScriptRoot '_common.ps1')

$root = Get-TradingFlowRoot
$python = Get-TradingFlowPython $root
$version = Get-TradingFlowVersion $root
$releaseDir = Join-Path $root 'release'
$srcDir = Join-Path $releaseDir 'TradingFlow-installer-src'
$iss = Join-Path $root 'packaging\TradingFlow.iss'
$setupName = "TradingFlow-Setup-$version-win64.exe"
$setupPath = Join-Path $releaseDir $setupName
$verifyScript = Join-Path $root 'scripts\verify_dist.py'

Write-TradingFlowBanner "编译 Inno 安装包 TradingFlow v$version"

# ---------------------------------------------------------------- 前置检查
Write-Step '检查安装源与 Inno Setup'
if (-not (Test-Path -LiteralPath $srcDir)) {
    throw "未找到安装源目录：$srcDir。请先运行 scripts\build_portable.ps1（或 build_all.ps1）。"
}
if (-not (Test-Path -LiteralPath (Join-Path $srcDir 'TradingFlow.exe'))) {
    throw "安装源目录缺少 TradingFlow.exe：$srcDir"
}
if (Test-Path -LiteralPath (Join-Path $srcDir '.portable')) {
    throw "安装源目录不应包含 .portable 标记（它会让安装版数据写到 Program Files）。请重新运行 build_portable.ps1。"
}
if (-not (Test-Path -LiteralPath (Join-Path $srcDir '_internal\PySide6'))) {
    throw "安装源目录缺少 _internal\PySide6（原生版 Qt 运行库未打入）。请重新运行 build_portable.ps1。"
}
$srcQt = @(Get-ChildItem -LiteralPath (Join-Path $srcDir '_internal') -Recurse -Filter 'qwindows.dll' -File -ErrorAction SilentlyContinue)
if ($srcQt.Count -lt 1) {
    throw "安装源目录缺少 Qt Windows 平台插件 qwindows.dll（安装后原生窗口无法启动）。请重新运行 build_portable.ps1。"
}
if (-not (Test-Path -LiteralPath (Join-Path $srcDir '_internal\config\ui.json'))) {
    throw "安装源目录缺少 _internal\config\ui.json（新 MT5 原生主题配置未打入）。请重新运行 build_portable.ps1。"
}
if (Test-Path -LiteralPath (Join-Path $srcDir '_internal\web')) {
    throw "安装源目录仍包含旧 _internal\web 资源（原生版不应携带 Web 页面）。请重新运行 build_portable.ps1。"
}
if (-not (Test-Path -LiteralPath $iss)) { throw "缺少 Inno 脚本：$iss" }

$isccPath = Test-TradingFlowIscc -Root $root -Explicit $Iscc
if (-not $isccPath) {
    Write-TradingFlowErr '未找到 ISCC.exe（Inno Setup 6 编译器）。'
    Write-Host ''
    Write-Host '可任选一种方式准备（脚本不自动安装）：' -ForegroundColor Yellow
    Write-Host '  1) 运行 scripts\setup_innosetup.ps1 尝试便携安装到 .tools\InnoSetup；'
    Write-Host '  2) 从 https://jrsoftware.org/isdl.php 下载完整安装包（约 10.6 MB）并安装 Inno Setup 6；'
    Write-Host '  3) 解包官方安装器，把 ISCC.exe 及其同目录文件放到 .tools\InnoSetup\；'
    Write-Host '  4) 通过 -Iscc "路径\ISCC.exe" 或环境变量 ISCC_PATH 指定。'
    Write-Host ''
    Write-Host '注意：此环境下 .tools\innosetup-6.7.4.exe 曾是不完整下载（7.85MB），会导致安装'
    Write-Host '挂起/解包失败；请核对官方大小（约 10.6MB）与 SHA256。官方支持 /PORTABLE=1 /CURRENTUSER。'
    throw 'ISCC.exe 不可用，无法编译安装包。'
}
Write-Host ("        ISCC: " + $isccPath) -ForegroundColor DarkGray
# 注意：ISCC.exe /? 会把用法写到 stderr 并以非零退出；在 Windows PowerShell 5.1 的
# ErrorActionPreference=Stop 下会变成终止错误，因此这里不再调用 /? 探测版本。
Write-Host ("        ISCC 文件大小：" + [math]::Round((Get-Item -LiteralPath $isccPath).Length / 1KB, 0) + " KB（Inno Setup 6）") -ForegroundColor DarkGray

if (-not $SkipVerify) {
    Write-Step '编译前校验安装源（密钥/用户数据/必需文件）'
    & $python $verifyScript $srcDir
    if ($LASTEXITCODE -ne 0) { throw "安装源校验失败（退出码 $LASTEXITCODE），已中止编译" }
    Write-Ok '安装源校验通过'
} else {
    Write-TradingFlowWarn '已跳过安装源校验（-SkipVerify）'
}

# ---------------------------------------------------------------- 编译
Write-Step ("调用 ISCC 编译 " + (Split-Path -Leaf $iss))
New-Item -ItemType Directory -Force -Path (Join-Path $root 'build') | Out-Null
$log = Join-Path $root 'build\installer.log'
if (Test-Path -LiteralPath $setupPath) { Remove-Item -LiteralPath $setupPath -Force }
if (Test-Path -LiteralPath ($setupPath + '.sha256')) { Remove-Item -LiteralPath ($setupPath + '.sha256') -Force }
$started = Get-Date
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $isccPath $iss *> $log
$code = $LASTEXITCODE
$ErrorActionPreference = $prevEap
Write-Host ("        ISCC 退出码：$code，耗时 " + [int]((Get-Date) - $started).TotalSeconds + ' 秒') -ForegroundColor DarkGray
if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 16 | ForEach-Object { Write-Host ("        | " + $_) -ForegroundColor DarkGray } }
if ($code -ne 0) {
    throw "Inno Setup 编译失败（退出码 $code）。完整日志：$log"
}
if (-not (Test-Path -LiteralPath $setupPath)) {
    # 部分版本的 OutputDir 相对路径解析不同；兜底查找 release 或 packaging 下的产物
    $alt = Get-ChildItem -Path $root -Recurse -Filter $setupName -File -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($alt) { Copy-Item -LiteralPath $alt.FullName -Destination $setupPath -Force }
}
if (-not (Test-Path -LiteralPath $setupPath)) { throw "ISCC 未生成安装包：$setupPath" }
$sizeMb = [math]::Round((Get-Item -LiteralPath $setupPath).Length / 1MB, 2)
Write-Ok ("安装包已生成：" + $setupPath + "（" + $sizeMb + " MB）")

# ---------------------------------------------------------------- v5.1 TakyTokoya 发行签名（写 SHA 之前）
Write-Step 'TakyTokoya 发行签名（Authenticode：Setup）'
& (Join-Path $PSScriptRoot 'sign_release.ps1') -Files @($setupPath) -CreateIfMissing
if ($LASTEXITCODE -ne 0) { throw "TakyTokoya 发行签名失败（Setup，退出码 $LASTEXITCODE）" }
Write-Ok 'Setup Authenticode 已签名（TakyTokoya Release Signing；自签名限制见 docs\RELEASE_SIGNATURE.md）'

# ---------------------------------------------------------------- SHA256
$hash = Write-Sha256File -Path $setupPath
Write-Ok ("SHA256：" + $hash)

Write-TradingFlowBanner "安装包编译完成（v$version · PySide6 原生桌面版）"
Write-Host ("  安装包 : " + $setupPath + "  (" + $sizeMb + " MB)") -ForegroundColor White
Write-Host ("  SHA256 : " + $hash) -ForegroundColor White
Write-Host ("  校验   : " + $setupPath + '.sha256') -ForegroundColor White
Write-Host ''
Write-Host '说明：安装包为每用户安装（无需管理员）；默认安装到 %LOCALAPPDATA%\Programs\TradingFlow；' -ForegroundColor Yellow
Write-Host '      内置 PySide6/Qt 运行库（_internal\PySide6），默认启动原生桌面窗口（无浏览器/Web 依赖）；' -ForegroundColor Yellow
Write-Host '      用户数据写到 %LOCALAPPDATA%\TradingFlow，卸载不会删除用户数据。' -ForegroundColor Yellow
Write-Host '可选：运行 scripts\test_installer.ps1 做静默安装→启动冒烟→卸载验证。' -ForegroundColor Yellow
