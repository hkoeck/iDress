-- The outfits shown for a day, dress-code level and language, so reopening the
-- app (or tapping a morning notification) shows the same suggestions until the
-- user asks for new ones.
CREATE TABLE IF NOT EXISTS suggestion_set (
  date       TEXT NOT NULL,
  level      INTEGER NOT NULL,
  lang       TEXT NOT NULL,
  source     TEXT NOT NULL,
  outfits    TEXT NOT NULL,   -- JSON: [{garment_ids, rationale | rationale_key}]
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (date, level, lang)
);
