#requires -Version 5.1
<#
.SYNOPSIS
    校验 TakyTokoya 发行签名清单（RSA-SHA256）与发布文件哈希。

.DESCRIPTION
    读取 release\TakyTokoya-RELEASE-SIGNATURE.json：
      1) 用 docs\TakyTokoya-Release-Signing.cer 验证 signed_payload 的 RSA-SHA256 签名；
      2) 校验 signed_payload 里列出的每个发布文件 SHA256/字节数（含 SHA256SUMS / notes / 4 产物）；
      3) 校验 PE 文件 Authenticode 签名者指纹 = 清单证书指纹（自签名链 UnknownError 属预期）；
      4) 校验证书 SHA256 指纹与清单一致。
    注意：自签名清单只能证明内容完整性与“由该私钥签署”；不是 CA 信任链验证。
    退出码：0 全部通过；1 有失败项。
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$releaseDir = Join-Path $root 'release'
$manifestPath = Join-Path $releaseDir 'TakyTokoya-RELEASE-SIGNATURE.json'
$cerPath = Join-Path $root 'docs\TakyTokoya-Release-Signing.cer'
if (-not (Test-Path -LiteralPath $manifestPath)) { Write-Host "[FAIL] 缺少发行签名清单：$manifestPath" -ForegroundColor Red; exit 1 }
if (-not (Test-Path -LiteralPath $cerPath)) { Write-Host "[FAIL] 缺少发布证书：$cerPath" -ForegroundColor Red; exit 1 }
$manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($cerPath)
$errors = New-Object System.Collections.Generic.List[string]
$checks = 0

function Check-True {
    param([bool]$Cond, [string]$Label)
    $script:checks = $script:checks + 1
    if ($Cond) { Write-Host ("  PASS  " + $Label) -ForegroundColor Green }
    else { Write-Host ("  FAIL  " + $Label) -ForegroundColor Red; $script:errors.Add($Label) }
}

$payloadBytes = [Convert]::FromBase64String([string]$manifest.signed_payload_b64)
$payloadText = [System.Text.Encoding]::UTF8.GetString($payloadBytes)
$payload = $payloadText | ConvertFrom-Json
$sigBytes = [Convert]::FromBase64String([string]$manifest.signature_b64)
$rsa = [System.Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPublicKey($cert)
    $sigOk = $rsa.VerifyData($payloadBytes, $sigBytes, [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
Check-True $sigOk "清单 RSA-SHA256 签名验证（signer=TakyTokoya）"
Check-True ($payload.signer -eq 'TakyTokoya' -and $manifest.signer -eq 'TakyTokoya') "清单发布者标注 = TakyTokoya"
Check-True ($payload.certificate.thumbprint -eq $cert.Thumbprint -and $manifest.certificate.thumbprint -eq $cert.Thumbprint) "证书 Thumbprint 一致（$($cert.Thumbprint)）"
$sha256 = [System.Security.Cryptography.SHA256]::Create()
$cerFp = ($sha256.ComputeHash($cert.RawData) | ForEach-Object { $_.ToString('x2') }) -join ''
Check-True ($payload.certificate.sha256_fingerprint -eq $cerFp) "证书 SHA256 指纹一致（$cerFp）"
Check-True ($payload.certificate.subject -eq $cert.Subject -and $cert.Subject -match 'TakyTokoya') "证书 Subject 含 TakyTokoya（$($cert.Subject)）"

foreach ($it in @($payload.artifacts)) {
    $p = Join-Path $root ([string]$it.file)
    if (-not (Test-Path -LiteralPath $p)) { Check-True $false ("文件存在：" + $it.file); continue }
    $actual = (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLower()
    $size = (Get-Item -LiteralPath $p).Length
    Check-True (($actual -eq [string]$it.sha256) -and ($size -eq [long]$it.bytes)) ("哈希/字节：" + $it.file + " (" + $size + " B)")
}
foreach ($k in @('portable_exe', 'setup_exe')) {
    $a = $payload.authenticode.$k
    Check-True ($a -and $a.signer_thumbprint -eq $cert.Thumbprint -and $a.signer_subject -eq $cert.Subject) ("Authenticode 签名者=证书：" + $k + "（状态 " + $a.status + "）")
}

Write-Host ''
if ($errors.Count -gt 0) {
    Write-Host ("发行签名校验失败：" + $errors.Count + " 项失败 / " + $checks + " 项检查") -ForegroundColor Red
    exit 1
}
Write-Host ("发行签名校验通过：" + $checks + " / " + $checks + " 项（RSA-SHA256 清单 + 文件哈希 + Authenticode 签名者 + 证书指纹）") -ForegroundColor Green
Write-Host '说明：证书为 TakyTokoya Release Signing 自签名，不是公开 CA 信任链；Windows 提示边界见 docs\RELEASE_SIGNATURE.md。' -ForegroundColor Yellow
exit 0
