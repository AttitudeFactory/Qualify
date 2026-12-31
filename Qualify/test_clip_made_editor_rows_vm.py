"""m-25389196: a made Clip drawn on the shared timeline, and its codes in the owner's words."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
from qualify_api.creative.clip_avatar import AVATAR_EFFECT_TEXT
from qualify_creative.schemas import EffectUse, SourceSegment, VideoTextLayer

from . import clip_editor_vm, clip_joins_vm
from . import clip_made_editor_rows_vm as rows_vm
from . import clip_made_editor_vm as vm
from .test_clip_made_editor_vm import (
    AVATAR,
    OWN,
    PART,
    PHOTO,
    TENANT,
    _brief,
    _full,
    _two_texts,
)
from .ui import timeline_vm


@pytest.fixture(autouse=True)
def _joins_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_joins_vm, "joins_enabled", lambda: True)


def test_the_blocks_are_drawn_in_order_with_the_seconds_they_really_take() -> None:
    clip = _full()
    items = rows_vm.media(clip)
    rows, _frames = rows_vm.media_rows(clip, items)

    assert [item["kind"] for item in items] == ["photo", "video", "ai", "avatar", "video"]
    assert [float(row["start"]) for row in rows] == [0, 2, 3.5, 8.5, 11.5]
    assert clip_editor_vm.media_total(items) == vm.total_seconds(clip) == 15.5
    assert rows_vm.block_name(items, "block-3") == "Parte con IA 1"


def test_only_what_can_be_cut_has_bars() -> None:
    clip = _full()
    rows, _frames = rows_vm.media_rows(clip, rows_vm.media(clip))
    bars = {row["id"]: bool(row["handles"]) for row in rows}

    assert bars == {
        "block-1": True,
        "block-2": True,
        "block-3": True,
        "block-4": False,  # the avatar only moves or goes
        "block-5": True,
    }


def test_a_part_that_cannot_be_trimmed_has_no_bars() -> None:
    clip = _full()
    part = dataclasses.replace(clip.blocks[2], made=None, trim_code="trim_unknown_length")
    clip = dataclasses.replace(clip, blocks=(*clip.blocks[:2], part, *clip.blocks[3:]))
    rows, _frames = rows_vm.media_rows(clip, rows_vm.media(clip))

    assert rows_vm.trim_of(clip, "block-3") is None
    assert not rows[2]["handles"]
    assert rows[2]["ai_state_word"].startswith("Parte con IA 1")


def test_a_photo_at_its_shortest_says_so() -> None:
    clip = vm.trim_block(_full(), "block-1", 0, 1).clip
    rows, _frames = rows_vm.media_rows(clip, rows_vm.media(clip))
    assert rows[0]["limit"].startswith("La foto ya está en 1 segundo")


def test_a_long_text_is_named_by_its_first_words() -> None:
    clip = _full()
    long = clip.texts[2].value.model_copy(update={"text": "Hoy dos por uno en todos\nlos sabores"})
    clip = dataclasses.replace(
        clip, texts=(*clip.texts[:2], dataclasses.replace(clip.texts[2], value=long))
    )
    assert rows_vm.item_names(clip, ["text-3"]) == ["«Hoy dos por uno en todo…»"]


def test_a_missing_file_marks_its_block_and_names_it() -> None:
    clip = _full()
    items = rows_vm.media(clip)
    rows, _frames = rows_vm.media_rows(clip, items, missing=["block-1"])

    assert [row["warn"] for row in rows] == ["1", "", "", "", ""]
    assert rows_vm.missing_text(items, ["block-1"]) == (
        "Ya no encontramos Foto 1. Quita ese bloque para guardar tus cambios."
    )
    assert rows_vm.missing_text(items, [i["id"] for i in items]) == (
        "Ya no encontramos los archivos de este video, así que no se puede editar."
    )
    assert rows_vm.missing_text(items, []) == ""


def test_the_joins_say_what_is_there_and_not_beside_an_avatar() -> None:
    clip = _full()
    items = rows_vm.media(clip)
    rows, _frames = rows_vm.media_rows(clip, items)
    joins = {row["id"]: row for row in rows_vm.join_rows(clip, items, rows, "block-3")}

    assert joins["block-3"]["kind"] == clip_joins_vm.FADE
    assert joins["block-4"]["offered"] == clip_joins_vm.CUT


def test_texts_and_effects_show_with_their_bars_and_the_help_of_the_arrows() -> None:
    clip = _full()
    layers = rows_vm.overlays(clip, 15.5)
    texts, lanes, names = rows_vm.overlay_rows(layers, 15.5)
    effects = [row for lane in lanes for row in lane]

    assert [row["id"] for row in texts] == ["text-1", "text-2", "text-3"]
    assert [row["id"] for row in effects] == ["effect-2", "effect-3"]
    assert all(row["handles"] == "1" for row in (*texts, *effects))
    assert {row["help"] for row in (*texts, *effects)} == {timeline_vm.TIME_HELP}
    assert len(names) == len(lanes)


def test_texts_on_top_of_each_other_stay_marked_after_another_change() -> None:
    edit = vm.trim_block(_two_texts((3, 4), (4, 5)), "block-1", 0, 4)
    later = vm.trim_block(edit.clip, "block-2", 5, 8)

    assert later.clashing_texts == ()  # not new, still there
    assert rows_vm.clashes(later.clip) == [("text-1", "text-2", "bottom")]
    said = rows_vm.codes_text(vm.problems(later.clip, TENANT), later.clip)
    assert said.startswith("Aquí se verían dos textos")
    texts, _lanes, _names = rows_vm.overlay_rows(
        rows_vm.overlays(later.clip, 7), 7, clashing={"text-1", "text-2"}
    )
    assert [row["warn"] for row in texts] == ["1", "1"]


def test_the_preview_plays_every_block_and_names_it_as_the_timeline() -> None:
    clip = _full()
    items = rows_vm.media(clip)
    sources = {key: f"https://x/{n}" for n, key in enumerate((PHOTO, OWN, PART, AVATAR))}
    shown = rows_vm.preview(items, rows_vm.overlays(clip, 15.5), sources, Path("assets"))

    assert [b.label for b in shown.blocks] == [
        "Foto 1",
        "Video 2",
        *(rows_vm.block_name(items, i) for i in ("block-3", "block-4", "block-5")),
    ]
    assert len(json.loads(shown.to_json())["blocks"]) == 5
    assert len(shown.texts) == 3


def test_removing_a_block_says_what_left_with_it() -> None:
    clip = _full()
    edit = vm.remove_block(clip, "block-5")

    line = rows_vm.after_line(clip, edit)
    assert "«Final»" in line
    items = rows_vm.media(clip)
    assert rows_vm.removed_line(items, "block-4") == "Quitaste el avatar 1."
    assert "1" in rows_vm.removed_line(items, "block-3")
    assert rows_vm.removed_line(items, "block-9") == ""


@pytest.mark.parametrize(
    ("reason", "failed", "said"),
    [
        ("character_scenes", False, "Este tipo de video no se puede editar."),
        ("algo_nuevo", False, "Este tipo de video no se puede editar."),
        ("purged", False, "Ya no encontramos los archivos de este video"),
    ],
)
def test_every_closed_reason_has_words(reason: str, failed: bool, said: str) -> None:
    assert rows_vm.closed_text(reason, failed=failed).startswith(said)


@pytest.mark.parametrize("reason", ["approved", "discarded", "has_final"])
def test_a_decided_video_says_so(reason: str) -> None:
    assert rows_vm.closed_text(reason) == (
        "Ya aprobaste o descartaste este video, así que no se puede editar."
    )


def test_with_the_queue_off_it_says_to_try_later() -> None:
    assert rows_vm.closed_text("queue_off") == (
        "Por ahora no se puede editar tu video. Vuelve a intentarlo más tarde."
    )


@pytest.mark.parametrize(
    ("names", "said"),
    [
        ([], ""),
        (["«Hola»"], "«Hola» ahora dura menos."),
        (["«Hola»", "Vapor"], "«Hola» y Vapor ahora duran menos."),
        (["«Hola»", "«Ya»", "Vapor"], "«Hola», «Ya» y Vapor ahora duran menos."),
    ],
)
def test_what_lasts_less_is_named_in_singular_and_plural(names: list[str], said: str) -> None:
    assert rows_vm.shorter_line(names) == said


def test_a_text_cut_before_the_end_and_a_lost_join_are_said() -> None:
    clip = _two_texts((2, 3.8), (4, 5))
    edit = vm.trim_block(clip, "block-1", 0, 4.5)
    assert rows_vm.after_line(clip, edit) == "«a» ahora dura menos."

    full = _full()
    first = vm.move_block(full, "block-3", 0)
    assert rows_vm.after_line(full, first).endswith(
        "Quitamos la unión del primer bloque, porque no tiene nada antes."
    )


def test_only_the_servers_refusal_says_it_was_not_saved() -> None:
    assert rows_vm.codes_text(["unknown_version"], _full(), refused=True) == (
        "No pudimos guardar tu video con estos cambios. Prueba con otros, o sal sin guardar "
        "para dejarlo como estaba."
    )
    assert rows_vm.codes_text(["unknown_version"], _full()) == ""


def test_an_effect_twice_at_the_same_time_says_it_as_crear() -> None:
    clip = _full()
    for start in (0, 1):
        use = EffectUse(effect_id="vapor_capa", version=1, start_s=start, end_s=start + 2)
        clip = vm.add_effect(clip, use).clip
    said = rows_vm.codes_text(["effect_uses_overlap"], clip)
    assert said == clip_editor_vm.EFFECT_TWICE_LINE


def test_a_text_only_changes_what_the_panel_changed() -> None:
    stored = VideoTextLayer(text="Hoy", start_s=1.234, end_s=3.456, fade_s=0.4, box_color="#FF0000")
    item = vm.load(_brief((SourceSegment(key=OWN, start_s=0, end_s=9),), text_layers=(stored,)))
    was = rows_vm.text_use(item.texts[0])

    assert rows_vm.text_value(stored, was, dict(was), 9) is stored
    moved = rows_vm.text_value(stored, was, {**was, "place": "top"}, 9)
    assert moved == stored.model_copy(update={"place": "top"})
    assert rows_vm.text_value(stored, was, {**was, "end": 9.0}, 9).end_s is None


# -- where an effect may go ----------------------------------------------------------------


def test_an_effect_never_goes_over_an_avatar() -> None:
    """The smoke of the second block (2.2-3.0) and the avatar, 8.5-11.5."""
    clip = _full()
    assert "block-4" not in rows_vm.effect_part_ids(clip)
    rows = rows_vm.effect_part_rows(clip, rows_vm.media(clip), ["block-2"])
    assert [(row["id"], row["on"]) for row in rows] == [
        ("block-1", ""),
        ("block-2", "1"),
        ("block-3", ""),
        ("block-5", ""),
    ]
    assert rows_vm.group_seconds(clip, ["block-3"]) == (3.5, 8.5)

    start, end, why = rows_vm.effect_time(clip, "effect-2", 9.0, 9.8)
    assert (start, end, why) == (2.2, 3.0, AVATAR_EFFECT_TEXT)
    start, end, why = rows_vm.effect_time(clip, "effect-2", 2.2, 10.0)
    assert (start, end, why) == (2.2, 8.5, AVATAR_EFFECT_TEXT)
    long = clip.effects[1].value.model_copy(update={"end_s": 6.2})
    clip = vm.change_effect(clip, "effect-2", long).clip
    start, end, why = rows_vm.effect_time(clip, "effect-2", 6.0, 10.0)
    assert (start, end, why) == (6.0, 8.5, clip_editor_vm.EFFECT_TRIMMED_TAIL)


def test_the_whole_video_is_an_effect_with_no_seconds() -> None:
    assert rows_vm.effect_bounds(0, 15.5, 15.504) == {"start_s": None, "end_s": None}
    assert rows_vm.effect_bounds(1, 15.51, 15.504) == {"start_s": 1, "end_s": 15.5}


def test_a_clip_that_failed_does_not_say_it_is_being_made() -> None:
    assert rows_vm.closed_text("not_made", failed=True) != rows_vm.closed_text("not_made")


@pytest.mark.parametrize(
    "code",
    [
        "last_block",
        "trim_too_short",
        "trim_step",
        "trim_out_of_range",
        "segment_source_too_long",
        "join_beside_avatar",
        "outside_video",
        "algo_nuevo",
    ],
)
def test_no_code_reaches_the_owner_nor_offers_what_is_not_here(code: str) -> None:
    said = rows_vm.operation_text(code)
    assert said.endswith(".") and code not in said
    assert "Agrega" not in said and "Cortar" not in said


def test_a_video_too_short_does_not_offer_to_add() -> None:
    clip = _two_texts((0, 1), (1, 2))
    clip = vm.remove_block(vm.trim_block(clip, "block-1", 0, 2).clip, "block-2").clip

    said = rows_vm.codes_text(vm.problems(clip, TENANT), clip)

    assert said == (
        "Tu video dura 2 s y necesita al menos 3 s. Alarga un bloque para guardar tus cambios."
    )
    assert rows_vm.codes_text((), clip) == ""
