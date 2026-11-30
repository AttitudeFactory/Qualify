"""m-25142725: the reference tracks' pure view model (`clip_refs_vm`) — rows, stacking,
the product's block, following an AI part, the contract's answer and the words. Offline
and pure: the contract's own functions are the judge, nothing is read or paid."""

from __future__ import annotations

import re
from typing import Any

import pytest
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import clip_refs_vm as vm

_T = "a0000000-0000-4000-8000-000000000001"


def _k(name: str) -> str:
    return f"uploads/{_T}/{name}"


#: own photo 0-2, «Nueva» 2-7, «Sigue a la anterior»-like other mode 7-12.
_MEDIA: list[dict[str, Any]] = [
    {"id": "f1", "key": _k("uno.jpg"), "kind": "photo", "dur": 2.0},
    {
        "id": "ai:p1",
        "key": "ai:p1",
        "kind": "ai",
        "src_start": 0.0,
        "src_end": 5.0,
        "src_len": 5.0,
        "entry": 0,
        "ai_n": 1,
    },
    {
        "id": "ai:p2",
        "key": "ai:p2",
        "kind": "ai",
        "src_start": 0.0,
        "src_end": 5.0,
        "src_len": 5.0,
        "entry": 1,
        "ai_n": 2,
    },
]
_SEGMENTS = [
    {"key": _k("uno.jpg"), "kind": "photo", "start_s": 0, "end_s": 2},
    {"key": "ai_part:0", "kind": "ai_part", "start_s": 0, "end_s": 5},
    {"key": "ai_part:1", "kind": "ai_part", "start_s": 0, "end_s": 5},
]
_ENTRIES = [
    {"mode": "reference", "seconds": 5, "description": "Una arepa"},
    {"mode": "reference", "seconds": 5, "description": "Una mano"},
]
_TOTAL = 12.0


@pytest.fixture(autouse=True)
def _on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")


def _plan(items: list[dict[str, Any]], entries: list[dict[str, Any]] = _ENTRIES) -> dict:
    return vm.plan(items, _SEGMENTS, entries, vm.ai_spans(_MEDIA), _TOTAL)


def test_the_ai_parts_spans_are_the_tracks() -> None:
    spans = vm.ai_spans(_MEDIA)
    assert [(s["n"], s["entry"], s["start"], s["end"]) for s in spans] == [
        (1, 0, 2.0, 7.0),
        (2, 1, 7.0, 12.0),
    ]
    assert vm.edges_of(spans) == [2.0, 7.0, 12.0]


def test_a_reference_applies_when_it_overlaps_more_than_005_s() -> None:
    touching = vm.new_item([], "photo", [_k("a.png")], 0.0, 2.05)  # 0,05 s: not enough
    over = vm.new_item([touching], "photo", [_k("b.png")], 0.0, 2.1)
    both = vm.new_item([touching, over], "photo", [_k("c.png")], 6.0, 8.0)
    plan = _plan([touching, over, both])
    assert touching["uid"] in plan["unused"]
    assert plan["used_by"][over["uid"]] == [1]
    assert plan["used_by"][both["uid"]] == [1, 2]
    assert vm.used_text([1, 2]) == "Se usa en las partes con IA 1 y 2."
    assert vm.used_text([1]) == "Se usa en la parte con IA 1."
    assert vm.used_text([1, 2, 3]) == "Se usa en las partes con IA 1, 2 y 3."
    assert vm.used_text([]) == contract_ai.reference_text("reference_unused")


def test_videos_and_audios_only_apply_to_nueva_photos_to_every_mode() -> None:
    video = vm.new_item([], "video", [_k("v.mp4")], 8.0, 10.0)
    photo = vm.new_item([video], "photo", [_k("p.png")], 8.0, 10.0)
    entries = [_ENTRIES[0], {**_ENTRIES[1], "mode": "extend"}]
    plan = vm._plan_here(
        [video, photo],
        entries,
        vm.ai_spans(_MEDIA),
        _TOTAL,
        {"parts": [], "used_by": {}, "ignored": {}, "unused": [], "caps": {}},
    )
    assert plan["ignored"] == {video["uid"]: [2]}
    assert plan["used_by"] == {photo["uid"]: [2]}


def test_the_cap_is_the_models_and_a_part_over_it_is_said_everywhere() -> None:
    cap = contract_ai.reference_caps()["photo"]
    items: list[dict[str, Any]] = []
    for n in range(cap + 1):
        items.append(vm.new_item(items, "photo", [_k(f"p{n}.png")], 2.0, 7.0))
    plan = _plan(items)
    (part,) = [p for p in plan["parts"] if p["entry"] == 0]
    assert part["over"] == {"photo": cap} and part["counts"]["photo"] == cap + 1
    card = vm.cap_card("photo", 1, cap + 1, cap)
    assert vm.over_lines(plan) == [card]
    assert vm.part_problem(plan, 0) == contract_ai.reference_text(
        "too_many_references", kind="photo"
    )
    (col1, col2) = vm.columns(vm.ai_spans(_MEDIA), plan)
    assert (col1["tone"], col1["cap"]) == ("warn", f"⚠ {cap + 1} fotos · máx. {cap}")
    assert (col2["tone"], col2["cap"]) == ("", "")
    assert vm.room_for(_plan(items[:cap]), 0, "photo") == vm.cap_full("photo", 1, cap)
    assert vm.room_for(_plan(items[: cap - 1]), 0, "photo") == ""
    assert vm.cap_card("video", 2, 4, 3) == (
        "La parte con IA 2 tiene 4 videos de referencia y la IA usa hasta 3. "
        "Quita uno o muévelo a otra parte para seguir."
    )
    assert vm.cap_full("video", 2, 3).endswith("Quita uno para agregar otro.")
    assert vm.cap_full("photo", 1, 9).endswith("Quita una para agregar otra.")


def test_overlapping_references_stack_and_rows_come_and_go() -> None:
    a = vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0)
    b = vm.new_item([a], "photo", [_k("b.png")], 3.0, 5.0)
    c = vm.new_item([a, b], "video", [_k("c.mp4")], 3.0, 5.0)
    assert (a["row"], b["row"], c["row"]) == (0, 1, 0)  # a kind's rows are its own
    items = vm.shift([a, b, c], b["uid"], 8.0, _TOTAL, row=0)
    assert {i["uid"]: i["row"] for i in items} == {a["uid"]: 0, b["uid"]: 0, c["uid"]: 0}
    items = vm.shift(items, b["uid"], 4.0, _TOTAL, row=0)  # over «a»: back to a row of its own
    assert {i["uid"]: i["row"] for i in items}[b["uid"]] == 1
    rows = vm.rows(items, _plan(items), _TOTAL)
    lanes, names, folded = vm.lanes(rows)
    assert [n["name"] for n in names] == [
        "Fotos de referencia 1",
        "Fotos de referencia 2",
        "Videos de referencia",
    ]
    assert [len(lane) for lane in lanes] == [1, 1, 1]
    assert folded == "Sin audios de referencia"
    assert vm.folded_text(["photo", "video", "audio"]) == "Sin referencias todavía"
    assert vm.folded_text(["video", "audio"]) == "Sin videos ni audios de referencia"
    assert vm.lanes([]) == ([], [], "Sin referencias todavía")
    assert vm.first_folded_kind(["video", "audio"]) == "video"


def test_times_stick_to_the_ai_parts_edges_and_stay_inside_the_video() -> None:
    edges = vm.edges_of(vm.ai_spans(_MEDIA))
    a = vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0)
    (moved,) = vm.set_time([a], a["uid"], 2.2, 6.8, _TOTAL, edges=edges)
    assert (moved["start"], moved["end"]) == (2.0, 7.0)
    (short,) = vm.set_time([a], a["uid"], 5.0, 5.2, _TOTAL, edges=())
    assert short["end"] - short["start"] == vm.MIN_S
    (late,) = vm.shift([a], a["uid"], 30.0, _TOTAL, edges=edges)
    assert (late["start"], late["end"]) == (7.0, 12.0)
    (pulled,) = vm.shift([a], a["uid"], 6.8, _TOTAL, edges=edges)
    assert pulled["start"] == 7.0  # its start sticks to the part's edge


def test_the_products_block_is_whole_and_counts_each_photo() -> None:
    owner = vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0)
    items = vm.product_item(
        [owner],
        "b0000000-0000-4000-8000-000000000002",
        "Combo",
        [_k("p1.jpg"), _k("p2.jpg"), _k("video.mp4")],
    )
    product = next(i for i in items if i["origin"] == "product")
    assert product["keys"] == [_k("p1.jpg"), _k("p2.jpg")]  # photos only
    assert product["row"] == 0 and next(i for i in items if i is not product)["row"] == 1
    (resolved,) = [i for i in vm.resolved(items, 9.5) if i["origin"] == "product"]
    assert (resolved["start"], resolved["end"]) == (0.0, 9.5)
    refs = vm.brief_references(items, _TOTAL)
    assert [(r["key"], r["origin"]) for r in refs] == [
        (_k("p1.jpg"), "product"),
        (_k("p2.jpg"), "product"),
        (_k("a.png"), "owner"),
    ]
    assert vm.label_of(product, {}) == "Combo · 2 fotos"
    assert vm.without_product(items) == [{**next(i for i in items if i is not product), "row": 0}]
    one = vm.remove_key(items, product["uid"], _k("p1.jpg"))
    assert next(i for i in one if i["origin"] == "product")["keys"] == [_k("p2.jpg")]
    gone = vm.remove_key(one, product["uid"], _k("p2.jpg"))
    assert not any(i["origin"] == "product" for i in gone)


def test_a_reference_whole_under_a_moved_part_follows_it() -> None:
    under = vm.new_item([], "photo", [_k("a.png")], 3.0, 6.0)
    across = vm.new_item([under], "photo", [_k("b.png")], 6.0, 8.0)
    alone = vm.new_item([under, across], "photo", [_k("c.png")], 0.0, 1.5)
    before = {"ai:p1": (2.0, 7.0), "ai:p2": (7.0, 12.0)}
    after = {"ai:p1": (0.0, 5.0), "ai:p2": (7.0, 12.0)}
    items, went, stayed = vm.follow([under, across, alone], before, after, _TOTAL)
    by = {i["uid"]: (i["start"], i["end"]) for i in items}
    assert by[under["uid"]] == (1.0, 4.0)
    assert by[across["uid"]] == (6.0, 8.0) and by[alone["uid"]] == (0.0, 1.5)
    assert (went, stayed) == (["ai:p1"], [across["uid"]])
    assert vm.follow([under], before, before, _TOTAL)[1:] == ([], [])
    # UX review: only one stayed, under two parts — it is named
    numbers = vm.numbers_of(items, _TOTAL)
    assert vm.parts_under(across, before) == ["ai:p1", "ai:p2"]
    assert vm.stayed_line([across], numbers, [2, 1]) == (
        "La foto de referencia 3 no se movió: estaba debajo de las partes con IA 1 y 2. "
        "Revisa si la quieres en una sola."
    )
    video = {**across, "kind": "video"}
    assert vm.stayed_line([video], {across["uid"]: 1}, [1, 2]) == (
        "El video de referencia 1 no se movió: estaba debajo de las partes con IA 1 y 2. "
        "Revisa si lo quieres en una sola."
    )
    # several, or under one part only: the words of before
    assert vm.stayed_line([across, alone], numbers, [1, 2]) == vm.STAYED_LINE
    assert vm.stayed_line([across], numbers, [1]) == vm.STAYED_LINE
    assert vm.follow_line([1]) == "Las referencias de la parte con IA 1 se movieron con ella."
    assert vm.follow_line([1, 2]) == "Las referencias se movieron con su parte con IA."
    # a shorter part keeps its reference inside it
    shorter = {"ai:p1": (2.0, 4.0), "ai:p2": (4.0, 9.0)}
    (inside,), _went, _stayed = vm.follow([under], before, shorter, _TOTAL)
    assert (inside["start"], inside["end"]) == (3.0, 4.0)


def test_rows_panel_and_box_say_what_each_reference_is_for() -> None:
    a = vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0)
    b = vm.new_item([a], "audio", [_k("b.mp3")], 0.0, 1.5)
    plan = _plan([a, b])
    rows = {r["id"]: r for r in vm.rows([a, b], plan, _TOTAL)}
    row = rows[vm.ref_id(a["uid"])]
    assert row["kind"] == "refphoto" and row["label"] == "Foto de referencia 1"
    assert row["name"] == "Foto de referencia 1, de 0:02 a 0:07. Se usa en la parte con IA 1."
    assert row["help_id"] == vm.HELP_ID and row["ref_tag"] == ""
    assert rows[vm.ref_id(b["uid"])]["ref_tag"] == vm.UNUSED_TAG
    panel = vm.panel(b, plan, _TOTAL)
    assert panel["copy"] == "" and panel["off"] == "1"  # an audio never goes in the video
    assert panel["used"].endswith(vm.UNUSED_HELP)
    assert vm.panel(a, plan, _TOTAL)["copy"] == "1"
    (box,) = vm.ai_box([a, b], plan, 0, _TOTAL)
    assert box["name"] == "Foto de referencia 1" and box["ignored"] == ""
    assert vm.slug([a, b], vm.ref_id(a["uid"]), _TOTAL) == "referencia-foto-1"


def test_the_nearest_join_and_the_kinds_files() -> None:
    assert [vm.nearest_join(_MEDIA, t) for t in (0.4, 1.5, 4.0, 6.5, 11.9)] == [0, 1, 1, 2, 3]
    assert [vm.kind_of_key(k) for k in ("a.PNG", "b.mov", "c.wav", "d.webm")] == [
        "photo",
        "video",
        "audio",
        "",
    ]


def test_the_words_never_say_timeline_track_or_capa() -> None:
    words = [
        value
        for name, value in vars(vm).items()
        if name.isupper() and isinstance(value, str) and " " in value
    ]
    for text in words:
        lower = re.sub(r"\{[^}]*\}", "", text).lower()  # not its placeholders
        for banned in ("timeline", "track", "capa", "línea de tiempo"):
            assert banned not in lower, (banned, text)
    assert len(vm.ADD_LABEL) <= 16  # the orbit's pill (design system §5.9, rule 3)


def test_the_live_line_says_where_it_is_used_now_with_its_article() -> None:
    a = vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0)
    v = vm.new_item([a], "video", [_k("v.mp4")], 0.0, 1.5)
    numbers = vm.numbers_of([a, v], _TOTAL)
    assert (
        vm.now_line(a, numbers, [2]) == "Ahora la foto de referencia 1 se usa en la parte con IA 2."
    )
    assert vm.now_line(a, numbers, [1, 2]) == (
        "Ahora la foto de referencia 1 se usa en las partes con IA 1 y 2."
    )
    assert vm.now_line(v, numbers, []) == (
        "Ahora el video de referencia 1 no está debajo de ninguna parte con IA: la IA no lo usa."
    )
    product = {
        **vm.new_item([], "photo", [_k("p.jpg")], 0, 1),
        "origin": "product",
        "name": "Combo Vecino",
    }
    assert vm.now_line(product, {}, [1, 2]) == (
        "Ahora las fotos de Combo Vecino se usan en las partes con IA 1 y 2."
    )
    assert vm.now_line(product, {}, []).endswith(
        "no están debajo de ninguna parte con IA: la IA no las usa."
    )
    assert vm.removed_line(v, numbers) == "Quitaste el video de referencia 1."
    assert vm.TOO_MANY.startswith(f"Ya tienes {vm.REFERENCES_MAX} referencias")


def test_two_references_that_follow_onto_one_row_never_overlap() -> None:
    a = vm.new_item([], "photo", [_k("a.png")], 2.0, 4.0)
    b = vm.new_item([a], "photo", [_k("b.png")], 4.0, 7.0)  # same row, one after the other
    assert (a["row"], b["row"]) == (0, 0)
    # «b»'s part moves 3 s left: it lands over «a» on their row — it goes to a free row
    before = {"ai:p1": (2.0, 4.0), "ai:p2": (4.0, 7.0)}
    after = {"ai:p1": (2.0, 4.0), "ai:p2": (1.0, 4.0)}
    items, went, _stayed = vm.follow([a, b], before, after, _TOTAL)
    by = {i["uid"]: i for i in items}
    assert went == ["ai:p2"]
    assert (by[b["uid"]]["start"], by[b["uid"]]["end"]) == (1.0, 4.0)
    assert by[b["uid"]]["row"] != by[a["uid"]]["row"]


def test_a_cut_into_a_joined_part_or_out_when_too_little_is_left() -> None:
    a = vm.new_item([], "photo", [_k("a.png")], 11.0, 12.2)
    b = vm.new_item([a], "photo", [_k("b.png")], 11.8, 13.0)
    items = vm.fit_into([a, b], [a["uid"], b["uid"]], (2.0, 12.0))
    assert [(i["start"], i["end"]) for i in items] == [(11.0, 12.0)]


# -- m-25142725 (live, 375 px): a reference stacked on a lower row counts as the first ---


def _two_stacked(second: str = "b.png") -> list[dict[str, Any]]:
    """«Foto de referencia 1» and a second one on the next row, both over AI part 1."""
    a = vm.new_item([], "photo", [_k("a.png")], 2.0, 7.0)
    b = vm.new_item([a], "photo", [_k(second)], 2.0, 7.0)
    assert (a["row"], b["row"]) == (0, 1)
    return [a, b]


@pytest.mark.parametrize("second", ["b.png", "a.png"], ids=["two-photos", "same-photo-twice"])
def test_two_stacked_photos_under_one_part_are_both_used(second: str) -> None:
    items = _two_stacked(second)
    plan = _plan(items)
    assert plan["used_by"] == {items[0]["uid"]: [1], items[1]["uid"]: [1]}
    assert plan["unused"] == []
    rows = vm.rows(items, plan, _TOTAL)
    assert [r["ref_tag"] for r in rows] == ["", ""]
    assert [r["ref_off"] for r in rows] == ["", ""]
    assert rows[1]["name"] == "Foto de referencia 2, de 0:02 a 0:07. Se usa en la parte con IA 1."
    (part,) = [p for p in plan["parts"] if p["entry"] == 0]
    assert part["uses"]["photo"] == [items[0]["uid"], items[1]["uid"]]
    assert [b["name"] for b in vm.ai_box(items, plan, 0, _TOTAL)] == [
        "Foto de referencia 1",
        "Foto de referencia 2",
    ]
    assert vm.panel(items[1], plan, _TOTAL)["used"] == "Se usa en la parte con IA 1."
    # the brief carries both, the second on its row; the contract takes each file once
    refs = vm.brief_references(items, _TOTAL)
    assert [(r["key"], r["row"]) for r in refs] == [(_k("a.png"), 0), (_k(second), 1)]
    brief = vm.brief_of(_SEGMENTS, _ENTRIES, refs)
    first = contract_ai.references_for_parts(brief)[0]
    assert [r.key for r in first.photos] == list(dict.fromkeys([_k("a.png"), _k(second)]))
    notices = contract_ai.reference_notices(brief)
    assert not [n for n in notices if n.code == "reference_unused"]


def test_the_cap_counts_the_photos_on_every_row() -> None:
    cap = contract_ai.reference_caps()["photo"]
    items: list[dict[str, Any]] = []
    for n in range(cap + 1):
        # two side by side per row along the part, the rest stacked on rows under them
        start, end = (2.0, 4.5) if n % 2 else (4.5, 7.0)
        items.append(vm.new_item(items, "photo", [_k(f"p{n}.png")], start, end))
    assert max(i["row"] for i in items) >= 1
    plan = _plan(items)
    (part,) = [p for p in plan["parts"] if p["entry"] == 0]
    assert part["counts"]["photo"] == cap + 1 and part["over"] == {"photo": cap}
    assert vm.over_lines(plan) == [vm.cap_card("photo", 1, cap + 1, cap)]  # card, «Siguiente»
    col = vm.columns(vm.ai_spans(_MEDIA), plan)[0]
    assert (col["tone"], col["cap"]) == ("warn", f"⚠ {cap + 1} fotos · máx. {cap}")
    rows = vm.rows(items, plan, _TOTAL)
    assert {r["warn"] for r in rows} == {"1"}  # every row's blocks, not only the first's
    assert vm.room_for(plan, 0, "photo") == vm.cap_full("photo", 1, cap)


def test_two_stacked_references_follow_their_part() -> None:
    items = _two_stacked()
    before = {"ai:p1": (2.0, 7.0), "ai:p2": (7.0, 12.0)}
    after = {"ai:p1": (5.0, 10.0), "ai:p2": (0.0, 5.0)}
    moved, went, stayed = vm.follow(items, before, after, _TOTAL)
    assert [(i["start"], i["end"], i["row"]) for i in moved] == [(5.0, 10.0, 0), (5.0, 10.0, 1)]
    assert (went, stayed) == (["ai:p1", "ai:p1"], [])


def test_two_stacked_references_go_with_their_part() -> None:
    items = _two_stacked()
    spans = {"ai:p1": (2.0, 7.0), "ai:p2": (7.0, 12.0)}
    assert vm.whole_under(items, spans, "ai:p1") == [items[0]["uid"], items[1]["uid"]]
    assert vm.whole_under(items, spans, "ai:p2") == []


# -- m-25142725: references drawn over each other on one row ---------------------------

_NO_PLAN: dict[str, Any] = {"parts": [], "used_by": {}, "ignored": {}, "unused": [], "caps": {}}


def _clashes(items: list[dict[str, Any]], total: float) -> list[tuple[str, str]]:
    """Two blocks of one kind over each other on one row, as the timeline draws them."""
    drawn = vm.rows(items, _NO_PLAN, total)
    out = []
    for n, a in enumerate(drawn):
        for b in drawn[n + 1 :]:
            if (a["kind"], a["lane"]) != (b["kind"], b["lane"]):
                continue
            a0, a1 = float(a["start"]), float(a["start"]) + float(a["length"])
            b0, b1 = float(b["start"]), float(b["start"]) + float(b["length"])
            if a0 < b1 - 1e-6 and b0 < a1 - 1e-6:
                out.append((a["id"], b["id"]))
    return out


def _stored_clashes(items: list[dict[str, Any]], total: float) -> list[tuple[str, str]]:
    """The same, on the rows the state STORES (`rows` must never have to fix them)."""
    fitted = vm.resolved(items, total)
    out = []
    for n, a in enumerate(fitted):
        for b in fitted[n + 1 :]:
            if a["kind"] != b["kind"] or int(a["row"]) != int(b["row"]):
                continue
            if a["start"] < b["end"] - 1e-6 and b["start"] < a["end"] - 1e-6:
                out.append((str(a["uid"]), str(b["uid"])))
    return out


def test_an_owners_photo_never_lands_on_the_products_row() -> None:
    # the product's block is stored at 0…0 and follows the whole video: it takes its row
    items = vm.product_item([], "prod-1", "Arepa", [_k("p1.jpg"), _k("p2.jpg")])
    new = vm.new_item(items, "photo", [_k("mia.jpg")], 2.0, 7.0)
    assert new["row"] == 1
    items = vm.compact([*items, new])
    assert _clashes(items, _TOTAL) == [] and _stored_clashes(items, _TOTAL) == []


def test_one_laid_against_a_move_no_sync_saw_is_taken_apart() -> None:
    # as `_clip_refs_store` with a pending move: the old one follows its part onto the new
    # one's seconds, both on row 0 — the system moved the old one, so IT gives way; the
    # one the owner just put keeps its row
    old = [vm.new_item([], "photo", [_k("a.jpg")], 5.0, 10.0)]
    new = vm.new_item(old, "photo", [_k("n.jpg")], 10.0, 15.0)
    moved, _went, _stayed = vm.follow(
        old, {"B": [5.0, 10.0]}, {"N": [5.0, 10.0], "B": [10.0, 15.0]}, 15.0
    )
    items = vm.restack([*moved, new], 15.0, {old[0]["uid"]})
    assert [(i["uid"], i["start"], i["row"]) for i in items] == [
        (old[0]["uid"], 10.0, 1),
        (new["uid"], 10.0, 0),
    ]
    assert _clashes(items, 15.0) == []
    # without movers: the one that starts later goes (a tie: the items' order)
    plain = vm.restack([*moved, new], 15.0)
    assert [i["row"] for i in plain] == [0, 1]


def _on_row(name: str, a: float, b: float, row: int, uid: str) -> dict[str, Any]:
    return {**vm.new_item([], "photo", [_k(name)], a, b), "uid": uid, "row": row}


def test_a_refused_row_sends_it_back_to_its_own_row() -> None:
    # code review: A on row 0 (5-8), B on row 1 (0-3), X on row 2 (1-2); ↑ asks row 1,
    # taken by B — X stays on row 2 (it never slips into row 0, free in its seconds)
    items = [
        _on_row("a.jpg", 5.0, 8.0, 0, "A"),
        _on_row("b.jpg", 0.0, 3.0, 1, "B"),
        _on_row("x.jpg", 1.0, 2.0, 2, "X"),
    ]
    assert vm.row_refusal(items, "X", 1.0, _TOTAL, row=1) == ("taken", "", True)
    out = vm.shift(items, "X", 1.0, _TOTAL, row=1)
    assert {i["uid"]: i["row"] for i in out} == {"A": 0, "B": 1, "X": 2}
    # its own row taken too in the new seconds: it goes to the first free one
    crowded = [*items, _on_row("c.jpg", 5.0, 7.0, 2, "C")]
    assert vm.row_refusal(crowded, "X", 5.0, _TOTAL, row=0) == ("taken", "", False)
    rows = {i["uid"]: i["row"] for i in vm.shift(crowded, "X", 5.0, _TOTAL, row=0)}
    assert rows["X"] == 1  # B's row is free at 5-6
    # a row it can take is never refused
    assert vm.row_refusal(items, "X", 1.0, _TOTAL, row=0) == ("", "", True)
    assert {i["uid"]: i["row"] for i in vm.shift(items, "X", 1.0, _TOTAL, row=0)}["X"] == 0


def test_row_refused_line_names_the_product_and_where_it_went() -> None:
    photo = vm.new_item([], "photo", [_k("a.jpg")], 2.0, 7.0)
    video = vm.new_item([], "video", [_k("a.mp4")], 2.0, 7.0)
    numbers = {photo["uid"]: 2}
    assert vm.row_refused_line(photo, numbers, "Combo") == (
        "Esa fila es para las fotos de Combo: tu foto se quedó en su fila."
    )
    assert vm.row_refused_line(video, numbers, "Combo", kept=False) == (
        "Esa fila es para las fotos de Combo: tu video pasó a otra fila libre."
    )
    assert vm.row_refused_line(photo, numbers, kept=False) == (
        "Esa fila ya está ocupada en esos segundos: la foto de referencia 2 pasó a otra fila libre."
    )


def test_stayed_line_names_the_only_one_under_two_parts() -> None:
    one = vm.new_item([], "photo", [_k("a.jpg")], 5.0, 9.0)
    assert vm.stayed_line([one], {one["uid"]: 1}, [1, 2]) == (
        "La foto de referencia 1 no se movió: estaba debajo de las partes con IA 1 y 2. "
        "Revisa si la quieres en una sola."
    )


def test_follow_lets_what_a_shorter_video_cut_give_way() -> None:
    # Z (6-8) is cut onto 4-5 by a 5 s video, where Y (4-5) sat untouched on its row:
    # Z gives way although it comes first
    z = _on_row("z.jpg", 6.0, 8.0, 0, "Z")
    y = _on_row("y.jpg", 4.0, 5.0, 0, "Y")
    assert vm.cut([z, y], 5.0) == {"Z"}
    out, _went, _stayed = vm.follow([z, y], {"p": (0.0, 1.0)}, {"p": (0.0, 2.0)}, 5.0)
    assert {i["uid"]: i["row"] for i in out} == {"Z": 1, "Y": 0}
    assert [i["row"] for i in vm.restack([z, y], 5.0)] == [0, 1]  # without it: Z first


def test_what_the_system_moved_gives_way_and_what_nobody_touched_stays() -> None:
    # code review: X (2-4) under p1 (2-5) and Y (6-8), both on row 0; p1 moves to 5-8 —
    # X follows onto Y's seconds: X goes down, Y (nobody touched it) stays
    x = vm.new_item([], "photo", [_k("x.jpg")], 2.0, 4.0)
    y = vm.new_item([x], "photo", [_k("y.jpg")], 6.0, 8.0)
    assert (x["row"], y["row"]) == (0, 0)
    out, went, stayed = vm.follow([x, y], {"ai:p1": (2.0, 5.0)}, {"ai:p1": (5.0, 8.0)}, 12.0)
    rows = {i["uid"]: (i["start"], i["end"], i["row"]) for i in out}
    assert rows[x["uid"]] == (5.0, 7.0, 1) and rows[y["uid"]] == (6.0, 8.0, 0)
    assert (went, stayed) == (["ai:p1"], [])
    # a shorter video: what it cut gives way, what it left alone stays
    a = vm.new_item([], "photo", [_k("a.jpg")], 3.0, 5.0)  # untouched by a 5 s video
    b = vm.new_item([a], "photo", [_k("b.jpg")], 6.0, 8.0)  # cut to 4,5-5
    assert vm.cut([a, b], 5.0) == {b["uid"]}
    assert [i["row"] for i in vm.restack([b, a], 5.0, vm.cut([a, b], 5.0))] == [1, 0]


def test_a_shorter_video_never_cuts_two_onto_one_row() -> None:
    items: list[dict[str, Any]] = []
    for name, a, b in (("a.jpg", 3.0, 4.6), ("b.jpg", 6.0, 8.0)):
        items.append(vm.new_item(items, "photo", [_k(name)], a, b))
    assert [i["row"] for i in items] == [0, 0]
    # a part trimmed: the video is 5 s now — both cut into 4,5…5
    assert _clashes(items, 5.0) == []  # the drawing is honest even before the state
    assert vm.cut(items, 5.0) == {items[1]["uid"]}  # only the second was cut in
    stacked = vm.restack(items, 5.0)
    assert [i["row"] for i in stacked] == [0, 1]
    # only the rows change, never the stored seconds
    assert [(i["start"], i["end"]) for i in stacked] == [(3.0, 4.6), (6.0, 8.0)]


def test_restack_is_stable_and_leaves_what_does_not_clash_alone() -> None:
    items = vm.product_item([], "prod-1", "Arepa", [_k("p1.jpg")])
    items = [*items, vm.new_item(items, "photo", [_k("a.jpg")], 2.0, 7.0)]
    items = [*items, vm.new_item(items, "photo", [_k("b.jpg")], 7.0, 12.0)]
    items = [*items, vm.new_item(items, "video", [_k("c.mp4")], 2.0, 7.0)]
    assert vm.restack(items, _TOTAL) == vm.compact(items)
    assert vm.restack(vm.restack(items, _TOTAL), _TOTAL) == vm.restack(items, _TOTAL)
    # a clash on row 1: only the later one goes, to the first row free for it
    clash = [*items, {**vm.new_item(items, "photo", [_k("d.jpg")], 4.0, 6.0), "row": 1}]
    rows = {str(i["uid"]): i["row"] for i in vm.restack(clash, _TOTAL)}
    assert [rows[str(i["uid"])] for i in clash] == [0, 1, 1, 0, 2]


@pytest.mark.parametrize("total", [_TOTAL, 9.0, 4.0])
def test_no_two_of_a_kind_ever_overlap_on_a_row(total: float) -> None:
    edges = [2.0, 7.0, 12.0]
    items = vm.product_item([], "prod-1", "Arepa", [_k("p1.jpg")])
    for name, a, b in (("a.jpg", 2.0, 7.0), ("b.jpg", 3.0, 6.0), ("c.jpg", 6.0, 11.0)):
        items = vm.restack([*items, vm.new_item(items, "photo", [_k(name)], a, b)], total)
        assert _stored_clashes(items, total) == [] and _clashes(items, total) == []
    items = vm.restack([*items, vm.new_item(items, "video", [_k("v.mp4")], 2.0, 7.0)], total)
    items = vm.product_item(items, "prod-2", "Combo", [_k("p2.jpg")])
    assert _stored_clashes(items, total) == []
    uids = [str(i["uid"]) for i in items if not i.get("whole")]
    for uid in uids:
        items = vm.set_time(items, uid, 1.0, 9.0, total, edges=edges)
        assert _stored_clashes(items, total) == [], ("set_time", uid)
        items = vm.shift(items, uid, 0.0, total, edges=edges, row=0)
        assert _stored_clashes(items, total) == [], ("shift", uid)
    items, _went, _stayed = vm.follow(items, {"ai:p1": (2.0, 7.0)}, {"ai:p1": (5.0, 10.0)}, total)
    assert _stored_clashes(items, total) == []
    shorter = vm.restack(items, total - 3.0)  # the video got shorter
    assert _stored_clashes(shorter, total - 3.0) == [] and _clashes(items, total - 3.0) == []


# -- m-25142725: the references that slide with their AI part while it is dragged --------


@pytest.mark.parametrize(
    "spans",
    [
        {"ai:p1": (2.0, 7.0), "ai:p2": (7.0, 12.0)},
        # a join: p2 laid 0,4 s over p1's end
        {"ai:p1": (2.0, 7.0), "ai:p2": (6.6, 11.6)},
    ],
)
def test_follow_owner_is_the_rule_of_follow_and_whole_under(
    spans: dict[str, tuple[float, float]],
) -> None:
    items = vm.product_item([], "prod-1", "Arepa", [_k("p1.jpg")])
    for name, a, b in (
        ("in1.jpg", 2.0, 7.0),  # whole under p1
        ("join.jpg", 3.0, 6.8),  # into the join: still p1's
        ("across.jpg", 5.0, 9.0),  # under both: stays
        ("in2.jpg", 8.0, 11.5),  # whole under p2
        ("none.jpg", 0.0, 1.5),  # under none
    ):
        items = [*items, vm.new_item(items, "photo", [_k(name)], a, b)]
    owner = vm.follow_owner(items, spans)
    uid = {str(i["keys"][0]).rpartition("/")[2]: str(i["uid"]) for i in items}
    assert owner == {uid["in1.jpg"]: "ai:p1", uid["join.jpg"]: "ai:p1", uid["in2.jpg"]: "ai:p2"}
    for pid in spans:
        assert vm.whole_under(items, spans, pid) == [u for u, p in owner.items() if p == pid]
    # `follow` moves exactly the ones `follow_owner` names under the part that moved
    moved_spans = {**spans, "ai:p1": (spans["ai:p1"][0] + 1.0, spans["ai:p1"][1] + 1.0)}
    out, went, stayed = vm.follow(items, spans, moved_spans, 20.0)
    before = {str(i["uid"]): i["start"] for i in items}
    shifted = {str(i["uid"]) for i in out if abs(i["start"] - before[str(i["uid"])]) > 1e-6}
    assert shifted == {u for u, p in owner.items() if p == "ai:p1"}
    assert went == ["ai:p1", "ai:p1"] and stayed == [uid["across.jpg"]]


def test_each_row_and_column_says_the_ai_part_it_slides_with() -> None:
    items = vm.product_item([], "prod-1", "Arepa", [_k("p1.jpg")])
    items = [*items, vm.new_item(items, "photo", [_k("a.jpg")], 2.0, 7.0)]
    items = [*items, vm.new_item(items, "photo", [_k("b.jpg")], 5.0, 9.0)]
    spans = vm.ai_spans(_MEDIA)
    drawn = vm.rows(items, _NO_PLAN, _TOTAL, spans=spans)
    assert [r["follow"] for r in drawn] == ["", "ai:p1", ""]
    assert [r["follow"] for r in vm.rows(items, _NO_PLAN, _TOTAL)] == ["", "", ""]
    assert [c["id"] for c in vm.columns(spans, _NO_PLAN)] == ["ai:p1", "ai:p2"]
