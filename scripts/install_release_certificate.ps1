#requires -Version 5.1
<#
.SYNOPSIS
    （可选、需用户确认）将 TakyTokoya 发行签名证书导入“当前用户”的受信任存储，使本机认可 TakyTokoya 签名。

.DESCRIPTION
    重要：这是自签名证书，只影响当前 Windows 用户；不会让其他机器/其他用户信任它，
    也不保证消除从网络下载文件的 SmartScreen 信誉提示。请先按 docs\RELEASE_SIGNATURE.md
    核对文件 SHA256/签名清单，确认文件确来自本次发布后再决定是否运行。
    会导入到：
      Cert:\CurrentUser\Root                （使本机 Authenticode 链验证通过）
      Cert:\CurrentUser\TrustedPublisher    （受信任的发布者）
    可用 -Uninstall 移除（按本证书 Thumbprint 精确删除，仅当前用户）。
    本脚本不会修改机器级（LocalMachine）存储，也不会关闭 Defender/SmartScreen。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_release_certificate.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_release_certificate.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [switch]$Uninstall,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$cerPath = Join-Path $root 'docs\TakyTokoya-Release-Signing.cer'
if (-not (Test-Path -LiteralPath $cerPath)) {
    throw "找不到发布证书：$cerPath（请使用完整发行目录/源码包中的 docs\TakyTokoya-Release-Signing.cer）"
}
$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($cerPath)
$sha256 = [System.Security.Cryptography.SHA256]::Create()
$fp = ($sha256.ComputeHash($cert.RawData) | ForEach-Object { $_.ToString('x2') }) -join ''
Write-Host ''
Write-Host 'TakyTokoya 发行签名证书（自签名；仅当前用户信任，可选操作）' -ForegroundColor Yellow
Write-Host ("  Subject    : " + $cert.Subject)
Write-Host ("  Thumbprint : " + $cert.Thumbprint)
Write-Host ("  SHA256 FP  : " + $fp)
Write-Host ("  有效期     : " + $cert.NotBefore.ToString('yyyy-MM-dd') + ' ~ ' + $cert.NotAfter.ToString('yyyy-MM-dd'))
Write-Host ''

if ($Uninstall) {
    $removed = 0
    foreach ($store in @('Root', 'TrustedPublisher')) {
        $path = "Cert:\CurrentUser\$store"
        $hits = @(Get-ChildItem -LiteralPath $path -ErrorAction SilentlyContinue | Where-Object { $_.Thumbprint -eq $cert.Thumbprint })
        foreach ($h in $hits) {
            Remove-Item -LiteralPath $h.PSPath -Force
            $removed++
            Write-Host ("  已从 CurrentUser\$store 移除：" + $h.Subject) -ForegroundColor Green
        }
    }
    Write-Host ("  完成：共移除 $removed 项（仅当前用户）。") -ForegroundColor Green
    exit 0
}

Write-Host '警告（请先阅读 docs\RELEASE_SIGNATURE.md）：' -ForegroundColor Yellow
Write-Host '  1) 这是自签名证书，不是公开 CA；只对当前 Windows 用户生效，其他机器不受影响。'
Write-Host '  2) 自签名不能保证消除所有 SmartScreen/UAC 提示（下载来源的手机/Internet 区域标记与信誉机制仍然存在）。'
Write-Host '  3) 请先核对发行文件 SHA256 与 TakyTokoya-RELEASE-SIGNATURE 清单，确认文件来自本次发布。'
Write-Host '  4) 不要把它当作“任何程序都安全”的保证；不需要时可用 -Uninstall 撤销。'
Write-Host ''
if (-not $Force) {
    $ans = Read-Host '仅在你自己拥有的机器上、了解上述限制后，输入 YES 继续（其他任意输入取消）'
    if ($ans -ne 'YES') { Write-Host '已取消，未修改任何信任设置。' -ForegroundColor Yellow; exit 0 }
}
foreach ($store in @('Root', 'TrustedPublisher')) {
    $path = "Cert:\CurrentUser\$store"
    $existing = @(Get-ChildItem -LiteralPath $path -ErrorAction SilentlyContinue | Where-Object { $_.Thumbprint -eq $cert.Thumbprint })
    if ($existing.Count -gt 0) {
        Write-Host ("  CurrentUser\$store 已存在该证书（Thumbprint 一致），跳过导入。") -ForegroundColor DarkGray
    } else {
        Import-Certificate -FilePath $cerPath -CertStoreLocation $path | Out-Null
        Write-Host ("  已导入 CurrentUser\$store" ) -ForegroundColor Green
    }
}
Write-Host ''
Write-Host '完成（仅当前用户）。验证：' -ForegroundColor Green
Write-Host '  Get-AuthenticodeSignature .\TradingFlow-portable\TradingFlow.exe | Format-List Status,SignerCertificate'
Write-Host '撤销：powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_release_certificate.ps1 -Uninstall'
Write-Host '注意：SmartScreen 对下载文件的信誉提示仍可能单独出现；如需所有用户免提示，请使用公开 CA 代码签名证书（见 docs\RELEASE_SIGNATURE.md §3.2）。'
exit 0
