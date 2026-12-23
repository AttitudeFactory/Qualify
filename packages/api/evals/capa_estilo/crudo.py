"""The raw answers of a paid run, kept whole and played again for free.

`kept` writes each request and its answer in `<out>/crudo.jsonl` (bodies only: never a header, so
never the key). `replayed` gives a client that sends nothing: a request that is the same, word for
word, gets the answer that was paid for; any other raises, and is counted in `missing`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import anthropic
import httpx2

RAW = "crudo.jsonl"
#: the header of an answer that was already paid for
AGAIN = "x-already-paid"


def _same(body: bytes | str) -> str:
    return json.dumps(json.loads(body), sort_keys=True, ensure_ascii=False)


def kept(client: Any, path: Path) -> Any:
    """The same client; from now on every answer it gets is also written in `path`."""

    def keep(response: httpx2.Response) -> None:
        if AGAIN in response.headers:  # it is there already
            return
        response.read()
        asked = json.loads(response.request.content)
        row = {"estado": response.status_code, "pedido": asked, "respuesta": response.text}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    if isinstance(client, anthropic.Anthropic):  # a test's client has no answers to keep
        path.parent.mkdir(parents=True, exist_ok=True)
        hooks = client._client.event_hooks
        client._client.event_hooks = {**hooks, "response": [*hooks["response"], keep]}
    return client


class Replay(httpx2.BaseTransport):
    def __init__(self, path: Path) -> None:
        rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
        self._answers = {
            _same(json.dumps(r["pedido"])): r["respuesta"] for r in rows if r["estado"] == 200
        }
        self.missing = 0

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        answer = self._answers.get(_same(request.read()))
        if answer is None:
            self.missing += 1
            raise httpx2.ConnectError("nobody paid for this request", request=request)
        return httpx2.Response(200, content=answer, headers={"content-type": "application/json"})


def replayed(path: Path) -> tuple[Any, Replay]:
    answers = Replay(path)
    http = httpx2.Client(transport=answers)
    return anthropic.Anthropic(api_key="replay", max_retries=0, http_client=http), answers


class Resumed(Replay):
    """What was paid for is answered from the file, with no tokens to pay; the rest is sent."""

    def __init__(self, path: Path, sends: httpx2.BaseTransport) -> None:
        super().__init__(path)
        self._sends = sends

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        answer = self._answers.get(_same(request.read()))
        if answer is None:
            return self._sends.handle_request(request)
        said = json.loads(answer)
        said["usage"] = {k: 0 for k, n in said["usage"].items() if type(n) is int}
        return httpx2.Response(200, json=said, headers={AGAIN: "1"})


def resumed(client: Any, path: Path) -> Any:
    """The same client; what `path` has already is not paid for twice."""
    if isinstance(client, anthropic.Anthropic) and path.is_file():
        client._client._transport = Resumed(path, client._client._transport)
    return client


__all__ = ["AGAIN", "RAW", "Replay", "Resumed", "kept", "replayed", "resumed"]
