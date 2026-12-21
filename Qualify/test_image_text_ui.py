"""m-25017288: changing the words on a piece's image — the form opens with what is printed,
sends only the texts the design carries, and keeps what was typed when it is refused."""

from __future__ import annotations

from uuid import UUID

import pytest

from . import creative_state as creative_state_module
from .creative_state import CreativeState
from .creative_vm import DraftVM, ImageTextSlideVM
from .test_creative_state import _DRAFT_UUID, _state

LAYER = "c0000000-0000-4000-8000-000025017288"


def _open(monkeypatch: pytest.MonkeyPatch) -> CreativeState:
    state = _state(monkeypatch)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: _DRAFT_UUID)
    state.draft = DraftVM(
        draft_id=str(_DRAFT_UUID),
        status="generated",
        status_label="Por aprobar",
        status_tone="amber",
        image_texts=(
            ImageTextSlideVM(
                position=0,
                button_label="Cambiar el texto de la imagen",
                layer_id=LAYER,
                title="Hoy hay shawarma",
                has_title=True,
                title_max=60,
            ),
        ),
    )
    state.start_image_text(0)
    return state


async def _save(monkeypatch: pytest.MonkeyPatch, state: CreativeState, edit) -> list:
    reloads: list[bool] = []

    async def reload(self) -> None:
        reloads.append(True)

    monkeypatch.setattr(creative_state_module, "edit_image_text", edit)
    monkeypatch.setattr(CreativeState, "_reload_detail", reload)
    events = [event async for event in CreativeState.save_image_text.fn(state)]
    assert len(reloads) == (0 if state.image_text_error else 1)
    return events


async def test_it_sends_only_what_the_design_carries_and_closes(monkeypatch) -> None:
    state = _open(monkeypatch)
    assert state.image_text_title == "Hoy hay shawarma"
    state.set_image_text_title("Hoy sí hay")
    seen: dict = {}

    def edit(tenant_id, draft_id, user_id, **kwargs):
        seen.update(kwargs)
        return "Listo, cambiamos el texto de tu imagen."

    events = await _save(monkeypatch, state, edit)
    assert seen == {"position": 0, "layer_id": UUID(LAYER), "texts": {"title": "Hoy sí hay"}}
    assert state.image_text_position == -1 and not state.image_text_saving and events


async def test_a_refusal_keeps_the_form_with_what_was_typed(monkeypatch) -> None:
    state = _open(monkeypatch)
    state.set_image_text_title("Shawarma a $18.000")

    def edit(*args, **kwargs):
        raise ValueError("En el texto de la imagen no escribas precios.")

    assert await _save(monkeypatch, state, edit) == []
    assert state.image_text_position == 0 and not state.image_text_saving
    assert state.image_text_title == "Shawarma a $18.000"
    assert state.image_text_error == "En el texto de la imagen no escribas precios."
