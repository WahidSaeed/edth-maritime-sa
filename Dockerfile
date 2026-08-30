# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# maritime_sa FastAPI service ("maritime-sa serve" / build plan Section 5
# "field profile": the whole app in one container).
#
# The [live] extra is installed so the image can also run the real
# connectors (MARITIME_SCENE_SOURCE=live|archive). It stays fully offline on
# the default synthetic scene -- the extra only adds client libraries, it
# does not make the app reach out on its own.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# ---- build: resolve + install the package into an isolated prefix ---------
FROM base AS build
COPY pyproject.toml README.md ./
COPY maritime_sa ./maritime_sa
RUN pip install --prefix=/install ".[live]"

# ---- runtime ------------------------------------------------------------
FROM base AS runtime
COPY --from=build /install /usr/local

RUN useradd --system --uid 10001 --create-home maritime

# The committed replay store + archived-response cache. On docker-compose this
# is bind-mounted read-only from the host; on ECS/Fargate there is no host to
# mount from, so bake the 0.3 MB tree into the image. Still overridable by
# mounting a volume at /data.
COPY data /data
RUN chown -R maritime:maritime /data

USER maritime

EXPOSE 8000
# Read-only API; override with MARITIME_CORS_ORIGINS if the frontend origin differs.
ENV MARITIME_CORS_ORIGINS="http://localhost:3000,http://127.0.0.1:3000" \
    MARITIME_SCENE_SOURCE="synthetic" \
    MARITIME_CACHE_DIR="/data/cache"

# AIS replay store + archived-response cache. Mount a volume here to keep
# recorded days across restarts (see docker-compose.yml).
USER root
RUN mkdir -p /data/cache && chown -R maritime:maritime /data
USER maritime
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status == 200 else 1)"

# --host 0.0.0.0 so the port is reachable from outside the container
# (the CLI defaults to 127.0.0.1 for local use).
CMD ["maritime-sa", "serve", "--host", "0.0.0.0", "--port", "8000"]
