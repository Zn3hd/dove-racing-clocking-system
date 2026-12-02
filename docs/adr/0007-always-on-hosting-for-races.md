# 0007 Always-on hosting for real races

**Context.** Free hosting sleeps when idle (Render web service) or pauses (Neon free compute).
Arrival time is the server receipt time (0001), so a cold start can stamp birds late. An earlier
test on Render with Neon lost 4 of 11 simultaneous reader arrivals.

**Options.** (a) Keep free tiers and ping them to stay awake; (b) an always-on paid web service and
a database without auto-suspend, in the same region; (c) self-host.

**Decision (proposed).** (b) before the first real race: a paid Render instance and a Neon plan with
auto-suspend off (or Render PostgreSQL), both in Singapore. Keep a staging copy on free tiers.

**Consequences.** A monthly cost the club must approve. Timing no longer depends on wake-up delays.
See `docs/m0-operations-setup.md`.
