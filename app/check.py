"""A second look at the wardrobe, started by the wearer.

Each photo was judged alone when it was scanned. Here Gemini sees similar pieces side
by side, which shows what a single photo does not: that one rain jacket is as thin as
the windbreaker next to it. Only the warmth is checked: it decides what the rules let
out of the wardrobe, while formality is a matter of taste. The app also finds pieces
that were added twice with the same photo. Nothing changes by itself; the wearer
decides piece by piece, and what they keep is not brought up again.
"""

import base64
import json
import logging
import time
from functools import lru_cache
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError

from . import db, gemini_key
from .compose import failure_reason
from .config import get_settings
from .extract import API_BASE, response_text
from .extract import PROMPT as EXTRACT_PROMPT
from .models import gemini_schema
from .persons import Person

log = logging.getLogger(__name__)

# Pieces that are compared with each other. The rules hardly look at the warmth of
# accessories, and a bag has none.
GROUPS = {
    "outer": ("outer", "coat"),
    "shoes": ("shoes",),
    "top": ("top",),
    "bottom": ("bottom", "skirt"),
    "dress": ("dress", "onepiece", "legwear"),
}
PER_CALL = 16
RETRY_DELAY_S = 3
ANCHORS = EXTRACT_PROMPT[EXTRACT_PROMPT.index("warmth (1..5)"):
                         EXTRACT_PROMPT.index("formality (1..5)")]

PROMPT = """These are {count} garments from one wardrobe, each photo preceded by its id and
its stored warmth. The warmth was estimated from one photo at a time, so some values are
wrong. Compare the garments with each other and judge the warmth of every one again, on
this scale:

{anchors}
Look at what the photo shows: thickness, lining, padding, length, sleeves, fabric. Two
garments of the same kind and thickness get the same warmth. A thin unlined shell is as
light as a windbreaker, whatever it is called. The kinds named on the scale have that
warmth (jeans are 3, a blouse or pumps are 2) unless the photo clearly shows a thinner or
thicker piece.

Return one entry per garment with your own warmth. When it differs from the stored one,
reason_de and reason_en name what in the photo speaks for it, in German and English, at
most 8 words, without numbers (e.g. "dünner, ungefütterter Stoff"). Otherwise leave both
empty."""


class Judged(BaseModel):
    id: int
    warmth: int = Field(ge=1, le=5)
    reason_de: str = ""
    reason_en: str = ""


class Judgement(BaseModel):
    garments: list[Judged]


def request_body(garments: list[dict], photo_dir: Path) -> dict:
    parts: list[dict] = [{"text": PROMPT.format(count=len(garments), anchors=ANCHORS)}]
    for g in garments:
        parts.append({"text": json.dumps({
            "id": g["id"], "type": g["subcategory"], "materials": g["materials"] or [],
            "warmth": g["warmth"]}, ensure_ascii=False)})
        parts.append({"inline_data": {
            "mime_type": "image/jpeg",
            "data": base64.b64encode((photo_dir / g["thumb_path"]).read_bytes()).decode()}})
    return {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": gemini_schema(Judgement, all_required=True),
            "temperature": 0.0,
        },
    }


def judge(garments: list[dict], photo_dir: Path, api_key: str, model: str,
          client: httpx.Client) -> list[Judged]:
    for attempt in range(2):
        response = client.post(f"{API_BASE}/models/{model}:generateContent",
                               json=request_body(garments, photo_dir),
                               headers={"x-goog-api-key": api_key})
        if attempt or not (response.status_code == 429 or response.status_code >= 500):
            break
        time.sleep(RETRY_DELAY_S)
    response.raise_for_status()
    return Judgement.model_validate_json(response_text(response.json())).garments


def judge_fake(garments: list[dict]) -> list[Judged]:
    """Without an API key: every water-resistant piece of warmth 3 is taken for a thin one."""
    return [Judged(id=g["id"], warmth=2, reason_de="dünner, ungefütterter Stoff",
                   reason_en="thin, unlined fabric")
            for g in garments if g["water_resistant"] and g["warmth"] == 3]


@lru_cache(maxsize=1)
def _client() -> httpx.Client:
    return httpx.Client(timeout=60)


def checkable(person: dict) -> list[dict]:
    """The person's pieces with a photo, similar ones next to each other."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM garment WHERE owner_id = ? AND status != 'retired'"
            " AND extract_state = 'done' AND thumb_path IS NOT NULL"
            " ORDER BY category, lower(subcategory), id", (person["id"],))
        found = [db.row_to_dict(row) for row in rows]
    return [g for g in found if (db.photo_dir() / g["thumb_path"]).is_file()]


def parts(garments: list[dict]) -> list[tuple[str, list[dict]]]:
    """What goes into one question each: a group, or a part of a large one."""
    out = []
    for group, categories in GROUPS.items():
        items = [g for g in garments if g["category"] in categories]
        # A lone piece has nothing to be compared with.
        out += [(group, items[n:n + PER_CALL]) for n in range(0, len(items), PER_CALL)
                if len(items) > 1]
    return out


def open_question(garment: dict, warmth: int) -> bool:
    """Whether a differing warmth is worth showing: not where the wearer has decided."""
    raw = garment.get("gemini_raw") or {}
    corrected = raw.get("warmth") not in (None, garment["warmth"])
    return (warmth != garment["warmth"] and not corrected
            and garment["kept"].get("warmth") != warmth)


def summary(garment: dict) -> dict:
    return {k: garment[k] for k in ("id", "category", "subcategory", "warmth", "thumb_path")}


def same_photo(name: str | None, garments: list[dict]) -> list[dict]:
    """The garments whose stored photo has exactly the content of the photo `name`."""
    path = db.photo_dir() / (name or "")
    if not name or not path.is_file():
        return []
    size, content, found = path.stat().st_size, None, []
    for garment in garments:
        other = db.photo_dir() / (garment["photo_path"] or "")
        if not garment["photo_path"] or not other.is_file() or other.stat().st_size != size:
            continue
        content = content or path.read_bytes()
        if other.read_bytes() == content:
            found.append(garment)
    return found


def duplicates(garments: list[dict]) -> list[list[dict]]:
    """Pieces with the same photo; the first of each list is the one to keep."""
    left = [g for g in garments if not g["kept"].get("duplicate")]
    groups = []
    while left:
        garment = left.pop(0)
        same = same_photo(garment["photo_path"], left)
        if same:
            left = [g for g in left if g not in same]
            groups.append(sorted([garment, *same], key=lambda g: (
                -g["wear_count"], not g["favorite"], g["id"])))
    return groups


router = APIRouter(prefix="/api/check", tags=["check"])


@router.get("")
def plan(person: Person) -> dict:
    """What there is to check: the duplicates, and the parts to ask Gemini about."""
    garments = checkable(person)
    return {"duplicates": [[summary(g) for g in group] for group in duplicates(garments)],
            "parts": [group for group, _ in parts(garments)]}


@router.post("/warmth")
def check_warmth(person: Person, part: int = Query(ge=0),
                 lang: Literal["de", "en"] = "de") -> dict:
    """Gemini's proposals for one part, so the wearer sees the progress."""
    planned = parts(checkable(person))
    if part >= len(planned):
        return {"proposals": []}  # the wardrobe got smaller in the meantime
    garments = planned[part][1]
    settings = get_settings()
    if settings.extractor == "gemini" and not gemini_key.stand_in():
        key = gemini_key.require()
        try:
            judged = judge(garments, db.photo_dir(), key,
                           settings.gemini_model, _client())
        except (httpx.HTTPError, ValidationError, ValueError, RuntimeError) as exc:
            log.warning("second look failed: %s", exc)
            raise HTTPException(503, {"compose_error": failure_reason(exc)}) from exc
    else:
        judged = judge_fake(garments)
    by_id = {g["id"]: g for g in garments}
    # A proposal without a visible reason is a guess the wearer could not judge either.
    return {"proposals": [
        {**summary(by_id[j.id]), "proposed": j.warmth, "reason": reason}
        for j in judged if j.id in by_id and open_question(by_id[j.id], j.warmth)
        and (reason := (j.reason_de if lang == "de" else j.reason_en).strip())]}


class Kept(BaseModel):
    garment_ids: list[int] = Field(min_length=1, max_length=20)
    warmth: int | None = Field(default=None, ge=1, le=5)
    duplicate: bool = False


@router.put("/kept", status_code=204)
def keep(person: Person, kept: Kept) -> None:
    """The wearer keeps a value or a double piece: not brought up again."""
    change = {**({"warmth": kept.warmth} if kept.warmth else {}),
              **({"duplicate": True} if kept.duplicate else {})}
    with db.connect() as conn:
        for garment_id in kept.garment_ids:
            conn.execute("UPDATE garment SET kept = json_patch(kept, ?)"
                         " WHERE id = ? AND owner_id = ?",
                         (json.dumps(change), garment_id, person["id"]))
