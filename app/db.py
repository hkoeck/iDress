"""SQLite access.

stdlib `sqlite3` on purpose: a single user, a handful of tables, and SQLite
for good (see the decision in DESIGN.md).
"""

import contextlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from .config import get_settings

JSON_COLUMNS = {
    "colors", "materials", "season_tags", "gemini_raw",
    "weather_json", "payload", "derived_reason_args", "kept",
}

IntegrityError = sqlite3.IntegrityError

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


# Which data set requests and jobs work on: the real one ("main") or the demo
# world in <data>/demo. Set per request by the middleware in main.py.
DATASETS = ("main", "demo")
_dataset: ContextVar[str] = ContextVar("dataset", default="main")


def current_dataset() -> str:
    return _dataset.get()


@contextmanager
def use_dataset(name: str) -> Iterator[None]:
    if name not in DATASETS:
        raise ValueError(name)
    token = _dataset.set(name)
    try:
        yield
    finally:
        _dataset.reset(token)


def data_root(name: str | None = None) -> Path:
    base = get_settings().data_dir
    return base / "demo" if (name or current_dataset()) == "demo" else base


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """A connection that commits on success, rolls back on error, and is closed."""
    root = data_root()
    (root / "photos").mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(root / "idress.db", timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def photo_dir() -> Path:
    return data_root() / "photos"


def migrations() -> list[tuple[int, Path]]:
    """Numbered SQL files (`NNN_name.sql`) in order."""
    files = sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql"))
    return [(int(path.name[:3]), path) for path in files]


def init() -> int:
    """Apply pending migrations; returns the resulting schema version."""
    with connect() as conn:
        # WAL is stored in the database file, so setting it once is enough.
        # Readers then do not block the writer (the job worker writes while
        # requests are served).
        conn.execute("PRAGMA journal_mode=WAL")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        for number, path in migrations():
            if number > version:
                # executescript commits first; each file plus its version bump
                # runs as one transaction.
                conn.executescript(
                    f"BEGIN;\n{path.read_text()}\nPRAGMA user_version = {number};\nCOMMIT;"
                )
                version = number
        return version


def requeue_interrupted_jobs() -> int:
    """Jobs left `running` by a restart go back to the queue."""
    with connect() as conn:
        return conn.execute(
            "UPDATE job SET status = 'queued', updated_at = datetime('now')"
            " WHERE status = 'running'"
        ).rowcount


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    out = {}
    for key in row.keys():  # noqa: SIM118 - iterating a sqlite3.Row yields values
        value = row[key]
        if key in JSON_COLUMNS and isinstance(value, str):
            with contextlib.suppress(json.JSONDecodeError):
                value = json.loads(value)
        if key in {"water_resistant", "layerable", "favorite"}:
            value = bool(value)
        out[key] = value
    return out


def dumps(value) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)
