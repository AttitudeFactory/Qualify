"""m-25384399: a bad network between the browser and the app, for the reconnect tests.

`NetProxy` is a local TCP proxy standing where the internet and the two Caddys stand. It
makes reliable what a phone only meets now and then:

* `lag(s)` — what the open websockets send from now on, goodbye and close included,
  reaches the server this much later (the next connection is not slowed);
* `cut()` — the browser sees its socket die, the server is told nothing (wifi → data);
* `stall()` / `thaw()` — what the browser sends is held back: a tab gone mute.

The browser is its own Chromium, with the app's websocket address mapped to the proxy and
the back/forward cache on, as in a real browser (Playwright turns it off).
"""

from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

import pytest

from .conftest import _open_business, expect

# Reflex keeps the token under `reflex:<backend event url>:token`.
TOKEN_KEY_JS = "Object.keys(sessionStorage).find(key => /^reflex:.*:token$/.test(key))"
_TOKEN_JS = f"() => sessionStorage.getItem({TOKEN_KEY_JS})"
SIGNED_OUT = re.compile(r"/(login|brand/start)")


class _Link:
    def __init__(self, client: asyncio.StreamWriter) -> None:
        self.client = client
        self.websocket = self.lost = self.stalled = False
        self.lag = 0.0
        self.writers: list[asyncio.StreamWriter] = [client]


class NetProxy:
    def __init__(self, target_port: int) -> None:
        self.target_port = target_port
        self._links: list[_Link] = []
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._server = self._run(asyncio.start_server(self._serve, "127.0.0.1", 0))
        self.port: int = self._server.sockets[0].getsockname()[1]

    def _run(self, coroutine: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(timeout=10)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            upstream, to_server = await asyncio.open_connection("localhost", self.target_port)
        except OSError:
            writer.close()
            return
        link = _Link(writer)
        link.writers.append(to_server)
        self._links.append(link)
        await asyncio.gather(
            self._upwards(link, reader, to_server), self._downwards(link, upstream, writer)
        )

    async def _upwards(
        self, link: _Link, reader: asyncio.StreamReader, to_server: asyncio.StreamWriter
    ) -> None:
        try:
            while True:
                try:
                    data = await reader.read(65536)
                except OSError:
                    data = b""
                while link.stalled:
                    await asyncio.sleep(0.02)
                if link.lost:
                    return  # the server never hears of it again
                if link.lag:
                    await asyncio.sleep(link.lag)
                if not data:
                    break
                link.websocket = link.websocket or b"Upgrade: websocket" in data
                to_server.write(data)
                await to_server.drain()
        except OSError:
            pass
        if not link.lost:
            to_server.close()

    async def _downwards(
        self, link: _Link, upstream: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            while data := await upstream.read(65536):
                if not link.lost:
                    writer.write(data)
                    await writer.drain()
        except OSError:
            pass
        if not link.lost:
            writer.close()

    def _on_websockets(self, action: Any) -> None:
        async def apply() -> None:
            for link in self._links:
                if link.websocket and not link.lost:
                    action(link)

        self._run(apply())

    def lag(self, seconds: float) -> None:
        self._on_websockets(lambda link: setattr(link, "lag", seconds))

    def cut(self) -> None:
        def lose(link: _Link) -> None:
            link.lost = True
            link.client.transport.abort()

        self._on_websockets(lose)

    def stall(self) -> None:
        self._on_websockets(lambda link: setattr(link, "stalled", True))

    def thaw(self) -> None:
        self._on_websockets(lambda link: setattr(link, "stalled", False))

    def close(self) -> None:
        async def shut() -> None:
            self._server.close()
            for link in self._links:
                link.stalled = False
                for writer in link.writers:
                    writer.close()
            others = asyncio.all_tasks() - {asyncio.current_task()}
            for task in others:
                task.cancel()
            await asyncio.gather(*others, return_exceptions=True)

        self._run(shut())
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
        self._loop.close()


class Tab:
    """A page and the Socket.IO connections the server has accepted on it."""

    def __init__(self, page: Any, app_server: str) -> None:
        self.page, self.app = page, app_server
        self.accepted = 0
        page.on("websocket", self._watch)
        page.set_default_timeout(30_000)

    def _watch(self, websocket: Any) -> None:
        def received(payload: str | bytes) -> None:
            if str(payload).startswith("40"):  # Socket.IO CONNECT acknowledged
                self.accepted += 1

        websocket.on("framereceived", received)

    def token(self) -> str:
        return self.page.evaluate(_TOKEN_JS)

    def open(self, route: str) -> None:
        self.page.goto(f"{self.app}{route}")

    def wait_connected(self, more_than: int) -> None:
        """A new connection was accepted, and its page load had time to redirect."""
        for _ in range(300):
            if self.accepted > more_than:
                break
            self.page.wait_for_timeout(100)
        assert self.accepted > more_than, "the page never connected again"
        self.page.wait_for_timeout(1_500)

    def expect_in(self, route: str) -> None:
        expect(self.page).to_have_url(
            # the production export adds a trailing slash, `reflex run` does not
            re.compile(re.escape(self.app + route) + r"/?(\?.*)?$"),
            timeout=30_000,
        )
        cell = self.page.locator('.q-bottom-cell[data-active="true"]')
        expect(cell).to_have_count(1, timeout=30_000)

    def expect_out(self) -> None:
        expect(self.page).to_have_url(SIGNED_OUT, timeout=30_000)

    def walk_to(self, route: str) -> None:
        """A click in the app's own bar: a round trip to the server over this connection."""
        self.page.locator(f'nav[aria-label="Accesos rápidos"] a[href="{route}"]').click()
        self.expect_in(route)
        self.page.wait_for_timeout(500)
        self.expect_in(route)


def _websocket_port(context: Any, app_server: str) -> int:
    page = context.new_page()
    with page.expect_event("websocket", timeout=60_000) as opened:
        page.goto(f"{app_server}/login")
    port = urlsplit(opened.value.url).port
    page.close()
    assert port, "no websocket port in the app's own address"
    return port


@pytest.fixture()
def bad_network(app_server: str, context, browser_type, browser_type_launch_args) -> Iterator:  # noqa: ANN001
    """(proxy, signed-in `Tab`, open another tab of the same browser)."""
    port = _websocket_port(context, app_server)
    proxy = NetProxy(port)
    args = dict(browser_type_launch_args)
    args["args"] = [
        *args.get("args", []),
        f"--host-resolver-rules=MAP localhost:{port} 127.0.0.1:{proxy.port}",
    ]
    args["ignore_default_args"] = ["--disable-back-forward-cache"]
    browser = browser_type.launch(**args)
    phone = browser.new_context(viewport={"width": 375, "height": 812}, is_mobile=True)
    try:
        first = _open_business(app_server, phone, scopes=None)

        def another(token: str | None = None) -> Tab:
            """A new tab; with `token`, a duplicate (it copies sessionStorage)."""
            page = phone.new_page()
            if token:
                key = first.evaluate(f"() => {TOKEN_KEY_JS}")
                page.add_init_script(
                    "if (!sessionStorage.getItem('copied')) {"
                    " sessionStorage.setItem('copied', '1');"
                    f" sessionStorage.setItem('{key}', '{token}'); }}"
                )
            return Tab(page, app_server)

        yield proxy, Tab(first, app_server), another
    finally:
        browser.close()
        proxy.close()
