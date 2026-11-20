"""iDress — FastAPI backend that also serves the PWA.

Wardrobe capture, the day screen with an overridable dress-code level, and
outfit suggestions. The calendar is mocked; outfit composition is heuristic.
"""

import datetime as dt
import json
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Body, FastAPI, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from . import context, db
from .config import get_settings
from .extract import get_extractor
from .images import process_upload
from .models import ContextPatch, GarmentAttributes, GarmentPatch

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

JSON_FIELDS = {"colors", "materials", "season_tags"}



MAX_ATTEMPTS = 3

# ---------------------------------------------------------------- job worker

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
    starting the thread.
    """
    count = 0
    while (job := _claim_next_job()) is not None:
        _run_job(job)
        count += 1
    return count


def _worker_loop() -> None:
    """Poll the job table. One user, jobs of a few seconds: no Celery needed."""
    while True:
        try:
            if process_pending_jobs() == 0:
                time.sleep(0.5)
        except Exception:  # noqa: BLE001 - the worker must never die
            time.sleep(2)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    db.requeue_interrupted_jobs()
    if get_settings().run_worker:
        threading.Thread(target=_worker_loop, daemon=True, name="idress-worker").start()
    yield


def _enqueue_extraction(garment_id: int, lang: str = "de") -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO job (kind, payload) VALUES ('extract_attributes', ?)",
            (db.dumps({"garment_id": garment_id, "lang": lang}),),
        )


app = FastAPI(title="iDress", docs_url="/api/docs", lifespan=lifespan)


# ------------------------------------------------------------------- wardrobe

@app.get("/api/health")
def health() -> dict:
    with db.connect() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM garment").fetchone()["n"]
    return {"status": "ok", "garments": count, "extractor": get_extractor().name}


@app.post("/api/garments", status_code=202)
async def create_garment(
    photo: UploadFile, lang: str = Query("de", pattern="^(de|en)$")
) -> dict:
    raw = await photo.read()
    if not raw:
        raise HTTPException(400, "empty upload")

    try:
        full_name, thumb_name = process_upload(raw, db.photo_dir())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(415, f"image not readable: {type(exc).__name__}") from exc

    with db.connect() as conn:
        cursor = conn.execute(
            "INSERT INTO garment (photo_path, thumb_path) VALUES (?, ?)",
            (full_name, thumb_name),
        )
        garment_id = cursor.lastrowid

    # 202 + job: the user photographs 30 items in a row and does not wait for
    # the attribute extraction after each photo.
    _enqueue_extraction(garment_id, lang)
    return {"id": garment_id, "extract_state": "pending"}


@app.get("/api/garments")
def list_garments(
    category: str | None = None,
    status: str | None = None,
    unconfirmed: bool = False,
    q: str | None = None,
) -> dict:
    sql = "SELECT * FROM garment WHERE 1 = 1"
    params: list = []
    if category:
        sql += " AND category = ?"
        params.append(category)
    if status:
        sql += " AND status = ?"
        params.append(status)
    if unconfirmed:
        sql += " AND confirmed_at IS NULL AND extract_state = 'done'"
    if q:
        sql += " AND (subcategory LIKE ? OR user_notes LIKE ? OR colors LIKE ?)"
        params.extend([f"%{q}%"] * 3)
    sql += " ORDER BY id DESC"

    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        pending = conn.execute(
            "SELECT COUNT(*) AS n FROM garment WHERE extract_state = 'pending'"
        ).fetchone()["n"]
        unreviewed = conn.execute(
            "SELECT COUNT(*) AS n FROM garment"
            " WHERE confirmed_at IS NULL AND extract_state = 'done'"
        ).fetchone()["n"]

    return {
        "items": [db.row_to_dict(row) for row in rows],
        "pending": pending,
        "unreviewed": unreviewed,
    }


@app.get("/api/garments/{garment_id}")
def get_garment(garment_id: int) -> dict:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM garment WHERE id = ?", (garment_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "unknown garment")
    return db.row_to_dict(row)


@app.patch("/api/garments/{garment_id}")
def update_garment(garment_id: int, patch: GarmentPatch) -> dict:
    assignments, params = [], []
    for field, value in patch.model_dump(mode="json", exclude_unset=True).items():
        if field == "confirm":
            continue
        assignments.append(f"{field} = ?")
        if field in JSON_FIELDS:
            params.append(db.dumps(value))
        else:
            params.append(int(value) if isinstance(value, bool) else value)

    if patch.confirm:
        assignments.append("confirmed_at = datetime('now')")

    if not assignments:
        raise HTTPException(400, "no editable fields in the request")

    assignments.append("updated_at = datetime('now')")
    params.append(garment_id)

    with db.connect() as conn:
        cursor = conn.execute(
            f"UPDATE garment SET {', '.join(assignments)} WHERE id = ?", params
        )
        if cursor.rowcount == 0:
            raise HTTPException(404, "unknown garment")
        row = conn.execute("SELECT * FROM garment WHERE id = ?", (garment_id,)).fetchone()
    return db.row_to_dict(row)


@app.delete("/api/garments/{garment_id}", status_code=204)
def delete_garment(garment_id: int) -> None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT photo_path, thumb_path FROM garment WHERE id = ?", (garment_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "unknown garment")
        conn.execute("DELETE FROM garment WHERE id = ?", (garment_id,))

    for name in (row["photo_path"], row["thumb_path"]):
        if name:
            (db.photo_dir() / name).unlink(missing_ok=True)


@app.post("/api/garments/{garment_id}/reprocess", status_code=202)
def reprocess_garment(
    garment_id: int, lang: str = Query("de", pattern="^(de|en)$")
) -> dict:
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM garment WHERE id = ?", (garment_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "unknown garment")
        conn.execute(
            "UPDATE garment SET extract_state = 'pending' WHERE id = ?", (garment_id,)
        )
    _enqueue_extraction(garment_id, lang)
    return {"id": garment_id, "extract_state": "pending"}


@app.get("/api/garments/{garment_id}/photo")
def garment_photo(garment_id: int, size: str = Query("thumb", pattern="^(thumb|full)$")):
    with db.connect() as conn:
        row = conn.execute(
            "SELECT photo_path, thumb_path FROM garment WHERE id = ?", (garment_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "unknown garment")

    name = row["thumb_path"] if size == "thumb" else row["photo_path"]
    path = db.photo_dir() / (name or "")
    if not name or not path.is_file():
        raise HTTPException(404, "photo missing")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


# ---------------------------------------------------------------- day context

WEATHER_MAX_AGE = "-1 hour"


def _refresh_weather(conn, date: dt.date, row) -> None:
    """Fetch weather when none is stored, or when it is stale and the day is not over.

    Past days keep their snapshot. A failed fetch stores nothing.
    """
    if row["weather_json"] is not None:
        if date < dt.date.today():
            return
        stale = conn.execute(
            "SELECT weather_fetched_at IS NULL OR weather_fetched_at < datetime('now', ?)"
            " FROM day_context WHERE date = ?",
            (WEATHER_MAX_AGE, date.isoformat()),
        ).fetchone()[0]
        if not stale:
            return
    try:
        weather = context.fetch_weather(date)
    except Exception:  # noqa: BLE001 - offline: keep what is stored, if anything
        return
    conn.execute(
        "UPDATE day_context SET weather_json = ?, weather_fetched_at = datetime('now')"
        " WHERE date = ?",
        (db.dumps(weather), date.isoformat()),
    )


def _load_context(date: dt.date) -> dict:
    events = context.MOCK_EVENTS if date.weekday() < 5 else []
    derived, reason_key, reason_args = context.derive_formality(date, events)

    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO day_context (date, derived_formality, derived_reason,"
            " derived_reason_args, chosen_formality) VALUES (?, ?, ?, ?, ?)",
            (date.isoformat(), derived, reason_key, db.dumps(reason_args), derived),
        )
        query = "SELECT * FROM day_context WHERE date = ?"
        _refresh_weather(conn, date, conn.execute(query, (date.isoformat(),)).fetchone())
        row = conn.execute(query, (date.isoformat(),)).fetchone()

    stored = db.row_to_dict(row)
    weather = stored["weather_json"] or dict(context.MOCK_WEATHER)
    weather["icon"] = context.weather_icon(weather["weather_code"])
    stored["weather_json"] = weather
    stored.pop("weather_fetched_at", None)
    stored["season"] = context.season_for(date)
    stored["events"] = events
    stored["formality_levels"] = context.FORMALITY_LEVELS
    return stored


@app.get("/api/context")
def get_context(date: str | None = None) -> dict:
    target = dt.date.fromisoformat(date) if date else dt.date.today()
    return _load_context(target)


@app.patch("/api/context")
def override_context(patch: ContextPatch) -> dict:
    target = patch.date or dt.date.today()
    level = patch.chosen_formality

    _load_context(target)  # makes sure the row exists
    with db.connect() as conn:
        # derived_formality stays untouched: the difference to chosen_formality
        # is the learning signal (plan §6.1).
        conn.execute(
            "UPDATE day_context SET chosen_formality = ?,"
            " overridden_at = CASE WHEN ? = derived_formality THEN NULL"
            " ELSE datetime('now') END WHERE date = ?",
            (level, level, target.isoformat()),
        )
    return _load_context(target)


# ---------------------------------------------------------------- suggestions

def _candidate_filter(garments: list[dict], ctx: dict) -> list[dict]:
    """Stage 1 from plan §7: hard rules in Python, not in the model."""
    weather = ctx["weather_json"]
    level = ctx["chosen_formality"]
    temp = (weather["temp_min"] + weather["temp_max"]) / 2
    wet = weather["precip_probability"] >= 40 or weather["precipitation"] >= 1.0

    # Target temperature -> warmth window. Coarse but deterministic.
    if temp >= 24:
        window = {1, 2}
    elif temp >= 17:
        window = {1, 2, 3}
    elif temp >= 10:
        window = {2, 3, 4}
    elif temp >= 3:
        window = {3, 4, 5}
    else:
        window = {4, 5}

    season = ctx["season"]
    out = []
    for garment in garments:
        if garment["status"] != "active" or garment["extract_state"] != "done":
            continue
        if garment["warmth"] not in window:
            continue
        # Formality: allows one level below and any level above (see roadmap 3.1).
        if garment["formality"] is None or garment["formality"] < level - 1:
            continue
        if wet and garment["category"] == "shoes" and not garment["water_resistant"]:
            continue
        # Season is a soft hint, not an exclusion (plan §7): it only lowers the
        # ranking of items tagged for other seasons.
        tags = garment["season_tags"] or []
        garment["_season_fit"] = (not tags) or (season in tags)
        out.append(garment)
    return out


def _compose(candidates: list[dict], level: int) -> list[dict]:
    """Heuristic composition. Gemini takes this over in roadmap step 3.2."""
    by_category: dict[str, list[dict]] = {}
    for garment in candidates:
        by_category.setdefault(garment["category"], []).append(garment)

    for items in by_category.values():
        items.sort(
            key=lambda g: (
                not g["_season_fit"],
                abs((g["formality"] or 3) - level),
                g["wear_count"],
            )
        )

    outfits = []
    for index in range(min(3, max((len(v) for v in by_category.values()), default=0))):
        picked = []
        for role in ("top", "bottom", "outer", "shoes"):
            options = by_category.get(role, [])
            if options:
                picked.append({"role": role, **options[index % len(options)]})
        if len(picked) >= 2:
            outfits.append(
                {
                    "items": picked,
                    "rationale_key": "outfit.draft_rationale",
                }
            )
    return outfits


@app.post("/api/suggestions")
def suggest(payload: dict = Body(default={})) -> dict:
    target = dt.date.fromisoformat(payload["date"]) if payload.get("date") else dt.date.today()
    ctx = _load_context(target)

    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM garment").fetchall()
    garments = [db.row_to_dict(row) for row in rows]

    candidates = _candidate_filter(garments, ctx)
    return {
        "date": target.isoformat(),
        "chosen_formality": ctx["chosen_formality"],
        "wardrobe_size": len(garments),
        "candidate_count": len(candidates),
        "outfits": _compose(candidates, ctx["chosen_formality"]),
    }


# ----------------------------------------------------------------- PWA assets

@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
def service_worker() -> FileResponse:
    # The service worker must be served from the root, or its scope is too narrow.
    return FileResponse(
        STATIC_DIR / "sw.js", media_type="application/javascript",
        headers={"Cache-Control": "no-cache"},
    )


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
