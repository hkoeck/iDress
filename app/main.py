"""iDress — FastAPI backend that also serves the PWA.

The modules: garments (wardrobe API), jobs (extraction worker), day (weather
and dress code), outfits (suggestions and feedback), morning (daily
notification), webpush, persons (profiles).
"""

import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import day, db, garments, outfits, persons, style, webpush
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
for module in (persons, style, garments, day, outfits, webpush):
    app.include_router(module.router)


@app.get("/api/health")
def health() -> dict:
    with db.connect() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM garment").fetchone()["n"]
    settings = get_settings()
    return {"status": "ok", "garments": count, "extractor": get_extractor().name,
            "composer": settings.composer, "notifier": settings.notifier}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
def service_worker() -> FileResponse:
    # The service worker must be served from the root, or its scope is too narrow.
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
