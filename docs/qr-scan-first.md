# QR clocking: scan first, sign in after

Signing in before scanning costs time, and a pigeon's arrival is timed when the
server receives the scan. So the QR clocking page (`/dashboard/scan.html`) lets a
guest or member **scan first and sign in after**.

## How it works

1. Open the QR clocking page and press **Scan arrival with camera** (or use a USB
   scanner / paste the full QR text under *Use a USB scanner or paste the code*).
   No sign-in is needed. The race QR label contains its entry and secret code.
2. The scan is sent immediately. The server records that moment as the arrival
   time and keeps the scan as a **claim**. The page shows the time and a
   **10-minute** countdown.
3. Sign in on the same page. Scans made on this device are confirmed
   automatically. The confirmed arrival keeps the **time of the scan**, not the
   time of sign-in.
4. A claim not confirmed within 10 minutes expires and never counts.

Already signed in? The same **Scan arrival** button confirms straight away. The
older flow (choose your entry, then scan) still works.

## Safety

- Having a QR label alone is not enough: an unconfirmed claim never reaches the
  standings. Only the entry's owner can confirm it.
- Scans made for your entries on another device are listed after sign-in under
  *Scans waiting for your confirmation*. Confirm only scans you made yourself.
- Admins see every claim, confirmed or not (`GET /clocking/qr/claims/race/{race}`),
  and the live race data counts scans awaiting confirmation and expired ones.
- Claims are refused before the release, after the scheduled race end, for RFID
  entries, and with revoked or expired codes. At most 5 unconfirmed scans per
  entry; requests are rate limited.
- Confirmed QR arrivals still need club review, as before.
- No signal at the moment of scanning: the page keeps retrying while it stays
  open. The time is when the scan reaches the server, as for offline readers.
- Nothing is stored on the phone; the QR code is kept in memory only until the
  server acknowledges the scan.

## Members can clock with QR

Members without an RFID reader can now be registered with **QR scan** as their
clocking method. Leaderboards are split by **account type**, not by clocking
method: a member's QR bird ranks on the **member** leaderboard and is labelled
"QR scan" in the standings. Guests still rank separately when the race uses
separate guest ranking.

## API

- `POST /clocking/qr/claims` (no sign-in): `{entry_id, token, scan_id, capture_source}`.
  Retrying the same `scan_id` returns the original receipt time.
- `POST /clocking/qr/claims/{id}/confirm`: the entry owner confirms within 10 minutes.
- `GET /clocking/qr/claims/pending`: the signed-in owner's unconfirmed scans.
- `GET /clocking/qr/claims/race/{race_id}`: race administrators' list.

Migration: `019_qr_scan_claims.sql`. The 10-minute window is `CONFIRM_WINDOW` in
`backend/app/routers/qr_claims.py`.
