"""Log lines start with their level, so the server's log pipeline can read it."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = """
import logging
import app.main
logging.getLogger("app.compose").info("dropped a proposed outfit: needs exactly one outer")
logging.getLogger("app.compose").warning("composition failed: %s", "503\\nFor more information")
logging.getLogger("app.compose").debug("not shown")
logging.getLogger("httpx").info("HTTP Request: also not shown")
try:
    raise RuntimeError("boom")
except RuntimeError:
    logging.getLogger("app.morning").exception("morning loop")
"""


def test_app_log_lines_start_with_their_level():
    # A fresh interpreter: pytest puts its own handlers on the root logger.
    env = os.environ | {"IDRESS_WORKER": "0"}
    result = subprocess.run([sys.executable, "-c", SCRIPT], cwd=ROOT, env=env,
                            capture_output=True, text=True, check=True)
    lines = result.stderr.splitlines()
    assert lines[0] == "INFO: app.compose: dropped a proposed outfit: needs exactly one outer"
    assert lines[1] == "WARNING: app.compose: composition failed: 503 For more information"
    assert lines[2] == "ERROR: app.morning: morning loop"
    assert lines[3] == "Traceback (most recent call last):"
    assert "RuntimeError: boom" in result.stderr
    assert "not shown" not in result.stderr  # DEBUG, and httpx below WARNING
