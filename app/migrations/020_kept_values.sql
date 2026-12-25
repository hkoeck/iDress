-- What the wearer kept as it is in the second look (app/check.py), as JSON:
-- {"warmth": 2} = the proposal 2 was declined, {"duplicate": true} = owned twice.
ALTER TABLE garment ADD COLUMN kept TEXT NOT NULL DEFAULT '{}';
