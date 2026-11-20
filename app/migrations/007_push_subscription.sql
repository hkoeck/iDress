-- Web Push subscriptions, one per browser or installed PWA.
CREATE TABLE IF NOT EXISTS push_subscription (
  endpoint   TEXT PRIMARY KEY,
  p256dh     TEXT NOT NULL,
  auth       TEXT NOT NULL,
  user_agent TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
