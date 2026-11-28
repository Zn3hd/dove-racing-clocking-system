<#
.SYNOPSIS
  Weekly maintenance: cleanup, vulnerability scan, security triage, code review, push.

.DESCRIPTION
  Started by the Windows scheduled task "Pigeon Racing weekly maintenance"
  (see register-weekly-task.ps1) or by hand. Each step runs independently: one failing
  step never stops the others. Results go to reports/weekly/<date>/ (git-ignored):
    cleanup.txt  scan/  security-report.md  code-review.md  push.txt  summary.md

  Claude Code runs headless with read-only tools (Read, Grep, Glob). Its report is
  printed to stdout and saved by this script, so Claude never writes files or runs
  commands during the weekly job.

.PARAMETER SkipClaude
  Run only the scripted steps (no Claude usage), for example to test the schedule.
.PARAMETER DryRunPush
  Run push checks and tests without pushing.
#>
[CmdletBinding()]
param(
    [switch]$SkipClaude,
    [switch]$DryRunPush
)

$ErrorActionPreference = 'Continue'
Set-StrictMode -Version Latest
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Skills = Join-Path $RepoRoot '.claude\skills'
$stamp = Get-Date -Format 'yyyy-MM-dd'
$ReportDir = Join-Path $RepoRoot "reports\weekly\$stamp"
$ScanDirRelative = "reports\weekly\$stamp\scan"
New-Item -ItemType Directory -Force -Path $ReportDir | Out-Null
Set-Location $RepoRoot   # Claude Code loads project skills from the working directory.

$results = [ordered]@{}

function Invoke-Step([string]$Name, [string]$OutFile, [scriptblock]$Body) {
    $path = Join-Path $ReportDir $OutFile
    try {
        $global:LASTEXITCODE = 0   # Do not inherit a previous step's exit code.
        $output = & $Body 2>&1 | Out-String
        $code = $LASTEXITCODE
        Set-Content -Path $path -Value $output -Encoding utf8
        $results[$Name] = if ($code -eq 0 -or $null -eq $code) { 'ok' } else { "exit $code (see $OutFile)" }
    } catch {
        Set-Content -Path $path -Value $_.Exception.Message -Encoding utf8
        $results[$Name] = "error (see $OutFile)"
    }
}

function Find-Claude {
    # Prefer a CLI on PATH; otherwise the newest copy bundled with the VS Code extension.
    $onPath = Get-Command claude -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }
    $bundled = Get-ChildItem "$env:USERPROFILE\.vscode\extensions" -Directory -Filter 'anthropic.claude-code-*' -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        ForEach-Object { Join-Path $_.FullName 'resources\native-binary\claude.exe' } |
        Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    return $bundled
}

function Invoke-Claude([string]$Prompt) {
    $claude = Find-Claude
    if (-not $claude) { throw 'Claude Code CLI not found (install it or the VS Code extension).' }
    # Read-only tools; no shell, no file writes, no web access.
    & $claude -p $Prompt --output-format text --allowedTools Read Grep Glob `
        --disallowedTools Bash PowerShell Edit Write NotebookEdit WebFetch WebSearch
}

# 1. Cleanup
Invoke-Step 'Cleanup' 'cleanup.txt' { & (Join-Path $Skills 'weekly-cleanup\cleanup.ps1') }

# 2. Raw vulnerability data
Invoke-Step 'Vulnerability data' 'scan.txt' { & (Join-Path $Skills 'vuln-scan\scan.ps1') -OutDir (Join-Path $RepoRoot $ScanDirRelative) }

# 3-4. Claude triage and review
if ($SkipClaude) {
    $results['Security triage'] = 'skipped (-SkipClaude)'
    $results['Code review'] = 'skipped (-SkipClaude)'
} else {
    Invoke-Step 'Security triage' 'security-report.md' { Invoke-Claude "/vuln-scan $ScanDirRelative" }
    $changes = Join-Path $RepoRoot "$ScanDirRelative\changes.diff"
    if ((Test-Path -LiteralPath $changes) -and (Get-Item -LiteralPath $changes).Length -gt 200) {
        Invoke-Step 'Code review' 'code-review.md' { Invoke-Claude "/project-review $ScanDirRelative\changes.diff" }
    } else {
        $results['Code review'] = 'skipped (no commits in the last 7 days)'
    }
}

# 5. Push (last, so the reports above exist even if push refuses)
$pushScript = Join-Path $Skills 'weekly-push\push.ps1'
Invoke-Step 'Push' 'push.txt' { if ($DryRunPush) { & $pushScript -DryRun } else { & $pushScript } }

# Summary
$lines = @("# Weekly maintenance - $stamp", '', '| Step | Result |', '|---|---|')
foreach ($key in $results.Keys) { $lines += "| $key | $($results[$key]) |" }
$lines += ''
$pushLine = Get-Content (Join-Path $ReportDir 'push.txt') -ErrorAction SilentlyContinue | Select-Object -Last 1
if ($pushLine) { $lines += "Push: $pushLine" }
Set-Content -Path (Join-Path $ReportDir 'summary.md') -Value $lines -Encoding utf8
$lines | ForEach-Object { Write-Output $_ }
