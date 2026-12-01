-- The optional email on the Contribute form: a contributor who wants to hear about problems with their layer
-- leaves one. Only the maintainers see it (scripts/moderate_submission.py show); no public query selects it
-- (submissions-sql.ts names its columns), and it is never in the catalog, API, MCP or downloads. NULL: not given, or deleted
-- (the hourly CI housekeeping clears it 12 months after created_at).
ALTER TABLE submissions ADD COLUMN contact_email TEXT;
