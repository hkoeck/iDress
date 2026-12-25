"""Quality check of the outfit suggestions, from the append-only suggestion log.

Counts per week (or app version) how often a look has a known weakness: pieces out
of season, a light dress or top without a warm layer, bare legs in the cold, a rain
jacket on a dry day, a reason that fits every look. Reads only, needs only the
standard library, so it can run inside the production container without being part of
the image:

    uv run python scripts/eval_suggestions.py --db data/idress.db
    podman exec -i idress python - --list < scripts/eval_suggestions.py
"""

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
from collections import Counter, defaultdict

COLD_BELOW = 10  # °C effective, like MID_WANTED_BELOW in app/suggest.py
WARM_FROM = 3
SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}
CHECKS = {
    "off_season": "a piece tagged for other seasons (rain gear in rain excepted)",
    "summer_piece": "cold day, a piece tagged only for spring and/or summer",
    "thin_dress": "cold day, a light dress without a mid layer",
    "thin_top": "cold day, a light top without a mid layer",
    "bare_legs": "cold day, a dress or skirt without tights",
    "dry_rain_jacket": "dry day, a rain jacket as the outer layer",
    "stock_reason": "the German reason has a phrase that fits every look (keeps you warm, perfect)",
}
STOCK_PHRASES = re.compile(
    r"\b(h(ä|a)lt\w* (dich|euch)\b.*\b(warm|trocken)|perfekt|ideal|kuschel|wohlig|gemütlich"
    r"|bequem|stilvoll)", re.IGNORECASE)


def read(db: str, person: str | None, since: str) -> tuple[list[dict], dict]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    garments = {row["id"]: {**dict(row), "season_tags": json.loads(row["season_tags"] or "[]")}
                for row in conn.execute("SELECT * FROM garment")}
    where, params = "date >= ?", [since]
    if person:
        where += " AND person_id = (SELECT id FROM person WHERE name = ?)"
        params.append(person)
    # Rule-based looks (tests, preview, old fallbacks) say nothing about the model.
    entries = [dict(row) for row in conn.execute(
        f"SELECT * FROM suggestion_log WHERE {where} AND source = 'gemini'"
        " AND event != 'edited' ORDER BY date, id", params)]
    feedback = {
        "decisions": Counter(row[0] for row in conn.execute(
            f"SELECT decision FROM suggestion WHERE {where}", params)),
        "reasons": Counter(row[0] for row in conn.execute(
            "SELECT r.value FROM suggestion s, json_each(s.reasons) r"
            f" WHERE s.{where.replace('AND person', 'AND s.person')}", params)),
        "objected": Counter(piece_name(garments, row[0]) for row in conn.execute(
            f"SELECT piece_id FROM suggestion WHERE {where} AND piece_id IS NOT NULL", params)),
        "swapped out": Counter(
            piece_name(garments, i) for row in conn.execute(
                f"SELECT dropped FROM suggestion_log WHERE {where} AND event = 'edited'", params)
            for entry in json.loads(row[0]) for i in entry.get("swapped_out", [])),
    }
    conn.close()
    for entry in entries:
        for key in ("conditions", "weather", "outfits", "dropped"):
            entry[key] = json.loads(entry[key]) if entry[key] else None
        for look in entry["outfits"]:
            if "items" not in look:  # imported: only ids, so today's attributes
                look["items"] = with_roles([garments[i] for i in look["garment_ids"]
                                            if i in garments])
    return entries, feedback


def piece_name(garments: dict[int, dict], garment_id: int) -> str:
    return f"{garment_id} {garments.get(garment_id, {}).get('subcategory') or 'deleted'}"


def mark_rerolls(entries: list[dict]) -> None:
    """A set composed again for the same day and level: someone tapped "New".

    A changed motto composes again too and does not count. Imported sets are the
    last state of a day, so their re-rolls are lost.
    """
    seen = set()
    for entry in entries:
        key = (entry["person_id"], entry["date"], entry["level"], entry["motto"])
        composed = entry["event"] == "composed" and bool(entry["outfits"])
        entry["reroll"] = composed and key in seen
        if composed:
            seen.add(key)


def with_roles(items: list[dict]) -> list[dict]:
    """Good enough roles for looks from before the log (see assign_roles)."""
    base = {"dress": "onepiece", "skirt": "bottom", "coat": "outer"}
    items = [{**i, "role": base.get(i["category"], i["category"])} for i in items]
    tops = sorted((i for i in items if i["role"] == "top"), key=lambda i: i["warmth"])
    if len(tops) == 2 or (tops and any(i["role"] == "onepiece" for i in items)):
        tops[-1]["role"] = "mid"
    layers = sorted((i for i in items if i["role"] == "outer"),
                    key=lambda i: (i["category"] == "coat", i["warmth"],
                                   bool(i["water_resistant"])))
    if len(layers) == 2:
        layers[0]["role"] = "mid"
    return items


def weather_of(entry: dict) -> tuple[float, bool, str]:
    """Effective temperature, wet, season: as the rules saw them, else recomputed."""
    if entry["conditions"]:
        c = entry["conditions"]
        return c["temperature"], c["wet"], c["season"]
    w = entry["weather"] or {}
    low, high = (w.get("feels_min", w.get("temp_min", 15)),
                 w.get("feels_max", w.get("temp_max", 15)))
    wet = w.get("precip_probability", 0) >= 40 or w.get("precipitation", 0) >= 1.0
    return (low + high) / 2, wet, SEASONS[dt.date.fromisoformat(entry["date"]).month]


def weaknesses(items: list[dict], temperature: float, wet: bool, season: str) -> set[str]:
    cold = temperature < COLD_BELOW
    found = set()
    roles = {i["role"] for i in items}
    for item in items:
        tags = set(item["season_tags"] or [])
        if tags and season not in tags and not (wet and item["water_resistant"]):
            found.add("off_season")
        if cold and tags and tags <= {"spring", "summer"}:
            found.add("summer_piece")
        if cold and "mid" not in roles and item["warmth"] < WARM_FROM:
            if item["role"] == "onepiece":
                found.add("thin_dress")
            elif item["role"] == "top":
                found.add("thin_top")
        if cold and item["category"] in ("dress", "skirt") and "legwear" not in roles:
            found.add("bare_legs")
        if (not wet and item["role"] == "outer" and item["category"] == "outer"
                and item["water_resistant"] and item["warmth"] <= 3):
            found.add("dry_rain_jacket")
    return found


def stock_reason(look: dict) -> bool:
    reason = look.get("rationale") or ""
    return bool(STOCK_PHRASES.search(reason.get("de", "") if isinstance(reason, dict) else reason))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--db", default=os.path.join(
        os.environ.get("IDRESS_DATA_DIR", "data"), "idress.db"))
    parser.add_argument("--person", help="profile name; default: everyone")
    parser.add_argument("--since", default="0000", help="first day, YYYY-MM-DD")
    parser.add_argument("--by", choices=("week", "version"), default="week")
    parser.add_argument("--list", action="store_true", help="also print the looks concerned")
    args = parser.parse_args()

    entries, feedback = read(args.db, args.person, args.since)
    mark_rerolls(entries)
    groups: dict[str, dict] = defaultdict(
        lambda: {"looks": 0, "dropped": 0, "rerolls": 0, "pieces": set(), "found": Counter()})
    listed = []
    for entry in entries:
        year, week, _ = dt.date.fromisoformat(entry["date"]).isocalendar()
        name = f"{year}-W{week:02}" if args.by == "week" else entry["version"] or "imported"
        group = groups[name]
        group["dropped"] += len(entry["dropped"] or [])
        group["rerolls"] += entry["reroll"]
        for look in entry["outfits"]:
            found = weaknesses(look["items"], *weather_of(entry))
            if stock_reason(look):
                found.add("stock_reason")
            group["looks"] += 1
            group["pieces"].update(i["id"] for i in look["items"])
            group["found"].update(found)
            if found:
                listed.append(f"{entry['date']} level {entry['level']}: "
                              + ", ".join(f"{i['id']} {i['subcategory']}" for i in look["items"])
                              + f"  [{', '.join(sorted(found))}]")

    print(f"{'':10} looks rerolls dropped pieces  " + "  ".join(CHECKS))
    for name, group in groups.items():
        cells = []
        for check in CHECKS:
            count = group["found"][check]
            share = f"{100 * count / group['looks']:.0f}%" if group["looks"] else "-"
            cells.append(f"{count} ({share})".rjust(len(check)))
        print(f"{name:10} {group['looks']:5} {group['rerolls']:7} {group['dropped']:7}"
              f" {len(group['pieces']):6}  " + "  ".join(cells))
    print("\n" + "\n".join(f"{name}: {text}" for name, text in CHECKS.items()))
    print("rerolls: sets composed again with \"New\" (counted since 0.1.14)\n")
    for name, counts in feedback.items():
        print(f"{name}: " + (", ".join(f"{k} ×{v}" for k, v in counts.most_common(10)) or "none"))
    if args.list:
        print("\n" + "\n".join(listed))


if __name__ == "__main__":
    main()
