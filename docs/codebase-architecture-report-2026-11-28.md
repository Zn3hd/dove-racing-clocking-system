# Codebase architecture report — 28 November 2026

Scope: every tracked file on branch `develop` at `a37d534` (235 files, ~12k lines of
hand-written source excluding the vendored `jsQR.js`). Method: full read of the
backend, all 16 migrations, gateway and dashboard core; structural read of the
Flutter app and ESP32 firmware; database-free test runs. Facts are labelled with
file references; assumptions and recommendations are marked as such.

---

## 1. What the system is

A **single-club pigeon racing platform** that records arrival *evidence* from
several channels (RFID readers, guest QR codes, SMS, Messenger, web/mobile),
validates it, and produces **provisional** standings. **Official finalization is
deliberately disabled.** `POST /races/{id}/finalize` always returns 409
([finalization.py](../backend/app/routers/finalization.py)). Every response
carries `official_result_created: false`.

The design treats all timing as untrusted. Arrival time is the **server receipt
time**. Device and phone timestamps are stored only as metadata for validation.

---

## 2. Components

```
                        ┌──────────────────────────────────────┐
  Browser (admin)  ───► │  FastAPI app  (backend/app)          │
  /dashboard/*          │  • static dashboard mount            │
  Browser (member) ───► │  • 17 routers, raw SQL via SQLAlchemy│ ──► PostgreSQL 16
  Browser (guest QR)──► │  • JWT auth, club-scoped authZ       │     (16 SQL migrations,
  Flutter app      ───► │  • rate limits stored in Postgres    │      views + triggers)
                        └──────────────────────────────────────┘
        ▲ X-Device-Token          ▲ HMAC webhooks
        │                         │
  ┌─────┴──────────┐   ┌──────────┴──────────┐
  │ Python gateway │   │ SMS provider / Meta │
  │ (laptop / Pi)  │   │ Messenger           │
  │ SQLite queue   │   └─────────────────────┘
  ├────────────────┤
  │ ESP32 firmware │  LittleFS queue, UART reader
  ├────────────────┤
  │ Flutter phone  │  sqflite queue, keyboard-wedge reader
  └────────────────┘
```

| Component | Path | Stack | Size |
|---|---|---|---|
| API + DB | `backend/app`, `backend/sql` | FastAPI, SQLAlchemy Core (`text()` SQL), psycopg 3, PyJWT, argon2 | ~2.9k Py + 0.5k SQL |
| Web dashboard | `backend/dashboard` | Vanilla JS, no build step, strict CSP, vendored jsQR + Feather icons | ~2.5k JS/CSS/HTML |
| RFID gateway | `gateway/pigeon_gateway` | Python 3.11+, httpx, optional pyserial/hidapi, SQLite WAL | ~0.7k Py |
| ESP32 firmware | `firmware/esp32` | PlatformIO/Arduino, ArduinoJson, LittleFS, TLS with pinned CA | 254 C++ |
| Mobile app | `mobile/lib` | Flutter 3.47.9, http, flutter_secure_storage, sqflite | ~2.6k Dart |
| CI | `.github/workflows` | Backend+PG, gateway, browser (Playwright), firmware build, Flutter analyze/test/APK, web preview → Cloudflare Pages | 3 workflows |

---

## 3. Backend architecture

### 3.1 Layering
There is no service or repository layer. **Routers own the SQL directly**. Shared
concerns are small modules:

| Module | Responsibility |
|---|---|
| [auth.py](../backend/app/auth.py) | argon2 hashing, HS256 JWT (30 min, `sv` session-version claim), `current_user`, `require_admin` (chairman/president) |
| [club_access.py](../backend/app/club_access.py) | All club-scoped authorization: `managed_club`, `check_user_admin`, `check_loft_admin`, `check_race_admin`, `check_entry_membership`, and the `require_race_admin` / `require_event_admin` dependencies |
| [rate_limits.py](../backend/app/rate_limits.py) | Fixed-minute budgets in `request_rate_buckets`, with identities HMAC-hashed (no raw IPs or emails stored) |
| [calculations.py](../backend/app/calculations.py) | Haversine distance, speed (m/min), unit conversion, ranking with ties |
| [race_operations.py](../backend/app/race_operations.py) | Pending-review counts and the recent activity feed |
| [database.py](../backend/app/database.py) | Lazy engine, `get_db` session |

Conventions seen everywhere:
- Explicit `with db.begin():` transactions, `SELECT … FOR UPDATE/SHARE` row locks,
  and named advisory locks for singleton operations.
- An `audit_logs` insert on every mutation.
- Idempotency keys on every ingestion path; a replay with changed content gets 409.
- Dependencies call `db.rollback()` to end their read transaction before the endpoint opens a write transaction.

### 3.2 Domain model (PostgreSQL)

```
users ─1:1─ lofts ─1:N─ pigeons ─1:N─ rfid_rings (one active per pigeon/uid)
  │            └─1:N─ devices (one active per loft) ─ device_gateway_credentials
  │                                                  └ reader_enrollments
  └─ club_memberships ─ clubs ─< races ─< race_entries (snapshot of loft coords + distance)
                                              └─< clocking_events ─ clocking_reviews
                                                     ├─ clocking_event_sources (channel provenance)
                                                     ├─ guest_arrival_verifications
                                                     └─ device_gateway_messages (replay ledger)
qr_tokens (hashed)   messenger_account_links   request_rate_buckets   audit_logs
race_results / race_categories / entry_categories  ← defined, never written by the API
```

Key database-level guarantees:
- The **`clocking_event_validation` view** (migration 010) computes `blocking_flags`
  (not released, arrival before release, receipt-time skew, speed above maximum,
  bad or future observation timestamp) and `warnings` (simulated, buffered,
  delayed, repeat scan). All ranking queries join this view.
- **Triggers**: finalized-race immutability (003/010). Simulated evidence can never become
  `valid`, and suspicious or simulated evidence can never become an approved `race_results` row (010).
- **CHECK constraints** cover method consistency, channel-to-evidence-type rules,
  GPS-evidence completeness, and town-reference coordinates never being verified.

### 3.3 Race lifecycle

`draft → open → active → closed → (finalized — blocked)`

| Step | Endpoint | Guard |
|---|---|---|
| Create | `POST /races` | club admin; min < max speed |
| Policy | `PUT /races/{id}/validation-policy` | draft only |
| Open | `POST /races/{id}/open` | draft only |
| Register | `POST /races/{id}/entries` | open race; active owner in club; verified loft; RFID ⇒ active ring and non-guest; QR ⇒ guest |
| Release | `POST /races/{id}/activate` | sets `actual_release_at = now()` |
| Close | `POST /races/{id}/close` | active only |
| Finalize | `POST /races/{id}/finalize` | always 409 |

### 3.4 Clocking channels (all converge on `clocking_events`)

| Channel | Endpoint | Auth | Notes |
|---|---|---|---|
| Guest QR | `POST /clocking/qr/scans` | guest JWT + race-bound hashed token | Core path; others delegate to `submit_qr_scan` |
| Web/mobile manual | `POST /clocking/manual/arrivals` | guest JWT + token | Relabels the source as `web`/`mobile` |
| SMS | `POST /clocking/sms/webhook` | HMAC body signature + sender phone match | Provider-neutral |
| Messenger | `POST /clocking/messenger/webhook` | Meta `X-Hub-Signature-256` + admin-linked PSID | `CLOCK <entry> <token>` |
| RFID gateway | `POST /devices/{id}/arrivals` | per-device token (SHA-256 at rest) | Adapter/protocol must match registration |
| RFID simulator | `POST /clocking/rfid/simulate` | admin JWT | Always flagged simulated |

After ingestion, a race admin can **review** an event (`approve` or `reject`; reject sets
`invalid`). A guest QR event can also be **physically verified** (the ring number the admin saw must
match, and admins cannot verify their own arrivals).

### 3.5 Results
- `GET /races/{id}/live` (3 s polling): first eligible event per entry. Automatic
  or simulated RFID ranks without review; everything else needs an approval.
- `GET /races/{id}/leaderboard-preview`: approved events only.
- `GET /member/races/{id}/standings`: a filtered projection of `live` for members.
- Ranking is grouped `member`/`guest` or `combined`, ties share a rank, and entries below the minimum speed get no rank.

### 3.6 Roles
- **System roles**: `chairman`, `president` (admins), `member`, `guest`.
- **Club roles**: `admin`, `member`, `guest`.
- Admin API access needs *both* a system admin role and a club `admin` membership.
- Before the first club exists, the legacy rule applies: global admin, with creator-only access to races.

---

## 4. Frontends

**Admin dashboard** (`/dashboard/`): login, club and member directory, loft GPS capture and
verification, Race operations (pigeons, rings, races, entries, release and close, QR label
PNG, evidence review, guest verification, simulator), reader provisioning and
heartbeat monitoring, and the Flight Deck live command center. The JWT is held only in
memory. All dynamic content is rendered with `textContent` and DOM builders; the
only `innerHTML` writes are static templates.

**Member page** (`member.html`): own pigeons and entries, plus race standings polled every 15 s.

**Guest scan page** (`scan.html`): camera (jsQR) or USB scanner or manual entry. IndexedDB
outbox stores receipt metadata only, never secrets, and receipts can be reconciled
after reconnect. Shared logic sits in `qr-core.js` and is unit-tested under Node.

**Flutter app**: sign-in with the token in secure storage, club dashboards, and create
forms. Its edit screens run **only in `WEB_PREVIEW` mode** against an in-memory
mock client. There is also an **owner RFID pilot**: redeem an enrollment code, focused keyboard-wedge
capture, a durable sqflite queue, replay-safe sync and heartbeat.

---

## 5. Edge capture (gateway, ESP32, phone)

All three share one contract:
- A stable `message_id` per scan.
- A durable local queue.
- At-least-once delivery to `/devices/{id}/arrivals`.
- 202 marks the scan sent; 404/409/422 marks it rejected; 401/403/429 pauses delivery; anything else retries with backoff.
- Tokens never live in config files (environment variable, secure storage, or private LittleFS).

The gateway has explicit tag normalization profiles and does not infer protocols. Its
adapters are simulator, keyboard lines, serial lines, raw HID and newline-delimited TCP.

---

## 6. Feature inventory

| Area | Status |
|---|---|
| Auth: login, me, password change with session revocation, one-time first-admin bootstrap | Implemented |
| Clubs: single club, admin membership, member assignment | Implemented (single-club only) |
| Participants, lofts (GPS + address + verification), pigeons, RFID rings | Implemented |
| Races: lifecycle, validation policy, registration with coordinate snapshot | Implemented |
| QR tokens: issue (with PNG), list, revoke, guest scan, receipts | Implemented |
| RFID: reader registry, provisioning and rotation, revoke, owner enrollment, heartbeat | Implemented |
| SMS / Messenger ingestion | Implemented; live provider deployment not verified |
| Validation flags and warnings, review, physical guest verification | Implemented |
| Live and preview standings, member standings | Implemented (provisional) |
| Official finalization, `race_results`, categories | **Not implemented** (blocked by design) |
| Password reset, user suspension/deletion, entry withdrawal, race edit after draft | **Not implemented** |
| Multi-club tenancy | **Not implemented** |

---

## 7. Verification performed for this report

| Check | Result |
|---|---|
| Backend `pytest` (project `.venv`, no database) | **69 passed, 73 skipped**. The skipped tests need `TEST_DATABASE_URL` and PostgreSQL, so they were **not** exercised here |
| Gateway `pytest` | **73 passed** |
| Flutter, browser (Playwright), firmware build | Not run. These need the Flutter SDK, Chromium + Postgres, and PlatformIO |

The project's own docs report higher counts from full local and CI runs. Those were
not re-verified here.

---

## 8. Findings

Ordered by likely impact. **Verified** means confirmed by reading the code path.
**Plausible** means it depends on deployment details I could not see.

### 8.1 Operational and correctness

1. **The admin dashboard forcibly signs out every 30 minutes, including mid-race.** *Verified.*
   `issue_token` hard-codes 30 min ([auth.py:32](../backend/app/auth.py#L32)) and the
   dashboard schedules `signOut` at expiry ([app.js:217](../backend/dashboard/app.js#L217)).
   There is no refresh token, so a multi-hour race needs repeated re-login while live polling stops.
   *Recommendation:* a short access token plus a server-side refresh/session record (the
   `session_version` mechanism already supports revoking those sessions).

2. **One malformed scan stops the Python gateway.** *Verified.* `capture()` re-raises
   `ValueError` ([capture.py](../gateway/pigeon_gateway/capture.py)), and that exception comes from
   `Queue.enqueue → Config.parse_uid` on any tag that does not match the profile.
   Strict ASCII decode in `SerialLines` raises `UnicodeDecodeError`, which is a `ValueError` too.
   `cli.main` then exits. A single noisy RF read can take an unattended reader offline.
   *Recommendation:* reject and count bad frames per reading, and keep capturing. Reserve fatal
   exits for configuration errors.

3. **One reused Messenger message ID aborts the rest of the webhook batch.** *Verified.*
   `raise HTTPException(409)` inside the per-event loop
   ([messenger_clocking.py](../backend/app/routers/messenger_clocking.py)) fails the whole request.
   Meta then retries the entire batch, and events after the bad one are delayed or never processed.
   *Recommendation:* count it as `ignored` and continue, as the code already does for other invalid events.

4. **Every gateway, ESP32 and phone event is marked `offline_buffered: true`.** *Verified.*
   This is hard-coded in `Queue.enqueue` and in the firmware payload. Every RFID event therefore
   carries a `buffered_evidence` warning, which drowns out the cases where buffering really happened.
   *Recommendation:* set it only when delivery was delayed, for example on a retry or when the
   observation is older than N seconds.

5. **Rate limits may key on the proxy's IP, not the client's.** *Plausible.* `login_ip`, `scan_ip` and `device_ip` use
   `request.client.host`. On Render (behind a proxy), without uvicorn `--proxy-headers` /
   `--forwarded-allow-ips`, every user shares one IP budget (120 logins/min, 600 scans/min).
   No proxy configuration was found in the repo. *Recommendation:* confirm the start command.

6. **Two ranking queries with different eligibility rules.** *Verified.* `live_race` and
   `preview_leaderboard` ([results_preview.py](../backend/app/routers/results_preview.py)) duplicate
   about 40 lines of SQL with different rules on purpose: automatic RFID counts in live, but preview requires approval.
   Member standings use the *live* rules, so **simulated RFID arrivals appear in
   member-facing standings** (they are labelled, but they still get a rank).
   *Recommendation:* one parameterized eligibility function, and exclude simulated events from member views.

7. **Arrival time is server receipt time.** *Verified, by design and documented.*
   Any network outage at a loft lowers that bird's speed. This is the main blocker to official results,
   and it needs a trusted-timing decision (attested reader clocks, or a club rule), not just code.

### 8.2 Maintainability

8. **The migration path differs between CI and production.** CI executes the 16 SQL files directly
   ([backend-tests.yml:43-66](../.github/workflows/backend-tests.yml#L43-L66)), while production uses
   `scripts/run_migrations.py` with a checksum ledger. The runner itself is not exercised in CI.
   It also hard-codes `len(paths) != 16`, so every new migration needs a code edit.
   The backend README still says CI applies "001–014".
9. **No service layer.** Authorization, locking and SQL are inline in routers. The SMS,
   Messenger and manual channels call the `submit_qr_scan` *route function* directly
   and then open a second transaction for source metadata. The event and its provenance row are therefore
   not atomic: a crash between them leaves an event without a channel label.
10. **Dead code.** [models.py](../backend/app/models.py) (ORM classes, imported nowhere) and
    [security.py](../backend/app/security.py) (`require_dev_admin`, unused).
    [schemas.py](../backend/app/schemas.py) `RaceOut`/`EntryOut` are also unused.
11. **Single-club assumptions are scattered.** `SELECT id FROM clubs LIMIT 1` appears in several places,
    advisory lock IDs are hard-coded, and `create_club` and `create_race` share lock `7462091323`.
    Moving to multi-club would mean changing many call sites.
12. **The Flutter mock API has drifted from the backend.** Preview helpers use `PATCH` for participants,
    pigeons and races. The backend exposes `PUT` for participants and pigeons and has **no race-edit route**.
    Harmless today (preview-only) but misleading.
13. **Dependencies.** `requirements.txt` uses ranges with no lock file, and `pytest`/`httpx` are in
    runtime requirements. Starlette warns that `httpx` with `TestClient` is deprecated.
14. **Thin audit trail.** Most audit rows omit `before_state`/`after_state`, so edits cannot be reconstructed.
15. **Repository hygiene.** About 15 `.pytest-tmp*` folders at the repo root and in `backend`/`gateway` are
    access-denied to normal listing (git-ignored, but they break recursive tooling). Several MB of
    screenshots and a `.docx` are tracked in git.

### 8.3 Security posture (positive)

- Secrets: QR tokens, device tokens and enrollment codes are stored as hashes, and secrets are shown once.
  JWT key length is enforced (48+ chars). The bootstrap endpoint hides itself (returns 404) unless configured.
- Constant-time comparisons for every secret; HMAC-verified webhooks with size caps.
- Strict CSP, `no-store`, and `frame-ancestors 'none'` on the dashboard; no `innerHTML` with data.
- Gateway: HTTPS enforced, no redirects followed, `trust_env=False`. Firmware: pinned CA, no `setInsecure`.
- Gaps: no password reset or account lockout beyond rate limits, no MFA for admins,
  and SHA-256 (not a KDF) for high-entropy tokens (acceptable at 48 random bytes).

---

## 9. Suggested next steps (recommendation)

1. Fix items 2, 3 and 4. Each is small, isolated and testable.
2. Decide the admin session policy (item 1) before the next live race.
3. Confirm the Render start command uses proxy headers (item 5).
4. Run `run_migrations.py` in CI and remove the hard-coded count (item 8).
5. Consolidate ranking eligibility and hide simulated events from members (item 6).
6. Remove dead code and the PATCH mock drift (items 10, 12).
7. Longer term: a service layer for ingestion (atomic event plus source), structured
   audit diffs, and a written trusted-timing policy as the precondition for finalization.
