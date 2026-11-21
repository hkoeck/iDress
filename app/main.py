"""iDress — FastAPI backend that also serves the PWA.

The modules: garments (wardrobe API), jobs (extraction worker), day (weather
and dress code), outfits (suggestions and feedback), morning (daily
notification), webpush, persons (profiles).
"""

import hashlib
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import day, db, demo, garments, outfits, persons, style, webpush
from .config import get_settings
from .extract import get_extractor
from .jobs import worker_loop
from .morning import morning_loop

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    persons.ensure_persons(get_settings().persons)
    db.requeue_interrupted_jobs()
    if get_settings().run_worker:
        threading.Thread(target=worker_loop, daemon=True, name="idress-worker").start()
        threading.Thread(target=morning_loop, daemon=True, name="idress-morning").start()
    yield


app = FastAPI(title="iDress", docs_url="/api/docs", lifespan=lifespan)
for module in (persons, style, garments, demo, day, outfits, webpush):
    app.include_router(module.router)


@app.get("/api/health")
def health() -> dict:
    with db.connect() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM garment").fetchone()["n"]
    settings = get_settings()
    return {"status": "ok", "version": settings.version, "garments": count,
            "extractor": get_extractor().name, "composer": settings.composer,
            "notifier": settings.notifier}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


def shell_version() -> str:
    """Hash over the app shell files; changes whenever one of them does."""
    digest = hashlib.sha256()
    for path in sorted(STATIC_DIR.rglob("*")):
        if path.is_file() and path.suffix in {".html", ".js", ".css", ".woff2", ".webmanifest"}:
            digest.update(path.relative_to(STATIC_DIR).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


@app.get("/sw.js")
def service_worker() -> Response:
    # The service worker must be served from the root, or its scope is too narrow.
    source = (STATIC_DIR / "sw.js").read_text().replace("__SHELL_VERSION__", shell_version())
    return Response(source, media_type="application/javascript",
                    headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
