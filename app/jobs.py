"""Background jobs: attribute extraction after an upload.

A job table in SQLite and one worker thread; one household, jobs of a few
seconds, no Celery needed.
"""

import json
import time

import httpx
from pydantic import ValidationError

from . import db, gemini_key
from .config import get_settings
from .extract import get_extractor
from .models import GarmentAttributes

MAX_ATTEMPTS = 3


def _run_extraction(job_id: int, garment_id: int, lang: str = "de") -> None:
    extractor = get_extractor()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT photo_path FROM garment WHERE id = ?", (garment_id,)
        ).fetchone()
    if row is None or not row["photo_path"]:
        raise RuntimeError(f"garment {garment_id} has no photo")

    path = db.photo_dir() / row["photo_path"]
    result = extractor.extract(path, path.read_bytes(), lang)

    try:
        attrs = GarmentAttributes.model_validate(result).model_dump(mode="json")
    except ValidationError as exc:
        # Keep the raw output for debugging; the attributes stay untouched.
        with db.connect() as conn:
            conn.execute(
                "UPDATE garment SET gemini_raw = ? WHERE id = ?", (db.dumps(result), garment_id)
            )
        problems = "; ".join(
            f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in exc.errors()
        )
        raise ValueError(f"invalid extractor output: {problems}") from None

    with db.connect() as conn:
        conn.execute(
            """UPDATE garment SET
                 category = ?, subcategory = ?, colors = ?, pattern = ?, materials = ?,
                 warmth = ?, formality = ?, water_resistant = ?, layerable = ?,
                 season_tags = ?, gemini_raw = ?, extract_state = 'done',
                 updated_at = datetime('now')
               WHERE id = ?""",
            (
                attrs["category"], attrs["subcategory"], db.dumps(attrs["colors"]),
                attrs["pattern"], db.dumps(attrs["materials"]), attrs["warmth"],
                attrs["formality"], int(attrs["water_resistant"]), int(attrs["layerable"]),
                db.dumps(attrs["season_tags"]), db.dumps(result), garment_id,
            ),
        )
        conn.execute(
            "UPDATE job SET status = 'done', updated_at = datetime('now') WHERE id = ?",
            (job_id,),
        )


def _claim_next_job():
    with db.connect() as conn:
        job = conn.execute(
            "SELECT * FROM job WHERE status = 'queued'"
            " AND (run_after IS NULL OR run_after <= datetime('now'))"
            " ORDER BY id LIMIT 1"
        ).fetchone()
        if job is not None:
            conn.execute(
                "UPDATE job SET status = 'running', attempts = attempts + 1,"
                " updated_at = datetime('now') WHERE id = ?",
                (job["id"],),
            )
            # Re-read so `attempts` includes this run.
            job = conn.execute("SELECT * FROM job WHERE id = ?", (job["id"],)).fetchone()
    return job


def _retryable(exc: Exception) -> bool:
    """Client errors other than rate limiting will not get better by waiting."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 429 or code >= 500
    return True


def _rate_limited(exc: Exception) -> bool:
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429


def _fail_job(job, exc: Exception, payload: dict) -> None:
    base = get_settings().retry_base_s
    if _rate_limited(exc):
        # The per-minute quota is full; not the job's fault, so this run does
        # not count as an attempt. A whole scan session can hit this.
        exhausted, attempts, delay = False, job["attempts"] - 1, base * 3
    else:
        exhausted = job["attempts"] >= MAX_ATTEMPTS or not _retryable(exc)
        # Back off 1x, 4x, 16x the base delay (10 s by default).
        attempts, delay = job["attempts"], base * 4 ** (job["attempts"] - 1)
    with db.connect() as conn:
        conn.execute(
            "UPDATE job SET status = ?, attempts = ?, last_error = ?,"
            " updated_at = datetime('now'), run_after = datetime('now', ?) WHERE id = ?",
            ("error" if exhausted else "queued", attempts, f"{type(exc).__name__}: {exc}",
             f"+{delay} seconds", job["id"]),
        )
        if exhausted and job["kind"] == "extract_attributes":
            conn.execute(
                "UPDATE garment SET extract_state = 'error' WHERE id = ?",
                (payload.get("garment_id"),),
            )


def _run_job(job) -> None:
    payload = json.loads(job["payload"] or "{}")
    try:
        if job["kind"] == "extract_attributes":
            _run_extraction(job["id"], payload["garment_id"], payload.get("lang", "de"))
        else:
            raise RuntimeError(f"unknown job kind {job['kind']}")
    except Exception as exc:  # noqa: BLE001
        _fail_job(job, exc, payload)


def process_pending_jobs() -> int:
    """Run queued jobs until none are left; returns how many ran.

    The worker thread uses this, and tests call it directly instead of
    starting the thread. Without a Gemini key the jobs wait untouched until one
    is saved in the app.
    """
    if (get_settings().extractor == "gemini" and gemini_key.current() is None
            and not gemini_key.stand_in()):
        return 0
    count = 0
    while (job := _claim_next_job()) is not None:
        _run_job(job)
        count += 1
    return count


def worker_loop() -> None:
    """Poll the job tables of the real data and, once it exists, the demo world."""
    while True:
        try:
            ran = 0
            for name in db.DATASETS:
                if name == "demo" and not (db.data_root("demo") / "idress.db").exists():
                    continue
                with db.use_dataset(name):
                    ran += process_pending_jobs()
            if ran == 0:
                time.sleep(0.5)
        except Exception:  # noqa: BLE001 - the worker must never die
            time.sleep(2)


def enqueue_extraction(garment_id: int, lang: str = "de") -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO job (kind, payload) VALUES ('extract_attributes', ?)",
            (db.dumps({"garment_id": garment_id, "lang": lang}),),
        )
