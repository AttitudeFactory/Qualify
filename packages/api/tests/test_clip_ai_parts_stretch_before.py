"""m-25399878: what a Clip plays of a part before the part that follows it
(`clip_ai_parts.stretch_before`) — read from the recipe with the functions that assemble it.

Offline: the database is a set of dicts, no provider is called."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from qualify_creative.schemas import SourceSegment

from qualify_api.creative import clip_ai_parts as cap

from .test_clip_ai_part_actions import _actions, _made_again
from .test_clip_ai_part_cut_wish import _redo
from .test_clip_ai_parts import (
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
from .test_content_service import TENANT_ID, USER_ID

__all__ = [  # fixtures used by name, or autouse
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]


def _two(made_seconds: float | None = None) -> tuple[World, Any, str]:
    """A Clip with two 5 s AI parts, one after the other, both made; not assembled."""
    world = _world()
    made = _create(world, _clip((_own(4.0), _block(0, 5), _block(1, 5)), (_entry(), _entry())))
    key = _made(world, made.part_ids[0], 5.0, generation_seconds=5, made_seconds=made_seconds)
    _made(world, made.part_ids[1], 5.0, generation_seconds=5)
    return world, made, key


def _assemble(world: World, made: Any) -> None:
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)


def _shown(world: World, made: Any, brief: Any = None) -> tuple[float, float] | None:
    return cap.stretch_before(
        tenant_id=TENANT_ID,
        clip_id=made.clip_id,
        brief=brief or _brief_of(world, made.clip_id),
        previous_id=made.part_ids[0],
        follower_id=made.part_ids[1],
        store=world.store,
        made=world.repo.drafts[made.clip_id].active_version_id is not None,
    )


def _with(brief: Any, *segments: SourceSegment) -> Any:
    return brief.model_copy(update={"media": brief.media.model_copy(update={"segments": segments})})


def test_before_the_assembly_it_is_the_blocks_stretch() -> None:
    world, made, _ = _two()
    assert _shown(world, made) == (0.0, 5.0)


def test_an_unassembled_block_is_the_parts_stretch_not_the_planned_segment() -> None:
    world, made, _ = _two()
    part = made.part_ids[0]
    video = world.store.videos[part]
    meta = {**video.params["part"], "trim_start_s": 1.0, "trim_end_s": 3.0}
    world.store.videos[part] = replace(video, params={**video.params, "part": meta})
    planned = _brief_of(world, made.clip_id).media.segments[1]
    assert (planned.start_s, planned.end_s) == (0, 5)
    assert _shown(world, made) == (1.0, 3.0)


def test_a_redone_part_keeps_the_cut_the_clips_stretch_holds() -> None:
    world, made, first = _two()
    _assemble(world, made)
    _actions(world).trim_part(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=made.clip_id,
        part_id=made.part_ids[0],
        start_s=0.0,
        end_s=3.0,
    )
    _assemble(world, made)
    _actions(world).redo_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=made.clip_id, part_id=made.part_ids[0]
    )
    _made_again(world, made.part_ids[0], 5.0)
    video = world.store.videos[made.part_ids[0]]
    assert "trim_end_s" not in video.params["part"]  # only the recipe knows the cut
    brief = _brief_of(world, made.clip_id)
    assert first in [s.key for s in brief.media.segments]  # it still names the old file
    assert _shown(world, made) == (0.0, 3.0)
    _assemble(world, made)
    assert _shown(world, made) == (0.0, 3.0)


def test_a_cut_wished_is_won_back_as_the_assembly_does() -> None:
    world, made, first = _two(4.7)
    _assemble(world, made)
    assert _shown(world, made) == (0.0, 4.7)
    part = made.part_ids[0]
    wish = dict(world.store.videos[part].params["part"])["cut_wish"]
    assert wish["cuts"]
    _actions(world).redo_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=made.clip_id, part_id=part
    )
    _made_again(world, part, 5.0)
    video = world.store.videos[part]
    meta = {**video.params["part"], "made_seconds": 5.0}
    world.store.videos[part] = replace(video, params={**video.params, "part": meta})
    assert first in [s.key for s in _brief_of(world, made.clip_id).media.segments]
    assert _shown(world, made) == (0.0, 5.0)


def test_a_part_split_in_two_is_read_from_the_stretch_played_last() -> None:
    world, made, key = _two()
    _assemble(world, made)
    brief = _brief_of(world, made.clip_id)
    own, _previous, follower = brief.media.segments
    first = SourceSegment(key=key, start_s=2.0, end_s=4.0)
    second = SourceSegment(key=key, start_s=0.0, end_s=1.5)
    assert _shown(world, made, _with(brief, own, first, second, follower)) == (0.0, 1.5)
    # a stretch after the follower is not before it
    assert _shown(world, made, _with(brief, first, follower, second)) == (2.0, 4.0)


def test_a_part_that_is_not_before_the_follower_cannot_be_told() -> None:
    world, made, _ = _two()
    _assemble(world, made)
    brief = _brief_of(world, made.clip_id)
    own, previous, follower = brief.media.segments
    assert _shown(world, made, _with(brief, own, follower, previous)) is None
    assert _shown(world, made, _with(brief, own, previous)) is None


@pytest.mark.parametrize("seconds", [5.0, 4.6])
def test_it_matches_what_the_clip_is_assembled_with(seconds: float) -> None:
    world, made, _ = _two(4.7)
    _assemble(world, made)
    second = _redo(world, made, seconds)
    played = [s for s in _brief_of(world, made.clip_id).media.segments if s.key == second]
    assert _shown(world, made) == (played[0].start_s, played[0].end_s)
