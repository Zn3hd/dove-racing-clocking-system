-- Scan first, sign in after: a QR scan is received (and timed) before the
-- owner signs in. It counts only once the owner confirms it within the
-- confirmation window; the confirmed arrival keeps the scan's receipt time.
BEGIN;
CREATE TABLE qr_scan_claims (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 scan_id uuid NOT NULL UNIQUE,
 entry_id uuid NOT NULL REFERENCES race_entries(id) ON DELETE CASCADE,
 qr_token_id uuid NOT NULL REFERENCES qr_tokens(id) ON DELETE CASCADE,
 capture_source text NOT NULL CHECK (capture_source IN ('manual','usb_qr','web_camera')),
 received_at timestamptz NOT NULL DEFAULT now(),
 confirm_by timestamptz NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed')),
 confirmed_at timestamptz,
 confirmed_by uuid REFERENCES users(id) ON DELETE SET NULL,
 event_id uuid REFERENCES clocking_events(id) ON DELETE SET NULL,
 CHECK (confirm_by > received_at),
 CHECK ((status = 'confirmed') = (confirmed_at IS NOT NULL))
);
CREATE INDEX ix_qr_scan_claims_entry ON qr_scan_claims(entry_id, status, received_at);
COMMIT;
