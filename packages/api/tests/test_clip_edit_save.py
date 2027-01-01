"""m-25389196: `ClipAiPartActions.rearrange` as «Editar video» saves with it.

Saving over the version the owner read, a Clip with no AI part, the files the new recipe
plays, the cut of an AI part against what was made (and that it survives a redo, an added
part and the 1080p), and avatars moved, trimmed or removed. A refusal writes nothing and
spends nothing of today's cap.

Offline only: no vendor, no R2 — the database and the file store are doubles."""

from __future__ import annotations

import math
import random
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import ClipLogo, ContentBrief, EffectUse, SourceSegment
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.memory import MemoryObjectStore

from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.clip_final import ChildFinal, final_brief
from qualify_api.creative.fsm import DRAFTING, GENERATED
from qualify_api.creative.media import LocalMediaStore, R2ReadingMediaStore
from qualify_api.creative.video_pipeline import local
from qualify_api.creative.video_pipeline.ai_parts import CLIP_AI_PARTS_SWITCH
from qualify_api.creative.video_pipeline.recipe import CLIP_BLOCK_TRANSITIONS_SWITCH

from .test_clip_ai_part_actions import _actions, _made_again, _made_clip, _Snapshot
from .test_clip_ai_parts import (
    OTHER,
    World,
    _brief_of,
    _clip,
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
from .test_clip_mixed_actions import _actions as _mixed_actions
from .test_clip_mixed_actions import _done
from .test_clip_mixed_wait import Mixed, _avatar_switches
from .test_content_service import BRAND_ID, TENANT_ID, USER_ID

__all__ = [  # fixtures used by name, or autouse
    "_avatar_switches",
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]


class _Files:
    """The media producer as `rearrange` asks it: `file_gone`."""

    def __init__(self, gone: tuple[str, ...] = (), *, down: bool = False) -> None:
        self.gone, self.down = set(gone), down

    def file_gone(self, tenant_id: UUID, key: str) -> bool:
        if self.down:
            raise TimeoutError("R2 does not answer (test)")
        return key in self.gone


def _segments(world: World, clip: UUID) -> list[SourceSegment]:
    return list(_brief_of(world, clip).media.segments)


def _save(world: World, clip: UUID, segments: Any, **more: Any) -> UUID:
    return _actions(world).rearrange(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=clip, segments=tuple(segments), **more
    )


def _cut(segments: list[SourceSegment], at: int, **ends: float) -> list[SourceSegment]:
    changed = list(segments)
    changed[at] = changed[at].model_copy(update=ends)
    return changed


def _replace_clip_media(world: World, clip: UUID, **media: Any) -> None:
    brief = _brief_of(world, clip)
    world.repo.replace_brief(
        tenant_id=TENANT_ID,
        draft_id=clip,
        user_id=USER_ID,
        brief=brief.model_copy(update={"media": brief.media.model_copy(update=media)}),
    )


def _unmeasured(world: World, part: UUID) -> None:
    video = world.store.videos[part]
    meta = {k: v for k, v in video.params["part"].items() if k != "generation_seconds"}
    world.store.videos[part] = replace(video, params={**video.params, "part": meta})


# ---------------------------------------------------------------------------
# refusals: nothing written, nothing of today's cap spent


@pytest.mark.parametrize(
    ("ends", "code"),
    [
        ({"end_s": 9.0}, "trim_out_of_range"),
        ({"end_s": 2.3}, "trim_step"),
        ({"end_s": 0.5}, "trim_too_short"),
    ],
)
def test_a_cut_of_a_part_outside_the_rules_is_refused(ends: dict[str, float], code: str) -> None:
    world = _world()
    made, _ = _made_clip(world)
    segments = _cut(_segments(world, made.clip_id), 1, **ends)
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, segments)
    assert refused.value.code == code
    assert snap.same(world)


def test_a_cut_of_a_part_that_was_never_measured_is_refused() -> None:
    world = _world()
    made, _ = _made_clip(world)
    _unmeasured(world, made.part_ids[0])
    segments = _cut(_segments(world, made.clip_id), 1, end_s=3.0)
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, segments)
    assert refused.value.code == "trim_unknown_length"
    assert snap.same(world)


def test_a_part_split_into_two_stretches_is_not_cut() -> None:
    world = _world()
    made, _ = _made_clip(world)
    segments = _segments(world, made.clip_id)
    segments.append(segments[1].model_copy(update={"end_s": 2.0, "transition_in": None}))
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, segments)
    assert refused.value.code == "trim_part_split"
    assert snap.same(world)


@pytest.mark.parametrize(
    ("media", "code"),
    [
        ({"character_scenes": ("a scene",)}, "character_scenes"),
        ({"clip_reference_mode": "motion"}, "not_local"),
    ],
)
def test_a_clip_that_cannot_be_edited_is_refused(media: dict[str, Any], code: str) -> None:
    world = _world()
    made, _ = _made_clip(world)
    segments = _segments(world, made.clip_id)
    _replace_clip_media(world, made.clip_id, **media)
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, segments)
    assert (refused.value.code, refused.value.owner_message) == (code, act.CANNOT_EDIT_TEXT)
    assert snap.same(world)


def test_saving_with_no_block_left_writes_nothing() -> None:
    world = _world()
    made, _ = _made_clip(world)
    snap = _Snapshot(world)
    with pytest.raises(ValueError):
        _save(world, made.clip_id, ())
    assert snap.same(world)


@pytest.mark.parametrize(
    ("gone", "blocks", "words"),
    [
        ((2,), (2,), act.FILE_MISSING_TEXT.format(name="Video 3")),
        ((0, 1, 2, 3), (0, 1, 2, 3), act.ALL_FILES_MISSING_TEXT),
    ],
)
def test_a_missing_file_is_named_and_nothing_is_written(
    gone: tuple[int, ...], blocks: tuple[int, ...], words: str
) -> None:
    world = _world()
    made, _ = _made_clip(world)
    segments = _segments(world, made.clip_id)
    world.content._media = _Files(tuple(segments[at].key for at in gone))  # noqa: SLF001
    snap = _Snapshot(world)
    with pytest.raises(act.ClipFilesMissing) as refused:
        _save(world, made.clip_id, segments)
    assert (refused.value.code, refused.value.blocks) == ("files_missing", blocks)
    assert refused.value.owner_message == words
    assert snap.same(world)


def test_a_file_store_that_does_not_answer_is_a_temporary_error() -> None:
    world = _world()
    made, _ = _made_clip(world)
    world.content._media = _Files(down=True)  # noqa: SLF001
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, _segments(world, made.clip_id))
    assert refused.value.code == "files_unchecked"
    assert refused.value.owner_message == act.SAVE_FAILED_TEXT
    assert snap.same(world)


def test_a_file_store_too_slow_is_a_temporary_error(monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()

    class Slow(_Files):
        def file_gone(self, tenant_id: UUID, key: str) -> bool:
            release.wait(5)
            return False

    monkeypatch.setattr(act, "FILES_CHECK_SECONDS", 0.05)
    world = _world()
    made, _ = _made_clip(world)
    world.content._media = Slow()  # noqa: SLF001
    snap = _Snapshot(world)
    try:
        with pytest.raises(cap.ClipAiPartsRefused) as refused:
            _save(world, made.clip_id, _segments(world, made.clip_id))
    finally:
        release.set()
    assert refused.value.code == "files_unchecked"
    assert snap.same(world)


def test_a_removed_parts_file_is_not_brought_back() -> None:
    world = _world()
    made, keys = _made_clip(world)
    segments = _segments(world, made.clip_id)
    (gone,) = [s for s in segments if s.key == keys[0]]
    _replace_clip_media(world, made.clip_id, segments=tuple(s for s in segments if s != gone))
    world.repo.removed.add(made.part_ids[0])
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, segments)
    assert refused.value.code == "stretch_not_of_clip"
    assert snap.same(world)


def test_the_store_tells_a_gone_file_from_one_it_cannot_ask_for(tmp_path: Path) -> None:
    class Down(MemoryObjectStore):
        def size(self, key: str) -> int:
            raise TimeoutError("R2 does not answer (test)")

    def store(backend: MemoryObjectStore) -> R2ReadingMediaStore:
        return R2ReadingMediaStore(
            LocalMediaStore(tmp_path),
            ObjectGate(backend),
            lambda tenant, key: None,
            refuse_purged=lambda tenant, key: None,
        )

    remote = f"t/{TENANT_ID}/generated/{uuid4()}/r1/video.mp4"
    local = f"uploads/{TENANT_ID}/a.mp4"
    there = MemoryObjectStore()
    there.objects[remote] = b"mp4"
    LocalMediaStore(tmp_path).write(local, b"mp4")
    assert store(there).file_gone(TENANT_ID, remote) is False
    assert store(there).file_gone(TENANT_ID, local) is False
    assert store(MemoryObjectStore()).file_gone(TENANT_ID, remote) is True
    assert store(there).file_gone(TENANT_ID, f"uploads/{TENANT_ID}/other.mp4") is True
    with pytest.raises(TimeoutError):
        store(Down()).file_gone(TENANT_ID, remote)
    with pytest.raises(ValueError):
        store(there).file_gone(uuid4(), remote)


# ---------------------------------------------------------------------------
# the version the owner edited


def test_a_second_tap_and_a_late_retry_make_no_other_version() -> None:
    world = _world()
    made, _ = _made_clip(world)
    segments = _cut(_segments(world, made.clip_id), 1, end_s=3.0)
    _save(world, made.clip_id, segments, expected_revision=1)
    assert world.repo.drafts[made.clip_id].revision == 2
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, segments, expected_revision=1)
    assert refused.value.code == "clip_busy"
    assert snap.same(world)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, segments, expected_revision=1)
    assert (refused.value.code, refused.value.owner_message) == ("clip_moved", act.SAVE_MOVED_TEXT)
    assert snap.same(world)


def test_a_version_made_between_the_read_and_the_write_is_not_overwritten(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    made, _ = _made_clip(world)
    actions = _actions(world)
    after: list[_Snapshot] = []

    def another_tab(*_: Any, **__: Any) -> None:
        world.repo.bump_revision(tenant_id=TENANT_ID, draft_id=made.clip_id)
        after.append(_Snapshot(world))

    monkeypatch.setattr(actions, "_refuse_missing_files", another_tab)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        actions.rearrange(
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            clip_id=made.clip_id,
            segments=_brief_of(world, made.clip_id).media.segments,
            expected_revision=1,
        )
    assert (refused.value.code, refused.value.owner_message) == ("clip_moved", act.SAVE_MOVED_TEXT)
    assert after[0].same(world)


# ---------------------------------------------------------------------------
# a Clip with no AI part, and one whose parts were removed


def test_a_clip_of_own_media_is_saved_without_any_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CLIP_AI_PARTS_SWITCH, "off")
    world = _world()
    clip = world.content.create_draft(
        tenant_id=TENANT_ID,
        brand_id=BRAND_ID,
        brief=_clip((_own(4.0), _own(3.0, OTHER)), ()),
        user_id=USER_ID,
    )
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=clip)
    calls = len(world.dispatcher.calls)
    segments = list(reversed(_segments(world, clip)))
    _save(world, clip, segments, expected_revision=1)
    assert world.repo.drafts[clip].status == DRAFTING
    assert world.dispatcher.calls[calls:] == [(TENANT_ID, clip)]
    assert world.ledger is not None
    assert world.ledger.rows[(clip, 2)].price.request_kind == "local_video"
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=clip)
    assert world.repo.drafts[clip].status == GENERATED


def test_removed_parts_still_need_the_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    made, _ = _made_clip(world)
    world.repo.removed.update(made.part_ids)
    monkeypatch.setenv(CLIP_AI_PARTS_SWITCH, "off")
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, _segments(world, made.clip_id))
    assert refused.value.code == "switched_off"
    assert snap.same(world)


# ---------------------------------------------------------------------------
# the cut of an AI part made by `rearrange` is kept


def _redo_first(world: World, made: cap.ClipWithAiParts) -> str:
    _actions(world).redo_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=made.clip_id, part_id=made.part_ids[0]
    )
    return _made_again(world, made.part_ids[0], 5.0)


def _add_another(world: World, made: cap.ClipWithAiParts) -> str:
    part = _actions(world).add_part(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=made.clip_id,
        entry=_entry(4),
        position=0,
    )
    _made(world, part, 4.0)
    return world.store.videos[made.part_ids[0]].object_key


@pytest.mark.parametrize("change", [_redo_first, _add_another], ids=["redo", "add"])
def test_a_cut_saved_by_rearrange_survives_a_later_change(
    change: Callable[[World, cap.ClipWithAiParts], str],
) -> None:
    world = _world()
    made, keys = _made_clip(world)
    segments = _cut(_segments(world, made.clip_id), 1, start_s=1.0, end_s=3.5)
    _save(world, made.clip_id, segments)
    assert world.store.trims == []  # the cut lives in the recipe
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    key = change(world, made)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    assert world.repo.drafts[made.clip_id].status == GENERATED
    (played,) = [s for s in _segments(world, made.clip_id) if s.key == key]
    assert (played.start_s, played.end_s) == (1.0, 3.5)


def test_a_cut_saved_by_rearrange_is_the_one_of_the_1080p() -> None:
    world = _world()
    made, keys = _made_clip(world)
    _save(world, made.clip_id, _cut(_segments(world, made.clip_id), 1, start_s=1.0, end_s=3.5))
    video = world.store.videos[made.part_ids[0]]
    final = ChildFinal(
        kind="ai_part",
        draft_id=made.part_ids[0],
        slot=1,
        revision=1,
        asset_id=video.asset_id,
        preview_key=keys[0],
        final_key=f"t/{TENANT_ID}/generated/{made.part_ids[0]}/r1/final.mp4",
        seconds=5.0,
        params=video.params,
    )
    brief = final_brief(_brief_of(world, made.clip_id), {keys[0]: final})
    (played,) = [s for s in brief.media.segments if s.key == final.final_key]
    assert (played.start_s, played.end_s) == (1.0, 3.5)


# ---------------------------------------------------------------------------
# avatars


def _moved(segments: list[SourceSegment]) -> list[SourceSegment]:
    avatar, *rest = segments
    return [s.model_copy(update={"transition_in": None}) for s in (*rest, avatar)]


def _removed(segments: list[SourceSegment]) -> list[SourceSegment]:
    return [s.model_copy(update={"transition_in": None}) for s in segments[1:]]


@pytest.mark.parametrize("change", [_moved, _removed])
def test_an_avatar_moved_or_removed_is_not_made_again(
    change: Callable[[list[SourceSegment]], list[SourceSegment]],
) -> None:
    m = Mixed()
    _done(m)
    block = m.blocks[0]
    segments = change(list(m.brief().media.segments))
    calls = len(m.world.dispatcher.calls)
    _mixed_actions(m).rearrange(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, segments=tuple(segments)
    )
    assert m.world.dispatcher.calls[calls:] == [(TENANT_ID, m.made.clip_id)]
    assert m.repo.drafts[block].revision == 1
    charges = ca.clip_block_charges(
        tenant_id=TENANT_ID,
        clip_id=m.made.clip_id,
        brief=m.brief(),
        sources=lambda keys: m.avatars.generated_sources(tenant_id=TENANT_ID, keys=keys),
    )
    played = [s for s in segments if str(block) in s.key]
    assert [(c.draft_id, c.seconds) for c in charges] == [
        (block, math.ceil(s.output_seconds - 1e-9)) for s in played
    ]


def _split(segments: list[SourceSegment]) -> list[SourceSegment]:
    avatar, *rest = segments
    first = avatar.model_copy(update={"end_s": 2.0})
    second = avatar.model_copy(update={"start_s": 2.0, "transition_in": None})
    return [first, second, *rest]


def _twice(segments: list[SourceSegment]) -> list[SourceSegment]:
    return [segments[0], segments[0].model_copy(update={"transition_in": None}), *segments[1:]]


@pytest.mark.parametrize(
    "change",
    [
        lambda segments: _cut(segments, 0, end_s=1.0),
        lambda segments: _cut(segments, 0, start_s=1.0),
        lambda segments: _cut(segments, 0, end_s=segments[0].end_s + 1.0),
        _split,
        _twice,
    ],
    ids=["shorter", "later start", "longer", "split", "twice"],
)
def test_a_cut_or_repeated_avatar_is_refused(
    change: Callable[[list[SourceSegment]], list[SourceSegment]],
) -> None:
    m = Mixed()
    _done(m)
    brief, calls = m.brief(), len(m.world.dispatcher.calls)
    with pytest.raises(ClipAiPartsRefused) as refused:
        _mixed_actions(m).rearrange(
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            clip_id=m.made.clip_id,
            segments=tuple(change(list(brief.media.segments))),
        )
    assert refused.value.code == "avatar_trim"
    assert m.brief() == brief and len(m.world.dispatcher.calls) == calls


def test_a_clip_with_its_avatar_already_cut_can_move_other_things() -> None:
    m = Mixed()
    _done(m)
    cut = tuple(_cut(list(m.brief().media.segments), 0, end_s=2.0))
    _replace_clip_media(m.world, m.made.clip_id, segments=cut)
    _mixed_actions(m).rearrange(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=m.made.clip_id,
        segments=tuple(_moved(list(cut))),
    )
    assert m.brief().media.segments[-1].end_s == 2.0


def test_a_sped_up_avatar_is_refused() -> None:
    m = Mixed()
    _done(m)
    segments = _cut(list(m.brief().media.segments), 0, speed=1.5)
    snap = _Snapshot(m.world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _mixed_actions(m).rearrange(
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            clip_id=m.made.clip_id,
            segments=tuple(segments),
        )
    assert (refused.value.code, refused.value.owner_message) == (
        "avatar_block_speed",
        ca.SPEED_TEXT,
    )
    assert snap.same(m.world)


def test_without_joins_the_windows_are_the_same_as_before() -> None:
    segments = (
        _own(4.0),
        _own(3.3, OTHER, speed=1.5),
        SourceSegment(key=OTHER, start_s=0.7, end_s=2.8),
        _own(0.1),
        _own(7.77, speed=1.25),
    )
    lengths = [s.output_seconds for s in segments]
    for blocks in ((), (0,), (1, 3), (4, 2, 2), (0, 1, 2, 3, 4), (9,)):
        assert ca.joined_block_windows(segments, blocks) == ca.block_windows(lengths, blocks)


def test_joins_never_refuse_what_the_lengths_alone_accepted() -> None:
    rng = random.Random(25389196)
    relaxed = 0
    for _ in range(3000):
        segments = tuple(
            _own(round(rng.uniform(1.5, 8.0), 2), speed=rng.choice((1.0, 1.5))).model_copy(
                update={
                    "transition_in": EffectUse(
                        effect_id="fundido",
                        version=2,
                        params={"duration_s": rng.choice((0.3, 0.5, 0.8))},
                    )
                    if at and rng.random() < 0.6
                    else None
                }
            )
            for at in range(rng.randint(1, 6))
        )
        blocks = rng.sample(range(len(segments)), rng.randint(0, len(segments)))
        start = round(rng.uniform(0, 30), 2)
        smoke = EffectUse(
            effect_id="humo_capa",
            version=1,
            start_s=start,
            end_s=round(start + rng.uniform(0.1, 3), 2),
        )
        lengths = [s.output_seconds for s in segments]
        old = ca.avatar_effect_problems((smoke,), ca.block_windows(lengths, blocks))
        new = ca.joined_avatar_effect_problems((smoke,), segments, blocks)
        assert set(new) <= set(old)
        relaxed += new != old
    assert relaxed


_FADE = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.8})


def _around_the_avatar(m: Mixed, join: bool) -> tuple[tuple[SourceSegment, ...], float, float]:
    """The first part, then the avatar (a 0.8 s fade into it with `join`), then the rest:
    the recipe, and where the avatar starts and ends on the video that comes out."""
    avatar, first, *rest = m.brief().media.segments
    segments = (
        first.model_copy(update={"transition_in": None}),
        avatar.model_copy(update={"transition_in": _FADE if join else None}),
        *rest,
    )
    start = first.output_seconds - (0.8 if join else 0.0)
    return segments, start, start + avatar.output_seconds


def _assembly_refuses(m: Mixed, brief: ContentBrief, monkeypatch: pytest.MonkeyPatch) -> bool:
    """What the assembly decides of `brief` about effects over the avatar (no render)."""

    reached: list[bool] = []

    def rendered(*_: Any, **__: Any) -> None:
        reached.append(True)
        raise local.LocalVideoFailed("invalid_parameters", "stop: no render in this test")

    with monkeypatch.context() as patched:
        patched.setattr(local, "render_local_part", rendered)
        outcome = local.produce_local(
            tenant_id=TENANT_ID,
            draft_id=m.made.clip_id,
            brief=brief,
            store=None,
            save=None,
            generated_sources=m.avatars.generated_sources(
                tenant_id=TENANT_ID, keys=[s.key for s in brief.media.segments]
            ),
        )
    # refused over the avatar before the render, or on its way to it: never anything else
    assert bool(reached) is (outcome.detail != ca.AVATAR_EFFECT_TEXT)
    return not reached


@pytest.mark.parametrize(
    ("join", "span", "refused"),
    [
        (False, lambda start, end: (start + 0.2, start + 0.8), True),
        (False, lambda start, end: (start - 0.8, start - 0.2), False),
        (False, lambda start, end: (end + 0.1, end + 0.9), False),
        (True, lambda start, end: (start + 1.2, start + 1.8), True),
        # over the fade only: by the lengths alone it is before the avatar, so it is kept
        (True, lambda start, end: (start + 0.1, start + 0.7), False),
        # just past the avatar, inside where its blocks' lengths alone would put it
        (True, lambda start, end: (end + 0.1, end + 0.9), False),
        (True, lambda start, end: (start - 0.8, start - 0.2), False),
    ],
    ids=["cut-on", "cut-before", "cut-after", "on", "on-the-fade", "past", "before"],
)
def test_saving_and_assembling_decide_the_same_about_an_effect(
    monkeypatch: pytest.MonkeyPatch,
    join: bool,
    span: Callable[[float, float], tuple[float, float]],
    refused: bool,
) -> None:
    monkeypatch.setenv(CLIP_BLOCK_TRANSITIONS_SWITCH, "on")
    m = Mixed()
    _done(m)
    segments, start, end = _around_the_avatar(m, join)
    at = span(start, end)
    smoke = EffectUse(effect_id="humo_capa", version=1, start_s=at[0], end_s=at[1])
    brief = m.brief()
    made = brief.model_copy(
        update={"media": brief.media.model_copy(update={"segments": segments, "effects": (smoke,)})}
    )
    assert _assembly_refuses(m, made, monkeypatch) is refused

    def save() -> None:
        _mixed_actions(m).rearrange(
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            clip_id=m.made.clip_id,
            segments=segments,
            effects=(smoke,),
        )

    if refused:
        snap = _Snapshot(m.world)
        with pytest.raises(ca.ClipAvatarRefused) as error:
            save()
        assert error.value.code == ca.AVATAR_EFFECT_CODE
        assert snap.same(m.world)
    else:
        save()
        assert m.clip.status == DRAFTING
        assert _assembly_refuses(m, m.brief(), monkeypatch) is False


def test_an_effect_moved_over_an_avatar_is_refused() -> None:
    m = Mixed()
    _done(m)
    snap = _Snapshot(m.world)
    with pytest.raises(ca.ClipAvatarRefused) as refused:
        _mixed_actions(m).rearrange(
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            clip_id=m.made.clip_id,
            segments=m.brief().media.segments,
            effects=(EffectUse(effect_id="humo_capa", version=1, start_s=0.5, end_s=3.0),),
        )
    assert refused.value.code == ca.AVATAR_EFFECT_CODE
    assert snap.same(m.world)


def test_threads_asking_at_once_make_one_client_of_the_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from qualify_shared.objects import s3
    from qualify_shared.objects.config import R2Settings

    made: list[object] = []

    class _Store:
        def __init__(self, settings: object) -> None:
            time.sleep(0.05)  # long enough for every thread to find none made
            made.append(self)

    monkeypatch.setattr(s3, "R2ObjectStore", _Store)
    monkeypatch.setattr(
        R2Settings, "from_env", classmethod(lambda cls: SimpleNamespace(bounded=lambda **_: None))
    )
    store = R2ReadingMediaStore(LocalMediaStore(tmp_path))
    gate = Barrier(8)

    def ask(_: int) -> object:
        gate.wait(timeout=10)
        return store._asking_gate()  # noqa: SLF001

    with ThreadPoolExecutor(max_workers=8) as pool:
        gates = list(pool.map(ask, range(8)))
    assert len(made) == 1 and len({id(g) for g in gates}) == 1


# ---------------------------------------------------------------------------
# m-25454614: the Clip's logo

LOGO_KEY = f"t/{TENANT_ID}/brand/{BRAND_ID}/logo.png"
VARIANT_KEY = f"t/{TENANT_ID}/brand/{BRAND_ID}/logo-blanco.png"


def _logo_edit(key: str | None = None, y: float = 0.2) -> act.LogoEdit:
    return act.LogoEdit(placement=ClipLogo(x=0.5, y=y, width=0.3), key=key)


def _save_made(world: World, clip: UUID, **more: Any) -> Any:
    before, world.content._media = world.content._media, _Files()  # noqa: SLF001
    _save(world, clip, _segments(world, clip), **more)
    world.content._media = before  # noqa: SLF001
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=clip)
    return _brief_of(world, clip).media


def test_the_logo_is_added_moved_changed_and_removed() -> None:
    world = _world()
    made, _ = _made_clip(world)
    clip = made.clip_id
    parts = {p: world.repo.drafts[p] for p in made.part_ids}
    calls = len(world.dispatcher.calls)

    media = _save_made(world, clip, logo=_logo_edit(LOGO_KEY))
    assert media.brand_logo_key == LOGO_KEY and media.clip_logo == _logo_edit().placement
    untouched = _save_made(world, clip)
    assert (untouched.brand_logo_key, untouched.clip_logo) == (LOGO_KEY, media.clip_logo)
    media = _save_made(world, clip, logo=_logo_edit(y=0.7))
    assert media.brand_logo_key == LOGO_KEY and media.clip_logo.y == 0.7
    _replace_clip_media(world, clip, brand_logo_reference_keys=(VARIANT_KEY,))
    media = _save_made(world, clip, logo=_logo_edit(VARIANT_KEY, y=0.7))
    assert media.brand_logo_key == VARIANT_KEY and media.brand_logo_reference_keys == ()
    media = _save_made(world, clip, logo=act.LogoEdit(placement=None))
    assert media.clip_logo is None and media.brand_logo_key is None
    media = _save_made(world, clip, logo=_logo_edit(LOGO_KEY))
    assert media.brand_logo_key == LOGO_KEY and media.clip_logo == _logo_edit().placement
    # the Clip only: no part made, asked or charged again
    assert {p: world.repo.drafts[p] for p in made.part_ids} == parts
    assert set(world.dispatcher.calls[calls:]) == {(TENANT_ID, clip)}


def test_taking_the_logo_off_a_clip_made_before_changes_nothing_of_it() -> None:
    """Its logo is painted on its AI blocks: the file stays for the ones made again."""
    world = _world()
    made, _ = _made_clip(world)
    clip = made.clip_id
    _replace_clip_media(world, clip, brand_logo_key=LOGO_KEY)
    # an edit that says nothing of the logo never gives one to a Clip that names the file
    assert _save_made(world, clip).clip_logo is None
    media = _save_made(world, clip, logo=act.LogoEdit(placement=None))
    assert media.clip_logo is None and media.brand_logo_key == LOGO_KEY


def test_a_gone_logo_refuses_the_save_and_a_gone_block_is_told_first() -> None:
    world = _world()
    made, keys = _made_clip(world)
    world.content._media = _Files(gone=(LOGO_KEY,))  # noqa: SLF001
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _save(world, made.clip_id, _segments(world, made.clip_id), logo=_logo_edit(LOGO_KEY))
    assert refused.value.code == "logo_missing"
    assert refused.value.owner_message == act.LOGO_MISSING_TEXT
    assert snap.same(world)
    world.content._media = _Files(gone=(LOGO_KEY, keys[0]))  # noqa: SLF001
    with pytest.raises(act.ClipFilesMissing):
        _save(world, made.clip_id, _segments(world, made.clip_id), logo=_logo_edit(LOGO_KEY))
    assert snap.same(world)


def test_the_1080p_of_a_clip_keeps_its_logo() -> None:
    preview = f"t/{TENANT_ID}/generated/p/r1/video.mp4"
    brief = _clip((_own(4.0), _own(3.0, preview)), ())
    media = brief.media.model_copy(
        update={"brand_logo_key": LOGO_KEY, "clip_logo": _logo_edit().placement}
    )
    brief = brief.model_copy(update={"media": media})
    block = ChildFinal(
        kind="ai_part",
        draft_id=uuid4(),
        slot=1,
        revision=1,
        asset_id=uuid4(),
        preview_key=preview,
        final_key=f"t/{TENANT_ID}/generated/p/r1/raw-1080.mp4",
        seconds=3.0,
    )
    final = final_brief(brief, {preview: block})
    assert final != brief and final.media.segments[1].key == block.final_key
    assert final.media.clip_logo == media.clip_logo
    assert final.media.brand_logo_key == LOGO_KEY
