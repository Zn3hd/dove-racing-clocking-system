<#
.SYNOPSIS
  Collects raw vulnerability data for the vuln-scan skill to triage.

.DESCRIPTION
  Writes into -OutDir:
    pip-audit.json     Python packages in the backend venv (includes the gateway) vs known CVEs
    flutter-pub.txt    Flutter/Dart dependency status (outdated, discontinued, advisories)
    secrets.txt        Possible secrets in tracked files and in all git history, values MASKED
    changes.diff       Commits from the last -Days days, for the security/code review
    summary.txt        Counts and tool availability
  Never prints or stores a matched secret in full. Never installs anything.
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path,
    [string]$OutDir = (Join-Path (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path ("reports\scan-" + (Get-Date -Format 'yyyy-MM-dd'))),
    [int]$Days = 7
)

$ErrorActionPreference = 'Continue'   # Native tools write to stderr; exit codes are checked.
Set-StrictMode -Version Latest
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$summary = New-Object System.Collections.Generic.List[string]
$summary.Add("Scan of $RepoRoot at $(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK')")

# --- 1. Python dependencies ----------------------------------------------------------
$python = Join-Path $RepoRoot 'backend\.venv\Scripts\python.exe'
$pipAuditOut = Join-Path $OutDir 'pip-audit.json'
& $python -m pip_audit --version *> $null
if ($LASTEXITCODE -ne 0) {
    Set-Content $pipAuditOut '{"error":"pip-audit not installed. Run: backend\\.venv\\Scripts\\python -m pip install -r backend\\requirements-dev.txt"}'
    $summary.Add('pip-audit: NOT INSTALLED')
} else {
    $json = & $python -m pip_audit --format json --progress-spinner off 2>$null
    Set-Content -Path $pipAuditOut -Value ($json | Out-String) -Encoding utf8
    try {
        $parsed = ($json | Out-String) | ConvertFrom-Json
        # Local/editable packages (the gateway) have skip_reason and no vulns property.
        $audited = @($parsed.dependencies | Where-Object { $_.PSObject.Properties['vulns'] })
        $vulnerable = @($audited | Where-Object { @($_.vulns).Count -gt 0 })
        $skippedCount = @($parsed.dependencies).Count - $audited.Count
        $summary.Add("pip-audit: $($audited.Count) packages audited ($skippedCount local skipped), $($vulnerable.Count) with known vulnerabilities")
    } catch { $summary.Add('pip-audit: ran, output not parseable (see pip-audit.json)') }
}

# --- 2. Flutter dependencies -----------------------------------------------------------
$flutter = (Get-Command flutter -ErrorAction SilentlyContinue)
$flutterPath = if ($flutter) { $flutter.Source } else { Join-Path $env:USERPROFILE 'develop\flutter\bin\flutter.bat' }
$pubOut = Join-Path $OutDir 'flutter-pub.txt'
if (Test-Path -LiteralPath $flutterPath) {
    Push-Location (Join-Path $RepoRoot 'mobile')
    try {
        $pub = & $flutterPath pub outdated --show-all --no-dev-dependencies 2>&1
        Set-Content -Path $pubOut -Value ($pub | Out-String) -Encoding utf8
        $summary.Add('flutter pub outdated: collected')
    } finally { Pop-Location }
} else {
    Set-Content $pubOut 'Flutter SDK not found; Flutter dependencies were not checked.'
    $summary.Add('flutter: NOT FOUND')
}

# --- 3. Secrets in tracked files and history --------------------------------------------
$rules = [ordered]@{
    'private-key'      = '-----BEGIN (RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----'
    'aws-access-key'   = 'AKIA[0-9A-Z]{16}'
    'github-token'     = 'gh[pousr]_[A-Za-z0-9]{36,}'
    'slack-token'      = 'xox[baprs]-[A-Za-z0-9-]{10,}'
    'google-api-key'   = 'AIza[0-9A-Za-z_-]{35}'
    'db-url-password'  = 'postgres(ql)?(\+psycopg)?://[^:\s/@]+:[^@\s]{6,}@'
    'assigned-secret'  = '(?i)(password|passwd|secret|token|api[_-]?key)["'']?\s*[:=]\s*["''][^"''\s]{16,}["'']'
}
# Vendored third-party code (scanned upstream), and this scanner, whose rule
# definitions above would otherwise match themselves.
$excludedPaths = @('backend/dashboard/vendor/', '.claude/skills/vuln-scan/scan.ps1')

function Get-Masked([string]$Value) {
    if ($Value.Length -le 8) { return ('*' * $Value.Length) }
    return $Value.Substring(0, 6) + '...(' + $Value.Length + ' chars)'
}

$findings = New-Object System.Collections.Generic.List[string]
# Tracked files at HEAD.
$tracked = & git -C $RepoRoot ls-files
foreach ($file in $tracked) {
    if ($excludedPaths | Where-Object { $file.StartsWith($_) }) { continue }
    $full = Join-Path $RepoRoot $file
    if (-not (Test-Path -LiteralPath $full) -or (Get-Item -LiteralPath $full).Length -gt 2MB) { continue }
    $lineNumber = 0
    foreach ($line in [System.IO.File]::ReadLines($full)) {
        $lineNumber++
        if ($line.IndexOf([char]0) -ge 0) { break }   # Binary file.
        foreach ($rule in $rules.Keys) {
            $match = [regex]::Match($line, $rules[$rule])
            if ($match.Success) { $findings.Add("HEAD     $file`:$lineNumber  [$rule]  $(Get-Masked $match.Value)") }
        }
    }
}
# Lines ever added in any commit on any branch (a secret removed later is still exposed).
$commit = ''; $path = ''
& git -C $RepoRoot log --all -p --no-color --unified=0 --format='commit %h' 2>$null | ForEach-Object {
    $line = $_
    if ($line.StartsWith('commit ')) { $commit = $line.Substring(7); return }
    if ($line.StartsWith('+++ b/')) { $path = $line.Substring(6); return }
    if (-not $line.StartsWith('+') -or $line.StartsWith('+++')) { return }
    if ($excludedPaths | Where-Object { $path.StartsWith($_) }) { return }
    foreach ($rule in $rules.Keys) {
        $match = [regex]::Match($line, $rules[$rule])
        if ($match.Success) { $findings.Add("history  $commit $path  [$rule]  $(Get-Masked $match.Value)") }
    }
}
$unique = $findings | Sort-Object -Unique
Set-Content -Path (Join-Path $OutDir 'secrets.txt') -Encoding utf8 -Value (
    @("Possible secrets (values masked). Test fixtures and placeholders are expected; triage each.") + $unique)
$summary.Add("secret patterns: $(@($unique).Count) match(es) (HEAD + history)")

# --- 4. Recent changes for review ------------------------------------------------------------
$diffPath = Join-Path $OutDir 'changes.diff'
$diff = & git -C $RepoRoot log --all -p --no-color --since="$Days days ago" --stat -- . ':(exclude)*.jpg' ':(exclude)*.png' ':(exclude)backend/dashboard/vendor/*' 2>$null | Out-String
$limit = 400KB
if ($diff.Length -gt $limit) { $diff = $diff.Substring(0, $limit) + "`n[TRUNCATED at $limit characters; review the remaining commits manually]" }
Set-Content -Path $diffPath -Value $diff -Encoding utf8
$commitCount = @(& git -C $RepoRoot log --all --oneline --since="$Days days ago").Count
$summary.Add("changes.diff: $commitCount commit(s) in the last $Days days")

Set-Content -Path (Join-Path $OutDir 'summary.txt') -Value $summary -Encoding utf8
$summary | ForEach-Object { Write-Output $_ }
Write-Output "Raw results: $OutDir"
