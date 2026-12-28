"""m-25399878: the cut-previous-part experiment's harness, rehearsed with a fake provider and
synthetic videos. Offline: nothing leaves this machine."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

pytest.importorskip("av")

_PATH = Path(__file__).resolve().parents[1] / "evals" / "corte_extend" / "run_experiment.py"
_KEY = "clave-de-prueba"
_NIGHT = datetime(2026, 12, 28, 6, 0, tzinfo=UTC)  # 01:00 in Bogotá
_DAY = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)  # noon


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("corte_extend_run", _PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    path = list(sys.path)
    spec.loader.exec_module(module)
    sys.path[:] = path
    return module


exp = _load()


@pytest.fixture(scope="module")
def video(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    path = tmp_path_factory.mktemp("video") / "synthetic.mp4"
    exp.synthetic_video(path, 120, 214)
    return path.read_bytes()


@pytest.fixture
def no_analysis(monkeypatch: pytest.MonkeyPatch) -> None:
    """For the tests about sending: the analysis re-encodes every pair and they do not read it."""
    monkeypatch.setattr(exp, "analyze", lambda out: None)


class Provider:
    """ModelArk as far as the harness sees it. `on_post[n]` overrides the n-th POST."""

    def __init__(self) -> None:
        self.posts: list[dict[str, Any]] = []
        self.on_post: dict[int, Any] = {}
        self.local: str | None = None
        self.running = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {_KEY}"
        if request.method == "POST":
            body = json.loads(request.content)
            self.posts.append(body)
            override = self.on_post.get(len(self.posts))
            if override is not None:
                return override(request)
            for item in body["content"]:
                if item["type"] == "video_url":
                    url = item["video_url"]["url"].replace("https://fake.invalid", self.local)
                    for _ in range(2):  # ModelArk reads the input more than once
                        with urllib.request.urlopen(url, timeout=5) as response:
                            assert response.status == 200
            return httpx.Response(200, json={"id": f"cgt-{len(self.posts)}"})
        task_id = request.url.path.rsplit("/", 1)[-1]
        if task_id == "tasks":
            return httpx.Response(200, json={"items": []})
        if self.running:
            return httpx.Response(200, json={"id": task_id, "status": "running"})
        return httpx.Response(
            200,
            json={
                "id": task_id,
                "status": "succeeded",
                "content": {"video_url": "https://vendor.invalid/out.mp4?sig=abc"},
                "usage": {"completion_tokens": 48_000},
                "duration": 5,
                "resolution": "480p",
                "ratio": "9:16",
            },
        )


def _deps(provider: Provider, video: bytes, now: datetime = _NIGHT) -> Any:
    @contextlib.contextmanager
    def tunnel(port: int, route: str) -> Iterator[str]:
        provider.local = f"http://127.0.0.1:{port}"
        yield "https://fake.invalid"

    return exp.Deps(
        transport=lambda: httpx.MockTransport(provider.handle),
        tunnel=tunnel,
        download=lambda url, target: target.write_bytes(video),
        now=lambda: now,
        sleep=lambda seconds: None,
    )


def _key() -> Any:
    return exp.resolve_eval_key({exp.APP_KEY_ENV: _KEY})


def _spend(out: Path, provider: Provider, video: bytes, now: datetime = _NIGHT) -> int:
    return exp.spend(out, _key(), _deps(provider, video, now))


def _rows(out: Path) -> dict[str, Any]:
    return exp.read_ledger(out)["pasos"]


def test_full_rehearsal(
    tmp_path: Path,
    video: bytes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    provider = Provider()
    assert _spend(tmp_path, provider, video) == 0
    rows = _rows(tmp_path)
    assert [rows[i]["status"] for i in ("A1", "A2", "B1", "B2")] == ["ok"] * 4
    assert len(provider.posts) == 4
    extend = provider.posts[1]
    assert extend["omni_reference_task_type"] == "extend" and extend["ratio"] == "adaptive"
    assert extend["duration"] == 5 and extend["draft"] is True
    assert extend["generate_audio"] is True
    assert "omni_reference_task_type" not in provider.posts[0]
    assert rows["A2"]["request"]["reference_video_seconds"] == pytest.approx(3.0)
    assert Decimal(rows["A2"]["cost_usd"]) < Decimal(rows["A1"]["cost_usd"])  # with-video rate
    for name in ("A-union.mp4", "A-tira.png", "B-union.mp4", "B-tira.png"):
        assert (tmp_path / name).stat().st_size > 0
    measured = json.loads((tmp_path / "analisis.json").read_text(encoding="utf-8"))["A"]
    assert measured["cuadros_visibles"] == 72
    assert measured["contra_archivo_entero"] > measured["union"] >= 0
    # no key and no link anywhere
    printed = capsys.readouterr().out
    written = "".join(
        p.read_text(encoding="utf-8") for p in tmp_path.rglob("*") if p.suffix == ".json"
    )
    for text in (printed, written):
        assert _KEY not in text and "http" not in text
    # running again sends nothing (the analysis, checked above, is not made twice)
    monkeypatch.setattr(exp, "analyze", lambda out: None)
    assert _spend(tmp_path, provider, video) == 0
    assert len(provider.posts) == 4


def test_the_cap_stops_before_sending(tmp_path: Path, video: bytes) -> None:
    row = {"status": "ok", "reserved_usd": "1.80", "cost_usd": "1.80", "task_id": "x"}
    exp.write_json(tmp_path / exp.LEDGER, {"tope_usd": "2.30", "pasos": {"Z": row}})
    provider = Provider()
    assert _spend(tmp_path, provider, video) == 1
    assert provider.posts == []


def test_the_cap_stays_and_no_longer_holds_four_unsettled_reserves() -> None:
    # m-25419973: the `extend` quotes now count the minimum tokens (US$0.553395 each, as
    # billed), so four reserves add up to more than the cap, which was not raised: the
    # check before each send stops the run if the real costs do not leave room
    reserves = [exp.reserved(exp.quote_usd(step)) for step in exp.STEPS]
    assert exp.CAP_USD == Decimal("2.30") < sum(reserves, Decimal(0))
    assert sum(reserves[:3], Decimal(0)) <= exp.CAP_USD


@pytest.mark.usefixtures("no_analysis")
def test_nothing_is_sent_by_day(tmp_path: Path, video: bytes) -> None:
    provider = Provider()
    assert _spend(tmp_path, provider, video, _DAY) == 1
    assert provider.posts == [] and _rows(tmp_path) == {}


@pytest.mark.usefixtures("no_analysis")
def test_the_day_permission_lets_it_send_and_is_written_down(
    tmp_path: Path, video: bytes, capsys: pytest.CaptureFixture[str]
) -> None:
    provider = Provider()
    deps = _deps(provider, video, _DAY)
    assert exp.spend(tmp_path, _key(), deps) == 1
    assert provider.posts == []
    assert exp.spend(tmp_path, _key(), deps, allow_daytime=True) == 0
    assert len(provider.posts) == 4
    assert exp.read_ledger(tmp_path)["permisos_de_dia"] == [_DAY.isoformat()]
    assert "AVISO: --allow-daytime" in capsys.readouterr().out


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow", request=request)


def _killed(request: httpx.Request) -> httpx.Response:
    raise KeyboardInterrupt


def _unavailable(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, json={"error": {"code": "InternalError", "message": "no"}})


@pytest.mark.usefixtures("no_analysis")
@pytest.mark.parametrize("failure", [_timeout, _unavailable])
def test_an_unknown_outcome_is_never_sent_again(tmp_path: Path, video: bytes, failure: Any) -> None:
    provider = Provider()
    provider.on_post[1] = failure
    _spend(tmp_path, provider, video)
    rows = _rows(tmp_path)
    assert rows["A1"]["status"] == "en_duda" and "A2" not in rows
    assert exp.committed_usd({"pasos": {"A1": rows["A1"]}}) == Decimal(rows["A1"]["reserved_usd"])
    assert rows["B1"]["status"] == rows["B2"]["status"] == "ok"
    assert len(provider.posts) == 3  # A1 once, B1, B2
    _spend(tmp_path, provider, video)
    assert len(provider.posts) == 3


@pytest.mark.usefixtures("no_analysis")
def test_a_crash_while_sending_leaves_the_step_in_doubt(tmp_path: Path, video: bytes) -> None:
    provider = Provider()
    provider.on_post[1] = _killed
    with pytest.raises(KeyboardInterrupt):
        _spend(tmp_path, provider, video)
    assert _rows(tmp_path)["A1"]["status"] == "reservada"  # on disk before it left
    _spend(tmp_path, provider, video)
    rows = _rows(tmp_path)
    assert rows["A1"]["status"] == "en_duda" and "A2" not in rows
    assert len(provider.posts) == 3


@pytest.mark.usefixtures("no_analysis")
def test_a_saved_task_is_queried_not_created(tmp_path: Path, video: bytes) -> None:
    provider = Provider()
    provider.running = True
    limit = exp.POLL_LIMIT_S
    exp.POLL_LIMIT_S = -1
    try:
        assert _spend(tmp_path, provider, video) == 1
    finally:
        exp.POLL_LIMIT_S = limit
    assert _rows(tmp_path)["A1"]["status"] == "enviada" and len(provider.posts) == 1
    provider.running = False
    assert _spend(tmp_path, provider, video) == 0
    assert _rows(tmp_path)["A1"]["status"] == "ok" and len(provider.posts) == 4


def test_a_face_refusal_is_a_result(tmp_path: Path, video: bytes) -> None:
    code = "InputVideoSensitiveContentDetected.PrivacyInformation"
    provider = Provider()
    provider.on_post[2] = lambda request: httpx.Response(
        400,
        json={"error": {"code": code, "message": f"{_KEY} https://fake.invalid/x.mp4 face"}},
    )
    assert _spend(tmp_path, provider, video) == 0
    rows = _rows(tmp_path)
    assert rows["A2"]["status"] == "rechazada" and rows["A2"]["cost_usd"] == "0"
    assert rows["A2"]["error_code"] == code and rows["A2"]["refusal"] == "rostro"
    assert _KEY not in rows["A2"]["error"] and "http" not in rows["A2"]["error"]
    assert rows["B2"]["status"] == "ok"
    assert not (tmp_path / "A-union.mp4").exists()


def test_only_one_file_is_served(tmp_path: Path) -> None:
    served = tmp_path / "in.mp4"
    served.write_bytes(b"video-bytes")
    (tmp_path / "other.mp4").write_bytes(b"secret")

    def status(url: str, method: str = "GET") -> tuple[int, bytes]:
        try:
            request = urllib.request.Request(url, method=method)
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, b""

    with exp.serve_file(served) as (port, route, hits):
        base = f"http://127.0.0.1:{port}"
        assert status(base + route) == (200, b"video-bytes")
        assert status(base + route) == (200, b"video-bytes")
        assert status(base + route, "HEAD") == (200, b"")
        for path in ("/", "/in.mp4", "/other.mp4", "/../other.mp4", route + "x", route + "?a=1"):
            assert status(base + path)[0] == 404
        for method in ("POST", "PUT", "DELETE", "PROPFIND"):
            assert status(base + route, method)[0] == 404
        assert hits == ["GET", "GET", "HEAD"]


def test_dry_run_prints_no_link_and_needs_no_key(
    monkeypatch: pytest.MonkeyPatch, video: bytes, capsys: pytest.CaptureFixture[str]
) -> None:
    # the small synthetic draft: encoding the full-size one twice is most of this test
    monkeypatch.setattr(exp, "synthetic_video", lambda path: path.write_bytes(video))
    assert exp.main([]) == 0
    printed = capsys.readouterr().out
    assert "0.0-3.0 s" in printed and "http" not in printed


class _Tunnel:
    """A `cloudflared` process that says what the real one says, and records its end."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.stderr = iter(
            [
                "INF |  https://some-random-words.trycloudflare.com  |\n",
                "INF Registered tunnel connection connIndex=0\n",
            ]
        )
        self.ended = False

    def terminate(self) -> None:
        self.ended = True

    def wait(self, timeout: float) -> None:
        return None


def test_the_tunnel_is_checked_and_closed_also_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[_Tunnel] = []
    asked: list[str] = []

    def popen(*args: Any, **kwargs: Any) -> _Tunnel:
        started.append(_Tunnel())
        return started[-1]

    def urlopen(request: Any, timeout: float) -> Any:
        asked.append(f"{request.get_method()} {request.full_url}")
        return contextlib.nullcontext()

    monkeypatch.setattr(exp.subprocess, "Popen", popen)
    monkeypatch.setattr(exp.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(exp.time, "sleep", lambda seconds: None)
    with pytest.raises(ValueError), exp.cloudflare_tunnel(1, "/a.mp4", binary="x") as base:
        assert base == "https://some-random-words.trycloudflare.com"
        raise ValueError("boom")
    assert asked == ["HEAD https://some-random-words.trycloudflare.com/a.mp4"]
    assert started[0].ended


@pytest.mark.usefixtures("no_analysis")
def test_without_a_tunnel_the_extend_is_not_sent(tmp_path: Path, video: bytes) -> None:
    provider = Provider()
    deps = _deps(provider, video)
    deps.tunnel = lambda port, route: exp.cloudflare_tunnel(
        port, route, binary=str(tmp_path / "missing")
    )
    assert exp.spend(tmp_path / "out", _key(), deps) == 0
    assert sorted(_rows(tmp_path / "out")) == ["A1", "B1"] and len(provider.posts) == 2


def test_spend_reads_the_key_from_the_env_file_without_printing_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = tmp_path / ".env"
    env.write_text(f"{exp.APP_KEY_ENV}={_KEY}\n", encoding="utf-8")
    seen: list[str] = []
    monkeypatch.setattr(
        exp, "spend", lambda out, key, deps, allow: seen.append((key.value, allow)) or 0
    )
    argv = ["--spend", "--out", str(tmp_path / "out"), "--env-file", str(env)]
    assert exp.main([*argv, "--cloudflared", "x"]) == 0
    printed = capsys.readouterr().out
    assert seen == [(_KEY, False)] and _KEY not in printed
    assert "AVISO: no hay llave de evaluación" in printed and exp.PROD_FINGERPRINT_ENV in printed
    assert f"Llave de BytePlus: {exp.APP_KEY_ENV}" in printed and "sha256:" not in printed


def test_the_output_folder_is_outside_git() -> None:
    with pytest.raises(SystemExit):
        exp.outside_git(_PATH.parent / "salida")
