# Joining a club (self-registration)

Decision: [ADR 0008](adr/0008-multi-club-and-site-admin.md), phase A.

## For people joining
1. Open **Ask to join your club** from the member or QR sign-in card (`/dashboard/register.html`).
2. Choose the club, then give your name, email address, password (12+ characters) and loft name.
   Phone, loft address, loft location (tap **Use my loft's location** while standing at the loft;
   no VPN) and a message to the chairman are optional.
3. **Send request.** You cannot sign in yet. Signing in with your password tells you whether the
   request is still waiting or was declined (with the reason).

## For the chairman
- **Members → Join requests** lists every waiting request with contact details, loft and message.
- **Approve** as member or guest: the account becomes active, joins the club, and a loft is created
  from the given location **unverified** — verify it before the person races.
- **Decline** with a reason (required, shown to the person when they sign in).
- Every request and decision is written to the audit log.

## Safeguards
- Accounts start `pending` and cannot sign in, clock, post or see member data.
- Sign-up is limited per address and per email (`REGISTER_IP_LIMIT`, default 5 per minute;
  `REGISTER_ACCOUNT_LIMIT`, default 3 per minute).
- A wrong password never reveals whether an email address is registered or pending.

## API
- `GET /auth/register/clubs` (public, names only)
- `POST /auth/register` → `202 {status: "pending"}`
- `GET /clubs/{club_id}/join-requests` (club administrators)
- `POST /clubs/{club_id}/join-requests/{id}/approve` `{role: "member"|"guest"}`
- `POST /clubs/{club_id}/join-requests/{id}/decline` `{reason}`

Migration: `023_join_requests.sql`.
