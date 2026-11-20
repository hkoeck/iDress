"""Suggestions and feedback for the current person."""

import datetime as dt
import json

from fastapi import APIRouter, Body, HTTPException

from . import db
from . import suggest as rules
from .compose import get_composer
from .day import load_context
from .models import Feedback
from .persons import Person

HISTORY_SIZE = 8

router = APIRouter(prefix="/api/suggestions", tags=["suggestions"])


@router.post("")
def suggest(person: Person, payload: dict = Body(default={})) -> dict:
    target = dt.date.fromisoformat(payload["date"]) if payload.get("date") else dt.date.today()
    lang = payload.get("lang") if payload.get("lang") in ("de", "en") else person["lang"]
    level = payload.get("chosen_formality")
    return build_suggestions(
        target, person, lang, level if isinstance(level, int) and 1 <= level <= 5 else None,
        refresh=bool(payload.get("refresh")),
    )


def person_garments(person: dict) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM garment WHERE owner_id = ?", (person["id"],))
        return [db.row_to_dict(row) for row in rows]


def build_suggestions(target: dt.date, person: dict, lang: str, level: int | None = None,
                      refresh: bool = False) -> dict:
    """The day's outfits as the API returns them; also used by the morning job.

    `level` overrides the stored dress-code level: the UI sends the level it is
    saving right now, so the recompose does not wait for the context PATCH.
    """
    ctx = load_context(target, person)
    if level is not None:
        ctx["chosen_formality"] = level
    cond = rules.conditions(ctx, person["temp_offset"])
    garments = person_garments(person)
    candidates = rules.candidate_filter(garments, cond, target.isoformat(), person["rest_days"])
    outfits, source = day_suggestions(
        target.isoformat(), person, cond, ctx, lang, garments, candidates, refresh=refresh,
    )
    decisions = decisions_for(person, target.isoformat())
    return {
        "date": target.isoformat(),
        "person_id": person["id"],
        "chosen_formality": ctx["chosen_formality"],
        "weather": ctx["weather_json"],
        "wardrobe_size": len(garments),
        "candidate_count": len(candidates),
        "source": source,
        "outfits": [
            {**public_outfit(outfit),
             **decisions.get(outfit_key(i["id"] for i in outfit["items"]),
                             {"decision": None, "comment": None})}
            for outfit in outfits
        ],
    }


def hydrate(stored: list[dict], by_id: dict[int, dict]) -> list[dict] | None:
    """Stored outfits with their current garments, or None if one is gone."""
    outfits = []
    for entry in stored:
        if not all(i in by_id for i in entry["garment_ids"]):
            return None
        items = [{"role": by_id[i]["category"], **by_id[i]} for i in entry["garment_ids"]]
        outfits.append({**{k: v for k, v in entry.items() if k != "garment_ids"},
                        "items": items})
    return outfits


def dehydrate(outfits: list[dict]) -> list[dict]:
    return [{**{k: v for k, v in o.items() if k != "items"},
             "garment_ids": [item["id"] for item in o["items"]]} for o in outfits]


def day_suggestions(date: str, person: dict, cond, ctx: dict, lang: str, garments: list[dict],
                    candidates: list[dict], refresh: bool) -> tuple[list[dict], str]:
    """The day's outfits: stored ones if still valid, otherwise freshly composed.

    Outfits marked as worn that day always come first.
    """
    level = ctx["chosen_formality"]
    by_id = {g["id"]: g for g in candidates}
    with db.connect() as conn:
        row = conn.execute(
            "SELECT source, outfits FROM suggestion_set WHERE person_id = ? AND date = ?"
            " AND level = ? AND lang = ?", (person["id"], date, level, lang),
        ).fetchone()
        worn_rows = conn.execute(
            "SELECT garment_ids, rationale FROM suggestion WHERE person_id = ? AND date = ?"
            " AND decision = 'worn' ORDER BY created_at", (person["id"], date),
        ).fetchall()

    outfits, source = None, "heuristic"
    if row is not None and not refresh:
        outfits = hydrate(json.loads(row["outfits"]), by_id)
        source = row["source"]
    if outfits is None:
        outfits, source = get_composer().compose(
            candidates, cond, ctx["weather_json"], lang,
            history=recent_decisions(person), refresh=refresh,
        )
        with db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO suggestion_set (person_id, date, level, lang, source,"
                " outfits) VALUES (?, ?, ?, ?, ?, ?)",
                (person["id"], date, level, lang, source, db.dumps(dehydrate(outfits))),
            )

    # Worn outfits stay visible, whatever the level or a refresh produced.
    all_by_id = {g["id"]: g for g in garments}
    pinned = []
    for worn in worn_rows:
        entry = {"garment_ids": json.loads(worn["garment_ids"])}
        entry["rationale" if worn["rationale"] else "rationale_key"] = (
            worn["rationale"] or "outfit.worn_rationale")
        pinned.extend(hydrate([entry], all_by_id) or [])
    pinned_keys = {outfit_key(i["id"] for i in o["items"]) for o in pinned}
    rest = [o for o in outfits if outfit_key(i["id"] for i in o["items"]) not in pinned_keys]
    return pinned + rest, source


def outfit_key(ids) -> str:
    return ",".join(str(i) for i in sorted(ids))


def decisions_for(person: dict, date: str) -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT outfit_key, decision, comment FROM suggestion"
            " WHERE person_id = ? AND date = ?", (person["id"], date),
        ).fetchall()
    return {row["outfit_key"]: {"decision": row["decision"], "comment": row["comment"]}
            for row in rows}


def recent_decisions(person: dict) -> list[dict]:
    """The person's latest decisions as short summaries, for the composition prompt."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT garment_ids, decision, comment FROM suggestion WHERE person_id = ?"
            " ORDER BY created_at DESC, id DESC LIMIT ?", (person["id"], HISTORY_SIZE),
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


@router.post("/feedback")
def suggestion_feedback(person: Person, feedback: Feedback) -> dict:
    date = feedback.date.isoformat()
    key = outfit_key(feedback.garment_ids)
    with db.connect() as conn:
        unique_ids = sorted(set(feedback.garment_ids))
        marks = ",".join("?" for _ in unique_ids)
        known = conn.execute(
            f"SELECT COUNT(*) FROM garment WHERE id IN ({marks})", unique_ids
        ).fetchone()[0]
        if known != len(unique_ids):
            raise HTTPException(404, "unknown garment in outfit")
        previous = conn.execute(
            "SELECT decision FROM suggestion WHERE person_id = ? AND date = ? AND outfit_key = ?",
            (person["id"], date, key),
        ).fetchone()
        conn.execute(
            "INSERT INTO suggestion (person_id, date, outfit_key, garment_ids, rationale, source,"
            " decision, comment) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (person_id, date, outfit_key) DO UPDATE SET"
            " decision = excluded.decision, comment = excluded.comment,"
            " created_at = datetime('now')",
            (person["id"], date, key, db.dumps(feedback.garment_ids), feedback.rationale,
             feedback.source, feedback.decision, feedback.comment),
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


def public_outfit(outfit: dict) -> dict:
    """Only what the UI needs; no raw model output."""
    keep = ("id", "role", "category", "subcategory", "colors", "warmth", "formality",
            "updated_at")
    return {
        **{k: v for k, v in outfit.items() if k != "items"},
        "items": [{k: item[k] for k in keep if k in item} for item in outfit["items"]],
    }
