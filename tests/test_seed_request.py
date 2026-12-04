from app.config import get_settings


def test_without_the_flag_the_route_is_absent(client, isolated_settings):
    assert client.get("/api/health").json()["seed_request"] is False

    response = client.post("/api/seed-request")

    assert response.status_code == 404
    assert not (isolated_settings.data_dir / ".seed-request").exists()


def test_with_the_flag_the_request_file_is_written(client, monkeypatch):
    monkeypatch.setenv("IDRESS_SEED_REQUEST", "1")
    get_settings.cache_clear()
    request_file = get_settings().data_dir / ".seed-request"
    assert client.get("/api/health").json()["seed_request"] is True

    response = client.post("/api/seed-request")

    assert response.status_code == 202
    assert request_file.exists() and request_file.stat().st_size == 0
    # A second tap before the host picks the file up changes nothing.
    assert client.post("/api/seed-request").status_code == 202


def test_only_exactly_one_enables_it(client, monkeypatch):
    monkeypatch.setenv("IDRESS_SEED_REQUEST", "true")
    get_settings.cache_clear()

    assert client.post("/api/seed-request").status_code == 404
