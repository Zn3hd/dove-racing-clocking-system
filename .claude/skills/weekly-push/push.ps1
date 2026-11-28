<#
.SYNOPSIS
  Pushes already-committed work on the current feature branch after tests pass.

.DESCRIPTION
  Safety rules:
    - Never commits anything. Uncommitted changes stay local and are reported.
    - Never force-pushes. If the remote branch has commits you do not have, it stops.
    - Never pushes main, master or develop, a detached HEAD, or mid-merge/rebase state.
    - Tests run in a temporary clean checkout of HEAD, so results reflect exactly
      what is being pushed, not uncommitted edits.

  Exit codes: 0 pushed or nothing to push, 1 refused or tests failed, 2 push failed.

.PARAMETER DryRun
  Run every check and the tests, but do not push.
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path,
    [switch]$DryRun,
    [switch]$SkipTests
)

# 'Continue': in Windows PowerShell 5.1, 'Stop' turns git's normal stderr progress
# into terminating errors. Failures are detected through $LASTEXITCODE instead.
$ErrorActionPreference = 'Continue'
Set-StrictMode -Version Latest
$ProtectedBranches = @('main', 'master', 'develop')

function Invoke-Git {
    # Returns trimmed stdout; throws with git's message on failure.
    $output = & git -C $RepoRoot @args 2>&1
    if ($LASTEXITCODE -ne 0) { throw "git $($args -join ' ') failed: $output" }
    return ($output | Out-String).Trim()
}

function Stop-Push([string]$Reason) {
    Write-Output "NOT PUSHED: $Reason"
    exit 1
}

# --- Preconditions ---------------------------------------------------------------
$branch = Invoke-Git rev-parse --abbrev-ref HEAD
if ($branch -eq 'HEAD') { Stop-Push 'detached HEAD; check out a feature branch.' }
if ($ProtectedBranches -contains $branch) { Stop-Push "'$branch' is protected; weekly push only handles feature branches." }
$gitDir = Invoke-Git rev-parse --git-dir
if (-not [System.IO.Path]::IsPathRooted($gitDir)) { $gitDir = Join-Path $RepoRoot $gitDir }
foreach ($marker in 'MERGE_HEAD', 'rebase-merge', 'rebase-apply', 'CHERRY_PICK_HEAD') {
    if (Test-Path -LiteralPath (Join-Path $gitDir $marker)) { Stop-Push "a merge/rebase/cherry-pick is in progress ($marker)." }
}

Invoke-Git fetch --quiet origin | Out-Null
$hasUpstream = $true
try { Invoke-Git rev-parse --abbrev-ref --symbolic-full-name '@{u}' | Out-Null } catch { $hasUpstream = $false }

if ($hasUpstream) {
    $counts = (Invoke-Git rev-list --left-right --count '@{u}...HEAD') -split '\s+'
    $behind = [int]$counts[0]; $ahead = [int]$counts[1]
    if ($behind -gt 0) { Stop-Push "remote '$branch' has $behind commit(s) you do not have. Pull and review them first; never force-pushed." }
    if ($ahead -eq 0) { Write-Output "Nothing to push: '$branch' is up to date with its remote."; exit 0 }
} else {
    $ahead = [int](Invoke-Git rev-list --count HEAD --not --remotes=origin)
    if ($ahead -eq 0) { Write-Output "Nothing to push: every commit on '$branch' is already on origin."; exit 0 }
}

$dirty = @(& git -C $RepoRoot status --porcelain)
if ($dirty.Count) { Write-Output "Note: $($dirty.Count) uncommitted change(s) stay local and are not pushed." }
Write-Output "Branch '$branch': $ahead commit(s) to push$(if (-not $hasUpstream) { ' (new remote branch)' })."

# --- Tests on a clean checkout of HEAD ---------------------------------------------
if (-not $SkipTests) {
    $python = Join-Path $RepoRoot 'backend\.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { Stop-Push "backend virtual environment not found at $python." }
    $worktree = Join-Path ([System.IO.Path]::GetTempPath()) ("pigeon-push-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
    $failures = New-Object System.Collections.Generic.List[string]
    try {
        Invoke-Git worktree add --detach --quiet $worktree HEAD | Out-Null
        $env:DATABASE_URL = 'postgresql+psycopg://placeholder:placeholder@127.0.0.1/placeholder'
        $env:JWT_SECRET_KEY = 'weekly-push-test-only-' + ('x' * 48)
        $env:LOG_FILE = ''
        Remove-Item Env:TEST_DATABASE_URL -ErrorAction SilentlyContinue  # DB suites run in CI after push.

        $suites = @(
            @{ Name = 'backend'; Dir = 'backend'; Args = @('-m', 'pytest', '-q', '-p', 'no:cacheprovider') },
            @{ Name = 'gateway'; Dir = 'gateway'; Args = @('-m', 'pytest', '-q', '-p', 'no:cacheprovider') }
        )
        foreach ($suite in $suites) {
            $basetemp = Join-Path ([System.IO.Path]::GetTempPath()) ("pigeon-push-pt-" + $suite.Name)
            Push-Location (Join-Path $worktree $suite.Dir)
            try {
                $output = & $python @($suite.Args + "--basetemp=$basetemp") 2>&1
                $summary = ($output | Select-Object -Last 1)
                Write-Output ("  {0,-8} {1}" -f $suite.Name, $summary)
                if ($LASTEXITCODE -ne 0) { $failures.Add($suite.Name) }
            } finally { Pop-Location }
        }
    } finally {
        & git -C $RepoRoot worktree remove --force $worktree 2>$null | Out-Null
        & git -C $RepoRoot worktree prune 2>$null | Out-Null
    }
    if ($failures.Count) { Stop-Push "tests failed: $($failures -join ', '). Fix them before the next weekly push." }
    Write-Output 'Tests passed (database suites are skipped here and run in CI after push).'
}

# --- Push ----------------------------------------------------------------------------
if ($DryRun) { Write-Output "DRY RUN: would run 'git push --set-upstream origin $branch'."; exit 0 }
$pushOutput = & git -C $RepoRoot push --set-upstream origin $branch 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Output "PUSH FAILED: $($pushOutput | Out-String)"
    exit 2
}
Write-Output "Pushed $ahead commit(s) to origin/$branch."
exit 0
