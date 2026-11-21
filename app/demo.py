"""Demo wardrobes: a profile that starts empty can load an example wardrobe.

The bundle in demo/ holds photos and attributes extracted beforehand, so
loading is instant and costs no model calls. Demo garments are marked and can
be removed together, without touching the person's own garments.
"""

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from . import db
from .images import process_upload
from .persons import Person

DEMO_DIR = Path(__file__).resolve().parent.parent / "demo"
SETS = ("men", "women")

router = APIRouter(prefix="/api/demo", tags=["demo"])


def load_set(key: str) -> list[dict]:
    path = DEMO_DIR / f"{key}.json"
    if key not in SETS or not path.is_file():
        raise HTTPException(404, "unknown demo set")
    return json.loads(path.read_text())


def demo_count(person_id: int) -> int:
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM garment WHERE owner_id = ? AND demo = 1",
                            (person_id,)).fetchone()[0]


@router.get("")
def demo_status(person: Person) -> dict:
    sets = [{"key": key, "count": len(load_set(key))} for key in SETS
            if (DEMO_DIR / f"{key}.json").is_file()]
    return {"sets": sets, "loaded": demo_count(person["id"])}


@router.post("/{key}", status_code=201)
def load_demo(key: str, person: Person) -> dict:
    items = load_set(key)
    if demo_count(person["id"]):
        raise HTTPException(409, "demo wardrobe already loaded; remove it first")
    created = 0
    for item in items:
        raw = (DEMO_DIR / item["photo"]).read_bytes()
        full_name, thumb_name = process_upload(raw, db.photo_dir())
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO garment (owner_id, photo_path, thumb_path, category, subcategory,"
                " colors, pattern, materials, warmth, formality, water_resistant, layerable,"
                " season_tags, favorite, gemini_raw, extract_state, confirmed_at, demo)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'done', datetime('now'), 1)",
                (person["id"], full_name, thumb_name, item["category"], item["subcategory"],
                 db.dumps(item["colors"]), item["pattern"], db.dumps(item["materials"]),
                 item["warmth"], item["formality"], int(item["water_resistant"]),
                 int(item["layerable"]), db.dumps(item["season_tags"]), int(item["favorite"]),
                 db.dumps({"_provider": "demo", "sample": item["sample"]})),
            )
        created += 1
    return {"loaded": created}


@router.delete("", status_code=204)
def remove_demo(person: Person) -> None:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, photo_path, thumb_path FROM garment WHERE owner_id = ? AND demo = 1",
            (person["id"],)).fetchall()
        conn.execute("DELETE FROM garment WHERE owner_id = ? AND demo = 1", (person["id"],))
    for row in rows:
        for name in (row["photo_path"], row["thumb_path"]):
            if name:
                (db.photo_dir() / name).unlink(missing_ok=True)
