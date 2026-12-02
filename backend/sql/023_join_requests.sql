-- Member self-registration: a person asks to join a club; the club's chairman approves or declines.
-- The account stays 'pending' (cannot sign in) until approved.
ALTER TABLE users DROP CONSTRAINT users_status_check;
ALTER TABLE users ADD CONSTRAINT users_status_check
  CHECK (status IN ('active','suspended','inactive','pending'));

CREATE TABLE join_requests (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
  club_id uuid NOT NULL REFERENCES clubs(id),
  loft_name text NOT NULL CHECK (length(btrim(loft_name)) BETWEEN 1 AND 200),
  loft_address text CHECK (loft_address IS NULL OR length(loft_address) <= 500),
  latitude double precision CHECK (latitude BETWEEN -90 AND 90),
  longitude double precision CHECK (longitude BETWEEN -180 AND 180),
  message text CHECK (message IS NULL OR length(message) <= 500),
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','declined')),
  approved_role text CHECK (approved_role IN ('member','guest')),
  decision_reason text CHECK (decision_reason IS NULL OR length(decision_reason) <= 300),
  decided_by uuid REFERENCES users(id),
  decided_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT join_request_coordinates_together CHECK ((latitude IS NULL) = (longitude IS NULL)),
  CONSTRAINT join_request_decision CHECK (
    (status = 'pending' AND decided_at IS NULL AND approved_role IS NULL)
    OR (status = 'approved' AND decided_at IS NOT NULL AND approved_role IS NOT NULL)
    OR (status = 'declined' AND decided_at IS NOT NULL AND decision_reason IS NOT NULL))
);
CREATE INDEX ix_join_requests_pending ON join_requests(club_id, created_at) WHERE status = 'pending';
