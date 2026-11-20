-- Retries wait: a failed job is not picked up again before run_after.
ALTER TABLE job ADD COLUMN run_after TEXT;
