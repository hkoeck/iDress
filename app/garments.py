"""Wardrobe API: upload, list, edit, delete and photos.

Lists are scoped to the current person. Single garments are addressed by id
for every profile: one household, no permissions, and moving a garment to
the other person is a normal edit.
"""

from fastapi import APIRouter, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from . import db
from .images import process_upload
from .jobs import enqueue_extraction
from .models import GarmentPatch
from .persons import Person, get_person

JSON_FIELDS = {"colors", "materials", "season_tags"}

router = APIRouter(prefix="/api/garments", tags=["garments"])


def load(garment_id: int) -> dict:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM garment WHERE id = ?", (garment_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "unknown garment")
    return db.row_to_dict(row)


@router.post("", status_code=202)
async def create_garment(
    person: Person, photo: UploadFile, lang: str = Query("de", pattern="^(de|en)$"),
) -> dict:
    raw = await photo.read()
    if not raw:
        raise HTTPException(400, "empty upload")
    try:
        full_name, thumb_name = process_upload(raw, db.photo_dir())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(415, f"image not readable: {type(exc).__name__}") from exc

    with db.connect() as conn:
        garment_id = conn.execute(
            "INSERT INTO garment (photo_path, thumb_path, owner_id) VALUES (?, ?, ?)",
            (full_name, thumb_name, person["id"]),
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
    sql += " ORDER BY id DESC"

    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        counts = conn.execute(
            "SELECT SUM(extract_state = 'pending') AS pending,"
            " SUM(confirmed_at IS NULL AND extract_state = 'done') AS unreviewed"
            " FROM garment WHERE owner_id = ?", (person["id"],),
        ).fetchone()

    return {
        "items": [db.row_to_dict(row) for row in rows],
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
    """No person needed: <img> tags cannot send headers."""
    garment = load(garment_id)
    name = garment["thumb_path"] if size == "thumb" else garment["photo_path"]
    path = db.photo_dir() / (name or "")
    if not name or not path.is_file():
        raise HTTPException(404, "photo missing")
    return FileResponse(path, media_type="image/jpeg",
                        headers={"Cache-Control": "max-age=86400"})
