"""Today's piece of an idea that lost the style, as `style_fallen` leaves it (README of the eval,
decision 60), and what its one more call writes in the ledger, without a network."""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import anthropic
import httpx2
import pytest

from qualify_api import claude_tools
from qualify_api.creative.image_pipeline.program_title import PROGRAM_TITLE
from qualify_api.creative.image_pipeline.style_run import STYLE_BUDGET_USD
from qualify_api.evals import ledger

EVAL = Path(__file__).parents[1] / "evals" / "capa_estilo"
CLAIM = "Helado sin azúcar"


def _read(kind: str, words: str, *, leans: bool = False) -> dict[str, Any]:
    return {"tipo": kind, "depende": leans, "palabras": words}


#: what both models read in L24 when it was paid: the scene, and for one of them also a claim
LABELS = {
    "units": ["616b472b0f26d6ff", "434d3e934bd948a0"],
    "writer": [
        [
            {**_read("escena", "Un helado"), "usa": True},
            {**_read("escena", "una ventana con lluvia", leans=True), "usa": False},
        ]
    ],
    "reader": [_read("cliente", ""), _read("escena", "lluvia", leans=True)],
}


@pytest.fixture(scope="module")
def bench() -> ModuleType:
    sys.path.insert(0, str(EVAL))
    try:
        import run  # noqa: PLC0415
    finally:
        sys.path.remove(str(EVAL))
    return run


@pytest.fixture
def purse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ledger.Purse:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path)
    monkeypatch.setattr(claude_tools, "_book_consumption", lambda *_args: None)
    found = ledger.Purse("capa_estilo", Decimal(1))
    found.create()
    return found


def _slide(title: str, below: str) -> dict[str, Any]:
    photo = {"subject_box": [0.3, 0.3, 0.7, 0.7], "logo_in_photo": False}
    photo |= {"base_has_invented_text": False}
    said = {"title": title, "subtitle": below, "call_phrase": "", "info_blocks": []}
    drawn = {"layout_id": "band", "anchor": "bottom", "container_color": "surface"}
    drawn |= {"accent_word": -1, "price_product_id": "", "highlight_kind": "none"}
    drawn |= {"highlight_icon_id": "none", "highlight_word": ""}
    return {"position": 0, "foto": photo, **drawn, **said}


def _write(
    bench: ModuleType, purse: ledger.Purse, *titles: str, **more: Any
) -> tuple[dict[str, Any], list[dict[str, Any]], list[Decimal]]:
    """The piece of L24, what was asked and what the ledger held when each request went."""
    asked: list[dict[str, Any]] = []
    held: list[Decimal] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        held.append(purse.spent)
        asked.append(json.loads(request.content))
        tool = asked[-1]["tools"][0]["name"]
        answer = {"slides": [_slide(titles[len(asked) - 1], "Un rato en copa")]}
        use = {"type": "tool_use", "id": "t", "name": tool, "input": answer}
        usage = {"input_tokens": 3600, "output_tokens": 400}
        message = {"id": "m", "type": "message", "role": "assistant", "content": [use]}
        message |= {"model": asked[-1]["model"], "stop_reason": "tool_use", "stop_sequence": None}
        return httpx2.Response(200, json={**message, "usage": usage})

    web = httpx2.Client(transport=httpx2.MockTransport(handle))
    client = anthropic.Anthropic(api_key="not-a-key", http_client=web, max_retries=0)
    idea = next(i for i in bench.ideas.load_ideas("dev") if i["id"] == "L24")
    request = bench.style_request(
        bench.ideas.as_case(idea), bench.load_styles(EVAL / "styles.json"), None
    )
    row = {"id": "L24", "fallback": "the title is not valid after one repair", "cost_usd": 0.013}
    row |= {"labels": LABELS, **more}
    meter = ledger.purse_meter(purse, bench.LAYER_BUDGET_USD, "hoy dev L24")
    piece = bench.todays_piece(request, row, meter, client_factory=lambda _key: client)
    return piece, asked, held


def test_its_one_more_call_is_paid_as_production_does(
    bench: ModuleType, purse: ledger.Purse
) -> None:
    piece, asked, held = _write(bench, purse, CLAIM, "Un rato con lluvia")
    assert not piece["error"] and [t["text"] for t in piece["texts"]][0] == "Un rato con lluvia"
    assert piece["antes"]["title"] == CLAIM and not piece["program_title"]
    assert len(asked) == 2 and CLAIM in json.dumps(asked[1], ensure_ascii=False)
    assert len(piece["intentos"]) == 2
    # each request was in the ledger before it went, and it ends with what both cost
    once = purse.spent / 2
    assert held[0] > 0 and held[1] > once
    assert Decimal(str(piece["cost_usd"])) == purse.spent > 0
    # what the owner reads is of the piece that they get
    assert any("Un helado sin azúcar" in said for said in piece["aviso_leido"])


def test_said_again_the_title_is_the_program_s(bench: ModuleType, purse: ledger.Purse) -> None:
    piece, asked, _held = _write(bench, purse, CLAIM, CLAIM)
    texts = [t["text"] for t in piece["texts"]]
    assert piece["program_title"] and texts[0] == PROGRAM_TITLE and len(asked) == 2


def test_with_no_money_left_for_it_nothing_is_sent(bench: ModuleType, purse: ledger.Purse) -> None:
    """The cap is of the style and today's together."""
    spent = float(STYLE_BUDGET_USD) - 0.01
    piece, asked, _held = _write(bench, purse, CLAIM, cost_usd=spent)
    assert piece["program_title"] and len(asked) == 1


@pytest.mark.parametrize("row", [{"fallback": None}, {"labels": None}])
def test_a_piece_that_did_not_lose_the_style_is_not_asked_again(
    bench: ModuleType, purse: ledger.Purse, row: dict[str, Any]
) -> None:
    piece, asked, _held = _write(bench, purse, CLAIM, **row)
    assert piece["texts"][0]["text"] == CLAIM and len(asked) == 1 and "antes" not in piece
