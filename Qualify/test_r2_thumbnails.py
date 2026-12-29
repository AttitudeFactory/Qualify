"""Grid thumbnails on `/r2media` (ADR 28e amendment): the stable link, the render on the
first request, what a browser may keep, and what answers 404. Offline."""

from __future__ import annotations

import io
import threading
from collections.abc import Iterator
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from qualify_api.catalog import removed_media
from qualify_api.config import _DEV_STATE_SECRET
from qualify_api.creative import media_thumbnails, purged_media
from qualify_api.http import public_media_routes
from qualify_api.publishing.media_token import MediaTokenStore
from qualify_shared.objects.gate import ObjectGate

from . import r2_media
from .test_r2_media import TENANT_A, TENANT_B, _Redis, _Store

ITEM = UUID("d0000000-0000-4000-8000-00000000000d")
PHOTO = f"gallery/{TENANT_A}/{ITEM}/photo.jpg"
PIECE = f"t/{TENANT_A}/generated/{ITEM}/r1/slide.png"
SMALL = f"gallery/{TENANT_A}/{ITEM}/photo-jpg-thumb640.webp"
SECRET = "s" * 40
DAY = 24 * 60 * 60
START = 20_000 * DAY + 8 * 60 * 60  # a window starts here: 08:00 UTC


class _ExpiringRedis(_Redis):
    def __init__(self) -> None:
        super().__init__()
        self.ttls: list[int | None] = []

    def set(self, name: str, value: str, *, ex: int | None = None) -> bool:
        self.ttls.append(ex)
        return super().set(name, value, ex=ex)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    out = io.BytesIO()
    Image.new("RGB", (1200, 960), "blue").save(out, format="JPEG")
    redis = _ExpiringRedis()
    tokens = MediaTokenStore(redis, ttl_seconds=r2_media.VIEW_TTL_SECONDS)
    store = _Store({PHOTO: out.getvalue(), PIECE: out.getvalue()})
    gate = ObjectGate(store)
    clock = SimpleNamespace(now=float(START + 100))
    live = {ITEM}
    monkeypatch.setenv("QUALIFY_OAUTH_STATE_SECRET", SECRET)
    monkeypatch.delenv(media_thumbnails.SWITCH_ENV, raising=False)
    monkeypatch.setattr(r2_media, "_token_store", lambda: tokens)
    monkeypatch.setattr(r2_media, "_gate", lambda: gate)
    monkeypatch.setattr(r2_media, "_issued", {})
    monkeypatch.setattr(r2_media, "_now", lambda: clock.now)
    monkeypatch.setattr(removed_media, "lookup", lambda tenant, media: media in live)
    monkeypatch.setattr(purged_media, "lookup", lambda tenant, draft: draft not in live)
    for module in (removed_media, purged_media):
        module.clear_cache()
    media_thumbnails.reset()
    app = FastAPI()
    app.include_router(r2_media.router)
    app.include_router(public_media_routes.router)
    app.dependency_overrides[public_media_routes.get_media_token_store] = lambda: tokens
    app.dependency_overrides[public_media_routes.get_public_media_gate] = lambda: gate
    yield SimpleNamespace(
        client=TestClient(app), store=store, redis=redis, tokens=tokens, clock=clock, live=live
    )
    media_thumbnails.reset()
    for module in (removed_media, purged_media):
        module.clear_cache()


def _thumb(tenant: UUID = TENANT_A, key: str = PHOTO) -> str:
    path = r2_media.issue_thumb_path(tenant, key)
    assert path is not None
    return path


# --- the link ----------------------------------------------------------------------------


def test_issuing_calls_no_store_and_renders_nothing(world: SimpleNamespace) -> None:
    assert _thumb().startswith("/r2media/")
    assert SMALL not in world.store.objects and world.store.full_reads == []


def test_the_link_is_the_same_for_a_window_and_new_at_8_utc(world: SimpleNamespace) -> None:
    first = _thumb()
    r2_media._issued.clear()  # a restart
    world.clock.now = START + DAY - 1
    assert _thumb() == first
    world.clock.now = START + DAY
    assert _thumb() != first


def test_the_link_differs_by_tenant_and_by_key(world: SimpleNamespace) -> None:
    other = f"gallery/{TENANT_B}/{ITEM}/photo.jpg"
    assert len({_thumb(), _thumb(TENANT_B, other), _thumb(key=PIECE)}) == 3


def test_the_token_lives_one_hour_past_the_window_25_h_at_most(world: SimpleNamespace) -> None:
    for offset in (0, DAY - 1):
        world.clock.now = START + offset
        r2_media._issued.clear()
        _thumb()
    assert world.redis.ttls == [25 * 3600, 3601]


def test_a_reissue_writes_the_same_token_after_redis_lost_it(world: SimpleNamespace) -> None:
    path = _thumb()
    world.redis.data.clear()
    r2_media._issued.clear()
    assert _thumb() == path and world.client.get(path).status_code == 200


@pytest.mark.parametrize("secret", [None, "", "s" * 31, _DEV_STATE_SECRET])
def test_without_a_usable_secret_the_link_is_random_and_lives_an_hour(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, secret: str | None
) -> None:
    if secret is None:
        monkeypatch.delenv("QUALIFY_OAUTH_STATE_SECRET")
    else:
        monkeypatch.setenv("QUALIFY_OAUTH_STATE_SECRET", secret)
    first = _thumb()
    r2_media._issued.clear()
    assert _thumb() != first
    assert world.redis.ttls == [r2_media.VIEW_TTL_SECONDS] * 2


def test_no_link_for_what_is_not_eligible_or_when_switched_off(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert r2_media.issue_thumb_path(TENANT_B, PHOTO) is None
    assert r2_media.issue_thumb_path(TENANT_A, f"t/{TENANT_A}/uploads/a.jpg") is None
    monkeypatch.setenv(media_thumbnails.SWITCH_ENV, "0")
    assert r2_media.issue_thumb_path(TENANT_A, PHOTO) is None
    assert world.redis.data == {}


# --- serving -------------------------------------------------------------------------------


@pytest.mark.parametrize("offset", [100, DAY // 2, DAY - 60])
def test_the_first_request_renders_and_every_method_is_kept_to_the_window_end(
    world: SimpleNamespace, offset: int
) -> None:
    world.clock.now = START + offset
    path = _thumb()
    whole = world.client.get(path)
    assert whole.status_code == 200 and whole.headers["content-type"] == "image/webp"
    assert Image.open(io.BytesIO(whole.content)).size == (800, 640)
    expected = f"private, max-age={DAY - offset}"
    for response in (
        whole,
        world.client.head(path),
        world.client.get(path, headers={"Range": "bytes=0-3"}),
    ):
        assert response.headers["cache-control"] == expected


def test_after_the_window_the_old_link_is_not_kept(world: SimpleNamespace) -> None:
    path = _thumb()
    world.clock.now = START + DAY + 600
    assert world.client.get(path).headers["cache-control"] == "private, max-age=0"


def test_an_original_is_kept_until_its_token_ends_and_errors_never(
    world: SimpleNamespace,
) -> None:
    path = r2_media.issue_view_path(TENANT_A, PHOTO, "image")
    world.clock.now += 600
    for response in (
        world.client.get(path),
        world.client.head(path),
        world.client.get(path, headers={"Range": "bytes=0-3"}),
    ):
        assert response.headers["cache-control"] == "private, max-age=3000"
    for response in (
        world.client.get(path + "?download=1"),
        world.client.get(path, headers={"Range": "bytes=999999-"}),
        world.client.get("/r2media/unknown"),
    ):
        assert response.headers["cache-control"] == "private, no-store"
    public = world.client.get(path.replace("/r2media/", "/public/media/"))
    assert public.headers["cache-control"] == "private, no-store"


def test_a_token_without_a_cache_end_is_not_kept(world: SimpleNamespace) -> None:
    token = world.tokens.issue(tenant_id=TENANT_A, object_key=PHOTO, content_type="image/jpeg")
    response = world.client.get(f"/r2media/{token}")
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("case", ["slow", "full", "failed"])
def test_no_thumbnail_in_time_redirects_to_the_original(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    release = threading.Event()

    def render(data: bytes) -> bytes:
        if case == "failed":
            raise ValueError("broken")
        release.wait(5)
        return b"small"

    monkeypatch.setattr(media_thumbnails, "render_thumbnail", render)
    monkeypatch.setattr(media_thumbnails, "WAIT_SECONDS", 0.05)
    if case == "full":
        monkeypatch.setattr(media_thumbnails, "MAX_QUEUED", 0)
    path = _thumb()
    try:
        response = world.client.get(path, follow_redirects=False)
        assert response.status_code == 307
        assert response.headers["cache-control"] == "private, no-store"
        original = world.client.get(response.headers["location"])
        assert original.content == world.store.objects[PHOTO]
        assert original.headers["content-type"] == "image/jpeg"
    finally:
        release.set()


@pytest.mark.parametrize("key", [PHOTO, PIECE])
def test_a_removed_or_purged_original_takes_its_thumbnail_along(
    world: SimpleNamespace, key: str
) -> None:
    path = _thumb(key=key)
    original = r2_media.issue_view_path(TENANT_A, key, "image")
    assert world.client.get(path).status_code == 200  # the bytes of both stay in the store
    world.live.clear()
    removed_media.clear_cache()
    purged_media.clear_cache()
    for link in (path, original):
        public = link.replace("/r2media/", "/public/media/")
        for url in (link, public):
            assert world.client.get(url, follow_redirects=False).status_code == 404
            assert world.client.head(url).status_code == 404
            assert world.client.get(url, headers={"Range": "bytes=0-3"}).status_code == 404


def test_a_removed_original_is_never_rendered(world: SimpleNamespace) -> None:
    path = _thumb()
    world.live.clear()
    assert world.client.get(path, follow_redirects=False).status_code == 404
    assert SMALL not in world.store.objects


def test_a_failed_lookup_refuses(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(tenant: UUID, media: UUID) -> bool:
        raise RuntimeError("database down")

    monkeypatch.setattr(removed_media, "lookup", broken)
    assert world.client.get(_thumb(), follow_redirects=False).status_code == 404
    assert SMALL not in world.store.objects


def test_redis_down_while_issuing_the_redirect_is_a_503(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _thumb()
    monkeypatch.setattr(media_thumbnails, "MAX_QUEUED", 0)

    def down(*args: object, **kwargs: object) -> bool:
        raise ConnectionError("redis down")

    monkeypatch.setattr(world.redis, "set", down)
    assert world.client.get(path, follow_redirects=False).status_code == 503
