; ============================================================================
; TradingFlow — Inno Setup 6 安装脚本
; 编译：scripts\build_installer.ps1（自动定位 ISCC.exe）或：
;   ISCC.exe packaging\TradingFlow.iss
;
; 约定：
;   * 源码目录 release\TradingFlow-installer-src 由 scripts\build_portable.ps1 组装
;     （不含 .portable，数据目录为 %LOCALAPPDATA%\TradingFlow）。产品为 PySide6 原生桌面
;     程序（默认启动原生 Qt 窗口；--no-open/--api 仅为无界面自动化 API）；旧 Web 页面/
;     浏览器启动已移除。_internal\PySide6 下的 Qt 运行库与 qwindows 平台插件随安装源
;     自动打入（[Files] 通配递归），无需在 [Files] 单独逐项列出。
;   * 安装包为 per-user 安装（PrivilegesRequired=lowest），无需管理员权限；
;     默认路径 {autopf}\TradingFlow，在非管理员模式下映射到
;     %LOCALAPPDATA%\Programs\TradingFlow，用户可在向导中修改。
;   * 卸载只移除安装目录与快捷方式，保留 %LOCALAPPDATA%\TradingFlow 下的用户数据。
;   * 不包含任何真实密钥/用户数据；安装源目录由 verify_dist.py 预先校验。
; ============================================================================

#define MyAppName "TradingFlow"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "TakyTokoya"
#define MyAppExeName "TradingFlow.exe"
#define MyAppTagline "TradingFlow 交易终端"
#define MySourceDir "..\release\TradingFlow-installer-src"
#define MyOutputDir "..\release"
#define MyIcon "..\assets\tradingflow.ico"

[Setup]
; AppId 唯一标识本应用（升级/卸载据此识别）；请勿随意更改。
AppId={{B3D1D8B7-1D1E-4C5B-9D4E-7A2A1F6C9B10}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion} · {#MyAppTagline}
AppPublisher={#MyAppPublisher}
AppComments=因子驱动的本地量化研究与受控交易终端（PySide6 原生桌面）。仅供研究与演示，不构成投资建议；实盘交易风险自担。
AppCopyright=Copyright (c) 2026 TakyTokoya. TradingFlow. For research and education only.
VersionInfoVersion=1.0.0.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} - {#MyAppTagline} 安装程序
VersionInfoCopyright=Copyright (c) 2026 TakyTokoya. TradingFlow. For research and education only.
VersionInfoOriginalFileName=TradingFlow-Setup-1.0.0-win64.exe
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoProductTextVersion={#MyAppVersion}
VersionInfoTextVersion={#MyAppVersion}

; ---- 安装模式与路径：每用户安装、非管理员可用、允许自定义路径 ----
DefaultDirName={autopf}\TradingFlow
DefaultGroupName={#MyAppName}
DisableDirPage=no
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
AllowNoIcons=yes
UsePreviousAppDir=yes
UsePreviousGroup=yes
UsePreviousTasks=yes

; ---- 外观与语言 ----
SetupIconFile={#MyIcon}
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
WizardStyle=modern
ShowLanguageDialog=no
LicenseFile=LICENSE.txt

; ---- 输出 ----
OutputDir={#MyOutputDir}
OutputBaseFilename=TradingFlow-Setup-1.0.0-win64
Compression=lzma2/max
SolidCompression=yes
SetupLogging=yes
CloseApplications=yes
RestartApplications=no
ChangesAssociations=no

; ---- 平台：Windows 10/11 x64 ----
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

[Languages]
Name: "chinesesimplified"; MessagesFile: "languages\ChineseSimplified.isl"

[Tasks]
; 桌面快捷方式：默认勾选（checkedonce = 首次默认选中，之后记住用户选择）
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce

[Files]
; 安装源目录由 build_portable.ps1 组装并校验：exe + _internal（含 PySide6/Qt 运行库、
; qwindows 平台插件、config/docs/examples/assets）+ docs + config_template + examples
; + logs + 顶层文档；不含 .portable / secrets.local.json / 用户数据 / 旧 Web 资源。
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: ".portable,secrets.local.json,*.local.json,*.jsonl,*.log"

[Dirs]
; 安装目录下的 logs 占位目录（实际运行日志在 %LOCALAPPDATA%\TradingFlow\logs）
Name: "{app}\logs"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "{#MyAppName} · {#MyAppTagline}"
Name: "{group}\使用说明"; Filename: "{app}\使用说明.txt"
Name: "{group}\风险提示"; Filename: "{app}\RISK_DISCLOSURE.md"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Comment: "{#MyAppName} · {#MyAppTagline}"; Tasks: desktopicon

[Run]
; 安装完成后可勾选立即启动（静默安装不启动）
Filename: "{app}\{#MyAppExeName}"; Description: "启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 只清理安装目录下的 logs 占位；%LOCALAPPDATA%\TradingFlow 用户数据保留
Type: filesandordirs; Name: "{app}\logs"
