"""`GET/HEAD /public/media/{token}` (QUA-68 / ADR 28e) — the one unauthenticated route
Meta's own fetcher calls to retrieve a staged image.

Segregated under its own `/public/media` prefix, deliberately not folded into
`/api/publishing/*`: the point of a separate prefix is that "which routes skip
authentication" stays answerable by reading one router's prefix, not by auditing every
route in the app for a missing `Depends(current_principal)`. `leads_routes.py` is the
other precedent for a no-`Principal` router in this codebase, mounted at `/api/leads`
instead — this one gets its own top-level `/public/` prefix because ADR 28(e) asked for
that explicitly, and because a media-serving route benefits from being visually
distinguishable from the JSON API in any log line or dashboard that groups by path prefix.

**Every failure mode below answers with the SAME 404**, except a Redis failure: 503, before
anything is known about the token. The 404 covers: unknown token, expired token
(Redis already collapses "expired" into "not found" for us), and an object whose token is
still valid but whose R2 object is gone (`ObjectNotFound`) or outside its tenant's prefix
(`TenantPrefixViolation`, structurally unreachable in practice — `MediaTokenStore` only
ever stores keys `stage_media` itself wrote — but checked anyway, because a key read back
from a store is still input, same posture `ObjectGate.open_object` already takes). Meta,
or anyone else, must never be able to distinguish any of these from one another.

**m-24820842 (2026-11-03, clips that failed with a ReadTimeout):** BytePlus fetches a
clip's reference videos synchronously inside its task POST. This route used to read the
whole R2 object before the first byte and stream it chunked, with no length and no ranges
(TTFB 5–8 s through the dev tunnel). It now answers with `Content-Length`, `Accept-Ranges:
bytes` and single-range `206`s, and — when the store can read ranges (`R2ObjectStore`) —
streams the object in ranged reads, so the first byte leaves after the first megabyte, not
after the whole file. The token and tenant checks are exactly as before.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Iterator
from typing import IO, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from qualify_shared.objects.gate import ObjectGate, ObjectNotFound
from qualify_shared.objects.keys import TenantPrefixViolation

from qualify_api.catalog.removed_media import refuse_if_removed
from qualify_api.creative.purged_media import refuse_if_purged
from qualify_api.publishing.media_token import MediaTokenStore, MediaTokenTarget

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/public/media", tags=["public-media"])

# Streams in fixed chunks rather than handing Starlette the whole body in one `bytes`.
_CHUNK_SIZE = 64 * 1024
#: One ranged read from the store while streaming (m-24820842): the first byte goes out
#: after this much, never after the whole object.
_RANGE_READ = 1024 * 1024

# Fixed, byte-for-byte identical across every failure branch — see the module docstring for
# why. `application/json` (not `text/plain`) so it reads like every other error body this
# API returns, in case anything ever inspects it besides Meta's fetcher.
_NOT_FOUND_BODY = b'{"detail":"not found"}'
_HEADERS = {"Cache-Control": "private, no-store", "Accept-Ranges": "bytes"}
_SINGLE_RANGE = re.compile(r"^\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*$")


def get_media_token_store() -> MediaTokenStore:
    """Overridden at app startup and in tests — same raising-default pattern as
    `publishing_routes.get_publish_service`."""
    raise NotImplementedError("media token store dependency is not configured")


def get_public_media_gate() -> ObjectGate:
    raise NotImplementedError("object gate dependency is not configured")


def _not_found() -> Response:
    return Response(content=_NOT_FOUND_BODY, status_code=404, media_type="application/json")


class TokenStoreUnavailable(Exception):
    """Redis failed while resolving a token: the route answers `unavailable()`."""


class _TokenResolver[T](Protocol):
    def resolve(self, token: str) -> T | None: ...


def resolve_token[T](store: _TokenResolver[T], token: str) -> T | None:
    """`store.resolve`, blocking: call it from a worker thread only. Only this call turns a
    failure into `TokenStoreUnavailable`; the object store's errors pass through."""
    from redis.exceptions import RedisError  # noqa: PLC0415

    try:
        return store.resolve(token)
    except (RedisError, OSError) as exc:
        logger.warning("media_token.unavailable error=%s", type(exc).__name__)
        raise TokenStoreUnavailable from None


def unavailable() -> Response:
    return Response(
        content=b'{"detail":"temporarily unavailable"}',
        status_code=503,
        media_type="application/json",
        headers={"Retry-After": "5", "Cache-Control": "no-store"},
    )


def _iter_chunks(fileobj: IO[bytes]) -> Iterator[bytes]:
    while True:
        chunk = fileobj.read(_CHUNK_SIZE)
        if not chunk:
            break
        yield chunk


def _iter_ranges(read: Callable[[int, int], IO[bytes]], start: int, end: int) -> Iterator[bytes]:
    """Bytes `start..end` inclusive, one ranged store read at a time (run by Starlette in
    a worker thread: a sync iterator never blocks the event loop)."""
    position = start
    while position <= end:
        last = min(position + _RANGE_READ - 1, end)
        yield from _iter_chunks(read(position, last))
        position = last + 1


def parse_range(header: str | None, size: int) -> tuple[int, int] | None | bool:
    """A single `bytes=` range as inclusive (start, end); None when there is no usable
    range (absent, several ranges, another unit, or an invalid range such as `bytes=5-2`,
    whose last byte comes before its first: RFC 9110 §14.2 says to ignore it, so the whole
    object is sent); False when a valid range cannot be satisfied (416)."""
    if not header:
        return None
    match = _SINGLE_RANGE.match(header)
    if match is None:
        return None  # multi-range or another unit: RFC 9110 lets us send it all
    first, last = match.groups()
    if not first and not last:
        return None
    if not first:  # a suffix: the last N bytes
        length = int(last)
        if length == 0 or size == 0:
            return False
        return max(size - length, 0), size - 1
    start = int(first)
    if last and int(last) < start:
        return None  # an invalid range-spec, not an unsatisfiable one: ignored
    end = min(int(last), size - 1) if last else size - 1
    if start >= size:
        return False
    return start, end


class _Opened:
    """The object as this request reads it: its size, and either ranged reads from the
    store (`R2ObjectStore`) or the whole body already in memory (stores without ranges)."""

    def __init__(
        self,
        size: int,
        read: Callable[[int, int], IO[bytes]] | None = None,
        body: bytes | None = None,
    ) -> None:
        self.size = size
        self.read = read
        self.body = body

    def stream(self, start: int, end: int) -> Iterator[bytes]:
        if self.read is not None:
            return _iter_ranges(self.read, start, end)
        assert self.body is not None
        return iter((self.body[start : end + 1],)) if end >= start else iter(())


def _open(gate: ObjectGate, tenant_id: UUID, object_key: str) -> _Opened:
    """Size first (a HEAD on R2, no body read); a store that cannot read ranges (only
    `R2ObjectStore` offers them) falls back to `open_object`, the whole object, as before.
    Both doors check the tenant prefix before any store call."""
    try:
        size = gate.object_size(tenant_id, object_key)
    except (AttributeError, NotImplementedError):
        data = gate.open_object(tenant_id, object_key).read()
        return _Opened(len(data), body=data)
    return _Opened(
        size,
        read=lambda start, end: gate.open_range(tenant_id, object_key, start, end),
    )


def _open_unpurged(gate: ObjectGate, tenant_id: UUID, object_key: str) -> _Opened:
    """`_open`, refusing first an object of a piece the retention rule purged
    (m-24973446) or of a removed Galería medium: R2 may still hold its bytes, and it must
    answer the same 404 as a deleted object. Only this tenant's own folders are looked
    up; the gate's prefix check inside `_open` is unchanged."""
    refuse_if_purged(tenant_id, object_key)
    refuse_if_removed(tenant_id, object_key)
    return _open(gate, tenant_id, object_key)


def _resolve_and_open(
    token: str,
    get_store: Callable[[], MediaTokenStore],
    get_gate: Callable[[], ObjectGate],
) -> tuple[MediaTokenTarget, _Opened] | None:
    """Everything that blocks before the first byte, for one worker-thread hop; None for an
    unknown token."""
    store, gate = get_store(), get_gate()
    target = resolve_token(store, token)
    if target is None:
        return None
    return target, _open_unpurged(gate, target.tenant_id, target.object_key)


async def serve_public_media(
    token: str,
    request: Request,
    get_store: Callable[[], MediaTokenStore],
    get_gate: Callable[[], ObjectGate],
    cache_control: Callable[[MediaTokenTarget], str] | None = None,
) -> Response:
    """The route's answer, with the store and the gate given as factories so that callers
    (`r2_media`) build them off the event loop too. `cache_control` gives the
    `Cache-Control` of the bytes sent (200/206); without it they are not cached."""
    try:
        found = await asyncio.to_thread(_resolve_and_open, token, get_store, get_gate)
    except TokenStoreUnavailable:
        return unavailable()
    except (TenantPrefixViolation, ObjectNotFound):
        return _not_found()
    if found is None:
        return _not_found()
    target, opened = found

    size = opened.size
    wanted = parse_range(request.headers.get("range"), size)
    if wanted is False:
        return Response(
            status_code=416,
            headers={**_HEADERS, "Content-Range": f"bytes */{size}"},
        )
    start, end = wanted if isinstance(wanted, tuple) else (0, size - 1)
    headers = {**_HEADERS, "Content-Length": str(max(end - start + 1, 0))}
    if cache_control is not None:
        headers["Cache-Control"] = cache_control(target)
    status = 200
    if isinstance(wanted, tuple):
        status = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"

    if request.method == "HEAD":
        return Response(status_code=status, media_type=target.content_type, headers=headers)

    return StreamingResponse(
        opened.stream(start, end),
        status_code=status,
        media_type=target.content_type,
        headers=headers,
    )


@router.api_route("/{token}", methods=["GET", "HEAD"])
async def get_public_media(
    token: str,
    request: Request,
    store: MediaTokenStore = Depends(get_media_token_store),
    gate: ObjectGate = Depends(get_public_media_gate),
) -> Response:
    return await serve_public_media(token, request, lambda: store, lambda: gate)
