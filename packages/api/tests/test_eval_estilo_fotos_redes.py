"""SISVIS-003's runner (m-25195545): its paid call goes through the metered interceptor and
keeps its own rules — spend cap, authorization flag, no retries. The REAL Anthropic SDK over a
fake transport: nothing leaves the machine."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import anthropic
import pytest
from PIL import Image

from qualify_api import claude_tools

EVAL_DIR = Path(__file__).resolve().parents[1] / "evals" / "estilo_fotos_redes"
SLUG = "negocio"
COUNTED = 7_000


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    spec = importlib.util.spec_from_file_location("estilo_fotos_redes_runner", EVAL_DIR / "run.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)

    photo = {"what": "un jugo", "title": "Jugo", "description": "", "src": "x.jpg"}
    business = {
        "slug": SLUG,
        "anon": "negocio-0",
        "name": "Negocio",
        "rubro": "jugos",
        "country": "VE",
        "photos": {piece: photo for piece in ("product_hero", "product_alt", "story")},
    }
    (tmp_path / "_inputs").mkdir()
    (tmp_path / "_inputs" / "businesses.json").write_text(json.dumps([business]))
    folder = tmp_path / SLUG / "photos"
    folder.mkdir(parents=True)
    for name in ("logo", *business["photos"]):
        Image.new("RGB", (64, 64), (200, 120, 40)).save(folder / f"{name}.jpg")
    (tmp_path / "env").write_text("QUALIFY_ANTHROPIC_API_KEY=fake\n")
    monkeypatch.setenv("QUALIFY_EVAL_OUT", str(tmp_path))
    monkeypatch.setenv("QUALIFY_ENV_FILE", str(tmp_path / "env"))
    return module


class Wire:
    """Anthropic as seen from the socket: records each request, answers what it is told."""

    def __init__(self, status: int = 200) -> None:
        import httpx2  # the SDK's own HTTP library

        self.paid: list[dict[str, Any]] = []

        def answer(request: Any) -> Any:
            if request.url.path == "/v1/messages/count_tokens":
                return httpx2.Response(200, json={"input_tokens": COUNTED})
            assert request.url.path == "/v1/messages"
            self.paid.append(json.loads(request.content))
            if status != 200:
                error = {"type": "error", "error": {"type": "api_error", "message": "x"}}
                return httpx2.Response(status, json=error)
            return httpx2.Response(
                200,
                json={
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-opus-5-5",
                    "content": [{"type": "text", "text": '{"proposals": []}'}],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {"input_tokens": COUNTED, "output_tokens": 10_000},
                },
            )

        self.client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(answer))


def _entries(run: Any) -> list[dict[str, Any]]:
    return run.meter().data["entries"]


def test_the_round_goes_out_once_through_the_interceptor_and_is_booked(
    run: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    through: list[claude_tools.Attribution] = []
    real: Callable[..., Any] = claude_tools.messages_create

    def spy(client: Any, config: Any, *, attribution: Any, **kwargs: Any) -> Any:
        through.append(attribution)
        return real(client, config, attribution=attribution, **kwargs)

    monkeypatch.setattr(claude_tools, "messages_create", spy)
    wire = Wire()
    run.rounds(spend=True, only=None, http_client=wire.client)

    (who,) = through
    assert who.sin_negocio and who.feature == run.FEATURE
    assert who.prompt_version == run.PROMPT_VERSION
    (sent,) = wire.paid
    # the request SISVIS-003 measured, no longer streamed
    assert sent.pop("messages")[0]["content"][-1]["type"] == "text"
    assert sent == {
        "model": "claude-opus-5-5",
        "max_tokens": 20_000,
        "output_config": {"effort": "high"},
        "system": run.SYSTEM,
    }
    (entry,) = _entries(run)
    assert entry["settled"] and Decimal(entry["usd"]) == Decimal("0.228")  # 7k x 4 + 10k x 20
    assert (entry["feature"], entry["output_tokens"]) == (run.FEATURE, 10_000)
    assert (run.out_dir() / SLUG / "raw.txt").exists()

    run.rounds(spend=True, only=None, http_client=wire.client)
    assert len(wire.paid) == 1, "a round already run was paid twice"


def test_a_failed_call_is_never_retried_and_stays_booked_at_its_worst_case(run: Any) -> None:
    wire = Wire(status=500)
    with pytest.raises(anthropic.InternalServerError):
        run.rounds(spend=True, only=None, http_client=wire.client)
    assert len(wire.paid) == 1
    (entry,) = _entries(run)
    assert not entry["settled"]
    assert Decimal(entry["usd"]) == run.usd(COUNTED, run.MAX_TOKENS)


@pytest.mark.parametrize("slug", ["otro", SLUG])
def test_the_caps_stop_the_call_before_it_goes(run: Any, slug: str) -> None:
    """US$1.50 in total (spent elsewhere) and US$0.50 per round (spent on this one)."""
    for spent in ("0.45", "0.45", "0.45") if slug != SLUG else ("0.10",):
        name = slug if slug == SLUG else f"{slug}-{len(run.meter().data['entries'])}"
        run.meter().book("claude", Decimal(spent), slug=name)
    before = _entries(run)
    wire = Wire()
    with pytest.raises(SystemExit, match="METER"):
        run.rounds(spend=True, only=None, http_client=wire.client)
    assert wire.paid == [] and _entries(run) == before


def test_quoting_pays_nothing(run: Any) -> None:
    wire = Wire()
    run.rounds(spend=False, only=None, http_client=wire.client)
    assert wire.paid == [] and _entries(run) == []


def test_a_paid_run_needs_the_authorization_flag(run: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def never(**_kw: Any) -> None:
        raise AssertionError("rounds() ran without authorization")

    monkeypatch.setattr(run, "rounds", never)
    monkeypatch.setattr(sys, "argv", ["run.py", "run"])
    with pytest.raises(SystemExit, match="--i-have-spend-authorization"):
        run.main()


def test_the_recorded_costs_are_what_the_interceptor_books_today(run: Any) -> None:
    metrics = json.loads((EVAL_DIR / "metrics.json").read_text())
    for business in metrics["businesses"].values():
        parts = claude_tools.cost_breakdown(
            metrics["model"],
            input_tokens=business["input_tokens"],
            output_tokens=business["output_tokens"],
        )
        assert sum(parts.values()) == pytest.approx(float(business["usd"]), abs=1e-9)
