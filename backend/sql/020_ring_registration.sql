-- Club ring inventory and self-service registration.
-- The club creates rings with one-time printable QR labels (only a hash of each
-- label code is stored) and links RFID chips at the club. Members and guests
-- scan a ring's label to request a pigeon registration, request race entries,
-- and a club administrator approves or rejects each request with a reason.
BEGIN;
CREATE TABLE club_rings (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 club_id uuid NOT NULL REFERENCES clubs(id) ON DELETE CASCADE,
 ring_number text NOT NULL UNIQUE CHECK (length(ring_number) BETWEEN 1 AND 100),
 code_hash text NOT NULL UNIQUE,
 rfid_uid text CHECK (rfid_uid IS NULL OR length(rfid_uid) BETWEEN 1 AND 200),
 status text NOT NULL DEFAULT 'available' CHECK (status IN ('available','requested','assigned','retired')),
 pigeon_id uuid REFERENCES pigeons(id) ON DELETE SET NULL,
 created_by uuid REFERENCES users(id) ON DELETE SET NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_club_rings_rfid ON club_rings(rfid_uid) WHERE rfid_uid IS NOT NULL;

CREATE TABLE pigeon_registration_requests (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 ring_id uuid NOT NULL REFERENCES club_rings(id) ON DELETE CASCADE,
 user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 loft_id uuid NOT NULL REFERENCES lofts(id) ON DELETE CASCADE,
 pigeon_name text CHECK (pigeon_name IS NULL OR length(pigeon_name) <= 200),
 status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','cancelled')),
 requested_at timestamptz NOT NULL DEFAULT now(),
 decided_at timestamptz,
 decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
 decision_reason text CHECK (decision_reason IS NULL OR length(decision_reason) <= 1000),
 pigeon_id uuid REFERENCES pigeons(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX uq_pending_ring_request ON pigeon_registration_requests(ring_id) WHERE status = 'pending';

CREATE TABLE race_entry_requests (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 race_id uuid NOT NULL REFERENCES races(id) ON DELETE CASCADE,
 pigeon_id uuid NOT NULL REFERENCES pigeons(id) ON DELETE CASCADE,
 user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expected_method text NOT NULL CHECK (expected_method IN ('QR','RFID')),
 status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','cancelled')),
 requested_at timestamptz NOT NULL DEFAULT now(),
 decided_at timestamptz,
 decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
 decision_reason text CHECK (decision_reason IS NULL OR length(decision_reason) <= 1000),
 entry_id uuid REFERENCES race_entries(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX uq_pending_entry_request ON race_entry_requests(race_id, pigeon_id) WHERE status = 'pending';
COMMIT;
