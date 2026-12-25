"""Wardrobe API: upload, list, edit, delete and photos.

Lists are scoped to the current person. Single garments are addressed by id
for every profile: one household, no permissions, and moving a garment to
the other person is a normal edit.
"""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from . import db
from .check import same_photo, summary
from .images import PLACEHOLDER_SVG, PLACEHOLDER_TIGHTS_SVG, color_key, process_upload, transform
from .jobs import enqueue_extraction
from .models import GarmentAttributes, GarmentPatch
from .persons import Person, get_person

JSON_FIELDS = {"colors", "materials", "season_tags"}
# A phone photo is a few MB; anything far beyond that is a mistake.
MAX_UPLOAD = 25 * 1024 * 1024
# Not worn for this long counts as "not worn lately".
STALE_DAYS = 30

router = APIRouter(prefix="/api/garments", tags=["garments"])


def load(garment_id: int) -> dict:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM garment WHERE id = ?", (garment_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "unknown garment")
    return db.row_to_dict(row)


def read_upload(photo: UploadFile) -> bytes:
    raw = photo.file.read(MAX_UPLOAD + 1)
    if not raw:
        raise HTTPException(400, "empty upload")
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "photo larger than 25 MB")
    return raw


@router.post("", status_code=202)
def create_garment(
    person: Person, photo: UploadFile, response: Response,
    lang: str = Query("de", pattern="^(de|en)$"), again: bool = False,
) -> dict:
    """A new garment, unless the person has one with this very photo (`again` adds it)."""
    # A plain function: FastAPI runs it in a thread, so decoding the photo does not
    # hold up every other request.
    raw = read_upload(photo)
    try:
        full_name, thumb_name = process_upload(raw, db.photo_dir())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(415, f"image not readable: {type(exc).__name__}") from exc

    with db.connect() as conn:
        owned = [db.row_to_dict(row) for row in conn.execute(
            "SELECT * FROM garment WHERE owner_id = ? AND status != 'retired'"
            " ORDER BY id", (person["id"],))]
    same = same_photo(full_name, owned)
    if same and not again:
        for name in (full_name, thumb_name):
            (db.photo_dir() / name).unlink(missing_ok=True)
        response.status_code = 200
        return {"id": None, "duplicate_of": summary(same[0])}

    with db.connect() as conn:
        garment_id = conn.execute(
            "INSERT INTO garment (photo_path, thumb_path, owner_id, kept) VALUES (?, ?, ?, ?)",
            (full_name, thumb_name, person["id"], db.dumps({"duplicate": True} if same else {})),
        ).lastrowid

    # 202 + job: the user photographs 30 items in a row and does not wait for
    # the attribute extraction after each photo.
    enqueue_extraction(garment_id, lang)
    return {"id": garment_id, "extract_state": "pending"}


@router.get("")
def list_garments(
    person: Person,
    category: str | None = None,
    status: str | None = None,
    unconfirmed: bool = False,
    q: str | None = None,
    color: str | None = None,
    stale: bool = False,
) -> dict:
    sql = "SELECT * FROM garment WHERE owner_id = ?"
    params: list = [person["id"]]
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
    if stale:
        sql += (" AND extract_state = 'done' AND status = 'active'"
                " AND (last_worn_at IS NULL OR last_worn_at < date('now', ?))")
        params.append(f"-{STALE_DAYS} days")
    sql += " ORDER BY id DESC"

    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        counts = conn.execute(
            "SELECT SUM(extract_state = 'pending') AS pending,"
            " SUM(confirmed_at IS NULL AND extract_state = 'done') AS unreviewed"
            " FROM garment WHERE owner_id = ?", (person["id"],),
        ).fetchone()

    items = [db.row_to_dict(row) for row in rows]
    if color:
        items = [g for g in items
                 if any(color_key(c.get("hex", "")) == color for c in g["colors"] or [])]

    return {
        "items": items,
        "pending": counts["pending"] or 0,
        "unreviewed": counts["unreviewed"] or 0,
    }


@router.get("/{garment_id}")
def get_garment(garment_id: int) -> dict:
    return load(garment_id)


@router.patch("/{garment_id}")
def update_garment(garment_id: int, patch: GarmentPatch) -> dict:
    assignments, params = [], []
    for field, value in patch.model_dump(mode="json", exclude_unset=True).items():
        if field == "confirm":
            continue
        if field == "owner_id" and get_person(value) is None:
            raise HTTPException(422, "unknown owner")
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

    with db.connect() as conn:
        cursor = conn.execute(
            f"UPDATE garment SET {', '.join(assignments)} WHERE id = ?", [*params, garment_id]
        )
    if cursor.rowcount == 0:
        raise HTTPException(404, "unknown garment")
    return load(garment_id)


@router.delete("/{garment_id}", status_code=204)
def delete_garment(garment_id: int) -> None:
    garment = load(garment_id)
    with db.connect() as conn:
        conn.execute("DELETE FROM garment WHERE id = ?", (garment_id,))
    for name in (garment["photo_path"], garment["thumb_path"]):
        if name:
            (db.photo_dir() / name).unlink(missing_ok=True)


@router.post("/{garment_id}/reprocess", status_code=202)
def reprocess_garment(garment_id: int, lang: str = Query("de", pattern="^(de|en)$")) -> dict:
    load(garment_id)
    with db.connect() as conn:
        conn.execute("UPDATE garment SET extract_state = 'pending' WHERE id = ?", (garment_id,))
    enqueue_extraction(garment_id, lang)
    return {"id": garment_id, "extract_state": "pending"}


@router.get("/{garment_id}/photo")
def garment_photo(garment_id: int, size: str = Query("thumb", pattern="^(thumb|full)$")):
    """No person needed: <img> tags cannot send headers.

    The UI adds the file name as a version parameter, so a new photo gets a new
    URL and the long cache is safe. Garments without a photo get a placeholder.
    """
    garment = load(garment_id)
    name = garment["thumb_path"] if size == "thumb" else garment["photo_path"]
    path = db.photo_dir() / (name or "")
    if not name or not path.is_file():
        drawing = PLACEHOLDER_TIGHTS_SVG if garment["category"] == "legwear" else PLACEHOLDER_SVG
        return Response(drawing, media_type="image/svg+xml",
                        headers={"Cache-Control": "no-cache"})
    return FileResponse(path, media_type="image/jpeg",
                        headers={"Cache-Control": "max-age=604800"})


def _swap_files(garment: dict, full_name: str, thumb_name: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE garment SET photo_path = ?, thumb_path = ?, updated_at = datetime('now')"
            " WHERE id = ?", (full_name, thumb_name, garment["id"]),
        )
    for name in (garment["photo_path"], garment["thumb_path"]):
        if name:
            (db.photo_dir() / name).unlink(missing_ok=True)


@router.put("/{garment_id}/photo")
def replace_photo(garment_id: int, photo: UploadFile, reprocess: bool = False,
                  lang: str = Query("de", pattern="^(de|en)$")) -> dict:
    """A new photo for an existing garment; attributes stay unless `reprocess`."""
    garment = load(garment_id)
    raw = read_upload(photo)
    try:
        full_name, thumb_name = process_upload(raw, db.photo_dir())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(415, f"image not readable: {type(exc).__name__}") from exc
    _swap_files(garment, full_name, thumb_name)
    if reprocess:
        with db.connect() as conn:
            conn.execute("UPDATE garment SET extract_state = 'pending' WHERE id = ?",
                         (garment_id,))
        enqueue_extraction(garment_id, lang)
    return load(garment_id)


class PhotoEdit(BaseModel):
    rotate: Literal[0, 90, 180, 270] = 0
    # x, y, width, height as fractions of the image
    crop: tuple[float, float, float, float] | None = Field(default=None)


@router.post("/{garment_id}/photo/edit")
def edit_photo(garment_id: int, edit: PhotoEdit) -> dict:
    garment = load(garment_id)
    if not garment["photo_path"]:
        raise HTTPException(409, "garment has no photo")
    if edit.crop and not all(0 <= v <= 1 for v in edit.crop):
        raise HTTPException(422, "crop values are fractions between 0 and 1")
    try:
        full_name, thumb_name = transform(db.photo_dir() / garment["photo_path"],
                                          db.photo_dir(), edit.rotate, edit.crop)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    _swap_files(garment, full_name, thumb_name)
    return load(garment_id)


@router.post("/manual", status_code=201)
def create_manual(person: Person, attrs: GarmentAttributes) -> dict:
    """A garment without a photo, e.g. one that is at the cleaner's."""
    values = attrs.model_dump(mode="json")
    with db.connect() as conn:
        garment_id = conn.execute(
            "INSERT INTO garment (owner_id, category, subcategory, colors, pattern, materials,"
            " warmth, formality, water_resistant, layerable, season_tags, extract_state,"
            " confirmed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'done', datetime('now'))",
            (person["id"], values["category"], values["subcategory"], db.dumps(values["colors"]),
             values["pattern"], db.dumps(values["materials"]), values["warmth"],
             values["formality"], int(values["water_resistant"]), int(values["layerable"]),
             db.dumps(values["season_tags"])),
        ).lastrowid
    return load(garment_id)


@router.get("/{garment_id}/history")
def wear_history(garment_id: int) -> dict:
    """Days the garment was worn, newest first, with the outfit it was part of."""
    load(garment_id)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT s.date, s.person_id, s.garment_ids"
            " FROM suggestion s, json_each(s.garment_ids) j"
            " WHERE s.decision = 'worn' AND j.value = ? ORDER BY s.date DESC",
            (garment_id,),
        ).fetchall()
    return {"worn": [{"date": r["date"], "person_id": r["person_id"],
                      "garment_ids": json.loads(r["garment_ids"])} for r in rows]}
