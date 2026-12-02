# 0008 Several clubs, member self-registration and a site admin

**Status:** Phase A accepted and built (December 2026); Phase B proposed for after the first season. Would partly supersede [0002](0002-modular-monolith.md)'s single-club scope.

**Context.** Other clubs may want to use the app. Today it is a single-club prototype: a second club
is refused (`clubs.py`), a few queries pick `SELECT id FROM clubs LIMIT 1` (`club_access.py`,
`races.py`), a person's role (chairman, member, guest) is global rather than per club, and the first
chairman is created with a setup secret. Most data is already club-scoped through `club_access.py`.

**Options.**
(a) One deployment per club; (b) one deployment for many clubs, anyone may create a club;
(c) one deployment for many clubs, new clubs approved by a site admin.

**Decision (proposed).** (c), in two phases.

*Phase A: member self-registration (≈3–4 days).* A person signs up (name, email, password, phone,
loft name and location) and picks a club. The account is **pending** and cannot sign in; signing in with the right password says the
request is waiting (or shows the decline reason), a wrong password says nothing more. The club chairman sees **Join requests** and approves (as
member or guest) or declines with a reason. Pending accounts cannot clock, post or see member data.
Sign-up is rate-limited, never auto-approved, and every decision is written to `audit_logs`.

*Phase B: several clubs (≈2–3 weeks).*
- **Site admin** role (the platform owner). Separate account from any club account, created once with
  the setup secret, never by public sign-up, one or two people at most, **two-step sign-in**
  required.
  - May: approve or decline new clubs, suspend or reactivate a club, appoint or replace a club's
    chairman, see club-level information (name, chairman, member and race counts, status) and
    platform health.
  - May not: run races or change results, read private messages, or browse members' personal data
    by default. Any support look into one club's data is an explicit, logged action, ideally with
    the chairman's permission. Every site-admin action is in an audit log the club can see.
- **Club sign-up** for chairmen, approved by the site admin.
- **Roles per club** (a person can be chairman of one club and member of another), with a club
  switcher.
- Remove the single-club assumptions above; add a cross-club isolation test suite (no club can see
  another club's members, races, birds or messages).

**Consequences.** Clubs can join without a separate deployment, and fake or duplicate clubs are
stopped at the door. Access rules change across the app, so Phase B waits until after the first
season (see `PLAN.md`). Pricing or sponsorship for other clubs is a separate decision.
