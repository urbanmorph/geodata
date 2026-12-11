-- What people search for (owner, 2026-12-11): the site's search box and list_layers q through the
-- API and MCP, for the ops dashboard (which searches find nothing, which tags to add next).
-- One row per UTC day, surface and term (web/functions/lib/search-terms.ts): searches is how many
-- times, results how many layers the latest of them found. No IP and no time of day. A term that
-- looks like an email or phone number is never written; rows go 90 days after their day (CI housekeeping).
CREATE TABLE IF NOT EXISTS search_terms (
  day      TEXT    NOT NULL,              -- YYYY-MM-DD, UTC
  surface  TEXT    NOT NULL,              -- 'site', 'api' or 'mcp'
  term     TEXT    NOT NULL,              -- lowercased, spaces collapsed, at most 80 characters
  searches INTEGER NOT NULL DEFAULT 1,
  results  INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, surface, term)
);
