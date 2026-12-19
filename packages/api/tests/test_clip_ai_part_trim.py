"""m-25205615 (D9, PR 2): «Recortar parte» — the handles of an AI part in a made Clip slide and
shorten the stretch it plays, free, assembling the Clip again with its parts reused.

Offline only: the database is a set of dicts, no provider is called."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from qualify_creative.schemas import VideoTextLayer

from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative.fsm import APPROVED, GENERATED, REJECTED
from qualify_api.creative.part_join import part_span

from .test_clip_ai_part_actions import _actions, _Snapshot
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


def _made_for_trim(
    world: World, made_secs: tuple[float, float] = (6.0, 8.0)
) -> tuple[cap.ClipWithAiParts, list[str]]:
    """A made Clip whose parts really came out `made_secs` long (`made_seconds`)."""
    made = _create(world)
    keys = [
        _made(world, pid, secs, made_seconds=secs)
        for pid, secs in zip(made.part_ids, made_secs, strict=True)
    ]
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    assert world.repo.drafts[made.clip_id].status == GENERATED
    return made, keys


def _stretch(world: World, clip_id: UUID, key: str) -> tuple[float, float]:
    (seg,) = [s for s in _brief_of(world, clip_id).media.segments if s.key == key]
    return seg.start_s, seg.end_s


def _trim(world: World, made: cap.ClipWithAiParts, at: int, start: float, end: float) -> UUID:
    return _actions(world).trim_part(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=made.clip_id,
        part_id=made.part_ids[at],
        start_s=start,
        end_s=end,
    )


def _refused(
    world: World, made: cap.ClipWithAiParts, start: float, end: float, at: int = 0
) -> cap.ClipAiPartsRefused:
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _trim(world, made, at, start, end)
    assert snap.same(world)  # nothing written, nothing dispatched
    return refused.value


# -- the rules, pure ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "end", "code"),
    [
        (0.0, 4.0, None),
        (1.5, 5.5, None),
        (0.0, 8.0, None),
        (0.25, 4.0, "trim_step"),
        (0.0, 4.3, "trim_step"),
        (-0.5, 4.0, "trim_out_of_range"),
        (0.0, 8.5, "trim_out_of_range"),
        (5.0, 4.0, "trim_out_of_range"),
        (2.0, 2.5, "trim_too_short"),
        (2.0, 2.0, "trim_too_short"),
        (0.0, float("inf"), "trim_step"),
        (float("-inf"), 4.0, "trim_step"),
        (0.0, float("nan"), "trim_step"),
    ],
)
def test_the_trim_rules(start: float, end: float, code: str | None) -> None:
    problem = act.trim_problem(start, end, 8.0)
    assert (None if problem is None else problem[0]) == code
    if problem is not None:
        assert problem[1]  # always in the owner's words


# -- the action --------------------------------------------------------------------------------


def test_sliding_keeps_the_length_and_assembles_the_clip_again_for_free() -> None:
    world = _world()
    made, keys = _made_for_trim(world)
    before = _stretch(world, made.clip_id, keys[0])
    length = before[1] - before[0]
    parts = {pid for pid in made.part_ids}
    rows = {k for k in world.ledger.rows if k[0] in parts}  # type: ignore[union-attr]
    revisions = {pid: world.repo.drafts[pid].revision for pid in parts}
    clip_revision = world.repo.drafts[made.clip_id].revision

    brief_id = _trim(world, made, 0, 1.0, 1.0 + length)

    assert brief_id == world.repo.drafts[made.clip_id].brief_id
    assert _stretch(world, made.clip_id, keys[0]) == (1.0, 1.0 + length)
    assert world.store.trims == [(world.store.videos[made.part_ids[0]].asset_id, 1.0, 1.0 + length)]
    assert world.repo.drafts[made.clip_id].revision == clip_revision + 1
    assert (made.clip_id) in [d for _, d in world.dispatcher.calls]
    # free: no vista previa asked for a part, no part made again
    assert {k for k in world.ledger.rows if k[0] in parts} == rows  # type: ignore[union-attr]
    assert {pid: world.repo.drafts[pid].revision for pid in parts} == revisions
    # the file's interval is what `part_span` reads
    assert part_span(world.store.videos[made.part_ids[0]].params)[0] == 1.0
    # assembled again, the part reused: it comes back `generated`
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    assert world.repo.drafts[made.clip_id].status == GENERATED


def test_shortening_moves_the_texts_after_it_to_the_new_length() -> None:
    world = _world()
    plain = _clip()
    layer = VideoTextLayer(text="Hola", start_s=12.0, end_s=14.0)
    made = _create(
        world,
        plain.model_copy(
            update={"media": plain.media.model_copy(update={"text_layers": (layer,)})}
        ),
    )
    keys = [_made(world, pid, 6.0, made_seconds=6.0) for pid in made.part_ids]
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    brief = _brief_of(world, made.clip_id)
    seg = next(s for s in brief.media.segments if s.key == keys[0])
    texts = brief.media.text_layers
    _trim(world, made, 0, 0.0, 2.0)
    fresh = _brief_of(world, made.clip_id)
    assert _stretch(world, made.clip_id, keys[0]) == (0.0, 2.0)
    shorter = (seg.end_s - seg.start_s) - 2.0
    assert shorter > 0
    assert fresh.media.text_layers[0].start_s == pytest.approx(texts[0].start_s - shorter)
    assert fresh.media.ai_parts == ()


def test_the_handles_may_not_leave_what_was_made_nor_break_the_steps() -> None:
    world = _world()
    made, _ = _made_for_trim(world, (6.0, 8.0))
    assert _refused(world, made, 0.0, 6.5).code == "trim_out_of_range"
    assert _refused(world, made, 0.0, 6.25).code == "trim_step"
    assert _refused(world, made, 3.0, 3.5).code == "trim_too_short"
    assert _refused(world, made, 0.0, 6.5).owner_message


def test_a_part_whose_length_was_never_measured_cannot_be_trimmed() -> None:
    world = _world()
    made = _create(world)
    for pid in made.part_ids:
        _made(world, pid, 5.0, generation_seconds=None)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    assert _refused(world, made, 0.0, 2.0).code == "trim_unknown_length"


def test_a_cut_that_takes_the_video_past_60_seconds_is_refused() -> None:
    world = _world()
    brief = _clip((_own(55.0), _block(0, 4)), (_entry(4),))
    made = _create(world, brief)
    key = _made(world, made.part_ids[0], 8.0, made_seconds=8.0)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    assert _stretch(world, made.clip_id, key) == (0.0, 4.0)
    assert _refused(world, made, 0.0, 8.0).code == "trim_too_long"
    _trim(world, made, 0, 0.0, 5.0)  # 60 s exactly is allowed
    assert _stretch(world, made.clip_id, key) == (0.0, 5.0)


@pytest.mark.parametrize("status", [GENERATED, REJECTED])
def test_a_generated_or_rejected_clip_is_trimmed_and_assembled_again(status: str) -> None:
    world = _world()
    made, keys = _made_for_trim(world)
    world.repo.drafts[made.clip_id] = replace(world.repo.drafts[made.clip_id], status=status)
    _trim(world, made, 0, 0.0, 2.0)
    assert _stretch(world, made.clip_id, keys[0]) == (0.0, 2.0)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    assert world.repo.drafts[made.clip_id].status == GENERATED


def test_an_approved_clip_is_busy() -> None:
    world = _world()
    made, _ = _made_for_trim(world)
    world.repo.drafts[made.clip_id] = replace(world.repo.drafts[made.clip_id], status=APPROVED)
    refused = _refused(world, made, 0.0, 2.0)
    assert refused.code == "clip_busy"
    assert refused.owner_message == act.TRIM_APPROVED_TEXT


def test_a_clip_being_assembled_is_busy() -> None:
    world = _world()
    made, _ = _made_for_trim(world)
    _trim(world, made, 0, 0.0, 2.0)  # now `drafting`, being assembled
    refused = _refused(world, made, 0.0, 3.0)
    assert refused.code == "clip_busy"
    assert refused.owner_message == act.CLIP_BUSY_TEXT


def test_a_part_being_made_or_removed_cannot_be_trimmed() -> None:
    world = _world()
    made, _ = _made_for_trim(world)
    world.repo.drafts[made.part_ids[0]] = replace(
        world.repo.drafts[made.part_ids[0]], status="drafting"
    )
    assert _refused(world, made, 0.0, 2.0).code == "part_not_ready"
    world.repo.drafts[made.part_ids[0]] = replace(
        world.repo.drafts[made.part_ids[0]], status=GENERATED
    )
    world.repo.removed.add(made.part_ids[0])
    assert _refused(world, made, 0.0, 2.0).code == "part_not_in_video"


def test_if_the_clip_moved_meanwhile_nothing_is_written(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    made, _ = _made_for_trim(world)
    actions = _actions(world)
    real: Any = actions._write_and_dispatch

    def moved(tenant_id: UUID, write: Any) -> list[UUID]:
        # another tab asked for a part again between the read and the write
        clip = world.repo.drafts[made.clip_id]
        world.repo.drafts[made.clip_id] = replace(clip, revision=clip.revision + 1)
        return real(tenant_id, write)

    monkeypatch.setattr(actions, "_write_and_dispatch", moved)
    snap_trims = list(world.store.trims)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        actions.trim_part(
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            clip_id=made.clip_id,
            part_id=made.part_ids[0],
            start_s=0.0,
            end_s=2.0,
        )
    assert refused.value.code == "clip_moved"
    assert world.store.trims == snap_trims


def test_the_same_trim_twice_changes_and_assembles_nothing_more() -> None:
    world = _world()
    made, keys = _made_for_trim(world)
    first = _trim(world, made, 0, 0.0, 2.0)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    snap = _Snapshot(world)
    trims = list(world.store.trims)
    assert _trim(world, made, 0, 0.0, 2.0) == first == world.repo.drafts[made.clip_id].brief_id
    assert snap.same(world) and world.store.trims == trims


def test_a_mixed_clip_keeps_the_places_of_the_blocks_around_the_part() -> None:
    world = _world()
    made, keys = _made_for_trim(world)
    brief = _brief_of(world, made.clip_id)
    others = [(s.key, s.start_s, s.end_s) for s in brief.media.segments if s.key not in keys]
    _trim(world, made, 0, 0.0, 2.0)
    fresh = _brief_of(world, made.clip_id)
    assert [
        (s.key, s.start_s, s.end_s) for s in fresh.media.segments if s.key not in keys
    ] == others
    assert [s.key for s in fresh.media.segments] == [s.key for s in brief.media.segments]


def _extend_params(**over: Any) -> dict[str, Any]:
    return {"mode": "extend", "extend": {"output": "whole", "input_seconds": 4.0}, **over}


def test_an_extend_part_without_a_measured_length_cannot_be_trimmed() -> None:
    """The file holds the previous part first: `generation_seconds - shift` is a guess."""
    world = _world()
    made = _create(world)
    for pid in made.part_ids:
        _made(world, pid, 9.0, **_extend_params())
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    refused = _refused(world, made, 0.0, 2.0)
    assert refused.code == "trim_unknown_length"
    assert refused.owner_message == act.TRIM_UNKNOWN_LENGTH_TEXT


def test_an_extend_part_with_a_measured_length_is_bounded_after_the_previous_part() -> None:
    world = _world()
    made = _create(world)
    keys = [_made(world, pid, 9.0, made_seconds=9.0, **_extend_params()) for pid in made.part_ids]
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    assert _refused(world, made, 0.0, 5.5).code == "trim_out_of_range"  # 9 - 4 = 5 s usable
    _trim(world, made, 0, 1.0, 4.0)
    assert _stretch(world, made.clip_id, keys[0]) == (5.0, 8.0)  # shifted past the input


def test_a_measured_length_longer_than_asked_keeps_what_was_asked_not_the_whole_file() -> None:
    """Intentional (m-25205615): 5.2 s measured for 5 s asked plays `(0, 5.0)`."""
    part = {"seconds": 5, "generation_seconds": 5, "made_seconds": 5.2, "mode": "reference"}
    assert part_span({"part": part}) == (0.0, 5.0)
    assert part_span({"part": {**part, "made_seconds": 5.0}}) == (0.0, None)
