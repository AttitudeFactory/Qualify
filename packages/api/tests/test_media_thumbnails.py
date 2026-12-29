"""Grid thumbnails (ADR 28e amendment): keys, and the one-at-a-time render, offline."""

from __future__ import annotations

import asyncio
import io
import threading
from collections.abc import Iterator
from uuid import UUID

import pytest
from PIL import Image
from qualify_shared.objects.gate import ObjectGate, ObjectNotFound

from qualify_api.catalog import removed_media
from qualify_api.creative import media_thumbnails as mt
from qualify_api.creative import purged_media

TENANT = UUID("a0000000-0000-4000-8000-00000000000a")
OTHER = UUID("b0000000-0000-4000-8000-00000000000b")
ITEM = UUID("c0000000-0000-4000-8000-00000000000c")
GALLERY = f"gallery/{TENANT}/{ITEM}/photo.jpg"
PIECE = f"t/{TENANT}/generated/{ITEM}/r1/slide-1.png"


class _Store:
    def __init__(self) -> None:
        out = io.BytesIO()
        Image.new("RGB", (1000, 500), "green").save(out, format="JPEG")
        self.objects = {GALLERY: out.getvalue(), PIECE: out.getvalue()}
        self.puts: list[str] = []
        self.refuse_delete = False

    def put(self, key: str, fileobj: io.BytesIO, content_type: str) -> None:
        self.puts.append(key)
        self.objects[key] = fileobj.read()

    def open(self, key: str) -> io.BytesIO:
        if key not in self.objects:
            raise ObjectNotFound(key)
        return io.BytesIO(self.objects[key])

    def size(self, key: str) -> int:
        return len(self.open(key).getvalue())

    def delete_keys(self, keys: list[str]) -> None:
        if self.refuse_delete:
            raise RuntimeError("locked")
        for key in keys:
            self.objects.pop(key, None)


#: What the database says is gone (media and pieces).
_gone: set[UUID] = set()
#: Purged pieces the render asked to queue for deletion.
_queued: list[UUID] = []


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv(mt.SWITCH_ENV, raising=False)
    monkeypatch.setattr(removed_media, "lookup", lambda tenant, media: media not in _gone)
    monkeypatch.setattr(purged_media, "lookup", lambda tenant, draft: draft in _gone)
    monkeypatch.setattr(
        purged_media, "mark_objects_pending", lambda tenant, draft, at: _queued.append(draft)
    )
    _gone.clear()
    _queued.clear()
    for module in (removed_media, purged_media):
        module.clear_cache()
    mt.reset()
    yield
    mt.reset()
    for module in (removed_media, purged_media):
        module.clear_cache()


def _ensure(store: _Store, key: str = GALLERY) -> bool:
    return asyncio.run(mt.ensure(lambda: ObjectGate(store), TENANT, key))


@pytest.mark.parametrize("key", [GALLERY, PIECE])
def test_key_round_trip(key: str) -> None:
    small = mt.small_key(key)
    assert small.rsplit("/", 1)[0] == key.rsplit("/", 1)[0] and small.endswith("-thumb640.webp")
    assert mt.original_of(TENANT, small) == key
    assert mt.eligible(TENANT, key) and not mt.eligible(TENANT, small)
    assert not mt.eligible(OTHER, key) and mt.original_of(OTHER, small) == ""


@pytest.mark.parametrize(
    "key",
    [
        f"t/{TENANT}/uploads/{ITEM}/a.jpg",
        f"t/{TENANT}/brand/logo.png",
        f"seasonal/{TENANT}/{ITEM}/navidad/{ITEM}-1.webp",
        f"reel-windows/{TENANT}/{ITEM}/a.jpg",
        f"gallery/{TENANT}/loose.jpg",
        f"gallery/{TENANT}/{ITEM}/video.mp4",
        f"gallery/{TENANT}/{ITEM}/../{ITEM}/photo.jpg",
        "",
    ],
)
def test_other_roots_and_files_are_refused(key: str) -> None:
    assert not mt.eligible(TENANT, key)


@pytest.mark.parametrize("key", [GALLERY, PIECE])
def test_the_thumbnail_is_stored_beside_its_original_once(key: str) -> None:
    store = _Store()
    assert _ensure(store, key) and _ensure(store, key)
    assert store.puts == [mt.small_key(key)]


def test_ten_requests_at_once_render_once(monkeypatch: pytest.MonkeyPatch) -> None:
    renders: list[int] = []
    release = threading.Event()

    def render(data: bytes) -> bytes:
        renders.append(1)
        release.wait(5)
        return b"small"

    monkeypatch.setattr(mt, "render_thumbnail", render)
    store = _Store()

    async def run() -> list[bool]:
        calls = [mt.ensure(lambda: ObjectGate(store), TENANT, GALLERY) for _ in range(10)]
        asyncio.get_running_loop().call_later(0.2, release.set)
        return await asyncio.gather(*calls)

    assert asyncio.run(run()) == [True] * 10
    assert len(renders) == 1 and store.puts == [mt.small_key(GALLERY)]


def test_a_slow_render_is_not_waited_for_and_still_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()
    monkeypatch.setattr(mt, "WAIT_SECONDS", 0.05)
    monkeypatch.setattr(mt, "render_thumbnail", lambda data: (release.wait(5), b"small")[1])
    store = _Store()
    assert not _ensure(store)
    job = mt._jobs[(TENANT, GALLERY)]
    release.set()
    assert job.result(timeout=5) and _ensure(store)


def test_a_full_queue_refuses_without_remembering(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mt, "MAX_QUEUED", 0)
    store = _Store()
    assert not _ensure(store)
    monkeypatch.setattr(mt, "MAX_QUEUED", 64)
    assert _ensure(store)


def test_a_failed_key_is_left_alone_for_a_while(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def broken(data: bytes) -> bytes:
        calls.append(1)
        raise ValueError("not a picture")

    monkeypatch.setattr(mt, "render_thumbnail", broken)
    store = _Store()
    assert not _ensure(store) and not _ensure(store)
    assert len(calls) == 1 and store.puts == []


def test_switched_off_renders_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(mt.SWITCH_ENV, "0")
    store = _Store()
    assert not _ensure(store) and store.puts == []


def _blocked(monkeypatch: pytest.MonkeyPatch) -> tuple[threading.Event, threading.Event]:
    """(the render has started, let it finish)."""
    started, release = threading.Event(), threading.Event()

    def render(data: bytes) -> bytes:
        started.set()
        release.wait(5)
        return b"small"

    monkeypatch.setattr(mt, "render_thumbnail", render)
    return started, release


@pytest.mark.parametrize("key", [GALLERY, PIECE])
@pytest.mark.parametrize("refused", [False, True])
def test_removed_or_purged_while_rendering_is_not_kept(
    monkeypatch: pytest.MonkeyPatch, key: str, refused: bool
) -> None:
    started, release = _blocked(monkeypatch)
    store = _Store()
    store.refuse_delete = refused
    # both answers are cached as «there» before the removal
    assert not removed_media.is_removed_object(TENANT, key)
    assert not purged_media.is_purged_object(TENANT, key)

    async def run() -> bool:
        task = asyncio.create_task(mt.ensure(lambda: ObjectGate(store), TENANT, key))
        await asyncio.to_thread(started.wait, 5)
        _gone.add(ITEM)
        release.set()
        return await task

    assert asyncio.run(run()) is False
    assert (mt.small_key(key) in store.objects) is refused  # a refused delete is not fatal
    assert key in store.objects
    assert _queued == ([ITEM] if refused and key == PIECE else [])


def test_a_second_lifespan_renders_again() -> None:
    mt.shutdown()
    store = _Store()
    assert not _ensure(store)
    mt.start()
    assert _ensure(store)


@pytest.mark.parametrize("key", [GALLERY, PIECE])
def test_a_picture_already_gone_is_neither_rendered_nor_stored(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    started, release = _blocked(monkeypatch)
    release.set()
    _gone.add(ITEM)
    store = _Store()
    assert not _ensure(store, key)
    assert not started.is_set() and store.puts == []


def test_a_lookup_that_fails_stores_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(tenant: UUID, media: UUID) -> bool:
        raise RuntimeError("database down")

    monkeypatch.setattr(removed_media, "lookup", broken)
    store = _Store()
    assert not _ensure(store) and store.puts == []


def test_a_cancelled_request_leaves_the_render_running(monkeypatch: pytest.MonkeyPatch) -> None:
    started, release = _blocked(monkeypatch)
    store = _Store()

    async def run() -> None:
        task = asyncio.create_task(mt.ensure(lambda: ObjectGate(store), TENANT, GALLERY))
        await asyncio.to_thread(started.wait, 5)
        job = mt._jobs[(TENANT, GALLERY)]
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        assert await asyncio.to_thread(job.result, 5)

    asyncio.run(run())
    assert store.puts == [mt.small_key(GALLERY)]


def test_shutdown_drops_the_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    started, release = _blocked(monkeypatch)
    store = _Store()

    async def run() -> tuple[bool, bool, bool]:
        running = asyncio.create_task(mt.ensure(lambda: ObjectGate(store), TENANT, GALLERY))
        await asyncio.to_thread(started.wait, 5)
        queued = asyncio.create_task(mt.ensure(lambda: ObjectGate(store), TENANT, PIECE))
        while (TENANT, PIECE) not in mt._jobs:
            await asyncio.sleep(0.01)
        mt.shutdown()
        assert list(mt._jobs) == [(TENANT, GALLERY)]
        late = await mt.ensure(lambda: ObjectGate(store), TENANT, PIECE)
        release.set()
        return await running, await queued, late

    assert asyncio.run(run()) == (True, False, False)
    assert store.puts == [mt.small_key(GALLERY)] and mt._jobs == {}
    mt.reset()
    assert _ensure(store, PIECE)
