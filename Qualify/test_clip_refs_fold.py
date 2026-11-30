"""m-25142725 «plegar las pistas de referencias» (signed by Deivid 2026-11-30,
`docs/mockups/plegar-referencias/`): the group «Para la IA» folded into ONE row — the view
model's words and bubbles, the session state per video, the toggle's event and the
component's button. `CreativeState` standalone, handlers through `.fn`. Offline: nothing
is created, read from a vendor or paid."""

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


@pytest.fixture
def ai_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")


def _photos(n: int, start: float = 2.0, end: float = 7.0) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for i in range(n):
        items.append(vm.new_item(items, "photo", [f"uploads/{_TENANT}/ref/p{i}.png"], start, end))
    return items


def _fold(state: CreativeState) -> list[Any]:
    return CreativeState.toggle_clip_refs.fn(state)


# -- the words (§3) ------------------------------------------------------------------------


def test_the_toggle_says_ver_mas_and_ver_menos_of_expandable_text() -> None:
    assert vm.TOGGLE_OPEN_NAME.endswith(LESS_LABEL)
    assert vm.TOGGLE_FOLDED_NAME.endswith(MORE_LABEL)
    assert tl.MORE_LABEL == MORE_LABEL
    assert tl.LESS_LABEL == LESS_LABEL
    assert vm.TOGGLE_ID == "q-tl-refs-toggle" and vm.LANES_ID == "q-tl-refs"


def test_the_total_in_words_counts_each_photo_of_a_product() -> None:
    plan = {"parts": [], "used_by": {}, "ignored": {}, "unused": [], "caps": {}}
    items = _photos(2)
    items.append(vm.new_item(items, "video", [_REF_VIDEO], 2.0, 7.0))
    product = vm.product_item(
        items, "p1", "Combo", [f"uploads/{_TENANT}/c/{i}.jpg" for i in range(7)]
    )
    view = vm.fold_view(product, plan, 9.0)
    assert view["summary"] == "9 fotos y 1 video"
    one = vm.fold_view(_photos(1), plan, 9.0)
    assert one["summary"] == "1 foto"
    audio = vm.new_item([], "audio", [f"uploads/{_TENANT}/ref/a.mp3"], 0.0, 2.0)
    mixed = vm.fold_view([*_photos(2), audio], plan, 9.0)
    assert mixed["summary"] == "2 fotos y 1 audio"


def test_five_or_more_bubbles_are_three_and_plus_n() -> None:
    plan = {"parts": [], "used_by": {}, "ignored": {}, "unused": [], "caps": {}}
    four = vm.fold_view(_photos(4), plan, 9.0)
    assert len(four["bubbles"]) == 4 and four["more"] == ""
    five = vm.fold_view(_photos(5), plan, 9.0)
    assert len(five["bubbles"]) == 3 and five["more"] == "2"
    twelve = vm.fold_view(_photos(12), plan, 9.0)
    assert len(twelve["bubbles"]) == 3 and twelve["more"] == "9"
    assert set(twelve["bubbles"][0]) >= {"key", "kind", "off"}


def test_what_is_not_used_goes_first_and_is_marked() -> None:
    items = _photos(2)
    off = vm.new_item(items, "photo", [f"uploads/{_TENANT}/ref/off.png"], 7.0, 9.0)
    used = {str(items[0]["uid"]): [1], str(items[1]["uid"]): [1]}
    plan = {"parts": [], "used_by": used, "ignored": {}, "unused": [off["uid"]], "caps": {}}
    view = vm.fold_view([*items, off], plan, 9.0)
    assert view["bubbles"][0]["key"].endswith("off.png") and view["bubbles"][0]["off"] == "1"
    assert all(b["off"] == "" for b in view["bubbles"][1:])
    assert view["warn_short"] == "1 foto no se usa"
    assert view["warn_long"] == "La foto de referencia 3 no está debajo de ninguna parte con IA"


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
    folded = vm.fold_view([video], after, 17.0)
    assert folded["warn_short"] == "1 video no se usa"
    assert folded["warn_long"] == (
        "El video de referencia 1 no se usa: la parte con IA 2 es «Igual al original»"
    )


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
def test_use_also_as_reference_unfolds_with_the_new_one_chosen() -> None:
    state, _part = _with_part()
    _add_ref(state)
    _fold(state)
    media = state._clip_tl_media()
    photo = str(media[0]["id"])  # «Foto 1», 0-2 s
    state.clip_edit_block = photo
    assert state.clip_refs_collapsed
    CreativeState.copy_clip_block_to_refs.fn(state)
    assert not state.clip_refs_collapsed
    assert vm.is_ref(state.clip_edit_block) and state.clip_ref_chosen
    assert len(state.clip_refs) == 2


@pytest.mark.usefixtures("ai_on")
def test_an_empty_fold_reads_no_warning() -> None:
    state = _state()  # no AI part, no reference: the fold still has every key, empty
    assert state.clip_ref_fold == dict.fromkeys(
        ("more", "summary", "warn_short", "warn_long", "name_folded", "name_open"), ""
    )
    css = (Path(__file__).parent.parent / "assets" / "qualify-creative.css").read_text(
        encoding="utf-8"
    )
    assert '.q-tl__ref-toggle-warn::before { content: "·"; margin-right: 6px;' in css


# -- the state: fold, unfold, remembered per video ------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_the_toggle_folds_says_it_and_names_itself_in_both_states() -> None:
    state, _part = _with_part()
    assert not state.clip_ref_has_refs  # no reference: no toggle (§2.5)
    assert _fold(state) == []
    _add_ref(state)
    _add_ref(state, _REF2)
    state.clip_edit_block = ""
    assert state.clip_ref_has_refs and not state.clip_refs_collapsed
    assert state.clip_ref_fold["name_open"] == "Para la IA, no sale en tu video. Ver menos"
    events = _fold(state)
    assert state.clip_refs_collapsed
    assert state.clip_edit_notice == vm.FOLD_LINE
    assert state.clip_ref_fold["summary"] == "2 fotos"
    assert state.clip_ref_fold["name_folded"] == "Para la IA: 2 fotos. Ver más"
    assert any(vm.TOGGLE_ID in str(e) for e in events)  # the focus asked back by its id
    events = _fold(state)
    assert not state.clip_refs_collapsed
    assert state.clip_edit_notice == ""  # unfolding says nothing
    assert any(vm.TOGGLE_ID in str(e) for e in events)


@pytest.mark.usefixtures("ai_on")
def test_folding_closes_the_chosen_references_panel_and_keeps_the_focus() -> None:
    state, _part = _with_part()
    block = _add_ref(state)
    assert state.clip_edit_block == block and state.clip_ref_chosen
    events = _fold(state)
    assert state.clip_edit_block == "" and state.clip_ref_chosen == {}
    assert state.clip_refs_collapsed
    assert any(vm.focus_script(vm.TOGGLE_ID) in str(e) for e in events)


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
def test_a_warning_never_unfolds_and_shows_in_the_folded_row() -> None:
    state, _part = _with_part()
    _add_ref(state)
    _fold(state)
    cap = contract_ai.reference_caps()["photo"]
    state._clip_refs_store(_photos(cap + 1))
    assert state.clip_refs_collapsed  # over the cap, still folded
    fold = state.clip_ref_fold
    assert fold["warn_short"] == "Sobra 1 foto"
    assert fold["warn_long"] == "Sobra 1 foto en la parte con IA 1"
    assert fold["name_folded"] == (
        f"Para la IA: {cap + 1} fotos. Aviso: sobra 1 foto en la parte con IA 1. Ver más"
    )
    # the cap card's «Ver las fotos de esta parte» unfolds and chooses the part
    (card,) = state.clip_ref_card_rows
    assert card["see"] == "Ver las fotos de esta parte" and ai_vm.is_token(card["part"])
    CreativeState.show_clip_ref_part.fn(state, card["part"])
    assert not state.clip_refs_collapsed and state.clip_edit_block == card["part"]


@pytest.mark.usefixtures("ai_on")
def test_two_warnings_are_counted_and_all_named() -> None:
    state, _part = _with_part()  # part 2-7 of a 9 s video
    cap = contract_ai.reference_caps()["photo"]
    items = _photos(cap + 1)
    items.append(vm.new_item(items, "video", [_REF_VIDEO], 7.0, 9.0))  # under no part
    state._clip_refs_store(items)
    _fold(state)
    fold = state.clip_ref_fold
    assert fold["warn_short"] == "2 avisos"
    assert fold["warn_long"] == "2 avisos: sobra 1 foto en la parte con IA 1 y 1 video no se usa"
    assert fold["name_folded"] == (
        f"Para la IA: {cap + 1} fotos y 1 video. {fold['warn_long']}. Ver más"
    )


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
    state._clip_refs_store(_photos(1))  # e.g. a product's photos, chosen later
    assert not state.clip_refs_collapsed


@pytest.mark.usefixtures("ai_on")
def test_a_fold_of_another_video_never_folds_this_one() -> None:
    state, _part = _with_part()
    _add_ref(state)
    state._clip_refs_folded_for = "another-video"
    assert not state.clip_refs_collapsed


@pytest.mark.usefixtures("ai_on")
def test_the_parts_own_references_ride_with_it_only_while_folded() -> None:
    state, part = _with_part()  # part 2-7
    _add_ref(state)
    state.clip_edit_block = ""
    assert state.clip_ref_travel == []
    _fold(state)
    (travel,) = state.clip_ref_travel
    assert travel["id"] == part and travel["balloon"] == vm.TRAVEL_BALLOON
    assert (travel["start"], travel["length"]) == ("2", "5")
    (bubbles,) = state.clip_ref_travel_bubbles
    assert [b["kind"] for b in bubbles] == ["photo"]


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


# -- the component ----------------------------------------------------------------------------


class _FoldState(rx.State):
    collapsed: bool = False
    has_refs: bool = True
    fold: dict[str, str] = {
        "more": "",
        "summary": "1 foto",
        "warn_short": "",
        "warn_long": "",
        "name_folded": "Para la IA: 1 foto. Ver más",
        "name_open": vm.TOGGLE_OPEN_NAME,
    }
    bubbles: list[dict[str, str]] = []
    travel: list[dict[str, str]] = []
    travel_bubbles: list[list[dict[str, str]]] = []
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
        "fold": S.fold,
        "bubbles": S.bubbles,
        "travel": S.travel,
        "travel_bubbles": S.travel_bubbles,
        "on_toggle": S.toggle,
    }


def test_the_toggle_is_one_fixed_button_with_aria_expanded_and_controls() -> None:
    refs = _refs()
    button = tl._ref_toggle(refs, "")
    assert button.tag == "button"
    rendered = str(button.render())
    assert f'id:"{vm.TOGGLE_ID}"' in rendered
    assert f'"aria-controls":"{vm.LANES_ID}"' in rendered
    assert '"aria-expanded"' in rendered and '"false"' in rendered and '"true"' in rendered
    assert 'type:"button"' in rendered
    # both names are the server's, chosen by the state
    assert "name_folded" in rendered and "name_open" in rendered
    # the bubbles are pictures; the word «Ver más» / «Ver menos» is in the same button
    for word in (MORE_LABEL, LESS_LABEL):
        escaped = json.dumps(word)[1:-1]
        assert any(f in rendered for f in (word, escaped, escaped.replace("\\", "\\\\")))
    # the rx.cond is INSIDE the button: its children change, never the button
    assert len(button.children) == 1
    assert "cond_state" in str(button.children[0].render())
    assert not rendered.startswith("{'cond_state'")  # the button is never a branch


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
    assert "q-tl__ref-travel" in rendered and "data-tl-balloon" in rendered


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


def test_the_css_draws_44px_rows_hides_ver_mas_on_a_phone_and_respects_reduced_motion() -> None:
    from pathlib import Path

    css = (Path(__file__).parent.parent / "assets" / "qualify-creative.css").read_text(
        encoding="utf-8"
    )
    block = css[css.index(".q-tl__ref-toggle {") :]
    assert "height: 44px" in block[: block.index("}")]
    assert '.q-tl__ref-toggle[data-folded="1"] .q-tl__ref-toggle-more-word' in css
    assert '.q-tl__refs[data-folded="1"] .q-tl__ref-cols { inset: 0; }' in css
    assert "var(--q-ai-edge)" in block and "var(--amber-9)" in css
    reduced = css[css.index(".q-tl__name--ref-toggle") :]
    reduced = reduced[reduced.index("@media (prefers-reduced-motion: reduce)") :]
    assert ".q-tl__ref-travel" in reduced[: reduced.index("}\n}") + 3]
