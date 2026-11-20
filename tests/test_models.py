import json

import pytest

from app import db
from app.main import process_pending_jobs
from app.models import GarmentAttributes, gemini_schema
from tests.conftest import seed_garment, upload

VALID = {
    "category": "top", "subcategory": "oxford shirt",
    "colors": [{"name": "white", "hex": "#ffffff"}], "pattern": "solid",
    "warmth": 2, "formality": 3,
}


@pytest.mark.parametrize("body", [
    {"warmth": 7}, {"warmth": 0}, {"formality": 6}, {"category": "hat"},
    {"pattern": "dotted"}, {"status": "lost"}, {"season_tags": ["monsoon"]},
    {"colors": [{"name": "red", "hex": "red"}]},
])
def test_patch_rejects_invalid_values(client, body):
    garment_id = seed_garment()
    assert client.patch(f"/api/garments/{garment_id}", json=body).status_code == 422


def test_patch_accepts_valid_values(client):
    garment_id = seed_garment()
    response = client.patch(
        f"/api/garments/{garment_id}",
        json={"category": "outer", "season_tags": ["winter"], "status": "laundry"},
    )
    assert response.status_code == 200
    assert response.json()["season_tags"] == ["winter"]


def test_attributes_defaults_and_extra_keys():
    attrs = GarmentAttributes.model_validate({**VALID, "_provider": "x"})
    assert attrs.materials == []
    assert attrs.water_resistant is False


def test_gemini_schema_is_self_contained():
    schema = gemini_schema(GarmentAttributes)
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text and "title" not in text
    assert schema["properties"]["category"]["enum"][0] == "top"
    assert schema["properties"]["warmth"]["maximum"] == 5
    assert schema["properties"]["colors"]["items"]["required"] == ["name", "hex"]


def test_out_of_range_extractor_output_marks_the_garment_as_error(client, monkeypatch):
    from app import main

    class OutOfRange:
        name = "test"

        def extract(self, *args):
            return {**VALID, "warmth": 9, "_provider": "test"}

    monkeypatch.setattr(main, "get_extractor", lambda: OutOfRange())
    garment_id = upload(client)
    process_pending_jobs()

    garment = client.get(f"/api/garments/{garment_id}").json()
    assert garment["extract_state"] == "error"
    assert garment["warmth"] is None
    assert garment["gemini_raw"]["warmth"] == 9
    with db.connect() as conn:
        job = conn.execute("SELECT last_error FROM job").fetchone()
    assert "warmth" in job["last_error"]
