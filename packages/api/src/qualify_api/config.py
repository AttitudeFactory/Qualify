"""Runtime configuration for the OAuth connect flow (C-04), read from the environment.

Two things here are deliberate and load-bearing:

**No Meta scope literal appears in this repo.** ADR 25 found FOUR spellings of the
publishing scope in circulation, and the correct set is `[V]` — resolvable only
empirically against the live authorization endpoint. So the requested scopes are
whatever `QUALIFY_META_SCOPES` holds, and the granted scopes come back from
`/me/permissions` and are persisted verbatim. Translating literals to capabilities is
`resolve_scope_keys`'s job (C-05, `packages/models`), downstream of everything here.

**The app secret and the state-signing secret are separate.** Reusing one secret for two
purposes means rotating either forces rotating both, and a leak of one compromises the
other. They are distinct env vars with distinct lifetimes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from qualify_api.redis_env import redis_url as redis_url  # re-exported

# Dev-only fallbacks. Any real deployment overrides all three; the connect flow against
# real Meta credentials cannot work with these anyway (the app id/secret are not valid),
# so a forgotten override fails at the platform, not silently with weak crypto.
_DEV_STATE_SECRET = "dev-only-state-secret-not-for-production"
_MIN_STATE_SECRET = 32


def state_signing_secret() -> bytes | None:
    """`QUALIFY_OAUTH_STATE_SECRET` to sign or derive with, or None when it is missing, the
    development default or shorter than 32 characters."""
    secret = os.environ.get("QUALIFY_OAUTH_STATE_SECRET", "")
    if not secret or secret == _DEV_STATE_SECRET or len(secret) < _MIN_STATE_SECRET:
        return None
    return secret.encode()


_DEFAULT_GRAPH_BASE_URL = "https://graph.facebook.com"
_DEFAULT_AUTHORIZE_URL = "https://www.facebook.com/dialog/oauth"
_DEFAULT_API_VERSION = "v26.0"
_DEFAULT_STATE_TTL_SECONDS = 600  # C-04.2: 10 minutes


@dataclass(frozen=True)
class MetaOAuthSettings:
    """Everything the connect flow needs to talk to Meta, as data.

    `api_version` is duplicated onto `platform_apps.api_version` as provenance (R1) — this
    is the version a request is made WITH; that column records what a stored payload was
    obtained UNDER. They are the same string today and must not be assumed to stay so.
    """

    app_id: str
    app_secret: str
    redirect_uri: str
    state_secret: str
    graph_base_url: str = _DEFAULT_GRAPH_BASE_URL
    authorize_url: str = _DEFAULT_AUTHORIZE_URL
    api_version: str = _DEFAULT_API_VERSION
    state_ttl_seconds: int = _DEFAULT_STATE_TTL_SECONDS
    # `[V]` — never hardcoded. Empty is a legitimate dev value: the fake platform double
    # in the tests does not care, and a real run without it simply requests no scopes.
    requested_scopes: tuple[str, ...] = ()
    # A1: the Facebook-Login-for-Business configuration id. Same data treatment as the
    # scopes — it identifies an artifact that lives in Meta's console, outside version
    # control, so no value ever appears in this repo. None means the dialog runs on
    # `scope` alone, which is a legitimate (and the current) mode.
    config_id: str | None = None
    ads_config_id: str | None = None
    ads_requested_scopes: tuple[str, ...] = (
        "ads_management",
        "ads_read",
        "pages_manage_ads",
        "business_management",
    )
    # ADR 22(a): access level is data. Development Mode is the honest default for customer
    # zero; Advanced Access flips this to 'live' without a code change.
    access_posture: str = "development"
    # R12: the `Authorization` SCHEME is data, for the same reason the scopes are. The corpus
    # contradicts itself — and not only across documents: `resumable-uploads.md` uses `Bearer`
    # for the container on `graph.facebook.com` (:41) and `OAuth` for the carousel container
    # and `media_publish` on that SAME host (:137, :147, :160), while `content-publishing.md`
    # uses `Bearer` throughout its graph examples (:84, :212, :272). So "scheme follows host"
    # is not a documented rule at all; it holds in one file and is violated in the other.
    #
    # The ONE invariant across the whole corpus is that `rupload` is NEVER shown with
    # `Bearer`. These defaults sit where the corpus is unanimous, and both are env-overridable
    # so a live call can settle it without a code change. Deleting a field later is free;
    # finding a hardcoded literal wrong in production is not.
    graph_auth_scheme: str = "Bearer"
    rupload_auth_scheme: str = "OAuth"
    # m-24947215: other public hosts whose `/api/connections/callback` is registered in the
    # Meta app («Valid OAuth Redirect URIs»), `QUALIFY_META_REDIRECT_HOSTS`. Empty = only
    # the host of `redirect_uri` (see `connections.public_hosts`).
    redirect_hosts: frozenset[str] = frozenset()

    @property
    def graph_url(self) -> str:
        """Versioned Graph base, e.g. `https://graph.facebook.com/v26.0`."""
        return f"{self.graph_base_url.rstrip('/')}/{self.api_version}"

    @classmethod
    def from_env(cls) -> MetaOAuthSettings:
        from qualify_api.connections.public_hosts import meta_redirect_hosts

        raw_scopes = os.environ.get("QUALIFY_META_SCOPES", "")
        scopes = tuple(s.strip() for s in raw_scopes.split(",") if s.strip())
        return cls(
            app_id=os.environ.get("QUALIFY_META_APP_ID", "dev-app-id"),
            app_secret=os.environ.get("QUALIFY_META_APP_SECRET", "dev-app-secret"),
            redirect_uri=os.environ.get(
                "QUALIFY_META_REDIRECT_URI", "http://localhost:8000/api/connections/callback"
            ),
            state_secret=os.environ.get("QUALIFY_OAUTH_STATE_SECRET", _DEV_STATE_SECRET),
            graph_base_url=os.environ.get("QUALIFY_GRAPH_BASE_URL", _DEFAULT_GRAPH_BASE_URL),
            authorize_url=os.environ.get("QUALIFY_META_AUTHORIZE_URL", _DEFAULT_AUTHORIZE_URL),
            api_version=os.environ.get("QUALIFY_META_API_VERSION", _DEFAULT_API_VERSION),
            state_ttl_seconds=int(
                os.environ.get("QUALIFY_OAUTH_STATE_TTL", str(_DEFAULT_STATE_TTL_SECONDS))
            ),
            requested_scopes=scopes,
            config_id=os.environ.get("QUALIFY_META_CONFIG_ID") or None,
            ads_config_id=os.environ.get("QUALIFY_META_ADS_CONFIG_ID") or None,
            access_posture=os.environ.get("QUALIFY_META_ACCESS_POSTURE", "development"),
            graph_auth_scheme=os.environ.get("QUALIFY_META_GRAPH_AUTH_SCHEME", "Bearer"),
            rupload_auth_scheme=os.environ.get("QUALIFY_META_RUPLOAD_AUTH_SCHEME", "OAuth"),
            redirect_hosts=meta_redirect_hosts(),
        )


@dataclass(frozen=True)
class TikTokSettings:
    """Everything the TikTok connect flow and draft upload need, as data.

    Env vars (never hardcoded, never logged): `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`,
    `TIKTOK_REDIRECT_URI`. Optional: `TIKTOK_SCOPES` (default `user.info.basic,video.upload`;
    `video.publish` is deliberately NOT a default — drafts only, founder 2026-11-02),
    `TIKTOK_ACCESS_POSTURE` (`development` until TikTok audits the client, then `live`),
    `TIKTOK_UPLOAD_MODE` (`FILE_UPLOAD` | `PULL_FROM_URL`).

    The state-signing secret is the shared `QUALIFY_OAUTH_STATE_SECRET`; the TikTok flow
    derives a domain-separated key from it so a Meta `state` is never valid here.
    """

    client_key: str
    client_secret: str
    redirect_uri: str
    state_secret: str
    requested_scopes: tuple[str, ...] = ("user.info.basic", "video.upload")
    authorize_url: str = "https://www.tiktok.com/v2/auth/authorize/"
    api_base_url: str = "https://open.tiktokapis.com"
    access_posture: str = "development"
    upload_mode: str = "FILE_UPLOAD"
    state_ttl_seconds: int = _DEFAULT_STATE_TTL_SECONDS
    # m-24947215: public hosts whose `/api/connections/tiktok/callback` is registered in the
    # TikTok portal — every `QUALIFY_PUBLIC_HOSTS` entry (see `connections.public_hosts`).
    redirect_hosts: frozenset[str] = frozenset()

    def __repr__(self) -> str:  # the secret must never reach a traceback
        return f"<TikTokSettings client_key={self.client_key!r} client_secret=redacted>"

    @classmethod
    def is_configured(cls) -> bool:
        return all(
            os.environ.get(name, "").strip()
            for name in ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI")
        )

    @classmethod
    def from_env(cls) -> TikTokSettings:
        """Raises `KeyError` naming the missing variable (never a value)."""
        from qualify_api.connections.public_hosts import public_hosts

        scopes = tuple(
            s.strip()
            for s in os.environ.get("TIKTOK_SCOPES", "user.info.basic,video.upload").split(",")
            if s.strip()
        )
        return cls(
            client_key=os.environ["TIKTOK_CLIENT_KEY"],
            client_secret=os.environ["TIKTOK_CLIENT_SECRET"],
            redirect_uri=os.environ["TIKTOK_REDIRECT_URI"],
            state_secret=os.environ.get("QUALIFY_OAUTH_STATE_SECRET", _DEV_STATE_SECRET),
            requested_scopes=scopes,
            access_posture=os.environ.get("TIKTOK_ACCESS_POSTURE", "development"),
            upload_mode=os.environ.get("TIKTOK_UPLOAD_MODE", "FILE_UPLOAD"),
            redirect_hosts=public_hosts(),
        )


class PublicMediaConfigurationError(Exception):
    """`QUALIFY_PUBLIC_MEDIA_BASE_URL` is absent or empty. Never carries a value — there is
    none to leak here, but the pattern matches `R2ConfigurationError`."""


@dataclass(frozen=True)
class PublicMediaSettings:
    """The base URL Meta's fetcher must be able to reach to `GET /public/media/{token}`
    (QUA-68 / ADR 28e).

    **No dev fallback, same reasoning as `R2Settings` — not `MetaOAuthSettings`.** A wrong
    `redirect_uri` fails LOUDLY at Meta's own OAuth dialog (Meta compares it against the
    registered value and refuses the mismatch). This URL is different: it is embedded
    *inside* the image container request, and Meta's fetcher will dutifully try to reach
    whatever string it finds there — `http://localhost:8000` included. A forgotten override
    does not fail at the platform; it fails minutes later as an opaque container `ERROR`
    that looks exactly like a transient Meta problem. So, like R2, every field is required
    and `from_env()` names the missing variable rather than defaulting to something that
    would merely fail differently.

    Holds ONLY the base origin — never anything `cloudflared`-specific. The value is
    whatever is currently reachable from the public internet (a `cloudflared` tunnel URL
    today, `https://qualify.attitudefactory.co` once deployed, `docs/prioridad-despliegue-
    subdominio.md`); this dataclass does not know or care which.
    """

    base_url: str

    def __repr__(self) -> str:  # nothing secret here, but matches R2Settings's convention
        return f"<PublicMediaSettings base_url={self.base_url!r}>"

    def public_media_url(self, token: str) -> str:
        """`{base_url}/public/media/{token}` — the ONE place this path is assembled, so the
        route (`public_media_routes.py`) and the URL handed to Meta can never drift apart."""
        return f"{self.base_url.rstrip('/')}/public/media/{token}"

    @classmethod
    def from_env(cls) -> PublicMediaSettings:
        base_url = os.environ.get("QUALIFY_PUBLIC_MEDIA_BASE_URL", "")
        if not base_url:
            raise PublicMediaConfigurationError(
                "missing QUALIFY_PUBLIC_MEDIA_BASE_URL — required to build the image_url "
                "Meta's fetcher will call; see docs/prioridad-despliegue-subdominio.md for "
                "what to point it at in dev (a cloudflared tunnel) vs. deployed"
            )
        return cls(base_url=base_url)
