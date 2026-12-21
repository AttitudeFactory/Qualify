"""m-25017286 «Usar mi foto»: the switch is offered for an advertising image with exactly one
photo while the image layer is on, and turns the brief into `own_photo` with no background."""

from __future__ import annotations

import pytest

from .creative_state import CreativeState


@pytest.fixture
def layer_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")


def _flyer(*photos: str) -> CreativeState:
    state = CreativeState()
    state.brief_kind = "static_flyer"
    state.set_ad_scene_prompt("Mi shawarma en la barra")
    state.media_product_keys = list(photos)
    return state


@pytest.mark.usefixtures("layer_on")
def test_one_photo_offers_it_and_sends_own_photo_without_background() -> None:
    state = _flyer("uploads/t/vaso.png")
    state.media_background_key = "uploads/t/bar.jpg"
    assert state.own_photo_offered and not state.own_photo_on
    assert state._media_inputs()["ad_mode"] == "both"
    state.set_ad_own_photo(True)
    media = state._media_inputs()
    assert media["ad_mode"] == "own_photo" and media["background_key"] is None
    assert media["product_keys"] == ["uploads/t/vaso.png"]


@pytest.mark.usefixtures("layer_on")
def test_two_photos_or_another_kind_never_send_it() -> None:
    state = _flyer("uploads/t/a.png", "uploads/t/b.png")
    state.set_ad_own_photo(True)
    assert not state.own_photo_offered and state._media_inputs()["ad_mode"] == "product"
    state.media_product_keys = []
    assert not state.own_photo_offered and state._media_inputs()["ad_mode"] == "scene"


def test_with_the_layer_off_it_is_not_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUALIFY_IMAGE_LAYER", raising=False)
    monkeypatch.delenv("QUALIFY_IMAGE_LAYER_TENANTS", raising=False)
    state = _flyer("uploads/t/vaso.png")
    state.set_ad_own_photo(True)
    assert not state.own_photo_offered and state._media_inputs()["ad_mode"] == "product"


def test_the_switch_says_what_it_does() -> None:
    from .content_generator import _own_photo_switch

    rendered = str(_own_photo_switch().render())
    assert "Usar mi foto" in rendered
    assert "Pondremos el texto sobre tu foto, sin cambiarla. No gasta creaciones." in rendered


def test_it_is_offered_only_where_the_layer_is_on_for_this_business(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import uuid4

    monkeypatch.delenv("QUALIFY_IMAGE_LAYER", raising=False)
    mine, other = uuid4(), uuid4()
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER_TENANTS", str(other))
    state = _flyer("uploads/t/vaso.png")
    state._create_loaded_identity = (str(mine), str(uuid4()), "s")
    assert not state.own_photo_offered  # the pilot is another business: never refused later
    state._create_loaded_identity = (str(other), str(uuid4()), "s")
    assert state.own_photo_offered


@pytest.mark.usefixtures("layer_on")
def test_two_photos_say_how_to_get_it() -> None:
    from .content_generator import OWN_PHOTO_ONE_TEXT, _own_photo_lead

    state = _flyer("uploads/t/a.png", "uploads/t/b.png")
    assert state.own_photo_needs_one and not state.own_photo_offered
    assert OWN_PHOTO_ONE_TEXT == "Para usarla tal cual, deja solo una foto."
    assert OWN_PHOTO_ONE_TEXT in str(_own_photo_lead().render())


@pytest.mark.usefixtures("layer_on")
def test_it_uses_no_creation_even_with_none_left() -> None:
    state = _flyer("uploads/t/vaso.png")
    state.creations_left, state.creations_quota = 0, 30
    assert state._creations_price().weight == 1
    state.set_ad_own_photo(True)
    price = state._creations_price()
    assert price is not None and price.weight == 0 and price.videos == 0
    assert state._creations_problem() == ""


def test_the_topic_says_what_goes_on_the_photo() -> None:
    import json

    from .content_generator import _section_topic

    rendered = str(_section_topic().render())
    for text in (
        "¿Qué dice tu publicación?",
        "Escribe lo que va encima de tu foto: el producto, la promoción o cómo pedir. "
        "Tu foto queda igual.",
        "Ej.: Shawarma mixto + bebida, solo este viernes. Pide por WhatsApp.",
    ):
        escaped = json.dumps(text)[1:-1]
        assert text in rendered or escaped.replace("\\", "\\\\") in rendered, text
