# Club rings and self-service registration

The club supplies the rings. Members and guests register their own pigeons by
scanning a ring's QR label and request race entries; a club administrator
approves every request.

## 1. Club creates rings and labels (admin)

**Race operations → Club rings and registration requests → Create ring labels**

- Enter a prefix (for example `PH-26-`), the first number, how many (up to 100)
  and the number of digits. Rings are numbered `PH-26-0001`, `PH-26-0002`, …
- A printable sheet of QR labels opens. **Print it before closing**: each label
  holds a secret code that is shown only once (the server stores only a hash).
- Lost or damaged label: **All club rings → New label**. The old label stops
  working immediately.

## 2. Link RFID chips (admin, at the club)

**Link an RFID chip to a ring**: scan the ring's label with a USB QR scanner (or
paste it), then read the chip with the club's RFID reader into *Chip ID*. Link the
chip before the ring is registered to a pigeon; approval then assigns both. A chip
can only be linked to one ring.

## 3. Owner registers a pigeon (member or guest)

Members: **Race day page → Register pigeons and races**. Guests: sign in on the
**QR clocking** page; the same panel is under the scan tools.

- **Scan ring label with camera** (or USB scanner / paste), optionally add a name,
  then **Request registration**.
- The owner must belong to the ring's club and have a loft recorded. The request
  shows as *Waiting for approval* under **My requests**.

## 4. Admin approves or rejects

The queue at the top of the card lists pigeon registrations (with owner, loft,
whether the loft is verified and whether a chip is linked) and race entry requests.

- **Approve** a pigeon: creates it on the owner's loft with the ring number, and
  the linked chip as its RFID ring. The loft must be verified first.
- **Reject**: asks for a reason, shown to the owner. A rejected ring becomes
  available again.

## 5. Owner requests race entries

**Enter a pigeon in a race**: choose a race open for registration, your pigeon and
the clocking method (*QR scan*, or *RFID ring* if a chip is linked; guests use QR).
Pending requests can be cancelled. Approving an entry applies the same checks as
an administrator registering it (open race, active pigeon, verified loft, club
membership, active chip for RFID) and snapshots the race distance.

## Ring choice

See the ring recommendation in the project plan: 125 kHz EM4100/EM4200-compatible
chip rings with the RDM582 reader at the club, and the QR label for phone
registration. Phones cannot read 125 kHz chips.

## API

Admin: `POST /rings/batches`, `GET /rings`, `POST /rings/{id}/label`,
`PUT /rings/{id}/rfid`, `POST /rings/lookup`, `GET /registration-requests`,
`POST /registration-requests/{pigeons|entries}/{id}/{approve|reject}`.

Owners: `POST /member/rings/register`, `GET /member/pigeons`,
`GET /member/open-races`, `POST /member/entry-requests`,
`POST /member/entry-requests/{id}/cancel`, `GET /member/registrations`.

Migration: `020_ring_registration.sql`.
