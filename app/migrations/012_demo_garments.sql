-- Garments loaded from the bundled demo wardrobe, so they can be removed in one go.
ALTER TABLE garment ADD COLUMN demo INTEGER NOT NULL DEFAULT 0;
