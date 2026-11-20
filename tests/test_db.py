import sqlite3

from app import db
from app.main import MAX_ATTEMPTS, process_pending_jobs
from tests.conftest import upload


def latest_version() -> int:
    return db.migrations()[-1][0]


def user_version(path) -> int:
    with sqlite3.connect(path) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def test_migrations_are_numbered_without_gaps():
    numbers = [number for number, _ in db.migrations()]
    assert numbers == list(range(1, len(numbers) + 1))


def test_fresh_database_ends_at_latest_version(isolated_settings):
    assert db.init() == latest_version()
    assert user_version(isolated_settings.db_path) == latest_version()
    # Running it again changes nothing.
    assert db.init() == latest_version()


def test_draft_database_is_adopted(isolated_settings):
    # A draft database: tables exist, user_version is still 0.
    isolated_settings.data_dir.mkdir(parents=True)
    initial = db.migrations()[0][1].read_text()
    with sqlite3.connect(isolated_settings.db_path) as conn:
        conn.executescript(initial)
        conn.execute("INSERT INTO garment (category) VALUES ('top')")
    assert user_version(isolated_settings.db_path) == 0

    assert db.init() == latest_version()
    with db.connect() as conn:
        assert conn.execute("SELECT category FROM garment").fetchone()[0] == "top"


def test_running_job_is_requeued_on_startup(isolated_settings, weather_calls):
    from fastapi.testclient import TestClient

    from app.main import app

    db.init()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO job (kind, payload, status, attempts)"
            " VALUES ('extract_attributes', '{}', 'running', 1)"
        )

    with TestClient(app), db.connect() as conn:
        assert conn.execute("SELECT status FROM job").fetchone()[0] == "queued"


def test_failing_job_stops_after_max_attempts(client, monkeypatch):
    from app import main

    calls = []

    class Broken:
        name = "broken"

        def extract(self, *args):
            calls.append(1)
            raise RuntimeError("model down")

    monkeypatch.setattr(main, "get_extractor", lambda: Broken())
    upload(client)
    process_pending_jobs()

    assert len(calls) == MAX_ATTEMPTS == 3
    with db.connect() as conn:
        job = conn.execute("SELECT status, attempts FROM job").fetchone()
    assert (job["status"], job["attempts"]) == ("error", 3)
