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

from qualify_api.creative import media_thumbnails as mt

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

    def put(self, key: str, fileobj: io.BytesIO, content_type: str) -> None:
        self.puts.append(key)
        self.objects[key] = fileobj.read()

    def open(self, key: str) -> io.BytesIO:
        if key not in self.objects:
            raise ObjectNotFound(key)
        return io.BytesIO(self.objects[key])

    def size(self, key: str) -> int:
        return len(self.open(key).getvalue())


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv(mt.SWITCH_ENV, raising=False)
    mt.reset()
    yield
    mt.reset()


def _ensure(store: _Store, key: str = GALLERY) -> bool:
    return asyncio.run(mt.ensure(lambda: ObjectGate(store), TENANT, key))


@pytest.mark.parametrize("key", [GALLERY, PIECE])
def test_key_round_trip(key: str) -> None:
    small = mt.small_key(key)
    assert small.rsplit("/", 1)[0] == key.rsplit("/", 1)[0] and small.endswith("-thumb480.webp")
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
