# Delivery plan: from testing to the first real race season

The single source of truth for **what we are doing next and why**. Read it with `CLAUDE.md`
(how we work) before starting any task. Update the checkboxes and the **Status** line when
something changes; record decisions in `docs/adr/`. The older `docs/development-roadmap.md` is
history.

**Status (3 Dec 2026):** M0 in progress. Code part merged (PRs #32–#40, including self-registration
and the frontend plan). Owner steps in `docs/m0-operations-setup.md` not started. **Hosting stays on
the free tiers (Render + Neon) for all testing; paid always-on hosting is added only when the
client approves going live** (ADR 0007, M3).

---

## 1. Goal and success
Give the club **fair, trusted provisional clocking** and a place to follow races together.

The season is a success when:
- every arrival is recorded with the right server time and **none are lost**,
- officials can run a race end to end (schedule → start → clocking → review → close) without help,
- members and guests can clock, follow the feed, rankings and map from their phones.

**Quality priorities (in order):** 1. timing integrity and reliability · 2. security and
fairness · 3. maintainability for one developer with AI. Cost and scale come after.

## 2. People
| Who | Role in the plan |
|---|---|
| Club chairman and officials | Approve rules, costs and the go-live date; sign off acceptance tests |
| Race directors | Run each race; first to report race-day problems |
| Members | Clock with RFID or QR, follow races |
| Guests | Clock with QR, follow the race feed |
| Owner/developer | Builds, deploys and supports; holds Render, Neon and GitHub accounts |

## 3. Scope for the season
- **Must:** RFID and QR clocking · race schedule, start, auto-close and reschedule · live standings
  · official review of flagged arrivals · ring registration · member and guest access.
- **Should:** race feed, messages, race map, loft profiles, podium.
- **Could:** SMS and Messenger clocking · the full Flutter app.
- **Not this season:** official finalization (ADR 0005) · results across clubs or a federation ·
  payments · several clubs racing at once (planned after the season: ADR 0008, Backlog).

New requests go to the **Backlog** (section 8) and are only built after an estimate and the
chairman's approval. During M2 and M3 only fixes are built.

---

## 4. Milestones

### M0 Stabilize (3–6 days) — *in progress*
Make the platform safe to run real races on.

Code (developer):
- [x] One race access rule in `club_access.py` with a role-by-page test (ADR 0006) — PR #33
- [x] `CLAUDE.md`, `docs/adr/`, this plan — PR #33
- [x] Members follow every published race of their club — PR #32 (merged)
- [x] Member self-registration with chairman approval (ADR 0008 phase A, approved by the owner)
- [x] Merge PR #33

Owner steps (`docs/m0-operations-setup.md`), all on **free** tiers:
- [ ] 2. Staging service on `develop` with its own Neon branch
- [ ] 3. Backups: **restore drill** within the free plan's restore window; `before-<date>` branch
  before test races
- [ ] 4. Uptime alerts on `/health` to the owner's phone
- [ ] 5. Branch protection on `develop` and `main` (developer can do this via the API on request)
- Moved to go-live (M3): step 1 always-on Render and step 3 non-pausing database (paid).

**Done when** the boxes above are ticked.

**Testing on free hosting.** The free web service sleeps when idle and the free database pauses,
so the first request after a quiet spell is slow. Arrival time is the server receipt time, so
**timing measured on free hosting is indicative only**. Before every test race, sign in and open the
race page 2–3 minutes before the release (this wakes both). Acceptance test 1 is re-run on paid
hosting before go-live.

### M1 Dry run (1–2 weeks)
Prove race day works with real people and devices, on staging.
- [ ] Mock race on staging (GitHub Actions → Mock race, `base_url` = staging)
- [ ] Load test on staging: 20+ scans within 10 seconds across 5+ lofts
- [ ] Training race with 5–10 lofts using real phones, readers and QR labels
- [ ] Officials run the whole race flow themselves using in-app Help
- [ ] Acceptance tests in section 5 signed off by the chairman
- [ ] Fix list from the dry run triaged (must-fix before M2 vs backlog)

### M2 Training races (2–4 weeks)
Real conditions, fixes only.
- [ ] 2–3 real training races on the live service
- [ ] 15-minute review after each race: what failed, what confused people, what to change
- [ ] Before-race snapshot (`before-<date>` Neon branch) taken every race day
- [ ] No open critical bugs at the end of M2

### M3 Season launch (1 week)
- [ ] **Client approves go-live** → switch the live service to paid always-on hosting and a
  non-pausing database (ADR 0007; guide steps 1 and 3), same region
- [ ] Re-run acceptance test 1 (simultaneous arrivals) on the paid hosting
- [ ] **Cloudflare (free) in front of the club's domain:** firewall, DDoS protection, TLS; set
  `TRUSTED_PROXY_HOPS` correctly so rate limits see real client addresses (ADR 0010)
- [ ] Several app workers per instance, database pool sized to the plan's connection limit (ADR 0010)
- [ ] Long-lived caching for static files with versioned names; pages and API stay `no-store`
- [ ] Feature freeze one week before the first season race
- [ ] Release **v1.0** (CHANGELOG, GitHub release, version shows in Help)
- [ ] Release checklist (section 7) complete
- [ ] Owner on standby for the first race days

---

## 5. Acceptance tests (sign-off for M1)
Written as *Given / When / Then*. Each must pass on staging before M2.

1. **Simultaneous arrivals.** Given 11 birds arriving within 10 seconds across 5 lofts, when they
   are scanned (RFID and QR), then all 11 are recorded, each within 2 seconds of its scan.
2. **Offline loft.** Given a loft with no mobile data, when it reconnects, then queued scans arrive
   with their original order and receipt-time rules applied.
3. **Scan first, sign in after.** Given a guest scans before signing in, when they sign in within 10
   minutes, then the arrival counts with the scan time; after 10 minutes it does not.
4. **Signed-in member scan.** Given a signed-in member taps the camera button, when they scan,
   then the arrival is confirmed at once and appears in the rankings within 15 seconds.
5. **Scheduled close.** Given a race with a scheduled end, when the end passes, then clocking
   closes and the closed and winner notices appear in the feed.
6. **Access.** Given a member with no entries, then they see the club's published races, feed and
   map; a member of another club sees nothing; drafts are hidden from members.
7. **Flagged arrivals.** Given an arrival over the maximum speed or with a GPS/VPN warning, then it
   is flagged for officials and does not silently rank.

## 6. Risks
| Risk | Effect | Mitigation | Owner |
|---|---|---|---|
| Free hosting sleeps or pauses | Late arrival times, lost scans during tests | Testing: keep-alive on `/health/ready` for each race window (uptime monitor or the Race day keep-alive workflow), treat timing as indicative; go-live: paid always-on hosting (ADR 0007, M3) | Owner |
| Data loss (bad migration, expired plan) | Season records gone | Restore window, drill, pre-race snapshots | Owner |
| Poor connectivity at lofts | Delayed scans | Device queues; acceptance test 2 | Developer |
| Reader hardware supply or faults | Lofts cannot clock by RFID | QR fallback; spare readers | Club |
| GPS/VPN cheating | Unfair results | Flags plus official review; acceptance test 7 | Officials |
| Scope creep during M2/M3 | Instability before the season | Change control (section 8) | Owner |
| Single maintainer | Nobody else can fix issues | `CLAUDE.md`, ADRs, docs, handover | Owner |

## 7. Release checklist (every release, and v1.0)
- [ ] All CI checks green; browser tests pass
- [ ] Migrations tried on staging first
- [ ] Neon `before-<date>` branch taken; rollback = redeploy previous commit + restore branch
- [ ] Uptime alert active; `/health` OK; version visible in Help
- [ ] **v1.0 only:** the live service runs on paid always-on hosting (ADR 0007)
- [ ] CHANGELOG moved from Unreleased to the new version; GitHub release published
- [ ] Release in a quiet window (not on a race day); owner available afterwards

**Handover to the club (before v1.0):**
- [ ] Guides for officials, race directors, members and guests (in-app Help)
- [ ] Who holds which accounts (Render, Neon, GitHub, domain) and how passwords are kept
- [ ] Support terms: how to report problems, response time on race days, bugs vs new requests

## 8. Ways of working
- **Weekly update** to the chairman (5 lines): done · next · blockers · risks · decisions needed.
- **Race day:** one group chat for problems; owner on standby.
- **Change control:** new request → backlog with a rough estimate → chairman approves → built in a
  later slice. M2/M3: fixes only.
- **Engineering:** one bounded change per branch and PR, tests first for bugs, CI must pass,
  staging before live, `project-review` skill before each PR (details in `CLAUDE.md`).

## 9. Backlog (not scheduled; needs approval)
- **Scaling as clubs grow** ([ADR 0010](docs/adr/0010-scaling-and-hosting-growth.md)):
  - *10–30 clubs or ~500 race-day viewers:* bigger instance or 2 instances behind Render's load
    balancer, larger Neon compute, error monitoring, race-day load test on staging, and **live updates
    pushed to browsers (server-sent events) instead of polling** (about 10× fewer requests)
  - *50+ clubs or ~1,000+ viewers:* autoscaling instances, dedicated database plan with a read replica
    for rankings and maps, photos moved to file storage, two-step sign-in for officials and site admin
- **Several clubs, after the first season** (Phase B of ADR 0008, ≈2–3 weeks):
  - **Site admin** role for the platform owner: separate account, created with the setup secret,
    two-step sign-in, approves new clubs, suspends clubs, replaces a club's chairman. Cannot run
    races, change results, read private messages or browse members' data by default; every action
    logged and visible to the club.
  - Club sign-up for chairmen, approved by the site admin
  - Roles per club and a club switcher
  - Remove single-club assumptions (`clubs.py` refusal, `SELECT id FROM clubs LIMIT 1`)
  - Cross-club isolation tests
  - Subscriptions per club as decided in [ADR 0009](docs/adr/0009-pricing-and-money-flow.md)
    (plans by club size, onboarding fee, founding-club deal); terms of service, privacy notice and
    licence agreement reviewed by a lawyer before the first paid club
- **Club fees and payment tracking** (ADR 0009; when clubs ask, after the season):
  - each club sets its own fees (pigeon registration, race entry, rings and supplies)
  - the chairman marks a registration or entry as **paid** before approving it; a payment record per
    racer, with a simple report for the club
  - later, if needed: online payment by GCash or Maya
- Scheduled job (Render cron) for race auto-close instead of closing when a page is opened
- Race-day status view for officials (scan rate, device queues, errors)
- Weekly dependency updates (Dependabot) and monthly `vuln-scan`
- Official finalization, once the club writes the rules (would supersede ADR 0005)
