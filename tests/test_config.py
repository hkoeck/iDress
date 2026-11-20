from app.config import get_settings


def test_data_dir_comes_from_env(tmp_path):
    settings = get_settings()
    assert settings.data_dir == tmp_path / "data"
    assert settings.db_path == tmp_path / "data" / "idress.db"
    assert settings.photo_dir == tmp_path / "data" / "photos"


def test_defaults(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.extractor == "fake"
    assert settings.gemini_model == "gemini-flash-lite-latest"
