"""Suggest a style profile from what a person wore, liked and rejected.

Nobody can describe their own style reliably from memory, but everybody
recognises it: the model proposes, the person edits and saves.
"""

import json

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from . import db
from .config import get_settings
from .extract import API_BASE, response_text
from .models import COLOR_KEYS, REJECT_REASONS, STYLE_KEYS, StyleProfile, gemini_schema
from .persons import get_person

router = APIRouter(prefix="/api/persons", tags=["persons"])

DECISIONS = 30

PROMPT = """You help someone describe their clothing style. Below is what they wore,
liked and rejected among outfit suggestions, with their comments, and their most
worn and favourite garments. Propose a style profile.

Rules:
- styles: at most 3 of {styles}
- colors_like / colors_avoid: only from {colors}; only colours the evidence
  clearly supports, avoid only what they rejected repeatedly
- patterns_avoid: only patterns they rejected repeatedly
- notes: at most two short rules in {language}, in their voice ("no …"),
  only if the comments support them; otherwise empty
Keep it conservative: an empty field is better than a guess.

Their current profile (keep what the evidence does not contradict):
{current}

Evidence:
{evidence}"""


def evidence(person_id: int) -> str:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT decision, comment, reasons, garment_ids FROM suggestion WHERE person_id = ?"
            " ORDER BY created_at DESC LIMIT ?", (person_id, DECISIONS),
        ).fetchall()
        garments = {g["id"]: db.row_to_dict(g) for g in conn.execute(
            "SELECT id, subcategory, colors, pattern, wear_count, favorite FROM garment"
            " WHERE owner_id = ?", (person_id,))}
    lines = []
    for row in rows:
        items = [garments[i] for i in json.loads(row["garment_ids"]) if i in garments]
        if not items:
            continue
        text = " + ".join(f"{g['subcategory']} ({', '.join(c['name'] for c in g['colors'] or [])},"
                          f" {g['pattern']})" for g in items)
        comment = f' — "{row["comment"]}"' if row["comment"] else ""
        reasons = ", ".join(REJECT_REASONS[key] for key in json.loads(row["reasons"])
                            if key in REJECT_REASONS)
        lines.append(f"{row['decision']}: {text}{f' [{reasons}]' if reasons else ''}{comment}")
    top = sorted(garments.values(), key=lambda g: -g["wear_count"])[:8]
    worn = [f"{g['subcategory']} ×{g['wear_count']}" for g in top if g["wear_count"]]
    favourites = [g["subcategory"] for g in garments.values() if g["favorite"]]
    if worn:
        lines.append("most worn: " + ", ".join(worn))
    if favourites:
        lines.append("favourites: " + ", ".join(favourites))
    return "\n".join(lines)


@router.post("/{person_id}/style/suggest")
def suggest_style(person_id: int) -> dict:
    person = get_person(person_id)
    if person is None:
        raise HTTPException(404, "unknown person")
    settings = get_settings()
    if not settings.gemini_api_key:
        raise HTTPException(409, "needs a Gemini key")
    facts = evidence(person_id)
    if not facts:
        raise HTTPException(409, "no feedback yet; mark a few outfits first")

    prompt = PROMPT.format(
        styles=", ".join(STYLE_KEYS), colors=", ".join(COLOR_KEYS),
        language={"de": "German", "en": "English"}.get(person["lang"], "English"),
        current=json.dumps(person["style"], ensure_ascii=False), evidence=facts,
    )
    try:
        response = httpx.post(
            f"{API_BASE}/models/{settings.gemini_compose_model}:generateContent",
            json={"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                  "generationConfig": {"responseMimeType": "application/json",
                                       "responseSchema": gemini_schema(StyleProfile),
                                       "temperature": 0.3}},
            headers={"x-goog-api-key": settings.gemini_api_key}, timeout=45,
        )
        response.raise_for_status()
        proposal = StyleProfile.model_validate_json(response_text(response.json()))
    except (httpx.HTTPError, ValidationError, ValueError, RuntimeError) as exc:
        raise HTTPException(502, f"no suggestion: {exc}") from exc
    # The model tends to drop what it has no evidence for; an empty field in the
    # proposal keeps the person's current value. A proposal only: the UI shows
    # it in the form, the person saves it.
    merged = proposal.model_dump(mode="json")
    for field, value in person["style"].items():
        if not merged.get(field):
            merged[field] = value
    return merged
