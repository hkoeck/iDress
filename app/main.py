"""iDress — FastAPI backend that also serves the PWA.

Wardrobe capture, the day screen with an overridable dress-code level, and
outfit suggestions. The calendar is mocked; outfit composition is heuristic.
"""

import datetime as dt
import json
import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Body, FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import context, db, webpush
from . import suggest as suggestions
from .compose import get_composer
from .config import get_settings
from .extract import get_extractor
from .images import process_upload
from .models import ContextPatch, Feedback, GarmentAttributes, GarmentPatch
from .notify import Notification, get_notifier, morning_notification

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
log = logging.getLogger(__name__)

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


# The morning notification is still sent this long after IDRESS_MORNING_AT,
# e.g. when the app was down at that time; later it is skipped for the day.
MORNING_GRACE = dt.timedelta(hours=3)
MORNING_RETRY = dt.timedelta(minutes=5)
_last_morning_failure: dt.datetime | None = None


def morning_due(now: dt.datetime, morning_at: str) -> bool:
    hour, minute = (int(part) for part in morning_at.split(":"))
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return start <= now < start + MORNING_GRACE


def morning_tick(now: dt.datetime | None = None) -> bool:
    """Send today's morning suggestion if it is due and not sent yet."""
    global _last_morning_failure
    settings = get_settings()
    now = now or dt.datetime.now()
    if not settings.morning_at or not morning_due(now, settings.morning_at):
        return False
    if _last_morning_failure and now - _last_morning_failure < MORNING_RETRY:
        return False

    today = now.date()
    _load_context(today)  # makes sure the row exists
    with db.connect() as conn:
        claimed = conn.execute(
            "UPDATE day_context SET notified_at = datetime('now')"
            " WHERE date = ? AND notified_at IS NULL", (today.isoformat(),),
        ).rowcount
    if not claimed:
        return False
    try:
        result = build_suggestions(today, settings.lang)
        get_notifier().send(morning_notification(
            result, result["weather"], settings.lang, settings.public_url))
    except Exception as exc:  # noqa: BLE001 - retry later instead of losing the day
        _last_morning_failure = now
        log.warning("morning notification failed, retrying later: %s", exc)
        with db.connect() as conn:
            conn.execute("UPDATE day_context SET notified_at = NULL WHERE date = ?",
                         (today.isoformat(),))
        return False
    _last_morning_failure = None
    return True


def _morning_loop() -> None:
    while True:
        try:
            morning_tick()
        except Exception:  # noqa: BLE001 - the loop must never die
            log.exception("morning loop")
        time.sleep(30)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    db.requeue_interrupted_jobs()
    if get_settings().run_worker:
        threading.Thread(target=_worker_loop, daemon=True, name="idress-worker").start()
        if get_settings().morning_at:
            threading.Thread(target=_morning_loop, daemon=True, name="idress-morning").start()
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
    settings = get_settings()
    return {"status": "ok", "garments": count, "extractor": get_extractor().name,
            "notifier": settings.notifier, "morning_at": settings.morning_at}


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

@app.post("/api/suggestions")
def suggest(payload: dict = Body(default={})) -> dict:
    target = dt.date.fromisoformat(payload["date"]) if payload.get("date") else dt.date.today()
    lang = payload.get("lang") if payload.get("lang") in ("de", "en") else "de"
    level = payload.get("chosen_formality")
    return build_suggestions(
        target, lang, level if isinstance(level, int) and 1 <= level <= 5 else None,
        refresh=bool(payload.get("refresh")),
    )


def build_suggestions(target: dt.date, lang: str, level: int | None = None,
                      refresh: bool = False) -> dict:
    """The day's outfits as the API returns them; also used by the morning job.

    `level` overrides the stored dress-code level: the UI sends the level it is
    saving right now, so the recompose does not wait for the context PATCH.
    """
    ctx = _load_context(target)
    if level is not None:
        ctx["chosen_formality"] = level
    settings = get_settings()
    cond = suggestions.conditions(ctx, settings.temp_offset)

    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM garment").fetchall()
    garments = [db.row_to_dict(row) for row in rows]

    candidates = suggestions.candidate_filter(
        garments, cond, target.isoformat(), settings.rest_days)
    outfits, source = _day_suggestions(
        target.isoformat(), cond, ctx, lang, garments, candidates, refresh=refresh,
    )
    decisions = _decisions_for(target.isoformat())
    return {
        "date": target.isoformat(),
        "chosen_formality": ctx["chosen_formality"],
        "weather": ctx["weather_json"],
        "wardrobe_size": len(garments),
        "candidate_count": len(candidates),
        "source": source,
        "outfits": [
            {**_public_outfit(outfit),
             **decisions.get(_outfit_key(i["id"] for i in outfit["items"]),
                             {"decision": None, "comment": None})}
            for outfit in outfits
        ],
    }


def _hydrate(stored: list[dict], by_id: dict[int, dict]) -> list[dict] | None:
    """Stored outfits with their current garments, or None if one is gone."""
    outfits = []
    for entry in stored:
        if not all(i in by_id for i in entry["garment_ids"]):
            return None
        items = [{"role": by_id[i]["category"], **by_id[i]} for i in entry["garment_ids"]]
        outfits.append({**{k: v for k, v in entry.items() if k != "garment_ids"},
                        "items": items})
    return outfits


def _dehydrate(outfits: list[dict]) -> list[dict]:
    return [{**{k: v for k, v in o.items() if k != "items"},
             "garment_ids": [item["id"] for item in o["items"]]} for o in outfits]


def _day_suggestions(date: str, cond, ctx: dict, lang: str, garments: list[dict],
                     candidates: list[dict], refresh: bool) -> tuple[list[dict], str]:
    """The day's outfits: stored ones if still valid, otherwise freshly composed.

    Outfits marked as worn that day always come first.
    """
    level = ctx["chosen_formality"]
    candidate_ids = {g["id"]: g for g in candidates}
    with db.connect() as conn:
        row = conn.execute(
            "SELECT source, outfits FROM suggestion_set WHERE date = ? AND level = ?"
            " AND lang = ?", (date, level, lang),
        ).fetchone()
        worn_rows = conn.execute(
            "SELECT garment_ids, rationale FROM suggestion WHERE date = ? AND decision = 'worn'"
            " ORDER BY created_at", (date,),
        ).fetchall()

    outfits = None
    source = "heuristic"
    if row is not None and not refresh:
        outfits = _hydrate(json.loads(row["outfits"]), candidate_ids)
        source = row["source"]
    if outfits is None:
        outfits, source = get_composer().compose(
            candidates, cond, ctx["weather_json"], lang, history=_recent_decisions(),
            refresh=refresh,
        )
        with db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO suggestion_set (date, level, lang, source, outfits)"
                " VALUES (?, ?, ?, ?, ?)",
                (date, level, lang, source, db.dumps(_dehydrate(outfits))),
            )

    # Worn outfits stay visible, whatever the level or a refresh produced.
    all_by_id = {g["id"]: g for g in garments}
    pinned = []
    for worn in worn_rows:
        entry = {"garment_ids": json.loads(worn["garment_ids"])}
        entry["rationale" if worn["rationale"] else "rationale_key"] = (
            worn["rationale"] or "outfit.worn_rationale")
        hydrated = _hydrate([entry], all_by_id)
        if hydrated:
            pinned.extend(hydrated)
    pinned_keys = {_outfit_key(i["id"] for i in o["items"]) for o in pinned}
    rest = [o for o in outfits if _outfit_key(i["id"] for i in o["items"]) not in pinned_keys]
    return pinned + rest, source


def _outfit_key(ids) -> str:
    return ",".join(str(i) for i in sorted(ids))


def _decisions_for(date: str) -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT outfit_key, decision, comment FROM suggestion WHERE date = ?", (date,)
        ).fetchall()
    return {row["outfit_key"]: {"decision": row["decision"], "comment": row["comment"]}
            for row in rows}


HISTORY_SIZE = 8


def _recent_decisions() -> list[dict]:
    """The latest decisions as short summaries, for the composition prompt."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT garment_ids, decision, comment FROM suggestion"
            " ORDER BY created_at DESC, id DESC LIMIT ?", (HISTORY_SIZE,)
        ).fetchall()
        history = []
        for row in rows:
            ids = json.loads(row["garment_ids"])
            marks = ",".join("?" for _ in ids)
            garments = {
                g["id"]: g for g in conn.execute(
                    f"SELECT id, subcategory, colors FROM garment WHERE id IN ({marks})", ids)
            }
            parts = []
            for garment_id in ids:
                garment = garments.get(garment_id)
                if garment is None:
                    continue
                colors = [c["name"] for c in json.loads(garment["colors"] or "[]")]
                parts.append(f"{garment['subcategory']} ({', '.join(colors)})")
            summary = " + ".join(parts)
            if row["comment"]:
                summary += f' — "{row["comment"]}"'
            if parts:
                history.append({"decision": row["decision"], "summary": summary})
    return history


@app.post("/api/suggestions/feedback")
def suggestion_feedback(feedback: Feedback) -> dict:
    date = feedback.date.isoformat()
    key = _outfit_key(feedback.garment_ids)
    with db.connect() as conn:
        unique_ids = sorted(set(feedback.garment_ids))
        marks = ",".join("?" for _ in unique_ids)
        known = conn.execute(
            f"SELECT COUNT(*) FROM garment WHERE id IN ({marks})", unique_ids
        ).fetchone()[0]
        if known != len(unique_ids):
            raise HTTPException(404, "unknown garment in outfit")
        previous = conn.execute(
            "SELECT decision FROM suggestion WHERE date = ? AND outfit_key = ?", (date, key)
        ).fetchone()
        conn.execute(
            "INSERT INTO suggestion (date, outfit_key, garment_ids, rationale, source,"
            " decision, comment) VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (date, outfit_key) DO UPDATE SET decision = excluded.decision,"
            " comment = excluded.comment, created_at = datetime('now')",
            (date, key, db.dumps(feedback.garment_ids), feedback.rationale, feedback.source,
             feedback.decision, feedback.comment),
        )
        was_worn = previous is not None and previous["decision"] == "worn"
        if feedback.decision == "worn" and not was_worn:
            # Count a garment once per day, even if two outfits with it are marked.
            conn.executemany(
                "UPDATE garment SET wear_count = wear_count + 1, last_worn_at = ?,"
                " updated_at = datetime('now') WHERE id = ? AND"
                " (last_worn_at IS NULL OR last_worn_at <> ?)",
                [(date, garment_id, date) for garment_id in feedback.garment_ids],
            )
    return {"date": date, "outfit_key": key, "decision": feedback.decision}


def _public_outfit(outfit: dict) -> dict:
    """Only what the UI needs; no raw model output."""
    keep = ("id", "role", "category", "subcategory", "colors", "warmth", "formality")
    return {
        **{k: v for k, v in outfit.items() if k != "items"},
        "items": [{k: item[k] for k in keep if k in item} for item in outfit["items"]],
    }


# ------------------------------------------------------------------ web push

class PushSubscription(BaseModel):
    endpoint: str = Field(pattern=r"^https://")
    keys: dict[str, str]


@app.get("/api/push/key")
def push_key() -> dict:
    return {"public_key": webpush.public_key()}


@app.post("/api/push/subscriptions", status_code=201)
def push_subscribe(subscription: PushSubscription, request: Request) -> dict:
    if not {"p256dh", "auth"} <= subscription.keys.keys():
        raise HTTPException(422, "subscription keys need p256dh and auth")
    webpush.save_subscription(subscription.endpoint, subscription.keys["p256dh"],
                              subscription.keys["auth"], request.headers.get("user-agent"))
    return {"subscriptions": len(webpush.subscriptions())}


@app.delete("/api/push/subscriptions", status_code=204)
def push_unsubscribe(payload: dict = Body(...)) -> None:
    webpush.delete_subscription(str(payload.get("endpoint", "")))


@app.post("/api/push/test")
def push_test(payload: dict = Body(default={})) -> dict:
    lang = payload.get("lang") if payload.get("lang") in ("de", "en") else "de"
    text = {"de": ("iDress", "Benachrichtigungen funktionieren."),
            "en": ("iDress", "Notifications work.")}[lang]
    try:
        sent = webpush.WebPushNotifier().send(Notification(*text, click="/#today"))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"sent": sent}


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
