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
    assert field in str(state.create_continue())  # tapped again: the focus again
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
    assert state._form_problem() == state._topic_problem() == module._SCENE_REQUIRED
    assert state._step_need(1) == ("topic", module.CONTEXT_FIELD_ID)


def test_brand_and_voice_notices_are_for_the_first_step_of_the_wizard() -> None:
    from .content_generator import _workspace

    rendered = str(_workspace(CreativeState.readiness))
    flags = rendered[: rendered.index("Completa tu marca (")]
    assert "gen_is_first_view" in flags[flags.rindex("discover") :]


@pytest.mark.parametrize("button", ["start_new_piece", "go_create_another", "review_in_drafts"])
def test_a_new_carousel_keeps_its_three_slides_and_goes_on(button: str) -> None:
    state = _state("carousel", "carousel", 0)
    state.carousel_slides = state._three_slides()
    getattr(state, button)()
    assert len(state.carousel_slides) == 3
    state.create_continue()
    assert state.create_step_n == 2


def test_one_tap_asks_one_thing_and_nothing_else_appears_by_itself() -> None:
    state = _avatar()
    state.brief_topic = ""
    state.create_continue()
    assert state.context_error == module._TOPIC_REQUIRED
    assert state.own_script_error == ""
    state.set_brief_topic("a")  # met: the script, also missing, waits for the next tap
    assert state.create_reason == state.context_error == state.own_script_error == ""
    state.set_brief_topic("")
    assert state.create_reason == state.context_error == state.own_script_error == ""
    state.set_brief_topic("a")
    state.create_continue()
    assert state.own_script_error == state.create_reason != ""
    assert state.context_error == ""


@pytest.mark.parametrize(
    ("name", "value"),
    [("clip_reel_blocks", True), ("from_reel_ideas", True), ("reel_wait_phase", "waiting")],
)
def test_the_editor_taking_the_context_drops_its_message(
    name: str, value: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    # «Arma tu video» draws the context outside the step once any of these says so
    def due(self: CreativeState) -> bool:
        return getattr(self, name) == value

    monkeypatch.setattr(CreativeState, "_clip_idea_in_editor", due)
    state = _state("clip", "clip", 1)
    state.create_continue()
    assert state.step_asked == "topic"
    setattr(state, name, value)
    assert state.step_asked == ""


def test_usar_mi_foto_asks_what_the_publication_says(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(CreativeState, "_own_photo_in", lambda self: True)
    state = _image()
    state.create_continue()
    assert state.create_reason == state.context_error == module._OWN_PHOTO_TEXT_REQUIRED
    assert state._form_problem() == module._OWN_PHOTO_TEXT_REQUIRED


def test_the_context_field_is_named_by_its_title_and_tied_to_its_error() -> None:
    from .content_generator import _script_source, _section_topic

    topic = str(_section_topic())
    assert '"aria-labelledby":"q-context-title"' in topic.replace(" ", "")
    assert "q-context-field-error" in topic and "aria-invalid" in topic
    script = str(_script_source())
    assert "q-own-script-field-error" in script and "aria-invalid" in script
