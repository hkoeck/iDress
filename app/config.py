"""Settings from the environment, in one place.

Read once per process via `get_settings()`. Tests change the environment and
call `get_settings.cache_clear()`.
"""

import os
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    extractor: str
    gemini_api_key: str | None
    gemini_model: str
    gemini_compose_model: str
    composer: str
    lat: float
    lon: float
    run_worker: bool
    persons: list[str]
    version: str
    retry_base_s: float
    notifier: str
    ntfy_url: str | None
    ntfy_topic: str | None
    ntfy_user: str | None
    ntfy_password: str | None
    public_url: str | None
    vapid_subject: str | None
    seed_request: bool

    @property
    def db_path(self) -> Path:
        return self.data_dir / "idress.db"

    @property
    def photo_dir(self) -> Path:
        return self.data_dir / "photos"


def _version() -> str:
    """The app version from pyproject.toml (also present in the container)."""
    try:
        with open(PROJECT_DIR / "pyproject.toml", "rb") as file:
            return tomllib.load(file)["project"]["version"]
    except (OSError, KeyError):
        return "unknown"


@lru_cache
def get_settings() -> Settings:
    env = os.environ
    return Settings(
        data_dir=Path(env.get("IDRESS_DATA_DIR", PROJECT_DIR / "data")),
        extractor=env.get("IDRESS_EXTRACTOR", "fake").lower(),
        gemini_api_key=env.get("GEMINI_API_KEY") or None,
        gemini_model=env.get("GEMINI_MODEL", "gemini-flash-lite-latest"),
        gemini_compose_model=env.get(
            "GEMINI_COMPOSE_MODEL", env.get("GEMINI_MODEL", "gemini-flash-lite-latest")
        ),
        composer=env.get("IDRESS_COMPOSER", "heuristic").lower(),
        # Location of the household (Vienna).
        lat=float(env.get("IDRESS_LAT", "48.21")),
        lon=float(env.get("IDRESS_LON", "16.37")),
        # Tests switch the background worker off and run jobs synchronously.
        run_worker=env.get("IDRESS_WORKER", "1") != "0",
        # Profiles created at startup, e.g. "Herwig,Kerstin". Personal settings
        # (temperature offset, morning time, rest days, language) live in the
        # profile and are edited in the app.
        version=_version(),
        persons=[name.strip() for name in env.get("IDRESS_PERSONS", "").split(",")
                 if name.strip()],
        retry_base_s=float(env.get("IDRESS_RETRY_BASE_S", "10")),
        notifier=env.get("IDRESS_NOTIFIER", "log").lower(),
        ntfy_url=env.get("NTFY_URL") or None,
        ntfy_topic=env.get("NTFY_TOPIC") or None,
        ntfy_user=env.get("NTFY_USER") or None,
        ntfy_password=env.get("NTFY_PASSWORD") or None,
        # Base URL the notification links to, e.g. https://idress.example.org
        public_url=env.get("IDRESS_PUBLIC_URL") or None,
        # Contact claim in Web Push requests ("mailto:..." or an https URL);
        # defaults to IDRESS_PUBLIC_URL.
        vapid_subject=env.get("IDRESS_VAPID_SUBJECT") or None,
        # Preview only: the app may ask the host to reload the production data
        # (POST /api/seed-request writes <data_dir>/.seed-request).
        seed_request=env.get("IDRESS_SEED_REQUEST") == "1",
    )
