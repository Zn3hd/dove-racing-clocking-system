# 0009 Pricing, licensing and who pays whom

**Status:** Accepted by the owner (3 Dec 2026). Prices are starting points to confirm with 2–3
clubs; the structure is decided.

**Context.** The first club needs a price, and the platform is meant to grow into a multi-club app
([ADR 0008](0008-multi-club-and-site-admin.md)). Two offers were compared: (A) the developer hosts
and maintains it for a monthly fee, or (B) the club buys the whole system and maintains it.

**Decision.**
1. **The developer keeps ownership of the software.** Clubs get a **licence to use** it (Option A).
   The system is not sold whole, so the same platform can serve other clubs.
   - Each club **owns its data** (members, birds, races, results) and can export it at any time.
   - The agreement states that the developer may offer the platform to other clubs.
   - If a club needs security, offer a **perpetual licence with the source code held in escrow**,
     released only if the developer stops supporting the platform. Full exclusive ownership, if ever
     sold, is priced well above the build value because it ends the multi-club business.
2. **Clubs pay the developer a monthly subscription** per club, by size (starting points):
   - Starter, up to 30 members: about **₱3,000 / month**
   - Club, up to 100 members: about **₱6,000 / month**
   - Large or federation: quoted
   - One-time **onboarding fee** per new club (about ₱10,000–20,000): setup, member import, training
   - Yearly plan with 2 months free; optional lower **off-season** rate (read-only, no clocking)
3. **The first club gets a founding-club deal:** lower setup fee, monthly price locked for 2 years,
   priority on feature requests. When multi-club launches it moves to the matching plan above plus a
   support add-on, so all clubs are priced consistently.
4. **Racers pay their club, not the developer:** pigeon registration fees, race entry fees and
   supplies (rings, RFID chips, QR labels). Clubs already charge these; this is how they fund the
   subscription. The developer does not collect money from racers.
5. **Supplies:** the club buys rings and chips from a supplier, or from the developer if the
   developer resells them with a margin (separate from the subscription).
6. **Not included in any plan:** RFID hardware and SMS provider charges (if SMS clocking is used).

**Options considered and not chosen.**
- *Sell the system whole (Option B):* one-time income and no multi-club business.
- *Per-pigeon or per-race fee as the main model:* fits small clubs but income swings with the season.
  May be added later as a top-up above an included number of pigeons, but never as a second full
  charge on top of the subscription.
- *Developer collects racers' fees:* adds receipts, refunds and disputes with hundreds of racers, and
  competes with the club's own income.

**Consequences.**
- Recurring income that grows with each club; each extra club adds little hosting cost.
- The developer is responsible for uptime, support and updates for every subscribing club.
- Before the first paid subscription: terms of service, a privacy notice (the app stores names,
  phone numbers and loft locations, so the **Data Privacy Act of 2012** applies) and a licence
  agreement reviewed by a lawyer.
- Billing starts simple (invoices, GCash or bank transfer). In-app payments only once several clubs
  subscribe.
- The app does not handle fees or payments yet; fee tracking is in the `PLAN.md` backlog.
