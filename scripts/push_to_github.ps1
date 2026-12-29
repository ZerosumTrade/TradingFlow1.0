param(
    [Parameter(Mandatory = $true, HelpMessage = "GitHub repository URL, e.g. https://github.com/<user>/TradingFlow.git or git@github.com:<user>/TradingFlow.git")]
    [string]$RepoUrl,
    [string]$Branch = "main",
    [switch]$DryRun
)

# ASCII-only script so it works in both Windows PowerShell 5.1 and PowerShell 7.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path -LiteralPath (Join-Path $root ".git"))) {
    throw "No .git found in $root. Run 'git init' and create the first commit first."
}

if ($RepoUrl -match "ghp_[A-Za-z0-9]+" -or $RepoUrl -match "github_pat_[A-Za-z0-9_]+") {
    throw "RepoUrl looks like it contains a GitHub token. Do not put tokens in the remote URL; use the credential manager or SSH."
}

$currentBranch = (git rev-parse --abbrev-ref HEAD).Trim()
if ($currentBranch -ne $Branch) {
    Write-Host "[push] Current branch is $currentBranch; it will be pushed to origin/$Branch."
}

$dirty = git status --porcelain
if ($dirty) {
    Write-Host "[push] Uncommitted changes (not committed automatically):"
    $dirty | Select-Object -First 12 | ForEach-Object { Write-Host "   $_" }
}

$existing = $null
try { $existing = (git remote get-url origin 2>$null) } catch { $existing = $null }
if ($existing) {
    if ($existing -ne $RepoUrl) {
        if ($DryRun) { Write-Host "[dry-run] git remote set-url origin $RepoUrl" }
        else { git remote set-url origin $RepoUrl }
    }
} else {
    if ($DryRun) { Write-Host "[dry-run] git remote add origin $RepoUrl" }
    else { git remote add origin $RepoUrl }
}

Write-Host "[push] Remote: $RepoUrl"
Write-Host "[push] Branch: $Branch"
if ($DryRun) {
    Write-Host "[dry-run] git push -u origin $Branch"
    exit 0
}

git push -u origin $Branch
if ($LASTEXITCODE -ne 0) {
    throw "git push failed (exit=$LASTEXITCODE). Check network, repository URL and authentication (PAT or SSH)."
}
Write-Host "[push] Done: $RepoUrl"
