-- What a layer_requests row asks for (owner, 2026-12-04): 'new' a layer bharatlas does not have (free),
-- 'support' one or more current layers (support_layer: their ids, space-separated; Rs 1,000 a layer for a
-- year, any number of supporters per layer), or 'grant' (an institution funding maintainership or
-- development; what says what, credit_name is the organisation). The owner writes back to each by email.
-- status adds 'answered' for a conversation that needs no other state. The email is cleared 12 months after
-- created_at by the hourly CI housekeeping (.github/workflows/ci.yml), as the form says.
ALTER TABLE layer_requests ADD COLUMN kind TEXT NOT NULL DEFAULT 'new';
UPDATE layer_requests SET kind = 'support' WHERE support_layer <> '';
