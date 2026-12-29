#requires -Version 5.1
<#
.SYNOPSIS
    TakyTokoya 发行签名清单：对最终 4 个发布产物 + notes + SHA256SUMS 生成 RSA-SHA256 签名清单。

.DESCRIPTION
    由 build_all.ps1 在 SHA256SUMS.txt 生成之后调用（也可单独运行）。
    输出：
      release\TakyTokoya-RELEASE-SIGNATURE.json  机器可验签（RSA-PKCS1v1.5-SHA256 + 证书指纹）
      release\TakyTokoya-RELEASE-SIGNATURE.txt   人类可读摘要（发布者 TakyTokoya / 文件哈希 / Authenticode 状态）
      release\TakyTokoya-Release-Signing.cer     发布证书公钥（验证用）
      release\RELEASE_SIGNATURE.md               签名与信任说明（同 docs\RELEASE_SIGNATURE.md）

    说明：清单签名是自签名证书的 RSA 签名，可证明文件自签署后未被改动、发布者为
    TakyTokoya Release Signing；不等于受公开 CA 信任。见 docs\RELEASE_SIGNATURE.md。
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '_common.ps1')
$root = Get-TradingFlowRoot
$version = Get-TradingFlowVersion $root
$releaseDir = Join-Path $root 'release'
$docsDir = Join-Path $root 'docs'
$subject = 'CN=TakyTokoya Release Signing, O=TakyTokoya, OU=TradingFlow Release, C=CN'

$cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert -ErrorAction SilentlyContinue |
    Where-Object { $_.Subject -eq $subject -and $_.HasPrivateKey } |
    Sort-Object NotAfter -Descending | Select-Object -First 1
if (-not $cert) { throw '未找到 TakyTokoya Release Signing 私钥证书；请先执行 scripts\sign_release.ps1 -CreateIfMissing。' }

$artifacts = [ordered]@{
    'portable_zip' = (Join-Path $releaseDir "TradingFlow-$version-win64-portable.zip")
    'setup_exe'    = (Join-Path $releaseDir "TradingFlow-Setup-$version-win64.exe")
    'portable_exe' = (Join-Path $releaseDir 'TradingFlow-portable\TradingFlow.exe')
    'source_zip'   = (Join-Path $releaseDir "TradingFlow-$version-source.zip")
    'release_notes' = (Join-Path $releaseDir "RELEASE_NOTES-$version.md")
    'sha256sums'   = (Join-Path $releaseDir 'SHA256SUMS.txt')
}
$items = @()
foreach ($key in $artifacts.Keys) {
    $p = $artifacts[$key]
    if (-not (Test-Path -LiteralPath $p)) { throw "签名清单缺少发布文件：$p" }
    $h = Get-Sha256Hex $p
    $bytes = (Get-Item -LiteralPath $p).Length
    $rel = $p.Substring($root.Length).TrimStart('\').Replace('\', '/')
    $items += [ordered]@{ key = $key; file = $rel; bytes = [long]$bytes; sha256 = $h }
}

function Get-AuthInfo {
    param([string]$RelPath)
    $p = Join-Path $root $RelPath
    $s = Get-AuthenticodeSignature -FilePath $p
    $ts = ''
    if ($s.TimeStamperCertificate) { $ts = $s.TimeStamperCertificate.Subject }
    return [ordered]@{
        status = [string]$s.Status
        signer_subject = if ($s.SignerCertificate) { $s.SignerCertificate.Subject } else { '' }
        signer_thumbprint = if ($s.SignerCertificate) { $s.SignerCertificate.Thumbprint } else { '' }
        timestamp_subject = $ts
    }
}
$auth = [ordered]@{
    portable_exe = (Get-AuthInfo 'release\TradingFlow-portable\TradingFlow.exe')
    setup_exe = (Get-AuthInfo "release\TradingFlow-Setup-$version-win64.exe")
}
$sha256obj = [System.Security.Cryptography.SHA256]::Create()
$cerSha256 = ($sha256obj.ComputeHash($cert.Export([System.Security.Cryptography.X509Certificates.X509ContentType]::Cert)) | ForEach-Object { $_.ToString('x2') }) -join ''
$core = [ordered]@{
    schema = 'taky-tokoya/tradingflow-release-signature/v1'
    release = "v$version"
    product = 'TradingFlow'
    signer = 'TakyTokoya'
    certificate = [ordered]@{
        subject = $cert.Subject
        thumbprint = $cert.Thumbprint
        sha256_fingerprint = $cerSha256
        not_before = $cert.NotBefore.ToString('yyyy-MM-ddTHH:mm:ssZ')
        not_after = $cert.NotAfter.ToString('yyyy-MM-ddTHH:mm:ssZ')
        kind = 'self-signed code-signing (RSA 3072 / SHA256)'
    }
    generated_utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    artifacts = $items
    authenticode = $auth
}
$canonical = ($core | ConvertTo-Json -Depth 8 -Compress)
$canonicalBytes = [System.Text.Encoding]::UTF8.GetBytes($canonical)
$rsa = [System.Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($cert)
$sigBytes = $rsa.SignData($canonicalBytes, [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
$manifest = [ordered]@{
    schema = 'taky-tokoya/tradingflow-release-signature/v1'
    release = "v$version"
    product = 'TradingFlow'
    signer = 'TakyTokoya'
    generated_utc = $core.generated_utc
    signature_algorithm = 'RSA-PKCS1v1.5-SHA256 (self-signed TakyTokoya Release Signing certificate)'
    certificate = $core.certificate
    artifacts = $items
    authenticode = $auth
    signed_payload_b64 = [Convert]::ToBase64String($canonicalBytes)
    signature_b64 = [Convert]::ToBase64String($sigBytes)
}
$jsonPath = Join-Path $releaseDir 'TakyTokoya-RELEASE-SIGNATURE.json'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($jsonPath, ($manifest | ConvertTo-Json -Depth 10), $utf8)

# 人类可读摘要
$lines = New-Object System.Collections.Generic.List[string]
$lines.Add('TradingFlow 发行签名清单（TakyTokoya Release Signing）')
$lines.Add('============================================================')
$lines.Add("发布：v$version  ·  产品：TradingFlow  ·  发布者/签名：TakyTokoya")
$lines.Add("生成时间（UTC）：$($core.generated_utc)")
$lines.Add("签名算法：RSA-PKCS1v1.5-SHA256（自签名代码签名证书；见下方证书与限制）")
$lines.Add('')
$lines.Add('一、发布文件 SHA256')
foreach ($it in $items) { $lines.Add(("  {0,-14} {1}  {2}  ({3:N0} B)" -f $it.key, $it.sha256, $it.file, $it.bytes)) }
$lines.Add('')
$lines.Add('二、PE 文件 Authenticode（TakyTokoya Release Signing）')
foreach ($k in @('portable_exe', 'setup_exe')) {
    $a = $auth[$k]
    $lines.Add("  $k : $($a.status) | $($a.signer_subject) | thumb=$($a.signer_thumbprint)")
    $lines.Add("     时间戳：$($a.timestamp_subject)")
}
$lines.Add('')
$lines.Add('三、签名证书（公钥随 docs/ 与 release/ 提供：TakyTokoya-Release-Signing.cer）')
$lines.Add("  Subject：$($cert.Subject)")
$lines.Add("  Thumbprint：$($cert.Thumbprint)")
$lines.Add("  SHA256 指纹：$cerSha256")
$lines.Add("  有效期：$($cert.NotBefore.ToString('yyyy-MM-dd')) ~ $($cert.NotAfter.ToString('yyyy-MM-dd'))")
$lines.Add('')
$lines.Add('四、如何验证')
$lines.Add('  Get-AuthenticodeSignature release\\TradingFlow-portable\\TradingFlow.exe')
$lines.Add('  Get-AuthenticodeSignature release\\TradingFlow-Setup-1.0.0-win64.exe')
$lines.Add('  pwsh -File scripts\\verify_release_signature.ps1   # 校验清单 RSA 签名 + 全部文件哈希')
$lines.Add('  Get-FileHash -Algorithm SHA256 <文件>            # 对照 SHA256SUMS.txt / 本清单')
$lines.Add('')
$lines.Add('五、信任与 Windows 提示的真实边界（务必阅读）')
$lines.Add('  1) 上述 Authenticode 为 TakyTokoya Release Signing 自签名，不是公开受信任 CA 签名；')
$lines.Add('     在未安装本证书的机器上 Get-AuthenticodeSignature 会显示 UnknownError/NotTrusted，')
$lines.Add('     Windows SmartScreen/UAC 仍可能提示“未知发布者/Windows 已保护你的电脑”。')
$lines.Add('  2) 本签名可证明：文件内容/哈希自签署后未被改动、签名者为 TakyTokoya（用公钥验证）。')
$lines.Add('  3) 若要在自己拥有的机器上减少提示：可先校验 SHA256，再按 docs\\RELEASE_SIGNATURE.md 的说明')
$lines.Add('     选择运行 scripts\\install_release_certificate.ps1（仅当前用户信任；需要管理员确认）或使用便携 zip。')
$lines.Add('  4) 要让所有用户机器默认不弹提示：必须购买并使用受公开信任的 CA 代码签名证书（OV/EV；')
$lines.Add('     建议配合时间戳与 SmartScreen 信誉积累），或通过 Microsoft Store/受管分发渠道。')
$lines.Add('     自签名、伪签名或修改系统安全设置都不能合规地消除所有机器上的提示。')
$lines.Add('')
$lines.Add('六、备注')
$lines.Add('  · 私钥不在 release/docs/源码包内；本机私钥在 CurrentUser\\My，PFX 备份仅在 .tools/native/signing（不进包）。')
$lines.Add('  · 清单文件本身不列入 SHA256SUMS.txt；它通过 RSA 签名覆盖核心内容（artifacts/authenticode/证书指纹）。')
$lines.Add('  · 证书到期后需重新签名；时间戳（若存在）可帮助验证签名时点。')
$txtPath = Join-Path $releaseDir 'TakyTokoya-RELEASE-SIGNATURE.txt'
[System.IO.File]::WriteAllLines($txtPath, $lines, $utf8)
Copy-Item -LiteralPath (Join-Path $docsDir 'RELEASE_SIGNATURE.md') -Destination (Join-Path $releaseDir 'RELEASE_SIGNATURE.md') -Force -ErrorAction SilentlyContinue
Copy-Item -LiteralPath (Join-Path $docsDir 'TakyTokoya-Release-Signing.cer') -Destination (Join-Path $releaseDir 'TakyTokoya-Release-Signing.cer') -Force -ErrorAction SilentlyContinue
Write-Host ("        TakyTokoya 发行签名清单：" + $jsonPath) -ForegroundColor Green
Write-Host ("        RSA-SHA256：$([Convert]::ToBase64String($sigBytes).Substring(0,24))…  ·  证书指纹 $($cert.Thumbprint)") -ForegroundColor DarkGray
exit 0
