# 0007 Always-on hosting for real races

**Context.** Free hosting sleeps when idle (Render web service) or pauses (Neon free compute).
Arrival time is the server receipt time (0001), so a cold start can stamp birds late. An earlier
test on Render with Neon lost 4 of 11 simultaneous reader arrivals.

**Options.** (a) Keep free tiers and ping them to stay awake; (b) an always-on paid web service and
a database without auto-suspend, in the same region; (c) self-host.

**Decision (accepted, 3 Dec 2026).** Two stages, set by the owner:
- **Testing (now until go-live): free tiers** for the live test service and staging. No monthly cost.
- **Go-live, once the client approves: (b)** a paid always-on Render instance and a Neon plan with
  auto-suspend off (or Render PostgreSQL), both in the same region (Singapore). Staging stays free.

**Consequences.**
- During testing, timing is indicative only: the first request after an idle spell can be delayed.
  Test races start with a warm-up (sign in and open the race page 2–3 minutes before release).
  `/health` does not touch the database, so an uptime check wakes the web service but not the
  database.
- No real (season) race runs on free hosting. The go-live switch and a re-run of the simultaneous
  arrivals acceptance test are part of M3 in `PLAN.md`.
- The monthly cost is a go-live decision for the client. See `docs/m0-operations-setup.md`.
