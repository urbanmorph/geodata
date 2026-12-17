-- What a requester will use a new layer for (owner, 2026-12-17): optional, asked only of a 'new' request.
-- It tells the owner, and partners the owner works with, what a layer is wanted for. Blank when not given.
ALTER TABLE layer_requests ADD COLUMN use_for TEXT NOT NULL DEFAULT '';
