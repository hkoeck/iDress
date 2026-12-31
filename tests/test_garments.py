import asyncio
import re
from pathlib import Path

from app import db, garments, jobs
from app.jobs import process_pending_jobs
from app.models import Category
from tests.conftest import jpeg_bytes, seed_garment, upload


def test_health(client):
    body = client.get("/api/health").json()
    assert body == {"status": "ok", "version": body["version"], "demo": False, "garments": 0,
                    "extractor": "fake", "composer": "fake", "gemini_key": "unused",
                    "notifier": "log", "seed_request": False}


def test_upload_is_pending_until_the_job_runs(client):
    garment_id = upload(client)

    garment = client.get(f"/api/garments/{garment_id}").json()
    assert garment["extract_state"] == "pending"
    assert garment["category"] is None

    assert process_pending_jobs() == 1

    garment = client.get(f"/api/garments/{garment_id}").json()
    assert garment["extract_state"] == "done"
    assert garment["category"] in {category.value for category in Category}
    assert 1 <= garment["warmth"] <= 5
    assert garment["colors"][0]["name"] == "blue"
    assert garment["gemini_raw"]["_provider"] == "fake"
    assert garment["confirmed_at"] is None


def test_upload_stores_full_image_and_thumbnail(client, isolated_settings):
    garment_id = upload(client)
    garment = client.get(f"/api/garments/{garment_id}").json()
    assert (isolated_settings.photo_dir / garment["photo_path"]).is_file()
    assert (isolated_settings.photo_dir / garment["thumb_path"]).is_file()

    for size in ("thumb", "full"):
        response = client.get(f"/api/garments/{garment_id}/photo?size={size}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/jpeg"


def test_empty_upload_is_rejected(client):
    response = client.post("/api/garments", files={"photo": ("a.jpg", b"", "image/jpeg")})
    assert response.status_code == 400


def test_non_image_upload_is_rejected(client):
    response = client.post(
        "/api/garments", files={"photo": ("a.jpg", b"not an image", "image/jpeg")}
    )
    assert response.status_code == 415


def test_photos_are_processed_outside_the_event_loop(client, monkeypatch):
    in_loop = []
    original = garments.process_upload

    def spy(raw, photo_dir):
        try:
            asyncio.get_running_loop()
            in_loop.append(True)
        except RuntimeError:
            in_loop.append(False)
        return original(raw, photo_dir)

    monkeypatch.setattr(garments, "process_upload", spy)
    garment_id = upload(client)
    files = {"photo": ("a.jpg", jpeg_bytes(), "image/jpeg")}
    assert client.put(f"/api/garments/{garment_id}/photo", files=files).status_code == 200
    assert in_loop == [False, False]


def test_an_invalid_date_is_a_client_error(client):
    assert client.get("/api/context?date=foo").status_code == 422
    assert client.get("/api/suggestions/alternatives?role=top&date=foo").status_code == 422
    for date in ("foo", 5):
        assert client.post("/api/suggestions", json={"date": date}).status_code == 422


def test_list_filters(client):
    top = seed_garment(category="top", subcategory="oxford_shirt")
    shoes = seed_garment(category="shoes", subcategory="loafers", confirmed_at="2026-11-01")
    laundry = seed_garment(category="bottom", status="laundry", user_notes="favourite")

    def ids(query=""):
        return [item["id"] for item in client.get(f"/api/garments{query}").json()["items"]]

    assert ids() == [laundry, shoes, top]
    assert ids("?category=shoes") == [shoes]
    assert ids("?status=laundry") == [laundry]
    assert ids("?unconfirmed=true") == [laundry, top]
    assert ids("?q=oxford") == [top]
    assert ids("?q=favourite") == [laundry]

    body = client.get("/api/garments").json()
    assert body["unreviewed"] == 2
    assert body["pending"] == 0


def test_get_unknown_garment(client):
    assert client.get("/api/garments/999").status_code == 404


def test_patch_updates_fields_and_confirms(client):
    garment_id = seed_garment()
    response = client.patch(
        f"/api/garments/{garment_id}",
        json={"warmth": 5, "water_resistant": True, "colors": [{"name": "red", "hex": "#f00"}],
              "confirm": True},
    )
    assert response.status_code == 200
    garment = response.json()
    assert garment["warmth"] == 5
    assert garment["water_resistant"] is True
    assert garment["colors"] == [{"name": "red", "hex": "#f00"}]
    assert garment["confirmed_at"] is not None


def test_patch_without_editable_fields(client):
    garment_id = seed_garment()
    assert client.patch(f"/api/garments/{garment_id}", json={"id": 7}).status_code == 400


def test_patch_unknown_garment(client):
    assert client.patch("/api/garments/999", json={"warmth": 2}).status_code == 404


def test_delete_removes_row_and_files(client, isolated_settings):
    garment_id = upload(client)
    garment = client.get(f"/api/garments/{garment_id}").json()

    assert client.delete(f"/api/garments/{garment_id}").status_code == 204
    assert client.get(f"/api/garments/{garment_id}").status_code == 404
    assert not (isolated_settings.photo_dir / garment["photo_path"]).exists()
    assert not (isolated_settings.photo_dir / garment["thumb_path"]).exists()
    assert client.delete(f"/api/garments/{garment_id}").status_code == 404


def test_reprocess_queues_a_new_extraction(client):
    garment_id = upload(client)
    process_pending_jobs()

    response = client.post(f"/api/garments/{garment_id}/reprocess?lang=en")
    assert response.status_code == 202
    assert client.get(f"/api/garments/{garment_id}").json()["extract_state"] == "pending"

    assert process_pending_jobs() == 1
    assert client.get(f"/api/garments/{garment_id}").json()["extract_state"] == "done"
    assert client.post("/api/garments/999/reprocess").status_code == 404


def test_failing_extraction_marks_the_garment_as_error(client, monkeypatch):
    class Broken:
        name = "broken"

        def extract(self, *args):
            raise RuntimeError("model down")

    monkeypatch.setattr(jobs, "get_extractor", lambda: Broken())
    garment_id = upload(client)
    process_pending_jobs()

    assert client.get(f"/api/garments/{garment_id}").json()["extract_state"] == "error"
    with db.connect() as conn:
        job = conn.execute("SELECT * FROM job").fetchone()
    assert job["status"] == "error"
    assert "model down" in job["last_error"]


def test_index_and_service_worker_are_served(client):
    assert "iDress" in client.get("/").text
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]


def test_static_files_are_revalidated(client):
    # Without Cache-Control, phones kept the old JavaScript after an update (#28).
    response = client.get("/static/js/app.js")
    assert response.headers["cache-control"] == "no-cache"
    again = client.get("/static/js/app.js", headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304


def test_service_worker_installs_past_the_http_cache(client):
    source = client.get("/sw.js").text
    assert 'cache: "reload"' in source
    assert "cache.addAll(fresh)" in source


def test_jpeg_helper_produces_an_image():
    assert jpeg_bytes().startswith(b"\xff\xd8")


def test_service_worker_version_follows_the_files(client, tmp_path, monkeypatch):
    from app import main

    first = client.get("/sw.js").text
    assert "__SHELL_VERSION__" not in first and "idress-shell-" in first
    assert client.get("/sw.js").text == first

    static = tmp_path / "static"
    static.mkdir()
    (static / "sw.js").write_text('const SHELL = "idress-shell-__SHELL_VERSION__";')
    (static / "app.js").write_text("one")
    monkeypatch.setattr(main, "STATIC_DIR", static)
    before = main.shell_version()
    (static / "app.js").write_text("two")
    assert main.shell_version() != before


def test_oversized_upload_is_rejected(client, monkeypatch):
    from app import garments

    monkeypatch.setattr(garments, "MAX_UPLOAD", 100)
    response = client.post("/api/garments", files={"photo": ("a.jpg", jpeg_bytes(), "image/jpeg")})
    assert response.status_code == 413


def test_index_answers_head_for_site_monitors(client):
    response = client.head("/")
    assert response.status_code == 200
    assert response.content == b""


def test_scan_offers_camera_and_photo_library():
    html = (Path(__file__).resolve().parent.parent / "static" / "index.html").read_text()
    camera = re.search(r'<input[^>]*id="file-input"[^>]*>', html).group()
    library = re.search(r'<input[^>]*id="library-input"[^>]*>', html).group()
    assert "capture=" in camera
    assert "capture=" not in library and "multiple" in library
