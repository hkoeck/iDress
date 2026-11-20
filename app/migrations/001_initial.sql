-- Initial schema, identical to the draft's. Uses IF NOT EXISTS so a draft
-- database (user_version 0, tables already there) is adopted as version 1.
CREATE TABLE IF NOT EXISTS garment (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at      TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at      TEXT NOT NULL DEFAULT (datetime('now')),
  photo_path      TEXT,
  thumb_path      TEXT,
  category        TEXT,
  subcategory     TEXT,
  colors          TEXT,
  pattern         TEXT,
  materials       TEXT,
  warmth          INTEGER,
  formality       INTEGER,
  water_resistant INTEGER DEFAULT 0,
  layerable       INTEGER DEFAULT 0,
  season_tags     TEXT,
  status          TEXT NOT NULL DEFAULT 'active',
  last_worn_at    TEXT,
  wear_count      INTEGER NOT NULL DEFAULT 0,
  user_notes      TEXT,
  gemini_raw      TEXT,
  confirmed_at    TEXT,
  extract_state   TEXT NOT NULL DEFAULT 'pending'
);

CREATE TABLE IF NOT EXISTS job (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  kind       TEXT NOT NULL,
  payload    TEXT,
  status     TEXT NOT NULL DEFAULT 'queued',
  attempts   INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS day_context (
  date              TEXT PRIMARY KEY,
  weather_json      TEXT,
  derived_formality INTEGER,
  derived_reason    TEXT,
  derived_reason_args TEXT,
  chosen_formality  INTEGER,
  overridden_at     TEXT
);

CREATE INDEX IF NOT EXISTS idx_job_status ON job(status);
CREATE INDEX IF NOT EXISTS idx_garment_status ON garment(status);
