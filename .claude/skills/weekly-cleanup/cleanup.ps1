<#
.SYNOPSIS
  Removes regenerable clutter (test temp folders, Python caches, Flutter build output).

.DESCRIPTION
  Only deletes paths that git does not track. Never deletes anything on the protected
  list below, even if it matches a cleanup pattern. Locked or in-use folders are
  reported and skipped, never forced.

.PARAMETER DryRun
  List what would be removed without deleting anything.
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path,
    [switch]$DryRun
)

# 'Continue' so git's stderr is not fatal in Windows PowerShell 5.1; deletions use
# -ErrorAction Stop explicitly and are caught per item.
$ErrorActionPreference = 'Continue'
Set-StrictMode -Version Latest

# Never deleted. Matched against every path segment (folders) or file name.
# .pio holds the PlatformIO build and compile_commands.json feeds VS Code IntelliSense;
# *.sqlite3 can be a gateway queue holding unsent race evidence.
$ProtectedSegments = @('.git', '.venv', '.pio', 'dist', '.dart_tool', '.vscode', '.claude', 'data', 'secrets')
$ProtectedFilePatterns = @('compile_commands.json', '*.sqlite3', '*.sqlite3-wal', '*.sqlite3-shm', '.env', '.env.*', '*.pem', '*.key', 'app.log')
$ProtectedSuffixes = @('.egg-info')

function Test-Protected([string]$FullPath) {
    $relative = $FullPath.Substring($RepoRoot.Length).TrimStart('\', '/')
    foreach ($segment in ($relative -split '[\\/]')) {
        if ($ProtectedSegments -contains $segment) { return $true }
        foreach ($suffix in $ProtectedSuffixes) { if ($segment.EndsWith($suffix)) { return $true } }
    }
    $leaf = Split-Path $FullPath -Leaf
    foreach ($pattern in $ProtectedFilePatterns) { if ($leaf -like $pattern) { return $true } }
    return $false
}

function Test-Tracked([string]$FullPath) {
    # Any tracked file inside the target means it is project content, not clutter.
    $tracked = & git -C $RepoRoot ls-files -- $FullPath 2>$null
    return [bool]$tracked
}

function Get-SizeBytes([string]$FullPath) {
    try {
        $item = Get-Item -LiteralPath $FullPath -Force
        if (-not $item.PSIsContainer) { return $item.Length }
        $sum = (Get-ChildItem -LiteralPath $FullPath -Recurse -File -Force -ErrorAction SilentlyContinue |
                Measure-Object -Property Length -Sum).Sum
        if ($sum) { return [long]$sum } else { return 0 }
    } catch { return 0 }
}

# --- Collect candidates -------------------------------------------------------
$candidates = New-Object System.Collections.Generic.List[string]
$scanRoots = @($RepoRoot, (Join-Path $RepoRoot 'backend'), (Join-Path $RepoRoot 'gateway'), (Join-Path $RepoRoot 'mobile')) |
    Where-Object { Test-Path -LiteralPath $_ }

foreach ($root in $scanRoots) {
    Get-ChildItem -LiteralPath $root -Directory -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like '.pytest-tmp*' -or $_.Name -in @('.pytest_cache', '.ruff_cache', '.mypy_cache', 'htmlcov') } |
        ForEach-Object { $candidates.Add($_.FullName) }
    Get-ChildItem -LiteralPath $root -File -Force -Filter '.coverage' -ErrorAction SilentlyContinue |
        ForEach-Object { $candidates.Add($_.FullName) }
}
foreach ($root in @('backend', 'gateway') | ForEach-Object { Join-Path $RepoRoot $_ }) {
    if (-not (Test-Path -LiteralPath $root)) { continue }
    Get-ChildItem -LiteralPath $root -Directory -Recurse -Force -Filter '__pycache__' -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '\\\.venv\\' } |
        ForEach-Object { $candidates.Add($_.FullName) }
}
$flutterBuild = Join-Path $RepoRoot 'mobile\build'
if (Test-Path -LiteralPath $flutterBuild) { $candidates.Add($flutterBuild) }
# Rotated logs (app.log.1 ... app.log.5) older than 30 days; the live app.log is protected.
$logDir = Join-Path $RepoRoot 'backend\logs'
if (Test-Path -LiteralPath $logDir) {
    Get-ChildItem -LiteralPath $logDir -File -Filter 'app.log.*' -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } |
        ForEach-Object { $candidates.Add($_.FullName) }
}

# --- Remove ---------------------------------------------------------------------
$removed = 0; $freedBytes = [long]0
$skipped = New-Object System.Collections.Generic.List[string]
$failed = New-Object System.Collections.Generic.List[string]

foreach ($path in ($candidates | Sort-Object -Unique)) {
    $relative = $path.Substring($RepoRoot.Length).TrimStart('\')
    if (Test-Protected $path) { $skipped.Add("$relative (protected)"); continue }
    if (Test-Tracked $path) { $skipped.Add("$relative (contains tracked files)"); continue }
    $size = Get-SizeBytes $path
    if ($DryRun) {
        Write-Output ("would remove  {0,9:N1} MB  {1}" -f ($size / 1MB), $relative)
        $removed++; $freedBytes += $size; continue
    }
    try {
        Remove-Item -LiteralPath $path -Recurse -Force -Confirm:$false -ErrorAction Stop
        $removed++; $freedBytes += $size
    } catch {
        # Typically a folder held open by another process or with a deny ACL.
        $failed.Add("$relative ($($_.Exception.GetType().Name))")
    }
}

$verb = if ($DryRun) { 'Would remove' } else { 'Removed' }
Write-Output ("{0} {1} item(s), {2:N1} MB." -f $verb, $removed, ($freedBytes / 1MB))
if ($skipped.Count) { Write-Output "Skipped ($($skipped.Count)):"; $skipped | ForEach-Object { Write-Output "  $_" } }
if ($failed.Count) {
    Write-Output "Could not remove ($($failed.Count)) - in use or access denied; retry after closing editors or from an administrator terminal:"
    $failed | ForEach-Object { Write-Output "  $_" }
    exit 2
}
exit 0
