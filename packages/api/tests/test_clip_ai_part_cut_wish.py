"""m-25400156: a cut forced by a short file is remembered with the cut wanted and tried
again on the next one; the stretches of one part are fitted together.

Offline only: the database is a set of dicts, no provider is called."""

from __future__ import annotations

import math
import random
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest
from qualify_creative.schemas import SourceSegment

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative.video_pipeline.recipe import validate_brief_recipe

from .test_clip_ai_part_actions import _actions, _made_again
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

OLD = f"t/{TENANT_ID}/generated/old/r1/video.mp4"
NEW = f"t/{TENANT_ID}/generated/new/r2/video.mp4"


def _video(made: float | None, key: str = NEW, **part: Any) -> cap.AiPartVideo:
    """A 5 s part the provider answers "5" for, measured `made` (None: not measured)."""
    meta: dict[str, Any] = {"mode": "reference", "seconds": 5, "generation_seconds": 5}
    if made is not None:
        meta["made_seconds"] = made
    return cap.AiPartVideo(
        asset_id=uuid4(), object_key=key, seconds=5.0, params={"part": meta | part}
    )


def _brief(*cuts: tuple[float, float], own: tuple[float, ...] = ()) -> Any:
    brief = _clip((_own(4.0),), ())
    segments = tuple(SourceSegment(key=OLD, start_s=a, end_s=b) for a, b in cuts)
    segments += tuple(_own(seconds) for seconds in own)
    return brief.model_copy(update={"media": brief.media.model_copy(update={"segments": segments})})


def _cuts(resolved: cap.Resolved, key: str = NEW) -> list[tuple[float, float]]:
    return [(s.start_s, s.end_s) for s in resolved.brief.media.segments if s.key == key]


def _again(
    resolved: cap.Resolved, old: cap.AiPartVideo, made: float | None
) -> tuple[cap.Resolved, cap.AiPartVideo]:
    """The part made once more after `resolved` played `old`: its wish written on `old`."""
    wishes = dict(resolved.wishes)
    params = old.params
    if old.asset_id in wishes:
        params = {"part": {**params["part"], "cut_wish": wishes[old.asset_id]}}
    new = _video(made, key=f"{old.object_key}+")
    return cap.refresh(resolved.brief, {old.object_key: new}, {old.object_key: params}), new


def _rows(world: World, key: str) -> list[tuple[float, float]]:
    (clip_id,) = [d.id for d in world.repo.drafts.values() if d.parent_draft_id is None]
    segments = _brief_of(world, clip_id).media.segments
    return [(s.start_s, s.end_s) for s in segments if s.key == key]


def _short_clip(made_seconds: float | None) -> tuple[World, Any, str]:
    world = _world()
    made = _create(world, _clip((_own(4.0), _block(0, 5)), (_entry(5),)))
    key = _made(world, made.part_ids[0], 5.0, generation_seconds=5, made_seconds=made_seconds)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    return world, made, key


def _redo(world: World, made: Any, measured: float) -> str:
    part = made.part_ids[0]
    _actions(world).redo_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=made.clip_id, part_id=part
    )
    key = _made_again(world, part, 5.0)
    video = world.store.videos[part]
    meta = {**video.params["part"], "made_seconds": measured}
    world.store.videos[part] = replace(video, params={**video.params, "part": meta})
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    return key


def test_a_part_cut_short_recovers_its_length_when_a_new_file_is_long_enough() -> None:
    world, made, first = _short_clip(4.7)
    assert _rows(world, first) == [(0.0, 4.7)]  # the measure, not the "5" answered
    second = _redo(world, made, 4.6)
    assert _rows(world, second) == [(0.0, 4.6)]
    third = _redo(world, made, 5.0)
    assert _rows(world, third) == [(0.0, 5.0)]


def test_a_file_not_measured_keeps_the_answered_length() -> None:
    world, _, key = _short_clip(None)
    assert _rows(world, key) == [(0.0, 5.0)]


def test_the_owners_trim_after_the_adjustment_wins_over_what_was_wanted() -> None:
    world, made, _ = _short_clip(4.7)
    _actions(world).trim_part(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=made.clip_id,
        part_id=made.part_ids[0],
        start_s=0.0,
        end_s=3.0,
    )
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    key = _redo(world, made, 5.0)
    assert _rows(world, key) == [(0.0, 3.0)]


@pytest.mark.parametrize(
    ("cuts", "short"),
    [
        ([(0.0, 2.5), (2.5, 5.0)], [(0.0, 2.35), (2.35, 4.7)]),  # touching
        ([(0.0, 2.0), (3.0, 5.0)], [(0.0, 2.0), (2.7, 4.7)]),  # the gap gives way
        ([(3.0, 5.0), (0.0, 2.0)], [(2.7, 4.7), (0.0, 2.0)]),  # the video's order is kept
        ([(0.0, 3.0), (2.0, 5.0)], [(0.0, 2.82), (1.88, 4.7)]),  # overlap never grows
    ],
)
def test_the_stretches_of_one_part_fit_together_and_recover(
    cuts: list[tuple[float, float]], short: list[tuple[float, float]]
) -> None:
    old = _video(5.0, key=OLD)
    new = _video(4.7)
    once = cap.refresh(_brief(*cuts), {OLD: new}, {OLD: old.params})
    assert _cuts(once) == [pytest.approx(cut) for cut in short]
    back, longer = _again(once, new, 5.0)
    assert _cuts(back, longer.object_key) == [pytest.approx(cut) for cut in cuts]


def test_one_stretch_changed_by_the_owner_forgets_what_the_part_wanted() -> None:
    new = _video(4.7)
    once = cap.refresh(_brief((0.0, 2.5), (2.5, 5.0)), {OLD: new}, None)
    first, second = once.brief.media.segments
    edited = second.model_copy(update={"end_s": 4.0})
    media = once.brief.media.model_copy(update={"segments": (first, edited)})
    once = replace(once, brief=once.brief.model_copy(update={"media": media}))
    after, longer = _again(once, new, 5.0)
    assert _cuts(after, longer.object_key) == [(0.0, 2.35), (2.35, 4.0)]


@pytest.mark.parametrize(("own", "end"), [((55.0,), 5.0), ((40.0, 15.2), 4.8)])
def test_what_is_won_back_stops_at_the_videos_60_seconds(
    own: tuple[float, ...], end: float
) -> None:
    old = _video(5.0, key=OLD)
    new = _video(4.5)
    once = cap.refresh(_brief((0.0, 5.0), own=own[:0]), {OLD: new}, {OLD: old.params})
    media = once.brief.media
    segments = media.segments + tuple(_own(seconds) for seconds in own)
    brief = once.brief.model_copy(update={"media": media.model_copy(update={"segments": segments})})
    back, longer = _again(replace(once, brief=brief), new, 5.0)
    assert _cuts(back, longer.object_key) == [(0.0, end)]
    assert sum(s.output_seconds for s in back.brief.media.segments) <= 60.0 + 1e-6


def test_a_clip_made_without_the_wish_stays_as_today() -> None:
    old = _video(4.7, key=OLD)
    after = cap.refresh(_brief((0.0, 4.7)), {OLD: _video(5.0)}, {OLD: old.params})
    assert _cuts(after) == [(0.0, 4.7)] and after.wishes == ()


def test_a_pass_run_again_gives_the_same_cut_and_wish() -> None:
    old = _video(5.0, key=OLD)
    new = _video(4.7)
    brief = _brief((0.0, 5.0))
    once = cap.refresh(brief, {OLD: new}, {OLD: old.params})
    assert cap.refresh(brief, {OLD: new}, {OLD: old.params}) == once
    assert [asset for asset, _ in once.wishes] == [new.asset_id]


def test_won_back_at_the_cap_never_passes_60_seconds_and_stays_put() -> None:
    old = _video(3.0, key=OLD)
    new = _video(3.0)
    brief = _brief((0.0, 3.0), (2.5, 4.5), own=(3.0, 53.667))
    once = cap.refresh(brief, {OLD: new}, {OLD: old.params})
    again, longer = _again(once, new, 3.0)
    for resolved, key in ((once, NEW), (again, longer.object_key)):
        assert sum(s.output_seconds for s in resolved.brief.media.segments) <= 60.0
        assert _cuts(resolved, key) == [(0.0, 2.0), (1.667, 3.0)]


def _overlap(a: SourceSegment, b: SourceSegment) -> float:
    return max(0.0, min(a.end_s, b.end_s) - max(a.start_s, b.start_s))


def test_many_clips_near_60_seconds_keep_every_rule() -> None:
    rng = random.Random(25400156)
    for case in range(1500):
        brief = _clip((_own(4.0),), ())
        chosen: list[SourceSegment] = []
        for part in range(rng.randint(1, 3)):
            key = f"t/{TENANT_ID}/generated/p{part}/r1/video.mp4"
            at = rng.randint(0, 1000) / 1000
            for _ in range(min(rng.randint(1, 3), 7 - len(chosen))):
                length = rng.randint(500, 2000) / 1000
                speed = rng.choice((1.0, 1.0, 1.25, 1.5, 2.0))
                end = round(at + length, 3)
                chosen.append(SourceSegment(key=key, start_s=at, end_s=end, speed=speed))
                # a gap or an overlap with the next one
                at = round(max(0.0, end + rng.randint(-600, 600) / 1000), 3)
        rng.shuffle(chosen)
        slack = rng.choice((0, 0, rng.randint(0, 2000))) / 1000  # often right at the cap
        filler = 60.0 - sum(s.output_seconds for s in chosen) - slack
        segments = (*chosen, _own(math.floor(filler * 1000) / 1000))
        brief = brief.model_copy(
            update={"media": brief.media.model_copy(update={"segments": segments})}
        )
        #: the file each part plays in the brief
        files = {s.key: _video(10.0, key=s.key) for s in chosen}
        # every part comes back short, the same length again, long enough, then whatever
        short = rng.randint(1500, 4000) / 1000
        lengths = (short, short, 10.0, rng.randint(1500, 9000) / 1000)
        for made in lengths:
            news = {k: replace(_video(made, key=f"{k}+"), seconds=10.0) for k in files}
            resolved = cap.refresh(brief, news, {k: v.params for k, v in files.items()})
            out = resolved.brief.media.segments
            assert sum(s.output_seconds for s in out) <= 60.0, (case, made)
            for i, own in enumerate(chosen):
                assert out[i].end_s <= made + 1e-6 and out[i].speed == own.speed, (case, made)
                for j in range(i + 1, len(chosen)):
                    if chosen[j].key == own.key:
                        allowed = _overlap(own, chosen[j])
                        assert _overlap(out[i], out[j]) <= allowed + 2e-3, (case, made)
            wishes = dict(resolved.wishes)
            files = {}
            for video in news.values():
                if video.asset_id in wishes:
                    part = {**video.params["part"], "cut_wish": wishes[video.asset_id]}
                    video = replace(video, params={"part": part})
                files[video.object_key] = video
            brief = resolved.brief
            # the same pass on what it left, over the same file: nothing moves
            same = {k: replace(v, object_key=f"{k}=") for k, v in files.items()}
            repeat = cap.refresh(brief, same, {k: v.params for k, v in files.items()})
            assert [(s.start_s, s.end_s) for s in repeat.brief.media.segments] == [
                (pytest.approx(s.start_s, abs=2e-3), pytest.approx(s.end_s, abs=2e-3)) for s in out
            ], (case, made)


def test_overlapping_stretches_refreshed_to_exactly_60_seconds_are_accepted() -> None:
    # found with random.Random(25400156): the same part's overlapping stretches slid into
    # a shorter file sum, with the owner's video, to a hair over the 60 s they make
    brief = _brief((2.186, 2.999), (2.793, 3.326), own=(58.654,))
    out = cap.refresh(brief, {OLD: _video(2.801)}, {OLD: _video(10.0, OLD).params}).brief
    assert sum(s.output_seconds for s in out.media.segments) == 60.00000000000001
    assert validate_brief_recipe(out) == ()


@pytest.mark.parametrize("seconds", [60.001, 2.999])
def test_a_length_a_millisecond_out_of_range_is_still_refused(seconds: float) -> None:
    problems = validate_brief_recipe(_brief(own=(seconds,)))
    assert [p.code for p in problems] == ["local_length_out_of_range"]
