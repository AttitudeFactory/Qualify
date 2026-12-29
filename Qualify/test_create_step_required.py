"""m-25434925: «Siguiente» stays on a step whose own requirement is missing and says which."""

from __future__ import annotations

import pytest

from . import creative_state as module
from .creative_state import CreativeState


def _fill_topic(state: CreativeState) -> None:
    state.set_brief_topic("El almuerzo de hoy")


def _empty_topic(state: CreativeState) -> None:
    state.set_brief_topic("  ")


def _fill_scene(state: CreativeState) -> None:
    state.set_ad_scene_prompt("Un vaso en la mesa")


def _empty_scene(state: CreativeState) -> None:
    state.set_ad_scene_prompt("")


def _fill_script(state: CreativeState) -> None:
    state.set_own_script("Hola, hoy tenemos arepas.")


def _empty_script(state: CreativeState) -> None:
    state.set_own_script("")


def _fill_photos(state: CreativeState) -> None:
    state.media_product_keys = ["a", "b"]


def _empty_photos(state: CreativeState) -> None:
    state.media_product_keys = []


def _state(category: str, kind: str, step: int) -> CreativeState:
    state = CreativeState()
    state.gen_category, state.brief_kind = category, kind
    state.gen_step = step
    return state


def _image() -> CreativeState:
    return _state("image", "static_flyer", 1)


def _avatar() -> CreativeState:
    state = _state("video", "avatar_video", 1)
    state.brief_topic = "El almuerzo de hoy"
    state.own_script_on = True
    return state


CASES = {
    "topic": (
        lambda: _state("carousel", "carousel", 1),
        _fill_topic,
        _empty_topic,
        module._TOPIC_REQUIRED,
        module.CONTEXT_FIELD_ID,
    ),
    "scene": (_image, _fill_scene, _empty_scene, module._SCENE_REQUIRED, module.CONTEXT_FIELD_ID),
    "script": (
        _avatar,
        _fill_script,
        _empty_script,
        "Escribe tu guion o apaga «Escribir mi propio guion».",
        module.OWN_SCRIPT_FIELD_ID,
    ),
    "template_photos": (
        lambda: _state("template", "template", 0),
        _fill_photos,
        _empty_photos,
        module._TEMPLATE_PHOTO_REQUIRED,
        module.TEMPLATE_PHOTOS_BUTTON_ID,
    ),
}


@pytest.mark.parametrize("case", CASES)
def test_siguiente_stays_says_what_is_missing_and_goes_on_once_filled(case: str) -> None:
    build, fill, empty, message, field = CASES[case]
    state = build()
    step = state.create_step_n
    assert state.create_reason == ""  # nothing before the tap
    assert not state.create_primary_disabled
    events = state.create_continue()
    assert state.create_step_n == step
    assert state.create_reason == message
    assert field in str(events)
    fill(state)
    assert not state.step_asked
    assert state.create_reason == ""
    empty(state)
    assert state.create_reason == ""  # it does not come back by itself
    state.create_continue()
    assert state.create_reason == message
    fill(state)
    state.create_continue()
    assert state.create_step_n == step + 1
    assert state.create_reason == ""


def test_a_carousel_short_of_slides_stays_on_its_first_step() -> None:
    state = _state("carousel", "carousel", 0)
    state.carousel_slides = state._three_slides()[:2]
    state.create_continue()
    assert state.create_step_n == 1
    assert state.create_reason == "Un carrusel tiene 3 diapositivas."
    state.carousel_slides = state._three_slides()
    assert state.create_reason == ""


def test_the_step_bar_stops_ahead_at_what_is_missing_and_going_back_is_free() -> None:
    state = _state("image", "static_flyer", 0)
    events = state.go_to_view("3")
    assert state.create_step_n == 2
    assert state.create_reason == module._SCENE_REQUIRED
    assert module.CONTEXT_FIELD_ID in str(events)
    state.go_to_view("3")  # already there
    assert state.create_step_n == 2
    state.go_to_view("0")
    assert state.create_step_n == 1
    assert not state.step_asked
    state.gen_step = 2  # an address or «Cambiar» reaches a later step
    state.go_to_view("1")
    assert state.create_step_n == 2
    assert state.create_reason == ""


@pytest.mark.parametrize(
    "leave",
    [
        lambda s: s.prev_view(),
        lambda s: s.choose_category("template"),
        lambda s: s.leave_create_frame(),
        lambda s: s.open_variations(),
    ],
    ids=["back", "another_kind", "leave", "variations"],
)
def test_leaving_the_step_or_the_piece_forgets_the_message(leave) -> None:  # noqa: ANN001
    state = _image()
    state.create_continue()
    assert state.step_asked
    leave(state)
    assert not state.step_asked


def test_reading_the_same_address_again_keeps_the_message() -> None:
    state = _image()
    state.create_continue()
    state._show_create_step(2)
    assert state.create_reason == module._SCENE_REQUIRED


def test_the_reasons_that_were_there_come_first(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _image()
    state.create_continue()
    monkeypatch.setattr(CreativeState, "_clip_ai_missing", lambda self: "Falta contar qué pasa")
    assert state.create_reason == "Falta contar qué pasa"
    assert state.create_primary_disabled


def test_the_final_check_reads_the_same_rules() -> None:
    state = _image()
    assert state._form_problem() == state._step_need(1)[0] == module._SCENE_REQUIRED


def test_brand_and_voice_notices_are_for_the_first_step_of_the_wizard() -> None:
    from .content_generator import _workspace

    rendered = str(_workspace(CreativeState.readiness))
    flags = rendered[: rendered.index("Completa tu marca (")]
    assert "gen_is_first_view" in flags[flags.rindex("discover") :]
