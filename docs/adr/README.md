# Architecture decision records

Short records of decisions that are expensive to change. Add a new numbered file for each new
decision; do not rewrite old ones (mark them **Superseded by NNNN** instead).

| # | Decision | Status |
|---|---|---|
| [0001](0001-server-receipt-time.md) | Arrival time is the server receipt time | Accepted |
| [0002](0002-modular-monolith.md) | One FastAPI app (modular monolith), no separate services | Accepted |
| [0003](0003-raw-sql-and-numbered-migrations.md) | Raw SQL with numbered migrations, no ORM models | Accepted |
| [0004](0004-vanilla-js-strict-csp.md) | Vanilla JS dashboards under a strict CSP, no build step | Accepted |
| [0005](0005-finalization-disabled.md) | Official finalization stays disabled | Accepted |
| [0006](0006-single-race-access-rule.md) | One race access rule in `club_access.py` | Accepted |
| [0007](0007-always-on-hosting-for-races.md) | Free hosting while testing; always-on paid hosting at go-live | Accepted |
| [0008](0008-multi-club-and-site-admin.md) | Several clubs, member self-registration and a site admin | Phase A accepted · Phase B proposed |
| [0009](0009-pricing-and-money-flow.md) | Pricing, licensing and who pays whom | Accepted |
| [0010](0010-scaling-and-hosting-growth.md) | Scaling, hosting growth and edge security | Accepted |
