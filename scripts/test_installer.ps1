#requires -Version 5.1
<#
.SYNOPSIS
    验证 Inno 安装包：静默安装到临时目录 → 检查文件 → 启动冒烟 → 卸载。

.DESCRIPTION
    仅在临时目录操作，不影响系统中已有安装或真实用户数据：
      * 使用 /VERYSILENT /CURRENTUSER /DIR=<临时目录> /NOICONS /TASKS="" 安装（不创建快捷方式）；
      * 检查 exe、_internal、PySide6/Qt 运行库与 qwindows 平台插件、docs、config_template、
        _internal\config\ui.json、无 .portable、无旧 _internal\web；运行 smoke_test_dist.py
        （含原生窗口启动 + API 冒烟）；
      * 以临时 LOCALAPPDATA 启动安装版（不传 --data-dir）验证默认数据目录 %LOCALAPPDATA%\TradingFlow；
      * 运行 unins000.exe /VERYSILENT 卸载，确认程序已移除但用户数据保留；
      * 结束后清理临时目录（-Keep 保留用于排查）。
      * 本机若因 HKCU/安全策略拒绝静默安装或卸载，脚本会如实报告失败（不伪造通过）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\test_installer.ps1
    pwsh -File scripts\test_installer.ps1 -Keep
#>
[CmdletBinding()]
param(
    [string]$Installer = '',
    [switch]$Keep,
    [int]$WaitSec = 180
)

. (Join-Path $PSScriptRoot '_common.ps1')

$root = Get-TradingFlowRoot
$python = Get-TradingFlowPython $root
$version = Get-TradingFlowVersion $root
if (-not $Installer) {
    $cand = Join-Path $root "release\TradingFlow-Setup-$version-win64.exe"
    if (Test-Path -LiteralPath $cand) { $Installer = $cand }
}
if (-not $Installer -or -not (Test-Path -LiteralPath $Installer)) {
    throw "找不到安装包。请先运行 scripts\build_installer.ps1，或通过 -Installer 指定路径。"
}
$Installer = (Resolve-Path -LiteralPath $Installer).Path
$tag = 'tradingflow_install_test_' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
$testRoot = Join-Path $env:TEMP $tag
$installDir = Join-Path $testRoot 'app'
$fakeLocal = Join-Path $testRoot 'localappdata'
$log = Join-Path $testRoot 'install.log'

Write-TradingFlowBanner "安装包验证 TradingFlow v$version"
Write-Host ("  安装包 : " + $Installer) -ForegroundColor DarkGray
Write-Host ("  临时根 : " + $testRoot) -ForegroundColor DarkGray
New-Item -ItemType Directory -Force -Path $testRoot, $fakeLocal | Out-Null

$failures = New-Object System.Collections.Generic.List[string]
function Check([string]$Name, [bool]$Cond, [string]$Detail = '') {
    if ($Cond) {
        Write-Host ("  [PASS] " + $Name + $(if ($Detail) { ' — ' + $Detail } else { '' })) -ForegroundColor Green
    } else {
        Write-Host ("  [FAIL] " + $Name + $(if ($Detail) { ' — ' + $Detail } else { '' })) -ForegroundColor Red
        $script:failures.Add($Name) | Out-Null
    }
}

$oldLocal = $env:LOCALAPPDATA
$installProc = $null
$appProc = $null
$payloadMode = $false
$code = 1
try {
    # ------------------------------------------------------------ 1. 静默安装
    Write-Step '静默安装到临时目录（per-user，/NOICONS /TASKS="" 不创建快捷方式）'
    $instArgs = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER', "/DIR=$installDir", '/NOICONS', '/TASKS=', "/LOG=$log")
    $started = Get-Date
    $installProc = Start-Process -FilePath $Installer -ArgumentList $instArgs -PassThru
    $null = $installProc.Handle  # 先取 Handle，确保 WaitForExit 后 ExitCode 可用（PS 5.1 已知行为）
    if (-not $installProc.WaitForExit($WaitSec * 1000)) {
        Write-TradingFlowErr "安装程序 $WaitSec 秒内未退出（可能被安全软件/策略拦截）"
        try { & taskkill.exe /PID $installProc.Id /T /F | Out-Null } catch { }
        throw '静默安装超时'
    }
    Write-Host ("        安装退出码：" + $installProc.ExitCode + "，耗时 " + [int]((Get-Date) - $started).TotalSeconds + ' 秒') -ForegroundColor DarkGray
    Check '静默安装退出码为 0' ($installProc.ExitCode -eq 0) ("exit=" + $installProc.ExitCode)
    if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 5 | ForEach-Object { Write-Host ("        | " + $_) -ForegroundColor DarkGray } }
    if ($installProc.ExitCode -ne 0) {
        # 本机 HKCU 被拒时安装会在创建卸载注册表项时失败并自动回滚（Inno 退出码 4）。
        # 属环境限制：如实记为安装未通过，但可用 innounp 解包载荷继续验证“安装包内容完整性”。
        $logText = ''
        if (Test-Path -LiteralPath $log) { try { $logText = Get-Content -LiteralPath $log -Raw -Encoding UTF8 } catch { } }
        $hkcuDenied = ($logText -match 'RegCreateKeyEx') -or ($logText -match 'HKEY_CURRENT_USER.*Uninstall') -or ($logText -match '拒绝访问|Access is denied')
        $innounp = Join-Path $root '.tools\innounp\innounp.exe'
        if ($hkcuDenied -and (Test-Path -LiteralPath $innounp)) {
            $payloadMode = $true
            Write-TradingFlowWarn '静默安装被本机 HKCU 注册表权限拒绝（RegCreateKeyEx / 拒绝访问）：安装/卸载验收如实记为未通过。'
            Write-Step '改用 innounp 解包安装包载荷（不写注册表）做文件清单 + 原生/API 冒烟，验证安装包内容完整性'
            $payloadDir = Join-Path $testRoot 'payload'
            $extOut = & $innounp -x -b -q "-d$payloadDir" $Installer 2>&1
            $extCode = $LASTEXITCODE
            Write-Host ("        innounp 退出码：" + $extCode) -ForegroundColor DarkGray
            $payloadApp = Join-Path $payloadDir '{app}'
            if ($extCode -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $payloadApp 'TradingFlow.exe'))) {
                throw "HKCU 受限且 innounp 载荷解包失败（exit=$extCode）。请查看上方输出。"
            }
            $installDir = $payloadApp
            Write-TradingFlowWarn '载荷校验模式：不检查 unins000.exe、不执行卸载；安装/卸载/用户数据保留仍为“未验收”。'
        } else {
            throw '安装失败，中止后续验证'
        }
    }

    # ------------------------------------------------------------ 2. 文件清单
    Write-Step '检查安装目录文件'
    Check 'TradingFlow.exe 存在' (Test-Path -LiteralPath (Join-Path $installDir 'TradingFlow.exe'))
    Check '_internal\PySide6 存在（Qt 运行时）' (Test-Path -LiteralPath (Join-Path $installDir '_internal\PySide6'))
    $instQtPlugin = @(Get-ChildItem -LiteralPath (Join-Path $installDir '_internal') -Recurse -Filter 'qwindows.dll' -File -ErrorAction SilentlyContinue)
    Check 'Qt 平台插件 qwindows.dll 存在' ($instQtPlugin.Count -ge 1) $(
        if ($instQtPlugin.Count -ge 1) { $instQtPlugin[0].FullName.Substring((Join-Path $installDir '_internal').Length + 1) } else { '未找到' })
    foreach ($qtDll in @('Qt6Core.dll', 'Qt6Gui.dll', 'Qt6Widgets.dll')) {
        $instDll = @(Get-ChildItem -LiteralPath (Join-Path $installDir '_internal') -Recurse -Filter $qtDll -File -ErrorAction SilentlyContinue)
        Check ("Qt 运行库 " + $qtDll + " 存在") ($instDll.Count -ge 1)
    }
    Check '旧 _internal\web 不存在（原生版无 Web 页面）' (-not (Test-Path -LiteralPath (Join-Path $installDir '_internal\web')))
    Check '_internal\config\ui.json 存在（新 MT5 原生主题）' (Test-Path -LiteralPath (Join-Path $installDir '_internal\config\ui.json'))
    Check '_internal\docs\07-packaging.md 存在' (Test-Path -LiteralPath (Join-Path $installDir '_internal\docs\07-packaging.md'))
    Check 'docs\05-add-exchange.md 存在' (Test-Path -LiteralPath (Join-Path $installDir 'docs\05-add-exchange.md'))
    Check 'config_template\live.json 存在' (Test-Path -LiteralPath (Join-Path $installDir 'config_template\live.json'))
    Check 'config_template\ui.json 存在' (Test-Path -LiteralPath (Join-Path $installDir 'config_template\ui.json'))
    Check '使用说明.txt 存在' (Test-Path -LiteralPath (Join-Path $installDir '使用说明.txt'))
    Check 'RISK_DISCLOSURE.md 存在' (Test-Path -LiteralPath (Join-Path $installDir 'RISK_DISCLOSURE.md'))
    Check 'examples\schemes\example_ema_rsi.json 存在' (Test-Path -LiteralPath (Join-Path $installDir 'examples\schemes\example_ema_rsi.json'))
    Check '不存在 .portable（安装版数据写 LOCALAPPDATA）' (-not (Test-Path -LiteralPath (Join-Path $installDir '.portable')))
    Check '不存在 secrets.local.json' (-not (Test-Path -LiteralPath (Join-Path $installDir 'secrets.local.json')) -and -not (Get-ChildItem -LiteralPath $installDir -Recurse -Filter 'secrets.local.json' -ErrorAction SilentlyContinue))
    if ($payloadMode) {
        Write-Host '        [跳过] 载荷校验模式：unins000.exe 由安装程序安装时生成，解包载荷中不含。' -ForegroundColor DarkGray
    } else {
        Check 'unins000.exe 已生成' (Test-Path -LiteralPath (Join-Path $installDir 'unins000.exe'))
    }
    $installedSize = [math]::Round((@(Get-ChildItem -LiteralPath $installDir -Recurse -File -Force) | Measure-Object -Property Length -Sum).Sum / 1MB, 2)
    Write-Host ("        安装目录大小：" + $installedSize + " MB") -ForegroundColor DarkGray

    # ------------------------------------------------------------ 3. 已安装 exe 冒烟（显式 --data-dir）
    Write-Step '对已安装 exe 运行冒烟测试（API + 默认原生窗口，显式临时数据目录）'
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'   # 允许冒烟脚本输出 stderr 而不被 PS 5.1 当作终止错误
    & $python (Join-Path $root 'scripts\smoke_test_dist.py') --exe (Join-Path $installDir 'TradingFlow.exe') --timeout 90
    $smokeCode = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    Check '安装版 exe 冒烟测试通过（原生窗口 + API）' ($smokeCode -eq 0) ("exit=" + $smokeCode)

    # ------------------------------------------------------------ 4. 默认数据目录（LOCALAPPDATA 重定向到临时目录）
    Write-Step '验证默认数据目录 %LOCALAPPDATA%\TradingFlow（将 LOCALAPPDATA 重定向到临时目录）'
    $port = Get-Random -Minimum 18000 -Maximum 48000
    $env:LOCALAPPDATA = $fakeLocal
    $url = "http://127.0.0.1:$port"
    $appProc = Start-Process -FilePath (Join-Path $installDir 'TradingFlow.exe') -ArgumentList @('--no-open', '--port', [string]$port) -PassThru
    $null = $appProc.Handle
    $health = $null
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $deadline) {
        if ($appProc.HasExited) { break }
        try {
            $health = Invoke-RestMethod -Uri "$url/api/health" -TimeoutSec 3
            if ($health.ok) { break }
        } catch { }
        Start-Sleep -Milliseconds 400
    }
    $defaultDataDir = Join-Path $fakeLocal 'TradingFlow'
    Check '安装版默认启动并响应 /api/health' ($null -ne $health -and $health.ok -eq $true)
    Check '默认数据目录为 %LOCALAPPDATA%\TradingFlow' (Test-Path -LiteralPath (Join-Path $defaultDataDir 'config\app.json')) ("$defaultDataDir\config\app.json")
    if ($health -and $health.ok) {
        try {
            $boot = Invoke-RestMethod -Uri "$url/api/bootstrap" -TimeoutSec 30
            Check '安装版默认 bootstrap：Paper/未 armed（安全默认）' ($boot.live.adapter -eq 'paper' -and $boot.live.armed -eq $false)
        } catch { Check '安装版默认 bootstrap 可读取' $false $_.Exception.Message }
        try { Invoke-RestMethod -Method Post -Uri "$url/api/shutdown" -ContentType 'application/json' -Body '{"confirm":true}' -TimeoutSec 10 | Out-Null } catch { }
    }
    Start-Sleep -Milliseconds 800
    if (-not $appProc.HasExited) { try { $appProc.WaitForExit(8000) | Out-Null } catch { } }
    if (-not $appProc.HasExited) { try { $appProc.Kill() } catch { } }
    $appProc = $null

    # ------------------------------------------------------------ 5. 卸载
    if ($payloadMode) {
        Write-TradingFlowWarn '载荷校验模式：跳过卸载/用户数据保留检查（安装/卸载未验收，已在上方记为 FAIL）。'
    } else {
        Write-Step '运行卸载程序（静默）并检查数据保留'
        $unins = Join-Path $installDir 'unins000.exe'
        if (Test-Path -LiteralPath $unins) {
            $up = Start-Process -FilePath $unins -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART') -PassThru
            $null = $up.Handle
            if (-not $up.WaitForExit(60000)) {
                try { & taskkill.exe /PID $up.Id /T /F | Out-Null } catch { }
                Check '卸载程序 60 秒内退出' $false
            } else {
                Check '卸载程序退出码为 0' ($up.ExitCode -eq 0) ("exit=" + $up.ExitCode)
            }
            Start-Sleep -Milliseconds 800
            Check '卸载后 TradingFlow.exe 已移除' (-not (Test-Path -LiteralPath (Join-Path $installDir 'TradingFlow.exe')))
            Check '卸载后用户数据仍保留（%LOCALAPPDATA%\TradingFlow）' (Test-Path -LiteralPath (Join-Path $defaultDataDir 'config\app.json')) ("$defaultDataDir")
        } else {
            Check '卸载程序存在' $false
        }
    }

    if ($failures.Count -eq 0) { $code = 0 } else { $code = 1 }
} catch {
    Write-TradingFlowErr ("验证中止：" + $_.Exception.Message)
    Write-TradingFlowWarn '若为本机 HKCU/安全策略拒绝写入（静默安装或卸载），属环境限制；请如实记录，不视为通过。'
    if ($appProc -and -not $appProc.HasExited) { try { $appProc.Kill() } catch { } }
    if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 15 | ForEach-Object { Write-Host ("        | " + $_) -ForegroundColor DarkGray } }
    $code = 1
} finally {
    $env:LOCALAPPDATA = $oldLocal
    if (-not $Keep -and (Test-Path -LiteralPath $testRoot)) {
        Remove-Item -LiteralPath $testRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ''
if ($code -eq 0) {
    Write-Ok '安装包验证通过：安装 → 文件清单 → 冒烟 → 默认数据目录 → 卸载/数据保留'
} else {
    Write-TradingFlowErr ("安装包验证失败（" + $failures.Count + " 项失败）")
    if ($payloadMode) {
        Write-TradingFlowWarn '结论：安装包载荷（innounp 解包）文件清单 + 原生/API 冒烟已通过；但安装/卸载/用户数据保留因本机 HKCU 被拒而未验收（保持 exit=1，不伪造通过）。'
    }
    if ($Keep) { Write-TradingFlowWarn ("已保留临时目录：" + $testRoot) }
    else { Write-TradingFlowWarn ("可加 -Keep 保留临时目录：" + $testRoot) }
}
exit $code
