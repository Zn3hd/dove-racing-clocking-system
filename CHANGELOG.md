# Changelog

All notable changes to the Pigeon Racing Clocking System are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Dates use Asia/Manila. Component versions: API `0.6.0`, mobile `0.2.0+2`,
gateway `0.1.0`. Official finalization remains disabled in every release.

## [Unreleased]

### Fixed (audit of 5 December)
- **A photo upload no longer holds up arrival scans.** Loft and feed photos were decoded on the
  server's only request loop, so while one was being processed every other request waited,
  including arrivals, whose time is the moment the server handles them. Decoding and database work
  now run in a worker thread. Phone photos (JPEG) are also decoded at reduced scale, which cuts
  their processing time and memory several times over.
- **Photo permission is checked before the upload is read.** Someone who may not change a photo is
  refused at once, instead of after the server has buffered up to 10 MB.
- **Photos over 50 megapixels are refused before decoding** (413). Pillow only blocks images above
  twice its limit, so a small file could still expand to a very large bitmap.
- **Loft names on the race map are shown as text.** The map tooltip rendered them as HTML, and loft
  names are typed by people registering themselves. (The strict CSP already blocked scripts.)
- **The Mock race workflow needs an explicit staging URL** and refuses the live service. It used
  to default to the live service and also ran on pushes to `test/mock-race-script`, leaving mock
  races, test accounts and possibly a club in the live database.

### Polish (batch 2)
- **Race operations in two groups:** *Race day* (race, review arrivals, QR labels) comes first, then
  *Setup* (rings and registrations, pigeons, new race, readers, test tools). A section bar stays pinned
  at the top while you scroll and highlights the section you are reading. Nothing is hidden.
- **In-page confirmations** replace the browser's pop-up boxes: starting a race, rejecting a
  registration (with the reason typed in the same box), hiding a post, new ring labels, closing the
  label sheet, and reader credentials and invitations. They work the same on every phone; Escape or
  Cancel leaves everything as it was.
- **Success messages** (approved, rejected, saved) show in green and fade after a few seconds; problems
  stay on screen until the next action.

### Polish
- **Plain-language errors:** failed requests say what happened ("That item could not be found",
  "Too many attempts. Please wait a minute") instead of codes like "Request failed (404)".
- **Empty states:** with no races yet, officials are told to create one in Race operations (it no
  longer mentions the API), the race clock shows a dash and the status reads "Waiting for a race".
  Members without races see "No races yet" instead of a blank race list.
- **Reader monitor:** each reader is a card with its connection badge and labelled values (credential,
  owner invitation, last heartbeat, waiting to send, rejected, last arrival).
- The last three times that used the device's own format now show Philippine time.
- Member stats sit in three equal tiles on phones; browser tab titles match their pages; the admin
  sidebar links to Help instead of the developer API page.

### Readability and touch
- **One type scale** across the app (12, 13, 14, 16, 20, 28 and 40 px). No text is smaller than
  12 px; the admin page went from 17 font sizes to 7.
- **Bigger touch targets** (44 px) for podium loft links, map zoom, "show more" toggles, feed
  Hide, Help links, Sign out and the leaderboard tabs.
- **Better contrast** for the 1-2-3 numbers on map pins and the grey notes in race insights.
- Old, unused sign-in styles removed.

### Member page
- **One race card**: the race switcher, Refresh and a small "Welcome · Updated" line now sit inside
  the race card with its status and countdown; the separate toolbar row and race picker are gone.
- On computers the feed and rankings sit in a centred reading column. The camera button no longer
  covers the last post at the end of the page. "Live · not official" is a quiet badge.

### Join a club (self-registration)
- New **Ask to join a club** page (`/dashboard/register.html`), linked from the member and QR sign-in
  cards: name, email, phone, password, loft name and address, optional loft location and a message.
- The request waits for the club's **chairman**, who sees **Join requests** at the top of the
  Members page and approves (as member or guest) or declines with a reason. Nothing is approved
  automatically; every decision is in the audit log.
- Until approved the account cannot sign in. With the right password, signing in says the request
  is waiting (or shows the decline reason); a wrong password reveals nothing.
- New migration `023_join_requests.sql`.

### Admin live header
- **Time remaining is the headline** of the live race page; time since release is a small line
  under it. On phones the order is race → time remaining → schedule change → race selector.
- Phone navigation reads **Members · Races · Live** on one line; the race selector has its own
  full-width row above **Reload races**.

### Sign-in screens
- **One sign-in design** for officials, members and QR clocking: the same brand, card, fields and
  a role switcher of three chips in one row (no wrapping on small phones). The member sign-in no
  longer shows the app header above the card. Field labels read "Email address" everywhere.

### Fixed (design audit)
- The member sign-in screen no longer shows a **Sign out** button before you sign in.
- Every time is shown the same way, in **Philippine time** with a PHT label. Some screens used
  the phone's own time zone and date style.
- The admin race clock shows days and hours ("15 d 6 h") after the first day instead of a
  300-hour clock.
- While a race runs, the leader appears only on the podium; the banner above it is for the winner.
- Plan for the remaining design work: `docs/frontend-improvement-plan.md`.

### Engineering (M0)
- Who may follow a race (feed, map, member standings) is now decided by one shared rule,
  `club_access.race_viewer_role`, with a role-by-page test. No change in who can see what.
- Added `CLAUDE.md` (working conventions), `docs/adr/` (architecture decisions) and
  `docs/m0-operations-setup.md` (always-on hosting, staging, backups, alerts, branch protection)
  and `PLAN.md` (milestones M0–M3 to the first season, acceptance tests, risks, backlog).

### Fixed
- Members can follow every published race of their club (feed, map and live standings) even before
  they have a bird entered. Before, a member with no entries saw no race and none of the officials'
  feed posts. Draft races stay visible to officials only.

### Member page layout
- The **Feed · Rankings · Map · My birds** tabs are now at the top of the page and stay pinned while
  you scroll.
- Scanning is a round **camera button** at the lower right (above the chat button). Tapping it opens
  a bottom sheet and starts the camera; a red badge shows scans waiting to be confirmed.
- The empty rankings bar no longer shows when no race is selected.

### Social race feed
- The race feed now works like a social app: a composer with **Photo**, **Check-in** and **Weather**
  tags, post cards with avatar (loft photo or initials), role badge, **likes** and **comments**
  (newest posts first, the latest two comments shown, "View all" for the rest). Race events are
  compact notice cards and the winner gets a trophy card. One photo per post (location data removed).
- New migration `022_social_feed.sql` (comments, likes, post photos).

### Rankings
- A stepped **podium** (gold in the middle with a crown, silver and bronze either side) with loft
  avatars, on the admin and member pages.
- Member rankings have **Members / Guests / Lofts** tabs (Lofts shows each loft's best bird),
  compact rows with avatar and the **gap to the leader**, and a pinned **"You"** card showing your
  best bird's position.

### Member page
- Organised into tabs: **Feed · Rankings · Map · My birds**.
- **Scan an arrival without signing in again**: members already signed in can scan a pigeon's
  clocking QR (camera, USB scanner or pasted code) right from the member page. The arrival is
  recorded and confirmed at once. Scans made earlier on the QR page that still need confirming are
  listed with a Confirm button.

### Floating chat
- Messages moved from a panel in the page to a **chat button at the lower right** of every page
  after sign-in, with an unread badge. It opens a chat window (full screen on phones) with a
  searchable contacts list and a conversation view with bubbles, day separators, Sent/Seen and a
  composer pinned to the bottom (Enter sends on computers). Updates every 5 seconds while open.

## [0.6.0] — 2026-12-01

### Help, version and releases
- A **Help** page (`/dashboard/help.html`) with guides for officials, race directors, members and
  guests, how timing works, and **What's new** built from this changelog. Every dashboard links to
  it and shows the app version (`GET /version`, also in `GET /health`).
- Pushing a version tag publishes a GitHub Release with that version's changelog section.
  See `docs/releases.md`.
- Fixed: on the QR clocking page, a failed check for scans awaiting confirmation could replace a
  more important warning.

### Race feed and messages
- A race feed on the admin Live race page, the member Race day page and the guest QR clocking page:
  comments from the club's officials, members and guests, plus automatic notices when registration
  opens, the race starts, the schedule changes, clocking closes and the winner is known. Club
  administrators can hide comments with a reason. See `docs/feed-and-messages.md`.
- Private direct messages between people who share a club, with unread counts and read receipts.
  Officials cannot read other people's messages (migration `021_feed_messages.sql`).
- Fixed: opening Race operations right after sign-in could leave it unloaded until refreshed.

### Club rings and self-service registration
- Admins create batches of club rings with printable one-time QR labels (only a hash of each
  label code is stored), re-issue lost labels, and link RFID chips to rings at the club.
  See `docs/ring-registration.md`.
- Members (Race day page) and guests (QR clocking page) scan a ring label to request a pigeon
  registration, request race entries with QR or RFID clocking, and follow their requests.
- A new approval queue in Race operations: approving a pigeon creates it with the ring number and
  linked chip; approving an entry applies the normal registration checks. Rejections need a reason
  that the owner sees (migration `020_ring_registration.sql`).

### QR clocking: scan first, sign in after
- Guests and members can scan their race QR **before signing in**. The server records the
  arrival time at the scan and keeps it as a claim; signing in within **10 minutes** confirms it
  with the scan's time. Unconfirmed claims expire and never count. See `docs/qr-scan-first.md`.
- After sign-in, scans made on the same phone are confirmed automatically; scans of your entries
  made elsewhere are listed for you to confirm. Admins can list every claim, and the live race data
  counts unconfirmed and expired scans (migration `019_qr_scan_claims.sql`).
- Members can now be registered with QR clocking. Leaderboards split by account type, so a
  member's QR bird ranks on the member leaderboard, labelled "QR scan".
- The page is now called **QR clocking** and accepts guest and member accounts.

### Race schedule, start roles and automatic end
- Races have a scheduled release time and race end, set before registration opens and locked
  afterwards. See `docs/race-schedule.md`.
- Only the chairman or the race's **race director** (chosen by the chairman) can start a race, and only within 30
  minutes of the scheduled release. Directors who are members get a **Races you direct** panel
  with a Start button on the member Race day page.
- Clocking closes automatically at the race end; later arrivals are refused. Closing early is
  allowed only when every registered pigeon has arrived.
- Rescheduling needs a reason once registration is open; after the start the end can only be
  extended. Every change is kept in a public schedule history and shown as a notice.
- Live countdowns (release, clocking close) on the admin Live race page, the member Race day
  page and the director panel, based on server time.
- The mock race script checks the schedule rules and the automatic close (migration
  `018_race_schedule.sql`).

### Race map, podium and loft profiles
- New **Podium and race map** panel on the admin Live race and member Race day pages: winner or
  current leader, 1st–3rd podium (plus guest podium), and an OpenStreetMap map of the release
  point and every loft with distance lines. See `docs/race-map.md`.
- Loft profiles with photo, owner, address, GPS capture source and accuracy, verification,
  pigeons in the selected race and race history (wins, top-3 finishes, best rank).
- Loft photos (migration `017_loft_photos.sql`): owners and club admins can upload; images are
  re-encoded to JPEG and stripped of metadata, including embedded GPS.
- Ranks 1–3 are highlighted in the member speed ranking.
- The dashboard CSP now allows images from `tile.openstreetmap.org` and `blob:` URLs.

### Clocking receipt time
- Reader, guest QR and simulator arrivals use the transaction start time, the same value as
  `received_at`, so uploads queued behind one another are no longer timed late or flagged
  `arrival_after_receipt`.

### Hosted PostgreSQL URLs
- `DATABASE_URL` now accepts the plain `postgresql://` and `postgres://` URLs that Neon and Render
  hand out; they are mapped to the installed psycopg 3 driver. `postgresql+psycopg://` still works.
- Surrounding whitespace, such as a trailing newline pasted into a hosting dashboard, is ignored
  by the app and by `scripts/run_migrations.py`.
- `scripts/bootstrap_admin.py` uses the same URL handling.

### Web interface refresh (branch `feature/modern-ui`)
- **Refined Flight Deck design** across the admin dashboard, member page and guest
  arrival page, built on one token layer (`backend/dashboard/theme.css`, loaded last)
  for colour, type, surfaces and spacing.
- **Archivo typeface**, self-hosted (SIL OFL, `vendor/archivo/`, checksum recorded).
  Race numbers use its condensed width with tabular figures.
- **Race clock:** the live view shows time elapsed since release. For closed races it
  shows the last arrival's flight time.
- **KPI rows** are a single strip with dividers instead of separate cards.
- **Phone standings** are compact rows (rank, ring, speed, then time and evidence):
  about 550 px for 7 birds instead of about 3,900 px.
- **Sidebar** stays fixed and full height while long pages scroll.
- **Plain-language labels:** "Auto (declared)" is now "Auto reader", "Unreviewed" is
  "Needs review", "Below minimum" is "Too slow to rank". All-caps eyebrow labels and
  repeated "provisional / not official" disclaimers are removed; each page keeps one
  clear "Not official" marker. The member page heading is now "Race day".
- Removed two retired purple-theme rules from `interface.css`, including an
  `!important` background override.
- Before/after screenshots: `docs/images/modern-ui-20261128/`.


Branch `feature/race-day-reliability`: phase 1 (race-day reliability) of the
improvement plan. These fix findings from the
[architecture report](docs/codebase-architecture-report-2026-11-28.md).

### Added
- **Session refresh.** `POST /auth/refresh` re-issues a 30-minute token without a
  password, capped at 12 hours from the original sign-in. Tokens carry a new
  `auth_time` claim. Tokens issued before this release still work until they
  expire, but cannot be refreshed. Password changes still revoke every session.
- Admin dashboard, member page and guest scan page renew their token five
  minutes before expiry. Administrators are no longer signed out every 30
  minutes during a live race. Network failures retry until the token expires.
- **Application log.** The backend writes `backend/logs/app.log` (rotating,
  5 MB × 5 files) and stdout. It logs startup, one line per request (method,
  path, status, duration) and unhandled errors. Query strings, headers, bodies,
  tokens and client IPs are never logged. Configure with `LOG_FILE` (empty
  disables the file) and `LOG_LEVEL`.
- Gateway `FrameError` for unreadable or non-matching scans, plus a discarded-scan
  counter on `ReaderStatus`.
- **Claude Code skills** in `.claude/skills/`:
  - `/weekly-cleanup`: removes regenerable clutter and never touches a protected list.
  - `/weekly-push`: pushes existing commits on feature branches after tests pass on a
    clean checkout. It never commits, never force-pushes, and never pushes main/develop.
  - `/vuln-scan`: runs pip-audit, Flutter dependency checks and a masked secret scan
    (tracked files and history), then Claude triages the results and reviews the
    week's changes for security issues.
  - `/project-review`: a code review against this project's rules.
- **Weekly scheduled maintenance**: `.claude/weekly/run-weekly.ps1` runs all four
  steps and saves reports to `reports/weekly/<date>/` (git-ignored).
  `register-weekly-task.ps1` creates the Windows task. Headless Claude gets
  read-only tools only.
- `backend/requirements-dev.txt` with `pip-audit==2.10.1` (dev only).

### Changed
- **The gateway keeps running after a bad scan.** Unreadable frames (wrong
  profile, oversized, non-ASCII, HID decode errors) are discarded and capture
  continues. Five consecutive discards report the reader as `error` in
  heartbeats. Configuration errors still stop the gateway.
- **`offline_buffered` is now accurate.** It was always `true`. The gateway and
  phone now set it only when there has been no acknowledged server contact
  (heartbeat or delivery) in the last 90 seconds. The ESP32 sets it when Wi-Fi
  is down or the last delivery went unconfirmed. The value is decided at capture,
  so retried payloads stay identical.
- Messenger webhook: a reused message ID or an event already attributed to
  another channel is counted as `ignored`. Previously it returned 409, which
  made Meta resend the whole batch.
- Member standings (`GET /member/races/{id}/standings`) exclude simulated
  evidence **before** ranking, so test scans cannot displace or renumber real
  arrivals. The admin live view is unchanged.
- Render documentation explains that per-IP rate limits are shared behind
  Render's proxy. An earlier draft of this change recommended
  `--forwarded-allow-ips='*'`. That was withdrawn because it lets clients spoof
  their address (found by the first weekly security scan). **Do not apply it.**

### Security
- **Per-visitor rate limits behind proxies.** The new `TRUSTED_PROXY_HOPS` setting
  (default `0`; use `1` on Render) keys per-IP limits on the address appended by
  your own proxy, the rightmost `X-Forwarded-For` entry. Client-supplied entries are
  never used, invalid values fail closed with 503, and a database test checks that
  forged headers cannot escape the login budget.
- `flutter_secure_storage` 9.2.4 → 10.3.4. This removes the discontinued `js` and
  `flutter_secure_storage_macos` packages and migrates stored data to AES-GCM/OAEP on
  first launch. **Do not upgrade to v11** until test phones have run a v10 build:
  v11 cannot read 9.x data (see `mobile/README.md`).
- Local backend venv: pip upgraded 25.0.1 → 26.3 (6 advisories). This is a dev tool
  only and does not affect deployment.

### Changed (tooling)
- `mobile/tool/build_android.ps1` builds in the system temp folder and cleans up
  afterwards. It previously left a `.pytest-tmp-android-*` folder in the repository
  on every build. It has a new `-OutputPath` option.

### Verification
- Backend: 175 tests passed against PostgreSQL 16 (migrations applied with
  `scripts/run_migrations.py`).
- Gateway: 78 passed. Flutter: analyzer clean, 60 tests passed, ARM64 debug APK builds.
- ESP32 firmware builds with PlatformIO 6.2.0 (`esp32dev`): RAM 14.3%,
  flash 73.4%.

### Fixed
- `compile_commands.json` (the PlatformIO IntelliSense database) is now
  git-ignored. VS Code configs point to its PlatformIO 6 location,
  `firmware/esp32/compile_commands.json`.

## 2026-11-17 — Web frontend finalization and Flight Deck
### Added
- Flight Deck live race command center: race banner, five KPIs, progress and
  arrival rate, 70/30 standings and activity feed, pending-review panel.
- Self-hosted Feather icons, shared workspace navigation, show-password option.
### Changed
- Responsive member directory cards, guest QR page ordering and operation shortcuts.

## 2026-11-16 — Owner reader enrollment and mobile clocking pilot
### Added
- Migration 016: one-use, owner-bound reader enrollment invitations.
- Flutter owner reader setup, focused keyboard capture, durable SQLite queue,
  replay-safe sync and heartbeat.
### Changed
- Flutter CI pinned to SDK 3.47.9.

## 2026-11-14 — Reliability, session security and operations
### Added
- Migration 013: shared PostgreSQL rate limits. Migration 014: reader heartbeat
  monitoring. Migration 015: password change revokes older sessions.
- Race operations tab: pigeon/ring setup, race lifecycle, private QR labels,
  evidence review, physical guest verification. Guest durable receipt recovery.

## 2026-11-05 — RFID simulator interface
### Added
- Admin-only simulated RFID arrival panel with race-scoped reader and ring choices.

## 2026-11-03 to 2026-11-04 — Flutter phase 1
### Added
- Flutter sign-in, secure session storage, club dashboard, Android CI build,
  isolated web preview with Cloudflare Pages PR deployments.
### Changed
- Gateway rejects blank ring identifiers and empty optional evidence.

## 2026-10-31 — Clubs, dashboard and gateway foundation
### Added
- Single-club administration with scoped assets and race administration
  (migration 008).
- Same-origin administration dashboard and member workflows.
- Hardware-independent Python RFID gateway with durable offline evidence.
- Physical guest arrival verification. Physically rejected arrivals are excluded.

## 2026-10-30 — Initial prototype
### Added
- Secure project setup, FastAPI backend prototype, flight distance and speed
  calculations, initial PostgreSQL schema.
