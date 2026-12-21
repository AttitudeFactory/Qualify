"""m-25143472 (PR A, point 5 of the review): every source of «Mostrar a la IA» shows
each chosen file's NUMBER — the order it will land in on the track — with
`choice_card_number`: the Galería (CM-5's `choice_grid`), Pinterest and the videos of
Inspiración. The other uses of those pieces draw exactly as before. Offline."""

from __future__ import annotations

import pytest
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import clip_editor_vm
from .catalog_choose_page import choice_grid
from .catalog_choose_state import CatalogChooseState
from .catalog_choose_vm import ChoiceVM
from .content_generator import _inspiration_search
from .creative_state import CreativeState
from .gen_gallery_pick_page import gallery_tab
from .gen_gallery_pick_state import GenGalleryPickState
from .pinterest_ui import pinterest_picker
from .test_clip_refs_sources_state import _PIN, _PIN_SOURCE, _open
from .test_clip_refs_state import _TENANT, _with_part

_NUMBER = "q-choice-card-number"


@pytest.fixture
def ai_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")


def test_the_galeria_numbers_only_in_mostrar_a_la_ia() -> None:
    # every other use of CM-5's grid draws exactly as before: its own badge, no disc
    plain = str(choice_grid(CatalogChooseState.business))  # type: ignore[attr-defined]
    assert _NUMBER not in plain
    assert str(choice_grid(CatalogChooseState.business, numbers=None)) == plain  # type: ignore[attr-defined]
    assert _NUMBER not in str(gallery_tab())
    assert _NUMBER not in str(gallery_tab(inline="clip"))
    assert _NUMBER in str(gallery_tab(inline="ref_photo"))
    assert _NUMBER in str(gallery_tab(inline="ref_video"))


def test_inspirations_videos_wear_their_number_like_its_photos() -> None:
    assert _NUMBER in str(_inspiration_search("ref_video", False))
    assert _NUMBER in str(_inspiration_search("ref_photo", True))
    assert _NUMBER not in str(_inspiration_search("clip_videos", False))
    assert _NUMBER not in str(_inspiration_search("clip_images", True))


def test_a_chosen_pin_wears_its_number_and_its_button_is_pressed() -> None:
    shown = str(pinterest_picker("ref_photo"))
    assert _NUMBER in shown and "aria-pressed" in shown.replace("ariaPressed", "aria-pressed")
    other = str(pinterest_picker("clip_images"))
    assert _NUMBER not in other


@pytest.mark.usefixtures("ai_on")
def test_the_pins_number_is_its_place_in_the_whole_choice() -> None:
    state, _part = _with_part()
    _open(state)
    CreativeState.add_clip_ref_key.fn(state, state.catalog_items[0]["photo_keys"].split()[0])
    assert state._apply_pinterest_reference(
        _PIN, "Pinterest · Idea", dict(_PIN_SOURCE), target="ref_photo"
    )
    assert state.clip_ref_pin_numbers == {"112233": "2"}


@pytest.mark.usefixtures("ai_on")
def test_the_galerias_held_tiles_take_the_numbers_of_the_whole_choice() -> None:
    state, _part = _with_part()
    _open(state)
    product = state.catalog_items[0]["photo_keys"].split()[0]
    copied = f"t/{_TENANT}/gallery/m1/foto.jpg"
    CreativeState.add_clip_ref_key.fn(state, product)  # number 1, from another source
    state.clip_ref_pending = [
        *state.clip_ref_pending,
        {
            "key": copied,
            "kind": "photo",
            "origin": "gallery",
            "source_id": "",
            "name": "Local",
            "thumb": "",
            "source": "gallery",
        },
    ]
    gallery = GenGalleryPickState()
    tile = ChoiceVM(token="n:1", media_type="image", thumb="", video="", duration="", label="L")
    gallery._business = [tile]
    gallery._copied = {"n:1": copied}
    gallery._sync_held(state, "ref_photo")
    assert gallery.held == ["n:1"] and gallery.held_numbers == {"n:1": "2"}
    gallery._sync_held(state, "clip")  # anywhere else: no numbers
    assert gallery.held_numbers == {}
