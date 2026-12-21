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
- the first R2 / Redis failure, OR a budget that runs out with checks still pending,
  opens a short block (`BACKOFF_SECONDS`): until it closes every unknown file is
  `unavailable` at once, with no I/O at all, while a file already known to exist keeps
  its still-valid path (`PATH_TTL_SECONDS`). Failures are never cached as "gone";
- at most `MAX_INFLIGHT` checks run in the whole process: a check that hangs keeps its
  permit until it returns, so stuck threads can never pile up past that bound.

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
#: Checks in flight in the whole process, at most. A check that hangs (R2 dropping
#: packets, a Redis call with no answer) keeps its permit until it returns, so hung
#: threads can never pile up past this: once all permits are held, new checks are not
#: started and their files read as `unavailable`.
MAX_INFLIGHT: Final = 8
#: How long a minted viewing path is reused while the block is open. `r2_media` /
#: `seasonal_media` hand out a path only with more than 15 min of token life left, so
#: anything under that is still valid.
PATH_TTL_SECONDS: Final = 10 * 60
_SEASONAL_ROOT: Final = "seasonal/"

_exists: OrderedDict[tuple[UUID, str], tuple[bool, float]] = OrderedDict()
#: (tenant, business named by the row, key) → minted path: a path is reused only for the
#: very binding it was minted under, so a cached seasonal path never skips the
#: business check for a row that names another business.
_paths: OrderedDict[tuple[UUID, str, str], tuple[str, float]] = OrderedDict()
_lock = threading.Lock()
_down_until = 0.0
_inflight = threading.BoundedSemaphore(MAX_INFLIGHT)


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


def _remember_path(tenant_id: UUID, brand: str, key: str, path: str, now: float) -> None:
    with _lock:
        _paths[(tenant_id, brand, key)] = (path, now)
        _paths.move_to_end((tenant_id, brand, key))
        while len(_paths) > EXISTS_MAX:
            _paths.popitem(last=False)


def _cached_path(tenant_id: UUID, brand: str, key: str, now: float) -> str:
    with _lock:
        hit = _paths.get((tenant_id, brand, key))
    return hit[0] if hit is not None and now - hit[1] < PATH_TTL_SECONDS else ""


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
            _remember_path(tenant_id, ref.brand_id, key, path, time.monotonic())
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
    out: dict[str, SentMedia] = {}
    unknown: dict[str, MediaRef] = {}
    for vm_id, ref in refs.items():
        known = _from_cache(tenant_id, ref)
        if known.unavailable:
            unknown[vm_id] = ref
        else:
            out[vm_id] = known  # a fresh path or "gone": no I/O at all
    if not unknown:
        return out
    if _breaker_open(time.monotonic()):
        # The block is open: what the cache knows stays on screen, the rest waits.
        return {**out, **{i: SentMedia(unavailable=True) for i in unknown}}
    try:
        store_gate = gate or _bounded_gate()
    except Exception as exc:  # noqa: BLE001 — no R2 configured: no previews, the text stays
        logger.warning("sent media gate not built: %s", type(exc).__name__)
        _trip(time.monotonic())
        return {**out, **{i: SentMedia(unavailable=True) for i in unknown}}

    def check(ref: MediaRef) -> SentMedia:
        try:
            return resolve(
                tenant_id,
                ref,
                gate=store_gate,
                issue_view=issue_view,
                issue_seasonal=issue_seasonal,
            )
        finally:
            _inflight.release()

    pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="sent-media")
    futures: dict[Any, str] = {}
    try:
        for vm_id, ref in unknown.items():
            if not _inflight.acquire(blocking=False):
                # Every permit is held by checks that have not returned: R2 / Redis is
                # hanging. Start nothing more and block for a while.
                _trip(time.monotonic())
                break
            try:
                futures[pool.submit(check, ref)] = vm_id
            except RuntimeError:
                _inflight.release()
                break
        deadline = time.monotonic() + budget_seconds
        pending = set(futures)
        while pending:
            left = deadline - time.monotonic()
            if left <= 0:
                # The budget ran out with checks still pending: R2 / Redis is too slow
                # to wait on; block the next refreshes instead of starting more checks.
                _trip(time.monotonic())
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
        # Never wait for a slow check: it keeps its permit until it returns, and
        # `MAX_INFLIGHT` bounds how many can be stuck at once.
        for future in futures:
            if future.cancel():  # never started: its `check` will not release the permit
                _inflight.release()
        pool.shutdown(wait=False)
    for vm_id in refs:
        out.setdefault(vm_id, SentMedia(unavailable=True))
    return out


def _from_cache(tenant_id: UUID, ref: MediaRef) -> SentMedia:
    """What the caches alone can say, in candidate order: the first file known to exist
    with a still-valid path → `src`; every candidate known missing → `gone`; otherwise
    `unavailable` (a check is needed)."""
    now = time.monotonic()
    for key in ref.candidates:
        known = _known(tenant_id, key, now)
        if known is False:
            continue
        path = _cached_path(tenant_id, ref.brand_id, key, now) if known else ""
        return SentMedia(src=path) if path else SentMedia(unavailable=True)
    return SentMedia(gone=True)


def clear_cache() -> None:
    """Tests only: forget every answer and path, and close the block."""
    global _down_until
    with _lock:
        _exists.clear()
        _paths.clear()
        _down_until = 0.0


__all__ = [
    "BACKOFF_SECONDS",
    "BUDGET_SECONDS",
    "EXISTS_MAX",
    "EXISTS_TTL_SECONDS",
    "MAX_INFLIGHT",
    "PATH_TTL_SECONDS",
    "SentMedia",
    "clear_cache",
    "resolve",
    "resolve_many",
]
