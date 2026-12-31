"""iDress — FastAPI backend that also serves the PWA.

The modules: garments (wardrobe API), jobs (extraction worker), day (weather
and dress code), outfits (suggestions and feedback), gaps (what the wardrobe
lacks), check (a second look at the stored values), morning (daily
notification), webpush, persons (profiles), gemini_key (the key for Gemini).
"""

import hashlib
import logging
import threading
from contextlib import asynccontextmanager
from http.cookies import SimpleCookie
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import (
    basics,
    check,
    day,
    db,
    demo,
    gaps,
    garments,
    gemini_key,
    outfits,
    persons,
    style,
    webpush,
)
from .compose import get_composer
from .config import get_settings
from .jobs import worker_loop
from .morning import morning_loop


class LevelFormatter(logging.Formatter):
    """Keep a message on one line: a second line, as in httpx's errors, has no
    level and would count as an error. Tracebacks stay as they are."""

    def formatMessage(self, record):
        return " ".join(super().formatMessage(record).splitlines())


# The level leads each line, as in uvicorn's own lines, so the server's log
# pipeline reads it; without a handler Python prints bare messages to stderr,
# which journald files as errors, and drops everything below WARNING.
_handler = logging.StreamHandler()
_handler.setFormatter(LevelFormatter("%(levelname)s: %(name)s: %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[_handler])
# httpx logs every outgoing request at INFO; failures surface through our own logs.
logging.getLogger("httpx").setLevel(logging.WARNING)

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


class DatasetMiddleware:
    """Point each request at the real data or, with the demo cookie, the demo world.

    Plain ASGI rather than BaseHTTPMiddleware, so the context variable reaches
    the endpoint (sync endpoints run in a thread pool that copies the context).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        cookies = SimpleCookie(dict(scope["headers"]).get(b"cookie", b"").decode("latin-1"))
        name = "demo" if cookies.get(demo.COOKIE) and cookies[demo.COOKIE].value == "1" else "main"
        if name == "demo":
            await run_in_threadpool(demo.ensure_demo)
        with db.use_dataset(name):
            await self.app(scope, receive, send)


app = FastAPI(title="iDress", docs_url="/api/docs", lifespan=lifespan)
app.add_middleware(DatasetMiddleware)
for module in (gemini_key, persons, style, garments, basics, gaps, check, demo, day, outfits,
               webpush):
    app.include_router(module.router)


@app.exception_handler(gemini_key.MissingKey)
def missing_key(_request: Request, _exc: gemini_key.MissingKey) -> JSONResponse:
    return JSONResponse({"detail": "needs a Gemini key"}, status_code=409)


@app.get("/api/health")
def health() -> dict:
    with db.connect() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM garment").fetchone()["n"]
    settings = get_settings()
    key_status = gemini_key.status()
    # A missing key is a step still to do, not a fault; a wrong setting is one.
    composer = settings.composer if key_status == "missing" else get_composer().name
    return {"status": "ok", "version": settings.version, "demo": db.current_dataset() == "demo",
            "garments": count,
            "extractor": settings.extractor, "composer": composer, "gemini_key": key_status,
            "notifier": settings.notifier, "seed_request": settings.seed_request}


@app.post("/api/seed-request", status_code=202)
def seed_request() -> dict:
    """Ask the host to replace the preview data with a copy of production.

    Only the preview sets IDRESS_SEED_REQUEST=1; elsewhere the route answers 404.
    A host path unit watches the file, stops the container and reseeds it.
    """
    settings = get_settings()
    if not settings.seed_request:
        raise HTTPException(404, "Not Found")
    (settings.data_dir / ".seed-request").touch()
    return {"requested": True}


@app.api_route("/", methods=["GET", "HEAD"])  # site monitors probe with HEAD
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


class ShellStaticFiles(StaticFiles):
    """Static files the browser must revalidate before each use.

    Without Cache-Control, browsers apply heuristic freshness and keep running the
    old JavaScript after an update. With no-cache they ask with the ETag first,
    which costs a 304 per file on the LAN.
    """

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", ShellStaticFiles(directory=STATIC_DIR), name="static")
