# iDress — one container: FastAPI serves the API and the PWA.
# Build:  podman build --format docker -t idress:<version> .   (docker format keeps HEALTHCHECK)
# Run:    podman run -d -p 8099:8099 -v idress-data:/data --env-file idress.env idress:<version>

# Pinned to the patch release and the same base as f1-board, so the host shares
# its layers; CI tests on the same tag. A base bump ships with the next release.
FROM docker.io/library/python:3.15.2-slim

# tzdata: the morning notification and "today" follow local time (TZ).
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

# The same uv version as in .forgejo/workflows and .github/workflows.
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app app
COPY static static
COPY demo demo
COPY LICENSE ./

RUN useradd --uid 1000 --create-home idress \
 && mkdir /data && chown idress:idress /data
USER idress

ENV PATH="/app/.venv/bin:$PATH" \
    IDRESS_DATA_DIR=/data \
    TZ=Europe/Vienna

VOLUME /data
EXPOSE 8099

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8099/api/health', timeout=4)"

# Behind Traefik: trust the forwarded headers so redirects and URLs use https.
# The graceful timeout stays below podman's 10 s stop timeout: an open request
# would otherwise keep uvicorn alive until SIGKILL.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8099", \
     "--proxy-headers", "--forwarded-allow-ips", "*", \
     "--timeout-graceful-shutdown", "5"]
