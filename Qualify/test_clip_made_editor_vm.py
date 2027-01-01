"""m-25389196: a made Clip's recipe as the editor's blocks, texts and effects, and back."""

from __future__ import annotations

from random import Random
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.creative.clip_ai_parts import AiPartVideo
from qualify_creative.enums import BriefObjective, ContentFormat, ContentKind, ImageRoute
from qualify_creative.schemas import (
    CharacterSceneItem,
    ClipLogo,
    ContentBrief,
    EffectUse,
    MediaInputs,
    SourceSegment,
    VideoTextLayer,
    VideoTextPosition,
)

from Qualify import clip_logo_vm, clip_texts_vm
from Qualify import clip_made_editor_rows_vm as rows_vm
from Qualify import clip_made_editor_vm as vm

TENANT = UUID("11111111-1111-4111-8111-111111111111")
OWN = f"uploads/{TENANT}/a.mp4"
PHOTO = f"uploads/{TENANT}/p.jpg"
PART = f"t/{TENANT}/generated/{uuid4()}/part.mp4"
AVATAR = f"t/{TENANT}/generated/{uuid4()}/avatar.mp4"
FADE = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.5})


def _brief(segments: tuple[SourceSegment, ...], **media: Any) -> ContentBrief:
    return ContentBrief(
        brand_id=uuid4(),
        objective=BriefObjective.SALE,
        topic="Promo",
        kind=ContentKind.CLIP,
        format=ContentFormat.REELS_9_16,
        image_route=ImageRoute.TEMPLATE_ONLY,
        variants_requested=1,
        media=MediaInputs(clip_reference_mode="local", segments=segments, **media),
    )


def _full() -> vm.MadeClip:
    """Photo 0-2, video 2-4, AI part 3.5-8.5 (faded in), avatar 8.5-11.5, the same video
    again 11.5-15.5."""
    brief = _brief(
        (
            SourceSegment(kind="photo", key=PHOTO, start_s=0, end_s=2),
            SourceSegment(key=OWN, start_s=0, end_s=4, speed=2, rotate=90),
            SourceSegment(key=PART, start_s=0, end_s=5, transition_in=FADE),
            SourceSegment(key=AVATAR, start_s=0, end_s=3),
            SourceSegment(key=OWN, start_s=4, end_s=8),
        ),
        text_layers=(
            VideoTextLayer(text="Todo", place="top"),
            VideoTextLayer(text="Parte", start_s=4, end_s=6),
            VideoTextLayer(text="Final", start_s=12, place="middle"),
        ),
        effects=(
            EffectUse(effect_id="texto", version=1),
            EffectUse(
                effect_id="humo_capa",
                version=1,
                params={"intensity": 0.3, "zone": "middle"},
                start_s=2.2,
                end_s=3.0,
            ),
            EffectUse(
                effect_id="brasas_capa", version=7, params={"zone": "top"}, start_s=12, end_s=13
            ),
        ),
    )
    video = AiPartVideo(
        asset_id=uuid4(), object_key=PART, seconds=5.0, params={"part": {"made_seconds": 5.0}}
    )
    return vm.load(brief, parts={PART: vm.PartFile(uuid4(), video)}, avatar_keys={AVATAR})


def _order(clip: vm.MadeClip) -> list[str]:
    return [block.id for block in clip.blocks]


def _seconds(clip: vm.MadeClip, item_id: str) -> tuple[float | None, float | None]:
    item = next(i for i in (*clip.texts, *clip.effects) if i.id == item_id)
    return item.value.start_s, item.value.end_s


def test_the_round_trip_is_identical() -> None:
    clip = _full()
    args = vm.save_args(clip)
    media = clip.brief.media

    assert [b.kind for b in clip.blocks] == ["photo", "video", "ai_part", "avatar", "video"]
    assert args["segments"] == media.segments
    assert all(a is b for a, b in zip(args["segments"], media.segments, strict=True))
    assert all(a is b for a, b in zip(args["text_layers"], media.text_layers, strict=True))
    assert all(a is b for a, b in zip(args["effects"], media.effects, strict=True))
    assert not vm.changed(clip)
    assert vm.total_seconds(clip) == 15.5
    assert vm.block_spans(clip)["block-3"] == (3.5, 8.5)
    assert [t.block_id for t in clip.texts] == ["", "block-3", "block-5"]
    assert [e.block_id for e in clip.effects] == ["", "block-2", "block-5"]


def test_moving_a_block_takes_its_texts_and_effects_and_back_restores_them() -> None:
    clip = _full()

    moved = vm.move_block(clip, "block-2", 4).clip

    assert _order(moved) == ["block-1", "block-3", "block-4", "block-5", "block-2"]
    assert _seconds(moved, "effect-2") == (13.7, 14.5)
    assert _seconds(moved, "effect-3") == (10.0, 11.0)
    assert _seconds(moved, "text-2") == (2.0, 4.0)
    assert _seconds(moved, "text-3") == (10.0, 13.5)
    assert moved.texts[0].value is clip.texts[0].value
    assert moved.effects[0].value is clip.effects[0].value
    assert moved.effects[1].value.param_values == {"intensity": 0.3, "zone": "middle"}
    assert moved.effects[2].value.version == 7

    back = vm.move_block(moved, "block-2", 1).clip

    assert vm.save_args(back) == vm.save_args(clip)
    assert not vm.changed(back)


def test_a_block_moved_first_loses_its_join_and_beside_an_avatar_keeps_it() -> None:
    clip = _full()

    first = vm.move_block(clip, "block-3", 0).clip
    beside = vm.move_block(clip, "block-4", 2).clip

    assert vm.save_args(first)["segments"][0].transition_in is None
    assert vm.save_args(beside)["segments"][3].transition_in == FADE
    back = vm.move_block(first, "block-3", 2).clip
    assert vm.save_args(back)["segments"] == clip.brief.media.segments


def _twice() -> vm.MadeClip:
    """The same file in two blocks, the second one faded in."""
    return vm.load(
        _brief(
            (
                SourceSegment(key=OWN, start_s=0, end_s=4),
                SourceSegment(key=OWN, start_s=4, end_s=8, transition_in=FADE),
            )
        )
    )


@pytest.mark.parametrize("op", ["move", "remove"])
def test_the_first_block_has_no_join_with_a_repeated_file(op: str) -> None:
    clip = _twice()

    edit = vm.move_block(clip, "block-2", 0) if op == "move" else vm.remove_block(clip, "block-1")

    assert vm.save_args(edit.clip)["segments"][0].transition_in is None


def test_there_and_back_in_any_order_changes_nothing() -> None:
    random = Random(25389196)
    for _ in range(200):
        clip = _full()
        undo = []
        for _step in range(random.randint(1, 6)):
            block = random.choice(clip.blocks)
            kind = random.choice(("move", "trim", "join"))
            at = clip.blocks.index(block)
            if kind == "move":
                edit = vm.move_block(clip, block.id, random.randrange(len(clip.blocks)))
                undo.append((vm.move_block, block.id, at))
            elif kind == "trim" and block.id in ("block-2", "block-3", "block-5"):
                old = block.segment
                edit = vm.trim_block(clip, block.id, old.start_s, old.end_s - 1)
                if edit.problem:
                    continue
                undo.append((vm.trim_block, block.id, old.start_s, old.end_s))
            elif kind == "join" and block.id == "block-3":
                edit = vm.set_join(clip, block.id, None)
                undo.append((vm.set_join, block.id, block.segment.transition_in))
                if block.segment.transition_in is not None and (
                    at == 0 or clip.blocks[at - 1].kind == "avatar"
                ):
                    # a join is not offered again there: undone later, from where it was
                    undo.pop()
                    continue
            else:
                continue
            clip = edit.clip
        for op, *args in reversed(undo):
            edit = op(clip, *args)
            assert not edit.problem
            clip = edit.clip

        assert not vm.changed(clip)


def _neighbours(second_start: float) -> vm.MadeClip:
    brief = _brief(
        (SourceSegment(key=OWN, start_s=0, end_s=5), SourceSegment(key=OWN, start_s=5, end_s=10)),
        text_layers=(
            VideoTextLayer(text="uno", start_s=1, end_s=5),
            VideoTextLayer(text="dos", start_s=second_start, end_s=9),
        ),
    )
    return vm.load(brief)


def test_a_trimmed_blocks_text_ends_where_the_next_starts_and_comes_back() -> None:
    clip = _neighbours(5.5)

    short = vm.trim_block(clip, "block-1", 0, 3).clip

    # «uno» ended inside its block, so it ends with it; «dos» starts after that
    assert _seconds(short, "text-1") == (1, 3)
    assert vm.save_args(vm.trim_block(short, "block-1", 0, 5).clip) == vm.save_args(clip)


def test_a_text_that_spills_over_is_cut_at_the_next_one() -> None:
    brief = _brief(
        (SourceSegment(key=OWN, start_s=0, end_s=5), SourceSegment(key=OWN, start_s=5, end_s=10)),
        text_layers=(
            VideoTextLayer(text="uno", start_s=1, end_s=5.5),
            VideoTextLayer(text="dos", start_s=5.5, end_s=9),
        ),
    )
    clip = vm.load(brief)

    short = vm.trim_block(clip, "block-1", 0, 3).clip

    assert _seconds(short, "text-1") == (1, 3.5)
    assert "texts_overlap" not in vm.problems(short, TENANT)
    assert not vm.changed(vm.trim_block(short, "block-1", 0, 5).clip)


def test_a_clash_with_no_room_is_said_not_cut() -> None:
    brief = _brief(
        (
            SourceSegment(key=OWN, start_s=0, end_s=5),
            SourceSegment(key=OWN, start_s=5, end_s=10, transition_in=FADE),
        ),
        text_layers=(
            VideoTextLayer(text="uno", start_s=3.5, end_s=4.7),
            VideoTextLayer(text="dos", start_s=4.7, end_s=9),
        ),
    )

    short = vm.trim_block(vm.load(brief), "block-1", 0, 3).clip

    assert "texts_overlap" in vm.problems(short, TENANT)


@pytest.mark.parametrize("trimmed", [False, True])
def test_a_text_moved_over_another_by_the_owner_is_a_clash_not_a_cut(trimmed: bool) -> None:
    brief = _brief(
        (SourceSegment(key=OWN, start_s=0, end_s=10),),
        text_layers=(
            VideoTextLayer(text="uno", start_s=0.5, end_s=4),
            VideoTextLayer(text="dos", start_s=6, end_s=8),
        ),
    )
    clip = vm.load(brief)
    if trimmed:
        clip = vm.trim_block(clip, "block-1", 0, 5).clip

    edit = vm.change_text(clip, "text-2", VideoTextLayer(text="dos", start_s=2, end_s=4.5))

    assert _seconds(edit.clip, "text-1") == (0.5, 4)
    assert edit.shortened_texts == ()
    assert "texts_overlap" in vm.problems(edit.clip, TENANT)


def test_an_edit_says_what_it_shortened_and_which_join_went() -> None:
    cut = vm.trim_block(_neighbours(5.5), "block-1", 0, 3)
    first = vm.move_block(_full(), "block-3", 0)

    assert cut.shortened_texts == ("text-1",)
    assert cut.dropped_join == ""
    assert first.dropped_join == "block-3"
    assert vm.move_block(first.clip, "block-5", 1).dropped_join == ""
    assert vm.move_block(first.clip, "block-3", 2).dropped_join == ""


def test_new_words_keep_the_seconds_a_trim_shortened() -> None:
    clip = _neighbours(6)
    short = vm.trim_block(clip, "block-1", 0, 3).clip
    words = short.texts[0].value.model_copy(update={"text": "otra"})

    long = vm.trim_block(vm.change_text(short, "text-1", words).clip, "block-1", 0, 5).clip

    assert _seconds(long, "text-1") == (1, 5)
    assert long.texts[0].value.text == "otra"


def test_removing_a_block_says_what_went_with_it() -> None:
    clip = _full()

    part = vm.remove_block(clip, "block-3")
    video = vm.remove_block(clip, "block-2")

    assert (part.dropped_texts, part.dropped_effects) == (("text-2",), ())
    assert [t.id for t in part.clip.texts] == ["text-1", "text-3"]
    assert _seconds(part.clip, "text-3") == (7.5, None)
    assert (video.dropped_texts, video.dropped_effects) == ((), ("effect-2",))


def test_the_last_block_stays() -> None:
    clip = vm.load(_brief((SourceSegment(key=OWN, start_s=0, end_s=4),)))

    assert vm.remove_block(clip, "block-1").problem == "last_block"
    assert vm.remove_block(clip, "block-9").problem == "unknown_block"


def test_trimming_own_videos_of_the_same_file_keeps_speed_and_turn() -> None:
    clip = _full()

    one = vm.trim_block(clip, "block-2", 1, 4).clip
    both = vm.trim_block(one, "block-5", 4, 6, source_seconds=10).clip

    segments = vm.save_args(both)["segments"]
    assert (segments[1].start_s, segments[1].end_s) == (1, 4)
    assert (segments[1].speed, segments[1].rotate) == (2, 90)
    assert (segments[4].start_s, segments[4].end_s) == (4, 6)
    assert segments[3] is clip.brief.media.segments[3]
    assert vm.total_seconds(both) == 13.0


@pytest.mark.parametrize(
    ("block_id", "start", "end", "code"),
    [
        ("block-1", 0, 6, "photo_length_out_of_range"),
        ("block-2", 0, 0.5, "too_short"),
        ("block-2", 0, 12, "outside_video"),
        ("block-4", 0, 2, "avatar_not_trimmable"),
        ("block-3", 0, 6, "trim_out_of_range"),
        ("block-3", 0, 4.25, "trim_step"),
        ("block-3", 0, 0.5, "trim_too_short"),
        ("block-3", 0, 4, ""),
    ],
)
def test_the_trim_limits(block_id: str, start: float, end: float, code: str) -> None:
    clip = _full()

    edit = vm.trim_block(clip, block_id, start, end, source_seconds=10)

    assert edit.problem == code
    assert (edit.clip is clip) is bool(code)


def test_an_ai_part_in_two_blocks_is_not_trimmed() -> None:
    brief = _brief(
        (
            SourceSegment(key=PART, start_s=0, end_s=2),
            SourceSegment(key=PART, start_s=2, end_s=5),
        )
    )
    video = AiPartVideo(
        asset_id=uuid4(), object_key=PART, seconds=5.0, params={"part": {"made_seconds": 5.0}}
    )
    clip = vm.load(brief, parts={PART: vm.PartFile(uuid4(), video)})

    assert vm.trim_block(clip, "block-1", 0, 1.5).problem == "trim_part_split"
    assert vm.save_args(vm.move_block(clip, "block-2", 0).clip)["segments"] == (
        brief.media.segments[1],
        brief.media.segments[0],
    )


def test_changing_a_join_moves_what_comes_after() -> None:
    clip = _full()

    assert vm.set_join(clip, "block-1", FADE).problem == "transition_on_first_block"
    assert vm.set_join(clip, "block-4", FADE).problem == "join_beside_avatar"
    cut = vm.set_join(clip, "block-3", None).clip
    assert _seconds(cut, "text-2") == (4.5, 6.5)
    assert _seconds(cut, "text-3") == (12.5, None)

    wipe = EffectUse(effect_id="barrido", version=2, params={"duration_s": 0.4, "direction": "up"})
    wiped = vm.set_join(clip, "block-2", wipe).clip
    assert vm.save_args(wiped)["segments"][1].transition_in == wipe
    assert vm.total_seconds(wiped) == 15.1


def test_texts_and_effects_are_changed_added_and_removed() -> None:
    clip = _full()
    text = VideoTextLayer(text="Nuevo", start_s=9, end_s=11)
    effect = EffectUse(effect_id="humo_capa", version=1, start_s=0.5, end_s=1.5)

    added = vm.add_effect(vm.add_text(clip, text).clip, effect).clip
    new_text, new_effect = added.texts[-1], added.effects[-1]

    assert (new_text.block_id, new_effect.block_id) == ("block-4", "block-1")
    assert new_text.id not in {t.id for t in clip.texts}
    changed = vm.change_text(added, "text-1", VideoTextLayer(text="Hola", start_s=12)).clip
    assert changed.texts[0].block_id == "block-5"
    changed = vm.change_effect(changed, "effect-1", effect).clip
    assert changed.effects[0].value is effect
    assert vm.changed(changed)
    less = vm.remove_effect(vm.remove_text(added, new_text.id).clip, new_effect.id).clip
    assert vm.save_args(less) == vm.save_args(clip)
    assert vm.change_text(clip, "text-9", text).problem == "unknown_text"
    assert vm.remove_text(clip, "text-9").problem == "unknown_text"
    assert vm.change_effect(clip, "effect-9", effect).problem == "unknown_effect"
    assert vm.remove_effect(clip, "effect-9").problem == "unknown_effect"


@pytest.mark.parametrize(
    ("segments", "media", "code"),
    [
        (((0, 4), (0, 4)), {}, ""),
        (((0, 31), (0, 31)), {}, "local_length_out_of_range"),
        (((0, 2),), {}, "local_length_out_of_range"),
        (
            ((0, 4), (0, 4)),
            {
                "text_layers": (
                    VideoTextLayer(text="a", start_s=1, end_s=3),
                    VideoTextLayer(text="b", start_s=2, end_s=4),
                )
            },
            "texts_overlap",
        ),
    ],
)
def test_the_limits_are_the_servers(
    segments: tuple[tuple[float, float], ...], media: dict[str, Any], code: str
) -> None:
    clip = vm.load(
        _brief(tuple(SourceSegment(key=OWN, start_s=a, end_s=b) for a, b in segments), **media)
    )

    found = vm.problems(clip, TENANT)

    assert (code in found) if code else found == ()


def test_a_join_too_long_for_its_block(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_CLIP_BLOCK_TRANSITIONS", "on")
    clip = vm.load(
        _brief(
            (SourceSegment(key=OWN, start_s=0, end_s=4), SourceSegment(key=OWN, start_s=4, end_s=5))
        )
    )
    long = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.8})

    assert "transitions_longer_than_block" in vm.problems(vm.set_join(clip, "block-2", long).clip)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({}, ""),
        ({"status": "rejected"}, "discarded"),
        ({"child": True}, "not_a_clip"),
        ({"status": "approved"}, "approved"),
        ({"status": "published"}, "approved"),
        ({"status": "drafting"}, "not_made"),
        ({"made": False}, "not_made"),
        ({"has_final": True}, "has_final"),
        ({"purged": True}, "purged"),
        ({"has_ai_parts": True, "ai_parts_on": False}, "ai_parts_off"),
        ({"queue_on": False}, "queue_off"),
    ],
)
def test_what_can_be_opened(kwargs: dict[str, Any], code: str) -> None:
    brief = _brief((SourceSegment(key=OWN, start_s=0, end_s=4),))

    assert vm.open_reason(brief, **{"status": "generated", "made": True, **kwargs}) == code


def test_a_clip_that_is_no_local_recipe_or_has_scenes_is_not_opened() -> None:
    brief = _brief((SourceSegment(key=OWN, start_s=0, end_s=4),))
    seedance = brief.model_copy(
        update={"media": brief.media.model_copy(update={"clip_reference_mode": "motion"})}
    )
    scene = CharacterSceneItem.model_construct()
    scenes = brief.model_copy(
        update={"media": brief.media.model_copy(update={"character_scenes": (scene,)})}
    )
    ask = {"status": "generated", "made": True}

    assert vm.open_reason(seedance, **ask) == "not_local_recipe"
    assert vm.open_reason(scenes, **ask) == "character_scenes"


@pytest.mark.parametrize(
    ("params", "final"),
    [
        (None, False),
        ({"draft": {"status": "draft"}}, False),
        ({"draft": {"status": "final_ready"}}, True),
        ({"draft": {"status": "final"}}, True),
        ({"clip_final": {}}, True),
        ({"draft": {"status": "clip_final_pending"}}, True),
        ({"draft": {"status": "clip_final_failed"}}, True),
        ({"draft": {"status": "rendering"}}, True),
    ],
)
def test_a_video_with_a_final(params: dict[str, Any] | None, final: bool) -> None:
    assert vm.has_final(params) is final


def _ends_open(start: float) -> vm.MadeClip:
    """Two blocks of 4 s and a text with no end from `start`."""
    return vm.load(
        _brief(
            (
                SourceSegment(key=OWN, start_s=0, end_s=4),
                SourceSegment(key=PHOTO, start_s=0, end_s=4),
            ),
            text_layers=(VideoTextLayer(text="Ven", start_s=start),),
        )
    )


def test_a_text_with_no_end_from_the_last_block_ends_with_its_block_and_comes_back() -> None:
    clip = _ends_open(5)

    moved = vm.move_block(clip, "block-2", 0)

    assert _seconds(moved.clip, "text-1") == (1, 4)
    assert moved.shortened_texts == ()
    behind = vm.move_block(clip, "block-1", 1)
    assert _seconds(behind.clip, "text-1") == (1, 4)
    back = vm.move_block(moved.clip, "block-2", 1).clip
    assert back.texts[0].value is clip.brief.media.text_layers[0]
    assert not vm.changed(back)


def test_a_text_with_no_end_from_an_earlier_block_keeps_none() -> None:
    clip = _ends_open(1)

    moved = vm.move_block(clip, "block-1", 1).clip

    assert _seconds(moved, "text-1") == (5, None)


def test_a_trim_leaves_a_second_and_says_what_it_shortened() -> None:
    brief = _brief(
        (SourceSegment(key=OWN, start_s=0, end_s=5), SourceSegment(key=OWN, start_s=5, end_s=9)),
        text_layers=(VideoTextLayer(text="Ya", start_s=4, end_s=5),),
        effects=(EffectUse(effect_id="humo_capa", version=1, start_s=1, end_s=4),),
    )
    clip = vm.load(brief)

    short = vm.trim_block(clip, "block-1", 0, 3)

    assert _seconds(short.clip, "text-1") == (2, 3)
    assert _seconds(short.clip, "effect-1") == (1, 3)
    assert (short.shortened_texts, short.shortened_effects) == ((), ("effect-1",))


def test_a_block_shorter_than_a_second_leaves_its_own_length() -> None:
    brief = _brief(
        (
            SourceSegment(key=OWN, start_s=0, end_s=4, speed=2),
            SourceSegment(key=OWN, start_s=4, end_s=10),
        ),
        text_layers=(VideoTextLayer(text="Ya", start_s=0.5, end_s=1.5),),
    )

    short = vm.trim_block(vm.load(brief), "block-1", 0, 1)

    assert _seconds(short.clip, "text-1") == (0, 0.5)
    assert short.shortened_texts == ("text-1",)


def test_the_stored_trim_comes_back_even_off_the_half_second() -> None:
    brief = _brief((SourceSegment(key=PART, start_s=0.2, end_s=4.7),))
    video = AiPartVideo(
        asset_id=uuid4(), object_key=PART, seconds=5.0, params={"part": {"made_seconds": 5.0}}
    )
    clip = vm.load(brief, parts={PART: vm.PartFile(uuid4(), video)})

    cut = vm.trim_block(clip, "block-1", 0, 4)
    back = vm.trim_block(cut.clip, "block-1", 0.2, 4.7)

    assert (cut.problem, back.problem) == ("", "")
    assert vm.save_args(back.clip)["segments"][0] is brief.media.segments[0]


def _beside_avatar(effect: tuple[float, float] | None = None, *, join: bool = False) -> vm.MadeClip:
    """A block of 3 s, one of 4 s, an avatar of 3 s and one of 4 s; `join` blends the
    second into the first (0.5 s), so the avatar shows that much before the lengths say."""
    brief = _brief(
        (
            SourceSegment(key=OWN, start_s=0, end_s=3),
            SourceSegment(key=OWN, start_s=3, end_s=7, transition_in=FADE if join else None),
            SourceSegment(key=AVATAR, start_s=0, end_s=3),
            SourceSegment(key=OWN, start_s=7, end_s=11),
        ),
        effects=()
        if effect is None
        else (EffectUse(effect_id="humo_capa", version=1, start_s=effect[0], end_s=effect[1]),),
    )
    return vm.load(brief, avatar_keys={AVATAR})


def test_smoke_left_crossing_an_avatar_by_a_move_is_refused() -> None:
    clip = _beside_avatar((2, 4))  # from the first block into the second
    assert vm.problems(clip, TENANT) == ()

    moved = vm.move_block(clip, "block-1", 1).clip  # now the avatar follows it

    assert vm.problems(moved, TENANT) == ("avatar_block_effect",)


def test_an_effect_added_or_changed_over_an_avatar_is_refused() -> None:
    clip = _beside_avatar((1, 2))
    over = EffectUse(effect_id="brasas_capa", version=1, start_s=8, end_s=9)

    added = vm.add_effect(clip, over).clip
    changed = vm.change_effect(
        clip, "effect-1", clip.effects[0].value.model_copy(update={"start_s": 8, "end_s": 9})
    ).clip

    assert vm.problems(added, TENANT) == ("avatar_block_effect",)
    assert vm.problems(changed, TENANT) == ("avatar_block_effect",)


@pytest.mark.parametrize("effect", [(6.0, 7.0), (10.0, 11.0)])
def test_an_effect_that_only_touches_an_avatar_is_fine(effect: tuple[float, float]) -> None:
    assert vm.problems(_beside_avatar(effect), TENANT) == ()


@pytest.mark.parametrize(
    ("effect", "refused"),
    [
        ((9.6, 10.0), False),  # over it by the lengths (7-10) alone
        ((6.6, 6.9), False),  # over it on the joined video (6.5-9.5) alone
        ((8.0, 9.0), True),  # over it on both
    ],
)
def test_beside_a_join_the_avatar_rule_is_the_servers(
    effect: tuple[float, float], refused: bool
) -> None:
    found = vm.problems(_beside_avatar(effect, join=True), TENANT)

    assert ("avatar_block_effect" in found) is refused


def test_the_whole_recipe_of_these_tests_has_nothing_over_its_avatar() -> None:
    assert "avatar_block_effect" not in vm.problems(_full(), TENANT)


@pytest.mark.parametrize(("second_end", "shown"), [(8, (4.7, 6.7)), (6, (4.7, 6))])
def test_a_text_nobody_touched_is_not_shifted_by_another_blocks_trim(
    second_end: float, shown: tuple[float, float]
) -> None:
    clip = vm.load(
        _brief(
            (
                SourceSegment(key=OWN, start_s=0, end_s=5),
                SourceSegment(key=OWN, start_s=5, end_s=10),
            ),
            text_layers=(VideoTextLayer(text="Ya", start_s=4.7, end_s=6.7),),
        )
    )

    trimmed = vm.trim_block(clip, "block-2", 5, second_end).clip

    assert _seconds(trimmed, "text-1") == shown


def _two_texts(first: tuple[float, float], second: tuple[float, float]) -> vm.MadeClip:
    """A block of 5 s with two texts in the same place, and one of 4 s."""
    return vm.load(
        _brief(
            (
                SourceSegment(key=OWN, start_s=0, end_s=5),
                SourceSegment(key=OWN, start_s=5, end_s=9),
            ),
            text_layers=(
                VideoTextLayer(text="a", start_s=first[0], end_s=first[1]),
                VideoTextLayer(text="b", start_s=second[0], end_s=second[1]),
            ),
        )
    )


def test_a_text_being_typed_leaves_with_its_last_letter_and_comes_back_whole() -> None:
    clip = _full()
    text = clip.texts[1]
    empty = vm.type_text(clip, "text-2", "  ", text.value).clip
    assert [t.text for t in vm.save_args(empty)["text_layers"]] == ["Todo", "Final"]
    moved = vm.move_block(empty, "block-3", 0).clip
    back = vm.move_block(moved, "block-3", 2).clip

    written = vm.type_text(back, "text-2", "Parte ", back.texts[1].value).clip
    assert not vm.changed(written)
    assert vm.drop_blank(empty).texts == (clip.texts[0], clip.texts[2])


def test_the_ai_mark_of_a_text_goes_with_its_words_and_comes_back_with_them() -> None:
    marks = {"suggested": True, "prompt_version": "v1", "model_id": "m"}
    clip = vm.load(
        _brief(
            (SourceSegment(key=OWN, start_s=0, end_s=5),),
            text_layers=(VideoTextLayer(text="Hoy", **marks),),
        )
    )
    other = vm.type_text(clip, "text-1", "Hoy no", clip.texts[0].value).clip
    value = other.texts[0].value
    assert (value.suggested, value.prompt_version, value.model_id) == (False, None, None)
    assert not vm.changed(vm.type_text(other, "text-1", "Hoy", value).clip)


def test_a_trim_with_no_room_for_two_texts_names_them() -> None:
    edit = vm.trim_block(_two_texts((3, 4), (4, 5)), "block-1", 0, 4)

    assert edit.clashing_texts == ("text-1", "text-2")
    assert "texts_overlap" in vm.problems(edit.clip, TENANT)


def test_the_earlier_text_gives_way_when_it_stays_long_enough() -> None:
    edit = vm.trim_block(_two_texts((2, 3.8), (4, 5)), "block-1", 0, 4.5)

    assert _seconds(edit.clip, "text-1") == (2, 3.5)
    assert _seconds(edit.clip, "text-2") == (3.5, 4.5)
    assert (edit.shortened_texts, edit.clashing_texts) == (("text-1",), ())
    assert vm.problems(edit.clip, TENANT) == ()


def test_a_saved_text_with_no_end_on_the_last_block_is_read_as_that_blocks() -> None:
    clip = _ends_open(1)
    moved = vm.move_block(clip, "block-1", 1).clip
    args = vm.save_args(moved)

    reopened = vm.load(_brief(args["segments"], text_layers=args["text_layers"]))
    again = vm.move_block(reopened, "block-2", 0).clip

    assert reopened.texts[0].block_id == "block-2"
    assert _seconds(again, "text-1") == (1, 4)


def _near_the_end_of_its_block(**media: Any) -> vm.MadeClip:
    """Two blocks of 5 s; what `media` holds runs past the first one."""
    return vm.load(
        _brief(
            (
                SourceSegment(key=OWN, start_s=0, end_s=5),
                SourceSegment(key=OWN, start_s=5, end_s=10),
            ),
            **media,
        )
    )


@pytest.mark.parametrize(
    ("change", "shown"),
    [
        (lambda clip: vm.remove_block(clip, "block-2"), (4, 5)),
        (lambda clip: vm.move_block(clip, "block-1", 1), (9, 10)),
    ],
)
def test_the_end_of_the_video_leaves_a_text_and_an_effect_a_second(
    change: Any, shown: tuple[float, float]
) -> None:
    clip = _near_the_end_of_its_block(
        text_layers=(VideoTextLayer(text="Ya", start_s=4.7, end_s=6.7),),
        effects=(EffectUse(effect_id="humo_capa", version=1, start_s=4.7, end_s=6.7),),
    )

    edit = change(clip)

    assert _seconds(edit.clip, "text-1") == shown
    assert _seconds(edit.clip, "effect-1") == shown
    assert (edit.shortened_texts, edit.shortened_effects) == (("text-1",), ("effect-1",))


def test_the_text_before_one_that_starts_earlier_gives_way() -> None:
    clip = _near_the_end_of_its_block(
        text_layers=(
            VideoTextLayer(text="a", start_s=2, end_s=4.5),
            VideoTextLayer(text="b", start_s=4.7, end_s=6.7),
        )
    )

    edit = vm.remove_block(clip, "block-2")

    assert _seconds(edit.clip, "text-1") == (2, 4)
    assert _seconds(edit.clip, "text-2") == (4, 5)
    assert edit.clashing_texts == ()


def test_a_block_after_one_of_4_7333_seconds_is_not_taken_for_a_text_pulled_back() -> None:
    clip = vm.load(
        _brief(
            (
                SourceSegment(key=OWN, start_s=0, end_s=5),
                SourceSegment(key=OWN, start_s=5, end_s=9),
                SourceSegment(key=OWN, start_s=9, end_s=14),
                SourceSegment(key=OWN, start_s=0, end_s=7.1, speed=1.5),  # 4.7333… s
            ),
            text_layers=(
                VideoTextLayer(text="uno", start_s=3, end_s=7),
                VideoTextLayer(text="dos", start_s=10, end_s=12),
            ),
        )
    )

    first = vm.move_block(clip, "block-4", 0).clip
    edit = vm.move_block(first, "block-3", 2)

    assert _order(edit.clip) == ["block-4", "block-1", "block-3", "block-2"]
    assert _seconds(edit.clip, "text-1") == (7.733, 11.733)  # whole: he put them together
    assert _seconds(edit.clip, "text-2") == (10.733, 12.733)
    assert (edit.shortened_texts, edit.clashing_texts) == ((), ("text-1", "text-2"))


# -- a moved text (m-25454613) ------------------------------------------------------------


def _moved_brief() -> ContentBrief:
    """«uno» sits at «Abajo»; «dos», same place, was moved and shows over it."""
    at = VideoTextPosition(x=0.3, y=0.4)
    return _brief(
        (
            SourceSegment(key=OWN, start_s=0, end_s=5),
            SourceSegment(key=OWN, start_s=5, end_s=10, transition_in=FADE),
        ),
        text_layers=(
            VideoTextLayer(text="uno", start_s=3.5, end_s=4.7),
            VideoTextLayer(text="dos", start_s=4.0, end_s=9, position=at),
        ),
    )


def test_a_moved_text_round_trips_and_reaches_the_preview() -> None:
    clip = vm.load(_moved_brief())
    media = clip.brief.media

    assert vm.save_args(clip)["text_layers"] == media.text_layers
    assert not vm.changed(clip)
    items = [dict(rows_vm.text_use(t)) for t in clip.texts]
    assert [u["position"] for u in items] == [None, {"x": 0.3, "y": 0.4}]
    shown = rows_vm.overlays(clip, vm.total_seconds(clip))
    assert [o["position"] for o in shown] == [None, {"x": 0.3, "y": 0.4}]


def test_a_change_keeps_the_position_and_a_place_button_drops_it() -> None:
    clip = vm.load(_moved_brief())
    item = clip.texts[1]
    was = rows_vm.text_use(item)
    total = vm.total_seconds(clip)

    faded = clip_texts_vm.set_fade([was], item.id, 0.8)[0]
    assert rows_vm.text_value(item.value, was, faded, total).position == item.value.position

    placed = clip_texts_vm.set_place([was], item.id, "bottom")[0]
    assert rows_vm.text_value(item.value, was, placed, total).position is None


def test_a_moved_text_is_neither_cut_nor_a_clash() -> None:
    clip = vm.load(_moved_brief())

    short = vm.trim_block(clip, "block-1", 0, 3)

    assert short.clashing_texts == ()
    assert rows_vm.clashes(short.clip) == []
    assert "texts_overlap" not in vm.problems(short.clip, TENANT)


@pytest.mark.parametrize("moved", [0, 1])
def test_a_text_is_not_cut_for_a_moved_one(moved: int) -> None:
    """Without the move, «uno» is cut at 3.5 s, where «dos» starts after the trim."""
    at = VideoTextPosition(x=0.3, y=0.4)
    brief = _brief(
        (SourceSegment(key=OWN, start_s=0, end_s=5), SourceSegment(key=OWN, start_s=5, end_s=10)),
        text_layers=tuple(
            VideoTextLayer(text=words, start_s=a, end_s=b, position=at if i == moved else None)
            for i, (words, a, b) in enumerate((("uno", 1, 5.5), ("dos", 5.5, 9)))
        ),
    )

    short = vm.trim_block(vm.load(brief), "block-1", 0, 3).clip

    assert _seconds(short, "text-1") == (1, 5.5)


# -- the logo (m-25454613, m-25454614) ------------------------------------------------------

BRAND = uuid4()
LOGO = f"t/{TENANT}/brand/{BRAND}/logo.png"
LOGO_2 = f"t/{TENANT}/brand/{BRAND}/logo-2.png"


def _with_logo(**media: Any) -> vm.MadeClip:
    brief = _brief((SourceSegment(key=OWN, start_s=0, end_s=4),), **media)
    return vm.load(brief.model_copy(update={"brand_id": BRAND}))


def _saved_logo() -> vm.MadeClip:
    spot = ClipLogo(x=0.3, y=0.4, width=0.25)
    return _with_logo(brand_logo_key=LOGO, clip_logo=spot)


@pytest.mark.parametrize(
    "media", [{}, {"brand_logo_key": LOGO}], ids=["none", "the one the app picked"]
)
def test_a_clip_without_a_placed_logo_gets_none_by_opening_it(media: dict[str, Any]) -> None:
    clip = _with_logo(**media)

    assert clip.logo == {} and "logo" not in vm.save_args(clip) and not vm.changed(clip)


def test_the_saved_logo_is_read_and_left_alone_until_he_touches_it() -> None:
    clip = _saved_logo()

    assert clip.logo == {"key": LOGO, "x": 0.3, "y": 0.4, "width": 0.25}
    assert not vm.changed(clip) and set(vm.save_args(clip)) == {
        "segments",
        "text_layers",
        "effects",
    }
    assert vm.set_logo(clip, dict(clip.logo)).clip is clip


def test_putting_changing_sizing_moving_and_removing_the_logo() -> None:
    clip = _with_logo()
    put = vm.set_logo(clip, clip_logo_vm.put(clip.logo, LOGO)).clip

    added = vm.save_args(put)["logo"]
    assert added.key == LOGO and added.placement.width == clip_logo_vm.START_WIDTH
    assert vm.problems(put, TENANT) == () and vm.changed(put)

    moved = vm.set_logo(_saved_logo(), clip_logo_vm.moved(_saved_logo().logo, 0.7, 0.8)).clip
    sized = vm.set_logo(moved, clip_logo_vm.sized(moved.logo, 40)).clip
    asked = vm.save_args(sized)["logo"]
    assert asked.key is None  # the same file
    assert (asked.placement.x, asked.placement.y, asked.placement.width) == (0.7, 0.8, 0.4)

    other = vm.set_logo(sized, clip_logo_vm.put(sized.logo, LOGO_2)).clip
    asked = vm.save_args(other)["logo"]
    assert asked.key == LOGO_2 and asked.placement.width == 0.4 and asked.placement.x == 0.7

    gone = vm.set_logo(other, {}).clip
    assert vm.save_args(gone)["logo"].placement is None
    assert vm.problems(gone, TENANT) == ()


def test_the_rules_are_checked_with_the_logo_as_it_would_be_saved() -> None:
    clip = _with_logo()
    theirs = f"t/{TENANT}/brand/{uuid4()}/logo.png"

    put = vm.set_logo(clip, clip_logo_vm.put(clip.logo, theirs)).clip

    assert vm.problems(put, TENANT) == ("logo_not_of_brand",)


def test_a_block_remembers_that_its_video_was_made_with_the_logo_on_it() -> None:
    def painted(part: dict[str, Any]) -> bool:
        brief = _brief((SourceSegment(key=PART, start_s=0, end_s=5),))
        video = AiPartVideo(asset_id=uuid4(), object_key=PART, seconds=5.0, params={"part": part})
        clip = vm.load(brief, parts={PART: vm.PartFile(uuid4(), video)})
        return clip.blocks[0].logo_painted

    assert painted({"logo": {"x": 0.1, "y": 0.1, "width": 0.2}})
    assert not painted({"logo": "sin logo"}) and not painted({})
