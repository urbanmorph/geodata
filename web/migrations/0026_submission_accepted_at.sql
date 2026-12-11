-- When a submission was accepted (scripts/moderate_submission.py sets it). The hourly CI gate in
-- .github/workflows/ci.yml rebuilds the site for accepts in the last 70 minutes; it looked at
-- created_at, which never matched once every submission was created pending and accepted later
-- (#173). NULL for submissions accepted before this column existed.
ALTER TABLE submissions ADD COLUMN accepted_at TEXT;
