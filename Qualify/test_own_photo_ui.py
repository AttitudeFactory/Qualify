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
    assert "Pondremos el texto sobre tu foto, sin cambiarla." in rendered
