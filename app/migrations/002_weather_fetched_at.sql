-- When the stored weather was fetched, so it can be refreshed after an hour.
ALTER TABLE day_context ADD COLUMN weather_fetched_at TEXT;
UPDATE day_context SET weather_fetched_at = datetime('now') WHERE weather_json IS NOT NULL;
