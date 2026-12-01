-- Race schedule: release and end times set before registration opens, a race
-- director per race, automatic closing at the scheduled end, and a public
-- history of every schedule change with its reason.
BEGIN;
ALTER TABLE races ADD COLUMN scheduled_end_at timestamptz;
ALTER TABLE races ADD COLUMN race_director_id uuid REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE races ADD COLUMN closed_at timestamptz;
ALTER TABLE races ADD CONSTRAINT race_schedule_order CHECK
 (scheduled_end_at IS NULL OR scheduled_release_at IS NULL OR scheduled_end_at > scheduled_release_at);

CREATE TABLE race_schedule_changes (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 race_id uuid NOT NULL REFERENCES races(id) ON DELETE CASCADE,
 changed_by uuid REFERENCES users(id) ON DELETE SET NULL,
 changed_at timestamptz NOT NULL DEFAULT now(),
 race_status text NOT NULL,
 reason text CHECK (reason IS NULL OR length(reason) BETWEEN 8 AND 1000),
 previous_release_at timestamptz,
 new_release_at timestamptz,
 previous_end_at timestamptz,
 new_end_at timestamptz
);
CREATE INDEX ix_race_schedule_changes_race ON race_schedule_changes(race_id, changed_at DESC);
CREATE INDEX ix_races_active_end ON races(scheduled_end_at) WHERE status = 'active';
COMMIT;
