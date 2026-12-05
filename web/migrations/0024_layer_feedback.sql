-- People judge the layers (owner, 2026-12-05): "Useful" and "Report a problem" on every layer, curated or
-- community, on the site and through the MCP (tool layer_feedback).
--
-- layer_votes: one "Useful" per person per layer, reversible (vote 0 deletes the row). layer_id is the catalog
-- id, or 'c_' || submissions.id for a community layer (baked or not), so a community layer's votes are the same
-- on its /c/<id> page and in its map's About panel. ip_hash is the stable per-IP hash (submit-helpers.ts
-- ipHashStable), never the address. channel: 'web' or 'mcp'.
CREATE TABLE IF NOT EXISTS layer_votes (
  layer_id   TEXT NOT NULL,
  ip_hash    TEXT NOT NULL,
  created_at TEXT NOT NULL,
  channel    TEXT NOT NULL DEFAULT 'web',
  PRIMARY KEY (layer_id, ip_hash)
);

-- The community votes so far move here; submission_ratings stays (read by nothing after this deploy) so the
-- migration can be rolled back by redeploying the old code. OR IGNORE: running it twice changes nothing.
INSERT OR IGNORE INTO layer_votes (layer_id, ip_hash, created_at, channel)
  SELECT 'c_' || submission_id, ip_hash, created_at, 'web' FROM submission_ratings WHERE vote = 1;

-- A problem report is a layer_requests row with kind 'problem' (it lands in the same ops queue as requests,
-- support and grants): what is the note, email is optional ('' when not given; cleared 12 months after
-- created_at by the CI housekeeping like every other row), layer_id names the layer, lat/lng an optional pin.
-- channel: 'web' (the About panel form, Turnstile) or 'mcp' (layer_feedback, at the user's word).
ALTER TABLE layer_requests ADD COLUMN layer_id TEXT NOT NULL DEFAULT '';
ALTER TABLE layer_requests ADD COLUMN lat REAL;
ALTER TABLE layer_requests ADD COLUMN lng REAL;
ALTER TABLE layer_requests ADD COLUMN channel TEXT NOT NULL DEFAULT 'web';
-- "N problems reported and being looked at" counts a layer's open problems on every About panel.
CREATE INDEX IF NOT EXISTS layer_requests_layer ON layer_requests (layer_id, kind, status);
