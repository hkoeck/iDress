-- Hints about missing pieces the person does not want to see: JSON list of the
-- keys from app/gaps.py.
ALTER TABLE person ADD COLUMN hidden_gaps TEXT NOT NULL DEFAULT '[]';
