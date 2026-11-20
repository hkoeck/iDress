import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Every test gets its own data dir and the fake extractor."""
    monkeypatch.setenv("IDRESS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("IDRESS_EXTRACTOR", "fake")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()
