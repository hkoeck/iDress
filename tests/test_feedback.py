import json

import httpx

from app import compose, db
from app.compose import GeminiComposer
from app.config import get_settings
from app.suggest import resting
from tests.conftest import MONDAY, seed_garment

TUESDAY = "2026-11-24"


def outfit_ids(formality=4):
    return [seed_garment(category=c, warmth=3, formality=formality, subcategory=c)
            for c in ("top", "bottom", "shoes", "outer")]


def garment(client, garment_id):
    return client.get(f"/api/garments/{garment_id}").json()


def test_worn_updates_wear_count_and_date(client):
    ids = outfit_ids()
    response = client.post("/api/suggestions/feedback",
                           json={"date": MONDAY, "garment_ids": ids, "decision": "worn"})
    assert response.status_code == 200
    assert response.json()["outfit_key"] == ",".join(map(str, sorted(ids)))
    top = garment(client, ids[0])
    assert (top["wear_count"], top["last_worn_at"]) == (1, MONDAY)

    # Marking the same outfit again, or another outfit with the same top, the
    # same day does not count twice.
    client.post("/api/suggestions/feedback",
                json={"date": MONDAY, "garment_ids": ids, "decision": "worn"})
    other = [ids[0], seed_garment(category="bottom", formality=4)]
    client.post("/api/suggestions/feedback",
                json={"date": MONDAY, "garment_ids": other, "decision": "worn"})
    assert garment(client, ids[0])["wear_count"] == 1


def test_a_new_decision_replaces_the_old_one(client):
    ids = outfit_ids()
    for decision in ("accepted", "rejected"):
        client.post("/api/suggestions/feedback",
                    json={"date": MONDAY, "garment_ids": ids, "decision": decision})
    with db.connect() as conn:
        rows = conn.execute("SELECT decision FROM suggestion").fetchall()
    assert [row["decision"] for row in rows] == ["rejected"]
    assert garment(client, ids[0])["wear_count"] == 0


def test_feedback_validation(client):
    ids = outfit_ids()
    bad = {"date": MONDAY, "garment_ids": ids, "decision": "loved"}
    assert client.post("/api/suggestions/feedback", json=bad).status_code == 422
    empty = {"date": MONDAY, "garment_ids": [], "decision": "worn"}
    assert client.post("/api/suggestions/feedback", json=empty).status_code == 422
    unknown = {"date": MONDAY, "garment_ids": [999], "decision": "worn"}
    assert client.post("/api/suggestions/feedback", json=unknown).status_code == 404


def test_suggestions_carry_the_decision(client):
    ids = outfit_ids()
    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    assert body["outfits"][0]["decision"] is None
    shown = [item["id"] for item in body["outfits"][0]["items"]]
    assert sorted(shown) == sorted(ids)

    client.post("/api/suggestions/feedback",
                json={"date": MONDAY, "garment_ids": shown, "decision": "accepted"})
    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    assert body["outfits"][0]["decision"] == "accepted"


def test_worn_items_rest_the_next_days(client):
    ids = outfit_ids()
    spare_top = seed_garment(category="top", warmth=3, formality=4)
    spare_bottom = seed_garment(category="bottom", warmth=3, formality=4)
    client.post("/api/suggestions/feedback",
                json={"date": MONDAY, "garment_ids": ids, "decision": "worn"})

    body = client.post("/api/suggestions", json={"date": TUESDAY}).json()
    used = {item["id"] for outfit in body["outfits"] for item in outfit["items"]}
    # The worn top and bottom rest; shoes and outer layer may be worn again.
    assert ids[0] not in used and ids[1] not in used
    assert {spare_top, spare_bottom, ids[2], ids[3]} == used


def test_resting_rules():
    worn = {"category": "top", "last_worn_at": MONDAY}
    assert resting(worn, TUESDAY, 2)
    assert resting(worn, "2026-11-25", 2)
    assert not resting(worn, "2026-11-26", 2)
    assert not resting(worn, MONDAY, 2)  # the same day still shows it
    assert not resting({**worn, "category": "shoes"}, TUESDAY, 2)
    assert not resting(worn, TUESDAY, 0)


def test_recent_decisions_go_into_the_prompt(client, monkeypatch):
    monkeypatch.setenv("IDRESS_COMPOSER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    get_settings.cache_clear()
    prompts = []

    def handler(request):
        prompts.append(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        text = json.dumps({"outfits": []})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})

    monkeypatch.setattr(compose, "_composer", GeminiComposer(
        "k", "m", client=httpx.Client(transport=httpx.MockTransport(handler))))

    ids = outfit_ids()
    client.post("/api/suggestions/feedback", json={
        "date": "2026-11-20", "garment_ids": ids, "decision": "rejected",
        "comment": "too stiff",
    })
    client.post("/api/suggestions", json={"date": MONDAY})

    assert "rejected: top" in prompts[-1]
    assert '"too stiff"' in prompts[-1]


def counting_composer(monkeypatch):
    """The heuristic composer, counting how often it is asked."""
    from app import outfits

    calls = []

    class Counting(compose.HeuristicComposer):
        def compose(self, *args, **kwargs):
            calls.append(kwargs.get("refresh"))
            return super().compose(*args, **kwargs)

    monkeypatch.setattr(outfits, "get_composer", lambda: Counting())
    return calls


def shown(body):
    return [[item["id"] for item in o["items"]] for o in body["outfits"]]


def test_the_day_keeps_its_suggestions_after_feedback(client, monkeypatch):
    calls = counting_composer(monkeypatch)
    outfit_ids()
    first = client.post("/api/suggestions", json={"date": MONDAY}).json()
    ids = shown(first)[0]
    client.post("/api/suggestions/feedback",
                json={"date": MONDAY, "garment_ids": ids, "decision": "worn"})
    again = client.post("/api/suggestions", json={"date": MONDAY}).json()
    assert shown(again) == shown(first)
    assert again["outfits"][0]["decision"] == "worn"
    assert calls == [False]


def test_refresh_composes_again_but_keeps_worn_outfits_first(client, monkeypatch):
    calls = counting_composer(monkeypatch)
    ids = outfit_ids()
    client.post("/api/suggestions/feedback",
                json={"date": MONDAY, "garment_ids": ids, "decision": "worn"})
    body = client.post("/api/suggestions", json={"date": MONDAY, "refresh": True}).json()
    assert calls == [True]
    assert sorted(shown(body)[0]) == sorted(ids)
    assert body["outfits"][0]["decision"] == "worn"

    # Another level, other outfits; the worn one is still there.
    seed_garment(category="top", warmth=3, formality=2)
    body = client.post("/api/suggestions", json={"date": MONDAY, "chosen_formality": 2}).json()
    assert sorted(shown(body)[0]) == sorted(ids)


def test_a_stored_set_with_a_deleted_garment_is_composed_again(client, monkeypatch):
    calls = counting_composer(monkeypatch)
    ids = outfit_ids()
    seed_garment(category="top", warmth=3, formality=4)
    client.post("/api/suggestions", json={"date": MONDAY})
    client.delete(f"/api/garments/{ids[0]}")
    body = client.post("/api/suggestions", json={"date": MONDAY}).json()
    assert len(calls) == 2
    assert all(ids[0] not in outfit for outfit in shown(body))


def test_an_empty_day_is_composed_again(client, monkeypatch):
    calls = counting_composer(monkeypatch)
    assert client.post("/api/suggestions", json={"date": MONDAY}).json()["outfits"] == []
    outfit_ids()
    assert len(client.post("/api/suggestions", json={"date": MONDAY}).json()["outfits"]) == 1
    assert len(calls) == 2


def test_recently_suggested_counts_days_not_sets(client):
    from app.outfits import recently_suggested

    with db.connect() as conn:
        for date, level in (("2026-11-20", 3), ("2026-11-22", 2), ("2026-11-22", 3),
                            ("2026-11-23", 3)):
            conn.execute(
                "INSERT INTO suggestion_set (person_id, date, level, lang, source, outfits)"
                " VALUES (1, ?, ?, 'de', 'heuristic', ?)",
                (date, level, db.dumps([{"garment_ids": [7]}])))
    person = {"id": 1}
    assert recently_suggested(person, MONDAY) == {7: 2}
    assert recently_suggested(person, MONDAY, include_day=True) == {7: 3}
