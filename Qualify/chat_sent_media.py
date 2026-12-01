"""The viewing path of a sticker / photo / video the business sent on WhatsApp — the I/O
half of `chat_sent_preview_vm` (founder's report 2026-11-30, m-25192037).

No new door: a key is shown only through the two the app already has.

- `seasonal/{tenant}/{brand}/…` (a sticker or video of the brand's library) →
  `seasonal_media.issue_seasonal_view_path`, bound to the business named in the outbox
  row's `attachment.brand_id` AND in the key (the gate's exact-shape rule refuses any
  mismatch), served by `/r2seasonal/{token}`.
- `t/{tenant}/…` / `gallery/{tenant}/…` (the chat's temporary copy, a catalog or piece
  photo) → `r2_media.issue_view_path`, which refuses any key outside THIS tenant's roots,
  served by `/r2media/{token}`.

Both routes are already in the Caddy matcher (`deploy/Caddyfile`, enforced by
`test_caddy_backend_routes.py`); nothing here adds a route. A key of another shape (an
old local upload, a Meta media id) is never shown.

**Which key survives.** The chat's copy (`t/{tenant}/whatsapp/outbound/…`) is deleted by
the daily outbound purge two days after the send when the bucket lets it
(`whatsapp.outbound_purge`), so the copy is tried first and the stored file it came from
(`source_key`) second; a HEAD through `ObjectGate.has_object` (tenant roots re-checked)
says which exists.

**The text never waits on R2** (code review of 72e5c85c). `resolve_many` is what the chat
calls on every read:

- answers already known (`_exists`, `EXISTS_TTL_SECONDS`, at most `EXISTS_MAX` entries)
  cost no I/O, so the 15 s refresh normally checks nothing;
- the rest are checked in parallel (`WORKERS` threads) under ONE time budget
  (`BUDGET_SECONDS`) through a gate with short timeouts and a single attempt
  (`R2Settings.bounded`, the reel-cover route's posture); what is not answered in time is
  `unavailable` and is asked again on a later refresh;
- the first R2 / Redis failure opens a short breaker (`BACKOFF_SECONDS`): until it closes
  every unknown file is `unavailable` at once, with no I/O at all. Failures are never
  cached as "gone".

Blocking (boto3 + Redis): callers run it in `asyncio.to_thread`.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from functools import cache
from typing import Any, Final
from uuid import UUID

from .chat_sent_preview_vm import PREVIEW_VIDEO, MediaRef, SentMedia

logger = logging.getLogger(__name__)

#: How long "this key exists / is gone" is trusted. Under the view token's own hour.
EXISTS_TTL_SECONDS: Final = 30 * 60
#: The existence cache's size bound (oldest answers leave first).
EXISTS_MAX: Final = 4096
#: The whole page's checks, at most (the text is drawn after this, whatever R2 does).
BUDGET_SECONDS: Final = 2.5
#: Parallel checks of one page.
WORKERS: Final = 4
#: After an R2 / Redis failure, nothing is asked for this long.
BACKOFF_SECONDS: Final = 30.0
#: The bounded gate's timeouts (seconds) and attempts.
CONNECT_SECONDS: Final = 1.0
READ_SECONDS: Final = 1.5
_SEASONAL_ROOT: Final = "seasonal/"

_exists: OrderedDict[tuple[UUID, str], tuple[bool, float]] = OrderedDict()
_lock = threading.Lock()
_down_until = 0.0


class _Unavailable(Exception):
    """The breaker is open: this check is not attempted."""


def _known(tenant_id: UUID, key: str, now: float) -> bool | None:
    with _lock:
        hit = _exists.get((tenant_id, key))
        if hit is None or now - hit[1] >= EXISTS_TTL_SECONDS:
            return None
        return hit[0]


def _remember(tenant_id: UUID, key: str, found: bool, now: float) -> None:
    with _lock:
        _exists[(tenant_id, key)] = (found, now)
        _exists.move_to_end((tenant_id, key))
        while len(_exists) > EXISTS_MAX:
            _exists.popitem(last=False)


def _breaker_open(now: float) -> bool:
    with _lock:
        return now < _down_until


def _trip(now: float) -> None:
    global _down_until
    with _lock:
        _down_until = now + BACKOFF_SECONDS


def _exists_now(tenant_id: UUID, key: str, gate: Any) -> bool:
    now = time.monotonic()
    known = _known(tenant_id, key, now)
    if known is not None:
        return known
    if _breaker_open(now):
        raise _Unavailable
    found = bool(gate.has_object(tenant_id, key))
    _remember(tenant_id, key, found, now)
    return found


def _brand(value: str) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


@cache
def _bounded_gate() -> Any:
    """The app's R2 door with short timeouts and one attempt, built once."""
    from qualify_shared.objects.config import R2Settings  # noqa: PLC0415
    from qualify_shared.objects.gate import ObjectGate  # noqa: PLC0415
    from qualify_shared.objects.s3 import R2ObjectStore  # noqa: PLC0415

    settings = R2Settings.from_env().bounded(connect=CONNECT_SECONDS, read=READ_SECONDS, attempts=1)
    return ObjectGate(R2ObjectStore(settings))


def resolve(
    tenant_id: UUID,
    ref: MediaRef,
    *,
    gate: Any,
    issue_view: Callable[..., str] | None = None,
    issue_seasonal: Callable[..., str] | None = None,
) -> SentMedia:
    """The first candidate key that still exists, as a tenant-bound viewing path. Raises
    on an R2 / Redis failure (`resolve_many` turns it into `unavailable`)."""
    from qualify_shared.objects.keys import (  # noqa: PLC0415
        TenantPrefixViolation,
        require_tenant_object,
    )

    from .r2_media import is_r2_key, issue_view_path  # noqa: PLC0415
    from .seasonal_media import issue_seasonal_view_path, require_seasonal_key  # noqa: PLC0415

    view = issue_view or issue_view_path
    seasonal = issue_seasonal or issue_seasonal_view_path
    media_type = "video" if ref.kind == PREVIEW_VIDEO else "image"
    for key in ref.candidates:
        if key.startswith(_SEASONAL_ROOT):
            brand = _brand(ref.brand_id)
            if brand is None:
                continue
            # The business-bound shape check first: a key of another business (or tenant)
            # never reaches the bucket.
            try:
                require_seasonal_key(tenant_id, brand, key, gate=gate)
            except TenantPrefixViolation:
                continue
            if not _exists_now(tenant_id, key, gate):
                continue
            path = seasonal(tenant_id, brand, key, gate=gate)
        elif is_r2_key(key):
            try:
                require_tenant_object(tenant_id, key)
            except TenantPrefixViolation:
                continue
            if not _exists_now(tenant_id, key, gate):
                continue
            path = view(tenant_id, key, media_type, ref.content_type)
        else:
            continue
        if path:
            return SentMedia(src=path)
    return SentMedia(gone=True)


def resolve_many(
    tenant_id: UUID,
    refs: Mapping[str, MediaRef],
    *,
    gate: Any = None,
    budget_seconds: float = BUDGET_SECONDS,
    issue_view: Callable[..., str] | None = None,
    issue_seasonal: Callable[..., str] | None = None,
) -> dict[str, SentMedia]:
    """Bubble id → `SentMedia` for one page, in at most `budget_seconds` (see the module
    docstring). Never raises."""
    if not refs:
        return {}
    if _breaker_open(time.monotonic()) and not _all_known(tenant_id, refs):
        # Answer what the cache knows; the rest waits for the breaker to close.
        return {i: _from_cache(tenant_id, r) for i, r in refs.items()}
    try:
        store_gate = gate or _bounded_gate()
    except Exception as exc:  # noqa: BLE001 — no R2 configured: no previews, the text stays
        logger.warning("sent media gate not built: %s", type(exc).__name__)
        _trip(time.monotonic())
        return {i: SentMedia(unavailable=True) for i in refs}
    out: dict[str, SentMedia] = {}
    pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="sent-media")
    try:
        futures = {
            pool.submit(
                resolve,
                tenant_id,
                ref,
                gate=store_gate,
                issue_view=issue_view,
                issue_seasonal=issue_seasonal,
            ): vm_id
            for vm_id, ref in refs.items()
        }
        deadline = time.monotonic() + budget_seconds
        pending = set(futures)
        while pending:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            done, pending = wait(pending, timeout=left, return_when=FIRST_EXCEPTION)
            failed = False
            for future in done:
                vm_id = futures[future]
                exc = future.exception()
                if exc is None:
                    out[vm_id] = future.result()
                    continue
                out[vm_id] = SentMedia(unavailable=True)
                if not isinstance(exc, _Unavailable):
                    logger.warning("sent media preview not resolved: %s", type(exc).__name__)
                    failed = True
            if failed:  # stop asking: the rest of the page is `unavailable`
                _trip(time.monotonic())
                break
    finally:
        # Never wait for a slow HEAD: its thread finishes on its own (bounded timeouts).
        pool.shutdown(wait=False, cancel_futures=True)
    for vm_id in refs:
        out.setdefault(vm_id, SentMedia(unavailable=True))
    return out


def _all_known(tenant_id: UUID, refs: Mapping[str, MediaRef]) -> bool:
    return all(not _from_cache(tenant_id, r).unavailable for r in refs.values())


def _from_cache(tenant_id: UUID, ref: MediaRef) -> SentMedia:
    """What the cache alone can say: only "gone" (every candidate known missing); a file
    known to exist still needs its token minted, so it reads as `unavailable` here."""
    now = time.monotonic()
    answers = [_known(tenant_id, k, now) for k in ref.candidates]
    if answers and all(a is False for a in answers):
        return SentMedia(gone=True)
    return SentMedia(unavailable=True)


def clear_cache() -> None:
    """Tests only: forget every existence answer and close the breaker."""
    global _down_until
    with _lock:
        _exists.clear()
        _down_until = 0.0


__all__ = [
    "BACKOFF_SECONDS",
    "BUDGET_SECONDS",
    "EXISTS_MAX",
    "EXISTS_TTL_SECONDS",
    "SentMedia",
    "clear_cache",
    "resolve",
    "resolve_many",
]
