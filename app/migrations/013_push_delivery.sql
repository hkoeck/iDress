-- Morning push is tracked per device, so a retry reaches only the devices that
-- did not get it. Days already notified count as delivered to current devices.
CREATE TABLE push_delivery (
  date         TEXT NOT NULL,
  person_id    INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
  endpoint     TEXT NOT NULL,
  delivered_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (date, person_id, endpoint)
);

INSERT OR IGNORE INTO push_delivery (date, person_id, endpoint)
SELECT d.date, d.person_id, s.endpoint
  FROM day_context d JOIN push_subscription s ON s.person_id = d.person_id
 WHERE d.notified_at IS NOT NULL AND d.date >= date('now', 'localtime', '-1 day');

-- A slot that started before the time was last changed is not caught up.
ALTER TABLE person ADD COLUMN morning_changed_at TEXT;
