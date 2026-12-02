# Pigeon Racing Clocking System: working conventions

Read this first in every session. It is the map; `docs/codebase-architecture-report-2026-11-28.md`
is the full overview and `docs/adr/` holds the decisions behind it.

**What to work on next is in [`PLAN.md`](PLAN.md)** (milestones M0–M3, acceptance tests, risks,
backlog). Check it before starting a task, keep work inside the current milestone, and tick its
boxes and update its Status line when a step is done. New requests go to its Backlog first.

## What this is
One club's pigeon racing platform. It records arrival **evidence** (RFID readers, QR codes, SMS,
Messenger, web and phone), validates it and shows **provisional** standings. Official
finalization is deliberately disabled (`POST /races/{id}/finalize` returns 409).

## Map
| Path | What lives there |
|---|---|
| `backend/app/main.py` | FastAPI app, middleware, static `/dashboard` mount |
| `backend/app/routers/` | One router per area: races, clocking, qr_claims, rings, race_map, feed_messages, member_dashboard, results_preview, … |
| `backend/app/club_access.py` | **All** race and club authorization. `race_viewer_role` is the one rule for who may follow a race. |
| `backend/app/race_schedule.py` | Start window, scheduled end, auto-close, reschedule |
| `backend/app/calculations.py` | Speed, ranking, leaderboards |
| `backend/app/database.py` | Engine, `get_db`, `transaction_time` (the arrival clock) |
| `backend/sql/NNN_*.sql` | Numbered migrations, applied by `backend/scripts/run_migrations.py` |
| `backend/dashboard/` | Vanilla JS pages: `index.html`+`app.js` (admin), `member.html`+`member.js`, `scan.html`+`scan.js` (guests/QR). Shared modules: `race-map.js`, `race-schedule.js`, `feed-messages.js`, `registration.js`, `quick-scan.js`, `qr-core.js` |
| `gateway/` | Python RFID gateway with a SQLite queue |
| `firmware/esp32/` | ESP32 reader firmware |
| `mobile/` | Flutter app |

Dependencies point one way: dashboard → HTTP API → routers → `club_access` / `race_schedule` /
`calculations` → database. Routers do not import each other's access rules.

## Rules that must not be broken
- **Arrival time is the server receipt time** (`transaction_time(db)`). Device and phone times are
  metadata only.
- **Authorization goes through `app/club_access.py`.** Do not write a new "can this user see this
  race" query in a router; call `race_viewer_role` or `check_race_admin`. Members and guests see only
  their own private data.
- **Raw SQL via `text()` with bound `:params`.** Writes inside `with db.begin():`, with row locks
  where races are possible and an `audit_logs` row for every mutation. If a read already opened a
  transaction, `db.rollback()` before `with db.begin()`.
- **Schema changes = a new numbered migration.** Never edit an applied one. Update the expected
  count in `scripts/run_migrations.py`, the list in `.github/workflows/backend-tests.yml` and
  `docs/render-postgres-migrations.md`.
- **Dashboard JS under a strict CSP:** no inline scripts or styles, render data with `textContent`
  or DOM builders (never `innerHTML` with data), tokens in memory only (never `localStorage`).
  Images come from the API as blobs with the bearer token.
- **Simulated evidence** stays labelled and never ranks in member views.
- **Logs** never contain tokens, headers, bodies, query strings or client IPs.

## How to work
- One bounded change per branch (`feature/…`, `fix/…`, `chore/…`) and pull request to `develop`.
  Do not merge without the owner's explicit go-ahead.
- New behaviour needs a test that fails without it. Bugs start with a failing test.
- Update `CHANGELOG.md` under **Unreleased**, plus the relevant `docs/*.md` and in-app Help.
- Record a significant decision as a new `docs/adr/NNNN-*.md`.

## Tests
```bash
cd backend
export TEST_DATABASE_URL=postgresql+psycopg://…/dove_test DATABASE_URL=$TEST_DATABASE_URL
python -m pytest -q                       # backend
QR_AUDIT_DATABASE_URL=… python -m pytest -q browser_tests/…   # browser (see the CI workflow for the list)
node --test tests/qr-core.test.cjs
```
Use the `project-review` skill before opening a pull request.
