"""m-25460987: «Quitar parte» and an avatar's «Intentar de nuevo» check the Clip as it will
be assembled: what was taken out lasts nothing, and the texts and effects after it have
moved with their scene. Only the check changes: the stored brief keeps the planned times.

Offline only: no provider is called and no database is used."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from qualify_creative.schemas import (
    ContentBrief,
    EffectUse,
    SourceSegment,
    VideoTextLayer,
)

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative.fsm import DRAFTING, GENERATED
from qualify_api.creative.video_pipeline import recipe as recipe_rules
from qualify_api.creative.video_pipeline import validate_brief_recipe
from qualify_api.creative.video_pipeline.recipe import (
    CLIP_BLOCK_TRANSITIONS_SWITCH,
    RecipeRefused,
)

from .test_clip_ai_part_actions import _actions, _fail, _Snapshot
from .test_clip_ai_part_add import _add
from .test_clip_ai_parts import (
    OTHER,
    World,
    _block,
    _brief_of,
    _clip,
    _create,
    _entry,
    _made,
    _own,
    _switches,
    _world,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    queue_on,
)
from .test_clip_avatar import BOTH_ON, SCRIPT
from .test_clip_avatar_first_create import _presenter as _first_presenter
from .test_clip_avatar_retry import World as RetryWorld
from .test_clip_avatar_retry import _at
from .test_clip_mixed_actions import _actions as _mixed_actions
from .test_clip_mixed_actions import _avatar_service
from .test_clip_mixed_wait import Mixed
from .test_content_service import TENANT_ID, USER_ID

__all__ = [  # fixtures used by name, or autouse
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]

FADE = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.5})


@pytest.fixture(autouse=True)
def _avatar_and_join_switches(monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: PT004
    for switch in (*BOTH_ON, CLIP_BLOCK_TRANSITIONS_SWITCH):
        monkeypatch.setenv(switch, "on")


@pytest.fixture
def checked(monkeypatch: pytest.MonkeyPatch) -> list[ContentBrief]:
    """Every recipe handed to the «Crear» rules, in order: what an action really checked."""
    seen: list[ContentBrief] = []
    rules = recipe_rules.refuse_unbuilt_recipe

    def spy(brief: ContentBrief, **kw: Any) -> None:
        seen.append(brief)
        rules(brief, **kw)

    monkeypatch.setattr(recipe_rules, "refuse_unbuilt_recipe", spy)
    return seen


def _faded(segment: SourceSegment) -> SourceSegment:
    return segment.model_copy(update={"transition_in": FADE})


def _media(*spans: tuple[float, float]) -> dict[str, Any]:
    """A text and a smoke layer on each span."""
    return {
        "text_layers": tuple(VideoTextLayer(text="al final", start_s=a, end_s=b) for a, b in spans),
        "effects": tuple(
            EffectUse(effect_id="humo_capa", version=1, start_s=a, end_s=b) for a, b in spans
        ),
    }


def _times(brief: ContentBrief) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    return (
        [(t.start_s, t.end_s) for t in brief.media.text_layers],
        [(f.start_s, f.end_s) for f in brief.media.effects],
    )


def _both(*spans: tuple[float, float]) -> tuple[list, list]:
    return list(spans), list(spans)


def _waiting(world: World, brief: ContentBrief, *failed: int, **seconds: float) -> Any:
    """The Clip waiting with the parts at `failed` (by place, from 0) failed, the rest made."""
    made = _create(world, brief)
    for index, part_id in enumerate(made.part_ids):
        if index in failed:
            _fail(world, part_id)
        else:
            _made(world, part_id, seconds.get(f"part{index}", 5.0))
    with pytest.raises(ca.ClipBlocksWait):
        world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    return made


def _remove(world: World, made: Any, index: int) -> bool:
    return _actions(world).remove_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=made.clip_id, part_id=made.part_ids[index]
    )


def _assembled(world: World, clip_id: UUID) -> ContentBrief:
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=clip_id)
    assert world.repo.drafts[clip_id].status == GENERATED
    brief = _brief_of(world, clip_id)
    assert validate_brief_recipe(brief, tenant_id=TENANT_ID) == ()
    return brief


def _two_parts(**media: Any) -> ContentBrief:
    """Own video 10 s + two parts of 5 s: 20 s planned."""
    return _clip((_own(10.0), _block(0, 5), _block(1, 5)), (_entry(5), _entry(5)), **media)


@pytest.mark.parametrize(
    ("span", "gone", "after"),
    [
        ((17.0, 19.0), 0, _both((12.0, 14.0))),
        ((17.0, 20.0), 1, _both()),
        ((2.0, 5.0), 0, _both((2.0, 5.0))),
        ((2.0, 5.0), 1, _both((2.0, 5.0))),
    ],
)
def test_a_part_is_removed_and_its_texts_and_effects_move_with_their_scene(
    span: tuple[float, float], gone: int, after: tuple[list, list]
) -> None:
    world = _world()
    made = _waiting(world, _two_parts(**_media(span)), gone)
    stored = _brief_of(world, made.clip_id)
    calls, rows = list(world.dispatcher.calls), dict(world.ledger.rows)
    assert _remove(world, made, gone)
    # only the check moved them: the stored brief keeps the planned times
    assert _brief_of(world, made.clip_id) == stored
    assert (world.dispatcher.calls, world.ledger.rows) == (calls, rows)
    assert _times(_assembled(world, made.clip_id)) == after


def test_a_sped_up_own_video_moves_the_times_by_its_played_length() -> None:
    world = _world()
    brief = _clip(
        (_own(20.0, speed=3), _block(0, 5), _block(1, 5)),
        (_entry(5), _entry(5)),
        **_media((13.0, 16.5)),
    )
    made = _waiting(world, brief, 0)
    assert _remove(world, made, 0)
    assert _times(_assembled(world, made.clip_id)) == _both((8.0, 11.5))


@pytest.mark.parametrize(
    ("segments", "gone", "span", "after"),
    [
        (
            (_own(10.0), _block(0, 5), _faded(_block(1, 5))),
            0,
            (17.0, 19.5),
            (12.0, 14.5),
        ),
        # the removed part was first: the own video loses the join into it
        ((_block(0, 5), _faded(_own(10.0)), _block(1, 5)), 0, (17.0, 19.5), (12.5, 15.0)),
    ],
)
def test_with_transitions(
    segments: tuple[SourceSegment, ...],
    gone: int,
    span: tuple[float, float],
    after: tuple[float, float],
) -> None:
    world = _world()
    made = _waiting(world, _clip(segments, (_entry(5), _entry(5)), **_media(span)), gone)
    assert _remove(world, made, gone)
    assert _times(_assembled(world, made.clip_id)) == _both(after)


def test_two_parts_removed_one_after_the_other_and_the_same_tap_again() -> None:
    world = _world()
    brief = _clip(
        (_own(10.0), _block(0, 5), _block(1, 5), _block(2, 5)),
        (_entry(5), _entry(5), _entry(5)),
        **_media((22.0, 24.0)),
    )
    made = _waiting(world, brief, 0, 1)
    assert _remove(world, made, 0)
    assert _remove(world, made, 1)
    snap = _Snapshot(world)
    assert not _remove(world, made, 0)
    assert not _remove(world, made, 1)
    assert snap.same(world)
    assert _times(_assembled(world, made.clip_id)) == _both((12.0, 14.0))


def test_what_is_accepted_is_assembled_with_a_part_shorter_than_planned() -> None:
    world = _world()
    made = _waiting(world, _two_parts(**_media((17.0, 19.0))), 0, part1=3.0)
    assert _remove(world, made, 0)
    assert _times(_assembled(world, made.clip_id)) == _both((11.2, 12.4))


@pytest.mark.parametrize("with_avatar", [False, True])
def test_a_clip_too_short_without_the_part_is_still_refused(with_avatar: bool) -> None:
    brief = _clip((_own(2.0), _block(0, 5)), (_entry(5),))
    if with_avatar:
        m = Mixed(brief)
        m.make_avatar()
        m.fail_part(0)
        m.run()
        with pytest.raises(RecipeRefused) as refused:
            _mixed_actions(m).remove_part(
                tenant_id=TENANT_ID,
                user_id=USER_ID,
                clip_id=m.made.clip_id,
                part_id=m.made.part_ids[0],
            )
    else:
        world = _world()
        made = _waiting(world, brief, 0)
        with pytest.raises(RecipeRefused) as refused:
            _remove(world, made, 0)
    assert refused.value.reason == "local_length_out_of_range"


# ---------------------------------------------------------------------------
# a mixed Clip: avatars still to make, made and removed


def _mixed(at: int, *spans: tuple[float, float]) -> Mixed:
    """Own video 10 s + two parts of 5 s + an avatar of 5 s before block `at`."""
    m = Mixed(_two_parts())
    media = m.brief().media
    (entry,) = media.clip_avatar_plan
    m._replace(  # noqa: SLF001
        m.brief().model_copy(
            update={
                "media": media.model_copy(
                    update={
                        "clip_avatar_plan": (entry.model_copy(update={"at": at}),),
                        **_media(*spans),
                    }
                )
            }
        )
    )
    return m


@pytest.mark.parametrize(
    ("at", "span", "avatar", "after"),
    [
        (0, (22.0, 24.0), "pending", (16.4, 18.4)),
        (0, (22.0, 24.0), "made", (16.4, 18.4)),
        (0, (22.0, 24.0), "removed", (12.0, 14.0)),
        (1, (22.0, 24.0), "pending", (16.4, 18.4)),
        (1, (22.0, 24.0), "made", (16.4, 18.4)),
        (1, (22.0, 24.0), "removed", (12.0, 14.0)),
        (3, (22.0, 24.0), "pending", (16.76, 18.52)),
        (3, (22.0, 24.0), "made", (16.76, 18.52)),
        (3, (17.0, 19.0), "removed", (12.0, 14.0)),
    ],
)
def test_a_part_is_removed_from_a_clip_with_an_avatar(
    at: int, span: tuple[float, float], avatar: str, after: tuple[float, float]
) -> None:
    # the smoke layer never crosses an avatar: only a text on the avatar at the end
    m = _mixed(at, span)
    if at == 3 and span[0] > 20:
        media = m.brief().media
        m._replace(  # noqa: SLF001
            m.brief().model_copy(update={"media": media.model_copy(update={"effects": ()})})
        )
    if avatar == "made":
        m.make_avatar()
    if avatar == "removed":
        m.fail_avatar()
    m.fail_part(0)
    m.make_part(1)
    m.run()
    if avatar == "removed":
        assert _avatar_service(m).remove_block(
            tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, block_id=m.blocks[0]
        )
    assert _mixed_actions(m).remove_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, part_id=m.made.part_ids[0]
    )
    if avatar == "pending":
        m.run()
        m.make_avatar()
    m.finish()
    assert m.clip.status == GENERATED
    texts, effects = _times(m.brief())
    assert texts == [after]
    assert effects in ([after], [])


# ---------------------------------------------------------------------------
# «Intentar de nuevo» on an avatar, after something was taken out


def _clip_with_two_avatars(at: int, **media: Any) -> tuple[RetryWorld, ca.ClipWithBlocks]:
    """Own video 10 s with an avatar before it and another at `at`, both failed."""
    world = RetryWorld()
    brief = _clip((_own(10.0),), (), **media)
    made = world.create(_at(_first_presenter(), 0), _at(_first_presenter(), at), brief=brief)
    world.fail(made.block_ids[0])
    world.fail(made.block_ids[1])
    world.run(made.clip_id)
    return world, made


AVATAR = max(1, ca.script_seconds(_first_presenter().script))


@pytest.mark.parametrize(
    ("at", "media"),
    [
        # a text at the very end of the Clip as it was planned
        (0, _media((2 * AVATAR + 8.0, 2 * AVATAR + 10.0)) | {"effects": ()}),
        # smoke right before the avatar at the end: unmoved it would fall on it
        (1, {"effects": _media((AVATAR + 7.0, AVATAR + 10.0))["effects"]}),
    ],
)
def test_an_avatar_is_asked_again_after_another_one_was_removed(
    at: int, media: dict[str, Any]
) -> None:
    world, made = _clip_with_two_avatars(at, **media)
    assert world.remove(made, 0)
    assert world.retry(made, 1) == made.block_ids[1]
    assert world.repo.drafts[made.block_ids[1]].status == DRAFTING


def test_smoke_that_would_cross_the_new_avatar_is_still_refused() -> None:
    media = {"effects": _media((2 * AVATAR, 2 * AVATAR + 2.0))["effects"]}
    world, made = _clip_with_two_avatars(0, **media)
    assert world.remove(made, 0)
    calls, rows = list(world.dispatcher.calls), dict(world.ledger.rows)
    with pytest.raises(ca.ClipAvatarRefused) as refused:
        world.retry(made, 1, request=_first_presenter(script=f"{SCRIPT} {SCRIPT}"))
    assert refused.value.code == "avatar_block_effect"
    assert (world.dispatcher.calls, world.ledger.rows) == (calls, rows)


def test_an_avatar_is_asked_again_after_a_part_was_removed(
    checked: list[ContentBrief],
) -> None:
    # own 0-5 is the avatar, then own 10 s, part 1 (15-20) and part 2 (20-25)
    m = _mixed(0, (22.0, 25.0))
    m.make_part(1)
    m.fail_part(0)
    m.fail_avatar()
    m.run()
    service = _avatar_service(m)
    m.repo.removed.add(m.made.part_ids[0])
    block = m.blocks[0]
    checked.clear()
    assert (
        service.retry_block(
            tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, block_id=block
        )
        == block
    )
    assert m.repo.drafts[block].status == DRAFTING
    # part 1 takes no seconds in what was checked: the avatar, own 0-10 and part 2
    assert _times(checked[-1]) == _both((17.0, 20.0))
    assert _times(m.brief()) == _both((22.0, 25.0))  # stored as planned
    m.run()
    m.make_avatar()
    m.finish()
    assert _times(m.brief()) == _both((16.4, 19.4))


# ---------------------------------------------------------------------------
# what is checked, exactly


@pytest.mark.parametrize(
    ("at", "gone", "left_at", "times"),
    [
        # own 10 | part 1 | part 2 | avatar: the avatar is now before the second block
        (3, False, [2], (12.0, 14.0)),
        # own 10 | part 1 | avatar | part 2
        (2, False, [1], (17.0, 19.0)),
        (3, True, [], (12.0, 14.0)),
        (0, True, [], (12.0, 14.0)),
    ],
)
def test_the_recipe_checked_when_a_part_is_removed_from_a_mixed_clip(
    checked: list[ContentBrief],
    at: int,
    gone: bool,
    left_at: list[int],
    times: tuple[float, float],
) -> None:
    # planned: own 0-10, part 1, part 2 and the avatar where `at` says, 5 s each
    span = {0: (22.0, 24.0), 2: (22.0, 24.0), 3: (17.0, 19.0)}[at]
    m = _mixed(at, span)
    if gone:
        m.fail_avatar()
    m.fail_part(0)
    m.make_part(1)
    m.run()
    if gone:
        assert _avatar_service(m).remove_block(
            tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, block_id=m.blocks[0]
        )
    checked.clear()
    assert _mixed_actions(m).remove_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, part_id=m.made.part_ids[0]
    )
    (seen,) = checked
    assert [e.at for e in seen.media.clip_avatar_plan] == left_at
    assert _times(seen) == _both(times)


@pytest.mark.parametrize(
    ("span", "after"), [((8.0, 10.0), (8.0, 10.0)), ((20.0, 22.0), (15.0, 17.0))]
)
def test_smoke_next_to_an_avatar_after_removing_an_earlier_part(
    span: tuple[float, float], after: tuple[float, float]
) -> None:
    # own 0-10, part 1 (10-15), avatar (15-20), part 2 (20-25): smoke right up to either edge
    m = _mixed(2, span)
    m.fail_part(0)
    m.make_part(1)
    m.run()
    assert _mixed_actions(m).remove_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, part_id=m.made.part_ids[0]
    )
    m.run()
    m.make_avatar(seconds=5.0)
    m.finish()
    assert m.clip.status == GENERATED
    assert _times(m.brief()) == _both(after)


def _smoke_onto_the_avatar() -> Mixed:
    """Part 6 s, part 6 s with «Fundido», own 2.5 s, avatar, own 3 s; smoke on the last
    stretch (19.2-21.9 planned, after the avatar). Without the second part it is 13.7-16.4,
    still after it (m-25460992: what did not cross an avatar does not after)."""
    brief = _clip(
        (_block(0, 6), _faded(_block(1, 6)), _own(2.5), _own(3.0, key=OTHER)),
        (_entry(6), _entry(6)),
    )
    m = Mixed(brief)
    media = m.brief().media
    (entry,) = media.clip_avatar_plan
    smoke = EffectUse(effect_id="humo_capa", version=1, start_s=19.2, end_s=21.9)
    m._replace(  # noqa: SLF001
        m.brief().model_copy(
            update={
                "media": media.model_copy(
                    update={
                        "clip_avatar_plan": (entry.model_copy(update={"at": 3}),),
                        "effects": (smoke,),
                    }
                )
            }
        )
    )
    return m


def test_removing_an_earlier_part_keeps_the_smoke_off_the_avatar() -> None:
    m = _smoke_onto_the_avatar()
    m.make_part(0, 6.0)
    m.fail_part(1)
    m.run()
    assert _mixed_actions(m).remove_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, part_id=m.made.part_ids[1]
    )
    m.run()
    m.make_avatar(seconds=5.0)
    m.finish()
    assert m.clip.status == GENERATED
    assert _times(m.brief())[1] == [(13.7, 16.4)]


def test_an_avatar_is_asked_again_after_a_removed_part_and_the_smoke_stays_off_it() -> None:
    m = _smoke_onto_the_avatar()
    m.make_part(0, 6.0)
    m.fail_part(1)
    m.fail_avatar()
    m.run()
    service = _avatar_service(m)
    m.repo.removed.add(m.made.part_ids[1])
    block = m.blocks[0]
    assert (
        service.retry_block(
            tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, block_id=block
        )
        == block
    )


def test_a_part_whose_removal_puts_smoke_on_the_avatar_is_not_removed() -> None:
    # own 5 s, part 5 s faded, avatar 5 s: the smoke (6-9.9) is over the part, and over the
    # avatar only on the joined video, which «Crear» accepts. Without the part it is 5-5.4
    brief = _clip((_own(5.0), _faded(_block(0, 5))), (_entry(5),))
    m = Mixed(brief)
    media = m.brief().media
    (entry,) = media.clip_avatar_plan
    smoke = EffectUse(effect_id="humo_capa", version=1, start_s=6.0, end_s=9.9)
    m._replace(  # noqa: SLF001
        m.brief().model_copy(
            update={
                "media": media.model_copy(
                    update={
                        "clip_avatar_plan": (entry.model_copy(update={"at": 2}),),
                        "effects": (smoke,),
                    }
                )
            }
        )
    )
    assert validate_brief_recipe(m.brief(), tenant_id=TENANT_ID) == ()
    m.fail_part(0)
    m.run()
    snap, stored = _Snapshot(m.world), m.brief()
    with pytest.raises(RecipeRefused) as refused:
        _mixed_actions(m).remove_part(
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            clip_id=m.made.clip_id,
            part_id=m.made.part_ids[0],
        )
    assert refused.value.reason == "avatar_block_effect"
    assert snap.same(m.world)
    assert m.brief() == stored


def test_a_third_of_a_millisecond_from_a_sped_up_stretch_is_not_a_crossing() -> None:
    # own 8 s, own 5 s at x3, part 4 s, avatar: without the part the smoke ends at 9.667
    # and the avatar starts at 9.66667
    brief = _clip((_own(8.0), _own(5.0, speed=3, key=OTHER), _block(0, 4)), (_entry(4),))
    m = Mixed(brief)
    media = m.brief().media
    (entry,) = media.clip_avatar_plan
    smoke = EffectUse(effect_id="humo_capa", version=1, start_s=8.5, end_s=11.0)
    m._replace(  # noqa: SLF001
        m.brief().model_copy(
            update={
                "media": media.model_copy(
                    update={
                        "clip_avatar_plan": (entry.model_copy(update={"at": 3}),),
                        "effects": (smoke,),
                    }
                )
            }
        )
    )
    m.fail_part(0)
    m.fail_avatar()
    m.run()
    service = _avatar_service(m)  # before the removal: it starts the removed set over
    assert _mixed_actions(m).remove_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, part_id=m.made.part_ids[0]
    )
    block = m.blocks[0]
    assert (
        service.retry_block(
            tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, block_id=block
        )
        == block
    )
    m.run()
    m.make_avatar()
    m.finish()
    assert m.clip.status == GENERATED
    assert _times(m.brief())[1] == [(8.5, 9.667)]


@pytest.mark.parametrize(
    ("span", "crosses"),
    [
        ((8.0, 10.001), False),
        ((8.0, 10.0011), True),
        ((14.999, 17.0), False),
        ((14.9989, 17.0), True),
    ],
)
def test_a_layer_may_reach_one_millisecond_into_an_avatar(
    span: tuple[float, float], crosses: bool
) -> None:
    (smoke,) = _media(span)["effects"]
    assert ca.avatar_effect_problems((smoke,), [(10.0, 15.0)]) == ((0,) if crosses else ())


def test_a_part_added_to_a_made_clip_is_removed_with_a_text_at_the_end(
    checked: list[ContentBrief],
) -> None:
    world = _world()
    made = _create(world, _two_parts(**_media((17.0, 19.0))))
    for part_id in made.part_ids:
        _made(world, part_id, 5.0)
    before = _times(_assembled(world, made.clip_id))
    new = _add(world, made.clip_id, position=0)
    assert _times(_brief_of(world, made.clip_id)) == _both((22.0, 24.0))
    _fail(world, new)
    with pytest.raises(ca.ClipBlocksWait):
        world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    checked.clear()
    assert _actions(world).remove_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=made.clip_id, part_id=new
    )
    assert _times(checked[-1]) == before
    assert _times(_assembled(world, made.clip_id)) == before


# ---------------------------------------------------------------------------
# the pure recipe


def test_with_nothing_removed_the_recipe_is_the_one_the_owner_sees() -> None:
    brief = _two_parts(**_media((17.0, 25.0)))
    assert cap.remaining_brief(brief, TENANT_ID, made=False) == cap.virtual_brief(brief, TENANT_ID)
