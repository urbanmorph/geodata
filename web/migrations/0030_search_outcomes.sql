-- Whether a search led anywhere (owner, 2026-12-23). `results` counts layers only, so a search answered with a ward
-- or a village read as one that found nothing. answered: how many of the day's searches the search box answered
-- itself (a ward, place or point); opened: how many had a result opened. Site searches only; API and MCP rows stay 0.
ALTER TABLE search_terms ADD COLUMN answered INTEGER NOT NULL DEFAULT 0;
ALTER TABLE search_terms ADD COLUMN opened INTEGER NOT NULL DEFAULT 0;
