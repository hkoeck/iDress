"""The Gemini key: from the environment, or entered in the app.

GEMINI_API_KEY wins. Otherwise the key lies in a file of its own in the data
directory, like the VAPID key: not in the database, so it is in no dump and in
no copy of the data. It is never returned by the API and never logged.
"""

import os
import re
import tempfile
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import db
from .config import get_settings

API_BASE = "https://generativelanguage.googleapis.com/v1beta"
CHECK_TIMEOUT_S = 15

router = APIRouter(prefix="/api/gemini-key", tags=["setup"])


class MissingKey(RuntimeError):
    """Gemini is switched on, but there is no key yet; answered as a 409 (main.py)."""

    def __init__(self):
        super().__init__("needs a Gemini key: set GEMINI_API_KEY or enter it in the app")


def _path() -> Path:
    return get_settings().data_dir / "gemini_key"


def _stored() -> str | None:
    try:
        return _path().read_text().strip() or None
    except OSError:
        return None


def current() -> str | None:
    """Read each time, so a key saved in the app counts at once in every thread."""
    return get_settings().gemini_api_key or _stored()


def require() -> str:
    key = current()
    if key is None:
        raise MissingKey
    return key


def status() -> Literal["unused", "env", "app", "missing"]:
    settings = get_settings()
    if "gemini" not in (settings.extractor, settings.composer):
        return "unused"
    if settings.gemini_api_key:
        return "env"
    return "app" if _stored() else "missing"


def stand_in() -> bool:
    """The demo works without a key too: rules and stand-in values replace Gemini."""
    return db.current_dataset() == "demo" and current() is None


def _client() -> httpx.Client:
    return httpx.Client(timeout=CHECK_TIMEOUT_S)


def check(key: str) -> None:
    """Ask Gemini for the configured models: costs nothing and proves the key."""
    settings = get_settings()
    # Printable ASCII only: anything else cannot be sent as a header.
    if not re.fullmatch(r"[!-~]{1,200}", key):
        raise HTTPException(400, "invalid Gemini key")
    with _client() as client:
        for model in sorted({settings.gemini_model, settings.gemini_compose_model}):
            try:
                response = client.get(f"{API_BASE}/models/{model}",
                                      headers={"x-goog-api-key": key})
            except httpx.HTTPError as exc:
                raise HTTPException(
                    503, f"Gemini could not check the key ({type(exc).__name__})") from None
            if response.status_code in (400, 401, 403):
                raise HTTPException(400, "invalid Gemini key")
            if response.status_code != 200:
                raise HTTPException(
                    503, f"Gemini could not check the key (HTTP {response.status_code})")


def _changeable() -> None:
    if db.current_dataset() == "demo":
        raise HTTPException(409, "the Gemini key cannot be changed in the demo")
    if status() in ("unused", "env"):
        raise HTTPException(409, "the Gemini key is set on the server")


class KeyIn(BaseModel):
    key: str


@router.put("")
def save_key(body: KeyIn) -> dict:
    _changeable()
    key = body.key.strip()
    check(key)
    # mkstemp creates the file with mode 600; replace() swaps it in complete.
    fd, temp = tempfile.mkstemp(dir=_path().parent, prefix=".gemini-key-")
    with os.fdopen(fd, "w") as file:
        file.write(key)
    os.replace(temp, _path())
    return {"gemini_key": status()}


@router.delete("")
def delete_key() -> dict:
    _changeable()
    _path().unlink(missing_ok=True)
    return {"gemini_key": status()}
