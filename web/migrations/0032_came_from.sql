-- The page of ours someone came from (owner, 2026-12-30): 'challenge', or NULL when not known (shared/came-from.ts).
-- It says which page brought a map request, an upload or a new collect map, and nothing about the person.
ALTER TABLE layer_requests ADD COLUMN came_from TEXT;
ALTER TABLE submissions ADD COLUMN came_from TEXT;
ALTER TABLE collections ADD COLUMN came_from TEXT;
