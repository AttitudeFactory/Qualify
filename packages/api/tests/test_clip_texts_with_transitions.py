"""m-25460992: a Clip's texts and effects move on the JOINED video, where transitions overlap
the blocks, when a block is made shorter or longer or is taken out.

Offline: pure functions and the real effects library; no file is read, nothing is paid."""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import Any
from uuid import uuid4

import pytest
from qualify_creative.schemas import (
    ClipAvatarSlot,
    ContentBrief,
    EffectUse,
    SourceSegment,
    VideoTextLayer,
)

from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative.video_pipeline import validate_brief_recipe
from qualify_api.creative.video_pipeline.recipe import CLIP_BLOCK_TRANSITIONS_SWITCH

from .test_clip_ai_parts import OTHER, _block, _clip, _entry, _own, _switches, queue_on
from .test_clip_avatar import BOTH_ON
from .test_content_service import TENANT_ID

__all__ = ["_switches", "queue_on"]  # fixtures used by name, or autouse

FADE = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.5})
Span = tuple[float, float | None]


@pytest.fixture(autouse=True)
def _avatar_and_join_switches(monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: PT004
    for switch in (*BOTH_ON, CLIP_BLOCK_TRANSITIONS_SWITCH):
        monkeypatch.setenv(switch, "on")


def _faded(segment: SourceSegment) -> SourceSegment:
    return segment.model_copy(update={"transition_in": FADE})


def _media(*spans: Span) -> dict[str, Any]:
    """A text, and a smoke layer when it has an end, on each span."""
    return {
        "text_layers": tuple(VideoTextLayer(text="x", start_s=a, end_s=b) for a, b in spans),
        "effects": tuple(
            EffectUse(effect_id="humo_capa", version=1, start_s=a, end_s=b)
            for a, b in spans
            if b is not None
        ),
    }


def _texts(brief: ContentBrief) -> list[Span]:
    return [(t.start_s, t.end_s) for t in brief.media.text_layers]


def _effects(brief: ContentBrief) -> list[Span]:
    return [(f.start_s, f.end_s) for f in brief.media.effects]


def _moved_to(brief: ContentBrief, *spans: Span) -> None:
    assert _texts(brief) == list(spans)
    assert _effects(brief) == [s for s in spans if s[1] is not None]


def _video(seconds: float) -> cap.AiPartVideo:
    return cap.AiPartVideo(
        asset_id=uuid4(),
        object_key=f"t/{TENANT_ID}/generated/{uuid4()}/video.mp4",
        seconds=seconds,
        params={"part": {"made_seconds": seconds, "generation_seconds": seconds}},
    )


def _avatar_video(seconds: float) -> ca.BlockVideo:
    return ca.BlockVideo(
        asset_id=uuid4(),
        object_key=f"t/{TENANT_ID}/generated/{uuid4()}/avatar.mp4",
        seconds=seconds,
    )


def _slot(at: int, seconds: int = 5) -> ClipAvatarSlot:
    return ClipAvatarSlot(slot=2, at=at, seconds_estimate=seconds)


def _fit(brief: ContentBrief, came_out: float | None) -> ContentBrief:
    """`fit_plan` with the one avatar `came_out` seconds long (None: taken out)."""
    plan = brief.media.clip_avatar_plan
    made = {} if came_out is None else {plan[0].slot: _avatar_video(came_out)}
    keep, removed = (plan, ()) if came_out is not None else ((), plan)
    fit = ca.fit_plan(brief, made, keep=keep, removed=removed)
    assert fit.brief is not None
    return fit.brief


def _trimmed(
    segments: Sequence[SourceSegment], at: int, end: float, made: float, *spans: Span
) -> ContentBrief:
    """«Recortar parte» of the made part at `at` (its file `made` s long) to `0..end`."""
    video = _video(made)
    segments = list(segments)
    segments[at] = segments[at].model_copy(update={"key": video.object_key})
    brief = _clip(tuple(segments), (), **_media(*spans))
    ask = act.TrimAsk(state="ready", video=video, start_s=0.0, end_s=end)
    planned = act.plan_trims(TENANT_ID, brief, uuid4(), [ask])
    assert planned.brief is not None
    return planned.brief


def _generated(seconds: float, **over: Any) -> SourceSegment:
    return _own(seconds, key=f"t/{TENANT_ID}/generated/{uuid4()}/video.mp4", **over)


# -- the two cases of the ticket -----------------------------------------------------------------
# 1: own 5, own 5 faded, avatar 5, part 5: the avatar out, 14.5-17 -> 9.5-12
# 2: part 6, part 6 faded, own 2.5, avatar 5, own 3: the second part out, 19.2-21.9 -> 13.7-16.4


def _case_one(**media: Any) -> ContentBrief:
    return _clip(
        (_own(5.0), _faded(_own(5.0, key=OTHER)), _block(0, 5)),
        (_entry(5),),
        clip_avatar_plan=(_slot(2),),
        **media,
    )


def _case_two(**media: Any) -> ContentBrief:
    return _clip(
        (_block(0, 6), _faded(_block(1, 6)), _own(2.5), _own(3.0, key=OTHER)),
        (_entry(6), _entry(6)),
        clip_avatar_plan=(_slot(3),),
        **media,
    )


def test_fit_plan_moves_a_text_back_past_a_removed_avatar() -> None:
    _moved_to(_fit(_case_one(**_media((14.5, 17.0))), None), (9.5, 12.0))


def test_resolve_moves_a_text_back_past_a_removed_part() -> None:
    brief = _clip(
        (_own(5.0), _faded(_own(5.0, key=OTHER)), _block(0, 5), _own(5.0)),
        (_entry(5),),
        **_media((14.5, 17.0)),
    )
    _moved_to(cap.resolve(brief, {}).brief, (9.5, 12.0))


def test_resolve_moves_the_smoke_with_its_scene_after_an_earlier_part_is_gone() -> None:
    fitted = _fit(_case_two(**_media((19.2, 21.9))), 5.0)
    _moved_to(fitted, (19.2, 21.9))  # nothing changed yet
    _moved_to(cap.resolve(fitted, {0: _video(6.0)}).brief, (13.7, 16.4))


@pytest.mark.parametrize(
    ("brief", "kwargs", "span", "after"),
    [
        (_case_one, {"removed_avatars": frozenset({2})}, (14.5, 17.0), (9.5, 12.0)),
        (_case_two, {"removed_parts": frozenset({2})}, (19.2, 21.9), (13.7, 16.4)),
    ],
)
def test_remaining_brief_moves_as_the_assembly_does(
    brief: Any, kwargs: dict[str, Any], span: Span, after: Span
) -> None:
    rest = cap.remaining_brief(brief(**_media(span)), TENANT_ID, made=False, **kwargs)
    _moved_to(rest, after)


def test_refresh_moves_the_texts_by_what_a_part_lost() -> None:
    old = _generated(5.0)
    brief = _clip(
        (_own(5.0), _faded(_own(5.0, key=OTHER)), old, _own(5.0)),
        (),
        **_media((14.5, 17.0)),
    )
    # the new file is 3 s: the part plays all of it, and what follows comes 2 s earlier
    _moved_to(cap.refresh(brief, {old.key: _video(3.0)}).brief, (12.5, 15.0))


def test_plan_trims_moves_the_texts_with_their_scene() -> None:
    segments = (_own(5.0), _faded(_own(5.0, key=OTHER)), _generated(5.0), _own(5.0))
    brief = _trimmed(segments, 2, 3.0, 5.0, (14.5, 17.0))
    _moved_to(brief, (12.5, 15.0))


# -- a block shorter or longer -------------------------------------------------------------------


def _target_line(before: bool, after: bool, speed: float, block: SourceSegment) -> tuple:
    """Own 6 s (at `speed`), `block`, own 6 s; the joins asked, and the block's and the
    last one's planned starts for a 5 s block."""
    first = _own(6.0 * speed, speed=speed)
    mid = _faded(block) if before else block
    last = _faded(_own(6.0, key=OTHER)) if after else _own(6.0, key=OTHER)
    start = 6.0 - (0.5 if before else 0.0)
    return (first, mid, last), start, start + 5.0 - (0.5 if after else 0.0)


def _expected(start: float, last: float, real: float, into: float, out: float) -> tuple:
    """Before the block unmoved; inside it, what is within its joins keeps its distance to
    that edge and the rest moves in proportion; after it, by what it changed."""

    def place(offset: float) -> float:
        if offset <= into:
            return start + offset
        if offset >= 5 - out:
            return start + real - (5 - offset)
        return start + into + (offset - into) * (real - into - out) / (5 - into - out)

    return (
        (1.0, 4.0),
        (round(place(1), 3), round(place(4), 3)),
        (round(last + 1 + real - 5, 3), round(last + 3 + real - 5, 3)),
    )


def _asked_spans(start: float, last: float) -> tuple[Span, ...]:
    return ((1.0, 4.0), (start + 1, start + 4), (last + 1, last + 3))


@pytest.mark.parametrize("speed", [1, 3])
@pytest.mark.parametrize(("before", "after"), [(True, False), (False, True), (True, True)])
@pytest.mark.parametrize("came_out", [3.0, 7.0])
def test_an_avatar_shorter_or_longer(
    came_out: float, before: bool, after: bool, speed: float
) -> None:
    first = _own(6.0 * speed, speed=speed)
    last = _own(6.0, key=OTHER)
    _, start, last_at = _target_line(False, after, speed, _generated(5.0))
    # an avatar has no join of its own: `before` is not one of its cases
    segments = (first, _faded(last) if after else last)
    brief = _clip(
        segments, (), clip_avatar_plan=(_slot(1),), **_media(*_asked_spans(start, last_at))
    )
    out = 0.5 if after else 0.0
    _moved_to(_fit(brief, came_out), *_expected(start, last_at, came_out, 0.0, out))


@pytest.mark.parametrize("speed", [1, 3])
@pytest.mark.parametrize(("before", "after"), [(True, False), (False, True), (True, True)])
def test_a_part_shorter(before: bool, after: bool, speed: float) -> None:
    segments, start, last_at = _target_line(before, after, speed, _block(0, 5))
    brief = _clip(segments, (_entry(5),), **_media(*_asked_spans(start, last_at)))
    made = cap.resolve(brief, {0: _video(3.0)}).brief
    joins = (0.5 if before else 0.0, 0.5 if after else 0.0)
    _moved_to(made, *_expected(start, last_at, 3.0, *joins))


@pytest.mark.parametrize("speed", [1, 3])
@pytest.mark.parametrize(("before", "after"), [(True, False), (False, True), (True, True)])
def test_a_part_longer(before: bool, after: bool, speed: float) -> None:
    segments, start, last_at = _target_line(before, after, speed, _generated(5.0))
    brief = _trimmed(segments, 1, 7.0, 8.0, *_asked_spans(start, last_at))
    joins = (0.5 if before else 0.0, 0.5 if after else 0.0)
    _moved_to(brief, *_expected(start, last_at, 7.0, *joins))


# -- blocks taken out ----------------------------------------------------------------------------


def _four(*gone: int, **media: Any) -> ContentBrief:
    """Four parts of 5 s, each faded into the one before: they start at 0, 4.5, 9, 13.5."""
    segments = (_block(0, 5), *(_faded(_block(n, 5)) for n in (1, 2, 3)))
    brief = _clip(segments, tuple(_entry(5) for _ in range(4)), **media)
    return cap.resolve(brief, {n: _video(5.0) for n in range(4) if n not in gone}).brief


def test_several_blocks_in_a_row_taken_out() -> None:
    brief = _four(1, 2, **_media((2.0, 4.0), (6.0, 16.0), (15.0, 17.0)))
    # the block after shares a join with the first one now (4.5-5.0): what was over the
    # blocks taken out starts once it is over
    _moved_to(brief, (2.0, 4.0), (5.0, 7.0), (6.0, 8.0))


def test_the_first_block_taken_out_and_the_next_one_loses_its_join() -> None:
    brief = _four(0, **_media((1.0, 8.0), (10.0, 12.0)))
    assert brief.media.segments[0].transition_in is None
    _moved_to(brief, (0.0, 3.5), (5.5, 7.5))


def test_the_last_block_taken_out() -> None:
    brief = _four(3, **_media((10.0, 17.0), (15.0, 17.0)))
    _moved_to(brief, (10.0, 14.0))


@pytest.mark.parametrize("jitter", [-0.0003, 0.0, 0.0003])
@pytest.mark.parametrize(
    "span",
    [
        (4.5, 9.5),  # the whole block, its two joins included
        (4.5, 5.0),  # the join it shares with the block before
        (6.0, 8.0),
    ],
)
def test_what_is_only_over_a_removed_block_leaves_nothing(span: Span, jitter: float) -> None:
    brief = _four(1, **_media((span[0] - jitter, span[1] + jitter)))
    _moved_to(brief)


@pytest.mark.parametrize("jitter", [-0.0003, 0.0, 0.0003])
def test_a_start_a_hair_before_the_entering_block_is_its_own(jitter: float) -> None:
    brief = _clip((_block(0, 5), _faded(_own(6.0))), (_entry(5),), **_media((4.5 + jitter, 7.0)))
    # the part came out 2 s shorter: the own video enters at 2.5 and the text with it,
    # never at the end of the part before (3.0)
    _moved_to(cap.resolve(brief, {0: _video(3.0)}).brief, (2.5, 5.0))


@pytest.mark.parametrize("jitter", [-0.0003, 0.0, 0.0003])
def test_an_end_a_hair_after_the_leaving_block_is_its_own(jitter: float) -> None:
    brief = _clip(
        (_own(6.0), _faded(_block(0, 5)), _faded(_own(6.0, key=OTHER))),
        (_entry(5),),
        **_media((2.0, 10.5 + jitter)),
    )
    # the block leaving ends at 10.5 planned, 8.5 real; the entering one starts at 8.0
    _moved_to(cap.resolve(brief, {0: _video(3.0)}).brief, (2.0, 8.5))


def test_a_text_across_a_join_and_one_without_an_end() -> None:
    brief = _four(1, **_media((3.0, 11.0), (12.0, None), (6.0, None)))
    assert _texts(brief) == [(3.0, 6.5), (7.5, None), (5.0, None)]


def test_moving_twice_with_no_other_change_does_not_move_again() -> None:
    brief = _four(1, **_media((3.0, 11.0), (4.7, 9.3), (12.0, None)))
    again = cap.refresh(brief, {}).brief
    assert (_texts(again), _effects(again)) == (_texts(brief), _effects(brief))


# -- a seeded sweep ------------------------------------------------------------------------------


def old_times(line: Sequence[ca.LineBlock], spans: Sequence[Span]) -> list[Span | None]:
    """What moved the times before m-25460992: the blocks end to end (the reference for a
    line without joins)."""
    points = [(0.0, 0.0)]
    for block in line:
        e, r = points[-1]
        points.append(
            (e + block.planned_s, r if block.real is None else r + block.real.output_seconds)
        )

    def move(t: float) -> float:
        for (e0, r0), (e1, r1) in zip(points, points[1:], strict=False):
            if t <= e1:
                return r0 if e1 <= e0 else r0 + (max(t, e0) - e0) * (r1 - r0) / (e1 - e0)
        return points[-1][1] + (t - points[-1][0])

    total = int(points[-1][1] * 1000 + 1e-6) / 1000
    out: list[Span | None] = []
    for a, b in spans:
        start = round(move(a), 3)
        end = None if b is None else round(min(move(b), total), 3)
        gone = start >= total or (end is not None and end <= start)
        out.append(None if gone else (start, end))
    return out


def moved(line: Sequence[ca.LineBlock], span: Span) -> Span | None:
    layer = VideoTextLayer.model_construct(text="x", start_s=span[0], end_s=span[1])
    retimed = ca.retime_on_joined(line, [layer], [])
    assert (len(retimed.texts), retimed.dropped) in ((1, 0), (0, 1))
    return (retimed.texts[0].start_s, retimed.texts[0].end_s) if retimed.texts else None


def random_line(rng: random.Random, joins: bool) -> list[ca.LineBlock]:
    line = []
    for _ in range(rng.randint(1, 6)):
        planned = rng.randint(2000, 9000) / 1000
        fate = rng.choice(("same", "same", "other", "gone"))
        real = planned if fate == "same" else rng.randint(2000, 9000) / 1000
        join = FADE if joins and rng.random() < 0.6 else None
        segment = SourceSegment.model_construct(
            kind="video", key="k", start_s=0.0, end_s=real, speed=1.0, transition_in=join
        )
        line.append(ca.LineBlock(planned, join, None if fate == "gone" else segment))
    return line


def random_spans(rng: random.Random, line: Sequence[ca.LineBlock]) -> list[Span]:
    edges, clock = [0.0], 0.0
    for block in line:
        clock += block.planned_s
        edges.append(round(clock, 3))
    spans: list[Span] = []
    for _ in range(6):
        a, b = sorted(
            rng.choice(edges) if rng.random() < 0.4 else rng.randint(0, int(clock * 1000)) / 1000
            for _ in range(2)
        )
        spans.append((a, None if rng.random() < 0.15 else b))
    return spans


def planned_windows(line: Sequence[ca.LineBlock]) -> list[tuple[float, float, float, float]]:
    """`(start, end, overlap in, overlap out)` of each planned block with 0.5 s fades."""
    overlaps = [0.5 if i and b.transition_in else 0.0 for i, b in enumerate(line)] + [0.0]
    out, clock = [], 0.0
    for block, into, after in zip(line, overlaps, overlaps[1:], strict=False):
        start = clock - into
        clock = start + block.planned_s
        out.append((start, clock, into, after))
    return out


def test_sweep_without_joins_is_the_old_count() -> None:
    rng = random.Random(25460992)
    for _ in range(600):
        line = random_line(rng, joins=False)
        spans = random_spans(rng, line)
        assert [moved(line, s) for s in spans] == old_times(line, spans), (line, spans)


def test_sweep_with_joins_keeps_the_place_inside_a_block_that_does_not_change() -> None:
    rng = random.Random(25460992)
    checked = 0
    for _ in range(600):
        line = random_line(rng, joins=True)
        kept = [b.real for b in line if b.real is not None]
        clock, at = 0.0, 0
        for block, (ps, pe, into, after) in zip(line, planned_windows(line), strict=True):
            if block.real is None:
                continue
            rs = clock - (0.5 if at and kept[at].transition_in else 0.0)
            clock, at = rs + block.real.output_seconds, at + 1
            if block.real.output_seconds != block.planned_s:
                continue
            low, high = ps + into + 0.002, pe - after - 0.002
            a, b = sorted(round(rng.uniform(low, high), 3) for _ in range(2))
            if b - a < 0.01:
                continue
            got = moved(line, (a, b))
            assert got == pytest.approx((rs + a - ps, rs + b - ps), abs=0.001), (line, a, b)
            checked += 1
    assert checked > 500


# -- what is accepted is assembled ---------------------------------------------------------------


@pytest.mark.parametrize("span", [(0.5, 3.0), (4.6, 9.4), (9.5, 12.0), (14.5, 17.0), (12.0, 19.5)])
def test_what_remaining_brief_accepts_the_assembly_accepts_without_an_avatar(span: Span) -> None:
    brief = _case_one(**_media(span))
    rest = cap.remaining_brief(brief, TENANT_ID, removed_avatars=frozenset({2}), made=False)
    assembled = cap.resolve(_fit(brief, None), {0: _video(5.0)}).brief
    assert (_texts(assembled), _effects(assembled)) == (_texts(rest), _effects(rest))
    assert validate_brief_recipe(rest, tenant_id=TENANT_ID) == ()
    assert validate_brief_recipe(assembled, tenant_id=TENANT_ID) == ()


@pytest.mark.parametrize("span", [(0.5, 3.0), (7.0, 13.0), (12.0, 13.5), (19.2, 21.9)])
def test_what_remaining_brief_accepts_the_assembly_accepts_without_a_part(span: Span) -> None:
    brief = _case_two(**_media(span))
    rest = cap.remaining_brief(brief, TENANT_ID, removed_parts=frozenset({2}), made=False)
    assembled = cap.resolve(_fit(brief, 5.0), {0: _video(6.0)}).brief
    assert (_texts(assembled), _effects(assembled)) == (_texts(rest), _effects(rest))
    assert validate_brief_recipe(assembled, tenant_id=TENANT_ID) == ()


# -- what did not overlap before does not after --------------------------------------------------


def _shorter_avatar(**media: Any) -> ContentBrief:
    brief = _clip((_faded(_own(5.5)),), (), clip_avatar_plan=(_slot(0),), **media)
    return _fit(brief, 4.6)


def _shorter_part(**media: Any) -> ContentBrief:
    brief = _clip((_block(0, 5), _faded(_own(5.5))), (_entry(5),), **media)
    return cap.resolve(brief, {0: _video(4.6)}).brief


def _refreshed_part(**media: Any) -> ContentBrief:
    old = _generated(5.0)
    brief = _clip((old, _faded(_own(5.5, key=OTHER))), (), **media)
    return cap.refresh(brief, {old.key: _video(4.6)}).brief


@pytest.mark.parametrize("made", [_shorter_avatar, _shorter_part, _refreshed_part])
def test_two_texts_end_to_end_stay_end_to_end_at_a_join(made: Any) -> None:
    _moved_to(made(**_media((0.0, 4.5), (4.5, 10.0))), (0.0, 4.1), (4.1, 9.6))


def test_two_texts_end_to_end_after_a_trim() -> None:
    segments = (_generated(5.0), _faded(_own(5.5, key=OTHER)))
    brief = _trimmed(segments, 0, 3.0, 5.0, (0.0, 4.5), (4.5, 10.0))
    _moved_to(brief, (0.0, 2.5), (2.5, 8.0))


@pytest.mark.parametrize(
    ("came_out", "smoke"), [(4.98, (5.0, 6.991)), (5.0, (5.0, 7.0))], ids=["short", "same"]
)
def test_smoke_right_after_an_avatar_stays_off_it(came_out: float, smoke: Span) -> None:
    brief = _clip(
        (_faded(_block(0, 5)),), (_entry(5),), clip_avatar_plan=(_slot(0),), **_media((5.0, 7.0))
    )
    made = cap.resolve(_fit(brief, 5.0), {0: _video(came_out)}).brief
    _moved_to(made, smoke)
    assert validate_brief_recipe(made, tenant_id=TENANT_ID) == ()


def test_smoke_right_after_an_avatar_after_a_trim() -> None:
    avatar = _own(5.0)  # the avatar made: a block with no join of its own
    brief = _trimmed((avatar, _faded(_generated(5.0))), 1, 3.0, 5.0, (5.0, 7.0))
    _moved_to(brief, (5.0, 6.111))


def test_smoke_after_a_part_taken_out_starts_where_the_avatar_ends() -> None:
    brief = _clip(
        (_block(0, 6), _faded(_own(6.0))),
        (_entry(6),),
        clip_avatar_plan=(_slot(0),),
        **_media((10.5, 13.0)),
    )
    rest = cap.remaining_brief(brief, TENANT_ID, removed_parts=frozenset({1}), made=False)
    assembled = cap.resolve(_fit(brief, 5.0), {}).brief
    _moved_to(rest, (5.0, 7.0))
    _moved_to(assembled, (5.0, 7.0))
    assert validate_brief_recipe(assembled, tenant_id=TENANT_ID) == ()


def _part_between_videos(*spans: Span) -> ContentBrief:
    return _clip(
        (_own(5.0), _block(0, 5), _faded(_own(5.0, key=OTHER))), (_entry(5),), **_media(*spans)
    )


def test_texts_around_a_removed_part_do_not_overlap() -> None:
    brief = _part_between_videos((2.0, 9.5), (9.5, 14.0))
    rest = cap.remaining_brief(brief, TENANT_ID, removed_parts=frozenset({1}), made=False)
    assembled = cap.resolve(brief, {}).brief
    _moved_to(rest, (2.0, 5.0), (5.0, 9.0))
    _moved_to(assembled, (2.0, 5.0), (5.0, 9.0))


def test_texts_around_a_trimmed_part_do_not_overlap() -> None:
    segments = (_own(5.0), _generated(5.0), _faded(_own(5.0, key=OTHER)))
    brief = _trimmed(segments, 1, 3.0, 5.0, (2.0, 9.5), (9.5, 14.0))
    _moved_to(brief, (2.0, 7.5), (7.5, 12.0))


def test_an_avatar_and_a_part_taken_out_are_two_moves_in_both_places() -> None:
    brief = _clip(
        (_own(7.0), _block(0, 6), _faded(_own(5.0, key=OTHER))),
        (_entry(6),),
        clip_avatar_plan=(_slot(2, 6),),
        **_media((12.6, 13.0), (18.3, 22.0)),
    )
    rest = cap.remaining_brief(
        brief,
        TENANT_ID,
        removed_parts=frozenset({1}),
        removed_avatars=frozenset({2}),
        made=False,
    )
    assembled = cap.resolve(_fit(brief, None), {}).brief
    _moved_to(rest, (7.0, 10.0))
    _moved_to(assembled, (7.0, 10.0))


@pytest.mark.parametrize("seed", range(150))
def test_the_check_and_the_assembly_give_the_same_times(seed: int) -> None:
    rng = random.Random(seed)
    blocks: list[SourceSegment] = []
    entries = []
    for _ in range(rng.randint(1, 4)):
        if rng.random() < 0.6:
            segment = _block(len(entries), 5)
            entries.append(_entry(5))
        else:
            segment = _own(rng.randint(2, 7), key=OTHER)
        blocks.append(_faded(segment) if rng.random() < 0.6 else segment)
    at = rng.randint(0, len(blocks))
    # the joined length of the planned video (the avatar is 5 s and has no join of its own)
    total = 5 + sum(s.output_seconds if s.ai_part_at is None else 5 for s in blocks)
    total -= sum(0.5 for i, s in enumerate(blocks) if s.transition_in and (i or at == 0))
    spans = [tuple(sorted(rng.sample(range(int(total * 10) + 1), 2))) for _ in range(3)]
    brief = _clip(
        tuple(blocks),
        tuple(entries),
        clip_avatar_plan=(_slot(at),),
        **_media(*((a / 10, b / 10) for a, b in spans)),
    )
    gone = {n for n in range(len(entries)) if rng.random() < 0.5}
    avatar_gone = rng.random() < 0.5
    if all(s.ai_part_at in gone for s in blocks):
        return  # nothing of the owner's left to assemble
    rest = cap.remaining_brief(
        brief,
        TENANT_ID,
        removed_parts=frozenset(n + 1 for n in gone),
        removed_avatars=frozenset({2}) if avatar_gone else frozenset(),
        made=False,
    )
    fitted = _fit(brief, None if avatar_gone else 5.0)
    videos = {n: _video(5.0) for n in range(len(entries)) if n not in gone}
    assembled = cap.resolve(fitted, videos).brief
    assert (_texts(assembled), _effects(assembled)) == (_texts(rest), _effects(rest))


def _in_order(line: Sequence[ca.LineBlock], first: Span, second: Span) -> None:
    a, b = moved(line, first), moved(line, second)
    assert a is None or b is None or a[1] <= b[0], (line, first, second, a, b)


def _crosses(span: Span, window: tuple[float, float]) -> bool:
    return min(span[1], window[1]) - max(span[0], window[0]) > 0.0011


def test_sweep_keeps_the_order_and_the_smoke_off_the_avatars() -> None:
    rng = random.Random(460992)
    pairs = smoke = 0
    for _ in range(3000):
        line = random_line(rng, joins=True)
        avatars = [i for i in range(len(line)) if rng.random() < 0.25]
        for i in avatars:  # an avatar has no join of its own
            real = line[i].real
            line[i] = ca.LineBlock(
                line[i].planned_s,
                None,
                None if real is None else real.model_copy(update={"transition_in": None}),
            )
        windows = planned_windows(line)
        end = windows[-1][1]
        cuts = [edge for w in windows for edge in (w[0], w[1])]
        points = sorted(
            min(end, rng.choice(cuts)) if rng.random() < 0.5 else rng.uniform(0, end)
            for _ in range(4)
        )
        points = [round(p, 3) for p in points]
        first, second = (points[0], points[1]), (points[2], points[3])
        if first[1] > first[0] and second[1] > second[0]:
            _in_order(line, first, second)
            _in_order(line, (first[0], points[2]), (points[2], second[1]))
            pairs += 1
        # two moves, as with avatars and parts taken out: the avatars first
        parts = [i for i in range(len(line)) if i not in avatars]
        one = [b if i in avatars else b._replace(real=_same(b)) for i, b in enumerate(line)]
        step = ca.retime_on_joined(one, _layers(first, second), [])
        left = [(i, s) for i, s in zip((i for i, b in enumerate(one) if b.real), step.segments)]
        two = [
            ca.LineBlock(s.output_seconds, s.transition_in, line[i].real if i in parts else s)
            for i, s in left
        ]
        again = ca.retime_on_joined(two, step.texts, []).texts
        assert all(a.end_s <= b.start_s for a, b in zip(again, again[1:], strict=False))
        # smoke that did not cross an avatar does not after
        stays = [
            ca.LineBlock(b.real.output_seconds, b.real.transition_in, b.real)
            for b in line
            if b.real is not None
        ]
        real = iter(w[:2] for w in planned_windows(stays))
        placed = [None if b.real is None else next(real) for b in line]
        for span in (first, second):
            after = moved(line, span) if span[1] > span[0] else None
            for i in avatars:
                if after is None or placed[i] is None or _crosses(span, windows[i][:2]):
                    continue
                assert not _crosses(after, placed[i]), (line, span, after, i)
                smoke += 1
    assert pairs > 2000 and smoke > 500


def _same(block: ca.LineBlock) -> SourceSegment:
    """`block` at its planned length."""
    return SourceSegment.model_construct(
        kind="video",
        key="k",
        start_s=0.0,
        end_s=block.planned_s,
        speed=1.0,
        transition_in=block.transition_in,
    )


def _layers(*spans: Span) -> list[VideoTextLayer]:
    return [VideoTextLayer.model_construct(text="x", start_s=a, end_s=b) for a, b in spans if b > a]


# -- the edges -----------------------------------------------------------------------------------


def _line(*blocks: tuple[float, float | None, bool]) -> list[ca.LineBlock]:
    """`(planned, real or None, faded)` for each block."""
    return [
        ca.LineBlock(
            planned,
            FADE if fade else None,
            None
            if real is None
            else SourceSegment.model_construct(
                kind="video",
                key="k",
                start_s=0.0,
                end_s=real,
                speed=1.0,
                transition_in=FADE if fade else None,
            ),
        )
        for planned, real, fade in blocks
    ]


@pytest.mark.parametrize(
    "line",
    [
        _line((5, 5, False), (5, 5, True), (5, 5, False)),
        _line((5, 5, False), (5, 5, False), (5, 5, True)),
    ],
)
def test_nothing_changed_moves_nothing_even_next_to_a_join(line: list[ca.LineBlock]) -> None:
    join = next(w[0] for w in planned_windows(line) if w[2])
    for span in [(join - 0.003, 14.0), (1.0, join + 0.5 + 0.003), (join - 0.003, join + 0.003)]:
        span = (round(span[0], 3), round(span[1], 3))
        assert moved(line, span) == span
    # within the millisecond it is the entering block's start: the join itself
    assert moved(line, (join - 0.0008, 14.0)) == (join, 14.0)
    assert moved(line, (1.0, join + 0.5008)) == (1.0, join + 0.5)


def test_a_cut_has_no_margin() -> None:
    line = _line((5, 7, False), (5, 5, False))
    assert moved(line, (4.9992, 9.0)) == (6.999, 11.0)


def test_a_text_inside_the_join_left_by_a_removed_first_block() -> None:
    brief = _four(0, **_media((4.6, 4.9)))
    _moved_to(brief, (0.1, 0.4))


def test_what_ends_after_the_last_block_is_cut_where_the_video_ends() -> None:
    assert moved(_line((5, 4, False), (5, 5, True)), (6.0, 30.0)) == (5.0, 8.5)


def test_the_dropped_effects_are_counted() -> None:
    line = _line((5, 5, False), (5, None, False))
    text = VideoTextLayer(text="x", start_s=6.0, end_s=8.0)
    smoke = EffectUse(effect_id="humo_capa", version=1, start_s=6.0, end_s=8.0)
    assert ca.retime_on_joined(line, [text], [smoke]).dropped == 2


def test_a_part_too_short_for_its_two_joins_is_refused() -> None:
    brief = _clip((_own(5.0), _faded(_block(0, 5)), _faded(_own(5.0, key=OTHER))), (_entry(5),))
    made = cap.resolve(brief, {0: _video(0.8)}).brief
    codes = [p.code for p in validate_brief_recipe(made, tenant_id=TENANT_ID)]
    assert "transitions_longer_than_block" in codes


# -- a block shortened next to one taken out -----------------------------------------------------


def _faded_by(segment: SourceSegment, seconds: float) -> SourceSegment:
    use = EffectUse(effect_id="fundido", version=2, params={"duration_s": seconds})
    return segment.model_copy(update={"transition_in": use})


def _shortened_by_a_removed_part(fade: float, came_out: float, smoke: Span) -> ContentBrief:
    """Avatar 5 s; a part (faded) that comes out `came_out` s; a faded part taken out; own
    5 s. The smoke is over the part that stays."""
    brief = _clip(
        (_faded_by(_block(0, 5), fade), _faded_by(_block(1, 5), fade), _own(5.0)),
        (_entry(5), _entry(5)),
        clip_avatar_plan=(_slot(0),),
        **_media(smoke),
    )
    return cap.resolve(_fit(brief, 5.0), {0: _video(came_out)}).brief


def test_the_join_into_a_removed_block_no_longer_counts() -> None:
    made = _shortened_by_a_removed_part(0.8, 1.5, (5.0, 8.0))
    _moved_to(made, (5.0, 5.5))  # it does not go back over the avatar (it ends at 5.0)
    assert validate_brief_recipe(made, tenant_id=TENANT_ID) == ()


def test_smoke_over_a_part_trimmed_to_its_join_stays() -> None:
    made = _shortened_by_a_removed_part(0.5, 1.0, (5.5, 8.5))
    _moved_to(made, (5.056, 5.389))


def test_a_block_left_first_has_no_join_before_it() -> None:
    """1.5 s holds the join left (the recipe is accepted) but not the two it was planned
    with; without the one into it, only the one with the own video is kept whole."""
    brief = _clip(
        (_block(0, 5), _faded_by(_block(1, 5), 0.8), _faded_by(_own(5.0), 0.8)),
        (_entry(5), _entry(5)),
        **_media((4.5, 8.0)),
    )
    made = cap.resolve(brief, {1: _video(1.5)}).brief
    _moved_to(made, (0.05, 0.633))
    assert validate_brief_recipe(made, tenant_id=TENANT_ID) == ()


@pytest.mark.parametrize(
    ("into", "out", "came_out"), [(0.5, 0.5, 1.0), (0.8, 0.5, 1.0), (0.8, 0.8, 1.5)]
)
def test_two_touching_texts_stay_in_order_over_a_block_left_first(
    into: float, out: float, came_out: float
) -> None:
    # part 5 s (taken out), part 5 s (comes out shorter), own 5 s: one text ends where
    # the own video comes in and the next starts there
    joins_at = 10.0 - into - out
    brief = _clip(
        (_block(0, 5), _faded_by(_block(1, 5), into), _faded_by(_own(5.0), out)),
        (_entry(5), _entry(5)),
        text_layers=(
            VideoTextLayer(text="a", start_s=joins_at - 2, end_s=joins_at),
            VideoTextLayer(text="b", start_s=joins_at, end_s=joins_at + 2),
        ),
    )
    made = cap.resolve(brief, {1: _video(came_out)}).brief
    first, second = _texts(made)
    assert first[0] < first[1] <= second[0] < second[1]
    assert validate_brief_recipe(made, tenant_id=TENANT_ID) == ()


def test_a_block_after_a_removed_one_keeps_its_join_while_something_is_left_before() -> None:
    """Avatar, a part taken out, a faded part trimmed to 2 s: it still joins the avatar, so
    what is past that join moves in proportion from its end."""
    brief = _clip(
        (_block(0, 5), _faded(_block(1, 5))),
        (_entry(5), _entry(5)),
        clip_avatar_plan=(_slot(0),),
        **_media((10.5, 12.5)),
    )
    made = cap.resolve(_fit(brief, 5.0), {1: _video(2.0)}).brief
    _moved_to(made, (5.167, 5.833))
    assert validate_brief_recipe(made, tenant_id=TENANT_ID) == ()


def test_a_refused_recipe_never_moves_a_text_before_the_video() -> None:
    # the first block left is shorter than the transition into the next: the recipe is
    # refused, and until then its times stay valid ones
    use = EffectUse(effect_id="fundido", version=2, params={"duration_s": 1.0})
    line = (
        ca.LineBlock(2.0, None, _own(0.805)),
        ca.LineBlock(2.0, use, _own(1.5, key=OTHER, transition_in=use)),
    )
    moved = ca.retime_on_joined(line, (VideoTextLayer(text="x", start_s=0.18, end_s=1.61),), ())
    assert all(t.start_s >= 0 and t.end_s > t.start_s for t in moved.texts)

