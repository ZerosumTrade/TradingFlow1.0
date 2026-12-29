#requires -Version 5.1
<#
.SYNOPSIS
    TakyTokoya 发行签名：使用本地代码签名证书对 TradingFlow 的 PE 文件做 Authenticode 签名。

.DESCRIPTION
    v5.1 起，打包流水线在「PyInstaller 生成 exe 之后、组装/zip 之前」以及「ISCC 生成
    Setup 之后、写 SHA256 之前」调用本脚本，使：
      - 便携版 / 安装源 / 便携 zip 里的 TradingFlow.exe 带 Authenticode 签名；
      - Setup exe 带 Authenticode 签名；
      - 发布证书公钥导出到 docs\TakyTokoya-Release-Signing.cer 与 release\ 供验证。

    证书：CN=TakyTokoya Release Signing, O=TakyTokoya, OU=TradingFlow Release, C=CN
      - 首次运行可通过 -CreateIfMissing 生成（自签名、RSA 3072、SHA256、3 年）；
      - 也可用 -PfxPath / -PfxPassword 导入已有私钥 PFX（例如 CI 的机密存储）。
      - 私钥永不写入 release/、docs/、源码包；仅保存在当前用户证书存储（以及可选的外部 PFX）。

    重要（不要误解）：自签名只能证明“谁签了这份文件”和“签名后内容未被改动”，
    不能让未经信任的机器把发布者显示为受信任；SmartScreen/UAC 的“未知发布者/
    Windows 已保护你的电脑”提示不会因此自动消失。要在所有用户机器上免提示，
    需要受公开信任的 CA 代码签名证书（OV/EV，最好带时间戳并积累 SmartScreen 信誉），
    或让用户自行验证 SHA256/公钥后将其导入“受信任的发布者/根证书”（见
    docs\RELEASE_SIGNATURE.md 与 scripts\install_release_certificate.ps1，属可选项）。

.EXAMPLE
    pwsh -File scripts\sign_release.ps1 -Files release\TradingFlow-portable\TradingFlow.exe -CreateIfMissing
    pwsh -File scripts\sign_release.ps1 -Files dist\TradingFlow\TradingFlow.exe -PfxPath D:\secure\TakyTokoya.pfx
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string[]]$Files,
    [switch]$CreateIfMissing,
    [string]$TimestampServer = 'http://timestamp.digicert.com',
    [string]$PfxPath = '',
    [string]$PfxPassword = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$subject = 'CN=TakyTokoya Release Signing, O=TakyTokoya, OU=TradingFlow Release, C=CN'
$docsDir = Join-Path $root 'docs'
$releaseDir = Join-Path $root 'release'

function Get-TakySigningCertificate {
    $cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert -ErrorAction SilentlyContinue |
        Where-Object { $_.Subject -eq $subject -and $_.HasPrivateKey } |
        Sort-Object NotAfter -Descending | Select-Object -First 1
    if ($cert) { return $cert }
    if ($PfxPath -and (Test-Path -LiteralPath $PfxPath)) {
        $secure = ConvertTo-SecureString $PfxPassword -AsPlainText -Force
        $imported = Import-PfxCertificate -FilePath $PfxPath -CertStoreLocation Cert:\CurrentUser\My -Password $secure -Exportable
        if ($imported) {
            return (Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert | Where-Object { $_.Subject -eq $subject -and $_.HasPrivateKey } | Sort-Object NotAfter -Descending | Select-Object -First 1)
        }
    }
    if (-not $CreateIfMissing) { return $null }
    Write-Host '        未找到 TakyTokoya 代码签名证书，创建自签名发行证书（RSA 3072 / SHA256 / 3 年）……' -ForegroundColor DarkGray
    $cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $subject `
        -FriendlyName 'TakyTokoya Release Signing (TradingFlow)' `
        -CertStoreLocation Cert:\CurrentUser\My -KeyAlgorithm RSA -KeyLength 3072 `
        -HashAlgorithm SHA256 -KeyExportPolicy Exportable -KeyUsage DigitalSignature `
        -NotAfter (Get-Date).AddYears(3)
    return $cert
}

function Export-TakyPublicCertificate {
    param([System.Security.Cryptography.X509Certificates.X509Certificate2]$Cert)
    New-Item -ItemType Directory -Force -Path $docsDir, $releaseDir | Out-Null
    $docsCer = Join-Path $docsDir 'TakyTokoya-Release-Signing.cer'
    $relCer = Join-Path $releaseDir 'TakyTokoya-Release-Signing.cer'
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ('taky_cer_' + [Guid]::NewGuid().ToString('N') + '.cer')
    Export-Certificate -Cert $Cert -FilePath $tmp -Type CERT -Force | Out-Null
    Copy-Item -LiteralPath $tmp -Destination $docsCer -Force
    Copy-Item -LiteralPath $tmp -Destination $relCer -Force
    Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
}

$cert = Get-TakySigningCertificate
if (-not $cert) {
    throw "未找到 TakyTokoya Release Signing 证书（CN=TakyTokoya Release Signing, O=TakyTokoya）；请使用 -CreateIfMissing 或 -PfxPath/-PfxPassword 导入私钥 PFX。"
}
if (-not $cert.HasPrivateKey) { throw 'TakyTokoya 签名证书没有可用私钥，无法签名。' }
Export-TakyPublicCertificate -Cert $cert
$sha256 = [System.Security.Cryptography.SHA256]::Create()
$fp = ($sha256.ComputeHash($cert.Export([System.Security.Cryptography.X509Certificates.X509ContentType]::Cert)) | ForEach-Object { $_.ToString('x2') }) -join ''
Write-Host ("        TakyTokoya 发行签名证书：$($cert.Subject)") -ForegroundColor DarkGray
Write-Host ("        Thumbprint：$($cert.Thumbprint)  SHA256 指纹：$fp  有效期至 $($cert.NotAfter.ToString('yyyy-MM-dd'))") -ForegroundColor DarkGray

$signedAny = $false
foreach ($f in @($Files)) {
    $path = if ([System.IO.Path]::IsPathRooted($f)) { $f } else { Join-Path $root $f }
    if (-not (Test-Path -LiteralPath $path)) { throw "待签名文件不存在：$path" }
    $sig = $null
    $tsUsed = $false
    if ($TimestampServer) {
        try {
            $sig = Set-AuthenticodeSignature -Certificate $cert -FilePath $path -HashAlgorithm SHA256 -TimestampServer $TimestampServer -ErrorAction Stop
            if ($sig -and $sig.SignerCertificate -and $sig.SignerCertificate.Thumbprint -eq $cert.Thumbprint) { $tsUsed = $true }
        } catch {
            Write-Host ("        时间戳服务不可用（$($_.Exception.Message)），回退为无时间戳签名：$f") -ForegroundColor Yellow
            $sig = $null
        }
    }
    if (-not $sig -or -not $sig.SignerCertificate -or $sig.SignerCertificate.Thumbprint -ne $cert.Thumbprint) {
        $sig = Set-AuthenticodeSignature -Certificate $cert -FilePath $path -HashAlgorithm SHA256 -ErrorAction Stop
    }
    $verify = Get-AuthenticodeSignature -FilePath $path
    if (-not $verify.SignerCertificate -or $verify.SignerCertificate.Thumbprint -ne $cert.Thumbprint) {
        throw "Authenticode 签名校验失败：$path（状态 $($verify.Status)）"
    }
    $signedAny = $true
    Write-Host ("        已签名：" + $f + "  (" + [math]::Round((Get-Item -LiteralPath $path).Length / 1MB, 2) + " MB)") -ForegroundColor Green
    Write-Host ("          Signer：$($verify.SignerCertificate.Subject)") -ForegroundColor DarkGray
    Write-Host ("          Authenticode 状态：$($verify.Status)（自签名根未受信任属预期；可核对签名者指纹 $($cert.Thumbprint)）") -ForegroundColor DarkGray
    Write-Host ("          时间戳：" + $(if ($tsUsed -and $verify.TimeStamperCertificate) { $verify.TimeStamperCertificate.Subject } else { '无（未取到时间戳）' })) -ForegroundColor DarkGray
}
if (-not $signedAny) { throw '没有可签名的文件。' }
exit 0
