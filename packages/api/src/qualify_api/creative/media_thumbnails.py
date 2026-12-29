"""Grid thumbnails (ADR 28e amendment): a small WebP kept beside its original in R2, rendered
on the first request of its link, never at upload and never while a screen is built.

`photo.jpg` → `photo-jpg-thumb480.webp`, same folder, so removing or purging the folder takes
it along. Only Galería folders and generated piece folders are eligible.

`QUALIFY_MEDIA_THUMBNAILS=0` turns it off: screens link the originals, nothing is rendered.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from uuid import UUID

from qualify_creative.photo.thumbnail import CONTENT_TYPE, render_thumbnail
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.keys import gallery_root

logger = logging.getLogger(__name__)

SWITCH_ENV = "QUALIFY_MEDIA_THUMBNAILS"
SUFFIX = "thumb480.webp"
#: How long a request waits for the render before it is sent to the original.
WAIT_SECONDS = 6.0
#: Renders in flight (running and queued) per process.
MAX_QUEUED = 64
#: A key that failed to render is not tried again for this long.
FAILED_SECONDS = 10 * 60
MAX_FAILED = 1_000
#: Content type of each picture extension that gets a thumbnail.
IMAGE_TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "heic": "image/heic",
    "heif": "image/heif",
}

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_EXTENSIONS = "|".join(IMAGE_TYPES)
_ORIGINAL = re.compile(rf"(?P<stem>.+/[^/]+)\.(?P<ext>{_EXTENSIONS})")
_SMALL = re.compile(rf"(?P<stem>.+/[^/]+)-(?P<ext>{_EXTENSIONS})-{re.escape(SUFFIX)}")

#: One decode at a time per process, never on the event loop's default pool.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="thumbnail")
_lock = threading.Lock()
_jobs: dict[tuple[UUID, str], Future[bool]] = {}
_failed: OrderedDict[tuple[UUID, str], float] = OrderedDict()


def enabled() -> bool:
    return os.environ.get(SWITCH_ENV, "1").strip() != "0"


def eligible(tenant_id: UUID, key: str) -> bool:
    """True for a picture of THIS tenant in `gallery/{tenant}/{medium}/` or in
    `t/{tenant}/generated/{piece}/`; every other root is refused."""
    if not key or ".." in key or key.endswith(SUFFIX) or not _ORIGINAL.fullmatch(key):
        return False
    gallery = re.escape(gallery_root(tenant_id)) + rf"{_UUID}/[^/]+"
    piece = rf"t/{tenant_id}/generated/{_UUID}/.+"
    return bool(re.fullmatch(gallery, key) or re.fullmatch(piece, key))


def small_key(key: str) -> str:
    """Where the thumbnail of `key` (an eligible key) lives."""
    named = _ORIGINAL.fullmatch(key)
    assert named is not None
    return f"{named['stem']}-{named['ext']}-{SUFFIX}"


def original_of(tenant_id: UUID, key: str) -> str:
    """The eligible original `key` is the thumbnail of, "" when it is not one."""
    named = _SMALL.fullmatch(key)
    if named is None:
        return ""
    original = f"{named['stem']}.{named['ext']}"
    return original if eligible(tenant_id, original) else ""


def _render_and_store(gate: ObjectGate, tenant_id: UUID, key: str) -> None:
    small = small_key(key)
    if gate.has_object(tenant_id, small):
        return
    data = render_thumbnail(gate.open_object(tenant_id, key).read())
    body = io.BytesIO(data)
    try:
        if key.startswith(gallery_root(tenant_id)):
            media_id, name = small.removeprefix(gallery_root(tenant_id)).split("/", 1)
            gate.put_gallery_media(tenant_id, UUID(media_id), name, body, CONTENT_TYPE)
        else:
            gate.put_media(tenant_id, small, body, CONTENT_TYPE)
    except Exception:
        # another process may have written it first (`t/` refuses overwrites)
        if not gate.has_object(tenant_id, small):
            raise


def _job(gate: Callable[[], ObjectGate], tenant_id: UUID, key: str) -> bool:
    try:
        _render_and_store(gate(), tenant_id, key)
        return True
    except Exception as exc:  # noqa: BLE001 — the original is shown instead
        logger.warning("thumbnail render failed: %s", type(exc).__name__)
        with _lock:
            _failed[(tenant_id, key)] = time.monotonic() + FAILED_SECONDS
            while len(_failed) > MAX_FAILED:
                _failed.popitem(last=False)
        return False
    finally:
        with _lock:
            _jobs.pop((tenant_id, key), None)


def _submit(gate: Callable[[], ObjectGate], tenant_id: UUID, key: str) -> Future[bool] | None:
    """The one job of `key`, or None when it failed lately or the queue is full."""
    with _lock:
        job = _jobs.get((tenant_id, key))
        if job is not None:
            return job
        if _failed.get((tenant_id, key), 0.0) > time.monotonic() or len(_jobs) >= MAX_QUEUED:
            return None
        job = _jobs[(tenant_id, key)] = _executor.submit(_job, gate, tenant_id, key)
        return job


async def ensure(gate: Callable[[], ObjectGate], tenant_id: UUID, key: str) -> bool:
    """Whether the thumbnail of `key` (eligible, access already checked) is in the store,
    rendering it first if needed. Waits at most `WAIT_SECONDS`; a render still running then
    finishes on its own."""
    try:
        if await asyncio.to_thread(lambda: gate().has_object(tenant_id, small_key(key))):
            return True
    except Exception as exc:  # noqa: BLE001 — the original is shown instead
        logger.warning("thumbnail check failed: %s", type(exc).__name__)
        return False
    if not enabled():
        return False
    job = _submit(gate, tenant_id, key)
    if job is None:
        return False
    # `wait` never cancels the render, on a timeout or when the request is dropped.
    done, _ = await asyncio.wait({asyncio.wrap_future(job)}, timeout=WAIT_SECONDS)
    return bool(done) and job.result()


def reset() -> None:
    """Forget failures and finished work (tests)."""
    with _lock:
        _jobs.clear()
        _failed.clear()
