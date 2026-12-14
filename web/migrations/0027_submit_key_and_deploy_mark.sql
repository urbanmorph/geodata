-- A retried /api/submit (the reply was lost, the contributor sent it again) made a second
-- pending submission, and the first admin token was lost. The browser now sends a random
-- client_key per form fill; only its sha256 is kept here. The unique index makes the
-- second insert of a racing retry fail, so it answers with the first submission instead.
-- Additive: every reader selects explicit columns, and NULL (no key: old pages, collect)
-- is outside the index.
ALTER TABLE submissions ADD COLUMN client_key_hash TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_submissions_client_key
  ON submissions (client_key_hash) WHERE client_key_hash IS NOT NULL;

-- When a deploy last went out, by name ('web'): the hourly CI gate in .github/workflows/ci.yml
-- rebuilds when a submission was accepted after it, so a failed or late run never loses an
-- accept. `at` is SQLite datetime text (YYYY-MM-DD HH:MM:SS, UTC), as accepted_at is.
CREATE TABLE IF NOT EXISTS deploy_marks (
  name TEXT PRIMARY KEY,
  at   TEXT NOT NULL
);
