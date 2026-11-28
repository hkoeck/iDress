"""Demo mode: a separate, ready-made data set to try the app with.

The demo world lives in <data>/demo with its own SQLite file and photos, so
it never mixes with the real data. A cookie switches a browser into it; the
middleware in main.py then points every request at the demo data set. The
world is built from the bundle in demo/ (photos with attributes extracted
beforehand), so building it costs no model calls, and "reset" rebuilds it.
"""

import datetime as dt
import json
import shutil
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response

from . import db
from .images import process_upload
from .suggest import role_of

BUNDLE = Path(__file__).resolve().parent.parent / "demo"
COOKIE = "idress_demo"

# The demo people: not the real profiles' names, so nobody mixes them up.
PEOPLE = [
    {"name": "Max", "set": "men", "color": "#4b5560", "weekday_level": 4, "weekend_level": 2,
     "temp_offset": 0, "style": {"styles": ["classic", "minimal"],
                                 "colors_like": ["navy", "gray"],
                                 "notes": "kein Sakko am Wochenende"}},
    {"name": "Lena", "set": "women", "color": "#7a6f66", "weekday_level": 3, "weekend_level": 2,
     "temp_offset": 1, "style": {"styles": ["casual", "romantic"],
                                 "colors_like": ["pink", "white"], "patterns_avoid": ["checked"]}},
]
HISTORY_DAYS = 6
OUTFIT_ROLES = ["top", "bottom", "shoes", "outer"]

_lock = threading.Lock()
_migrated = False

router = APIRouter(prefix="/api/demo", tags=["demo"])


def demo_db() -> Path:
    return db.data_root("demo") / "idress.db"


def ensure_demo() -> None:
    """Build the demo world on first use; afterwards only apply new migrations."""
    global _migrated
    with _lock:
        if not demo_db().exists():
            _build()
        elif not _migrated:
            with db.use_dataset("demo"):
                db.init()
        _migrated = True


def reset_demo() -> None:
    global _migrated
    with _lock:
        shutil.rmtree(db.data_root("demo"), ignore_errors=True)
        _build()
        _migrated = True


def _build() -> None:
    with db.use_dataset("demo"):
        db.init()
        for person in PEOPLE:
            items = json.loads((BUNDLE / f"{person['set']}.json").read_text())
            with db.connect() as conn:
                person_id = conn.execute(
                    "INSERT INTO person (name, color, weekday_level, weekend_level, temp_offset,"
                    " style) VALUES (?, ?, ?, ?, ?, ?)",
                    (person["name"], person["color"], person["weekday_level"],
                     person["weekend_level"], person["temp_offset"],
                     json.dumps(person["style"], ensure_ascii=False)),
                ).lastrowid
            ids_by_role: dict[str, list[int]] = {}
            for item in items:
                full_name, thumb_name = process_upload((BUNDLE / item["photo"]).read_bytes(),
                                                       db.photo_dir())
                with db.connect() as conn:
                    garment_id = conn.execute(
                        "INSERT INTO garment (owner_id, photo_path, thumb_path, category,"
                        " subcategory, colors, pattern, materials, warmth, formality,"
                        " water_resistant, layerable, season_tags, favorite, gemini_raw,"
                        " extract_state, confirmed_at, demo) VALUES (?, ?, ?, ?, ?, ?, ?, ?,"
                        " ?, ?, ?, ?, ?, ?, ?, 'done', datetime('now'), 1)",
                        (person_id, full_name, thumb_name, item["category"], item["subcategory"],
                         db.dumps(item["colors"]), item["pattern"], db.dumps(item["materials"]),
                         item["warmth"], item["formality"], int(item["water_resistant"]),
                         int(item["layerable"]), db.dumps(item["season_tags"]),
                         int(item["favorite"]),
                         db.dumps({"_provider": "demo", "sample": item["sample"]})),
                    ).lastrowid
                ids_by_role.setdefault(role_of(item), []).append(garment_id)
            _history(person_id, ids_by_role)


def _today() -> dt.date:
    """The day the seeded history ends before; tests pin it."""
    return dt.date.today()


def _history(person_id: int, ids_by_role: dict[str, list[int]]) -> None:
    """A few worn days before today, so wear counts and rotation show something."""
    from .outfits import outfit_key, recompute_wear

    today = _today()
    with db.connect() as conn:
        for day in range(HISTORY_DAYS, 0, -1):
            garment_ids = [ids[(day * (n + 2)) % len(ids)]
                           for n, role in enumerate(OUTFIT_ROLES)
                           if (ids := ids_by_role.get(role))]
            date = (today - dt.timedelta(days=day)).isoformat()
            conn.execute(
                "INSERT INTO suggestion (person_id, date, outfit_key, garment_ids, source,"
                " decision) VALUES (?, ?, ?, ?, 'demo', 'worn')",
                (person_id, date, outfit_key(garment_ids), db.dumps(garment_ids)),
            )
            recompute_wear(conn, garment_ids)


@router.get("")
def demo_status() -> dict:
    return {"active": db.current_dataset() == "demo"}


@router.post("/on")
def demo_on(response: Response) -> dict:
    ensure_demo()
    response.set_cookie(COOKIE, "1", max_age=30 * 24 * 3600, samesite="lax", path="/")
    return {"active": True}


@router.post("/off")
def demo_off(response: Response) -> dict:
    response.delete_cookie(COOKIE, path="/")
    return {"active": False}


@router.post("/reset")
def demo_reset() -> dict:
    if db.current_dataset() != "demo":
        raise HTTPException(409, "only in demo mode")
    reset_demo()
    return {"active": True}
