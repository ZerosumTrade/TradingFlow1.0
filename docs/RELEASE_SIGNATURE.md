# TakyTokoya 发行签名与 Windows 提示说明（TradingFlow v5.1）

> 适用版本：**v5.1 签名重打包**（产物文件名仍为 `1.0.0`，发布迭代名为 `v5.1`）。
> 发布者/发行签名：**TakyTokoya**。  
> 本说明同样位于发行包 `docs/RELEASE_SIGNATURE.md`；签名清单在 `release/TakyTokoya-RELEASE-SIGNATURE.json` / `.txt`。

## 1. 这次往发行包里加了什么

v5.1 的最终打包阶段加入 **TakyTokoya 发行签名** 与品牌标注：

| 项目 | 内容 |
|---|---|
| 发行证书 | `CN=TakyTokoya Release Signing, O=TakyTokoya, OU=TradingFlow Release, C=CN`（自签名代码签名证书，RSA 3072 / SHA256 / 3 年） |
| 证书有效期 | 2026-12-26 ~ 2029-12-26（Asia/Shanghai） |
| 证书 Thumbprint | `5DEAEC89CD19A1B2602E6E09AF738A940A622AE2` |
| 证书 SHA256 指纹 | `771c5b55f4b7f68c3e6a0ab0c58b51ea8c35e2672dac24d0b0c10263661fd951` |
| 公钥文件 | `docs/TakyTokoya-Release-Signing.cer`（同时放一份在 `release/`） |
| Authenticode | `TradingFlow-portable/TradingFlow.exe` 与 `TradingFlow-Setup-1.0.0-win64.exe` 均用该证书签名（SHA256 + DigiCert 时间戳） |
| 版本资源品牌 | exe：`CompanyName=TakyTokoya`、`LegalTrademarks=TradingFlow by TakyTokoya`、`Comments=…发行/签名：TakyTokoya`；安装器：`AppPublisher/VersionInfoCompany=TakyTokoya` |
| 发行签名清单 | `release/TakyTokoya-RELEASE-SIGNATURE.json`：RSA-PKCS1v1.5-SHA256 签名覆盖 4 个产物 + `RELEASE_NOTES` + `SHA256SUMS.txt` + Authenticode 签名者信息；`.txt` 为人类可读摘要 |
| 构建脚本 | `scripts/sign_release.ps1`（PE Authenticode）、`scripts/finalize_release_signature.ps1`（清单 RSA 签名）、`scripts/verify_release_signature.ps1`（验签）、`scripts/install_release_certificate.ps1`（可选的本机信任） |
| 签名位置 | 便携 exe 在 PyInstaller 之后、组装/zip 之前签名（便携目录、安装源、便携 zip 内一致）；Setup 在编译后、写 SHA256 之前签名；随后统一生成 `SHA256SUMS.txt` → 再生成并校验签名清单 |

私钥 **不在** `release/`、`docs/`、便携 zip、源码包内；本机私钥在 `Cert:\CurrentUser\My`，用于重建的 PFX 备份只在 `.tools/native/signing/`（不参与打包）。

> **所有旧哈希/字节作废**：签名会改变 PE 文件字节；请以本次 `release/SHA256SUMS.txt` 与 `release/TakyTokoya-RELEASE-SIGNATURE.json` 为准。

## 2. 如何验证

### 2.1 核对文件哈希（最基础）

```powershell
Get-FileHash -Algorithm SHA256 .\TradingFlow-1.0.0-win64-portable.zip
Get-FileHash -Algorithm SHA256 .\TradingFlow-Setup-1.0.0-win64.exe
Get-FileHash -Algorithm SHA256 .\TradingFlow-portable\TradingFlow.exe
Get-FileHash -Algorithm SHA256 .\TradingFlow-1.0.0-source.zip
Get-Content .\SHA256SUMS.txt
```

与 `SHA256SUMS.txt`、`TakyTokoya-RELEASE-SIGNATURE.json` 的 `artifacts[].sha256` 对照。

### 2.2 核对 Authenticode（TakyTokoya 签名者）

```powershell
Get-AuthenticodeSignature .\TradingFlow-portable\TradingFlow.exe |
  Format-List Status, StatusMessage, SignerCertificate, TimeStamperCertificate

Get-AuthenticodeSignature .\TradingFlow-Setup-1.0.0-win64.exe |
  Format-List Status, StatusMessage, SignerCertificate, TimeStamperCertificate
```

应看到：

- `SignerCertificate.Subject = CN=TakyTokoya Release Signing, O=TakyTokoya, OU=TradingFlow Release, C=CN`
- `SignerCertificate.Thumbprint = 5DEAEC89CD19A1B2602E6E09AF738A940A622AE2`
- `TimeStamperCertificate.Subject` 为 DigiCert 时间戳响应者（RFC3161 时间戳）
- **`Status` 在未安装本证书的机器上会是 `UnknownError` / `NotTrusted`**（原因：自签名根不在系统受信任根中）——这**不等于**文件没签名；请核对签名者指纹与清单/公钥。安装本证书到信任后才会显示 `Valid`。

### 2.3 核对发行签名清单（RSA-SHA256）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify_release_signature.ps1
```

脚本会用 `docs/TakyTokoya-Release-Signing.cer` 验证 `signed_payload` 的 RSA-SHA256 签名、校验 6 个条目的 SHA256/字节数、核对 PE 的 Authenticode 签名者 = 证书、核对证书 SHA256 指纹。退出码 0 = 全部通过。它**不要求**证书链受公开 CA 信任（这是自签名清单，不是 CA 信任链验证）。

### 2.4 打包内校验

`scripts/build_all.ps1` 在生成 `SHA256SUMS.txt` 后自动调用 `finalize_release_signature.ps1` 与 `verify_release_signature.ps1`；签名失败会使构建失败。`scripts/verify_dist.py` 仍负责文件/文档/密钥扫描/图数等。

## 3. Windows “安全性提示”的真实边界（重要，请先读）

**自签名不能消除其他机器上的 SmartScreen/UAC 提示。** 这是 Windows 的信任与信誉机制，不是打包格式问题：

- **SmartScreen（“Windows 已保护你的电脑 / 未知发布者”）**：取决于文件是否带 Mark-of-the-Web（从网络下载）、发布者证书是否受信任、以及该证书/文件的 SmartScreen 信誉。自签名证书在别的机器上不被信任，因此**仍可能提示**；即使安装了证书，新证书也可能需要信誉积累。
- **UAC（用户账户控制）**：本安装器为 **per-user 安装（`PrivilegesRequired=lowest`）**，正常不需要管理员；如果以管理员方式运行/安装，UAC 会显示发布者。自签名证书只有在本机受信任后才会显示 `TakyTokoya`，否则显示“未知发布者”。
- **Windows Defender 误报**：与签名不是同一件事；如遇误报应按误报流程提交样本，而不是关闭防护。
- 我们**没有**、也不会通过修改系统安全设置、伪造时间戳、伪签名或绕过信任链来“消掉”提示。

### 3.1 如果你想在当前这台机器上减少提示（可选，需你自行决定）

先核对 SHA256 / 签名清单，确认文件确实来自本次发布。然后（**仅建议在你拥有的机器上、了解风险后**）可把公钥证书导入当前用户的“受信任的发布者/根”：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_release_certificate.ps1
# 仅当前用户生效；可加 -Uninstall 撤销；脚本会显示证书指纹并要求确认
```

- 这会把你自己的自签名证书加入 `Cert:\CurrentUser\Root` 与 `TrustedPublisher`，使本机 `Get-AuthenticodeSignature` 变 `Valid`，UAC 可显示 `TakyTokoya`。它**不等于**公开 CA；不影响其他机器/其他用户；对从网络下载的 SmartScreen 信誉提示也不保证消失。
- 更简单的离线方案：**使用绿色便携版 zip**。解压后，如果文件来自网络下载，先校验哈希，再右键文件 → 属性 → 勾选“解除锁定”（或 `Unblock-File`），或从开始菜单/本地磁盘运行；很多“安全性提示”来自下载来源的 MOTW，而不是程序本身。
- 不要在未校验来源的情况下关闭 Defender/SmartScreen，也不要把自签名证书随意装进全机受信任根。

### 3.2 如果你要“所有用户/所有机器都不弹提示”

需要**受公开信任的 CA 代码签名证书**（OV 或 EV；推荐 EV + 时间戳 + 信誉积累），流程：

1. 向受信任 CA 申请代码签名证书（组织/个人验证；OV/EV 能显示组织发布者；EV 通常更快建立 SmartScreen 信誉，但不保证立即无提示）；
2. 用 `scripts\sign_release.ps1 -PfxPath <证书.pfx> -PfxPassword <…>` 或把 PFX 放进 CI 机密（不要提交到仓库）替换自签名证书，重新执行 `scripts\build_all.ps1`；
3. 清单的 `certificate` 会自动变为 CA 证书信息；`verify_release_signature.ps1` 仍可校验；
4. 通过 Microsoft 的 SmartScreen 信誉/误报渠道提交产物，并持续使用同一证书签名（信誉随下载量和时间积累）；
5. 或通过 Microsoft Store / 受管企业分发渠道，由渠道承担信任。

> 没有 CA 证书时，**没有任何合规方式能保证所有陌生机器默认不弹提示**。本发布提供的是：可验证的 TakyTokoya 自签名 + 可验证哈希 + 透明说明；不夸大为“已消除 Windows 提示”。

## 4. 以后重建 / 换证书

```powershell
# 本机已有证书时：直接构建（build_portable / build_installer 自动调用 sign_release.ps1）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_all.ps1

# 新机器：先导入 PFX（备份在 .tools/native/signing/，不进包；或使用 CI 机密）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\sign_release.ps1 `
  -Files release\TradingFlow-portable\TradingFlow.exe -PfxPath D:\secure\TakyTokoya-Release-Signing.pfx

# 仅补签名/重生成清单（不重建）：
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\sign_release.ps1 -Files release\TradingFlow-portable\TradingFlow.exe
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\finalize_release_signature.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify_release_signature.ps1
```

证书到期（2029-12-26）后需换证重签；证书公私钥丢失后旧签名仍可验证到到期，但不能续签；请妥善备份 PFX（不公开密码）。

## 5. 签名到底证明了什么 / 不证明什么

**能证明**：
- 文件中的 Authenticode 签名者 CN 为 `TakyTokoya Release Signing`，证书指纹与公钥一致；
- 发布清单里的文件哈希、notes、`SHA256SUMS.txt` 自签署后未被篡改（RSA-SHA256）；
- PE 文件若被改动，Authenticode 校验会失败。

**不能证明**：
- “TakyTokoya”是经法律核验的法人/商标，或受公开 CA 信任的身份；
- 软件没有漏洞、收益承诺或投资建议（仍见 `RISK_DISCLOSURE.md`）；
- 其他机器的 Windows 不再提示（见 §3）。

如对签名/信任有疑问，请以 `release/TakyTokoya-RELEASE-SIGNATURE.json`、`SHA256SUMS.txt` 与本说明为准；不要在未核对哈希/签名者的情况下运行来源不明的副本。
