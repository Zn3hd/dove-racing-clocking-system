-- Social race feed: replies (comments on posts), likes, a photo per post and a
-- post tag (general update, loft check-in, weather).
BEGIN;
ALTER TABLE race_feed_posts ADD COLUMN parent_id uuid REFERENCES race_feed_posts(id) ON DELETE CASCADE;
ALTER TABLE race_feed_posts ADD COLUMN tag text CHECK (tag IS NULL OR tag IN ('checkin','weather'));
ALTER TABLE race_feed_posts ADD CONSTRAINT replies_are_comments CHECK (parent_id IS NULL OR kind = 'comment');
CREATE INDEX ix_race_feed_replies ON race_feed_posts(parent_id, created_at) WHERE parent_id IS NOT NULL;

CREATE TABLE race_feed_reactions (
 post_id uuid NOT NULL REFERENCES race_feed_posts(id) ON DELETE CASCADE,
 user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (post_id, user_id)
);

CREATE TABLE race_feed_photos (
 post_id uuid PRIMARY KEY REFERENCES race_feed_posts(id) ON DELETE CASCADE,
 data bytea NOT NULL CHECK (octet_length(data) BETWEEN 1 AND 2000000),
 width integer NOT NULL CHECK (width BETWEEN 1 AND 4096),
 height integer NOT NULL CHECK (height BETWEEN 1 AND 4096),
 created_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;
