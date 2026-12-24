"""m-24976895 — previews of seasonal media: tokens only for THIS business's exact
seasonal keys, in their own namespace, served only through `open_seasonal_media`."""

from __future__ import annotations

import asyncio
import contextlib
import socket
import threading
import time
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import redis
from fastapi import FastAPI
from qualify_api.publishing import composition
from qualify_api.publishing.media_token import MediaTokenStore
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.keys import TenantPrefixViolation
from qualify_shared.objects.memory import MemoryObjectStore

from . import seasonal_media
from .seasonal_media import (
    issue_seasonal_view_path,
    require_seasonal_key,
    seasonal_token_store,
    serve,
)

TENANT = UUID("a0000000-0000-4000-8000-000000976895")
BRAND = UUID("c0000000-0000-4000-8000-000000976895")
OTHER = UUID("a1000000-0000-4000-8000-000000976895")
MEDIA = "1b2c3d4e-0000-4000-8000-000000000001"
#: The gate's validation reads no store: an in-memory one stands in for R2.
GATE = ObjectGate(MemoryObjectStore(locked=False))


def _key(tenant: UUID = TENANT, brand: UUID = BRAND, ext: str = "webp", attempt: str = "1") -> str:
    """The gate's shape since 927d9726: `{media_id}-{attempt}.{ext}` (attempt 1–3)."""
    return f"seasonal/{tenant}/{brand}/navidad-2026/{MEDIA}-{attempt}.{ext}"


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def set(self, name: str, value: str, *, ex: int | None = None) -> bool:
        self.data[name] = value
        return True

    def get(self, name: str) -> str | None:
        return self.data.get(name)


def test_only_this_business_exact_keys_get_a_token() -> None:
    redis = FakeRedis()
    store = seasonal_token_store(redis)
    good = issue_seasonal_view_path(TENANT, BRAND, _key(), store=store, gate=GATE)
    assert good.startswith("/r2seasonal/")
    assert require_seasonal_key(TENANT, BRAND, _key(ext="mp4"), gate=GATE) == "video/mp4"
    assert require_seasonal_key(TENANT, BRAND, _key(), gate=GATE) == "image/webp"
    assert require_seasonal_key(TENANT, BRAND, _key(attempt="3"), gate=GATE) == "image/webp"
    # m-25016851: «Pedir otro» has no cap of three — a later attempt still gets a preview
    assert require_seasonal_key(TENANT, BRAND, _key(attempt="12"), gate=GATE) == "image/webp"
    refused = (
        _key(tenant=OTHER),  # another tenant
        _key(brand=uuid4()),  # another business of the same tenant
        f"t/{TENANT}/pieces/{MEDIA}.webp",  # a piece, not seasonal
        f"gallery/{TENANT}/{MEDIA}/a.webp",
        _key(ext="png"),  # not webp|mp4
        f"seasonal/{TENANT}/{BRAND}/navidad-2026/../x/{MEDIA}-1.webp",
        f"seasonal/{TENANT}/{BRAND}//navidad-2026/{MEDIA}-1.webp",
        f"seasonal/{TENANT}/{BRAND}/navidad-2026/sub/{MEDIA}-1.webp",
        f"seasonal/{TENANT}/{BRAND}/navidad-2026/not-a-uuid.webp",
        f"seasonal/{TENANT}/{BRAND}/{MEDIA}-1.webp",  # no season folder
        _key(attempt="100"),  # past the technical ceiling (99)
        _key(attempt="0"),
        f"seasonal/{TENANT}/{BRAND}/navidad-2026/{MEDIA}.webp",  # no attempt
        "",
    )
    for key in refused:
        assert issue_seasonal_view_path(TENANT, BRAND, key, store=store, gate=GATE) == "", key
        if key:
            with pytest.raises(TenantPrefixViolation):
                require_seasonal_key(TENANT, BRAND, key, gate=GATE)
    assert len(redis.data) == 1 and all(k.startswith("seasonal:") for k in redis.data)


def test_the_two_token_namespaces_never_resolve_each_other() -> None:
    redis = FakeRedis()
    seasonal = seasonal_token_store(redis)
    generic = MediaTokenStore(redis)
    path = issue_seasonal_view_path(TENANT, BRAND, _key(), store=seasonal, gate=GATE)
    token = path.rsplit("/", 1)[-1]
    assert seasonal.resolve(token) is not None
    assert generic.resolve(token) is None  # /r2media cannot serve it
    other = generic.issue(tenant_id=TENANT, object_key=_key(), content_type="image/webp")
    assert seasonal.resolve(other) is None  # /r2seasonal cannot serve a generic token


def _request(method: str = "GET", range_header: str = "") -> Any:
    headers = {"range": range_header} if range_header else {}
    return SimpleNamespace(method=method, headers=headers)


def test_the_route_serves_through_the_gate_only() -> None:
    redis, objects = FakeRedis(), MemoryObjectStore(locked=False)
    store, gate = seasonal_token_store(redis), ObjectGate(objects)
    objects.objects[_key(ext="mp4")] = b"0123456789"
    token = issue_seasonal_view_path(TENANT, BRAND, _key(ext="mp4"), store=store, gate=GATE).rsplit(
        "/"
    )[-1]

    whole = asyncio.run(serve(token, _request(), store, gate))
    assert whole.status_code == 200 and whole.body == b"0123456789"
    assert whole.media_type == "video/mp4" and "private" in whole.headers["cache-control"]
    part = asyncio.run(serve(token, _request(range_header="bytes=2-4"), store, gate))
    assert part.status_code == 206 and part.body == b"234"
    assert part.headers["content-range"] == "bytes 2-4/10"
    head = asyncio.run(serve(token, _request("HEAD"), store, gate))
    assert head.status_code == 200 and head.headers["content-length"] == "10"
    assert asyncio.run(serve("no-such-token", _request(), store, gate)).status_code == 404

    # a token whose key the gate refuses (minted around the issuer) is the same 404
    bad = store.issue(
        tenant_id=TENANT, object_key=f"t/{TENANT}/x/{MEDIA}.mp4", content_type="video/mp4"
    )
    assert asyncio.run(serve(bad, _request(), store, gate)).status_code == 404
    other_tenant = store.issue(tenant_id=OTHER, object_key=_key(ext="mp4"), content_type="x")
    assert asyncio.run(serve(other_tenant, _request(), store, gate)).status_code == 404


def test_a_refresh_reuses_the_token_of_a_key() -> None:
    store = seasonal_token_store(FakeRedis())
    first = issue_seasonal_view_path(TENANT, BRAND, _key(attempt="2"), store=store, gate=GATE)
    again = issue_seasonal_view_path(TENANT, BRAND, _key(attempt="2"), store=store, gate=GATE)
    assert first and first == again  # the browser keeps its cached preview
    other = issue_seasonal_view_path(TENANT, BRAND, _key(attempt="3"), store=store, gate=GATE)
    assert other != first


def test_the_token_cache_is_pruned_on_insert(monkeypatch: pytest.MonkeyPatch) -> None:
    from . import seasonal_media

    store = seasonal_token_store(FakeRedis())
    clock = [1000.0]
    monkeypatch.setattr(seasonal_media.time, "monotonic", lambda: clock[0])
    seasonal_media._issued.clear()
    issue_seasonal_view_path(TENANT, BRAND, _key(attempt="1"), store=store, gate=GATE)
    assert len(seasonal_media._issued) == 1
    clock[0] += seasonal_media.VIEW_TTL_SECONDS  # the first token is past its margin
    issue_seasonal_view_path(TENANT, BRAND, _key(attempt="2"), store=store, gate=GATE)
    assert len(seasonal_media._issued) == 1  # the stale entry went on that insert


def test_a_cached_path_is_reused_only_for_the_store_that_minted_it() -> None:
    """A garbage-collected store's `id()` can be reused by a new one: its cached path must
    not be served for a token the new store never issued (CI flake on PR #604)."""
    import time

    from . import seasonal_media

    store = seasonal_token_store(FakeRedis())
    seasonal_media._issued[(TENANT, BRAND, _key(), id(store))] = (
        "/r2seasonal/stale",
        time.monotonic() + 3600,
        object(),  # another store that happened to have the same id
    )
    path = issue_seasonal_view_path(TENANT, BRAND, _key(), store=store, gate=GATE)
    assert path != "/r2seasonal/stale"
    assert store.resolve(path.rsplit("/", 1)[-1]) is not None
    assert issue_seasonal_view_path(TENANT, BRAND, _key(), store=store, gate=GATE) == path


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
    seasonal_media._token_store.cache_clear()
    yield
    seasonal_media._token_store.cache_clear()
    done.set()
    server.close()


def test_the_route_client_has_timeouts_and_one_retry() -> None:
    seasonal_media._token_store.cache_clear()
    try:
        pool = seasonal_media._token_store()._redis._redis.connection_pool
        assert pool.connection_kwargs["socket_connect_timeout"] == 2
        assert pool.connection_kwargs["socket_timeout"] == 2
        assert pool.make_connection().retry.get_retries() == 1
    finally:
        seasonal_media._token_store.cache_clear()


def _seasonal_harness(monkeypatch, **spy: Any) -> tuple[_SpyTokens, str]:
    objects = MemoryObjectStore(locked=False)
    objects.objects[_key(ext="mp4")] = b"0123456789"
    inner, gate = seasonal_token_store(FakeRedis()), ObjectGate(objects)
    path = issue_seasonal_view_path(TENANT, BRAND, _key(ext="mp4"), store=inner, gate=gate)
    tokens = _SpyTokens(inner, **spy)
    monkeypatch.setattr(seasonal_media, "_token_store", lambda: tokens)
    monkeypatch.setattr(seasonal_media, "_gate", lambda: gate)
    return tokens, path


@pytest.mark.parametrize(
    ("method", "query", "headers"),
    [
        ("GET", "", {}),
        ("GET", "", {"Range": "bytes=0-3"}),
        ("HEAD", "", {}),
        ("GET", "?download=1", {}),
        ("GET", "", {"Range": "bytes=0-1,5-9"}),
    ],
)
def test_the_token_is_resolved_once_and_off_the_event_loop(
    monkeypatch, method: str, query: str, headers: dict[str, str]
) -> None:
    tokens, path = _seasonal_harness(monkeypatch)

    async def scenario() -> None:
        response = await _send(seasonal_media.router, method, path + query, headers)
        assert response.status_code in (200, 206)
        assert len(tokens.threads) == 1
        assert tokens.threads[0] != threading.get_ident()

    asyncio.run(scenario())


def test_a_slow_redis_does_not_stall_the_event_loop(monkeypatch) -> None:
    tokens, path = _seasonal_harness(monkeypatch, delay=0.3)

    assert _send_while_ticking(tokens, seasonal_media.router, path).status_code == 200
    assert tokens.ticks_during_resolve >= 5


@pytest.mark.parametrize("error_type", _ERRORS)
def test_a_redis_failure_is_a_503_that_logs_only_the_class(monkeypatch, caplog, error_type) -> None:
    tokens, path = _seasonal_harness(monkeypatch)
    token = path.rsplit("/", 1)[-1]
    tokens.error = error_type(f"secret {token} {_key()}")

    _assert_unavailable(asyncio.run(_send(seasonal_media.router, "GET", path)))
    _assert_only_the_class_was_logged(caplog, error_type, token, TENANT)


def test_a_redis_that_never_answers_is_a_503(silent_redis, monkeypatch) -> None:
    monkeypatch.setattr(seasonal_media, "_gate", lambda: GATE)
    started = time.monotonic()

    _assert_unavailable(asyncio.run(_send(seasonal_media.router, "GET", "/r2seasonal/any")))
    assert time.monotonic() - started < 3
