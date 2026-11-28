---
name: project-review
description: Review code changes in the Pigeon Racing Clocking System against this project's own rules - evidence integrity, club-scoped authorization, transaction and idempotency patterns, privacy-safe logging, strict-CSP dashboard code, gateway safety - plus general correctness. Use when the user asks for a code review of this project, a branch, a diff file or recent commits.
argument-hint: "[diff file | branch | commit range]  (default: develop...HEAD plus uncommitted changes)"
---

# Project code review

Review for correctness and this project's conventions. Report findings; do not change code
unless the user asks for fixes afterwards.

## 1. Choose what to review

- An argument ending in `.diff` or `.patch`: read that file (the weekly task passes one).
- A branch or range (`feature/x`, `abc123..def456`): `git diff <range>` and `git log --oneline <range>`.
- No argument: `git diff develop...HEAD` plus `git diff` (uncommitted).
Read the full current version of every changed file region you comment on, not just the diff hunk.

## 2. Project rules (check every change against these)

**Evidence integrity**
- Official finalization stays disabled: `/races/{id}/finalize` must keep returning 409, and nothing
  may write `race_results` or set `verification_status='approved'`.
- Arrival time is server receipt time. Device or client timestamps are metadata only, never `recorded_at`.
- Simulated evidence must stay labelled and must never rank in member-facing views.
- Signed or replayed payloads (gateway `message_id`, QR `idempotency_key`) must be immutable:
  identical replays return the original event, changed content returns 409.

**Authorization**
- Admin routes use `require_admin` and race/event-scoped checks from `app/club_access.py`.
- Member and guest routes return only the caller's own data; check every new query's `WHERE` clause.
- New endpoints must not bypass club membership checks (`check_entry_membership`).

**Database**
- Raw SQL only through `text()` with bound `:params`; never f-strings or `%` with user input.
- Writes inside `with db.begin():`, row locks (`FOR UPDATE` / `FOR SHARE`) where races are possible,
  and an `audit_logs` row for every mutation.
- Schema changes need a new numbered migration in `backend/sql/`; never edit an applied one.

**Security and privacy**
- Secrets compared with `hmac.compare_digest`; tokens stored as hashes and shown once.
- Logs never contain query strings, headers, bodies, tokens or client IPs (`app/logging_config.py`).
- Dashboard JS: render data with `textContent` or DOM builders, never `innerHTML` with data; no
  inline scripts or styles (strict CSP); tokens stay in memory, never `localStorage`.

**Gateway, firmware, mobile**
- HTTPS only (loopback HTTP only for explicit tests); never follow redirects with credentials.
- Evidence is never deleted before an acknowledged `202`; bad frames are discarded without stopping capture.
- Never log tag IDs or tokens to the console.

**General**
- Bugs, edge cases, error handling, and tests: new behaviour needs tests that would fail without it.
- Backward compatibility of API responses consumed by the dashboard, Flutter app and gateway.
- Follow `CLAUDE.md`: readability, single-responsibility functions, no duplicated logic.

## 3. Report

Print Markdown:

```
# Code review - <target>
Verdict: <Ready / Ready after minor fixes / Needs changes> - <one sentence why>

| # | Severity | Location | Finding | Suggested fix |
|---|---|---|---|---|
```

Severity: **Blocker** (breaks a project rule above, data loss, security hole), **Major** (bug or
missing test for new behaviour), **Minor**, **Nit**. Use `file:line` locations. Verify each finding by
reading the code; drop anything you cannot confirm. Finish with "What's good" in at most three bullets.
If there are no changes to review, say so in one line.
