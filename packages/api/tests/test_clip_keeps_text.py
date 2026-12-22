"""m-25388633: an owner's change to a made Clip builds it again with the text it shows (no
Claude call, no usage, cost 0), several trims make one version, and a version that does not
come out gives back the brief and the kept intervals of the one shown.

Offline only: the database is a set of dicts, no provider is called."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import MediaInputs, OwnerRebuild

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative.fsm import DRAFTING, GENERATED
from qualify_api.creative.media import MediaOutcome, MediaWrite
from qualify_api.creative.service import FailureReason

from .test_clip_ai_part_actions import _actions, _made_again, _Snapshot
from .test_clip_ai_part_add import _add
from .test_clip_ai_parts import (
    World,
    _brief_of,
    _clip,
    _create,
    _made,
    _switches,
    _world,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    queue_on,
)
from .test_clip_avatar import PRESENTER_ON, _made_block, _wired
from .test_content_service import TENANT_ID, USER_ID

__all__ = [  # fixtures used by name, or autouse
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]

EDITED = "El texto que escribió el dueño"


class _Producer:
    """The media of a Clip: one video, or a failure when `fails`."""

    def __init__(self, tenant_id: UUID = TENANT_ID) -> None:
        self.tenant_id = tenant_id
        self.fails = False

    def produce(self, **_: Any) -> MediaOutcome:
        if self.fails:
            return MediaOutcome(failure=FailureReason.PROVIDER_ERROR.value)
        key = f"t/{self.tenant_id}/generated/{uuid4()}/video.mp4"
        return MediaOutcome(
            media=(
                MediaWrite(
                    position=0,
                    media_type="video",
                    media_url=key,
                    object_key=key,
                    width=1080,
                    height=1920,
                    aspect_ratio="9:16",
                    model_id="local",
                    provider="local",
                ),
            )
        )


def _keep_shown_briefs(world: World) -> None:
    """The memory repository has no versions: the brief of the version shown is the one of
    the last run that came out, and `restore_shown_brief` gives it back."""
    repo = world.repo
    shown: dict[UUID, tuple[int, UUID]] = {}
    real = repo.finish_generation

    def finish(**kwargs: Any) -> None:
        real(**kwargs)
        draft = repo.drafts[kwargs["draft_id"]]
        if kwargs.get("variants") and kwargs["new_status"] == GENERATED:
            shown[draft.id] = (draft.revision, draft.brief_id)

    def restore(*, tenant_id: UUID, draft_id: UUID, revision: int) -> bool:
        draft = repo.drafts[draft_id]
        if draft.revision != revision or draft_id not in shown or shown[draft_id][0] == revision:
            return False
        repo.drafts[draft_id] = replace(draft, brief_id=shown[draft_id][1])
        return True

    repo.finish_generation = finish  # type: ignore[method-assign]
    repo.restore_shown_brief = restore  # type: ignore[attr-defined]


def _restore_part_trim(world: World) -> None:
    store = world.store

    def restore(*, tenant_id: UUID, asset_id: UUID, start_s: Any, end_s: Any) -> None:
        for part_id, video in store.videos.items():
            if video.asset_id == asset_id:
                part = dict(video.params["part"])
                part.pop("trim_start_s", None)
                part.pop("trim_end_s", None)
                if start_s is not None:
                    part["trim_start_s"] = start_s
                if end_s is not None:
                    part["trim_end_s"] = end_s
                store.videos[part_id] = replace(video, params={**video.params, "part": part})

    store.restore_part_trim = restore  # type: ignore[attr-defined]


def _calls(world: World) -> int:
    return len(world.content._router.budgets)  # noqa: SLF001


def _run(world: World, clip_id: UUID) -> None:
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=clip_id)


def _texts(world: World, clip_id: UUID) -> list[dict[str, Any]]:
    variants = world.repo.variants_for(tenant_id=TENANT_ID, draft_id=clip_id)
    return [dict(v.edited_copy or v.copy) for v in variants]


def _made_edited() -> tuple[World, _Producer, cap.ClipWithAiParts]:
    """A made Clip (two 8 s parts) whose owner edited its text."""
    world = _world()
    producer = _Producer()
    world.content._media = producer  # noqa: SLF001
    _keep_shown_briefs(world)
    _restore_part_trim(world)
    made = _create(world)
    for part_id in made.part_ids:
        _made(world, part_id, 8.0, made_seconds=8.0)
    _run(world, made.clip_id)
    assert world.repo.drafts[made.clip_id].status == GENERATED
    (variant,) = world.repo.variants_for(tenant_id=TENANT_ID, draft_id=made.clip_id)
    world.repo.set_edited_copy(
        tenant_id=TENANT_ID,
        variant_id=variant.id,
        edited_copy={**variant.copy, "caption": EDITED},
    )
    world.repo.bump_revision(tenant_id=TENANT_ID, draft_id=made.clip_id)
    return world, producer, made


def _assert_text_kept(world: World, clip_id: UUID, calls: int) -> None:
    (before,) = world.repo.variants_for(tenant_id=TENANT_ID, draft_id=clip_id)
    spent: list[tuple[Any, Any]] = []
    real = world.repo.finish_generation

    def spy(**kwargs: Any) -> None:
        spent.append((kwargs["usage"], kwargs["spent_usd"]))
        real(**kwargs)

    world.repo.finish_generation = spy  # type: ignore[method-assign]
    _run(world, clip_id)
    world.repo.finish_generation = real  # type: ignore[method-assign]
    assert world.repo.drafts[clip_id].status == GENERATED
    assert _calls(world) == calls
    assert spent == [((), Decimal(0))]
    (after,) = world.repo.variants_for(tenant_id=TENANT_ID, draft_id=clip_id)
    assert after.copy["caption"] == EDITED
    assert (after.model_id, after.model_revision) == (before.model_id, before.model_revision)
    assert after.fidelity["inherited_from"] == str(before.id)


def _trim(world: World, made: cap.ClipWithAiParts, *trims: tuple[int, float, float]) -> UUID:
    return _actions(world).trim_parts(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=made.clip_id,
        trims=[(made.part_ids[at], start, end) for at, start, end in trims],
    )


def _rearrange(world: World, made: cap.ClipWithAiParts) -> None:
    segments = _brief_of(world, made.clip_id).media.segments
    _actions(world).rearrange(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=made.clip_id,
        segments=tuple(reversed([s.model_copy(update={"transition_in": None}) for s in segments])),
    )


def _redo(world: World, made: cap.ClipWithAiParts) -> None:
    _actions(world).redo_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=made.clip_id, part_id=made.part_ids[0]
    )
    _made_again(world, made.part_ids[0], 8.0)


def _add_one(world: World, made: cap.ClipWithAiParts) -> None:
    part_id = _add(world, made.clip_id)
    _made(world, part_id, 5.0, made_seconds=5.0)


@pytest.mark.parametrize(
    "change",
    [
        lambda world, made: _trim(world, made, (0, 0.0, 2.0)),
        _rearrange,
        _redo,
        _add_one,
    ],
    ids=["trim", "rearrange", "redo", "add"],
)
def test_a_change_to_a_made_clip_keeps_the_owners_text_at_no_cost(change: Any) -> None:
    world, _, made = _made_edited()
    calls = _calls(world)
    change(world, made)
    revision = world.repo.drafts[made.clip_id].revision
    assert _brief_of(world, made.clip_id).media.owner_rebuild.revision == revision  # type: ignore[union-attr]
    _assert_text_kept(world, made.clip_id, calls)


def test_a_queue_retry_of_the_same_revision_gives_the_same_text_once() -> None:
    world, _, made = _made_edited()
    calls = _calls(world)
    _trim(world, made, (0, 0.0, 2.0))
    _run(world, made.clip_id)
    texts = _texts(world, made.clip_id)
    _run(world, made.clip_id)  # already settled: nothing more
    world.repo.drafts[made.clip_id] = replace(world.repo.drafts[made.clip_id], status=DRAFTING)
    _run(world, made.clip_id)
    assert _texts(world, made.clip_id) == texts and len(texts) == 1
    assert _calls(world) == calls


def test_another_version_asked_after_a_trim_writes_a_new_text() -> None:
    world, _, made = _made_edited()
    _trim(world, made, (0, 0.0, 2.0))
    _run(world, made.clip_id)
    calls = _calls(world)
    world.content.reject(
        tenant_id=TENANT_ID,
        draft_id=made.clip_id,
        reason="otra",
        user_id=USER_ID,
        regenerate=True,
    )
    _run(world, made.clip_id)
    assert _calls(world) == calls + 1
    assert _texts(world, made.clip_id)[0]["caption"] != EDITED


def test_two_trims_make_one_version_that_counts_once() -> None:
    world, _, made = _made_edited()
    used = world.repo.local_builds_today(tenant_id=TENANT_ID)
    revision = world.repo.drafts[made.clip_id].revision
    dispatched = len(world.dispatcher.calls)
    _trim(world, made, (0, 0.0, 2.0), (1, 1.0, 3.0))
    assert world.repo.drafts[made.clip_id].revision == revision + 1
    assert world.repo.drafts[made.clip_id].status == DRAFTING
    assert world.repo.local_builds_today(tenant_id=TENANT_ID) == used + 1
    assert len(world.dispatcher.calls) == dispatched + 1
    assert [t[1:] for t in world.store.trims] == [(0.0, 2.0), (1.0, 3.0)]
    mark = _brief_of(world, made.clip_id).media.owner_rebuild
    assert mark is not None and mark.restore_on_failure and len(mark.trims) == 2


@pytest.mark.parametrize(
    ("trims", "code"),
    [
        (((0, 0.0, 2.0), (0, 1.0, 3.0)), "trim_repeated_part"),
        (((0, 0.0, 2.0), (1, 0.0, 9.0)), "trim_out_of_range"),
    ],
)
def test_one_bad_trim_refuses_them_all(
    trims: tuple[tuple[int, float, float], ...], code: str
) -> None:
    world, _, made = _made_edited()
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _trim(world, made, *trims)
    assert refused.value.code == code and snap.same(world)


def test_trims_that_change_nothing_are_left_out() -> None:
    world, _, made = _made_edited()
    snap = _Snapshot(world)
    brief_id = world.repo.drafts[made.clip_id].brief_id
    assert _trim(world, made, (0, 0.0, 5.0), (1, 0.0, 4.0)) == brief_id
    assert snap.same(world)
    _trim(world, made, (0, 0.0, 5.0), (1, 0.0, 2.0))  # only the second changes
    assert len(world.store.trims) == 1


@pytest.mark.parametrize(
    "change",
    [lambda world, made: _trim(world, made, (0, 0.0, 2.0), (1, 0.0, 2.0)), _rearrange],
    ids=["trims", "rearrange"],
)
def test_a_version_that_does_not_come_out_can_be_asked_again(change: Any) -> None:
    world, producer, made = _made_edited()
    brief_id = world.repo.drafts[made.clip_id].brief_id
    videos = dict(world.store.videos)
    shown = _brief_of(world, made.clip_id)
    producer.fails = True
    change(world, made)
    _run(world, made.clip_id)
    assert world.repo.drafts[made.clip_id].status == GENERATED
    # the brief of the version shown (the owner's text edit did not change it)
    assert world.repo.drafts[made.clip_id].brief_id == brief_id
    assert _brief_of(world, made.clip_id) == shown
    assert world.store.videos == videos
    producer.fails = False
    revision = world.repo.drafts[made.clip_id].revision
    change(world, made)
    assert world.repo.drafts[made.clip_id].status == DRAFTING
    assert world.repo.drafts[made.clip_id].revision == revision + 1
    calls = _calls(world)
    _assert_text_kept(world, made.clip_id, calls)


def test_a_placed_block_is_marked_to_keep_the_text_and_to_be_undone(queue_on: None) -> None:
    service, _, repo, store, _, clip_id = _wired(env=PRESENTER_ON)
    block, _ = _made_block(service, repo, store, clip_id)
    revision = repo.drafts[clip_id].revision
    service.place_block(tenant_id=TENANT_ID, user_id=USER_ID, clip_id=clip_id, block_id=block, at=0)
    mark = repo.briefs[repo.drafts[clip_id].brief_id].media.owner_rebuild
    assert mark == OwnerRebuild(revision=revision + 1, restore_on_failure=True)


def test_without_a_text_to_keep_one_is_written() -> None:
    world, _, made = _made_edited()
    _trim(world, made, (0, 0.0, 2.0))
    world.repo.variants.clear()
    calls = _calls(world)
    _run(world, made.clip_id)
    assert _calls(world) == calls + 1


def test_the_mark_is_never_the_callers() -> None:
    world = _world()
    brief = _clip()
    brief = ca.with_owner_rebuild(brief, 2)
    made = _create(world, brief)
    assert _brief_of(world, made.clip_id).media.owner_rebuild is None


def test_a_brief_without_the_mark_dumps_as_before() -> None:
    assert "owner_rebuild" not in MediaInputs().model_dump()
    stored = ca.with_owner_rebuild(_clip(), 3).media.model_dump(mode="json")
    assert MediaInputs.model_validate(stored).owner_rebuild == OwnerRebuild(revision=3)
