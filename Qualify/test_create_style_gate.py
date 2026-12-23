"""m-25195547: when «Crear» shows «elige cómo se verá tu marca» instead of the form, and that a
refused «Crear» is never a red error. The rule is `brand_style_gate`; here, the screen."""

from __future__ import annotations

import pytest
from qualify_api.creative.brand_style_gate import StyleChoiceRequired

from . import create_style_gate as gate_module
from . import creative_state as module
from .creative_state import CreativeState
from .test_create_busy_button import _press_crear, _session
from .test_generator_campaign import _Proxy


def _image(*, on: bool = True) -> CreativeState:
    state = CreativeState()
    state.one_notice = on  # the switch, as `load_create` reads it
    state.choose_category("image")
    return state


async def _read(state: CreativeState, monkeypatch: pytest.MonkeyPatch, options: int) -> None:
    monkeypatch.setattr(gate_module, "options_to_choose", lambda *_a: options)
    await CreativeState.read_style_gate.fn(_Proxy(state))


@pytest.mark.parametrize(
    ("category", "gated"),
    [
        ("image", True),
        ("carousel", True),
        ("template", True),
        ("script", False),
        ("clip", False),
        ("video", False),
    ],  # fmt: skip
)
def test_only_what_takes_the_design_waits(category: str, gated: bool) -> None:
    state = CreativeState()
    state.one_notice = True
    state.choose_category("image" if category != "image" else "script")
    state.choose_category(category)
    assert (state.style_gate_view == "reading") is gated


def test_with_the_switch_off_there_is_nothing_to_read() -> None:
    state = _image(on=False)
    assert state.style_gate_token == state.style_gate_view == ""
    state.open_variations()
    assert state.style_gate_token == state.style_gate_view == ""


async def test_picking_reads_and_nothing_moves_until_the_next_pick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch)
    state = _image()
    assert state.style_gate_view == "reading"  # the form never appears to go away
    await _read(state, monkeypatch, 0)
    assert state.style_gate_view == ""
    state.brief_topic = "Arepas"
    state.go_to_view(str(len(state.gen_views) - 1))
    assert state.style_gate_view == ""  # options ready meanwhile: the screen stays
    state.choose_category("script")
    state.choose_category("image")
    assert state.style_gate_view == "reading"
    await _read(state, monkeypatch, 4)
    assert state.style_gate_view == "blocked"
    assert state.style_gate_text.startswith("Ya tienes 4 opciones listas.")
    assert state.style_gate_kept and not state.style_gate_carousel
    state.style_gate_options = 1
    assert state.style_gate_text.startswith("Ya tienes una opción lista.")


async def test_variations_and_carousels_say_so(monkeypatch: pytest.MonkeyPatch) -> None:
    _session(monkeypatch)
    state = _image()
    state.choose_category("carousel")
    await _read(state, monkeypatch, 2)
    assert state.style_gate_view == "blocked" and state.style_gate_carousel
    state.open_variations()
    assert state.style_gate_view == "reading"
    await _read(state, monkeypatch, 2)
    assert state.style_gate_view == "blocked" and not state.style_gate_carousel
    state.open_create_options()  # «Hacer un video o un guion»
    assert state.gen_mode == "create" and state.create_options_open


async def test_a_refused_crear_shows_the_block_and_keeps_what_was_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch)

    def refuse(*_a: object, **_kw: object) -> None:
        raise StyleChoiceRequired(3)

    monkeypatch.setattr(module, "submit_brief", refuse)
    state = _image()
    await _read(state, monkeypatch, 0)
    state.brief_topic = "La smash doble"
    state.go_to_view(str(len(state.gen_views) - 1))
    monkeypatch.setattr(CreativeState, "_form_problem", lambda self: "")
    events = await _press_crear(state)
    assert state.style_gate_view == "blocked"
    assert any("q-style-gate" in str(event) for event in events)  # the focus goes to it
    assert not state.create_error and not state.is_submitting
    assert state.generator_view != "result" and state.brief_topic == "La smash doble"


@pytest.mark.parametrize("variations", [False, True])
def test_choosing_carries_the_way_back(variations: bool) -> None:
    state = _image()
    if variations:
        state.open_variations()
    state.brief_topic = "Arepas"
    event = state.choose_style_first()
    assert state.create_resume_pending
    wanted = "modo%3Dvariaciones" if variations else "paso%3D1"
    assert "/brand/kit/estilo?volver=" in str(event) and wanted in str(event)


async def test_the_way_back_and_the_new_visit_read_again(monkeypatch: pytest.MonkeyPatch) -> None:
    _session(monkeypatch)
    state = _image()
    await _read(state, monkeypatch, 4)
    state._back_to_form()
    assert state.style_gate_view == "reading"
    await _read(state, monkeypatch, 0)
    assert state.style_gate_view == ""


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("brief_topic", "Arepas"),
        ("ad_scene_prompt", "Sobre la mesa"),
        ("selected_product_id", "p1"),
        ("clip_images", [{"key": "k"}]),
        ("media_product_keys", ["k"]),
        ("media_background_key", "k"),
        ("carousel_slides", [{"source": "generated", "scene": "Arepas"}]),
        ("carousel_slides", [{"source": "generated", "photo_key": "k"}]),
        ("carousel_slides", [{"source": "existing", "key": "k"}]),
    ],
)
def test_anything_the_owner_put_is_said_to_be_kept(name: str, value: object) -> None:
    state = _image()
    assert not state.style_gate_kept
    setattr(state, name, value)
    assert state.style_gate_kept


@pytest.mark.parametrize("written", ["", "Sobre la mesa"])
def test_leaving_keeps_the_same_things_as_going_to_choose(written: str) -> None:
    state = _image()
    state.ad_scene_prompt = written
    state.save_for_later()
    assert state.create_resume_pending is bool(written)
    state.choose_style_first()
    assert state.create_resume_pending is bool(written)


@pytest.mark.parametrize("on", [True, False])
def test_choosing_carousel_alone_leaves_nothing_to_resume(on: bool) -> None:
    state = _image(on=on)
    state.choose_category("carousel")
    assert state.carousel_slides  # the three empty ones
    state.save_for_later()
    assert not state.create_resume_pending
    state.set_slide_field(0, "scene", "Sobre la mesa")
    state.save_for_later()
    assert state.create_resume_pending


def test_the_other_formats_show_the_list_from_its_start() -> None:
    state = _image()
    event = state.open_other_formats()
    assert state.create_options_open and "block: 'start'" in str(event)


def test_the_months_card_comes_back_to_the_week() -> None:
    from . import brand_style_choice_vm as vm

    assert vm.back_label(vm.WEEK_ROUTE) == "Tu semana"
    assert "volver=%2Fplanner" in vm.screen_href(vm.WEEK_ROUTE)


async def test_a_session_that_cannot_be_read_shows_the_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def down(self: CreativeState) -> None:
        raise RuntimeError("database down")

    monkeypatch.setattr(CreativeState, "_session_ids", down)
    state = _image()
    await CreativeState.read_style_gate.fn(_Proxy(state))
    assert state.style_gate_view == ""


def test_a_refusal_is_shown_even_if_the_switch_went_on_after_the_page_loaded() -> None:
    state = _image(on=False)
    state.refuse_style(2)
    assert state.style_gate_view == "blocked"
