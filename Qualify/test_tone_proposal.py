"""The panel «Proponer desde mis publicaciones» (m-25446178): nothing moves before the owner
accepts, a failure moves nothing, and a stale answer is nobody's."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.creative.tone_proposal import (
    AXES,
    NO_ANSWER,
    NOT_ENOUGH_TEXTS,
    OWNER_TEXT,
    READ_FAILED,
    UNAVAILABLE,
    ToneAxisProposal,
    ToneProposal,
    ToneRefused,
)

from . import tone_proposal as panel
from .auth_state import AuthState
from .brand_kit_editor import VOICE_SECTION, BrandEditState, _editor
from .creative_state import CreativeState
from .tone_proposal_vm import NO_SUGGESTION, position, rows

FIELDS = tuple(f"tone_{field}" for field, *_ in AXES)
PROPOSAL = ToneProposal(
    axes=(
        ToneAxisProposal("formal_casual", 85, "Tuteas a tus vecinos.", "vente que se acaban"),
        ToneAxisProposal("brief_elaborate", 15, "Vas al grano.", "Hoy hay empanadas"),
    ),
    texts_read=5,
    model_id="m",
    prompt_version="v",
    cost_usd=Decimal("0.01"),
)


@pytest.fixture
def page(monkeypatch: pytest.MonkeyPatch) -> Any:
    states = {
        CreativeState: CreativeState(),
        BrandEditState: BrandEditState(),
        AuthState: SimpleNamespace(session_tenant_id=str(uuid4())),
    }
    states[BrandEditState].open_section = VOICE_SECTION

    async def get_state(_self: Any, cls: type) -> Any:
        return states[cls]

    async def enter(self: Any) -> Any:
        return self

    async def leave(*_args: Any) -> None:
        return None

    cls = panel.ToneProposalState
    monkeypatch.setattr(cls, "get_state", get_state)
    monkeypatch.setattr(cls, "__aenter__", enter)
    monkeypatch.setattr(cls, "__aexit__", leave)
    monkeypatch.setattr(panel, "default_brand_id", lambda _tenant: uuid4())
    monkeypatch.setattr(panel, "_propose", lambda _tenant, _brand: PROPOSAL)
    state = cls()
    return SimpleNamespace(
        state=state,
        auth=states[AuthState],
        edit=states[BrandEditState],
        creative=states[CreativeState],
        tone=lambda: [getattr(states[CreativeState], name) for name in FIELDS],
    )


def _press(page: Any) -> None:
    asyncio.run(panel.ToneProposalState.propose.fn(page.state))


def _accept(page: Any) -> None:
    asyncio.run(panel.ToneProposalState.accept.fn(page.state))


def test_nothing_moves_until_the_owner_accepts_and_a_missing_axis_never_does(page: Any) -> None:
    page.creative.tone_technical_plain = 33
    before = page.tone()
    _press(page)
    assert page.state.status == panel.READY and page.tone() == before
    _accept(page)
    assert page.tone() == [85, before[1], 33, 15]
    assert page.state.status == panel.IDLE and page.state.note == panel.ACCEPTED


def test_discarding_moves_nothing(page: Any) -> None:
    before = page.tone()
    _press(page)
    panel.ToneProposalState.discard.fn(page.state)
    _accept(page)  # a tap that arrives late
    assert page.tone() == before and page.state.axes == [] and page.state.note == ""


@pytest.mark.parametrize(
    ("error", "said", "tone"),
    [
        (ToneRefused(NOT_ENOUGH_TEXTS), OWNER_TEXT[NOT_ENOUGH_TEXTS], "info"),
        (ToneRefused(NO_ANSWER), OWNER_TEXT[NO_ANSWER], "info"),
        (ToneRefused(READ_FAILED), OWNER_TEXT[READ_FAILED], "error"),
        (ToneRefused(UNAVAILABLE), OWNER_TEXT[UNAVAILABLE], "error"),
        (RuntimeError("database down"), OWNER_TEXT[UNAVAILABLE], "error"),
    ],
)
def test_a_refusal_or_a_failure_says_why_and_moves_nothing(
    page: Any, monkeypatch: pytest.MonkeyPatch, error: Exception, said: str, tone: str
) -> None:
    def fail(*_args: Any) -> Any:
        raise error

    monkeypatch.setattr(panel, "_propose", fail)
    before = page.tone()
    _press(page)
    assert (page.state.status, page.state.note) == (panel.IDLE, said)
    assert page.state.note_tone == tone
    _accept(page)
    assert page.tone() == before


def _while_it_reads(page: Any, monkeypatch: pytest.MonkeyPatch, change: Any) -> None:
    def propose(*_args: Any) -> ToneProposal:
        change()
        return PROPOSAL

    monkeypatch.setattr(panel, "_propose", propose)
    _press(page)


@pytest.mark.parametrize("what", ["closed", "opened again", "business"])
def test_a_stale_answer_is_dropped(page: Any, monkeypatch: pytest.MonkeyPatch, what: str) -> None:
    def change() -> None:
        if what == "closed":
            page.edit.open_section = ""
        elif what == "opened again":
            panel.ToneProposalState.enter.fn(page.state)
        else:
            page.auth.session_tenant_id = str(uuid4())

    before = page.tone()
    _while_it_reads(page, monkeypatch, change)
    assert (page.state.status, page.state.axes, page.state.note) == (panel.IDLE, [], "")
    _accept(page)
    assert page.tone() == before


def test_a_proposal_of_another_business_is_not_applied(page: Any) -> None:
    _press(page)
    before = page.tone()
    page.auth.session_tenant_id = str(uuid4())
    _accept(page)
    assert page.tone() == before and page.state.status == panel.IDLE


def test_a_second_press_does_not_ask_again_but_work_of_a_dead_process_does(
    page: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[int] = []
    monkeypatch.setattr(panel, "_propose", lambda *_a: asked.append(1) or PROPOSAL)
    page.state.status, page.state._process = panel.WORKING, panel.PROCESS
    _press(page)
    assert asked == []
    page.state._process = "another-process"
    _press(page)
    assert asked == [1] and page.state.status == panel.READY


def test_the_proposal_is_read_in_words_never_in_numbers() -> None:
    drawn = rows(PROPOSAL)
    assert [row.title for row in drawn] == [
        "Muy coloquial",
        "¿Sobrio o entusiasta?",
        "¿Técnico o llano?",
        "Muy breve",
    ]
    assert drawn[0].quote == "«vente que se acaban»" and drawn[0].found
    assert drawn[1].reason == NO_SUGGESTION and not drawn[1].found and drawn[1].quote == ""
    words = {position(value, "formal", "coloquial") for value in range(101)}
    assert len(words) == 5 and not any(ch.isdigit() for word in words for ch in word)


def test_the_panel_is_in_voz_y_tono() -> None:
    drawn = str(_editor(VOICE_SECTION))
    assert panel.ASK_LABEL in drawn and "Usar esta propuesta" in drawn and "Descartar" in drawn


def test_without_a_session_there_is_no_button_and_a_press_pays_nothing(
    page: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A guest's draft before the login (`/brand` opens this same editor)."""
    (drawn,) = panel.tone_proposal_panel().render()["children"]
    assert "is_authenticated" in str(drawn["cond_state"])
    assert panel.ASK_LABEL in str(drawn["true_value"])
    assert panel.ASK_LABEL not in str(drawn["false_value"])

    asked: list[int] = []
    monkeypatch.setattr(panel, "_propose", lambda *_a: asked.append(1) or PROPOSAL)
    page.auth.session_tenant_id = ""
    _press(page)
    assert asked == [] and page.state.status == panel.IDLE


def test_a_brand_that_is_not_found_is_an_error(page: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(panel, "default_brand_id", lambda _tenant: None)
    _press(page)
    assert (page.state.note, page.state.note_tone) == (panel._NO_BRAND, "error")
