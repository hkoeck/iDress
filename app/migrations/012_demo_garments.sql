-- Marks garments that come from the bundled demo set (used in the demo data set).
ALTER TABLE garment ADD COLUMN demo INTEGER NOT NULL DEFAULT 0;
