"""m-25143472 (PR A): the new sources of «Mostrar a la IA» — the state. Several chosen
from several sources, «Agregar N fotos», the real origin in the brief (the server's
validator is the judge), a carousel opened, a Pin with its provenance, «Pasar a
referencias» and the `reference_not_for_video` cards. `CreativeState` standalone,
handlers through `.fn`; offline: nothing is created, read from a vendor or paid."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from qualify_api.creative.video_pipeline import ai_parts as contract_ai
from qualify_api.creative.video_pipeline import validate_brief_recipe

from . import clip_editor_vm
from . import clip_refs_vm as vm
from .creative_provider import build_brief
from .creative_state import CreativeState
from .test_clip_refs_state import _BRAND, _ONE, _TENANT, _TWO, _add_part, _state, _with_part

_PRODUCT = "b0000000-0000-4000-8000-000000000002"
_P1 = f"uploads/{_TENANT}/catalog/arepa1.jpg"
_P2 = f"uploads/{_TENANT}/catalog/arepa2.jpg"
_STOCK = f"t/{_TENANT}/stock/pixabay/987654/0123456789abcdef.jpg"
_STOCK_TWO = f"t/{_TENANT}/stock/pixabay/24680/fedcba9876543210.jpg"
_PIN = f"uploads/{_TENANT}/pinterest/idea.jpg"
_PIN_SOURCE = {
    "image_key": _PIN,
    "pin_id": "112233",
    "board_id": "445566",
    "url": "https://www.pinterest.com/pin/112233/",
    "board_owner": "",
    "import_version": "1",
}


@pytest.fixture
def ai_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")


@pytest.fixture
def ai_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)


def _open(state: CreativeState) -> None:
    state.catalog_items = [
        {"id": _PRODUCT, "name": "Arepa", "photo_keys": f"{_P1}\n{_P2}", "video_keys": ""}
    ]
    state.clip_edit_playhead = 3.0
    CreativeState.open_clip_flow.fn(state, clip_editor_vm.FLOW_REF)


def _stock_listed(state: CreativeState, key: str = _STOCK) -> None:
    """An «Inspiración» hit this session imported (as `use_inspiration_hit` leaves it)."""
    state._inspiration_files = {
        **state._inspiration_files,
        key: {"name": "Inspiración · Ana", "media": "image"},
    }


def _brief_refs(state: CreativeState) -> list[Any]:
    brief = build_brief(_BRAND, **state._generator_form())  # type: ignore[arg-type]
    assert validate_brief_recipe(brief, tenant_id=_TENANT) == ()
    return list(brief.media.clip_references)


# -- the tab -------------------------------------------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_the_tab_opens_the_last_source_and_offers_only_the_kinds() -> None:
    state, _part = _with_part()
    _open(state)
    assert state.clip_ref_source == "products"  # first time, with a catalog
    assert state.clip_ref_sources_offered == list(vm.SOURCES)
    assert state.clip_ref_where_many.startswith("Van debajo de la parte con IA 1")
    CreativeState.set_clip_ref_source.fn(state, "stock")
    _stock_listed(state)
    state._pick("ref_photo", "inspiration", _STOCK)  # used: it opens next time
    CreativeState.set_clip_ref_source.fn(state, "")  # closed
    assert state.clip_ref_source == ""
    CreativeState.done_clip_block.fn(state)
    _open(state)
    assert state.clip_ref_source == "stock"
    CreativeState.set_clip_ref_kind.fn(state, "video")
    assert "pinterest" not in state.clip_ref_sources_offered
    assert "products" not in state.clip_ref_sources_offered  # no product has a video
    CreativeState.set_clip_ref_kind.fn(state, "audio")
    assert state.clip_ref_sources_offered == ["phone", "pieces"]  # PR B: and the sounds
    assert state.clip_ref_source == "phone"


@pytest.mark.usefixtures("ai_off")
def test_with_the_switch_off_nothing_is_offered() -> None:
    state = _state()
    assert state.clip_ref_sources_offered == [] and state.clip_media_to_refs is False
    assert state.clip_nfv_cards == [] and state.clip_movable_refs == []


# -- several at once ---------------------------------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_the_choice_stays_across_sources_and_is_let_go_when_the_kind_changes() -> None:
    state, _part = _with_part()
    _open(state)
    CreativeState.add_clip_ref_key.fn(state, _P1)
    CreativeState.add_clip_ref_key.fn(state, _P2)
    CreativeState.set_clip_ref_source.fn(state, "stock")
    _stock_listed(state)
    state._pick("ref_photo", "inspiration", _STOCK)
    assert state.clip_ref_numbers == {_P1: "1", _P2: "2", _STOCK: "3"}
    assert [p["origin"] for p in state.clip_ref_pending] == ["owner", "owner", "stock"]
    assert state.clip_ref_foot["button"] == "Agregar 3 fotos"
    assert state.clip_ref_foot["guide"] == "1"  # «Solo para guiar a la IA…»
    assert state.clip_refs == []  # nothing on the tracks yet
    CreativeState.set_clip_ref_kind.fn(state, "video")
    assert state.clip_ref_pending == []
    assert state.clip_ref_tab_note == "Soltamos las 3 fotos que habías elegido."


@pytest.mark.usefixtures("ai_on")
def test_adding_puts_each_chosen_one_under_the_part_in_order_with_its_origin() -> None:
    state, _part = _with_part()
    _open(state)
    CreativeState.add_clip_ref_key.fn(state, _P2)
    _stock_listed(state)
    state._pick("ref_photo", "inspiration", _STOCK)
    CreativeState.add_clip_ref_key.fn(state, _P1)
    CreativeState.add_clip_ref_pending.fn(state)
    assert [(i["keys"][0], i["start"], i["end"], i["row"]) for i in state.clip_refs] == [
        (_P2, 2.0, 7.0, 0),
        (_STOCK, 2.0, 7.0, 1),
        (_P1, 2.0, 7.0, 2),
    ]
    assert state.clip_edit_notice == "Agregaste 3 fotos de referencia a la parte con IA 1."
    assert state.clip_ref_pending == [] and state.clip_tl_flow == ""
    refs = _brief_refs(state)
    assert [(r.key, r.origin, r.source_id) for r in refs] == [
        (_P2, "owner", None),
        (_STOCK, "stock", "987654"),
        (_P1, "owner", None),
    ]
    rows = [r for r in state._clip_tl_rows() if vm.is_ref(r["id"])]
    assert [r["ref_tag"] for r in rows] == ["", "De Inspiración", ""]


@pytest.mark.usefixtures("ai_on")
def test_the_cap_discounts_what_is_under_counting_each_key_once() -> None:
    state, _part = _with_part()
    cap = contract_ai.reference_caps()["photo"]
    keys = [f"uploads/{_TENANT}/ref/p{n}.png" for n in range(cap - 2)]
    items: list[dict[str, Any]] = []
    for key in [*keys, keys[0]]:  # the first one twice, on another row
        items.append(vm.new_item(items, "photo", [key], 2.0, 7.0))
    state.clip_refs = items
    state._clip_ref_spans = state._clip_ai_span_map()
    _open(state)
    assert state._clip_ref_left("photo") == 2
    CreativeState.add_clip_ref_key.fn(state, keys[1])  # not a product: refused
    assert state.clip_ref_pending == []
    CreativeState.add_clip_ref_key.fn(state, _P1)
    CreativeState.add_clip_ref_key.fn(state, _P2)
    assert state.clip_ref_full
    assert state.clip_ref_foot["status"] == "2 fotos elegidas. Ya no caben más en esta parte."
    assert state.clip_ref_foot["cap"] == vm.cap_reached_line("photo", cap, 1)
    _stock_listed(state)
    state._pick("ref_photo", "inspiration", _STOCK)  # past the cap: refused
    assert len(state.clip_ref_pending) == 2
    # UX review: the cap is said once, in the foot — never again in the tab's note
    assert state.clip_ref_tab_note == ""
    CreativeState.add_clip_ref_pending.fn(state)
    # cap + 1 blocks, cap files: the duplicate counted once, the part exactly full
    assert len(state.clip_refs) == cap + 1
    assert len({k for i in state.clip_refs for k in i["keys"]}) == cap
    assert state._clip_ref_left("photo") == 0
    assert state._clip_refs_over() == []


@pytest.mark.usefixtures("ai_on")
def test_a_file_already_under_the_part_says_it_is_there() -> None:
    state, _part = _with_part()
    _open(state)
    CreativeState.add_clip_ref_key.fn(state, _P1)
    CreativeState.add_clip_ref_pending.fn(state)
    _open(state)
    assert state.clip_ref_held == [_P1]  # its tile: «Ya está», drawn off
    CreativeState.add_clip_ref_key.fn(state, _P1)
    assert state.clip_ref_pending == []
    assert state.clip_ref_tab_note == "Esa foto ya está debajo de la parte con IA 1."


@pytest.mark.usefixtures("ai_on")
def test_a_carousel_opens_and_several_of_its_photos_are_chosen() -> None:
    state, _part = _with_part()
    covers = [f"uploads/{_TENANT}/pieces/c{n}.jpg" for n in range(3)]
    state.piece_items = [
        {"piece": "p1", "key": k, "media_type": "image", "position": str(n), "label": "Combo"}
        for n, k in enumerate(covers)
    ]
    _open(state)
    CreativeState.set_clip_ref_source.fn(state, "pieces")
    (tile,) = state.clip_ref_piece_tiles
    assert (tile["carousel"], tile["count"]) == ("1", "3")
    CreativeState.pick_clip_ref_piece.fn(state, "p1")
    assert state.clip_ref_piece_open == "p1"
    assert state.clip_ref_piece_title == "Combo · carrusel de 3 fotos"
    CreativeState.pick_clip_ref_piece_file.fn(state, covers[2])
    CreativeState.pick_clip_ref_piece_file.fn(state, covers[0])
    assert state.clip_ref_numbers == {covers[2]: "1", covers[0]: "2"}
    assert state.clip_ref_piece_tiles[0]["chosen"] == "2"
    CreativeState.add_clip_ref_pending.fn(state)
    refs = _brief_refs(state)
    assert [(r.key, r.origin, r.source_id) for r in refs] == [
        (covers[2], "piece", "p1"),
        (covers[0], "piece", "p1"),
    ]


@pytest.mark.usefixtures("ai_on")
def test_a_pin_is_chosen_with_its_provenance_and_the_brief_names_it() -> None:
    state, _part = _with_part()
    _open(state)
    assert state._pinterest_intent("ref_photo") != ()
    assert state._apply_pinterest_reference(
        _PIN, "Pinterest · Idea", dict(_PIN_SOURCE), target="ref_photo"
    )
    (pick,) = state.clip_ref_pending
    assert (pick["origin"], pick["source_id"]) == ("pinterest", "112233")
    assert state.source_pins == [_PIN_SOURCE]
    CreativeState.add_clip_ref_pending.fn(state)
    assert state.source_pins == [_PIN_SOURCE]  # kept while the reference is there
    media = state._clip_edit_media()
    assert media["source_pins"] == [_PIN_SOURCE]
    (ref,) = _brief_refs(state)
    assert (ref.origin, ref.source_id) == ("pinterest", "112233")
    rows = [r for r in state._clip_tl_rows() if vm.is_ref(r["id"])]
    assert rows[0]["ref_tag"] == "De Pinterest"
    state.clip_edit_block = rows[0]["id"]
    assert state.clip_ref_chosen["copy"] == ""  # never «Usar también en el video»
    assert state.clip_ref_chosen["foreign"].startswith("Es de Pinterest")


# -- «Pasar a referencias» and `reference_not_for_video` ----------------------------------


def _with_stock_block() -> tuple[CreativeState, str]:
    """Photo 0-2, «Parte con IA 1» 2-7, then a STOCK photo 7-9 marked as the owner's
    (an upload): the server refuses it by its key."""
    state = _state()
    state.clip_images = [
        state.clip_images[0],
        {"key": _STOCK, "name": "stock.jpg", "source": "upload", "role": "product"},
    ]
    state.clip_sequence = [_ONE, _STOCK]
    return state, _add_part(state, 0.5)


@pytest.mark.usefixtures("ai_on")
def test_a_stock_copy_marked_as_the_owners_is_amber_and_stops_siguiente() -> None:
    state, _part = _with_stock_block()
    row = next(r for r in state._clip_tl_rows() if r["id"] == _STOCK)
    assert (row["warn"], row["nfv"]) == ("1", "stock")
    (card,) = state.clip_nfv_cards
    assert card["text"] == vm.nfv_card("photo", 3, "stock", ai_parts=True)
    assert card["see"] == "Ver la foto 3" and card["move"] == "1"
    foot = "La foto 3 es de Inspiración y no puede ir en tu video."
    assert state._clip_ai_missing() == foot
    assert state._clip_edit_problem() == (foot, "warn")
    # the server agrees: it refuses that block by its key
    brief = build_brief(_BRAND, **state._generator_form())  # type: ignore[arg-type]
    problems = validate_brief_recipe(brief, tenant_id=_TENANT)
    assert ("reference_not_for_video", "segments[2].key") in [(p.code, p.field) for p in problems]


@pytest.mark.usefixtures("ai_on")
def test_pass_to_references_moves_the_block_under_the_nearest_part_with_its_length() -> None:
    state, _part = _with_stock_block()
    state.clip_edit_block = _STOCK
    chosen = state.clip_nfv_chosen
    assert chosen["move"] == "1" and "parte con IA 1" in chosen["move_help"]
    CreativeState.move_clip_block_to_refs.fn(state, "")
    # moved, never copied
    assert _STOCK not in [i["key"] for i in state.clip_images]
    assert _STOCK not in [str(m["key"]) for m in state._clip_tl_media()]
    (item,) = state.clip_refs
    assert (item["keys"], item["origin"], item["start"], item["end"]) == (
        [_STOCK],
        "stock",
        2.0,
        7.0,  # mockup 03 B: under part 1 (2-7), as long as the part
    )
    assert state.clip_edit_notice.startswith(
        "Pasamos la foto 3 a «Fotos de referencia», debajo de la parte con IA 1."
    )
    assert state.clip_nfv_cards == [] and state._clip_ai_missing() == ""
    (ref,) = _brief_refs(state)
    assert (ref.origin, ref.source_id) == ("stock", "987654")


@pytest.mark.usefixtures("ai_on")
def test_without_ai_parts_the_card_only_says_how_to_fix_it() -> None:
    state = _state()
    state.clip_images = [
        state.clip_images[0],
        {"key": _STOCK, "name": "stock.jpg", "source": "upload", "role": "product"},
    ]
    state.clip_sequence = [_ONE, _STOCK]
    (card,) = state.clip_nfv_cards
    assert card["text"] == vm.nfv_card("photo", 2, "stock", ai_parts=False)
    assert card["move"] == ""
    state.clip_edit_block = _STOCK
    assert state.clip_nfv_chosen["move"] == ""
    assert (
        state.clip_nfv_chosen["hint"] == "Para que la IA la mire, primero agrega una parte con IA."
    )
    assert CreativeState.move_clip_block_to_refs.fn(state, _STOCK) == []
    assert _STOCK in [i["key"] for i in state.clip_images]


@pytest.mark.usefixtures("ai_on")
def test_an_inspiration_tile_passes_to_the_references_with_not_in_videos_variant() -> None:
    state, _part = _with_part()
    state.clip_images = [
        *state.clip_images,
        {"key": _STOCK_TWO, "name": "Inspiración · Ana", "source": "inspiration", "role": "style"},
    ]
    (tile,) = state.clip_movable_refs
    assert tile["tag"] == "Inspiración: solo para la IA" and tile["kind"] == "photo"
    words, _tone = state._clip_edit_problem()
    assert words == clip_editor_vm.NOT_IN_VIDEO_AI
    CreativeState.move_clip_media_to_refs.fn(state, _STOCK_TWO)
    assert _STOCK_TWO not in [i["key"] for i in state.clip_images]
    (item,) = state.clip_refs
    assert (item["origin"], item["start"], item["end"]) == ("stock", 2.0, 7.0)
    assert state.clip_movable_refs == []


@pytest.mark.usefixtures("ai_on")
def test_foto_o_video_with_ai_parts_offers_no_inspiration_and_leads_to_the_tracks() -> None:
    state, _part = _with_part()
    assert "inspiration" not in state._clip_source_tabs()
    assert state.clip_media_to_refs
    state.clip_ref_kind = "video"
    CreativeState.open_clip_refs_inspiration.fn(state)
    assert state.clip_tl_flow == clip_editor_vm.FLOW_REF
    assert (state.clip_ref_kind, state.clip_ref_source) == ("photo", "stock")


# -- the reviews of c677852b ---------------------------------------------------------------

_STOCK_VIDEO = f"t/{_TENANT}/stock/pixabay/55501/fedcba9876543210.mp4"


class _File:
    def __init__(self, name: str) -> None:
        self.name = name


def _fill_part(state: CreativeState) -> int:
    """The part's photo cap, all taken."""
    cap = contract_ai.reference_caps()["photo"]
    items: list[dict[str, Any]] = []
    for n in range(cap):
        items.append(vm.new_item(items, "photo", [f"uploads/{_TENANT}/ref/p{n}.png"], 2.0, 7.0))
    state.clip_refs = items
    state._clip_ref_spans = state._clip_ai_span_map()
    return cap


@pytest.mark.usefixtures("ai_on")
def test_the_phone_takes_several_and_shows_them_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    stored: list[str] = []

    async def save(self: CreativeState, files: list[Any]) -> list[tuple[str, str]]:
        stored.extend(f.name for f in files)
        return [(f"uploads/{_TENANT}/clip/{f.name}", f.name) for f in files]

    monkeypatch.setattr(CreativeState, "_save_uploads", save)
    state, _part = _with_part()
    _open(state)
    cap = contract_ai.reference_caps()["photo"]
    assert state.clip_ref_upload_room == cap
    assert state.clip_ref_foot["status"] == (
        f"Elige una o varias. Caben {cap} fotos más en la parte con IA 1."
    )
    files = [_File(f"f{n}.png") for n in range(cap + 2)]
    asyncio.run(CreativeState.handle_clip_ref_uploads.fn(state, files))
    assert len(stored) == cap  # never more than still fits
    picks = state.clip_ref_phone_picks
    assert [p["key"] for p in picks][:2] == [
        f"uploads/{_TENANT}/clip/f0.png",
        f"uploads/{_TENANT}/clip/f1.png",
    ]
    assert state.clip_ref_numbers[picks[1]["key"]] == "2"
    CreativeState.drop_clip_ref_pick.fn(state, picks[0]["key"])
    assert state.clip_ref_numbers[picks[1]["key"]] == "1"
    assert vm.UPLOAD_MANY_LABELS["photo"] == "Subir fotos"


@pytest.mark.usefixtures("ai_on")
def test_inspiration_refuses_before_importing(monkeypatch: pytest.MonkeyPatch) -> None:
    from . import creative_state as module

    imported: list[str] = []

    def importer(*_a: Any, **_k: Any) -> dict[str, str]:
        imported.append("x")
        return {"key": _STOCK, "view": "", "author": "Ana"}

    monkeypatch.setattr(module, "import_stock_image", importer)
    state, _part = _with_part()
    _open(state)
    state._stock_items = {"pixabay:1": {"id": "pixabay:1"}}  # type: ignore[dict-item]
    # another kind shown: nothing is imported
    state.clip_ref_kind = "video"
    asyncio.run(CreativeState.use_inspiration_hit.fn(state, "ref_photo", "pixabay:1", "image"))
    # the part full: nothing is imported, the foot says why
    state.clip_ref_kind = "photo"
    cap = _fill_part(state)
    asyncio.run(CreativeState.use_inspiration_hit.fn(state, "ref_photo", "pixabay:1", "image"))
    assert imported == [] and state.inspiration_importing == ""
    assert state.clip_ref_foot["status"] == vm.cap_full("photo", 1, cap)


@pytest.mark.usefixtures("ai_off")
def test_with_the_switch_off_the_sources_do_not_open() -> None:
    state = _state()
    assert CreativeState.set_clip_ref_source.fn(state, "stock") == []
    assert state.clip_ref_source == ""


@pytest.mark.usefixtures("ai_on")
def test_audio_no_longer_keeps_a_source_open() -> None:
    state, _part = _with_part()
    _open(state)
    CreativeState.set_clip_ref_kind.fn(state, "audio")
    # PR B: two sources now (the phone and the publications), none forced open
    CreativeState.set_clip_ref_source.fn(state, "")
    assert state.clip_ref_source == ""


def _with_cut_stock_video() -> tuple[CreativeState, str]:
    """Photo, a STOCK video marked as the owner's cut in two pieces (3 s + 3 s), the
    other photo, then «Parte con IA 1» at the start."""
    state = _state()
    two = state.clip_images[1]["key"]
    state.clip_videos = [{"key": _STOCK_VIDEO, "name": "olas.mp4", "source": "upload"}]
    state.clip_sequence = [_ONE, _STOCK_VIDEO, two]
    state.clip_source_key = _STOCK_VIDEO
    state.clip_source_seconds = 12.0
    state.clip_cut_start, state.clip_cut_end = 0.0, 6.0
    state.clip_cut_pieces = [[0.0, 3.0, 1.0], [3.0, 6.0, 1.0]]
    return state, _add_part(state, 0.5)


@pytest.mark.usefixtures("ai_on")
def test_a_piece_of_a_cut_stock_video_moves_alone() -> None:
    state, _part = _with_cut_stock_video()
    ids = [str(m["id"]) for m in state._clip_tl_media() if m.get("key") == _STOCK_VIDEO]
    assert len(ids) == 2
    (card,) = state.clip_nfv_cards  # one card for the file, its two pieces
    assert card["id"] == ids[0] and card["kind"] == "video"
    CreativeState.move_clip_block_to_refs.fn(state, ids[1])
    # only the piece tapped left; the other stays (still refused: its card stays)
    left = [str(m["id"]) for m in state._clip_tl_media() if m.get("key") == _STOCK_VIDEO]
    assert left == [ids[0]]
    assert any(v["key"] == _STOCK_VIDEO for v in state.clip_videos)
    (item,) = state.clip_refs
    assert (item["kind"], item["origin"], item["keys"]) == ("video", "stock", [_STOCK_VIDEO])
    assert len(state.clip_nfv_cards) == 1
    assert "se corrió 3 s" in state.clip_edit_notice


@pytest.mark.usefixtures("ai_on")
def test_a_refused_move_takes_nothing_out() -> None:
    state, _part = _with_stock_block()
    cap = _fill_part(state)
    assert CreativeState.move_clip_block_to_refs.fn(state, _STOCK) == []
    assert _STOCK in [i["key"] for i in state.clip_images]
    assert len(state.clip_refs) == cap
    assert state.clip_edit_notice == vm.cap_full("photo", 1, cap)


@pytest.mark.usefixtures("ai_on")
def test_the_amber_block_says_its_source_and_only_guide_files_move() -> None:
    state, _part = _with_stock_block()
    row = next(r for r in state._clip_tl_rows() if r["id"] == _STOCK)
    assert row["label"] == "Foto 3 · Inspiración"
    assert row["name"].endswith(", es de Inspiración y no puede ir en tu video")
    state.clip_edit_block = _STOCK
    assert not state.clip_ref_copy_shown  # it is moved, never copied
    # a file marked «inspiration» whose key is not stock is not moved
    own = f"uploads/{_TENANT}/clip/mia.jpg"
    state.clip_images = [*state.clip_images, {"key": own, "name": "m", "source": "inspiration"}]
    assert own not in [t["key"] for t in state.clip_movable_refs]
    assert CreativeState.move_clip_media_to_refs.fn(state, own) == []
    assert own in [i["key"] for i in state.clip_images]


def _put_effect(state: CreativeState, effect_id: str, parts: list[str]) -> None:
    """«+ Efecto» on `parts` («¿En qué partes va?»), as the owner puts it."""
    CreativeState.open_clip_flow.fn(state, clip_editor_vm.FLOW_EFFECT)
    rows = [r["id"] for r in state.clip_effect_part_rows]
    # the wanted parts first (the last one marked is never let go)
    for block in [*(b for b in rows if b in parts), *(b for b in rows if b not in parts)]:
        if (block in parts) != (block in state.clip_effect_parts):
            CreativeState.toggle_clip_effect_part.fn(state, block)
    assert sorted(state.clip_effect_parts) == sorted(parts)
    CreativeState.add_clip_effect.fn(state, effect_id)


@pytest.mark.usefixtures("ai_on")
def test_a_whole_file_moved_takes_its_effect_and_the_next_ones_follow() -> None:
    """Code review: «Pasar a referencias» takes the file out as the bar's «Quitar» does —
    the effect on it goes (and the live line says so), the one after it follows."""
    state = _state()
    state.clip_images = [
        state.clip_images[0],
        {"key": _STOCK, "name": "stock.jpg", "source": "upload", "role": "product"},
        state.clip_images[1],
    ]
    state.clip_sequence = [_ONE, _STOCK, _TWO]
    _add_part(state, 0.5)  # photo 0-2, part 2-7, stock 7-9, photo 9-11
    _put_effect(state, "vapor_capa", [_STOCK])
    _put_effect(state, "brasas_capa", [_TWO])
    before = {u["effect_id"]: (u["start"], u["end"]) for u in state._clip_effect_resolved()}
    CreativeState.move_clip_block_to_refs.fn(state, _STOCK)
    after = {u["effect_id"]: (u["start"], u["end"]) for u in state._clip_effect_resolved()}
    assert "vapor_capa" not in after  # went with the block
    # the one after it moved up the block's 2 s
    assert after["brasas_capa"] == (
        before["brasas_capa"][0] - 2.0,
        before["brasas_capa"][1] - 2.0,
    )
    gone = clip_editor_vm.effects_gone_line(["Vapor"])
    assert gone and gone in state.clip_edit_notice
    assert state.clip_edit_notice.startswith("Pasamos la foto 3")


@pytest.mark.usefixtures("ai_on")
def test_a_piece_moved_leaves_the_effects_as_quitar_does_and_says_it() -> None:
    """A piece of the own video passed to the references: its effects end exactly as the
    bar's «Quitar» on that piece leaves them, and the live line carries the same words
    about what went."""
    moved, _part = _with_cut_stock_video()
    removed, _part2 = _with_cut_stock_video()
    for state in (moved, removed):
        ids = [str(m["id"]) for m in state._clip_tl_media() if m.get("key") == _STOCK_VIDEO]
        _put_effect(state, "vapor_capa", [ids[1]])
        _put_effect(state, "brasas_capa", [state.clip_images[1]["key"]])
    piece = ids[1]
    CreativeState.move_clip_block_to_refs.fn(moved, piece)
    removed.clip_edit_block = piece
    CreativeState.clip_block_action.fn(removed, clip_editor_vm.REMOVE)

    def spans(state: CreativeState) -> list[tuple[str, float, float]]:
        return sorted((u["effect_id"], u["start"], u["end"]) for u in state._clip_effect_resolved())

    assert spans(moved) == spans(removed)
    # what «Quitar» says after «Quitaste el video n.» is said after «Pasamos…» too
    said = removed.clip_edit_notice.partition(".")[2].strip()
    if said:
        assert moved.clip_edit_notice.endswith(said)


@pytest.mark.usefixtures("ai_on")
def test_with_the_group_folded_what_is_added_unfolds_its_part() -> None:
    """#897 (question 4) kept: with «Para la IA» folded, «Agregar N fotos» and «Pasar a
    referencias» unfold the part the references went under, so the chosen one shows."""
    state, part = _with_stock_block()
    # one reference already there, so the group can fold
    state.clip_refs = [vm.new_item([], "photo", [f"uploads/{_TENANT}/ref/ya.png"], 2.0, 7.0)]
    state._clip_ref_spans = state._clip_ai_span_map()
    CreativeState.toggle_clip_refs.fn(state)  # folded
    assert state._clip_refs_folded_for and state._clip_refs_open == []
    _open(state)
    CreativeState.add_clip_ref_key.fn(state, _P1)
    CreativeState.add_clip_ref_key.fn(state, _P2)
    CreativeState.add_clip_ref_pending.fn(state)
    assert len(state.clip_refs) == 3

    def shown() -> bool:
        # its part unfolded — with one part only, that unfolds the whole group (#897)
        return part in state._clip_refs_open or not state._clip_refs_folded_for

    assert shown()
    CreativeState.toggle_clip_refs.fn(state)  # folded again
    assert state._clip_refs_folded_for and not shown()
    CreativeState.move_clip_block_to_refs.fn(state, _STOCK)
    assert len(state.clip_refs) == 4 and shown()


@pytest.mark.usefixtures("ai_on")
def test_only_ai_note_goes_by_the_files_key() -> None:
    state, _part = _with_part()
    _open(state)
    # a stock key chosen as if it were the owner's: still only for the AI
    state.clip_ref_pending = [
        {
            "key": _STOCK,
            "kind": "photo",
            "origin": "owner",
            "source_id": "",
            "name": "",
            "thumb": "",
            "source": "upload",
        }
    ]
    assert state.clip_ref_foot["guide"] == "1"
