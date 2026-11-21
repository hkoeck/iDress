-- Personal style (JSON, see app/models.py StyleProfile) and favourite garments.
ALTER TABLE person ADD COLUMN style TEXT NOT NULL DEFAULT '{}';
ALTER TABLE garment ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0;
