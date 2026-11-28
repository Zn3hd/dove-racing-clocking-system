---
name: weekly-cleanup
description: Remove regenerable clutter from this repository (pytest temp folders, Python caches, Flutter build output, old rotated logs) while never touching protected files. Use when the user asks to clean up the workspace, free disk space, or run the weekly cleanup.
argument-hint: "[--dry-run]"
---

# Weekly workspace cleanup

All deletion logic lives in `cleanup.ps1` next to this file. Do not delete files by hand
or with ad-hoc commands; the script enforces the protected list and skips tracked files.

## Steps

1. Preview first:
   `powershell -NoProfile -ExecutionPolicy Bypass -File .claude/skills/weekly-cleanup/cleanup.ps1 -DryRun`
2. Show the user the list and total size. If the user passed `--dry-run`, stop here.
3. Run it for real:
   `powershell -NoProfile -ExecutionPolicy Bypass -File .claude/skills/weekly-cleanup/cleanup.ps1`
4. Report what was removed and the space freed. Exit code `2` means some folders were in
   use or access-denied: name them and explain the fix (close VS Code Dart/Flutter tools or
   reload the window, or use an administrator terminal). Never try to force or work around it.

## What it removes

- `.pytest-tmp*`, `.pytest_cache`, `.ruff_cache`, `.mypy_cache`, `htmlcov`, `.coverage`
  in the repo root, `backend/`, `gateway/`, `mobile/`
- `__pycache__` under `backend/` and `gateway/` (outside `.venv`)
- `mobile/build`
- `backend/logs/app.log.N` rotations older than 30 days

## Protected, never removed

| Path | Why |
|---|---|
| `.venv`, `*.egg-info` | Python environment and the gateway's editable install |
| `.pio`, `compile_commands.json` | PlatformIO build; VS Code IntelliSense for `firmware/esp32` reads `compile_commands.json` |
| `dist/` | Phone APK builds that may be installed on test devices |
| `.dart_tool` | Flutter package resolution |
| `.vscode`, `.claude`, `.git` | Editor, Claude Code and repository state |
| `*.sqlite3` | A gateway queue may hold unsent race evidence |
| `.env*`, `*.pem`, `*.key`, `secrets/`, `data/` | Credentials and device configuration |
| `backend/logs/app.log` | The live application log |

To protect something new, add it to `$ProtectedSegments` or `$ProtectedFilePatterns`
in `cleanup.ps1`, not to this file only.
