-- Race feed (club-visible comments plus automatic race notices) and private
-- direct messages between people who share a club. Messages never affect timing.
BEGIN;
CREATE TABLE race_feed_posts (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 race_id uuid NOT NULL REFERENCES races(id) ON DELETE CASCADE,
 author_id uuid REFERENCES users(id) ON DELETE SET NULL,
 kind text NOT NULL CHECK (kind IN ('comment','system')),
 topic text CHECK (topic IS NULL OR topic IN ('opened','started','rescheduled','closed','winner')),
 body text NOT NULL CHECK (length(body) BETWEEN 1 AND 1000),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 hidden_at timestamptz,
 hidden_by uuid REFERENCES users(id) ON DELETE SET NULL,
 hidden_reason text CHECK (hidden_reason IS NULL OR length(hidden_reason) <= 500),
 CHECK ((kind = 'comment') = (author_id IS NOT NULL OR topic IS NULL))
);
CREATE INDEX ix_race_feed_posts_race ON race_feed_posts(race_id, created_at);
CREATE UNIQUE INDEX uq_race_feed_winner ON race_feed_posts(race_id) WHERE topic = 'winner';

CREATE TABLE direct_messages (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 sender_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 recipient_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 body text NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 read_at timestamptz,
 CHECK (sender_id <> recipient_id)
);
CREATE INDEX ix_direct_messages_pair ON direct_messages(LEAST(sender_id, recipient_id), GREATEST(sender_id, recipient_id), created_at);
CREATE INDEX ix_direct_messages_unread ON direct_messages(recipient_id) WHERE read_at IS NULL;
COMMIT;
