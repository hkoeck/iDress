-- What the user did with a suggested outfit. One row per day and garment set;
-- a new decision on the same outfit replaces the old one.
CREATE TABLE IF NOT EXISTS suggestion (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  date        TEXT NOT NULL,
  outfit_key  TEXT NOT NULL,          -- sorted garment ids, e.g. "3,7,12,20"
  garment_ids TEXT NOT NULL,          -- JSON list in outfit order
  rationale   TEXT,
  source      TEXT,
  decision    TEXT NOT NULL CHECK (decision IN ('accepted', 'rejected', 'worn')),
  comment     TEXT,
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (date, outfit_key)
);
CREATE INDEX IF NOT EXISTS idx_suggestion_created ON suggestion(created_at);
