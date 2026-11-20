"""Settings from the environment, in one place.

Read once per process via `get_settings()`. Tests change the environment and
call `get_settings.cache_clear()`.
"""

import os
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
    retry_base_s: float
    temp_offset: float
    rest_days: int

    @property
    def db_path(self) -> Path:
        return self.data_dir / "idress.db"

    @property
    def photo_dir(self) -> Path:
        return self.data_dir / "photos"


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
        # Placeholder location (Vienna) until the real one is known.
        lat=float(env.get("IDRESS_LAT", "48.21")),
        lon=float(env.get("IDRESS_LON", "16.37")),
        # Tests switch the background worker off and run jobs synchronously.
        run_worker=env.get("IDRESS_WORKER", "1") != "0",
        retry_base_s=float(env.get("IDRESS_RETRY_BASE_S", "10")),
        # > 0: "I get cold easily"; the day is treated as that many degrees colder.
        temp_offset=float(env.get("IDRESS_TEMP_OFFSET", "0")),
        # Tops, bottoms and one-pieces rest this many days after being worn.
        rest_days=int(env.get("IDRESS_REST_DAYS", "2")),
    )
