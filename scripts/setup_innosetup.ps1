#requires -Version 5.1
<#
.SYNOPSIS
    尝试将官方 Inno Setup 6 安装器以“便携模式”安装到 .tools\InnoSetup（无需管理员）。

.DESCRIPTION
    Inno Setup 自身的安装器支持 /PORTABLE=1 /CURRENTUSER /DIR=<目录>，不会写卸载项或
    开始菜单，也不需要管理员权限。本脚本只负责调用与检查，不会下载安装器。

    已知问题：若 .tools\innosetup-6.7.4.exe 下载不完整（约 7.85MB，而官方约 10.6MB），
    安装会挂起/解包失败。脚本会先检查文件大小（低于 9.5MB 直接拒绝）。

    本脚本不是构建必需步骤：只要 ISCC.exe 在 .tools\InnoSetup\、PATH、标准安装目录
    或通过 ISCC_PATH / -Iscc 提供，build_installer.ps1 即可工作。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\setup_innosetup.ps1
    powershell -ExecutionPolicy Bypass -File scripts\setup_innosetup.ps1 -InstallerPath .tools\innosetup-6.7.4.exe -TimeoutSec 240
#>
[CmdletBinding()]
param(
    [string]$InstallerPath = '',
    [string]$TargetDir = '',
    [int]$TimeoutSec = 180
)

. (Join-Path $PSScriptRoot '_common.ps1')

$root = Get-TradingFlowRoot
if (-not $InstallerPath) { $InstallerPath = Join-Path $root '.tools\innosetup-6.7.4.exe' }
if (-not $TargetDir) { $TargetDir = Join-Path $root '.tools\InnoSetup' }
$log = Join-Path $root '.tools\inno-install.log'

Write-TradingFlowBanner 'Inno Setup 便携安装助手'
$existing = Test-TradingFlowIscc -Root $root
if ($existing) {
    Write-Ok ("已找到可用的 ISCC.exe：" + $existing)
    Write-Host '无需再次安装。可直接运行 scripts\build_installer.ps1。' -ForegroundColor Yellow
    exit 0
}

if (-not (Test-Path -LiteralPath $InstallerPath)) {
    throw "未找到 Inno Setup 安装器：$InstallerPath。请从 https://jrsoftware.org/isdl.php 下载官方 6.x 安装包。"
}
$len = (Get-Item -LiteralPath $InstallerPath).Length
Write-Host ("  安装器 : " + $InstallerPath) -ForegroundColor DarkGray
Write-Host ("  大小   : " + [math]::Round($len / 1MB, 2) + " MB") -ForegroundColor DarkGray
if ($len -lt 9500000) {
    throw ("安装器只有 " + [math]::Round($len / 1MB, 2) + " MB，可能下载不完整（官方 6.7.4 约 10.6 MB）。请重新下载完整文件并核对大小/SHA256 后再运行。")
}

New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
$arguments = @(
    '/PORTABLE=1', '/CURRENTUSER', '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-',
    "/DIR=$TargetDir", "/LOG=$log"
)
Write-Step ("运行便携安装（最多等待 $TimeoutSec 秒）：/PORTABLE=1 /CURRENTUSER /VERYSILENT /DIR=$TargetDir")
$p = Start-Process -FilePath $InstallerPath -ArgumentList $arguments -PassThru
if (-not $p.WaitForExit($TimeoutSec * 1000)) {
    Write-TradingFlowErr "安装器在 $TimeoutSec 秒内未退出，判定为挂起。尝试结束进程树…"
    try { & taskkill.exe /PID $p.Id /T /F | Out-Null } catch { }
    if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 20 | ForEach-Object { Write-Host ("        | " + $_) -ForegroundColor DarkGray } }
    throw '便携安装挂起。可改用官方安装器正常交互安装，或解包官方安装器（innounp 等）后把 ISCC.exe 放到 .tools\InnoSetup\。'
}
Write-Host ("  安装器退出码：" + $p.ExitCode) -ForegroundColor DarkGray
$iscc = Test-TradingFlowIscc -Root $root
if (-not $iscc) {
    # 某些解包/便携布局会在子目录中
    $found = Get-ChildItem -LiteralPath $TargetDir -Recurse -Filter 'ISCC.exe' -File -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { $iscc = $found.FullName }
}
if (-not $iscc) {
    if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 20 | ForEach-Object { Write-Host ("        | " + $_) -ForegroundColor DarkGray } }
    throw "安装器已退出但未找到 ISCC.exe；请查看日志：$log"
}
Write-Ok ("ISCC.exe 已就绪：" + $iscc)
Write-Host '下一步：运行 scripts\build_installer.ps1 编译安装包。' -ForegroundColor Yellow
