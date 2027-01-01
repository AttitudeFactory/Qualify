"""m-25461614: a part added to a made Clip moves its texts and effects on the JOINED video,
where transitions overlap the blocks; when the part never comes they go back to their seconds.

Offline: pure functions, the real effects library and the in-memory world; nothing is paid."""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import ContentBrief, SourceSegment

from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative.fsm import GENERATED
from qualify_api.creative.video_pipeline.ai_parts import _join_overlaps_s

from .test_clip_ai_part_actions import _actions, _fail, _made_clip
from .test_clip_ai_part_add import _add
from .test_clip_ai_parts import (
    OTHER,
    World,
    _block,
    _brief_of,
    _clip,
    _entry,
    _own,
    _switches,
    _world,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    queue_on,
)
from .test_clip_texts_with_transitions import (
    FADE,
    Span,
    _avatar_and_join_switches,
    _effects,
    _faded,
    _media,
    _moved_to,
    _texts,
    _video,
)
from .test_content_service import TENANT_ID

__all__ = [  # fixtures used by name, or autouse
    "_avatar_and_join_switches",
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]


def _added(brief: ContentBrief, position: int, seconds: int = 5, **kw: object) -> ContentBrief:
    return act.with_block_added(
        brief,
        _entry(seconds),
        position,
        origin=uuid4(),
        **kw,  # type: ignore[arg-type]
    )


def _gone(brief: ContentBrief) -> ContentBrief:
    """The added part never came: assembled without it."""
    return cap.resolve(brief, {}, added=True).brief


def _checked(brief: ContentBrief) -> ContentBrief:
    """What the waiting screen checks once the added part is taken out."""
    return cap.remaining_brief(brief, TENANT_ID, removed_parts=frozenset({1}), made=True)


def _windows(segments: Sequence[SourceSegment]) -> list[tuple[float, float]]:
    return ca._laid_windows([s.output_seconds for s in segments], _join_overlaps_s(segments))


def _three(**media: object) -> ContentBrief:
    return _clip((_own(5.0), _faded(_own(5.0, key=OTHER)), _faded(_own(5.0))), (), **media)


# -- the table of the plan -------------------------------------------------------------------------

TABLE: tuple[Span, ...] = ((9.0, 14.0), (8.0, 11.0), (4.5, 9.5))


def test_a_part_added_over_transitions_keeps_each_text_on_its_scene_and_back() -> None:
    brief = _three(**_media(*TABLE))
    added = _added(brief, 2)
    _moved_to(added, (14.0, 19.0), (8.0, 16.0), (4.5, 9.5))
    _moved_to(_gone(added), *TABLE)
    _moved_to(_checked(added), *TABLE)


# -- every place, every side of a transition -------------------------------------------------------


def _line(before: bool, after: bool, speed: float) -> tuple[SourceSegment, ...]:
    """Own, own (at `speed`), own: a transition into the second block (`before` the place 2)
    and into the third (`after` it)."""
    second, third = _own(6.0, key=OTHER, speed=speed), _own(6.0)
    return (_own(6.0), _faded(second) if before else second, _faded(third) if after else third)


def _anchored(segments: Sequence[SourceSegment]) -> list[tuple[int, Span]]:
    """A text inside each block, clear of its joins."""
    return [
        (i, (round(a + 0.6, 3), round(b - 0.6, 3))) for i, (a, b) in enumerate(_windows(segments))
    ]


def _on_its_scene(
    segments: Sequence[SourceSegment],
    texts: Sequence[Span],
    anchored: list[tuple[int, Span]],
    before: Sequence[SourceSegment],
    skip: int,
) -> None:
    """Each text keeps its distance to the start of its block; `skip`: the added block."""
    was, now = _windows(before), _windows(segments)
    for (i, (start, end)), (got_start, got_end) in zip(anchored, texts, strict=True):
        at = i if i < skip else i + 1
        grown = now[at][0] - was[i][0]
        assert got_start == pytest.approx(start + grown, abs=1.1e-3)
        assert got_end == pytest.approx(end + grown, abs=1.1e-3)


@pytest.mark.parametrize("position", [0, 2, 3])
@pytest.mark.parametrize(
    ("before", "after", "speed"),
    [(True, False, 1.0), (False, True, 1.0), (True, True, 1.0), (True, True, 3.0)],
)
@pytest.mark.parametrize("own_join", [False, True])
@pytest.mark.parametrize("came_out", [3.0, 5.0, 8.0])
def test_wherever_it_goes_the_texts_follow_their_scene_and_come_back(
    position: int, before: bool, after: bool, speed: float, own_join: bool, came_out: float
) -> None:
    segments = _line(before, after, speed)
    anchored = _anchored(segments)
    spans = [span for _, span in anchored]
    brief = _clip(segments, (), **_media(*spans))
    added = _added(brief, position, transition_in=FADE if own_join else None)
    _on_its_scene(added.media.segments, _texts(added), anchored, segments, position)
    arrived = cap.resolve(added, {0: _video(came_out)}, added=True).brief
    _on_its_scene(arrived.media.segments, _texts(arrived), anchored, segments, position)
    assert _effects(arrived) == _texts(arrived)
    for back in (_gone(added), _checked(added)):
        _moved_to(back, *spans)


# -- a transition before the place and a cut at it ----------------------------------------------
# the blocks' starts are sums with decimals: a text exactly there must not depend on the last bit


def test_a_part_added_at_the_end_after_transitions_leaves_the_last_text() -> None:
    segments = (_own(3.0), _faded(_own(4.6, key=OTHER)), _faded(_own(5.3)))
    added = _added(_clip(segments, (), **_media((7.6, 11.9))), 3)
    _moved_to(added, (7.6, 11.9))


def test_a_part_added_at_a_cut_after_a_transition_moves_the_scene_that_starts_there() -> None:
    fade = FADE.model_copy(update={"params": {"duration_s": 0.6}})
    second = _own(6.7, key=OTHER).model_copy(update={"transition_in": fade})
    brief = _clip(
        (_own(5.0), second, _own(3.3)), (), text_layers=_media((11.1, 11.464))["text_layers"]
    )
    assert _texts(_added(brief, 2)) == [(16.1, 16.464)]


def test_texts_exactly_on_the_scene_edges_stay_on_their_scene_in_random_clips() -> None:
    # every block is longer than its transitions: `block_transition_room_problems` refuses the
    # others at create and at add; a block that comes out shorter at assembly is not checked again
    rng = random.Random(54616)
    for _ in range(600):
        count = rng.randint(2, 3)
        faded = {i for i in range(1, count) if rng.random() < 0.4} or {1}
        segments = tuple(
            _faded(s) if i in faded else s
            for i, s in enumerate(_own(rng.randint(20, 80) / 10) for _ in range(count))
        )
        was = _windows(segments)
        spans = [(round(a, 3), round(b, 3)) for a, b in was]
        # each whole scene, one at a time: two of them overlap on a transition
        position = rng.randint(min(faded) + 1, count)
        seconds, came_out = rng.randint(3, 10), rng.randint(20, 90) / 10
        for i, span in enumerate(spans):
            added = _added(_clip(segments, (), **_media(span)), position, seconds)
            arrived = cap.resolve(added, {0: _video(came_out)}, added=True).brief
            for brief in (added, arrived):
                start, end = _windows(brief.media.segments)[i if i < position else i + 1]
                ((got_start, got_end),) = _texts(brief)
                assert got_start == pytest.approx(start, abs=1.1e-3), (segments, position, i)
                assert got_end == pytest.approx(end, abs=1.1e-3), (segments, position, i)
                assert _effects(brief) == _texts(brief)


# -- cuts only: an edge is a sum with decimals, a stored text is rounded to the millisecond -------


def test_a_part_added_at_the_end_does_not_stretch_the_text_that_ends_there() -> None:
    segments = (_own(4.6), _own(6.8, key=OTHER))  # 11.399999999999999 s
    added = _added(_clip(segments, (), **_media((5.5, 11.4))), 2)
    _moved_to(added, (5.5, 11.4))


def test_a_part_added_at_a_cut_moves_the_text_of_the_scene_that_starts_there() -> None:
    segments = (_own(7.9), _own(3.7, key=OTHER), _own(4.0))  # 11.600000000000001 s
    added = _added(_clip(segments, (), **_media((11.6, 15.6))), 2)
    _moved_to(added, (16.6, 20.6))


def _cuts(rng: random.Random, speeds: Sequence[float]) -> tuple[SourceSegment, ...]:
    return tuple(
        _own(rng.randint(30, 80) / 10, speed=rng.choice(speeds)) for _ in range(rng.randint(2, 3))
    )


def _scenes(segments: Sequence[SourceSegment]) -> list[Span]:
    """A text from edge to edge of each scene, as it is stored."""
    return [(round(a, 3), round(b, 3)) for a, b in _windows(segments)]


SPEEDS = pytest.mark.parametrize("speeds", [(1.0,), (1.0, 1.3, 1.5, 3.0)])


@SPEEDS
def test_each_whole_scene_text_stays_or_goes_with_its_scene_at_cuts(
    speeds: tuple[float, ...],
) -> None:
    rng = random.Random(3128)
    for _ in range(200):
        segments = _cuts(rng, speeds)
        spans = _scenes(segments)
        seconds = rng.randint(3, 10)
        for position in (0, 1, len(segments)):
            added = _added(_clip(segments, (), **_media(*spans)), position, seconds)
            expected = [
                (a, b) if i < position else (round(a + seconds, 3), round(b + seconds, 3))
                for i, (a, b) in enumerate(spans)
            ]
            got = _texts(added)
            assert got == [pytest.approx(s, abs=1.1e-3) for s in expected], (segments, position)
            assert _effects(added) == got
            # one after the other, as before: never over each other
            assert all(one[1] <= two[0] for one, two in zip(got, got[1:])), (segments, position)


@SPEEDS
def test_a_text_across_the_place_still_crosses_it(speeds: tuple[float, ...]) -> None:
    rng = random.Random(3129)
    for _ in range(200):
        segments = _cuts(rng, speeds)
        position, seconds = rng.randint(1, len(segments) - 1), rng.randint(3, 10)
        edge = _windows(segments)[position][0]
        start, end = round(edge - 0.5, 3), round(edge + 0.5, 3)
        added = _added(_clip(segments, (), **_media((start, end))), position, seconds)
        _moved_to(added, (start, round(end + seconds, 3)))


@SPEEDS
def test_a_millisecond_or_more_from_the_edge_the_tolerance_changes_nothing(
    speeds: tuple[float, ...],
) -> None:
    rng = random.Random(3130)
    for _ in range(300):
        segments = _cuts(rng, speeds)
        position, seconds = rng.randint(1, len(segments)), rng.randint(3, 10)
        edge = sum(s.output_seconds for s in segments[:position])
        near = [round(edge + d, 3) for d in (-0.5, -0.002, -0.001, 0.001, 0.002, 0.5)]
        far = [t for t in near if abs(t - edge) >= 0.001 - 1e-9]
        for a, b in ((far[0], t) for t in far[1:]):
            added = _added(_clip(segments, (), **_media((a, b))), position, seconds)
            _moved_to(
                added,
                (
                    round(a + seconds, 3) if a >= edge else a,
                    round(b + seconds, 3) if b > edge else b,
                ),
            )
        # one that starts near the edge: it goes or stays by the side it is on
        for a in far[1:-1]:
            b = round(a + 1.0, 3)
            added = _added(_clip(segments, (), **_media((a, b))), position, seconds)
            goes = seconds if a >= edge else 0
            _moved_to(added, (round(a + goes, 3), round(b + seconds, 3)))


@SPEEDS
def test_whole_scene_texts_at_cuts_follow_the_part_that_arrives_and_come_back(
    speeds: tuple[float, ...],
) -> None:
    rng = random.Random(3131)
    for _ in range(200):
        segments = _cuts(rng, speeds)
        spans = _scenes(segments)
        position, seconds = rng.randint(0, len(segments)), rng.randint(3, 10)
        added = _added(_clip(segments, (), **_media(*spans)), position, seconds)
        arrived = cap.resolve(added, {0: _video(rng.randint(20, 90) / 10)}, added=True).brief
        windows = _windows(arrived.media.segments)
        now = [w for i, w in enumerate(windows) if i != position]
        assert _texts(arrived) == [pytest.approx(w, abs=1.1e-3) for w in now], (segments, position)
        back = _texts(_gone(added))
        assert back == [pytest.approx(s, abs=1.1e-3) for s in spans], (segments, position)


# -- «Quitar» of a part that was not added ---------------------------------------------------------


def test_taking_out_a_part_that_was_not_added_still_starts_after_the_transition() -> None:
    brief = _clip((_own(5.0), _block(0, 5), _faded(_own(5.0))), (_entry(5),), **_media((9.5, 12.0)))
    _moved_to(cap.resolve(brief, {}).brief, (5.0, 7.0))  # the join is new: after it
    _moved_to(_gone(brief), (4.5, 7.0))  # the join the video had


# -- the whole path --------------------------------------------------------------------------------


def _faded_clip(world: World, spans: Sequence[Span]) -> UUID:
    """The made Clip (own 4, part 5, own 3, part 4) with «Fundido» into the last two."""
    made, _ = _made_clip(world)
    draft = world.repo.drafts[made.clip_id]
    current = _brief_of(world, made.clip_id)
    segments = current.media.segments
    update = {
        "segments": (*segments[:2], _faded(segments[2]), _faded(segments[3])),
        **_media(*spans),
    }
    world.repo.briefs[draft.brief_id] = current.model_copy(
        update={"media": current.media.model_copy(update=update)}
    )
    return made.clip_id


@pytest.mark.parametrize("ending", ["removed", "expired"])
def test_a_part_that_never_comes_leaves_the_texts_where_they_were(ending: str) -> None:
    # blocks: [0, 4], [4, 9], [8.5, 11.5], [11, 15]
    spans = ((4.0, 8.5), (8.5, 11.0), (11.0, 15.0))
    world = _world()
    clip_id = _faded_clip(world, spans)
    new = _add(world, clip_id, position=2)
    # the new part is 5 s and joins with a cut: [9, 14], then the third block [13.5, 16.5]
    _moved_to(_brief_of(world, clip_id), (4.0, 8.5), (13.5, 16.0), (16.0, 20.0))
    _fail(world, new)
    if ending == "removed":
        with pytest.raises(ca.ClipBlocksWait):
            world.content.run_generation(tenant_id=TENANT_ID, draft_id=clip_id)
        assert _actions(world).remove_part(
            tenant_id=TENANT_ID, user_id=uuid4(), clip_id=clip_id, part_id=new
        )
    else:
        world.clock[0] += cap.CLIP_AI_PART_OWNER_WAIT + timedelta(minutes=1)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=clip_id)
    assert world.repo.drafts[clip_id].status == GENERATED
    _moved_to(_brief_of(world, clip_id), *spans)


# -- random clips ----------------------------------------------------------------------------------


def _random_clip(rng: random.Random, *, joins: bool) -> ContentBrief:
    segments = []
    for i in range(rng.randint(1, 6)):
        segment = _own(
            rng.choice([3.0, 4.0, 5.0, 6.5]),
            key=OTHER if i % 2 else _own().key,
            speed=rng.choice([1.0, 1.5, 2.0, 3.0]) if rng.random() < 0.3 else 1.0,
        )
        segments.append(_faded(segment) if joins and i and rng.random() < 0.6 else segment)
    total = _windows(segments)[-1][1]
    edges = [round(x, 3) for w in _windows(segments) for x in w]

    def at() -> float:
        t = rng.choice(edges) if rng.random() < 0.5 else rng.uniform(0, total)
        return min(round(t, 3), int(total * 1000) / 1000)

    spans: list[Span] = []
    for _ in range(3):
        start, end = sorted((at(), at()))
        if end - start >= 0.1 and start < total - 0.1:
            spans.append((start, end))
    return _clip(tuple(segments), (), **_media(*spans))


def test_without_transitions_a_random_clip_moves_as_end_to_end() -> None:
    rng = random.Random(25461614)
    for _ in range(300):
        brief = _random_clip(rng, joins=False)
        position, seconds = rng.randint(0, len(brief.media.segments)), rng.randint(3, 10)
        at = sum(s.output_seconds for s in brief.media.segments[:position])
        expected = [
            (
                round(a + float(seconds) if a >= at - ca._JOIN_EDGE_S else a, 3),
                None
                if b is None
                else round(b + float(seconds) if b > at + ca._JOIN_EDGE_S else b, 3),
            )
            for a, b in _texts(brief)
        ]
        assert _texts(_added(brief, position, seconds)) == expected


def test_adding_a_part_that_never_comes_changes_nothing_in_random_clips() -> None:
    rng = random.Random(1614)
    for _ in range(300):
        brief = _random_clip(rng, joins=True)
        position = rng.randint(0, len(brief.media.segments))
        join = FADE if rng.random() < 0.5 else None
        added = _added(brief, position, rng.randint(3, 10), transition_in=join)
        back = _gone(added)
        assert _texts(back) == _texts(brief)
        assert _effects(back) == _effects(brief)


def test_the_added_mark_matters_only_for_a_block_taken_out() -> None:
    rng = random.Random(461614)
    for _ in range(300):
        brief = _random_clip(rng, joins=True)
        added = _added(brief, rng.randint(0, len(brief.media.segments)))
        videos = {0: _video(rng.choice([3.0, 5.0, 8.0]))}
        marked = cap.resolve(added, videos, added=True).brief
        assert marked == cap.resolve(added, videos).brief
