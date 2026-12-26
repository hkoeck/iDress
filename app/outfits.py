"""Suggestions and feedback for the current person."""

import datetime as dt
import json
from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, Field

from . import db
from . import suggest as rules
from .compose import LANGUAGES, ComposeError, get_composer, validate_outfit
from .config import get_settings
from .context import MOCK_WEATHER
from .day import load_context
from .models import REJECT_REASONS, Feedback
from .persons import Person
from .tips import day_tips, look_tips, share_umbrella

HISTORY_SIZE = 8
# Days before the target whose suggestions count as "recently suggested".
RECENT_DAYS = 3
# How far back the rotation looks for when a piece was last suggested.
ROTATION_DAYS = 21
# How long an objection to a piece counts, and how much more than a swap.
DISLIKE_DAYS = 60
OBJECTION, SWAP = 2, 1
# This many looks rejected as too cold (or too warm) within the days point to the
# temperature setting in the profile.
TEMP_HINT_AFTER, TEMP_HINT_DAYS = 3, 30

router = APIRouter(prefix="/api/suggestions", tags=["suggestions"])


@router.post("")
def suggest(person: Person, payload: dict = Body(default={})) -> dict:
    try:
        target = dt.date.fromisoformat(payload["date"]) if payload.get("date") else dt.date.today()
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "date must be YYYY-MM-DD") from exc
    lang = payload.get("lang") if payload.get("lang") in LANGUAGES else person["lang"]
    level = payload.get("chosen_formality")
    try:
        return build_suggestions(
            target, person, lang, level if isinstance(level, int) and 1 <= level <= 5 else None,
            refresh=bool(payload.get("refresh")),
        )
    except ComposeError as exc:
        raise unavailable(exc) from exc


def unavailable(exc: ComposeError) -> HTTPException:
    """Gemini gave nothing usable; the UI says so and the stored set stays."""
    return HTTPException(503, {"compose_error": str(exc)})


def person_garments(person: dict) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM garment WHERE owner_id = ?", (person["id"],))
        return [db.row_to_dict(row) for row in rows]


def day_candidates(target: dt.date, person: dict, level: int | None = None):
    """The day's context, conditions, the person's garments and the candidates.

    `level` overrides the stored dress-code level (the level the UI is saving).
    """
    ctx = load_context(target, person)
    if level is not None:
        ctx["chosen_formality"] = level
    cond = rules.conditions(ctx, person["temp_offset"])
    garments = person_garments(person)
    candidates = rules.candidate_filter(garments, cond, target.isoformat(), person["rest_days"])
    return ctx, cond, garments, candidates


def build_suggestions(target: dt.date, person: dict, lang: str, level: int | None = None,
                      refresh: bool = False, compose: bool = True) -> dict | None:
    """The day's outfits as the API returns them; also used by the morning job.

    There is one set per day and level; `lang` only picks the language of its texts.
    `level` overrides the stored dress-code level: the UI sends the level it is
    saving right now, so the recompose does not wait for the context PATCH.
    With `compose=False` only a valid stored set is read, and None means there
    is none yet. Raises ComposeError when composing fails; nothing is stored then.
    """
    ctx, cond, garments, candidates = day_candidates(target, person, level)
    suggestions = day_suggestions(
        target.isoformat(), person, cond, ctx, garments, candidates, refresh=refresh,
        compose=compose,
    )
    if suggestions is None:
        return None
    outfits, source = suggestions
    decisions = decisions_for(person, target.isoformat())
    weather = ctx["weather_json"]
    looks = [{**public_outfit(outfit, lang, cond, weather),
              **decisions.get(outfit_key(i["id"] for i in outfit["items"]),
                              {"decision": None, "comment": None, "reasons": [],
                               "piece_id": None})}
             for outfit in outfits]
    return {
        "date": target.isoformat(),
        "person_id": person["id"],
        "chosen_formality": ctx["chosen_formality"],
        "weather": weather,
        "tips": share_umbrella(day_tips(garments, cond, weather), looks),
        "wardrobe_size": len(garments),
        "candidate_count": len(candidates),
        "source": source,
        "outfits": looks,
    }


def hydrate(stored: list[dict], by_id: dict[int, dict], cond=None) -> list[dict] | None:
    """Stored outfits with their current garments, or None if one is gone.

    An empty stored set is None too: "nothing fits" is re-checked every time,
    since new garments or other rules may fix it. So is a set whose layers no
    longer have an order, after a garment's warmth was edited.
    """
    if not stored:
        return None
    outfits = []
    for entry in stored:
        if not all(i in by_id for i in entry["garment_ids"]):
            return None
        try:
            items = rules.assign_roles([by_id[i] for i in entry["garment_ids"]], cond)
        except ValueError:
            return None
        outfits.append({**{k: v for k, v in entry.items() if k != "garment_ids"},
                        "items": items})
    return outfits


def dehydrate(outfits: list[dict]) -> list[dict]:
    return [{**{k: v for k, v in o.items() if k != "items"},
             "garment_ids": [item["id"] for item in o["items"]]} for o in outfits]


def composed_for_placeholder(conn, person: dict, date: str, level: int) -> bool:
    """Whether the stored looks were composed while no weather was available.

    The log has the weather of every composition. Rows without looks are skipped:
    a failed composition is logged too, but leaves the stored set as it was.
    """
    row = conn.execute(
        "SELECT json_extract(weather, '$.source') AS source FROM suggestion_log"
        " WHERE person_id = ? AND date = ? AND level = ? AND event = 'composed'"
        " AND outfits != '[]' ORDER BY id DESC LIMIT 1", (person["id"], date, level),
    ).fetchone()
    return row is not None and row["source"] == MOCK_WEATHER["source"]


def day_suggestions(date: str, person: dict, cond, ctx: dict, garments: list[dict],
                    candidates: list[dict], refresh: bool,
                    compose: bool = True) -> tuple[list[dict], str] | None:
    """The day's outfits: stored ones if still valid, otherwise freshly composed.

    A stored set is valid only if the active composer made it, so a set from
    an older engine or from `fake` is composed again. So is a set made for the
    placeholder weather once there is real weather. Outfits marked as worn
    that day always come first. None when `compose` is off and no valid set is
    stored.
    """
    level = ctx["chosen_formality"]
    motto = ctx.get("motto") or ""
    by_id = {g["id"]: g for g in candidates}
    with db.connect() as conn:
        row = conn.execute(
            "SELECT source, outfits, motto FROM suggestion_set WHERE person_id = ? AND date = ?"
            " AND level = ?", (person["id"], date, level),
        ).fetchone()
        worn_rows = conn.execute(
            "SELECT garment_ids, rationale FROM suggestion WHERE person_id = ? AND date = ?"
            " AND decision = 'worn' ORDER BY created_at", (person["id"], date),
        ).fetchall()
        outdated = (ctx["weather_json"]["source"] != MOCK_WEATHER["source"]
                    and composed_for_placeholder(conn, person, date, level))

    composer = get_composer()
    outfits, source = None, composer.name
    if (row is not None and row["motto"] == motto and row["source"] == composer.name
            and not refresh):
        stored = json.loads(row["outfits"])
        anchors = {entry.get("anchor") for entry in stored}
        chosen = {g["id"]: g for g in garments if g["id"] in anchors and g["status"] == "active"}
        # Composing re-checks "nothing fits"; reading alone takes it as stored.
        if not (stored and outdated):
            outfits = hydrate(stored, {**chosen, **by_id}, cond) if stored or compose else []
    if outfits is None and not compose:
        return None
    if outfits is None:
        report: dict = {}
        try:
            outfits, source = composer.compose(
                candidates, cond, ctx["weather_json"],
                history=recent_decisions(person), refresh=refresh, style=person.get("style"),
                motto=motto, recent=recently_suggested(person, date, include_day=refresh),
                last_seen=last_suggested(person, date, include_day=refresh),
                disliked=disliked(person, date), report=report,
            )
        except ComposeError:
            if report.get("dropped"):  # an answer, but nothing in it was usable
                with db.connect() as conn:
                    log_looks(conn, "composed", person, date, cond, ctx, composer.name, [], report)
            raise
        with db.connect() as conn:
            log_looks(conn, "composed", person, date, cond, ctx, source, outfits, report)
            conn.execute(
                "INSERT OR REPLACE INTO suggestion_set (person_id, date, level, source,"
                " outfits, motto) VALUES (?, ?, ?, ?, ?, ?)",
                (person["id"], date, level, source, db.dumps(dehydrate(outfits)), motto),
            )

    # Worn outfits stay visible, whatever the level or a refresh produced.
    all_by_id = {g["id"]: g for g in garments}
    pinned = []
    for worn in worn_rows:
        entry = {"garment_ids": json.loads(worn["garment_ids"])}
        entry["rationale" if worn["rationale"] else "rationale_key"] = (
            worn["rationale"] or "outfit.worn_rationale")
        pinned.extend(hydrate([entry], all_by_id, cond) or [])
    pinned_keys = {outfit_key(i["id"] for i in o["items"]) for o in pinned}
    rest = [o for o in outfits if outfit_key(i["id"] for i in o["items"]) not in pinned_keys]
    return pinned + rest, source


# What the log keeps of each garment: tags and warmth may be corrected later, and
# the check must see what the rules saw.
LOGGED_FIELDS = ("id", "role", "category", "subcategory", "warmth", "formality",
                 "water_resistant", "season_tags")


def log_looks(conn, event: str, person: dict, date: str, cond, ctx: dict, source: str,
              outfits: list[dict], report: dict | None = None) -> None:
    """Append looks to the suggestion log, which is never updated.

    `suggestion_set` holds only what is on screen: "New" replaces it and an edit
    changes it. The log is the basis for scripts/eval_suggestions.py.
    """
    looks = [{**{k: v for k, v in outfit.items() if k != "items"},
              "items": [{k: item.get(k) for k in LOGGED_FIELDS} for item in outfit["items"]]}
             for outfit in outfits]
    report = report or {}
    conn.execute(
        "INSERT INTO suggestion_log (event, person_id, date, level, source, motto, conditions,"
        " weather, shown, outfits, dropped, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (event, person["id"], date, cond.level, source, ctx.get("motto") or "",
         db.dumps(asdict(cond)), db.dumps(ctx["weather_json"]), db.dumps(report.get("shown")),
         db.dumps(looks), db.dumps(report.get("dropped") or []), get_settings().version),
    )


def recently_suggested(person: dict, date: str, include_day: bool = False) -> dict[int, int]:
    """Garment id -> number of recent days it was suggested to the person.

    `include_day` also counts what is stored for `date` itself: a refresh asks
    for something else than what is on screen.
    """
    day = dt.date.fromisoformat(date)
    first = (day - dt.timedelta(days=RECENT_DAYS)).isoformat()
    last = (day if include_day else day - dt.timedelta(days=1)).isoformat()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT date, outfits FROM suggestion_set WHERE person_id = ?"
            " AND date BETWEEN ? AND ?", (person["id"], first, last),
        ).fetchall()
    seen = {(row["date"], garment_id) for row in rows
            for outfit in json.loads(row["outfits"]) for garment_id in outfit["garment_ids"]}
    counts: dict[int, int] = {}
    for _, garment_id in seen:
        counts[garment_id] = counts.get(garment_id, 0) + 1
    return counts


def disliked(person: dict, date: str) -> dict[int, int]:
    """Garment id -> how much the wearer objected to it lately.

    An objection is the reason "piece" on a rejected look. A swap is weaker: a
    piece replaced by another of its role in an edited look.
    """
    since = (dt.date.fromisoformat(date) - dt.timedelta(days=DISLIKE_DAYS)).isoformat()
    scores: dict[int, int] = {}
    with db.connect() as conn:
        for row in conn.execute(
                "SELECT piece_id FROM suggestion WHERE person_id = ? AND date >= ?"
                " AND decision = 'rejected' AND piece_id IS NOT NULL", (person["id"], since)):
            scores[row["piece_id"]] = scores.get(row["piece_id"], 0) + OBJECTION
        for row in conn.execute(
                "SELECT dropped FROM suggestion_log WHERE person_id = ? AND date >= ?"
                " AND event = 'edited'", (person["id"], since)):
            for entry in json.loads(row["dropped"]):
                for garment_id in entry.get("swapped_out", []):
                    scores[garment_id] = scores.get(garment_id, 0) + SWAP
    return scores


def swapped_out(old: list[dict], new: list[dict]) -> list[int]:
    """Pieces of the old look whose place another garment took; removals do not count."""
    kept, places = {item["id"] for item in new}, {item["role"] for item in new}
    return [item["id"] for item in old if item["id"] not in kept and item["role"] in places]


def last_suggested(person: dict, date: str, include_day: bool = False) -> dict[int, str]:
    """Garment id -> the latest day it was suggested within the rotation window."""
    day = dt.date.fromisoformat(date)
    first = (day - dt.timedelta(days=ROTATION_DAYS)).isoformat()
    last = (day if include_day else day - dt.timedelta(days=1)).isoformat()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT date, outfits FROM suggestion_set WHERE person_id = ?"
            " AND date BETWEEN ? AND ? ORDER BY date", (person["id"], first, last),
        ).fetchall()
    return {garment_id: row["date"] for row in rows
            for outfit in json.loads(row["outfits"]) for garment_id in outfit["garment_ids"]}


def outfit_key(ids) -> str:
    return ",".join(str(i) for i in sorted(ids))


def decisions_for(person: dict, date: str) -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT outfit_key, decision, comment, reasons, piece_id FROM suggestion"
            " WHERE person_id = ? AND date = ?", (person["id"], date),
        ).fetchall()
    return {row["outfit_key"]: {"decision": row["decision"], "comment": row["comment"],
                                "reasons": json.loads(row["reasons"]),
                                "piece_id": row["piece_id"]}
            for row in rows}


def recent_decisions(person: dict) -> list[dict]:
    """The person's latest decisions as short summaries, for the composition prompt."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT garment_ids, decision, comment, reasons, piece_id FROM suggestion"
            " WHERE person_id = ?"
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
            reasons = [REJECT_REASONS[key] for key in json.loads(row["reasons"])
                       if key in REJECT_REASONS and key != "piece"]
            if row["piece_id"] in garments:
                reasons.append(f"the {garments[row['piece_id']]['subcategory']} does not work")
            if reasons:
                summary += f" [{', '.join(reasons)}]"
            if row["comment"]:
                summary += f' — "{row["comment"]}"'
            if parts:
                history.append({"decision": row["decision"], "summary": summary})
    return history


class Around(BaseModel):
    garment_id: int
    lang: Literal["de", "en"] = "de"


@router.post("/around")
def outfit_around(person: Person, around: Around) -> dict:
    """A look for today that contains the chosen garment, put first."""
    today = dt.date.today()
    ctx, cond, garments, candidates = day_candidates(today, person)
    garment = next((g for g in garments if g["id"] == around.garment_id), None)
    if garment is None:
        raise HTTPException(404, "unknown garment")
    if garment["status"] != "active" or garment["extract_state"] != "done":
        raise HTTPException(409, "garment is not available")
    role = rules.role_of(garment)
    if (role == "outer" and not cond.needs_outer) or (role == "shoes" and not cond.needs_shoes):
        raise HTTPException(409, "not needed for today's weather and dress code")
    if all(g["id"] != garment["id"] for g in candidates):
        candidates = [*candidates, {**garment, "_season_fit": True}]
    report: dict = {}
    try:
        looks, source = get_composer().compose(
            candidates, cond, ctx["weather_json"], count=1, report=report,
            style=person.get("style"),
            recent=recently_suggested(person, today.isoformat(), True), anchor=garment["id"],
            disliked=disliked(person, today.isoformat()),
        )
        if not looks:
            raise HTTPException(409, "no complete outfit with this garment")
        # The day's set must exist before the new look can join it.
        build_suggestions(today, person, around.lang)
    except ComposeError as exc:
        raise unavailable(exc) from exc
    entry = {**dehydrate(looks[:1])[0], "anchor": garment["id"]}
    key = (person["id"], today.isoformat(), ctx["chosen_formality"])
    with db.connect() as conn:
        row = conn.execute(
            "SELECT outfits FROM suggestion_set WHERE person_id = ? AND date = ? AND level = ?",
            key,
        ).fetchone()
        rest = [o for o in json.loads(row["outfits"])
                if outfit_key(o["garment_ids"]) != outfit_key(entry["garment_ids"])]
        conn.execute(
            "UPDATE suggestion_set SET outfits = ? WHERE person_id = ? AND date = ?"
            " AND level = ?", (db.dumps([entry, *rest]), *key),
        )
        log_looks(conn, "around", person, today.isoformat(), cond, ctx, source, looks[:1], report)
    return public_outfit(looks[0], around.lang, cond, ctx["weather_json"])


@router.post("/feedback")
def suggestion_feedback(person: Person, feedback: Feedback) -> dict:
    date = feedback.date.isoformat()
    key = outfit_key(feedback.garment_ids)
    rejected = feedback.decision == "rejected"
    reasons = list(dict.fromkeys(feedback.reasons)) if rejected else []
    piece_id = feedback.piece_id if "piece" in reasons else None
    if piece_id is not None and piece_id not in feedback.garment_ids:
        raise HTTPException(422, "piece_id is not part of the outfit")
    with db.connect() as conn:
        unique_ids = sorted(set(feedback.garment_ids))
        marks = ",".join("?" for _ in unique_ids)
        known = conn.execute(
            f"SELECT COUNT(*) FROM garment WHERE id IN ({marks})", unique_ids
        ).fetchone()[0]
        if known != len(unique_ids):
            raise HTTPException(404, "unknown garment in outfit")
        previous = conn.execute(
            "SELECT decision, reasons FROM suggestion"
            " WHERE person_id = ? AND date = ? AND outfit_key = ?",
            (person["id"], date, key),
        ).fetchone()
        conn.execute(
            "INSERT INTO suggestion (person_id, date, outfit_key, garment_ids, rationale, source,"
            " decision, comment, reasons, piece_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (person_id, date, outfit_key) DO UPDATE SET"
            " decision = excluded.decision, comment = excluded.comment,"
            " reasons = excluded.reasons, piece_id = excluded.piece_id,"
            " created_at = datetime('now')",
            (person["id"], date, key, db.dumps(feedback.garment_ids), feedback.rationale,
             feedback.source, feedback.decision, feedback.comment, db.dumps(reasons), piece_id),
        )
        if feedback.decision == "worn" or (previous and previous["decision"] == "worn"):
            recompute_wear(conn, feedback.garment_ids)
        before = json.loads(previous["reasons"]) if previous else []
        hint = temperature_hint(conn, person, [r for r in reasons if r not in before])
    return {"date": date, "outfit_key": key, "decision": feedback.decision, "hint": hint}


def temperature_hint(conn, person: dict, new_reasons: list[str]) -> str | None:
    """`too_cold` or `too_warm` when every third such look in a while was just marked."""
    since = (dt.date.today() - dt.timedelta(days=TEMP_HINT_DAYS)).isoformat()
    for reason in ("too_cold", "too_warm"):
        if reason not in new_reasons:
            continue
        count = conn.execute(
            "SELECT COUNT(*) FROM suggestion s, json_each(s.reasons) r"
            " WHERE s.person_id = ? AND s.date >= ? AND r.value = ?",
            (person["id"], since, reason)).fetchone()[0]
        if count % TEMP_HINT_AFTER == 0:
            return reason
    return None


def recompute_wear(conn, garment_ids) -> None:
    """wear_count and last_worn_at from the worn outfits, so undo is exact.

    A garment counts once per day, even if two outfits with it were marked.
    """
    for garment_id in set(garment_ids):
        row = conn.execute(
            "SELECT COUNT(DISTINCT s.date) AS n, MAX(s.date) AS last"
            " FROM suggestion s, json_each(s.garment_ids) j"
            " WHERE s.decision = 'worn' AND j.value = ?", (garment_id,),
        ).fetchone()
        conn.execute(
            "UPDATE garment SET wear_count = ?, last_worn_at = ?, updated_at = datetime('now')"
            " WHERE id = ?", (row["n"], row["last"], garment_id),
        )


class FeedbackRef(BaseModel):
    date: dt.date
    garment_ids: list[int] = Field(min_length=1)


@router.delete("/feedback", status_code=204)
def undo_feedback(person: Person, ref: FeedbackRef) -> None:
    """Take back a decision, e.g. a "worn" tapped by mistake."""
    with db.connect() as conn:
        deleted = conn.execute(
            "DELETE FROM suggestion WHERE person_id = ? AND date = ? AND outfit_key = ?",
            (person["id"], ref.date.isoformat(), outfit_key(ref.garment_ids)),
        ).rowcount
        if not deleted:
            raise HTTPException(404, "no decision for this outfit")
        recompute_wear(conn, ref.garment_ids)


@router.get("/alternatives")
def alternatives(person: Person, role: str, date: dt.date | None = None,
                 chosen_formality: int | None = None) -> dict:
    """Candidates of one role for the day, to swap or add a piece."""
    target = date or dt.date.today()
    level = chosen_formality if chosen_formality and 1 <= chosen_formality <= 5 else None
    _, cond, _, candidates = day_candidates(target, person, level)
    if role == "mid":
        items = [g for g in candidates if rules.can_be_mid(g, cond)]
    else:
        items = [g for g in candidates if rules.role_of(g) == role and not g.get("_mid_only")]
    return {"items": [public_outfit({"items": [{"role": role, **g}]})["items"][0]
                      for g in items]}


class OutfitEdit(BaseModel):
    date: dt.date
    chosen_formality: Annotated[int, Field(ge=1, le=5)]
    old_ids: list[int] = Field(min_length=1)
    garment_ids: list[int] = Field(min_length=1)


@router.put("/outfit")
def edit_outfit(person: Person, edit: OutfitEdit) -> dict:
    """Replace one of the day's stored outfits with an edited version."""
    date = edit.date.isoformat()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT source, outfits FROM suggestion_set WHERE person_id = ? AND date = ?"
            " AND level = ?", (person["id"], date, edit.chosen_formality),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "no suggestions stored for this day and level")
    stored = json.loads(row["outfits"])
    old_key = outfit_key(edit.old_ids)
    index = next((n for n, o in enumerate(stored) if outfit_key(o["garment_ids"]) == old_key),
                 None)
    if index is None:
        raise HTTPException(404, "outfit not among the day's suggestions")

    ctx, cond, garments, _ = day_candidates(edit.date, person, edit.chosen_formality)
    by_id = {g["id"]: g for g in garments}
    try:
        items = validate_outfit(edit.garment_ids, by_id, cond)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    # The model's sentence may name a piece that is gone; an edit gets a neutral line.
    stored[index] = {"garment_ids": [i["id"] for i in items],
                     "rationale_key": "outfit.edited_rationale"}
    with db.connect() as conn:
        conn.execute(
            "UPDATE suggestion_set SET outfits = ? WHERE person_id = ? AND date = ? AND level = ?",
            (db.dumps(stored), person["id"], date, edit.chosen_formality),
        )
        edited = {"items": items, "rationale_key": "outfit.edited_rationale"}
        try:
            old = rules.assign_roles([by_id[i] for i in edit.old_ids if i in by_id], cond)
        except ValueError:  # warmth corrected since; then the swap has no clear role
            old = []
        log_looks(conn, "edited", person, date, cond, ctx, row["source"], [edited], {
            "dropped": [{"garment_ids": edit.old_ids, "reason": "edited",
                         "swapped_out": swapped_out(old, items)}]})
    return public_outfit(edited, cond=cond, weather=ctx["weather_json"])


def localized(value, lang: str):
    """A look's text in `lang`; sets from before 0.1.14 hold one plain string."""
    if isinstance(value, dict):
        return value.get(lang) or next((text for text in value.values() if text), None)
    return value


def public_outfit(outfit: dict, lang: str = "en", cond=None, weather: dict | None = None) -> dict:
    """Only what the UI needs; no raw model output."""
    keep = ("id", "role", "category", "subcategory", "colors", "warmth", "formality",
            "thumb_path")
    return {
        **{k: localized(v, lang) if k in ("headline", "rationale") else v
           for k, v in outfit.items() if k != "items"},
        **({"tips": look_tips(outfit["items"], cond, weather)} if cond and weather else {}),
        "items": [{**{k: item[k] for k in keep if k in item},
                   **({"stopgap": True} if item.get("_relaxed") else {})}
                  for item in outfit["items"]],
    }
