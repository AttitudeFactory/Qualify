"""Media that lives ONLY in R2, shown and downloaded from the draft screen.

The problem (request 2026-09-30, "no se ve el video" / "descargar → Not Found"): the
draft screen resolves every media key with `rx.get_upload_url`, i.e. the backend's
LOCAL upload store. A POST whose media exists only in R2 (`t/{tenant}/…` keys, e.g.
media staged for publishing) has nothing there, so the player stays black and the
download link answers 404. Nothing in the app served R2 objects to a browser.

The fix reuses QUA-68's door instead of adding a second one (ADR 28e):
- `issue_view_path` mints a `MediaTokenStore` token — 256 random bits, only its hash
  stored in Redis, never derived from the tenant or the key — for ONE object, and only
  for a key under the viewing tenant's own prefix. It is called server-side while the
  draft is read through RLS, so a token can only ever name an object of a draft that
  tenant could already see.
- `GET /r2media/{token}` answers through `public_media_routes.serve_public_media` itself:
  same tenant-prefix check on the way out (`ObjectGate`), same single 404 for every
  failure except a Redis failure: 503, before anything is known about the token.
  `?download=1` only adds `Content-Disposition: attachment`.
- Tokens live `VIEW_TTL_SECONDS` (1 h): long enough to watch and download, short enough
  that a copied link dies. Reloading the draft mints fresh ones.
- `issue_thumb_path`, the exception (grids, ADR 28e amendment): the link of a small WebP is
  derived with a server secret, stays the same for a 24 h window and lives 1 h past it.
  The thumbnail is rendered on the first request (`creative.media_thumbnails`).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from functools import cache, wraps
from typing import Any
from uuid import UUID

import reflex as rx
from fastapi import APIRouter, Request, Response
from reflex.constants import Dirs
from reflex.utils.imports import ImportVar
from reflex.vars import VarData

logger = logging.getLogger(__name__)

R2_MEDIA_ROUTE = "/r2media"
VIEW_TTL_SECONDS = 60 * 60
#: R2 keys start with `t/` or, outside the bucket lock on `t/`, `gallery/` (the Galería,
#: m-24971181) and `reel-windows/` (a part's reel cuts, m-24921060).
_R2_PREFIXES = ("t/", "gallery/", "reel-windows/")

# What the POST's media_type implies when the row does not carry a content type — the
# formats the creative pipeline and the publisher use (MP4 video, JPEG image).
_DEFAULT_CONTENT_TYPE = {"video": "video/mp4", "image": "image/jpeg"}


def is_r2_key(key: str | None) -> bool:
    return bool(key) and key.startswith(_R2_PREFIXES)


def locked_cache[T](factory: Callable[[], T]) -> Callable[[], T]:
    """`functools.cache` for a client first asked for from worker threads: `cache` alone
    lets every concurrent first call build its own. Keeps `cache_clear`."""
    cached = cache(factory)
    lock = threading.Lock()

    @wraps(factory)
    def build_once() -> T:
        with lock:
            return cached()

    build_once.cache_clear = cached.cache_clear  # type: ignore[attr-defined]
    return build_once


@locked_cache
def _token_store():
    from qualify_api.publishing.composition import public_media_redis  # noqa: PLC0415
    from qualify_api.publishing.media_token import MediaTokenStore  # noqa: PLC0415

    return MediaTokenStore(public_media_redis(), ttl_seconds=VIEW_TTL_SECONDS)


@locked_cache
def _gate():
    from qualify_shared.objects.config import R2Settings  # noqa: PLC0415
    from qualify_shared.objects.gate import ObjectGate  # noqa: PLC0415
    from qualify_shared.objects.s3 import R2ObjectStore  # noqa: PLC0415

    return ObjectGate(R2ObjectStore(R2Settings.from_env()))


#: A thumbnail's link is the same all through one window of this length, so the browser
#: keeps the bytes across reloads and restarts. Windows start at 08:00 UTC.
THUMB_WINDOW_SECONDS = 24 * 60 * 60
_THUMB_WINDOW_START = 8 * 60 * 60
_THUMB_LINK_LABEL = b"qualify/media-thumb-link/v1"


def _now() -> float:
    return time.time()


def _thumb_window(now: float) -> tuple[int, int]:
    """(window number, epoch second it ends)."""
    window = (int(now) - _THUMB_WINDOW_START) // THUMB_WINDOW_SECONDS
    return window, (window + 1) * THUMB_WINDOW_SECONDS + _THUMB_WINDOW_START


def _thumb_token(secret: bytes, tenant_id: UUID, key: str, window: int) -> str:
    derived = hmac.new(secret, _THUMB_LINK_LABEL, hashlib.sha256).digest()
    message = json.dumps([str(tenant_id), key, window]).encode()
    digest = hmac.new(derived, message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def issue_thumb_path(tenant_id: UUID, key: str) -> str | None:
    """`/r2media/<token>` of the grid thumbnail of one picture of `tenant_id`, or None when
    there is none (not eligible, or switched off): the caller keeps the original's link.
    Calls no store and decodes nothing; the first request of the link renders it."""
    from qualify_api.creative import media_thumbnails  # noqa: PLC0415

    if not media_thumbnails.enabled() or not media_thumbnails.eligible(tenant_id, key):
        return None
    return issue_view_path(
        tenant_id,
        media_thumbnails.small_key(key),
        "image",
        media_thumbnails.CONTENT_TYPE,
        stable=True,
    )


def issue_view_path(
    tenant_id: UUID,
    key: str,
    media_type: str,
    content_type: str | None = None,
    *,
    store=None,
    renew: bool = False,
    stable: bool = False,
) -> str:
    """`/r2media/<token>` for one R2 object of `tenant_id`, or "" when `key` is not an
    R2 key of THAT tenant (then the caller keeps the local upload-store path). `renew`: a new
    path even while the last one has life left, for a picture the browser could not load.
    `stable` (thumbnails): the same token all through one window, whoever asks. When
    `QUALIFY_OAUTH_STATE_SECRET` is missing, the development default or shorter than 32
    characters (so in local development) it is a random one like any other."""
    from qualify_api.config import state_signing_secret  # noqa: PLC0415
    from qualify_shared.objects.keys import (  # noqa: PLC0415
        TenantPrefixViolation,
        require_tenant_object,
    )

    if not is_r2_key(key):
        return ""
    try:
        require_tenant_object(tenant_id, key)
    except TenantPrefixViolation:
        return ""
    tokens = store or _token_store()
    # Same object, same viewer tenant → same URL while the token has life left: the list,
    # the calendar and the dialog then share ONE browser cache entry instead of each
    # re-downloading the same bytes under a fresh token (measured 2026-09-30: 53 range
    # requests / 106 MB for two reels shown on a few cards).
    secret = state_signing_secret() if stable else None
    wall = _now()
    window, window_ends = _thumb_window(wall) if secret else (0, 0)
    cache_key = (tenant_id, key, id(tokens), window)
    now = time.monotonic()
    with _issued_lock:
        hit = _issued.get(cache_key)
        fits = hit is not None and hit[2] is tokens and hit[1] - now > _REUSE_MARGIN_SECONDS
        if fits and not renew:
            return hit[0]
    link: dict[str, Any] = {"cache_until": int(wall) + VIEW_TTL_SECONDS}
    if secret:
        # written again on every re-issue: the same token, so a Redis loss heals itself
        link = {
            "token": _thumb_token(secret, tenant_id, key, window),
            "ttl_seconds": window_ends + VIEW_TTL_SECONDS - int(wall),
            "cache_until": window_ends,
        }
    token = tokens.issue(
        tenant_id=tenant_id,
        object_key=key,
        content_type=content_type
        or _DEFAULT_CONTENT_TYPE.get(media_type, "application/octet-stream"),
        **link,
    )
    path = f"{R2_MEDIA_ROUTE}/{token}"
    with _issued_lock:
        # prune on insert: an entry past its reuse margin is never served again, and
        # dropping it also releases the store it holds (see `_issued`)
        for stale in [
            k for k, (_p, ends, _s) in _issued.items() if ends - now <= _REUSE_MARGIN_SECONDS
        ]:
            del _issued[stale]
        _issued[cache_key] = (path, now + VIEW_TTL_SECONDS, tokens)
    return path


# Minted paths kept for reuse (process memory; a restart just mints new ones). A path is
# reused only while its token has more than this left, so a page never gets one that
# dies while it is open.
_REUSE_MARGIN_SECONDS = 15 * 60
#: value = (path, token end, the store that minted it). The store itself is kept and
#: compared by identity: an `id()` alone can be reused by a new store once the old one is
#: garbage-collected, which served a token the new store never issued (same flake as
#: `seasonal_media` on #604). Holding the store keeps it alive only until its entries are
#: pruned (production uses one cached store, so this changes nothing there).
_issued: dict[tuple[UUID, str, int, int], tuple[str, float, object]] = {}
_issued_lock = threading.Lock()


router = APIRouter()

#: The most one ranged response returns. A browser opens a video with `Range: bytes=0-`
#: ("from here to the end"); answering with at most this much is allowed by HTTP (the
#: `Content-Range` says what was sent) and makes it ask for the next piece only if it
#: needs it. 1 MiB, not more: a fragmented MP4 (these reels are `moof`/`mdat`) makes the
#: browser probe each fragment index with an open-ended range, and each probe used to
#: cost the whole cap (2 MiB) for a ~2 KB read. Still ahead of playback bitrate.
MAX_RANGE_BYTES = 1024 * 1024

_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
_EXTENSIONS = {"video/mp4": "mp4", "video/quicktime": "mov", "image/jpeg": "jpg"}
# `private` (never a shared cache) but cacheable: the URL is an opaque token that dies
# with the token, and the bytes behind a key never change — so the browser may reuse a
# range it already has instead of asking again. `no-store` forced a re-download per card.
_CACHE = f"private, max-age={VIEW_TTL_SECONDS - _REUSE_MARGIN_SECONDS}"
#: `seasonal_media` answers with these; `/r2media` sets its own `Cache-Control`.
_BASE_HEADERS = {"Cache-Control": _CACHE, "Accept-Ranges": "bytes"}
_NO_STORE = "private, no-store"


def _cache_control(target: Any) -> str:
    """For bytes sent: kept until the link's `cache_until`, not at all without one."""
    if target.cache_until is None:
        return _NO_STORE
    return f"private, max-age={max(int(target.cache_until - _now()), 0)}"


def parse_range(header: str, size: int) -> tuple[int, int] | None:
    """The single byte range `header` asks for, clamped to the object and to
    `MAX_RANGE_BYTES`; `None` when it cannot be satisfied (→ 416). Raises `ValueError`
    for a header this route does not understand (several ranges, other units) — the
    caller then ignores it and serves the whole object, as HTTP allows."""
    match = _RANGE.match(header.replace(" ", ""))
    if not match or (not match[1] and not match[2]):
        raise ValueError(header)
    if not match[1]:  # suffix: the last N bytes
        length = int(match[2])
        if length == 0 or size == 0:
            return None
        start, end = max(0, size - length), size - 1
    else:
        start = int(match[1])
        end = int(match[2]) if match[2] else size - 1
        if start >= size or end < start:
            return None
        end = min(end, size - 1)
    return start, min(end, start + MAX_RANGE_BYTES - 1)


def _log_served(request: Request, response: Response, header: str) -> Response:
    """One line per request — status, the Range asked for and the bytes actually sent —
    so "the browser no longer pulls whole reels" is measurable from the server log. No
    token, no key, no tenant in it (ids of objects are not log material)."""
    logger.info(
        "r2media.served method=%s status=%s range=%s bytes=%s",
        request.method,
        response.status_code,
        header or "-",
        response.headers.get("content-length", "stream"),
    )
    return response


@router.api_route(R2_MEDIA_ROUTE + "/{token}", methods=["GET", "HEAD"])
async def r2_media(token: str, request: Request, download: int = 0) -> Response:
    header = "" if download else request.headers.get("range", "")
    response = await _serve(token, request, download)
    # a 503 already says it is not to be kept
    if response.status_code != 503 and (download or response.status_code not in (200, 206)):
        response.headers["Cache-Control"] = _NO_STORE
    return _log_served(request, response, header)


class _Resolved:
    """A token already resolved, for the code that expects a token store: one Redis read
    per request."""

    def __init__(self, target: Any) -> None:
        self.target = target

    def resolve(self, token: str) -> Any:
        return self.target


def _resolve(token: str) -> Any:
    from qualify_api.http.public_media_routes import resolve_token  # noqa: PLC0415

    return resolve_token(_token_store(), token)


def _refuse_hidden(tenant_id: UUID, key: str) -> None:
    """`ObjectNotFound` for a file of a purged piece or of a removed Galería medium."""
    from qualify_api.catalog.removed_media import refuse_if_removed  # noqa: PLC0415
    from qualify_api.creative.purged_media import refuse_if_purged  # noqa: PLC0415

    refuse_if_purged(tenant_id, key)
    refuse_if_removed(tenant_id, key)


async def _unready_thumbnail(target: Any) -> Response | None:
    """Renders the thumbnail `target` names if it is not there yet. None to serve the
    target; otherwise the answer: 307 to a fresh link of the original, or
    `ObjectNotFound` when that may not be served."""
    from qualify_api.creative import media_thumbnails  # noqa: PLC0415
    from qualify_api.http.public_media_routes import TokenStoreUnavailable  # noqa: PLC0415
    from redis.exceptions import RedisError  # noqa: PLC0415

    original = media_thumbnails.original_of(target.tenant_id, target.object_key)
    if not original:
        return None
    await asyncio.to_thread(_refuse_hidden, target.tenant_id, original)
    if await media_thumbnails.ensure(_gate, target.tenant_id, original):
        return None
    extension = original.rsplit(".", 1)[1]
    try:
        location = await asyncio.to_thread(
            lambda: issue_view_path(
                target.tenant_id,
                original,
                "image",
                media_thumbnails.IMAGE_TYPES[extension],
                renew=True,
            )
        )
    except (RedisError, OSError) as exc:
        logger.warning("media_token.unavailable error=%s", type(exc).__name__)
        raise TokenStoreUnavailable from None
    return Response(status_code=307, headers={"Location": location})


def _size(target: Any) -> int:
    """The object's size for a range or HEAD request: blocking, one worker-thread hop.
    `ObjectNotFound` for an object of a piece the retention rule purged (m-24973446: R2
    may still hold it, bucket lock on `t/`) or of a removed Galería medium. The
    whole-object branch below gets the same refusal inside `serve_public_media`."""
    _refuse_hidden(target.tenant_id, target.object_key)
    return _gate().object_size(target.tenant_id, target.object_key)


async def _serve(token: str, request: Request, download: int) -> Response:
    from qualify_api.http.public_media_routes import (  # noqa: PLC0415
        TokenStoreUnavailable,
        _not_found,
        serve_public_media,
        unavailable,
    )
    from qualify_shared.objects.gate import ObjectNotFound  # noqa: PLC0415
    from qualify_shared.objects.keys import TenantPrefixViolation  # noqa: PLC0415

    header = "" if download else request.headers.get("range", "")
    if header:
        try:
            parse_range(header, 0)  # the syntax only: no token or size needed
        except ValueError:
            header = ""  # not understood: the whole object below
    try:
        target = await asyncio.to_thread(_resolve, token)
        if target is None:
            return _not_found()
        redirect = await _unready_thumbnail(target)
        if redirect is not None:
            return redirect
        if header or request.method == "HEAD":
            size = await asyncio.to_thread(_size, target)
    except TokenStoreUnavailable:
        return unavailable()
    except (TenantPrefixViolation, ObjectNotFound):
        return _not_found()
    if header or request.method == "HEAD":
        cached = {**_BASE_HEADERS, "Cache-Control": _cache_control(target)}
        if request.method == "HEAD":
            return Response(
                status_code=200,
                media_type=target.content_type,
                headers={**cached, "Content-Length": str(size)},
            )
        wanted = parse_range(header, size)
        if wanted is None:
            return Response(
                status_code=416, headers={**_BASE_HEADERS, "Content-Range": f"bytes */{size}"}
            )
        start, end = wanted
        try:
            body = await asyncio.to_thread(
                lambda: _gate().open_range(target.tenant_id, target.object_key, start, end).read()
            )
        except (TenantPrefixViolation, ObjectNotFound):
            return _not_found()
        return Response(
            content=body,
            status_code=206,
            media_type=target.content_type,
            headers={**cached, "Content-Range": f"bytes {start}-{end}/{size}"},
        )

    # No range (or a download): the whole object, through QUA-68's own route — same
    # tenant-prefix check and the same single 404.
    response = await serve_public_media(
        token, request, lambda: _Resolved(target), _gate, cache_control=_cache_control
    )
    if response.status_code == 200:
        response.headers["Accept-Ranges"] = "bytes"
        if download:
            extension = _EXTENSIONS.get((response.media_type or "").lower(), "bin")
            response.headers["Content-Disposition"] = (
                f'attachment; filename="qualify-media.{extension}"'
            )
    return response


#: The backend's origin in the browser — same expression as
#: `creative_wizard_pages._AVATAR_BASE` (`getBackendURL(env.UPLOAD)` minus `/_upload`).
BACKEND_BASE: rx.Var[str] = rx.Var(
    _js_expr='(String(getBackendURL(env.UPLOAD)).replace(/\\/_upload\\/?$/, ""))',
    _var_data=VarData(
        imports={
            f"$/{Dirs.STATE_PATH}": "getBackendURL",
            "$/env.json": ImportVar(tag="env", is_default=True),
        }
    ),
).to(str)
