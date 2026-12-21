"""m-25142725 «plegar las pistas de referencias» (signed by Deivid 2026-11-30,
`docs/mockups/plegar-referencias/`; changed after his live test the same day): unfolded,
the 44 px header «Ver menos»; folded, ONE short row under each AI part, as long as the
part — the view model's rows, words and bubbles, the session state per video, the toggle's
event and focus, and the component. `CreativeState` standalone, handlers through `.fn`.
Offline: nothing is created, read from a vendor or paid."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import reflex as rx
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import ai_block_vm as ai_vm
from . import clip_editor_vm
from . import clip_refs_vm as vm
from .creative_state import CreativeState
from .test_clip_refs_state import _TENANT, _add_part, _add_ref, _state, _with_part
from .ui import timeline as tl
from .ui import timeline_vm
from .ui.expandable_text import LESS_LABEL, MORE_LABEL

_REF2 = f"uploads/{_TENANT}/ref/salsa.png"
_REF_VIDEO = f"uploads/{_TENANT}/ref/baile.mp4"
_CSS = (Path(__file__).parent.parent / "assets" / "qualify-creative.css").read_text(
    encoding="utf-8"
)
_SPAN1 = {"id": "ai:p1", "entry": 1, "n": 1, "start": 2.0, "end": 7.0}
_SPAN2 = {"id": "ai:p2", "entry": 3, "n": 2, "start": 11.0, "end": 13.0}


@pytest.fixture
def ai_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")


def _photos(n: int, start: float = 2.0, end: float = 7.0) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for i in range(n):
        items.append(vm.new_item(items, "photo", [f"uploads/{_TENANT}/ref/p{i}.png"], start, end))
    return items


def _plan(
    parts: list[tuple[dict[str, Any], list[dict[str, Any]]]],
    *,
    ignored: dict[str, list[int]] | None = None,
    over: dict[int, dict[str, int]] | None = None,
) -> dict[str, Any]:
    """A plan where each part (its span) uses the given items."""
    out: dict[str, Any] = {"parts": [], "used_by": {}, "ignored": ignored or {}, "caps": {}}
    for span, items in parts:
        n = int(span["n"])
        uses = {k: [str(i["uid"]) for i in items if i["kind"] == k] for k in vm.KINDS}
        counts = {
            k: sum(len(i.get("keys") or ()) for i in items if i["kind"] == k) for k in vm.KINDS
        }
        out["parts"].append(
            {
                "entry": span["entry"],
                "n": n,
                "mode": "reference",
                "uses": uses,
                "counts": counts,
                "over": (over or {}).get(n, {}),
            }
        )
        for item in items:
            out["used_by"].setdefault(str(item["uid"]), []).append(n)
    return out


def _fold(state: CreativeState) -> list[Any]:
    return CreativeState.toggle_clip_refs.fn(state)


# -- the words (§3) ------------------------------------------------------------------------


def test_the_toggle_says_ver_mas_and_ver_menos_of_expandable_text() -> None:
    assert vm.TOGGLE_OPEN_NAME.endswith(LESS_LABEL)
    assert vm.TOGGLE_FOLDED_NAME.endswith(MORE_LABEL)
    assert vm.TOGGLE_OFF_NAME.endswith(MORE_LABEL)
    assert tl.MORE_LABEL == MORE_LABEL
    assert tl.LESS_LABEL == LESS_LABEL
    assert vm.TOGGLE_ID == "q-tl-refs-toggle" and vm.LANES_ID == "q-tl-refs"


# -- the short rows: one per AI part, as long as the part ----------------------------------


def test_each_row_starts_and_ends_under_its_part() -> None:
    items = _photos(2)
    late = vm.new_item(items, "video", [_REF_VIDEO], 11.0, 13.0)
    plan = _plan([(_SPAN1, items), (_SPAN2, [late])])
    rows, bubbles = vm.fold_rows([*items, late], plan, 17.0, spans=[_SPAN1, _SPAN2])
    one, two = rows
    assert (one["start"], one["length"], one["part"], one["n"]) == ("2", "5", "ai:p1", "1")
    assert (two["start"], two["length"], two["part"], two["n"]) == ("11", "2", "ai:p2", "2")
    assert (one["id"], two["id"]) == ("q-tl-refs-part-1", "q-tl-refs-part-2")
    assert one["summary"] == "2 fotos" and two["summary"] == "1 video"
    assert one["name"] == "Para la IA en la parte con IA 1: 2 fotos. Ver más"
    assert two["name"] == "Para la IA en la parte con IA 2: 1 video. Ver más"
    assert [len(b) for b in bubbles] == [2, 1]
    assert one["balloon"] == vm.TRAVEL_BALLOON and one["off"] == ""


def test_each_rows_room_reaches_the_next_row_on_a_long_video() -> None:
    # code review: two short parts one after the other on a 60 s video (3 s each: ~30 px
    # on a desktop) — the first row's room ends right where the second starts
    first = {"id": "ai:a", "entry": 1, "n": 1, "start": 10.0, "end": 13.0}
    second = {"id": "ai:b", "entry": 2, "n": 2, "start": 13.0, "end": 16.5}
    a = _photos(1, 10.0, 13.0)
    b = [vm.new_item(a, "photo", [_REF2], 13.0, 16.5)]
    # and references under no part right after the second
    loose = vm.new_item([*a, *b], "video", [_REF_VIDEO], 16.5, 18.0)
    plan = _plan([(first, a), (second, b)])
    rows, _ = vm.fold_rows([*a, *b, loose], plan, 60.0, spans=[first, second])
    one, two, off = rows
    assert (one["start"], one["room"]) == ("10", "3")  # 10 + 3 = where the second starts
    assert (two["start"], two["room"]) == ("13", "3.5")  # up to the row under no part
    assert off["off"] == "1" and (off["start"], off["room"]) == ("16.5", "43.5")  # the end
    assert float(one["start"]) + float(one["room"]) == float(two["start"])
    assert float(two["start"]) + float(two["room"]) == float(off["start"])


def test_a_part_without_references_has_no_row() -> None:
    items = _photos(1)
    rows, _ = vm.fold_rows(items, _plan([(_SPAN1, items), (_SPAN2, [])]), 17.0,
                           spans=[_SPAN1, _SPAN2])  # fmt: skip
    assert [r["n"] for r in rows] == ["1"]


def test_the_products_block_counts_in_each_part_it_is_under() -> None:
    product = vm.product_item([], "p1", "Combo", [f"uploads/{_TENANT}/c/{i}.jpg" for i in range(3)])
    plan = _plan([(_SPAN1, product), (_SPAN2, product)])
    rows, bubbles = vm.fold_rows(product, plan, 17.0, spans=[_SPAN1, _SPAN2])
    assert [r["summary"] for r in rows] == ["3 fotos", "3 fotos"]
    assert [len(b) for b in bubbles] == [3, 3]


def test_five_or_more_bubbles_are_three_and_plus_n_and_a_narrow_row_one_and_plus_n() -> None:
    four = _photos(4)
    rows, bubbles = vm.fold_rows(four, _plan([(_SPAN1, four)]), 17.0, spans=[_SPAN1])
    assert len(bubbles[0]) == 4 and rows[0]["more"] == "" and rows[0]["more_narrow"] == "3"
    twelve = _photos(12)
    rows, bubbles = vm.fold_rows(twelve, _plan([(_SPAN1, twelve)]), 17.0, spans=[_SPAN1])
    assert len(bubbles[0]) == 3 and rows[0]["more"] == "9" and rows[0]["more_narrow"] == "11"
    assert set(bubbles[0][0]) >= {"key", "kind", "off"}
    # the narrow row's whole total is in its name
    assert rows[0]["name"] == "Para la IA en la parte con IA 1: 12 fotos. Ver más"
    one = _photos(1)
    rows, _ = vm.fold_rows(one, _plan([(_SPAN1, one)]), 17.0, spans=[_SPAN1])
    assert rows[0]["more_narrow"] == ""


def test_references_under_no_part_get_a_row_of_their_own_over_their_seconds() -> None:
    items = _photos(1)
    loose = vm.new_item(items, "photo", [f"uploads/{_TENANT}/ref/off.png"], 7.5, 10.0)
    loose2 = vm.new_item([*items, loose], "audio", [f"uploads/{_TENANT}/ref/a.mp3"], 9.0, 10.5)
    far = vm.new_item([*items, loose, loose2], "photo", [_REF2], 14.0, 16.0)
    plan = _plan([(_SPAN1, items)])
    rows, bubbles = vm.fold_rows([*items, loose, loose2, far], plan, 17.0, spans=[_SPAN1])
    part, run, alone = rows
    assert part["n"] == "1" and part["off"] == ""
    assert (run["start"], run["length"], run["off"], run["part"]) == ("7.5", "3", "1", "")
    assert run["id"] == "q-tl-refs-off-1" and alone["id"] == "q-tl-refs-off-2"
    assert run["summary"] == "1 foto y 1 audio"
    assert run["warn_short"] == "2 avisos"
    assert run["name"].startswith("Para la IA, debajo de ninguna parte con IA: 1 foto y 1 audio.")
    assert all(b["off"] == "1" for b in bubbles[1])
    assert alone["warn_long"] == "La foto de referencia 3 no está debajo de ninguna parte con IA"
    assert alone["balloon"] == ""  # it slides with nothing


def test_a_video_a_part_does_not_use_goes_first_and_is_named() -> None:
    photos = _photos(1, 11.0, 13.0)
    video = vm.new_item(photos, "video", [_REF_VIDEO], 11.0, 13.0)
    plan = _plan([(_SPAN2, photos)], ignored={str(video["uid"]): [2]})
    plan["parts"][0]["mode"] = "edit"
    rows, bubbles = vm.fold_rows([*photos, video], plan, 17.0, spans=[_SPAN2])
    (row,) = rows
    assert bubbles[0][0]["kind"] == "video" and bubbles[0][0]["off"] == "1"
    assert row["warn_short"] == "1 video no se usa"
    assert row["warn_long"] == (
        "El video de referencia 1 no se usa: la parte con IA 2 es «Igual al original»"
    )


def test_a_video_a_part_stops_using_is_said_with_the_parts_way() -> None:
    video = vm.new_item([], "video", [_REF_VIDEO], 11.0, 15.0)
    uid = str(video["uid"])
    before = {"parts": [{"n": 2, "mode": "reference"}], "used_by": {uid: [2]}, "ignored": {}}
    after = {"parts": [{"n": 2, "mode": "edit"}], "used_by": {}, "ignored": {uid: [2]}}
    line = vm.mode_ignored_line([video], before, after, 17.0)
    assert line == (
        "Ahora el video de referencia 1 no se usa: la parte con IA 2 es «Igual al original»."
    )
    assert vm.mode_ignored_line([video], after, after, 17.0) == ""  # nothing new
    # UX review: after the mode's own line, the way is not said twice
    short = vm.mode_ignored_line([video], before, after, 17.0, short=True)
    assert short == "Ahora el video de referencia 1 no se usa."


@pytest.mark.usefixtures("ai_on")
def test_changing_the_way_says_the_mode_once_then_the_video_not_used() -> None:
    # offline no other way can be chosen through the panel (no analysed reel): the part's
    # way is put as `set_clip_ai_mode` puts it, and its words composed as it does
    state, part = _with_part()
    _add_ref(state, _REF_VIDEO, "video")
    before = state._clip_refs_plan()
    state._clip_ai_put(part, ai_vm.with_owner_mode(state._clip_ai_plan(part), "edit"))
    first = ai_vm.mode_line(1, "edit")
    said = state._clip_mode_said(first, before)
    assert said == (
        "Cambiaste cómo se hace la parte con IA 1: «Igual al original». "
        "Ahora el video de referencia 1 no se usa."
    )
    # alone (no line of its own), the signed whole sentence
    assert state._clip_mode_said("", before) == (
        "Ahora el video de referencia 1 no se usa: la parte con IA 1 es «Igual al original»."
    )


def test_each_cap_card_button_names_its_part() -> None:
    plan = {
        "parts": [
            {"entry": 0, "n": 1, "counts": {"photo": 10}, "over": {"photo": 9}},
            {"entry": 1, "n": 2, "counts": {"video": 4}, "over": {"video": 3}},
        ]
    }
    spans = [{"entry": 0, "id": "ai:a"}, {"entry": 1, "id": "ai:b"}]
    one, two = vm.over_cards(plan, spans)
    assert (one["see"], one["see_name"], one["n"]) == (
        "Ver las fotos de esta parte",
        "Ver las fotos de la parte con IA 1",
        "1",
    )
    assert (two["see"], two["see_name"], two["part"]) == (
        "Ver los videos de esta parte",
        "Ver los videos de la parte con IA 2",
        "ai:b",
    )
    from . import clip_editor_view

    source = Path(clip_editor_view.__file__).read_text(encoding="utf-8")
    body = source[source.index("def _ref_card(") :]
    assert 'aria_label=card["see_name"]' in body[: body.index("\ndef ")]


def test_the_focus_on_fold_goes_to_the_row_at_the_playhead_else_the_first() -> None:
    items = _photos(1)
    late = vm.new_item(items, "video", [_REF_VIDEO], 11.0, 13.0)
    rows, _ = vm.fold_rows(
        [*items, late], _plan([(_SPAN1, items), (_SPAN2, [late])]), 17.0, spans=[_SPAN1, _SPAN2]
    )
    assert vm.fold_focus_id(rows, 12.0) == "q-tl-refs-part-2"
    assert vm.fold_focus_id(rows, 3.0) == "q-tl-refs-part-1"
    assert vm.fold_focus_id(rows, 9.0) == "q-tl-refs-part-1"  # under none: the first
    assert vm.fold_focus_id([], 0.0) == vm.TOGGLE_ID


# -- the state: fold, unfold, remembered per video ------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_the_toggle_folds_says_it_and_moves_the_focus_both_ways() -> None:
    state, _part = _with_part()
    assert not state.clip_ref_has_refs  # no reference: no toggle (§2.5)
    assert _fold(state) == []
    _add_ref(state)
    _add_ref(state, _REF2)
    state.clip_edit_block = ""
    state.clip_edit_playhead = 3.0  # over «Parte con IA 1»
    assert state.clip_ref_has_refs and not state.clip_refs_collapsed
    events = _fold(state)
    assert state.clip_refs_collapsed
    assert state.clip_edit_notice == vm.FOLD_LINE
    (row,) = state.clip_ref_fold_rows
    assert row["summary"] == "2 fotos"
    assert row["name"] == "Para la IA en la parte con IA 1: 2 fotos. Ver más"
    assert any(vm.focus_script(row["id"]) in str(e) for e in events)  # its short row
    events = _fold(state)
    assert not state.clip_refs_collapsed
    assert state.clip_edit_notice == ""  # unfolding says nothing
    assert any(vm.focus_script(vm.TOGGLE_ID) in str(e) for e in events)  # the header


@pytest.mark.usefixtures("ai_on")
def test_folding_closes_the_chosen_references_panel() -> None:
    state, _part = _with_part()
    block = _add_ref(state)
    assert state.clip_edit_block == block and state.clip_ref_chosen
    state.clip_edit_playhead = 0.0  # under no part: the first row
    events = _fold(state)
    assert state.clip_edit_block == "" and state.clip_ref_chosen == {}
    assert state.clip_refs_collapsed
    assert any(vm.focus_script("q-tl-refs-part-1") in str(e) for e in events)


@pytest.mark.usefixtures("ai_on")
def test_adding_a_reference_unfolds_with_the_new_one_chosen() -> None:
    state, _part = _with_part()
    _add_ref(state)
    _fold(state)
    assert state.clip_refs_collapsed
    block = _add_ref(state, _REF2)
    assert not state.clip_refs_collapsed
    assert state.clip_edit_block == block and vm.is_ref(block)
    assert state.clip_ref_chosen  # its panel


@pytest.mark.usefixtures("ai_on")
def test_use_also_as_reference_unfolds_with_the_new_one_chosen() -> None:
    state, _part = _with_part()
    _add_ref(state)
    _fold(state)
    media = state._clip_tl_media()
    photo = str(media[0]["id"])  # «Foto 1», 0-2 s
    state.clip_edit_block = photo
    assert state.clip_refs_collapsed
    CreativeState.copy_clip_block_to_refs.fn(state)
    # despliegue por parte: the copy lands under no AI part — only that row unfolds
    assert state.clip_refs_collapsed
    assert state.clip_refs_open_parts == [vm.OFF_KEY]
    assert vm.is_ref(state.clip_edit_block) and state.clip_ref_chosen
    assert len(state.clip_refs) == 2


@pytest.mark.usefixtures("ai_on")
def test_a_warning_never_unfolds_and_shows_in_its_parts_row() -> None:
    state, _part = _with_part()
    _add_ref(state)
    _fold(state)
    cap = contract_ai.reference_caps()["photo"]
    state._clip_refs_store(_photos(cap + 1))
    assert state.clip_refs_collapsed  # over the cap, still folded
    (row,) = state.clip_ref_fold_rows
    assert row["warn_short"] == "Sobra 1 foto"
    assert row["warn_long"] == "Sobra 1 foto en la parte con IA 1"
    assert row["name"] == (
        f"Para la IA en la parte con IA 1: {cap + 1} fotos. Aviso: sobra 1 foto en la parte "
        "con IA 1. Ver más"
    )
    # the cap card's «Ver las fotos de esta parte» unfolds and chooses the part
    (card,) = state.clip_ref_card_rows
    assert card["see"] == "Ver las fotos de esta parte" and ai_vm.is_token(card["part"])
    CreativeState.show_clip_ref_part.fn(state, card["part"])
    assert not state.clip_refs_collapsed and state.clip_edit_block == card["part"]


@pytest.mark.usefixtures("ai_on")
def test_a_reference_under_no_part_keeps_its_own_row_when_folded() -> None:
    state, _part = _with_part()  # part 2-7 of a 9 s video
    _add_ref(state)
    items = [*state.clip_refs]
    items.append(vm.new_item(items, "video", [_REF_VIDEO], 7.0, 9.0))  # under no part
    state._clip_refs_store(items)
    _fold(state)
    part_row, off_row = state.clip_ref_fold_rows
    assert part_row["n"] == "1" and off_row["off"] == "1"
    assert (off_row["start"], off_row["length"]) == ("7", "2")
    assert off_row["warn_short"] == "1 video no se usa"


@pytest.mark.usefixtures("ai_on")
def test_it_is_remembered_on_step_2_and_back() -> None:
    state, _part = _with_part()
    _add_ref(state)
    _fold(state)
    CreativeState.next_view.fn(state)
    assert state.clip_refs_collapsed
    CreativeState.prev_view.fn(state)
    assert state.clip_refs_collapsed


@pytest.mark.usefixtures("ai_on")
def test_a_new_video_and_entering_again_start_unfolded() -> None:
    state, _part = _with_part()
    _add_ref(state)
    _fold(state)
    key = state._clip_video_key
    assert key and state._clip_refs_folded_for == key  # by the video's key
    # «Seguir después» and back through Inicio: the screen is entered again
    state.create_entered = True
    state.save_for_later()
    state.leave_create_frame()
    CreativeState.enter_create_step.fn(state)
    assert not state.clip_refs_collapsed
    # a new video: another key, unfolded
    _fold(state)
    assert state.clip_refs_collapsed
    state._reset_clip_editor()
    assert state._clip_video_key == "" and not state.clip_refs_collapsed
    fresh, _ = _with_part()
    _add_part(fresh, 0.5)
    assert not fresh.clip_refs_collapsed


@pytest.mark.usefixtures("ai_on")
def test_once_empty_the_next_first_reference_starts_unfolded() -> None:
    state, _part = _with_part()
    _add_ref(state)
    _fold(state)
    state._clip_refs_store([])  # the last one removed: the thin line again
    assert not state.clip_ref_has_refs and not state.clip_refs_collapsed
    assert state.clip_ref_fold_rows == [] and state.clip_ref_fold_bubbles == []
    state._clip_refs_store(_photos(1))  # e.g. a product's photos, chosen later
    assert not state.clip_refs_collapsed


@pytest.mark.usefixtures("ai_on")
def test_a_fold_of_another_video_never_folds_this_one() -> None:
    state, _part = _with_part()
    _add_ref(state)
    state._clip_refs_folded_for = "another-video"
    assert not state.clip_refs_collapsed


@pytest.mark.usefixtures("ai_on")
def test_removing_the_last_reference_focuses_agregar_of_the_empty_row() -> None:
    state, _part = _with_part()
    block = _add_ref(state)
    state.clip_edit_block = block
    events = CreativeState.clip_block_action.fn(state, clip_editor_vm.REMOVE)
    assert state.clip_refs == [] and state.clip_ref_folded == vm.FOLDED_NONE
    said = " ".join(str(e) for e in events or [])
    assert vm.FOLD_ADD_SELECTOR in said and "focusAfter" in said  # else as today
    # with one left, the focus goes as before
    _add_ref(state)
    second = _add_ref(state, _REF2)
    state.clip_edit_block = second
    events = CreativeState.clip_block_action.fn(state, clip_editor_vm.REMOVE)
    assert vm.FOLD_ADD_SELECTOR not in " ".join(str(e) for e in events or [])
    # the path that moved no focus before keeps moving none when «Agregar» never shows
    assert "focusAfter" not in vm.last_removed_focus_script(None)


@pytest.mark.usefixtures("ai_on")
def test_a_reference_left_by_a_moved_part_says_where_to_tap_when_folded() -> None:
    assert vm.stayed_folded_line(1) == vm.STAYED_FOLDED_ONE
    assert vm.stayed_folded_line(3) == (
        "3 referencias no se movieron porque estaban debajo de varias partes con IA. Toca "
        "«Para la IA» para revisarlas."
    )
    state = _state()
    first = _add_part(state, 0.5)
    second = _add_part(state, 7.5)
    spans = {s["id"]: s for s in state._clip_ai_spans()}
    a, b = spans[first], spans[second]
    # one reference under both parts: it stays when a part moves
    state._clip_refs_store([vm.new_item([], "photo", [_REF2], float(a["start"]), float(b["end"]))])
    _fold(state)
    # under both: in each part's row (it applies to both)
    assert [r["n"] for r in state.clip_ref_fold_rows] == ["1", "2"]
    state.clip_edit_notice = ""
    # as if the first part had been 1 s later before this change: the parts moved
    now = dict(state._clip_ref_spans)
    state._clip_ref_spans = {
        k: [v[0] + 1.0, v[1] + 1.0] if k == first else list(v) for k, v in now.items()
    }
    state._clip_ref_change_starts()
    state._clip_refs_follow_parts()
    assert vm.STAYED_FOLDED_ONE in state.clip_edit_notice
    assert state.clip_refs_collapsed  # it never unfolds by itself


# -- despliegue por parte (Deivid, 2026-11-30) ------------------------------------------------


def _two_parts() -> tuple[CreativeState, dict[str, Any], dict[str, Any]]:
    """Two AI parts, a photo under each and a video under none, all folded."""
    state = _state()
    first = _add_part(state, 0.5)
    second = _add_part(state, 7.5)
    spans = {s["id"]: s for s in state._clip_ai_spans()}
    a, b = spans[first], spans[second]
    items: list[dict[str, Any]] = []
    items.append(vm.new_item(items, "photo", [_REF2], float(a["start"]), float(a["end"])))
    items.append(
        vm.new_item(
            items, "photo", [f"uploads/{_TENANT}/ref/b.png"], float(b["start"]), float(b["end"])
        )  # fmt: skip
    )
    gap = (float(a["end"]), float(b["start"]))
    items.append(vm.new_item(items, "video", [_REF_VIDEO], *gap))  # under no part
    state._clip_refs_store(items)
    state.clip_edit_block = ""
    state.clip_edit_playhead = 0.0
    _fold(state)
    return state, a, b


def _shown_uids(state: CreativeState) -> set[str]:
    return {vm.uid_of(r["id"]) for lane in state.clip_ref_lanes for r in lane}


def _row(state: CreativeState, key: str) -> dict[str, str]:
    return next(r for r in state.clip_ref_fold_rows if r["key"] == key)


@pytest.mark.usefixtures("ai_on")
def test_unfolding_one_part_leaves_the_others_folded_and_shows_only_its_references() -> None:
    state, a, b = _two_parts()
    assert state.clip_refs_lanes_hidden and state.clip_ref_lanes == []
    assert [r["open"] for r in state.clip_ref_fold_rows] == ["", "", ""]
    CreativeState.toggle_clip_ref_part.fn(state, a["id"])
    assert state.clip_refs_collapsed  # the others stay folded: the lane stays
    assert state.clip_refs_open_parts == [a["id"]]
    assert _row(state, a["id"])["open"] == "1" and _row(state, b["id"])["open"] == ""
    assert not state.clip_refs_lanes_hidden
    first_uid = str(state.clip_refs[0]["uid"])
    assert _shown_uids(state) == {first_uid}  # only part 1's photo
    assert state.clip_ref_folded == ""  # «Sin … de referencia» belongs to no part


@pytest.mark.usefixtures("ai_on")
def test_ver_menos_folds_that_part_closes_its_panel_and_focuses_its_row() -> None:
    state, a, _b = _two_parts()
    CreativeState.toggle_clip_ref_part.fn(state, a["id"])
    block = vm.ref_id(str(state.clip_refs[0]["uid"]))
    state.clip_edit_block = block  # its reference chosen
    row = _row(state, a["id"])
    assert row["less_name"] == "Ver menos de la parte con IA 1"
    events = CreativeState.toggle_clip_ref_part.fn(state, a["id"])
    assert state.clip_refs_open_parts == []
    assert state.clip_edit_block == ""  # its panel closed
    assert any(vm.focus_script(row["id"]) in str(e) for e in events)  # back to its row
    assert state.clip_refs_lanes_hidden


@pytest.mark.usefixtures("ai_on")
def test_unfolding_a_part_focuses_its_first_reference() -> None:
    state, a, _b = _two_parts()
    events = CreativeState.toggle_clip_ref_part.fn(state, a["id"])
    first = vm.ref_id(str(state.clip_refs[0]["uid"]))
    said = " ".join(str(e) for e in events)
    # its first reference (the event's text escapes the script's quotes)
    assert "[data-tl-block][data-tl-id=" in said and first in said
    assert _row(state, a["id"])["id"] in said  # else its «Ver menos»


@pytest.mark.usefixtures("ai_on")
def test_the_row_under_no_part_unfolds_on_its_own() -> None:
    state, _a, _b = _two_parts()
    off = _row(state, vm.OFF_KEY)
    assert off["off"] == "1"
    assert off["less_name"] == "Ver menos de lo que no está debajo de ninguna parte"
    CreativeState.toggle_clip_ref_part.fn(state, vm.OFF_KEY)
    assert state.clip_refs_open_parts == [vm.OFF_KEY]
    assert _shown_uids(state) == {str(state.clip_refs[2]["uid"])}


@pytest.mark.usefixtures("ai_on")
def test_the_header_unfolds_and_folds_everything() -> None:
    state, a, _b = _two_parts()
    CreativeState.toggle_clip_ref_part.fn(state, a["id"])
    assert state.clip_refs_collapsed  # some part folded: the header says «Ver más»
    events = CreativeState.toggle_clip_refs.fn(state)
    assert not state.clip_refs_collapsed and not state.clip_refs_lanes_hidden
    assert len(_shown_uids(state)) == 3
    assert any(vm.focus_script(vm.TOGGLE_ID) in str(e) for e in events)
    CreativeState.toggle_clip_refs.fn(state)  # «Ver menos»: every part folded
    assert state.clip_refs_collapsed and state.clip_refs_open_parts == []


@pytest.mark.usefixtures("ai_on")
def test_unfolding_the_last_folded_part_unfolds_everything() -> None:
    state, a, b = _two_parts()
    for key in (a["id"], b["id"], vm.OFF_KEY):
        CreativeState.toggle_clip_ref_part.fn(state, key)
    assert not state.clip_refs_collapsed  # nothing folded any more: as unfolded


@pytest.mark.usefixtures("ai_on")
def test_adding_a_reference_unfolds_only_its_part() -> None:
    state, a, b = _two_parts()
    state.clip_edit_playhead = float(b["start"]) + 0.5  # under «Parte con IA 2»
    block = _add_ref(state, f"uploads/{_TENANT}/ref/nueva.png")
    assert state.clip_refs_open_parts == [b["id"]]  # part 1 stays folded
    assert state.clip_edit_block == block and state.clip_ref_chosen
    assert vm.uid_of(block) in _shown_uids(state)
    # «Ver las fotos de esta parte» unfolds that part only
    CreativeState.show_clip_ref_part.fn(state, a["id"])
    assert set(state.clip_refs_open_parts) == {a["id"], b["id"]}


@pytest.mark.usefixtures("ai_on")
def test_the_parts_unfolded_are_remembered_on_step_2_and_a_new_video_starts_unfolded() -> None:
    state, a, _b = _two_parts()
    CreativeState.toggle_clip_ref_part.fn(state, a["id"])
    CreativeState.next_view.fn(state)
    CreativeState.prev_view.fn(state)
    assert state.clip_refs_collapsed and state.clip_refs_open_parts == [a["id"]]
    state._reset_clip_editor()
    assert not state.clip_refs_collapsed and state._clip_refs_open == []


# -- the component ----------------------------------------------------------------------------


_ROW = {
    "id": "q-tl-refs-part-1",
    "part": "ai:p1",
    "n": "1",
    "start": "2",
    "length": "5",
    "more": "",
    "more_narrow": "1",
    "summary": "2 fotos",
    "warn_short": "",
    "warn_long": "",
    "name": "Para la IA en la parte con IA 1: 2 fotos. Ver más",
    "off": "",
    "balloon": vm.TRAVEL_BALLOON,
    "room": "9",
    "key": "ai:p1",
    "less_name": "Ver menos de la parte con IA 1",
    "open": "",
    "uids": "r1",
}


class _FoldState(rx.State):
    collapsed: bool = False
    has_refs: bool = True
    fold_rows: list[dict[str, str]] = [_ROW]
    fold_bubbles: list[list[dict[str, str]]] = [[]]
    lanes: list[list[dict[str, str]]] = []
    names: list[dict[str, str]] = []
    folded: str = ""
    columns: list[dict[str, str]] = []
    selected: str = ""

    @rx.event
    def toggle(self) -> None:
        self.collapsed = not self.collapsed

    @rx.event
    def pick(self, block_id: str) -> None:
        self.selected = block_id

    @rx.event
    def add(self) -> None:
        pass

    @rx.event
    def part(self, key: str) -> None:
        pass


def _refs() -> dict[str, Any]:
    S = _FoldState
    return {
        "shown": True,
        "lanes": S.lanes,
        "names": S.names,
        "folded": S.folded,
        "columns": S.columns,
        "on_add": S.add,
        "has_refs": S.has_refs,
        "collapsed": S.collapsed,
        "fold_rows": S.fold_rows,
        "fold_bubbles": S.fold_bubbles,
        "on_toggle": S.toggle,
        "on_part": S.part,
        "lanes_hidden": S.collapsed,
    }


def _has(rendered: str, word: str) -> bool:
    escaped = json.dumps(word)[1:-1]
    return any(f in rendered for f in (word, escaped, escaped.replace("\\", "\\\\")))


def test_the_header_is_a_button_with_aria_expanded_and_controls() -> None:
    button = tl._ref_toggle(_refs())
    assert button.tag == "button"
    rendered = str(button.render())
    assert f'id:"{vm.TOGGLE_ID}"' in rendered
    assert f'"aria-controls":"{vm.LANES_ID}"' in rendered
    assert '"aria-expanded"' in rendered and 'type:"button"' in rendered
    assert '"true"' in rendered and '"false"' in rendered  # by the state
    # every part unfolded: «Ver menos»; some folded: «Ver más», which unfolds them all
    assert _has(rendered, LESS_LABEL) and _has(rendered, vm.TOGGLE_OPEN_NAME)
    assert _has(rendered, MORE_LABEL) and _has(rendered, vm.TOGGLE_MORE_NAME)


def test_each_short_row_is_a_button_that_unfolds_and_follows_its_part() -> None:
    row = tl._ref_fold_row(_FoldState.fold_rows[0], _FoldState.fold_bubbles[0], _FoldState.part, "")
    assert row.tag == "button"
    rendered = str(row.render())
    # aria-expanded per row: folded «false», unfolded («Ver menos») «true»
    assert '"aria-expanded"' in rendered and '"true"' in rendered and '"false"' in rendered
    assert "less_name" in rendered and _has(rendered, LESS_LABEL)
    assert f'"aria-controls":"{vm.LANES_ID}"' in rendered
    assert '"data-tl-follow"' in rendered and '"data-tl-balloon"' in rendered
    # as long as its part: the blocks' variables
    assert "--b-start" in rendered and "--b-len" in rendered and "--b-room" in rendered
    assert _has(rendered, MORE_LABEL)
    assert "q-avatar-more--narrow" in rendered and "q-avatar-more--wide" in rendered


def test_the_rows_live_in_a_named_group_hidden_while_folded() -> None:
    refs = _refs()
    group = tl._ref_group(
        refs["lanes"],
        refs["names"],
        refs["folded"],
        refs["columns"],
        refs["on_add"],
        {"selected": _FoldState.selected, "on_select": _FoldState.pick, "thumb_base": ""},
        refs,
    )
    rendered = str(group.render())
    assert f'id:"{vm.LANES_ID}"' in rendered
    assert 'role:"group"' in rendered
    assert timeline_vm.REF_GROUP_LABEL in rendered
    assert "hidden:" in rendered and "collapsed" in rendered
    assert "q-tl__ref-fold-lane" in rendered and "q-tl__ref-travel" not in rendered


def test_without_the_new_keys_the_group_is_drawn_as_before() -> None:
    refs = {
        k: v for k, v in _refs().items() if k in ("lanes", "names", "folded", "columns", "on_add")
    }
    group = tl._ref_group(
        refs["lanes"],
        refs["names"],
        refs["folded"],
        refs["columns"],
        refs["on_add"],
        {"selected": _FoldState.selected, "on_select": _FoldState.pick},
    )
    rendered = str(group.render())
    assert vm.TOGGLE_ID not in rendered and "q-tl__ref-sep" in rendered


def test_the_css_sizes_each_row_as_its_part_and_shrinks_a_narrow_one() -> None:
    block = _CSS[_CSS.index(".q-tl__ref-toggle {") :]
    assert "height: 44px" in block[: block.index("}")]
    row = _CSS[_CSS.index(".q-tl__ref-fold-row {") :]
    row = row[: row.index("}")]
    assert "left: calc(var(--b-start) * var(--tl-px));" in row
    # code review: at least 44 px, never past its room (`--b-room`)
    assert (
        "width: min(max(calc(var(--b-len) * var(--tl-px)), 44px), "
        "calc(var(--b-room) * var(--tl-px)));"
    ) in row
    assert "min-width" not in row
    assert "container: q-tl-fold / inline-size;" in row
    # desktop: in % of the video, as the blocks, with the same room
    assert "left: calc(var(--b-start) / var(--tl-total) * 100%);" in _CSS
    assert (
        "width: min(max(calc(var(--b-len) / var(--tl-total) * 100%), 44px), "
        "calc(var(--b-room) / var(--tl-total) * 100%));"
    ) in _CSS
    squeezed = _CSS[_CSS.index("@container q-tl-fold (max-width: 43.98px)") :]
    assert ".q-tl__ref-stack .q-avatar-more--narrow { display: none; }" in squeezed[:300]
    narrow = _CSS[_CSS.index(f"@container q-tl-fold (max-width: {vm.NARROW_REM}rem)") :]
    narrow = narrow[: narrow.index("\n}")]
    assert ".q-tl__ref-stack > .q-avatar-thumb:nth-child(n + 2)" in narrow
    assert ".q-tl__ref-stack .q-avatar-more--narrow { display: inline-flex; }" in narrow
    assert '.q-tl__ref-fold-row[data-off="1"] { border: 1px dashed var(--amber-9); }' in _CSS
    assert '.q-tl__ref-toggle-warn::before { content: "·"; margin-right: 6px;' in _CSS
    assert "q-tl__ref-travel" not in _CSS
    reduced = _CSS[_CSS.index(".q-tl__name--ref-toggle") :]
    reduced = reduced[reduced.index("@media (prefers-reduced-motion: reduce)") :]
    assert ".q-tl__ref-fold-row" in reduced[: reduced.index("}\n}") + 3]
