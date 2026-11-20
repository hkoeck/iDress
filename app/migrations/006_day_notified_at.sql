-- When the morning notification for the day went out; claimed atomically so a
-- restart or a second process never sends twice.
ALTER TABLE day_context ADD COLUMN notified_at TEXT;
