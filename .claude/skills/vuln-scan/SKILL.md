---
name: vuln-scan
description: Scan this repository for security problems - vulnerable Python and Flutter dependencies, secrets in tracked files and git history, and security bugs in recent code changes - then triage the findings into a prioritized report. Use when the user asks for a vulnerability scan, security scan, dependency audit or secret scan.
argument-hint: "[path to an existing raw scan folder]"
---

# Vulnerability scan and triage

Two stages: `scan.ps1` collects raw data (no judgment), then you triage it.

## 1. Collect raw data

- If an argument names an existing folder containing `summary.txt`, use that folder
  (the weekly scheduled task does this) and skip to step 2.
- Otherwise run:
  `powershell -NoProfile -ExecutionPolicy Bypass -File .claude/skills/vuln-scan/scan.ps1`
  It prints the output folder (`reports/scan-YYYY-MM-DD/`, git-ignored).
- If `pip-audit` is reported missing, tell the user to run
  `backend\.venv\Scripts\python -m pip install -r backend\requirements-dev.txt`. Never install
  tools yourself during a scan.

## 2. Triage each source

Read every file in the folder. Use only read-only tools for this stage.

**`pip-audit.json`**: for each vulnerable package, decide whether it ships with the running API
(`backend/requirements.txt`, `gateway/pyproject.toml`) or is a dev-only tool in the venv (pip,
pytest, playwright). Runtime packages rank higher. Give the fix version.

**`flutter-pub.txt`**: flag `(discontinued)` packages, packages marked with security advisories,
and direct dependencies more than one major version behind. Outdated alone is low severity.

**`secrets.txt`**: values are masked; **never try to recover or print a full value**. Classify each
match by reading the surrounding code at the reported file and line:
- *Expected*: test fixtures (`tests/`, `browser_tests/`, CI `local_ci_only` passwords for
  throwaway databases), `.env.example` placeholders (`CHANGE_ME`, `REPLACE_...`), web-preview demo values.
- *Real*: anything that looks like a working production credential, private key or third-party token.
  A real secret found only in `history` is still exposed: recommend rotating it, not just deleting the line.

**`changes.diff`**: review the last week's changes for security bugs specific to this codebase:
- SQL built with string formatting instead of bound `:params` in `text()` queries
- Endpoints missing `require_admin`, `require_race_admin`, `require_event_admin` or club
  membership checks (`app/club_access.py`); member/guest endpoints leaking other owners' data
- Secrets, tokens, raw IPs, query strings or request bodies written to logs (`app/logging_config.py` rules)
- Timing-unsafe secret comparison (must use `hmac.compare_digest`) or unhashed stored tokens
- Webhooks accepting requests before signature verification; missing size limits
- Dashboard: `innerHTML` with data, inline scripts or styles (strict CSP), tokens in `localStorage`
- Anything that enables official finalization or makes simulated evidence rank as real
- Gateway/firmware: HTTP instead of HTTPS, following redirects with credentials, `setInsecure`

## 3. Report

Print the report as Markdown (the weekly task saves your output to a file). Structure:

```
# Security scan - <date>
Summary: <one line: counts by severity, and whether anything needs action this week>

| Severity | Area | Finding | Location | Action |
|---|---|---|---|---|
```

Severity: **Critical** (exploitable now or a real exposed secret), **High** (runtime dependency CVE,
missing authorization), **Medium**, **Low** (dev-only tools, outdated packages), **Info**.
After the table, list expected/false-positive secret matches in one collapsed line per category with
counts, not individually. End with "No action needed" if nothing is Medium or above.
Do not edit any files during a scan.
