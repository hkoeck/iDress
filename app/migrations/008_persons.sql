-- Profiles. Every garment belongs to exactly one person; dress code,
-- suggestions, feedback and push subscriptions are per person. Weather is per
-- household and moves into its own table.

CREATE TABLE person (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL UNIQUE,
  color       TEXT NOT NULL DEFAULT '#9c6b4e',
  temp_offset REAL NOT NULL DEFAULT 0,      -- > 0: gets cold easily
  morning_at  TEXT,                         -- "HH:MM" local time; NULL = no notification
  rest_days   INTEGER NOT NULL DEFAULT 2,
  lang        TEXT NOT NULL DEFAULT 'de',
  remote_user TEXT UNIQUE,                  -- Authelia user name that selects this person
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Existing data needs an owner; the app renames this placeholder at startup
-- when IDRESS_PERSONS is set.
INSERT INTO person (name)
SELECT 'Me' WHERE EXISTS (SELECT 1 FROM garment) OR EXISTS (SELECT 1 FROM day_context)
               OR EXISTS (SELECT 1 FROM push_subscription) OR EXISTS (SELECT 1 FROM suggestion);

ALTER TABLE garment ADD COLUMN owner_id INTEGER REFERENCES person(id);
UPDATE garment SET owner_id = (SELECT MIN(id) FROM person);
CREATE INDEX idx_garment_owner ON garment(owner_id);

CREATE TABLE weather (
  date       TEXT PRIMARY KEY,
  data       TEXT NOT NULL,
  fetched_at TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO weather (date, data, fetched_at)
SELECT date, weather_json, COALESCE(weather_fetched_at, datetime('now'))
FROM day_context WHERE weather_json IS NOT NULL;

CREATE TABLE day_context_new (
  date                TEXT NOT NULL,
  person_id           INTEGER NOT NULL REFERENCES person(id),
  derived_formality   INTEGER,
  derived_reason      TEXT,
  derived_reason_args TEXT,
  chosen_formality    INTEGER,
  overridden_at       TEXT,
  notified_at         TEXT,
  PRIMARY KEY (date, person_id)
);
INSERT INTO day_context_new
SELECT date, (SELECT MIN(id) FROM person), derived_formality, derived_reason,
       derived_reason_args, chosen_formality, overridden_at, notified_at
FROM day_context;
DROP TABLE day_context;
ALTER TABLE day_context_new RENAME TO day_context;

CREATE TABLE suggestion_new (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id   INTEGER NOT NULL REFERENCES person(id),
  date        TEXT NOT NULL,
  outfit_key  TEXT NOT NULL,
  garment_ids TEXT NOT NULL,
  rationale   TEXT,
  source      TEXT,
  decision    TEXT NOT NULL CHECK (decision IN ('accepted', 'rejected', 'worn')),
  comment     TEXT,
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (person_id, date, outfit_key)
);
INSERT INTO suggestion_new (id, person_id, date, outfit_key, garment_ids, rationale, source,
                            decision, comment, created_at)
SELECT id, (SELECT MIN(id) FROM person), date, outfit_key, garment_ids, rationale, source,
       decision, comment, created_at
FROM suggestion;
DROP TABLE suggestion;
ALTER TABLE suggestion_new RENAME TO suggestion;
CREATE INDEX idx_suggestion_person ON suggestion(person_id, created_at);

-- A cache of shown outfits; rebuilt on demand, so old rows are simply dropped.
DROP TABLE suggestion_set;
CREATE TABLE suggestion_set (
  person_id  INTEGER NOT NULL REFERENCES person(id),
  date       TEXT NOT NULL,
  level      INTEGER NOT NULL,
  lang       TEXT NOT NULL,
  source     TEXT NOT NULL,
  outfits    TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (person_id, date, level, lang)
);

ALTER TABLE push_subscription ADD COLUMN person_id INTEGER REFERENCES person(id);
UPDATE push_subscription SET person_id = (SELECT MIN(id) FROM person);
