"""m-25017288: changing the words on a piece's image — the form opens with what is printed,
sends only the texts the design carries, and keeps what was typed when it is refused."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from qualify_api.creative.image_pipeline.text_edit import (
    SEEN_CHANGED_TEXT,
    ApprovalUnseen,
    TextSlide,
    TextSlot,
)

from . import creative_pages, creative_provider
from . import creative_state as creative_state_module
from .creative_state import CreativeState
from .creative_vm import TO_APPROVE_TITLE, DraftVM, ImageTextFieldVM, ImageTextSlideVM
from .planner_provider import approve_error_message
from .test_action_error_visible import _scripts
from .test_creative_state import _DRAFT_UUID, _approvable_state, _state
from .ui.layout import NAV_ITEMS
from .variations_vm import variation_error_message
from .whatsapp_form_vm import TOO_LONG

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
                fields=(
                    ImageTextFieldVM("title", "Título", "Hoy hay shawarma", 60),
                    ImageTextFieldVM("product.stamp#0", "Sello, texto grande", "45", 6),
                ),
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
    assert state.image_text_values == {"title": "Hoy hay shawarma", "product.stamp#0": "45"}
    state.set_image_text("title", "Hoy sí hay")
    state.set_image_text("price", "$1")  # not a text of this image
    seen: dict = {}

    def edit(tenant_id, draft_id, user_id, **kwargs):
        seen.update(kwargs)
        return "Listo, cambiamos el texto de tu imagen."

    events = await _save(monkeypatch, state, edit)
    texts = {"title": "Hoy sí hay", "product.stamp#0": "45"}
    assert seen == {"position": 0, "layer_id": UUID(LAYER), "texts": texts}
    assert state.image_text_position == -1 and not state.image_text_saving and events


async def test_a_refusal_keeps_the_form_with_what_was_typed(monkeypatch) -> None:
    state = _open(monkeypatch)
    state.set_image_text("title", "Shawarma a $18.000")

    def edit(*args, **kwargs):
        raise ValueError("En el texto de la imagen no escribas precios.")

    assert await _save(monkeypatch, state, edit) == []
    assert state.image_text_position == 0 and not state.image_text_saving
    assert state.image_text_values["title"] == "Shawarma a $18.000"
    assert state.image_text_error == "En el texto de la imagen no escribas precios."
    state.set_image_text("title", "Shawarma")
    assert state.image_text_error == ""


async def test_an_unexpected_failure_never_leaves_the_form_saving(monkeypatch) -> None:
    state = _open(monkeypatch)

    def edit(*args, **kwargs):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await _save(monkeypatch, state, edit)
    assert not state.image_text_saving


async def test_approving_sends_what_is_on_screen_and_a_mismatch_reloads(monkeypatch) -> None:
    state = _approvable_state(monkeypatch)
    state.draft = replace(state.draft, images_seen="what-this-tab-shows")
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: _DRAFT_UUID)
    sent: list = []
    reloads: list[bool] = []

    def approve(tenant_id, draft_id, variant_id, user_id, seen=None):
        sent.append(seen)
        raise ApprovalUnseen(SEEN_CHANGED_TEXT)

    async def reload(self) -> None:
        reloads.append(True)

    monkeypatch.setattr(creative_state_module, "approve_draft", approve)
    monkeypatch.setattr(CreativeState, "_reload_detail", reload)
    events = [event async for event in CreativeState.approve_selected.fn(state)]
    # m-25381945: the refusal is brought into sight
    assert _scripts(events) == _scripts(creative_state_module._show_action_error())
    assert sent == ["what-this-tab-shows"] and reloads == [True]
    assert state.action_error == SEEN_CHANGED_TEXT and not state.just_approved


def test_every_screen_that_approves_says_why_it_was_refused() -> None:
    refused = ApprovalUnseen(SEEN_CHANGED_TEXT)
    assert approve_error_message(refused) == SEEN_CHANGED_TEXT
    assert variation_error_message(refused) == SEEN_CHANGED_TEXT


@pytest.mark.parametrize(
    ("price", "says"),
    [("product", "tu producto"), ("typed", "el que escribiste"), ("", "")],
)
@pytest.mark.parametrize("composer", ["layer_still", "brand_still"])
def test_the_price_line_says_where_the_printed_price_came_from(
    monkeypatch: pytest.MonkeyPatch, price: str, says: str, composer: str
) -> None:
    slot = TextSlot(name="call_phrase", label="Frase", value="Ya", max_chars=24, required=False)
    slide = TextSlide(position=0, layer_id=UUID(LAYER), slots=(slot,), price=price, one_of=True)

    class Service:
        def image_text_slides(self, **kwargs):
            return (slide,)

    class Detail:
        id = _DRAFT_UUID
        media = (type("Media", (), {"params": {"composer": composer}})(),)

    monkeypatch.setattr(creative_provider, "production_content_service", Service)
    [vm] = creative_provider._image_texts(_DRAFT_UUID, Detail())
    field = ImageTextFieldVM("call_phrase", "Frase", "Ya", 24, "Ej.: Pídelo hoy por WhatsApp")
    assert vm.one_of and vm.fields == (field,) and vm.facts_note == ""
    slide = replace(slide, facts=True)
    note = creative_provider._image_texts(_DRAFT_UUID, Detail())[0].facts_note
    assert (
        note.startswith("El horario, ") and "corrígelo en «Tu marca», «Datos de tu negocio»" in note
    )
    assert (says in vm.price_note) and bool(vm.price_note) == bool(price)


def test_the_versions_are_dated_in_spanish() -> None:
    made = datetime(2026, 12, 22, 11, 57, tzinfo=UTC)
    assert creative_provider._format_dt(made, ZoneInfo("UTC")) == "22 dic 2026, 11:57"


async def test_a_text_over_the_limit_is_kept_whole_and_said_beside_its_field(monkeypatch) -> None:
    """The browser cuts a paste at `max_length` without a word: the field has none."""
    state = _open(monkeypatch)
    long = "Hoy hay " + "shawarma " * 12
    state.set_image_text("title", long)
    assert state.image_text_values["title"] == long
    drawn = str(creative_pages._image_text_form())
    assert "maxLength" not in drawn
    assert json.dumps(TOO_LONG).strip('"') in drawn and "max_chars" in drawn
    # an untouched text is never marked, however long the printed one is
    untouched = r'=== field\w*\?\.\["value"\]'
    assert len(re.findall(untouched, drawn)) >= 2  # the mark of the field and the words under it


def test_a_changed_warning_is_said_under_its_field_and_does_not_block(monkeypatch) -> None:
    state = _open(monkeypatch)
    [slide] = state.draft.image_texts
    warned = replace(slide, warnings=(("title", "Hoy hay shawarma"),))
    state.draft = replace(state.draft, image_texts=(warned,))
    assert state.image_text_warning_field == ""
    state.set_image_text("title", "Hoy hay")
    assert state.image_text_warning_field == "title"
    state.set_image_text("title", "HOY hay  shawarma.")
    assert state.image_text_warning_field == ""
    drawn = str(creative_pages._image_text_form())
    assert json.dumps(creative_pages.WARNING_CHANGED).strip('"') in drawn
    assert '"aria-live":"polite"' in drawn


async def test_saving_goes_through_with_a_changed_warning(monkeypatch) -> None:
    state = _open(monkeypatch)
    [slide] = state.draft.image_texts
    warned = replace(slide, warnings=(("title", "Hoy hay shawarma"),))
    state.draft = replace(state.draft, image_texts=(warned,))
    state.set_image_text("title", "Otra cosa")
    sent: list[dict] = []
    await _save(monkeypatch, state, lambda *a, **kw: sent.append(kw["texts"]) or "")
    assert sent[0]["title"] == "Otra cosa" and state.image_text_position == -1


def test_crear_names_its_own_button_before_the_ones_of_the_review(monkeypatch) -> None:
    state = _state(monkeypatch)
    state.generator_view = "result"
    assert state.create_primary_label == creative_state_module.REVIEW_LABEL
    # the screen that the notices name is the menu's
    assert TO_APPROVE_TITLE == next(label for label, _, route, _ in NAV_ITEMS if route == "/drafts")
    state.gen_draft = DraftVM(
        draft_id=str(_DRAFT_UUID),
        status="generated",
        status_label="Por aprobar",
        status_tone="amber",
        warnings=("Sube tu logo y pide otra versión.",),
        notes=(
            "Lleva maní. Agrégala al texto de la publicación con «Editar texto», o acórtala en la "
            "descripción del producto, en Galería, y pide otra versión.",
            "Si es para tus clientes, agrégalo con «Cambiar el texto de la imagen».",
        ),
    )
    assert state.gen_notices == [
        "Sube tu logo. Después abre esta publicación en «Por aprobar» y, en «Pedir otra versión», "
        "toca «Regenerar»."
    ]
    assert state.gen_notes == [
        "Lleva maní. Toca «Revisar y aprobar»: ahí puedes agregarla al texto de la publicación con "
        "«Editar texto» o, si la acortas en la descripción del producto, en Galería, pedir otra "
        "versión.",
        "Si es para tus clientes, toca «Revisar y aprobar» y agrégalo con «Cambiar el texto de "
        "la imagen».",
    ]
