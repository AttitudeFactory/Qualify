# syntax=docker/dockerfile:1.7
#
# Qualify production images, built from the repo root:
#
#   docker build -f deploy/Dockerfile --target app .   # Python: FastAPI api, Reflex backend,
#                                                      # migrations, calendar worker
#   docker build -f deploy/Dockerfile --target web .   # Caddy + the static Reflex frontend
#
# Why ONE Python image for both the FastAPI api and the Reflex backend: they share the
# exact same dependency closure. The Reflex process already imports `qualify_api` in-process
# (connections/publishing services, and `inbox_provider.py` drives `create_app()` through
# `httpx.ASGITransport`), so a separate "api-only" image would hold the same packages and
# only add a second build to keep in sync. The two containers differ only by command.
#
# Why a SECOND image for the frontend: `reflex export --frontend-only` produces static
# files, so the frontend needs no Python/Node process in production at all — Caddy (already
# the TLS terminator) serves them directly. The export toolchain (bun, node_modules) stays
# in a throwaway build stage and never reaches a runtime image.
#
# Never installed: the full `ml` group (whisper, torchvision, accelerate, av) and `dev`.
# `qualify_models` is put on PYTHONPATH instead (same mechanism the root pytest config uses
# in CI) because the CRM imports its PURE `permission_capability` table at module load.
# What IS installed from that world is the `sentiment` group — CPU-only torch +
# transformers + huggingface_hub — because robertuito runs on this VPS (founder decision,
# zero API cost), with its weights baked into the image at build time (see `venv`).

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.29
ARG CADDY_IMAGE=caddy:2.11-alpine
# Reflex 0.9.12 requires bun >= 1.4.0 (reflex_base.constants.Bun.MIN_VERSION) and uses one
# found on PATH instead of downloading its own — same pattern as Reflex's official
# docker-example/production-compose.
ARG BUN_IMAGE=oven/bun:1.4
ARG NODE_IMAGE=node:22.22-bookworm-slim

FROM ${UV_IMAGE} AS uv
FROM ${BUN_IMAGE} AS bun
FROM ${NODE_IMAGE} AS node

# --------------------------------------------------------------------------------------
# venv: the locked third-party virtualenv + the sentiment weights. Nothing here depends on
# our sources, so the `app` image ships it as layers that code releases share (m-25381468)
# --------------------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS venv
COPY --from=uv /uv /uvx /usr/local/bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.12 \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app

# Layer 1: third-party dependencies only, keyed on the lock + every member's manifest (a
# workspace sync needs all members' pyproject.toml present, even the ones not installed).
COPY pyproject.toml uv.lock ./
COPY packages/api/pyproject.toml packages/api/README.md packages/api/
COPY packages/creative/pyproject.toml packages/creative/README.md packages/creative/
COPY packages/docs-harvester/pyproject.toml packages/docs-harvester/README.md packages/docs-harvester/
COPY packages/models/pyproject.toml packages/models/README.md packages/models/
COPY packages/scraper/pyproject.toml packages/scraper/README.md packages/scraper/
COPY packages/shared/pyproject.toml packages/shared/README.md packages/shared/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --group sentiment

# robertuito's weights (~435 MB), fetched once at build so a container never downloads them
# on its first analysis — plus one real classification, so a model or runtime that cannot
# run in this image fails the BUILD, not a user's "Analizar sentimiento" click. Placed
# BEFORE the sources so code changes never re-download it. Must equal
# `qualify_models.sentiment.MODEL_ID` (asserted by packages/api/tests/test_deploy_image.py).
ARG SENTIMENT_MODEL_ID=pysentimiento/robertuito-sentiment-analysis
ENV HF_HOME=/app/.cache/huggingface
RUN /app/.venv/bin/python -c "import sys; from transformers import pipeline; \
print(pipeline(task='text-classification', model=sys.argv[1])('me encanta')[0])" \
    "${SENTIMENT_MODEL_ID}"

# --------------------------------------------------------------------------------------
# deps: venv + the workspace sources, members installed editable (frontend-build, measure/)
# --------------------------------------------------------------------------------------
FROM venv AS deps
COPY packages ./packages
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --group sentiment

# The Reflex app itself (repo-root layout: rxconfig.py + Qualify/ + assets/ + reflex.lock/).
COPY rxconfig.py alembic.ini ./
COPY reflex.lock ./reflex.lock
COPY assets ./assets
COPY migrations ./migrations
COPY Qualify ./Qualify
COPY deploy/bootstrap_db_roles.py ./deploy/bootstrap_db_roles.py

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONPATH="/app/packages/models/src" \
    PYTHONUNBUFFERED=1 \
    REFLEX_TELEMETRY_ENABLED=false \
    HF_HOME=/app/.cache/huggingface

# --------------------------------------------------------------------------------------
# frontend-build: `reflex export --frontend-only` → static files
# --------------------------------------------------------------------------------------
FROM deps AS frontend-build
# bun comes from its official image (no curl/unzip, no download from Reflex's install
# script on every build); the cache mount keeps bun's package cache across builds.
COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun
# Reflex's frontend export needs a Node toolchain on PATH (>= 22.22.0); the base image
# only ships Python, so bring Node in from its official image.
COPY --from=node /usr/local /usr/local
# Where the browser opens the `/_event` websocket and posts `/_upload` is baked into the
# static bundle (env.json) from REFLEX_API_URL. Caddy serves frontend and backend on every
# host the edge answers for (QUALIFY_DOMAIN plus QUALIFY_EXTRA_HOSTS, e.g. app.qualify.la),
# so the bundle must not name one of them: with `0.0.0.0` as the host, Reflex's
# `getBackendURL` swaps in the host that served the page (and, on https, wss/https on the
# default port). Baking the canonical origin sent app.qualify.la tabs' socket to
# qualify.attitudefactory.co (m-24946266). An http smoke on a non-default port passes
# QUALIFY_FRONTEND_API_URL=http://0.0.0.0:<port>. The canonical origin still goes in
# REFLEX_DEPLOY_URL (sitemap, absolute links).
ARG QUALIFY_PUBLIC_URL=https://qualify.attitudefactory.co
ARG QUALIFY_FRONTEND_API_URL=http://0.0.0.0
ENV REFLEX_API_URL=${QUALIFY_FRONTEND_API_URL} \
    REFLEX_DEPLOY_URL=${QUALIFY_PUBLIC_URL}
# npm's downloads (Reflex installs with npm, see reflex.lock/) and node_modules stay out of
# this layer: no image copies them, and the deploy cache (mode=max) stored both again, 213 MB,
# on every code change (m-25406837).
RUN --mount=type=cache,target=/root/.bun/install/cache \
    --mount=type=cache,target=/root/.npm \
    reflex export --frontend-only --no-zip --loglevel info \
 && test -f .web/backend/stateful_pages.json \
 && mkdir -p /srv \
 && cp -a .web/build/client/. /srv/ \
 && rm -rf .web/node_modules

# Only public CSS gets a Brotli sidecar. Node's built-in encoder is build-only;
# original CSS and Reflex's existing gzip sidecars keep their exact bytes/names.
COPY deploy/precompress-css.mjs deploy/precompress-css.test.mjs ./deploy/
RUN node --test deploy/precompress-css.test.mjs \
 && node deploy/precompress-css.mjs /srv

# --------------------------------------------------------------------------------------
# deploy-bundle: the deploy/ directory of this commit, nothing else (`--target deploy-bundle`)
# --------------------------------------------------------------------------------------
# Published next to qualify-app/qualify-web by the CD workflow. The server's forced command
# (deploy/server-deploy.sh) takes the compose file and scripts of a release FROM this image,
# never from whoever holds the ssh key: the key can only deploy a commit CI already published.
FROM scratch AS deploy-bundle
COPY deploy /deploy

# --------------------------------------------------------------------------------------
# web: Caddy (automatic TLS) + the exported frontend
# --------------------------------------------------------------------------------------
FROM ${CADDY_IMAGE} AS web
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=frontend-build /srv /srv

# --------------------------------------------------------------------------------------
# app: runtime for api / reflex backend / migrate / webhook-worker / calendar-worker (command per service)
# --------------------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS app
# No apt packages: a `--backend-only` prod backend never touches the JS toolchain (bun,
# curl, unzip), same as Reflex's official production image.
RUN groupadd --system --gid 10001 qualify \
 && useradd --system --uid 10001 --gid qualify --home-dir /app --shell /usr/sbin/nologin qualify \
 && mkdir -p /data/uploaded_files /data/avatars \
 && chown -R qualify:qualify /data
# DejaVu for the compositor's fallback text: `python:slim` ships no font and PIL's own
# default has no glyph for ñ or accents (the package also vendors the regular face;
# the system package adds the bold one the hooks are drawn in).
RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# m-24957792: `ffmpeg`/`ffprobe` for the catalog's clip normalization at upload, which runs in
# `reflex` (qualify_creative.video.normalize, shells out), and for the Galería's media-worker
# (ADR 47). Debian's own build, no new source. +385 MB on disk, ~+150 MiB to pull (measured
# on bookworm arm64, 2026-11-06). A layer of its own, before the app copy, so it stays cached.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*
# Writable by the runtime user: /app itself, `.web` (even a skip-compile prod backend writes
# its stateful-pages marker there on boot) and `.states` (Reflex's disk state manager keeps
# per-tab state there — the login lives in it, see Qualify/auth_state.py; created now so the
# named volume mounted on it inherits this ownership).
RUN chown qualify:qualify /app \
 && install -d -o qualify -g qualify /app/.web /app/.states
# m-25381468: heavy and stable first, our code last, each in its own layer. One
# `COPY /app /app` made every code change ship the whole 1.9 GB again (2.7 GB on the server,
# which keeps the compressed blob too). These two change only with uv.lock, a member's
# pyproject.toml/README.md or the base image. Never copy /app whole, nor `chown -R` it.
COPY --from=venv --chown=qualify:qualify /app/.venv /app/.venv
COPY --from=venv --chown=qualify:qualify /app/.cache /app/.cache
COPY --chown=qualify:qualify pyproject.toml uv.lock ./
COPY --chown=qualify:qualify packages ./packages
# Installs the members (editable) into the venv above: the layer holds only the files that
# adds. As `qualify`, so nothing needs a chown afterwards; uv is mounted, not shipped.
USER qualify
RUN --mount=type=bind,from=uv,source=/uv,target=/tmp/uv \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.12 UV_PROJECT_ENVIRONMENT=/app/.venv \
    /tmp/uv sync --frozen --no-dev --group sentiment --no-cache
USER root
COPY --chown=qualify:qualify rxconfig.py alembic.ini ./
COPY --chown=qualify:qualify reflex.lock ./reflex.lock
COPY --chown=qualify:qualify assets ./assets
COPY --chown=qualify:qualify migrations ./migrations
COPY --chown=qualify:qualify Qualify ./Qualify
COPY --chown=qualify:qualify deploy/bootstrap_db_roles.py ./deploy/bootstrap_db_roles.py
# `.web/backend` from the export: its stateful_pages.json makes the prod backend evaluate
# only the stateful pages on boot instead of every page (reflex/compiler/compiler.py),
# which shortens the restart window of every deploy. Without it the marker would be
# rebuilt on each boot inside a container that a deploy throws away.
COPY --from=frontend-build --chown=qualify:qualify /app/.web/backend /app/.web/backend
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONPATH="/app/packages/models/src" \
    PYTHONUNBUFFERED=1 \
    REFLEX_TELEMETRY_ENABLED=false \
    HF_HOME=/app/.cache/huggingface \
    REFLEX_UPLOADED_FILES_DIR=/data/uploaded_files \
    QUALIFY_AVATAR_DIR=/data/avatars \
    QUALIFY_RENDER_TEMPLATES_DIR=/app/packages/render/templates
USER qualify
EXPOSE 8000
# The default command is the FastAPI api; compose overrides it per service.
CMD ["uvicorn", "--factory", "qualify_api.http.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
