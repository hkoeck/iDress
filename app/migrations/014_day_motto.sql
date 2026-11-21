-- A person's motto for a day. Stored suggestions remember the motto they were
-- composed for, so a changed motto composes new ones.
ALTER TABLE day_context ADD COLUMN motto TEXT NOT NULL DEFAULT '';
ALTER TABLE suggestion_set ADD COLUMN motto TEXT NOT NULL DEFAULT '';
