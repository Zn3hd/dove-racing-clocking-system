-- One optional photo per loft for loft profiles. The API re-encodes uploads to
-- JPEG and strips metadata (including embedded GPS) before storing them here.
BEGIN;
CREATE TABLE loft_photos (
 loft_id uuid PRIMARY KEY REFERENCES lofts(id) ON DELETE CASCADE,
 content_type text NOT NULL CHECK (content_type = 'image/jpeg'),
 data bytea NOT NULL CHECK (octet_length(data) BETWEEN 1 AND 2000000),
 width integer NOT NULL CHECK (width BETWEEN 1 AND 4096),
 height integer NOT NULL CHECK (height BETWEEN 1 AND 4096),
 uploaded_by uuid REFERENCES users(id) ON DELETE SET NULL,
 updated_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;
