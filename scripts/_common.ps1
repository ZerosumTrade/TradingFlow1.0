# TradingFlow — 构建脚本公共函数（由其他脚本 dot-source，不单独执行）
# 兼容 Windows PowerShell 5.1 与 PowerShell 7+；文件以 UTF-8 BOM 保存以便 5.1 正确读取中文。

$ErrorActionPreference = 'Stop'

# 统一把控制台/管道输出按 UTF-8 处理，避免中文在 PowerShell 7 或捕获日志中乱码。
# （脚本文件本身以 UTF-8 BOM 保存，Windows PowerShell 5.1 也能正确读取中文。）
try {
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = $utf8
    $OutputEncoding = $utf8
} catch { }
$env:PYTHONIOENCODING = 'utf-8'

function Get-TradingFlowRoot {
    param([string]$ScriptRoot = $PSScriptRoot)
    return (Split-Path -Parent $ScriptRoot)
}

function Write-TradingFlowBanner {
    param([string]$Title)
    Write-Host ''
    Write-Host ('=' * 68) -ForegroundColor DarkYellow
    Write-Host ("  [TradingFlow] " + $Title) -ForegroundColor Yellow
    Write-Host ('=' * 68) -ForegroundColor DarkYellow
}

function Write-Step {
    param([string]$Message)
    Write-Host ("[步骤] " + $Message) -ForegroundColor Cyan
}

function Write-Ok {
    param([string]$Message)
    Write-Host ("[完成] " + $Message) -ForegroundColor Green
}

function Write-TradingFlowWarn {
    param([string]$Message)
    Write-Host ("[注意] " + $Message) -ForegroundColor Yellow
}

function Write-TradingFlowErr {
    param([string]$Message)
    Write-Host ("[错误] " + $Message) -ForegroundColor Red
}

function Get-TradingFlowPython {
    param([string]$Root)
    $python = Join-Path $Root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        throw "未找到虚拟环境 Python：$python。请先创建 .venv 并安装 requirements.txt 中的依赖。"
    }
    return $python
}

function Get-TradingFlowVersion {
    param([string]$Root)
    $file = Join-Path $Root 'tradingflow\version.py'
    if (Test-Path -LiteralPath $file) {
        $text = Get-Content -LiteralPath $file -Raw -Encoding UTF8
        if ($text -match '__version__\s*=\s*"([^"]+)"') { return $Matches[1] }
    }
    return '1.0.0'
}

function Get-Sha256Hex {
    param([string]$Path)
    $hash = Get-FileHash -Algorithm SHA256 -LiteralPath $Path
    return $hash.Hash.ToLowerInvariant()
}

function Write-Sha256File {
    # 生成 <文件>.sha256，内容为 "<小写hash>  <文件名>"（兼容 sha256sum 校验格式）
    param([string]$Path)
    $name = Split-Path -Leaf $Path
    $hash = Get-Sha256Hex $Path
    $line = ($hash + '  ' + $name)
    Set-Content -LiteralPath ($Path + '.sha256') -Value $line -Encoding ASCII -NoNewline
    Add-Content -LiteralPath ($Path + '.sha256') -Value '' -Encoding ASCII
    return $hash
}

function Remove-TradingFlowArtifact {
    # 只允许删除项目内明确列出的构建产物路径；绝不删除 .venv/.tools。
    param([string]$Root, [string]$RelativePath)
    $full = [System.IO.Path]::GetFullPath((Join-Path $Root $RelativePath))
    $rootFull = [System.IO.Path]::GetFullPath($Root).TrimEnd('\') + '\'
    if (-not $full.StartsWith($rootFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "拒绝删除项目目录之外的路径：$full"
    }
    $rel = $RelativePath.Replace('\', '/').ToLowerInvariant()
    $allowed = @('build', 'dist', '.pytest_cache', 'var', 'release/screenshots', 'release/qa')
    $prefixes = @('release/tradingflowquant-portable', 'release/tradingflowquant-installer-src')
    $ok = $false
    foreach ($a in $allowed) { if ($rel -eq $a) { $ok = $true } }
    foreach ($p in $prefixes) { if ($rel -eq $p -or $rel.StartsWith($p + '/')) { $ok = $true } }
    if (-not $ok) {
        throw "拒绝删除未列入清理白名单的路径：$RelativePath"
    }
    if (Test-Path -LiteralPath $full) {
        try {
            Remove-Item -LiteralPath $full -Recurse -Force -ErrorAction Stop
            Write-Host ("        已删除 " + $RelativePath) -ForegroundColor DarkGray
        } catch {
            # 目录本身可能被某进程作为工作目录/句柄占用（Windows 不允许删除目录），但清空内容后可继续重建。
            # 仅当目录能清空且确实没有残留文件时才继续，避免误删/半删；否则抛出原错误。
            Get-ChildItem -LiteralPath $full -Force -ErrorAction SilentlyContinue |
                Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
            $left = @(Get-ChildItem -LiteralPath $full -Force -ErrorAction SilentlyContinue)
            if ($left.Count -gt 0) { throw }
            Write-Host ("        目录本身被占用，已清空内容并继续：" + $RelativePath) -ForegroundColor Yellow
        }
    }
}

function Copy-TradingFlowDirectory {
    # 复制目录内容；排除 __pycache__ / *.pyc / secrets.local.json / .env 等不应分发内容
    param([string]$Source, [string]$Destination)
    if (-not (Test-Path -LiteralPath $Source)) { throw "源目录不存在：$Source" }
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    # 过滤编辑器的临时目录/文件（例如文档编辑期间产生的 *.tmpdir / *.tmp），避免复制到一半或锁冲突
    Get-ChildItem -LiteralPath $Source -Force | Where-Object {
        -not ($_.PSIsContainer -and $_.Name -like '*.tmpdir') -and
        -not $_.Name.EndsWith('.tmp') -and
        -not $_.Name.StartsWith('.~')
    } | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $Destination -Recurse -Force
    }
    Get-ChildItem -LiteralPath $Destination -Recurse -Force -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -in @('__pycache__', '.pytest_cache') -or $_.Name -like '*.tmpdir' } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -LiteralPath $Destination -Recurse -Force -File -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Extension -in @('.pyc', '.pyo', '.log', '.jsonl', '.tmp') -or
            $_.Name -eq 'secrets.local.json' -or
            $_.Name -like '.env*' -or
            $_.Name -like '*.local.json'
        } |
        Remove-Item -Force -ErrorAction SilentlyContinue
}

function Test-TradingFlowIscc {
    # 按优先级返回可用的 ISCC.exe 路径；找不到返回 $null
    param([string]$Root, [string]$Explicit)
    $candidates = New-Object System.Collections.Generic.List[string]
    if ($Explicit) { $candidates.Add($Explicit) }
    if ($env:ISCC_PATH) { $candidates.Add($env:ISCC_PATH) }
    $candidates.Add((Join-Path $Root '.tools\InnoSetup\ISCC.exe'))
    $candidates.Add((Join-Path $Root '.tools\InnoSetup\ISCC.exe'))
    $candidates.Add((Join-Path $Root '.tools\InnoSetup6\ISCC.exe'))
    $candidates.Add((Join-Path $Root '.tools\InnoSetup\Inno Setup 6\ISCC.exe'))
    $candidates.Add((Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'))
    if (${env:ProgramFiles(x86)}) { $candidates.Add((Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe')) }
    if ($env:ProgramFiles) { $candidates.Add((Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')) }
    foreach ($c in $candidates) {
        if ($c -and (Test-Path -LiteralPath $c)) { return $c }
    }
    $cmd = Get-Command 'ISCC.exe' -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}
