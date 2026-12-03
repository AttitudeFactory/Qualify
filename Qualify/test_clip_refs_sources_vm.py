"""m-25143472 (PR A): the new sources of «Mostrar a la IA» in the pure view model —
the sources by kind, several at once up to the cap, the real origin sent to the brief,
what only guides the AI inside the video and «Pasar a referencias». Offline and pure:
the contract's own functions are the judge, nothing is read or paid."""

from __future__ import annotations

from typing import Any

from qualify_api.creative.video_pipeline import ai_parts as contract_ai
from qualify_creative.schemas import SourceSegment

from . import clip_editor_vm
from . import clip_refs_vm as vm

_T = "a0000000-0000-4000-8000-000000000001"
_STOCK = f"t/{_T}/stock/pixabay/987654/0123456789abcdef.jpg"
_STOCK_VIDEO = f"t/{_T}/stock/pixabay/55501/fedcba9876543210.mp4"
_PIN = f"uploads/{_T}/pinterest/idea.jpg"
_PIN_SOURCE = {
    "image_key": _PIN,
    "pin_id": "112233",
    "board_id": "445566",
    "url": "https://www.pinterest.com/pin/112233/",
    "board_owner": "",
    "import_version": 1,
}
_SPAN = {"id": "ai:p1", "n": 1, "entry": 0, "start": 2.0, "end": 7.0}
#: the smallest timeline the brief reads: one own photo
_SEGMENTS = [{"key": f"uploads/{_T}/uno.jpg", "kind": "photo", "start_s": 0, "end_s": 2}]


def _k(name: str) -> str:
    return f"uploads/{_T}/{name}"


def _pick(key: str, kind: str = "photo", **extra: str) -> dict[str, str]:
    return {"key": key, "kind": kind, "origin": "owner", "source_id": "", "name": key, **extra}


# -- the sources by kind (§2.3, §2.4) --------------------------------------------------


def test_each_kind_shows_only_its_sources_in_the_signed_order() -> None:
    assert vm.sources_for("photo") == [
        "products",
        "phone",
        "pieces",
        "gallery",
        "stock",
        "pinterest",
    ]
    assert vm.sources_for("video") == ["products", "phone", "pieces", "gallery", "stock"]
    assert vm.sources_for("video", product_videos=False) == ["phone", "pieces", "gallery", "stock"]
    # PR B: «De tus publicaciones» is the sound of the pieces
    assert vm.sources_for("audio") == ["phone", "pieces"]
    assert [vm.SOURCE_TITLES[s] for s in vm.sources_for("photo")] == [
        "De tus productos",
        "De tu dispositivo",
        "De tus publicaciones",
        "De tu Galería",
        "Inspiración gratis",
        "De Pinterest",
    ]


def test_the_last_source_used_opens_and_else_the_first() -> None:
    assert vm.open_source("photo", "stock", has_catalog=True) == "stock"
    assert vm.open_source("photo", "", has_catalog=True) == "products"
    assert vm.open_source("photo", "", has_catalog=False) == "phone"
    # Pinterest is not a video's: the first one opens
    assert vm.open_source("video", "pinterest", has_catalog=True) == "products"
    assert vm.open_source("audio", "stock", has_catalog=True) == "phone"


# -- several at once, up to the cap (P2=B) -----------------------------------------------


def test_the_room_left_discounts_what_is_under_counting_each_key_once() -> None:
    items: list[dict[str, Any]] = []
    for key in ("a.png", "a.png", "b.png"):  # the same file twice on two rows
        items.append(vm.new_item(items, "photo", [_k(key)], 2.0, 7.0))
    # one outside the part does not count
    items.append(vm.new_item(items, "photo", [_k("c.png")], 0.0, 2.0))
    assert vm.held_keys(items, _SPAN, "photo", 12.0) == {_k("a.png"), _k("b.png")}
    assert vm.room_left(items, _SPAN, "photo", 12.0, 9) == 7
    assert vm.room_left(items, _SPAN, "video", 12.0, 3) == 3
    # the cap is the active model's, never a number written here
    caps = contract_ai.reference_caps()
    assert vm.room_left([], _SPAN, "photo", 12.0, caps["photo"]) == caps["photo"]


def test_choosing_stops_at_the_cap_and_refuses_what_is_already_under() -> None:
    pending, why = vm.toggle_pending([], _pick(_k("a.png")), room=2)
    pending, why = vm.toggle_pending(pending, _pick(_k("b.png")), room=2)
    assert why == "" and [p["key"] for p in pending] == [_k("a.png"), _k("b.png")]
    pending, why = vm.toggle_pending(pending, _pick(_k("c.png")), room=2)
    assert why == "cap" and len(pending) == 2
    _same, why = vm.toggle_pending(pending, _pick(_k("d.png")), room=5, held={_k("d.png")})
    assert why == "held"
    # let go: the numbers after it close up
    pending, why = vm.toggle_pending(pending, _pick(_k("a.png")), room=2)
    assert vm.pending_numbers(pending, "photo") == {_k("b.png"): "1"}
    assert vm.chosen_label("photo", "Combo Vecino", 2) == "Combo Vecino, elegida, número 2"


def test_the_choice_stays_across_sources_and_goes_when_the_kind_changes() -> None:
    pending = [
        _pick(_k("a.png"), origin="owner"),
        _pick(_STOCK, origin="stock"),
    ]
    kept, line = vm.keep_kind(pending, "photo")
    assert kept == pending and line == ""
    gone, line = vm.keep_kind(pending, "video")
    assert gone == [] and line == "Soltamos las 2 fotos que habías elegido."
    _gone, line = vm.keep_kind(pending[:1], "audio")
    assert line == "Soltamos la foto que habías elegido."


def test_the_foot_says_what_is_chosen_and_how_much_fits() -> None:
    assert vm.foot_line("photo", 0, 7, 1, 9) == (
        "Elige una o varias. Caben 7 fotos más en la parte con IA 1."
    )
    assert vm.foot_line("photo", 1, 7, 1, 9) == (
        "1 foto elegida. Caben 6 fotos más en la parte con IA 1."
    )
    assert vm.foot_line("photo", 2, 7, 1, 9) == (
        "2 fotos elegidas. Caben 5 fotos más en la parte con IA 1."
    )
    assert vm.foot_line("video", 3, 3, 2, 3) == "3 videos elegidos. Ya no caben más en esta parte."
    assert vm.foot_line("photo", 0, 0, 1, 9) == (
        "La parte con IA 1 ya tiene 9 fotos, lo más que usa la IA. Quita una para agregar otra."
    )
    assert vm.foot_button("photo", 0) == "Agregar"
    assert vm.foot_button("photo", 1) == "Agregar esta foto"
    assert vm.foot_button("video", 1) == "Agregar este video"
    assert vm.foot_button("photo", 3) == "Agregar 3 fotos"
    assert vm.cap_reached_line("photo", 9, 1) == (
        "Llegaste a 9 fotos, el máximo para la parte con IA 1. Para cambiar una, toca una "
        "elegida y suéltala."
    )
    assert vm.added_many_line("photo", 3, 1) == (
        "Agregaste 3 fotos de referencia a la parte con IA 1."
    )
    assert vm.added_many_line("photo", 1, 1) == (
        "Agregaste una foto de referencia a la parte con IA 1."
    )


def test_adding_puts_one_block_each_with_the_parts_length_stacked_in_order() -> None:
    held = [vm.new_item([], "photo", [_k("old.png")], 2.0, 7.0)]
    pending = [
        _pick(_k("a.png")),
        _pick(_STOCK, origin="stock"),
        _pick(_k("v.mp4"), kind="video"),  # another kind stays out
        _pick(_k("b.png"), origin="piece", source_id="piece-1"),
    ]
    items, uids = vm.add_pending(held, pending, "photo", _SPAN)
    new = [i for i in items if i["uid"] in uids]
    assert [i["keys"][0] for i in new] == [_k("a.png"), _STOCK, _k("b.png")]
    assert all((i["start"], i["end"]) == (2.0, 7.0) for i in new)
    assert [i["row"] for i in new] == [1, 2, 3]  # the first free rows, one under the other
    assert new[1]["origin"] == "stock" and new[2]["source_id"] == "piece-1"


# -- the origin on the screen and in the brief (#882) -----------------------------------


def test_the_brief_sends_each_references_real_origin_and_source() -> None:
    items: list[dict[str, Any]] = []
    for key, origin, source_id in (
        (_k("own.png"), "owner", ""),
        (_k("piece.png"), "piece", "piece-9"),
        (_k("gal.png"), "gallery", ""),
        (_STOCK, "stock", ""),
        (_PIN, "pinterest", "112233"),
        (_k("lost.png"), "piece", ""),  # a piece without its id goes as the owner's
    ):
        items.append(
            vm.new_item(items, "photo", [key], 2.0, 7.0, origin=origin, source_id=source_id)
        )
    refs = vm.brief_references(items, 12.0)
    assert [(r["origin"], r.get("source_id")) for r in refs] == [
        ("owner", None),
        ("piece", "piece-9"),
        ("gallery", None),
        ("stock", "987654"),  # only Pixabay's digits
        ("pinterest", "112233"),
        ("owner", None),
    ]
    pins = vm.brief_pins(items, [_PIN_SOURCE, {**_PIN_SOURCE, "image_key": "other"}], 12.0)
    assert pins == [_PIN_SOURCE]
    # the contract reads it: every origin coherent, the Pin named in source_pins
    brief = vm.brief_of(_SEGMENTS, [], refs, pins)
    assert [r.origin for r in brief.media.clip_references][3:5] == ["stock", "pinterest"]


def test_a_stock_copy_marked_as_the_owners_goes_as_stock() -> None:
    item = vm.new_item([], "photo", [_STOCK], 2.0, 7.0)  # origin owner
    (ref,) = vm.brief_references([item], 12.0)
    assert (ref["origin"], ref["source_id"]) == ("stock", "987654")
    vm.brief_of(_SEGMENTS, [], [ref])  # the server's validator takes it
    # and a key that is not stock never goes as stock
    other = vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0, origin="stock", source_id="1")
    assert vm.brief_references([other], 12.0)[0]["origin"] == "owner"


def test_inspiration_and_pinterest_wear_their_tag_and_never_go_in_the_video() -> None:
    items = [
        vm.new_item([], "photo", [_STOCK], 2.0, 7.0, origin="stock"),
        vm.new_item([], "photo", [_PIN], 2.0, 7.0, origin="pinterest", source_id="112233"),
        vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0),
    ]
    items = vm.restack(items, 12.0)
    plan = {"parts": [], "used_by": {i["uid"]: [1] for i in items}, "ignored": {}}
    rows = vm.rows(items, plan, 12.0)
    assert [r["ref_tag"] for r in rows] == ["De Inspiración", "De Pinterest", ""]
    assert "de Inspiración" in rows[0]["name"]
    panel = vm.panel(items[0], plan, 12.0)
    assert panel["copy"] == "" and panel["foreign"] == (
        "Es de Inspiración: solo sirve para guiar a la IA, por eso no puede ir en tu video."
    )
    assert vm.panel(items[2], plan, 12.0)["copy"] == "1"


def test_an_unused_inspiration_or_pinterest_reference_says_both() -> None:
    """Deivid (2026-11-30): its source AND that it is not used — «De Inspiración · No se
    usa» — in its tag and in its accessible name."""
    items = vm.restack(
        [
            vm.new_item([], "photo", [_STOCK], 2.0, 7.0, origin="stock"),
            vm.new_item([], "photo", [_PIN], 2.0, 7.0, origin="pinterest", source_id="112233"),
            vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0),
        ],
        12.0,
    )
    plan = {"parts": [], "used_by": {}, "ignored": {}}
    rows = vm.rows(items, plan, 12.0)
    assert [r["ref_tag"] for r in rows] == [
        "De Inspiración · No se usa",
        "De Pinterest · No se usa",
        "No se usa",
    ]
    assert "de Inspiración" in rows[0]["name"]
    assert "no está debajo de ninguna parte con IA" in rows[0]["name"]


def test_a_folded_row_says_which_references_only_guide_the_ai() -> None:
    """After #897: the folded group's short row names its Inspiración and Pinterest
    references, and each bubble carries its origin (`data-origin`)."""
    items = vm.restack(
        [
            vm.new_item([], "photo", [_STOCK], 2.0, 7.0, origin="stock"),
            vm.new_item([], "photo", [_PIN], 2.0, 7.0, origin="pinterest", source_id="112233"),
            vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0),
        ],
        12.0,
    )
    uids = [i["uid"] for i in items]
    plan = {
        "parts": [
            {
                "entry": 0,
                "n": 1,
                "start": 2.0,
                "end": 7.0,
                "mode": "reference",
                "uses": {"photo": uids, "video": [], "audio": []},
                "counts": {"photo": 3, "video": 0, "audio": 0},
                "over": {},
            }
        ],
        "used_by": {u: [1] for u in uids},
        "ignored": {},
    }
    rows, bubbles = vm.fold_rows(items, plan, 12.0, spans=[_SPAN])
    (row,) = rows
    assert "3 fotos, 1 de Inspiración y 1 de Pinterest" in row["name"]
    assert sorted(b["origin"] for b in bubbles[0]) == ["", "pinterest", "stock"]


def test_the_amber_block_names_its_source() -> None:
    row = {"label": "Foto 3", "name": "Foto 3 de 4, se ve 2 s"}
    assert vm.nfv_row(row, "stock") == {
        "label": "Foto 3 · Inspiración",
        "name": "Foto 3 de 4, se ve 2 s, es de Inspiración y no puede ir en tu video",
    }
    assert vm.nfv_row({"label": "Video 2", "name": "Video 2"}, "pinterest")["label"] == (
        "Video 2 · Pinterest"
    )


# -- what only guides the AI inside the video (P5, P7, P9) ------------------------------


def test_what_only_guides_the_ai_is_judged_by_its_key_as_the_server() -> None:
    assert vm.guide_only(_STOCK) == "stock"
    assert vm.guide_only(_PIN, {_PIN}) == "pinterest"
    assert vm.guide_only(_PIN) == ""  # without its Pin it is an ordinary file
    assert vm.guide_only(_k("a.png")) == ""


def test_the_blocks_refused_are_the_contracts_own_not_for_video_problems() -> None:
    segments = [
        {"kind": "photo", "key": _k("a.png"), "start_s": 0.0, "end_s": 2.0},
        # a stock copy marked as the owner's: refused by its key
        {"kind": "photo", "key": _STOCK, "start_s": 0.0, "end_s": 2.0},
        {"kind": "video", "key": _STOCK_VIDEO, "start_s": 0.0, "end_s": 4.0},
        {"kind": "photo", "key": _PIN, "start_s": 0.0, "end_s": 2.0},
    ]
    assert vm.not_for_video_blocks(segments, {_PIN}) == [1, 2, 3]
    typed = [SourceSegment.model_validate(s) for s in segments]
    media = vm._pins_media({_PIN})
    contract = contract_ai.not_for_video_problems(media, typed)
    assert [p.field for p in contract] == [f"segments[{at}].key" for at in (1, 2, 3)]


def test_the_card_names_the_block_its_track_and_its_source() -> None:
    assert vm.nfv_card("photo", 3, "stock", ai_parts=True) == (
        "La foto 3 de «Fotos y videos» es de Inspiración: solo sirve para guiar a la IA y no "
        "puede ir dentro de tu video. Pásala a «Fotos de referencia» o cámbiala por una foto "
        "tuya."
    )
    assert vm.nfv_card("video", 2, "stock", ai_parts=True) == (
        "El video 2 de «Fotos y videos» es de Inspiración: solo sirve para guiar a la IA y no "
        "puede ir dentro de tu video. Pásalo a «Videos de referencia» o cámbialo por un video "
        "tuyo."
    )
    assert vm.nfv_foot("photo", 3, "pinterest", ai_parts=True) == (
        "La foto 3 es de Pinterest y no puede ir en tu video."
    )
    assert vm.nfv_card("photo", 1, "pinterest", ai_parts=False) == (
        "La foto 1 es de Pinterest: solo sirve para guiar a la IA y no puede ir dentro de tu "
        "video. Quítala o cámbiala por una foto tuya."
    )
    assert vm.nfv_foot("video", 1, "stock", ai_parts=False) == vm.nfv_card(
        "video", 1, "stock", ai_parts=False
    )
    with_part = vm.nfv_panel("photo", "stock", n_part=1)
    assert with_part["move"] == "1" and with_part["move_help"] == (
        "La quita de tu video y la pone en «Fotos de referencia», debajo de la parte con IA 1. "
        "Gratis."
    )
    without = vm.nfv_panel("photo", "stock", n_part=0)
    assert without["move"] == "" and without["hint"] == (
        "Para que la IA la mire, primero agrega una parte con IA."
    )


def test_pass_to_references_lands_under_the_nearest_part_with_its_length() -> None:
    spans = [
        {"id": "ai:p1", "n": 1, "entry": 0, "start": 2.0, "end": 7.0},
        {"id": "ai:p2", "n": 2, "entry": 1, "start": 9.0, "end": 14.0},
    ]
    assert vm.nearest_span(spans, 0.0, 2.0)["id"] == "ai:p1"  # type: ignore[index]
    assert vm.nearest_span(spans, 7.0, 9.0)["id"] == "ai:p1"  # type: ignore[index]
    assert vm.nearest_span(spans, 14.0, 16.0)["id"] == "ai:p2"  # type: ignore[index]
    assert vm.nearest_span([], 0.0, 2.0) is None
    # mockup 03 B: as long as the AI part, whatever the block lasted
    assert vm.landing(spans[0]) == (2.0, 7.0)
    assert vm.landing(spans[1]) == (9.0, 14.0)
    # code review: a stock key without digits keeps its own id, never «0»
    assert vm.stock_digits(f"t/{_T}/stock/pixabay/abc/x.jpg") == "abc"
    assert vm.moved_origin(_STOCK) == ("stock", "987654")
    assert vm.moved_origin(_PIN, [_PIN_SOURCE]) == ("pinterest", "112233")
    assert vm.moved_origin(_k("a.png")) == ("owner", "")
    assert vm.moved_line("photo", 3, 1, 2.0) == (
        "Pasamos la foto 3 a «Fotos de referencia», debajo de la parte con IA 1. Ya no está en "
        "tu video: lo que venía después se corrió 2 s."
    )


def test_not_in_video_has_its_variant_with_ai_parts() -> None:
    assert "pasa las fotos y videos de Inspiración o Pinterest a «Mostrar a la IA»" in (
        clip_editor_vm.NOT_IN_VIDEO_AI
    )
    assert clip_editor_vm.NOT_IN_VIDEO != clip_editor_vm.NOT_IN_VIDEO_AI


# -- «De tus publicaciones»: a carousel opens (P4=A) -------------------------------------


def test_a_carousel_is_one_tile_that_opens_its_photos_in_order() -> None:
    pieces = [
        {
            "piece": "p1",
            "key": _k("c2.jpg"),
            "media_type": "image",
            "position": 1,
            "label": "Combo",
        },
        {
            "piece": "p1",
            "key": _k("c1.jpg"),
            "media_type": "image",
            "position": 0,
            "label": "Combo",
        },
        {
            "piece": "p1",
            "key": _k("c3.mp4"),
            "media_type": "video",
            "position": 2,
            "label": "Combo",
        },
        {
            "piece": "p2",
            "key": _k("solo.jpg"),
            "media_type": "image",
            "position": 0,
            "label": "Uno",
        },
    ]
    tiles = vm.piece_tiles(pieces, "photo", [_pick(_k("c2.jpg"))])
    assert [(t["piece"], t["count"], t["carousel"], t["chosen"]) for t in tiles] == [
        ("p1", "2", "1", "1"),
        ("p2", "1", "", "0"),
    ]
    assert [f["key"] for f in vm.piece_files(pieces, "p1", "photo")] == [
        _k("c1.jpg"),
        _k("c2.jpg"),
    ]
    assert [t["piece"] for t in vm.piece_tiles(pieces, "video")] == ["p1"]
    assert vm.carousel_line("Combo", 2) == "Combo · carrusel de 2 fotos"
