-- Why a look was rejected: JSON list of reason keys (REJECT_REASONS in
-- app/models.py), and for the reason "piece" the garment the wearer pointed at.
ALTER TABLE suggestion ADD COLUMN reasons TEXT NOT NULL DEFAULT '[]';
ALTER TABLE suggestion ADD COLUMN piece_id INTEGER;
