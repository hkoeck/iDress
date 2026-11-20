"""SQLite-Zugriff für den Draft.

Bewusst stdlib `sqlite3` statt SQLAlchemy: der Draft hat drei Tabellen und soll
ohne Migrationsschritt laufen. Die Produktivfassung nutzt laut
IMPLEMENTATION_PLAN.md SQLAlchemy + Alembic.
"""

import contextlib
import json
import sqlite3
from pathlib import Path

from .config import get_settings

JSON_COLUMNS = {
    "colors", "materials", "season_tags", "gemini_raw",
    "weather_json", "payload", "derived_reason_args",
}

SCHEMA = """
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
"""


def connect() -> sqlite3.Connection:
    settings = get_settings()
    settings.photo_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    # WAL: Leser blockieren den Schreiber nicht — relevant, weil der Job-Worker
    # parallel zu HTTP-Requests schreibt.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def photo_dir() -> Path:
    return get_settings().photo_dir


def init() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    out = {}
    for key in row.keys():  # noqa: SIM118 - iterating a sqlite3.Row yields values
        value = row[key]
        if key in JSON_COLUMNS and isinstance(value, str):
            with contextlib.suppress(json.JSONDecodeError):
                value = json.loads(value)
        if key in {"water_resistant", "layerable"}:
            value = bool(value)
        out[key] = value
    return out


def dumps(value) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)
