# M0: operations setup before real races

These steps need the owner's Render, Neon and GitHub accounts. Each one works from a phone browser.
Menu names change from time to time; if one is not where described, look for the same word in the
service's settings.

**While testing, everything stays on the free tiers** ([ADR 0007](adr/0007-always-on-hosting-for-races.md)).
Do now: **2 → 3 (restore drill and snapshots only) → 4 → 5**, all free.
At go-live, once the client approves: **1** and the paid part of **3** (always-on hosting).

### Testing on free hosting
- The free web service sleeps when idle and the free database pauses, so the first request after a
  quiet spell is slow. Timing measured now is **indicative only**.
- **Keep it awake for the race window.** From about 2 hours before release until the race closes,
  something must call `/health/ready` every few minutes. It reaches the database, so it keeps both
  the web service and the database awake. (`/health` alone wakes only the web service.) Use either:
  - the uptime monitor from step 4, pointed at `/health/ready`, resumed before the race and paused
    afterwards; or
  - GitHub → **Actions** → **Race day keep-alive** → **Run workflow** (choose the hours), cancelled
    when the race closes. It appears there only after the next `develop` → `main` release.
- As a final check, sign in and open the race page 2–3 minutes before the release.
- Free plans have monthly usage limits: keep the service awake only during race windows, and keep
  staging sleeping when it is not being used.

---

## 1. Always-on web service (Render) — at go-live
Why: a free Render service sleeps after a while without visits. The first scan after it sleeps
waits for it to wake up, and arrival time is the moment the server receives the scan
([ADR 0007](adr/0007-always-on-hosting-for-races.md)).

1. Render dashboard → **dove-racing-clocking-system** → **Settings** → **Instance Type**.
2. Choose the smallest paid, always-on type (Starter or the current equivalent). Save.
3. On the same page, note the **Region**. The database (step 3) should be in the same region,
   ideally **Singapore**. A region cannot be changed later; if it is wrong, create a new service in
   the right region from the same repository and move the custom settings over.
4. Check: open `https://dove-racing-clocking-system.onrender.com/health` after a few idle hours.
   It should answer at once.

## 2. Staging copy (Render + Neon branch)
Why: test new versions and mock races without touching the club's real data.

1. **Neon** → your project → **Branches** → **Create branch** from `main`, name it `staging`.
   Copy its connection string (Neon shows one per branch).
2. **Render** → **New** → **Web Service** → same GitHub repository, branch **`develop`**,
   name `dove-racing-staging`, free instance is fine.
3. Copy the build and start commands from the live service
   (`python scripts/run_migrations.py && uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
4. Environment: copy the live service's variables, but set `DATABASE_URL` to the **staging** branch
   connection string and use a **different** `JWT_SECRET_KEY` (any long random text) and a different `ADMIN_BOOTSTRAP_SECRET`.
5. From now on: merge to `develop` → staging deploys → check it → then deploy the live service
   (set the live service to deploy from `main`, or deploy it manually).
6. Run mock races against staging: GitHub → **Actions** → **Mock race** → **Run workflow**, and put
   the staging address in **base_url**.

## 3. Backups now; a database that does not pause at go-live (Neon)
Why: a paused database adds a delay to the first request, and a season's records must survive a
mistake or an expired plan.

*Now (free):*
1. Neon → **Settings** → **Storage / History retention**: note the restore window the free plan
   allows; use the longest available.

*At go-live (paid):*
2. Neon → **Billing**: choose a paid plan that lets you turn off scale-to-zero (auto-suspend).
3. Neon → project → **Branches** → `main` → **Compute** → edit → turn **scale to zero / auto-suspend
   off**, and set the restore window to at least **7 days**. Confirm the region matches Render.

*Now and always:*
4. **Restore drill (do it once now):** Neon → **Branches** → **Create branch** → choose
   **past point in time** (for example one hour ago) → name it `restore-test`. Point the staging
   service's `DATABASE_URL` at it, open staging and check races and members are there. Then delete
   the `restore-test` branch and point staging back.
5. Before each race day and each deploy with a new migration, also take a named snapshot: create a
   branch called `before-<date>` from `main`. Delete old ones after the season.

## 4. Alerts when the site is down (UptimeRobot or similar, free)
1. Create a free account at an uptime-monitoring service (UptimeRobot, Better Stack, …) and install
   its phone app for push alerts.
2. Add an **HTTP(s)** monitor for `https://dove-racing-clocking-system.onrender.com/health/ready`,
   every **4 minutes**, alert after 2 failures. It answers 503 when the database cannot be reached,
   so the alert covers both. While on free hosting, pause it between race days (it keeps the service
   awake, which uses free hours) and resume it about 2 hours before each release.
3. Add the race director and the chairman as alert contacts for race days.
4. Optional: also monitor the staging `/health`.

## 5. Protect `develop` (GitHub)
Why: nothing reaches staging or live without passing the automated checks.

1. GitHub → repository → **Settings** → **Branches** (or **Rules → Rulesets**) → **Add rule** for
   `develop` (and `main`).
2. Turn on **Require a pull request before merging** and **Require status checks to pass**, and
   select `test`, `qr-browser`, `gateway (ubuntu-latest)` and `esp32-build`.
3. Turn on **Do not allow force pushes**.

---

## Done when
- [ ] `/health` answers instantly after hours idle (step 1)
- [ ] Staging service on `develop` with its own database branch (step 2)
- [ ] Database never pauses; restore window ≥ 7 days; restore drill done (step 3)
- [ ] Down alerts reach the owner's phone (step 4)
- [ ] `develop` and `main` protected by required checks (step 5)

Not covered here (later milestones): error tracking in the app, a scheduled job for race
auto-close (today it closes when someone opens a race page), and a race-day load test on staging.
