-- The forms on /challenge (the CoRE Stack and bharatlas challenge): a problem, a solution, or a note on a problem.
-- details is the form's other answers as JSON (shared/challenge.ts). Both teams read these rows; nothing here is
-- shown on the site. Rows are deleted 12 months after they are sent (ci.yml); what we publish is in web/challenge.json.
CREATE TABLE IF NOT EXISTS challenge_entries (
  id          TEXT PRIMARY KEY,               -- 'prb_', 'sol_' or 'nte_' and 10 characters: the sender's reference
  created_at  TEXT NOT NULL,
  kind        TEXT NOT NULL,                  -- problem | solution | note
  details     TEXT NOT NULL,
  name        TEXT NOT NULL,
  org         TEXT NOT NULL DEFAULT '',
  contact     TEXT NOT NULL,                  -- an email, or a phone number for a problem
  status      TEXT NOT NULL DEFAULT 'new',    -- new | listed | declined
  client_key  TEXT NOT NULL UNIQUE,           -- one per form fill: a second send makes no second row
  ip_hash     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS challenge_entries_status ON challenge_entries (status, created_at);
