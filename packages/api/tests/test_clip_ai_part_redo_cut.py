"""m-25390354: the cut of a part made again («Rehacer esta parte», another mode) keeps its
length and its place relative to where each file's own interval starts.

Offline only: the database is a set of dicts, no provider is called."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest
from qualify_creative.schemas import SourceSegment, VideoTextLayer

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative.fsm import GENERATED

from .test_clip_ai_part_actions import _actions, _made_again
from .test_clip_ai_parts import (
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

OLD = f"t/{TENANT_ID}/generated/old/r1/video.mp4"
NEW = f"t/{TENANT_ID}/generated/new/r2/video.mp4"


def _params(seconds: int = 2, generation: int | None = 4, **part: Any) -> dict[str, Any]:
    meta: dict[str, Any] = {"mode": "reference", "seconds": seconds}
    if generation is not None:
        meta["generation_seconds"] = generation
    return {"part": meta | part}


def _edit(offset: float, **part: Any) -> dict[str, Any]:
    return _params(mode="edit", window={"offset_s": offset}, **part)


def _whole(input_s: float, **part: Any) -> dict[str, Any]:
    extend = {"output": "whole", "input_seconds": input_s}
    return _params(mode="extend", extend=extend, **part)


def _video(params: dict[str, Any], seconds: float = 4.0) -> cap.AiPartVideo:
    return cap.AiPartVideo(asset_id=uuid4(), object_key=NEW, seconds=seconds, params=params)


def _refreshed(
    cuts: list[tuple[float, float]],
    new: dict[str, Any],
    old: dict[str, Any] | None = None,
    *,
    seconds: float = 4.0,
    speed: float = 1.0,
    texts: tuple[VideoTextLayer, ...] = (),
) -> cap.Resolved:
    brief = _clip((_own(4.0),), ())
    segments = tuple(
        SourceSegment(key=OLD, start_s=start, end_s=end, speed=speed) for start, end in cuts
    )
    media = brief.media.model_copy(update={"segments": segments, "text_layers": texts})
    brief = brief.model_copy(update={"media": media})
    return cap.refresh(brief, {OLD: _video(new, seconds)}, None if old is None else {OLD: old})


def _cuts(resolved: cap.Resolved) -> list[tuple[float, float]]:
    return [(s.start_s, s.end_s) for s in resolved.brief.media.segments]


@pytest.mark.parametrize(
    ("cut", "new", "old", "seconds", "expected"),
    [
        # the two cases of the ticket
        ((2.0, 4.0), _params(), _params(trim_start_s=2.0, trim_end_s=4.0), 4.0, (2.0, 4.0)),
        ((1.5, 3.5), _params(), _edit(1.5), 4.0, (0.0, 2.0)),
        # «Nueva» -> «Igual al original»
        ((0.0, 2.0), _edit(1.5), _params(), 4.0, (1.5, 3.5)),
        # an «extend» that repeats the part before: never shows it
        ((0.0, 2.0), _whole(3.0), _params(), 7.0, (3.0, 5.0)),
        ((3.0, 5.0), _params(), _whole(3.0), 4.0, (0.0, 2.0)),
        # shorter new file: slid back, then whole
        ((2.0, 4.0), _params(made_seconds=3.0), _params(), 3.0, (1.0, 3.0)),
        ((0.0, 4.0), _params(made_seconds=1.5), _params(), 1.5, (0.0, 1.5)),
        # measured 5.2 for 5 asked: bounded by the video's length
        ((3.0, 5.0), _params(5, 5, made_seconds=5.2), _params(5, 5), 5.0, (3.0, 5.0)),
        # never measured, or nothing known of the old file
        ((2.0, 4.0), _params(generation=None), _params(), 4.0, (2.0, 4.0)),
        ((2.0, 4.0), _params(), None, 4.0, (2.0, 4.0)),
        ((2.0, 4.0), {}, None, 4.0, (2.0, 4.0)),
    ],
)
def test_the_cut_follows_the_new_file(
    cut: tuple[float, float],
    new: dict[str, Any],
    old: dict[str, Any] | None,
    seconds: float,
    expected: tuple[float, float],
) -> None:
    assert _cuts(_refreshed([cut], new, old, seconds=seconds)) == [expected]


def test_the_videos_length_bounds_a_file_measured_longer() -> None:
    old = _params(5, 5)
    fresh = _refreshed([(3.2, 5.2)], _params(5, 5, made_seconds=5.2), old, seconds=5.0)
    assert _cuts(fresh) == [(3.0, 5.0)]


def test_a_trim_before_the_reels_window_never_shows_the_part_before() -> None:
    fresh = _refreshed([(0.5, 2.5)], _whole(3.0), _edit(1.5), seconds=7.0)
    assert _cuts(fresh) == [(3.0, 5.0)]


def test_a_videos_length_shorter_than_the_part_before_does_not_bound_a_whole_file() -> None:
    new = _whole(5.042, made_seconds=10.04)
    fresh = _refreshed([(0.0, 5.0)], new, _params(5, 5), seconds=5.0)
    assert _cuts(fresh) == [(5.042, 10.04)]


def test_the_gate_reads_the_old_files_params_from_the_store() -> None:
    """«Igual al original» (offset 1.5) made again as «Nueva», through `refresh_gate`."""
    world = _world()
    made = _create(world, _clip((_own(4.0), _block(0, 2)), (_entry(2),)))
    (part,) = made.part_ids
    edit = {"mode": "edit", "window": {"offset_s": 1.5}, "generation_seconds": 4}
    old_key = _made(world, part, 4.0, made_seconds=4.0, **edit)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    brief = _brief_of(world, made.clip_id)
    assert [(s.start_s, s.end_s) for s in brief.media.segments if s.key == old_key] == [(1.5, 3.5)]
    draft = world.repo.drafts[part]
    world.repo.drafts[part] = replace(draft, revision=draft.revision + 1)  # asked again
    new_key = _made_again(world, part, 4.0)
    assert new_key != old_key
    video = world.store.videos[part]
    meta = {"mode": "reference", "seconds": 2, "generation_seconds": 4, "made_seconds": 4.0}
    world.store.videos[part] = replace(video, params={**video.params, "part": meta})

    ready = cap.refresh_gate(
        tenant_id=TENANT_ID, clip_id=made.clip_id, brief=brief, store=world.store
    )

    assert isinstance(ready, cap.AiPartsReady)
    cuts = [(s.start_s, s.end_s) for s in ready.brief.media.segments if s.key == new_key]
    assert cuts == [(0.0, 2.0)]


def test_speed_and_two_stretches_of_one_part_are_kept() -> None:
    fresh = _refreshed([(0.0, 1.0), (2.0, 4.0)], _params(), _params(), speed=2.0)
    assert _cuts(fresh) == [(0.0, 1.0), (2.0, 4.0)]
    assert [s.speed for s in fresh.brief.media.segments] == [2.0, 2.0]


def test_texts_stay_in_their_place() -> None:
    layer = VideoTextLayer(text="Hola", start_s=0.5, end_s=1.5)
    fresh = _refreshed([(2.0, 4.0)], _params(), _params(), texts=(layer,))
    assert fresh.brief.media.text_layers == (layer,)
    assert (fresh.moved, fresh.dropped) == (0, 0)


@pytest.mark.parametrize("cut", [(2.0, 4.0), (1.0, 3.0)])
def test_made_again_twice_neither_moves_nor_shortens_the_cut(cut: tuple[float, float]) -> None:
    once = _refreshed([cut], _edit(1.0), _params())
    (start, end), *_ = _cuts(once)
    assert end - start == pytest.approx(2.0)
    twice = _refreshed([(start, end)], _edit(1.0), _edit(1.0))
    assert _cuts(twice) == [(start, end)]


def test_redoing_a_trimmed_part_keeps_its_trim_and_charges_only_its_preview() -> None:
    world = _world()
    brief = _clip((_own(4.0), _block(0, 2)), (_entry(2),))
    made = _create(world, brief)
    (part,) = made.part_ids
    key = _made(world, part, 4.0, generation_seconds=4, made_seconds=4.0)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    actions = _actions(world)
    args = {"tenant_id": TENANT_ID, "user_id": USER_ID, "clip_id": made.clip_id, "part_id": part}
    actions.trim_part(start_s=2.0, end_s=4.0, **args)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    charged = set(world.ledger.rows)  # type: ignore[union-attr]

    actions.redo_part(**args)
    new_key = _made_again(world, part, 4.0)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)

    assert world.repo.drafts[made.clip_id].status == GENERATED
    (seg,) = [s for s in _brief_of(world, made.clip_id).media.segments if s.key == new_key]
    assert new_key != key and (seg.start_s, seg.end_s) == (2.0, 4.0)
    # the part's vista previa and the Clip's local build, nothing else
    assert len(set(world.ledger.rows) - charged) == 2  # type: ignore[union-attr]
