-- An append-only record of every look that was composed or edited, for quality
-- checks (scripts/eval_suggestions.py). Each garment is stored with the attributes
-- it had then. Rows taken over from suggestion_set have event 'imported' and no
-- conditions, items or dropped proposals.
CREATE TABLE suggestion_log (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  event      TEXT NOT NULL CHECK (event IN ('composed', 'around', 'edited', 'imported')),
  person_id  INTEGER NOT NULL REFERENCES person(id),
  date       TEXT NOT NULL,
  level      INTEGER NOT NULL,
  source     TEXT NOT NULL,
  motto      TEXT NOT NULL DEFAULT '',
  conditions TEXT,            -- JSON: the Conditions the rules used
  weather    TEXT,            -- JSON
  shown      TEXT,            -- JSON: ids the model chose from; NULL for the fake composer
  outfits    TEXT NOT NULL,   -- JSON: [{headline, rationale, items: [...]}]
  dropped    TEXT NOT NULL DEFAULT '[]',  -- JSON: [{garment_ids, reason}]
  version    TEXT,            -- app version
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_suggestion_log_day ON suggestion_log(person_id, date);

INSERT INTO suggestion_log (event, person_id, date, level, source, motto, weather, outfits,
                            created_at)
SELECT 'imported', s.person_id, s.date, s.level, s.source, s.motto,
       (SELECT data FROM weather w WHERE w.date = s.date), s.outfits, s.created_at
FROM suggestion_set s ORDER BY s.created_at;

-- One set per day and level. The language was part of the key, so two devices in
-- different languages showed the same person different looks. The set in the
-- profile's language stays, else the latest; all of them are in the log.
CREATE TABLE suggestion_set_new (
  person_id  INTEGER NOT NULL REFERENCES person(id),
  date       TEXT NOT NULL,
  level      INTEGER NOT NULL,
  source     TEXT NOT NULL,
  outfits    TEXT NOT NULL,   -- JSON: [{garment_ids, headline, rationale | rationale_key}]
  motto      TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (person_id, date, level)
);
INSERT INTO suggestion_set_new (person_id, date, level, source, outfits, motto, created_at)
SELECT person_id, date, level, source, outfits, motto, created_at FROM (
  SELECT s.*, ROW_NUMBER() OVER (
    PARTITION BY s.person_id, s.date, s.level
    ORDER BY s.lang = p.lang DESC, s.created_at DESC) AS place
  FROM suggestion_set s JOIN person p ON p.id = s.person_id)
WHERE place = 1;
DROP TABLE suggestion_set;
ALTER TABLE suggestion_set_new RENAME TO suggestion_set;
