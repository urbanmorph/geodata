-- collect: write races (additive only; the live app works before and after it is applied).
--
-- records.rev: a point's content version, bumped by every edit of its answers or
-- shape (not by moderation, place lookup or photo notes). The owner's approve
-- sends the rev it showed; a point edited since is refused with a 409 instead of
-- publishing content nobody looked at. Existing rows start at 0. Code that does
-- not know the column (the app before deploy) leaves it alone, which only means
-- an edit made then is not counted.
--
-- collections.client_key_hash: SHA-256 of the random key one run of the create
-- wizard sends, so a create whose reply was lost, sent again, returns the same
-- map (with new links) instead of making a second one. NULL = no key (older
-- clients, API callers that send none); the partial unique index turns two
-- concurrent repeats into a constraint error the handler resolves.
--
-- Apply BEFORE deploying the collect code that reads these columns.

ALTER TABLE records ADD COLUMN rev INTEGER NOT NULL DEFAULT 0;

ALTER TABLE collections ADD COLUMN client_key_hash TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_coll_client_key
  ON collections (client_key_hash) WHERE client_key_hash IS NOT NULL;
