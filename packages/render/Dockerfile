# Qualify render service (CONTRACT.md §5).
# Base + shared libs exactly as Remotion documents for Docker
# (https://www.remotion.dev/docs/docker). No FFmpeg: Remotion 4 bundles its own.
FROM node:26-bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    libnss3 \
    libdbus-1-3 \
    libatk1.0-0 \
    libgbm-dev \
    libasound2 \
    libxrandr2 \
    libxkbcommon-dev \
    libxfixes3 \
    libxcomposite1 \
    libxdamage1 \
    libatk-bridge2.0-0 \
    libpango-1.0-0 \
    libcairo2 \
    libcups2 \
    fonts-noto-core \
    fonts-noto-color-emoji \
    ca-certificates \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV NODE_ENV=production

# m-25381468: everything below is created as `node`. A `chown -R /app` at the end stored a
# second copy of node_modules, Chrome and the bundle (1.45 GB) in every release.
RUN mkdir -p /data/renders /data/assets \
  && chown node:node /app /data /data/renders /data/assets
USER node

# Dependencies first so the layer caches across template edits.
COPY --chown=node:node package.json package-lock.json ./
# brand_still fonts (ADR 52 §2.5): `npm ci` runs the copy (postinstall) of the listed woff2 into
# public/; the @fontsource packages (every weight and subset) are dropped in the same layer.
COPY --chown=node:node scripts/brand-still-fonts.mjs ./scripts/
COPY --chown=node:node templates/brand_still/fonts.bundle.json ./templates/brand_still/
RUN npm ci --omit=dev && rm -rf node_modules/@fontsource && npm cache clean --force

# Chrome Headless Shell, downloaded at build time (never at runtime).
# Its folders come owner-only; the service runs as `node`. The chmod stays in this same step:
# on its own it would store Chrome a second time.
RUN npx remotion browser ensure && chmod -R a+rX node_modules/.remotion

COPY --chown=node:node tsconfig.json remotion.config.ts ./
COPY --chown=node:node src ./src
COPY --chown=node:node public ./public
COPY --chown=node:node templates ./templates

# Pre-bundle the compositions: the server uses BUNDLE_DIR when it exists and only
# falls back to bundling at startup if it does not (e.g. a bind-mounted src/).
# No webpack cache: it left 676 MB in node_modules/.cache that nothing reads at runtime; the
# bundle is byte-identical without it (compared 2026-12-22, m-25381468).
RUN npx remotion bundle src/index.ts --out-dir /app/build --log=error --bundle-cache=false

COPY --chown=node:node server.mjs ./
COPY --chown=node:node server ./server

ENV PORT=3200 \
    RENDER_CONCURRENCY=1 \
    RENDERS_DIR=/data/renders \
    ASSETS_DIR=/data/assets \
    TEMPLATES_DIR=/app/templates \
    BUNDLE_DIR=/app/build \
    LOG_LEVEL=info

EXPOSE 3200
VOLUME ["/data"]

# Healthy only once the bundle is ready, so `docker compose up --wait` really waits.
HEALTHCHECK --interval=5s --timeout=4s --start-period=30s --retries=12 \
  CMD node -e "fetch('http://127.0.0.1:'+(process.env.PORT||3200)+'/health').then(r=>r.json()).then(j=>process.exit(j.ok&&j.bundleReady?0:1)).catch(()=>process.exit(1))"

CMD ["node", "server.mjs"]
