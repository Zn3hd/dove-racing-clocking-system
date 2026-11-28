---
name: weekly-push
description: Push already-committed work on the current feature branch to origin after tests pass on a clean checkout. Never commits, never force-pushes, never pushes main/master/develop.
argument-hint: "[--dry-run]"
disable-model-invocation: true
---

# Weekly push

Only the user (or the weekly scheduled task) starts this skill; Claude must not run it on
its own initiative. All logic lives in `push.ps1` next to this file.

## Steps

1. Run the checks and tests without pushing:
   `powershell -NoProfile -ExecutionPolicy Bypass -File .claude/skills/weekly-push/push.ps1 -DryRun`
2. If the user passed `--dry-run`, report the result and stop.
3. Otherwise run it for real:
   `powershell -NoProfile -ExecutionPolicy Bypass -File .claude/skills/weekly-push/push.ps1`
4. Report the outcome in one or two sentences.

## Outcomes

| Exit | Meaning | What to tell the user |
|---|---|---|
| 0 | Pushed, or nothing to push | Branch and number of commits |
| 1 | Refused or tests failed | The exact reason printed after `NOT PUSHED:` |
| 2 | `git push` failed (network, auth) | The git error; suggest checking GitHub sign-in |

## Rules the script enforces

- Pushes commits that already exist. Uncommitted changes stay local; it reports how many.
- Refuses on `main`, `master`, `develop`, a detached HEAD, or during a merge/rebase.
- Stops if the remote branch has commits that are not local. Never force-pushes.
- Runs the backend and gateway test suites in a temporary `git worktree` of `HEAD`, so
  results match exactly what is pushed. Database suites are skipped locally and run in CI.

Never bypass these rules with manual `git push` commands from this skill. If the user wants
something the script refuses (for example pushing `develop`), explain why and let them do it.
