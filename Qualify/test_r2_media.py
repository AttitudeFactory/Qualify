"""R2-only media on the draft screen and the Planificador (`r2_media.py`).

No R2, no Redis: an in-memory object store behind the REAL `ObjectGate` (so the tenant-
prefix check is the production one) and a dict behind the REAL `MediaTokenStore` (so
tokens are hashed and resolved exactly as in production). The route under test is the
real `r2_media.router`, served by FastAPI's TestClient.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import socket
import threading
import time
from uuid import UUID

import httpx
import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from qualify_api.catalog import removed_media
from qualify_api.publishing import composition
from qualify_api.publishing.media_token import MediaTokenStore
from qualify_shared.objects import s3
from qualify_shared.objects.config import R2Settings
from qualify_shared.objects.gate import ObjectGate, ObjectNotFound

from . import creative_provider, piece_download, planner_provider, r2_media, seasonal_media
from .creative_vm import MediaVM, build_media_vms

TENANT_A = UUID("a0000000-0000-4000-8000-00000000000a")
TENANT_B = UUID("b0000000-0000-4000-8000-00000000000b")
KEY_A = f"t/{TENANT_A}/media/c1/video-a"
KEY_B = f"t/{TENANT_B}/media/c2/video-b"
VIDEO = b"\x00\x00\x00\x18ftypmp42-fake-video-bytes"
KEY_BIG = f"t/{TENANT_A}/media/c1/big-video"
BIG = bytes(range(256)) * (3 * 1024 * 1024 // 256)  # 3 MiB, above MAX_RANGE_BYTES


class _Redis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def set(self, name: str, value: str, *, ex: int | None = None) -> bool:
        self.data[name] = value
        return True

    def get(self, name: str) -> str | None:
        return self.data.get(name)


class _Store:
    """The raw object sink the gate wraps: knows nothing about tenants, like R2."""

    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects
        self.full_reads: list[str] = []
        self.range_reads: list[tuple[str, int, int]] = []

    def put(self, key: str, fileobj, content_type: str) -> None:  # pragma: no cover
        self.objects[key] = fileobj.read()

    def open(self, key: str):
        if key not in self.objects:
            raise ObjectNotFound(key)
        self.full_reads.append(key)
        return io.BytesIO(self.objects[key])

    def size(self, key: str) -> int:
        if key not in self.objects:
            raise ObjectNotFound(key)
        return len(self.objects[key])

    def open_range(self, key: str, start: int, end: int):
        if key not in self.objects:
            raise ObjectNotFound(key)
        self.range_reads.append((key, start, end))
        return io.BytesIO(self.objects[key][start : end + 1])


@pytest.fixture
def backend(monkeypatch):
    tokens = MediaTokenStore(_Redis(), ttl_seconds=r2_media.VIEW_TTL_SECONDS)
    store = _Store({KEY_A: VIDEO, KEY_B: b"tenant-b-secret", KEY_BIG: BIG})
    gate = ObjectGate(store)
    monkeypatch.setattr(r2_media, "_token_store", lambda: tokens)
    monkeypatch.setattr(r2_media, "_issued", {})  # no path minted by another test
    monkeypatch.setattr(r2_media, "_gate", lambda: gate)
    # every Galería medium is there, without a database (ADR 28e amendment)
    monkeypatch.setattr(removed_media, "lookup", lambda tenant, media: True)
    removed_media.clear_cache()
    app = FastAPI()
    app.include_router(r2_media.router)
    client = TestClient(app)
    client.store = store  # type: ignore[attr-defined]
    return client, tokens


# --- minting: only the viewer's own R2 objects ------------------------------------------


def test_a_valid_r2_video_is_served_with_its_type(backend) -> None:
    client, _ = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    assert path.startswith("/r2media/") and KEY_A not in path  # opaque, not the key
    response = client.get(path)
    assert response.status_code == 200
    assert response.content == VIDEO
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["cache-control"].startswith("private, max-age=")
    assert "content-disposition" not in response.headers


def test_a_gallery_photo_of_the_viewer_is_served_and_another_tenants_is_not(backend) -> None:
    """m-24971181: Galería files live at `gallery/{tenant}/…`, outside the bucket lock on
    `t/`; the preview serves the viewer's own and refuses anyone else's."""
    client, _ = backend
    mine = f"gallery/{TENANT_A}/{TENANT_B}/photo.jpg"
    theirs = f"gallery/{TENANT_B}/{TENANT_A}/photo.jpg"
    client.store.objects[mine] = b"\xff\xd8mine"  # type: ignore[attr-defined]
    client.store.objects[theirs] = b"\xff\xd8theirs"  # type: ignore[attr-defined]
    assert r2_media.is_r2_key(mine)
    path = r2_media.issue_view_path(TENANT_A, mine, "image")
    response = client.get(path)
    assert response.status_code == 200 and response.content == b"\xff\xd8mine"
    assert r2_media.issue_view_path(TENANT_A, theirs, "image") == ""


def test_download_asks_the_browser_to_save_the_file(backend) -> None:
    client, _ = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    response = client.get(path + "?download=1")
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="qualify-media.mp4"'


def test_a_head_request_answers_without_reading_the_object(backend) -> None:
    client, _ = backend
    response = client.head(r2_media.issue_view_path(TENANT_A, KEY_A, "video"))
    assert response.status_code == 200 and response.content == b""
    assert response.headers["content-length"] == str(len(VIDEO))
    assert response.headers["accept-ranges"] == "bytes"
    assert client.store.full_reads == [] and client.store.range_reads == []


# --- HTTP Range: what a <video> actually asks for ------------------------------------------


def test_a_byte_range_returns_exactly_those_bytes(backend) -> None:
    client, _ = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    response = client.get(path, headers={"Range": "bytes=4-7"})
    assert response.status_code == 206
    assert response.content == VIDEO[4:8]
    assert response.headers["content-range"] == f"bytes 4-7/{len(VIDEO)}"
    assert response.headers["content-type"] == "video/mp4"
    assert client.store.full_reads == []  # only the range was read from the store


def test_an_open_ended_range_is_capped_so_a_card_never_pulls_a_whole_reel(backend) -> None:
    client, _ = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_BIG, "video")
    response = client.get(path, headers={"Range": "bytes=0-"})
    cap = r2_media.MAX_RANGE_BYTES
    assert response.status_code == 206
    assert len(response.content) == cap
    assert response.headers["content-range"] == f"bytes 0-{cap - 1}/{len(BIG)}"
    assert client.store.range_reads == [(KEY_BIG, 0, cap - 1)]


def test_a_suffix_range_returns_the_last_bytes(backend) -> None:
    client, _ = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    response = client.get(path, headers={"Range": "bytes=-5"})
    assert response.status_code == 206 and response.content == VIDEO[-5:]


def test_an_unsatisfiable_range_is_a_416(backend) -> None:
    client, _ = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    response = client.get(path, headers={"Range": f"bytes={len(VIDEO) + 10}-"})
    assert response.status_code == 416
    assert response.headers["content-range"] == f"bytes */{len(VIDEO)}"


def test_a_range_header_this_route_does_not_understand_serves_the_whole_object(backend) -> None:
    client, _ = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    response = client.get(path, headers={"Range": "bytes=0-1,4-5"})
    assert response.status_code == 200 and response.content == VIDEO


def test_a_ranged_request_for_another_tenants_object_is_still_a_404(backend) -> None:
    client, tokens = backend
    forged = tokens.issue(tenant_id=TENANT_A, object_key=KEY_B, content_type="video/mp4")
    response = client.get(f"{r2_media.R2_MEDIA_ROUTE}/{forged}", headers={"Range": "bytes=0-"})
    assert response.status_code == 404
    assert b"tenant-b-secret" not in response.content


def test_a_ranged_request_for_a_missing_object_is_the_same_404(backend) -> None:
    client, _ = backend
    path = r2_media.issue_view_path(TENANT_A, f"t/{TENANT_A}/media/c1/gone", "video")
    response = client.get(path, headers={"Range": "bytes=0-"})
    assert response.status_code == 404
    assert response.content == b'{"detail":"not found"}'


@pytest.mark.parametrize(
    ("header", "size", "expected"),
    [
        ("bytes=0-99", 1000, (0, 99)),
        ("bytes=900-", 1000, (900, 999)),
        ("bytes=-100", 1000, (900, 999)),
        ("bytes=0-5000", 1000, (0, 999)),
        ("bytes=1000-", 1000, None),
        ("bytes=10-5", 1000, None),
    ],
)
def test_parse_range(header: str, size: int, expected) -> None:
    assert r2_media.parse_range(header, size) == expected


@pytest.mark.parametrize("header", ["bytes=0-1,3-4", "items=0-1", "bytes=-", "garbage"])
def test_parse_range_refuses_what_it_does_not_understand(header: str) -> None:
    with pytest.raises(ValueError):
        r2_media.parse_range(header, 1000)


def test_no_url_is_minted_for_another_tenants_object(backend) -> None:
    _, tokens = backend
    assert r2_media.issue_view_path(TENANT_A, KEY_B, "video") == ""


def test_a_token_naming_another_tenants_object_is_refused_on_the_way_out(backend) -> None:
    """Defence in depth: even a token whose mapping pairs tenant A with tenant B's key
    (never minted by `issue_view_path`) gets the gate's prefix refusal → 404."""
    client, tokens = backend
    forged = tokens.issue(tenant_id=TENANT_A, object_key=KEY_B, content_type="video/mp4")
    response = client.get(f"{r2_media.R2_MEDIA_ROUTE}/{forged}")
    assert response.status_code == 404
    assert b"tenant-b-secret" not in response.content


@pytest.mark.parametrize("key", ["generated/a0/d1/video.mp4", "uploads/x.png", "", "https://x"])
def test_keys_outside_r2_keep_the_local_path(key: str, backend) -> None:
    assert r2_media.issue_view_path(TENANT_A, key, "video") == ""


# --- the single 404 -----------------------------------------------------------------------


def test_an_unknown_token_is_a_404(backend) -> None:
    client, _ = backend
    response = client.get(f"{r2_media.R2_MEDIA_ROUTE}/not-a-real-token")
    assert response.status_code == 404
    assert response.content == b'{"detail":"not found"}'


def test_a_missing_object_is_the_same_404(backend) -> None:
    client, _ = backend
    gone = f"t/{TENANT_A}/media/c1/deleted"
    path = r2_media.issue_view_path(TENANT_A, gone, "video")
    response = client.get(path)
    assert response.status_code == 404
    assert response.content == b'{"detail":"not found"}'


# --- the draft screen and the Planificador dialog ----------------------------------------


def test_the_draft_screen_gets_urls_only_for_r2_media(backend) -> None:
    media = build_media_vms(
        [
            (KEY_A, "video", 0, None),
            ("generated/a/d/image.jpg", "image", 1, None),
        ]
    )
    out = creative_provider._with_r2_urls(TENANT_A, media)
    assert out[0].url.startswith("/r2media/")
    assert out[1].url == ""  # local upload store, resolved by the page as before


def test_no_media_means_no_urls_and_no_tokens(backend) -> None:
    _, tokens = backend
    assert creative_provider._with_r2_urls(TENANT_A, ()) == ()
    assert planner_provider._video_url(TENANT_A, None) == ""
    assert tokens._redis.data == {}


def test_a_token_that_cannot_be_minted_only_costs_the_preview(monkeypatch) -> None:
    def _down():
        raise ConnectionError("redis down")

    monkeypatch.setattr(r2_media, "_token_store", _down)
    (item,) = creative_provider._with_r2_urls(TENANT_A, (MediaVM(KEY_A, "video", 0, "Video"),))
    assert item.url == ""
    assert planner_provider._video_url(TENANT_A, KEY_A) == ""


def test_the_planner_dialog_gets_a_playable_url(backend) -> None:
    client, _ = backend
    path = planner_provider._video_url(TENANT_A, KEY_A)
    assert client.get(path).content == VIDEO


# --- the Planificador cards (list + calendar) ------------------------------------------------


def test_the_week_mints_one_url_per_post_with_an_r2_video(backend) -> None:
    from types import SimpleNamespace
    from uuid import uuid4

    _, tokens = backend
    reel, image = uuid4(), uuid4()

    def planned(post_id, key):
        return SimpleNamespace(post=SimpleNamespace(post_id=post_id, video_object_key=key))

    urls = planner_provider._week_video_urls(
        TENANT_A,
        [
            planned(reel, KEY_A),
            planned(reel, KEY_A),
            planned(image, None),
            SimpleNamespace(post=None),
        ],
    )
    assert list(urls) == [str(reel)]  # the same POST scheduled twice → one token
    assert urls[str(reel)].startswith("/r2media/")
    assert len(tokens._redis.data) == 1


def test_a_card_carries_the_video_url_it_was_given() -> None:
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    from .planner_vm import CardInput, build_card

    card = build_card(
        CardInput(
            event_id="e1",
            post_id="p1",
            scheduled_at=datetime(2026, 9, 29, 21, 20, tzinfo=UTC),
            status="published",
            overdue=False,
            connection_id="c1",
            post_title="Reel",
            video_url="/r2media/tok",
        ),
        zone=ZoneInfo("America/Caracas"),
        connections={"c1": ("instagram", "@qualifymkt.co")},
    )
    assert card.video_url == "/r2media/tok"


# --- one browser cache entry per video (2026-09-30 measurement) ------------------------------


def test_the_same_video_gets_the_same_url_so_cards_and_dialog_share_the_cache(backend) -> None:
    _, tokens = backend
    first = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    again = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    other_video = r2_media.issue_view_path(TENANT_A, KEY_BIG, "video")
    assert first == again and first != other_video
    assert len(tokens._redis.data) == 2  # one token per video, not per card
    # Another tenant never gets that URL (it gets no URL at all for A's key).
    assert r2_media.issue_view_path(TENANT_B, KEY_A, "video") == ""


def test_a_picture_that_did_not_load_gets_a_new_path_and_the_others_share_it(backend) -> None:
    first = r2_media.issue_view_path(TENANT_A, KEY_A, "image")
    new = r2_media.issue_view_path(TENANT_A, KEY_A, "image", renew=True)
    assert new != first and r2_media.issue_view_path(TENANT_A, KEY_A, "image") == new


def test_a_path_close_to_expiry_is_not_reused(backend, monkeypatch) -> None:
    first = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    real = r2_media.time.monotonic
    later = real() + r2_media.VIEW_TTL_SECONDS - r2_media._REUSE_MARGIN_SECONDS + 1
    monkeypatch.setattr(r2_media.time, "monotonic", lambda: later)
    assert r2_media.issue_view_path(TENANT_A, KEY_A, "video") != first


def test_a_cached_path_is_reused_only_for_the_store_that_minted_it(backend) -> None:
    """A garbage-collected store's `id()` can be reused by a new one: its cached path must
    not be served for a token the new store never issued (CI flake on PR #604)."""
    _, tokens = backend
    r2_media._issued[(TENANT_A, KEY_A, id(tokens))] = (
        "/r2media/stale",
        r2_media.time.monotonic() + 3600,
        object(),  # another store that happened to have the same id
    )
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    assert path != "/r2media/stale"
    assert tokens.resolve(path.rsplit("/", 1)[-1]) is not None
    assert r2_media.issue_view_path(TENANT_A, KEY_A, "video") == path


def test_the_path_cache_is_pruned_on_insert(backend, monkeypatch) -> None:
    """Entries past their reuse margin go on the next insert, so the cache does not keep
    old stores (or paths) alive for the life of the process."""
    clock = [1000.0]
    monkeypatch.setattr(r2_media.time, "monotonic", lambda: clock[0])
    r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    assert len(r2_media._issued) == 1
    clock[0] += r2_media.VIEW_TTL_SECONDS  # the first path is past its margin
    r2_media.issue_view_path(TENANT_A, KEY_BIG, "video")
    assert len(r2_media._issued) == 1  # the stale entry went on that insert


def test_ranged_responses_are_privately_cacheable(backend) -> None:
    client, _ = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    response = client.get(path, headers={"Range": "bytes=0-3"})
    assert response.status_code == 206
    cache = response.headers["cache-control"]
    assert cache.startswith("private, max-age=") and "no-store" not in cache


# --- R2-only media without a provider URL; R2 calls off the event loop -------------------


def test_is_r2_key_is_safe_for_a_missing_key() -> None:
    assert r2_media.is_r2_key(None) is False
    assert r2_media.is_r2_key("") is False
    assert r2_media.is_r2_key(KEY_A) is True


def test_a_draft_with_r2_only_media_opens(backend, monkeypatch) -> None:
    """`image_assets.media_url` is NULL for media that lives only in R2 (nullable since
    0009): the draft screen used to crash on it (`None.startswith`). It now resolves the
    object key and gets a playable URL."""
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from uuid import uuid4

    from qualify_api.creative.service import ImageRecord

    monkeypatch.setattr(creative_provider, "_draft_costs", lambda t, d: (None, ()))
    # «Descargar todo» (m-24828908) mints its own token: kept off the real Redis here
    monkeypatch.setattr(creative_provider, "issue_download_path", lambda t, d: "/piece-download/t")
    monkeypatch.setattr(creative_provider, "_brand_name", lambda t: "Marca")
    record = ImageRecord(
        id=uuid4(),
        media_url=None,
        width=None,
        height=None,
        aspect_ratio=None,
        media_type="video",
        object_key=KEY_A,
    )
    detail = SimpleNamespace(
        id=uuid4(),
        revision=1,
        status="approved",
        failure_reason=None,
        variants=(),
        image=None,
        voice_profile_version=None,
        requires_ai_disclosure=False,
        created_at=datetime.now(UTC),
        kind="video",
        media=(record,),
        failure_detail=None,
        title="Reel",
        warnings=(),
    )
    vm = creative_provider._detail_to_vm(TENANT_A, detail)
    assert vm.media[0].key == KEY_A
    assert vm.media[0].url.startswith("/r2media/")
    assert (vm.download_path, vm.download_name) == ("/piece-download/t", "marca-reel.zip")


def test_ranged_reads_run_off_the_event_loop(backend, monkeypatch) -> None:
    """A video streams in 1 MB ranges; each R2 call is blocking network I/O. Run on the
    event loop it froze every Reflex event of the (single-process) backend."""
    client, _tokens = backend
    offloaded: list[str] = []
    real = r2_media.asyncio.to_thread

    async def recording(fn, *args, **kwargs):
        offloaded.append(getattr(fn, "__name__", "lambda"))
        return await real(fn, *args, **kwargs)

    monkeypatch.setattr(r2_media.asyncio, "to_thread", recording)
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    response = client.get(path, headers={"Range": "bytes=0-3"})
    assert response.status_code == 206
    assert offloaded == ["_resolve", "_size", "<lambda>"]  # token, size probe, range read


# --- m-24973446: a purged piece's objects may stay in R2 (bucket lock on `t/`) ----------

PURGED_DRAFT = UUID("c0000000-0000-4000-8000-00000000000c")
KEY_PURGED = f"t/{TENANT_A}/generated/{PURGED_DRAFT}/r1/video.mp4"


def test_a_purged_piece_is_not_served_by_any_method_although_r2_holds_it(
    backend, monkeypatch
) -> None:
    from qualify_api.creative import purged_media

    client, _tokens = backend
    client.store.objects[KEY_PURGED] = VIDEO
    purged_media.clear_cache()
    monkeypatch.setattr(purged_media, "lookup", lambda tenant, draft: draft == PURGED_DRAFT)
    try:
        path = r2_media.issue_view_path(TENANT_A, KEY_PURGED, "video")
        assert client.get(path).status_code == 404
        assert client.get(path + "?download=1").status_code == 404
        assert client.head(path).status_code == 404
        assert client.get(path, headers={"Range": "bytes=0-3"}).status_code == 404
        assert client.store.full_reads == [] and client.store.range_reads == []
        # the same route still serves a piece that was not purged
        assert client.get(r2_media.issue_view_path(TENANT_A, KEY_A, "video")).status_code == 200
    finally:
        purged_media.clear_cache()


# -- m-25398452: the Redis read leaves the event loop, has timeouts and fails as a 503 ------


class _SpyTokens:
    """Records the thread of every `resolve`, can be slow (counting the loop's ticks
    meanwhile) or fail."""

    def __init__(self, inner, *, delay: float = 0.0, error: Exception | None = None) -> None:
        self.inner = inner
        self.delay = delay
        self.error = error
        self.threads: list[int] = []
        self.ticks = 0
        self.ticks_during_resolve = 0

    def resolve(self, token: str):
        self.threads.append(threading.get_ident())
        before = self.ticks
        time.sleep(self.delay)
        self.ticks_during_resolve = self.ticks - before
        if self.error is not None:
            raise self.error
        return self.inner.resolve(token)


async def _send(router, method: str, url: str, headers: dict[str, str] | None = None):
    app = FastAPI()
    app.include_router(router)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, url, headers=headers)


def _send_while_ticking(tokens: _SpyTokens, router, url: str):
    async def ticker() -> None:
        while True:
            await asyncio.sleep(0.01)
            tokens.ticks += 1

    async def scenario():
        ticking = asyncio.create_task(ticker())
        try:
            return await _send(router, "GET", url)
        finally:
            ticking.cancel()

    return asyncio.run(scenario())


def _assert_unavailable(response) -> None:
    assert response.status_code == 503
    assert response.json() == {"detail": "temporarily unavailable"}
    assert response.headers["retry-after"] == "5"
    assert response.headers["cache-control"] == "no-store"


def _assert_only_the_class_was_logged(caplog, error_type: type, token: str, tenant: UUID) -> None:
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and warnings[0].exc_info is None
    assert error_type.__name__ in warnings[0].getMessage()
    for record in caplog.records:
        if not record.name.startswith("httpx"):
            assert token not in record.getMessage() and str(tenant) not in record.getMessage()


_ERRORS = [redis.exceptions.TimeoutError, redis.exceptions.ConnectionError]


@pytest.fixture
def silent_redis(monkeypatch):
    """A TCP server that accepts and never answers. It hangs up after 5 s, so a client
    without timeouts fails the test instead of hanging it."""
    server = socket.create_server(("127.0.0.1", 0))
    done = threading.Event()

    def accept() -> None:
        with contextlib.suppress(OSError):
            while True:
                connection = server.accept()[0]
                threading.Thread(
                    target=lambda c=connection: (done.wait(5), c.close()), daemon=True
                ).start()

    threading.Thread(target=accept, daemon=True).start()
    monkeypatch.setenv("QUALIFY_REDIS_URL", f"redis://127.0.0.1:{server.getsockname()[1]}/0")
    monkeypatch.setattr(composition, "PUBLIC_MEDIA_REDIS_TIMEOUT_SECONDS", 0.2, raising=False)
    r2_media._token_store.cache_clear()
    yield
    r2_media._token_store.cache_clear()
    done.set()
    server.close()


def test_the_route_client_has_timeouts_and_one_retry() -> None:
    r2_media._token_store.cache_clear()
    try:
        pool = r2_media._token_store()._redis.connection_pool
        assert pool.connection_kwargs["socket_connect_timeout"] == 2
        assert pool.connection_kwargs["socket_timeout"] == 2
        assert pool.make_connection().retry.get_retries() == 1
    finally:
        r2_media._token_store.cache_clear()


@pytest.mark.parametrize(
    ("method", "query", "headers"),
    [
        ("GET", "", {}),
        ("GET", "", {"Range": "bytes=0-3"}),
        ("HEAD", "", {}),
        ("GET", "?download=1", {}),
        ("GET", "?download=1", {"Range": "bytes=0-3"}),
        ("GET", "", {"Range": "bytes=0-1,5-9"}),
    ],
)
def test_the_token_is_resolved_once_and_off_the_event_loop(
    backend, monkeypatch, method: str, query: str, headers: dict[str, str]
) -> None:
    _client, inner = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    tokens = _SpyTokens(inner)
    monkeypatch.setattr(r2_media, "_token_store", lambda: tokens)

    async def scenario() -> None:
        response = await _send(r2_media.router, method, path + query, headers)
        assert response.status_code in (200, 206)
        assert len(tokens.threads) == 1
        assert tokens.threads[0] != threading.get_ident()

    asyncio.run(scenario())


@pytest.mark.parametrize("headers", [{}, {"Range": "bytes=0-3"}])
def test_a_slow_redis_does_not_stall_the_event_loop(backend, monkeypatch, headers) -> None:
    _client, inner = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    tokens = _SpyTokens(inner, delay=0.3)
    monkeypatch.setattr(r2_media, "_token_store", lambda: tokens)

    assert _send_while_ticking(tokens, r2_media.router, path).status_code == 200
    assert tokens.ticks_during_resolve >= 5


@pytest.mark.parametrize("headers", [{}, {"Range": "bytes=0-3"}])
@pytest.mark.parametrize("error_type", _ERRORS)
def test_a_redis_failure_is_a_503_that_logs_only_the_class(
    backend, monkeypatch, caplog, error_type, headers
) -> None:
    _client, inner = backend
    path = r2_media.issue_view_path(TENANT_A, KEY_A, "video")
    token = path.rsplit("/", 1)[-1]
    tokens = _SpyTokens(inner, error=error_type(f"secret {token} {KEY_A}"))
    monkeypatch.setattr(r2_media, "_token_store", lambda: tokens)

    _assert_unavailable(asyncio.run(_send(r2_media.router, "GET", path, headers)))
    _assert_only_the_class_was_logged(caplog, error_type, token, TENANT_A)


def test_a_redis_that_never_answers_is_a_503(silent_redis, monkeypatch) -> None:
    monkeypatch.setattr(r2_media, "_gate", lambda: ObjectGate(_Store({})))
    started = time.monotonic()

    _assert_unavailable(asyncio.run(_send(r2_media.router, "GET", "/r2media/any-token")))
    assert time.monotonic() - started < 3


@pytest.mark.parametrize(
    "factory",
    [
        r2_media._token_store,
        r2_media._gate,
        seasonal_media._token_store,
        seasonal_media._gate,
        piece_download._store,
    ],
    ids=["r2-tokens", "r2-gate", "seasonal-tokens", "seasonal-gate", "piece-tokens"],
)
def test_concurrent_first_requests_build_one_client(monkeypatch, factory) -> None:
    """The factories are first called from worker threads (`asyncio.to_thread`)."""
    builds: list[int] = []

    def slow_build(*_args: object) -> object:
        builds.append(1)
        time.sleep(0.05)
        return object()

    monkeypatch.setattr(composition, "public_media_redis", slow_build)
    monkeypatch.setattr(R2Settings, "from_env", slow_build)
    monkeypatch.setattr(s3, "R2ObjectStore", lambda _settings: object())
    start = threading.Barrier(8)
    built: list[object] = []

    def first_request() -> None:
        start.wait()
        built.append(factory())

    factory.cache_clear()
    try:
        threads = [threading.Thread(target=first_request) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        assert len(builds) == 1
        assert len(built) == 8 and len({id(client) for client in built}) == 1
    finally:
        factory.cache_clear()
