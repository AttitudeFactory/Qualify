import os
from pathlib import Path

import reflex as rx

from Qualify.export_plugin import FastFallbackPlugin, StableExportNamesPlugin


def _env_file() -> str:
    """The one dotenv file Reflex loads, with override=True (it beats the shell).

    `QUALIFY_LOCAL_ENV_FILE` replaces `.env`, never adds to it: `dev/safe.env` is the local
    safe mode (m-25398451). Anything doubtful stops the app, because Reflex silently
    skips a missing file and would run on whatever the shell holds.
    """
    value = os.environ.get("QUALIFY_LOCAL_ENV_FILE", "").strip()
    if value in ("", ".env"):
        return ".env"
    # Reflex loads REFLEX_ENV_FILE when it is imported, before this file runs.
    if os.environ.get("REFLEX_ENV_FILE", "").strip():
        raise RuntimeError("unset REFLEX_ENV_FILE: it would load next to QUALIFY_LOCAL_ENV_FILE")
    path = str(Path(__file__).resolve().parent / value)
    # Reflex splits `env_file` on os.pathsep.
    if os.pathsep in path:
        raise RuntimeError(f"QUALIFY_LOCAL_ENV_FILE must name one file, got {value!r}")
    if not os.path.isfile(path):
        raise RuntimeError(
            f"QUALIFY_LOCAL_ENV_FILE={value!r} is not a file: {path} "
            "(paths are relative to the repo root; safe mode is dev/safe.env)"
        )
    return path


# `api_url` / `deploy_url` are deliberately NOT set here: Reflex reads every Config field from
# a `REFLEX_<FIELD>` env var, so local dev keeps the localhost defaults while production sets
# REFLEX_API_URL / REFLEX_DEPLOY_URL to the public origin (deploy/docker-compose.prod.yml, and
# as a build arg for the static frontend export in deploy/Dockerfile). Frontend, backend and
# FastAPI share that one origin behind Caddy, so no `cors_allowed_origins` is needed either.
config = rx.Config(
    app_name="Qualify",
    db_url="sqlite:///reflex.db",
    # The menu map (Qualify/menu_map.py), m-25434828. Declared here, not on the component: Reflex
    # drops from reflex.lock what nothing asks for, and no screen mounts the map yet.
    frontend_packages=["@xyflow/react@13.1.0"],
    # Bug reported 2026-08-25: the sticky "Built with Reflex" badge is dev-tooling
    # branding, not something a shipped product screen should show.
    show_built_with_reflex=False,
    # What the HTML of a dynamic route shows until the JavaScript arrives (m-25421989).
    hydrate_fallback="Qualify.ui.boot_loader.boot_loader",
    # The sidecars Caddy serves (`precompressed br gzip`): written last, from the patched files.
    frontend_compression_formats=["gzip", "brotli"],
    # Local dev secrets (Meta OAuth, R2) live in .env, gitignored, never committed — see
    # its own header comment. Reflex only loads a dotenv file when told to; without this,
    # every setting that reads os.environ (MetaOAuthSettings.from_env, R2Settings.from_env)
    # silently sees nothing and fails as "not configured" even though the file is right
    # there. Harmless if .env is absent (e.g. CI) — Reflex skips a missing env_file.
    env_file=_env_file(),
    # The signed cookie that says which browser owns a tab (Reflex 0.12, m-25419925). Reflex's
    # own values end every login after 7 days, used or not. Ours is 7 days WITHOUT use
    # (Qualify/state_keepalive.py): 8 days renewed daily never expires before that.
    session_token_ttl=8 * 24 * 60 * 60,
    session_token_refresh_interval=24 * 60 * 60,
    session_token_max_age=365 * 24 * 60 * 60,
    plugins=[
        rx.plugins.SitemapPlugin(),
        # Keeps most JS file names across exports, so browsers keep their cache across deploys.
        StableExportNamesPlugin(),
        # The HTML of the dynamic routes: its loader first, and its screen's files early.
        FastFallbackPlugin(),
        # The visual identity is a theme decision, made once here (docs/design-system.md §3):
        # teal accent (far from the semantic grass/amber/tomato and from the platform
        # colours), slate gray (cool neutral that keeps green unambiguous), medium radius.
        rx.plugins.RadixThemesPlugin(
            theme=rx.theme(
                # Dark by default (founder, 2026-10-08, Liquid Glass migration D3): the
                # material is defined in the kit's dark-first Glass Lab. Light stays one
                # toggle away and keeps its own material (assets/qualify.css).
                appearance="dark",
                accent_color="teal",
                gray_color="slate",
                radius="medium",
                scaling="100%",
                panel_background="solid",
            )
        ),
    ],
)
