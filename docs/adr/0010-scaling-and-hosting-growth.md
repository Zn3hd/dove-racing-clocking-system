# 0010 Scaling, hosting growth and edge security

**Status:** Accepted (4 Dec 2026). Stages are triggered by the number of clubs and race-day
viewers, not by dates.

**Context.** The platform will grow from one club to many (ADR 0008, 0009). What the code already
has (checked 4 Dec 2026):
- **Rate limiting:** 23 per-minute budgets (sign-in, sign-up, clocking, feed, messages, scans…),
  stored in PostgreSQL, so they hold across several app instances.
- **Stateless app:** sign-in tokens are signed JWTs with a session version; rate limits live in the
  database; no session state in server memory. Several instances can run behind a load balancer.
- **Security:** argon2 password hashes, tokens in memory only, strict CSP and security headers,
  club-scoped authorization in one place (ADR 0006), HMAC device tokens, audit logs, privacy-safe logs.
- **Caching:** almost none on purpose (`Cache-Control: no-store` on the dashboard and API) so nobody
  sees stale race data or another person's session. Only What's new is cached in memory.
- **Load:** mostly polling on race day (admin live every 3 s, feed 10 s, member page 15 s). Roughly
  100 viewers ≈ 10 requests/s; 1,000 viewers ≈ 70–100 requests/s at peak.
- **Missing:** a firewall / DDoS shield in front, two-step sign-in, error monitoring, backups (M0).
- **Default database pool:** SQLAlchemy defaults (5 + 10 overflow per process).

**Options.** (a) Stay on managed hosting (Render + Neon) and scale up and out; (b) move to a cloud
provider (AWS, Google Cloud) or a VPS and run servers ourselves.

**Decision.** (a) Stay on Render + Neon and grow in stages; add Cloudflare in front from go-live.
Revisit (b) only at much larger scale or with a dedicated operations person.

| Stage | Trigger | Hosting | About per month |
|---|---|---|---|
| Testing | now | Render free + Neon free (ADR 0007) | ₱0 |
| Go-live | client approves | Render smallest always-on + Neon paid, no auto-suspend, same region; Cloudflare free in front | ₱1,000–1,700 |
| Growing | 10–30 clubs, or ~500 race-day viewers | bigger instance or 2 instances behind Render's load balancer; larger Neon compute | ₱3,000–6,000 |
| Large | 50+ clubs, or ~1,000+ viewers | several instances with autoscaling; dedicated database plan with a read replica | ₱8,000+ |

**Engineering work by stage** (tracked in `PLAN.md`):
- *Go-live:* Cloudflare (DNS, TLS, firewall, DDoS protection; set `TRUSTED_PROXY_HOPS` to the real
  number of proxies); several uvicorn workers per instance with the pool sized to the database's
  connection limit; long-lived caching for static files with versioned file names (pages and API
  stay `no-store`).
- *Growing:* error monitoring; race-day load test on staging; live updates pushed to browsers
  (server-sent events) instead of polling, about a tenfold cut in race-day requests.
- *Large / multi-club:* photos to file storage (once the database passes ~1 GB); read replica for
  rankings and maps; two-step sign-in for officials and the site admin (ADR 0008).

**Consequences.** Low cost and little operations work while small; each stage is a settings change
plus a bounded piece of engineering. Polling stays acceptable until the growing stage. Cloudflare
changes the client address the app sees, so the proxy-hop setting must be right or rate limits group
users together.
