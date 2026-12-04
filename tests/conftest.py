import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import context, db
from app.config import get_settings

WEATHER = {
    "temp_min": 8.0, "temp_max": 14.0, "precipitation": 0.0,
    "precip_probability": 10, "wind_max": 12.0, "weather_code": 2,
    "source": "test",
}

HERWIG, KERSTIN = 1, 2

# A Monday, so the mocked work calendar applies.
MONDAY = "2026-11-23"


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Every test gets its own data dir, the fake extractor and no worker thread."""
    monkeypatch.setenv("IDRESS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("IDRESS_EXTRACTOR", "fake")
    monkeypatch.setenv("IDRESS_WORKER", "0")
    monkeypatch.setenv("IDRESS_RETRY_BASE_S", "0")
    monkeypatch.setenv("IDRESS_PERSONS", "Herwig,Kerstin")
    for name in ("GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_COMPOSE_MODEL", "IDRESS_COMPOSER",
                 "IDRESS_NOTIFIER", "IDRESS_PUBLIC_URL", "IDRESS_VAPID_SUBJECT",
                 "IDRESS_SEED_REQUEST", "NTFY_URL", "NTFY_TOPIC", "NTFY_USER", "NTFY_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


@pytest.fixture
def weather_calls(monkeypatch):
    """Replace Open-Meteo; the list records the dates asked for."""
    calls = []

    def fake_fetch(date):
        calls.append(date)
        return dict(WEATHER)

    monkeypatch.setattr(context, "fetch_weather", fake_fetch)
    return calls


@pytest.fixture
def client(weather_calls):
    from app.main import app

    # Requests are made as Herwig (person 1) unless a test says otherwise.
    with TestClient(app, headers={"X-Person": str(HERWIG)}) as test_client:
        # In tests, workdays are business (4) for both profiles.
        for person in (HERWIG, KERSTIN):
            test_client.patch(f"/api/persons/{person}", json={"weekday_level": 4})
        yield test_client


def jpeg_bytes(color=(30, 60, 160), size=(64, 48)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "JPEG")
    return buffer.getvalue()


def upload(client, color=(30, 60, 160), name="photo.jpg", lang="de", person=None):
    response = client.post(
        f"/api/garments?lang={lang}",
        files={"photo": (name, jpeg_bytes(color), "image/jpeg")},
        headers={"X-Person": str(person)} if person else None,
    )
    assert response.status_code == 202, response.text
    return response.json()["id"]


def seed_garment(**fields) -> int:
    """Insert a fully analysed garment directly into the database."""
    row = {
        "category": "top", "subcategory": "tshirt", "pattern": "solid",
        "warmth": 3, "formality": 3, "status": "active", "extract_state": "done",
        "colors": db.dumps([{"name": "blue", "hex": "#2040a0"}]),
        "season_tags": db.dumps([]), "photo_path": "x.jpg", "thumb_path": "x_thumb.jpg",
        "owner_id": HERWIG,
    }
    row.update(fields)
    for key in ("colors", "season_tags", "materials"):
        if isinstance(row.get(key), list):
            row[key] = db.dumps(row[key])
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    with db.connect() as conn:
        return conn.execute(
            f"INSERT INTO garment ({columns}) VALUES ({marks})", list(row.values())
        ).lastrowid
