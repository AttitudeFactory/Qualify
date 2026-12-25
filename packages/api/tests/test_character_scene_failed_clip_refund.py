"""m-25389799 (decided 2026-12-22): a Clip with character scenes that ends failed, for any
reason, gives back every scene's vista previa, made scenes included — the owner got no video.

Offline only: «Crear», the runs and the refunds are the real code over the in-memory repository
and ledger; no vendor is called."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from qualify_creative.enums import ContentKind
from qualify_creative.schemas import ContentBrief

from qualify_api.creative import character_scene as cs
from qualify_api.creative.creations import CHARGED, REFUNDED
from qualify_api.creative.fsm import DRAFTING, FAILED, GENERATED
from qualify_api.creative.media import MediaOutcome
from qualify_api.creative.video_pipeline import local, local_sources

from . import test_video_pipeline_local as _local_tests
from .test_character_scene import World, _clip, _create, _item, _own, _world
from .test_character_scene_assembly import SIZE, _encode, _made, _rows
from .test_content_service import BRAND_ID, FLYER_MEDIA, TENANT_ID

queue_on = _local_tests.queue_on

OWN_KEY = f"uploads/{TENANT_ID}/mi-cocina.mp4"
#: media.py `_clip`, the text of a logo that cannot be laid on a Seedance clip.
LOGO_TEXT = "No pudimos colocar tu logo sobre el video. Inténtalo de nuevo."
SCENE_MEDIA = replace(
    FLYER_MEDIA,
    media_type="video",
    model_id=cs.SCENE_MODEL,
    provider="seedance",
    ai_generated=True,
)


@pytest.fixture(autouse=True)
def _offline(queue_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from qualify_creative.video import prepare

    jobs = local_sources.InMemoryLocalSourceJobs()
    monkeypatch.setattr(local_sources, "default_jobs", lambda: jobs)
    monkeypatch.setattr(prepare, "TARGET_SIZE", SIZE)


class SceneThenClip:
    """`MediaProducer` stand-in: every scene is delivered; the Clip's own run does `clip()`."""

    def __init__(self, clip: Callable[[], MediaOutcome]) -> None:
        self.clip = clip
        self.clip_runs = 0

    def produce(self, *, brief: ContentBrief, **_: Any) -> MediaOutcome:
        if brief.kind is ContentKind.CHARACTER_SCENE:
            return MediaOutcome(media=(SCENE_MEDIA,))
        self.clip_runs += 1
        return self.clip()


def _run(world: World, draft_id: UUID) -> None:
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=draft_id)


def _charge(world: World, draft_id: UUID) -> tuple[str, int]:
    """(status, units still held) of the draft's charge row."""
    assert world.ledger is not None
    row = world.ledger.rows[(draft_id, 1)]
    return row.status, sum(allocation.net for allocation in row.allocations)


def _previews_used(world: World) -> int:
    assert world.ledger is not None
    return world.ledger.balance(tenant_id=TENANT_ID, brand_id=BRAND_ID).previews_used


def _deliver_scenes(world: World, made: cs.ClipWithScenes) -> None:
    """Each scene's REAL run (delivered, so it keeps its charge), then its kept video."""
    for scene_id in made.scene_ids:
        _run(world, scene_id)
        assert world.repo.drafts[scene_id].status == GENERATED
        _made(world, scene_id)


def _two_scene_clip(clip: Callable[[], MediaOutcome]) -> tuple[World, cs.ClipWithScenes]:
    media = SceneThenClip(clip)
    world = _world(media=media)
    made = _create(world, _clip(_item(start=0.0), _item(start=10.0)))
    # at «Crear» the Clip's own row holds NOTHING (local video, US$0); each scene holds 1
    assert _charge(world, made.clip_id) == (CHARGED, 0)
    assert [_charge(world, s) for s in made.scene_ids] == [(CHARGED, 1), (CHARGED, 1)]
    _deliver_scenes(world, made)
    assert _previews_used(world) == 2
    _run(world, made.clip_id)
    assert media.clip_runs == 1
    assert world.repo.drafts[made.clip_id].status == FAILED
    return world, made


def _assert_scenes_come_back(world: World, made: cs.ClipWithScenes) -> None:
    assert world.ledger is not None
    assert _charge(world, made.clip_id) == (REFUNDED, 0)
    assert [_charge(world, s) for s in made.scene_ids] == [(REFUNDED, 0), (REFUNDED, 0)]
    assert _previews_used(world) == 0
    reason = world.repo.drafts[made.clip_id].failure_reason
    assert [world.ledger.rows[(s, 1)].reason for s in made.scene_ids] == [reason, reason]


def test_an_unexpected_exception_gives_every_scenes_vista_previa_back() -> None:
    def explode() -> MediaOutcome:
        raise RuntimeError("boom")

    world, made = _two_scene_clip(explode)
    clip = world.repo.drafts[made.clip_id]
    assert clip.failure_reason == "provider_error" and clip.failure_detail is None
    _assert_scenes_come_back(world, made)
    # never twice
    world.content._give_back_scenes_of_failed_clip(TENANT_ID, clip)  # noqa: SLF001
    _assert_scenes_come_back(world, made)


def test_a_logo_shaped_failure_gives_every_scenes_vista_previa_back() -> None:
    """The effect only: a Clip with scenes is `local`, and `_produce` returns `_local_clip`
    before the logo code of `_clip` can run."""
    world, made = _two_scene_clip(lambda: MediaOutcome(failure="provider_error", detail=LOGO_TEXT))
    assert world.repo.drafts[made.clip_id].failure_detail == LOGO_TEXT
    _assert_scenes_come_back(world, made)


def test_scene_broken_gives_every_scenes_vista_previa_back() -> None:
    world, made = _two_scene_clip(
        lambda: MediaOutcome(failure="render_error", detail=cs.SCENE_BROKEN_TEXT)
    )
    _assert_scenes_come_back(world, made)


@pytest.mark.parametrize(
    ("own_video_kept", "detail"),
    [
        # the owner's own video is gone at assembly
        (False, local.LOCAL_MISSING_TEXT),
        # through the same real assembly: the scenes' files cannot be read
        (True, cs.SCENE_BROKEN_TEXT),
    ],
    ids=["own_video_missing", "scene_files_missing"],
)
def test_the_real_local_assembly_failing(own_video_kept: bool, detail: str) -> None:
    """The Clip's run uses the real `MediaProducer` and `produce_local`."""
    world = _world(media=SceneThenClip(MediaOutcome))  # delivers the scenes only
    brief = _clip(
        _item(start=1.0),
        _item(start=9.0),
        segments=(_own(16.0, OWN_KEY),),
        effects_pipeline_version=1,
    )
    made = _create(world, brief)
    _deliver_scenes(world, made)

    files = {OWN_KEY: _encode(16.0, (20, 200, 40), SIZE, 30, None)} if own_video_kept else {}
    store = _local_tests.ReadingStore(files)
    producer = _local_tests._producer(store, _local_tests.ExplodingByteplus())  # noqa: SLF001
    # wired as `composition._character_scene_videos` does, over the rows double
    producer._character_scene_videos = lambda tenant, clip, clip_brief: cs.clip_scene_sources(  # noqa: SLF001
        _rows(world), tenant_id=tenant, clip_id=clip, brief=clip_brief
    )
    world.content._media = producer  # noqa: SLF001
    _run(world, made.clip_id)

    assert OWN_KEY in store.reads
    clip = world.repo.drafts[made.clip_id]
    assert clip.status == FAILED and clip.failure_detail == detail
    assert _previews_used(world) == 0


@pytest.mark.parametrize(
    ("path", "state", "other"),
    [
        ("tail", FAILED, (REFUNDED, 0)),
        ("tail", DRAFTING, (CHARGED, 1)),  # it can still deliver
        ("waiting", DRAFTING, (REFUNDED, 0)),  # stopped with the Clip: it no longer can
    ],
)
def test_a_clip_already_delivered_keeps_what_it_delivered(
    path: str, state: str, other: tuple[str, int]
) -> None:
    """A delivered version can be restored and approved: only an attempt that can no longer
    be delivered comes back."""
    media = SceneThenClip(lambda: MediaOutcome(media=(SCENE_MEDIA,)))
    world = _world(media=media)
    made = _create(world, _clip(_item(start=0.0), _item(start=10.0)))
    _deliver_scenes(world, made)
    _run(world, made.clip_id)
    delivered, again = made.scene_ids
    clip = world.repo.drafts[made.clip_id]
    assert clip.status == GENERATED and clip.active_version_id is not None
    world.repo.drafts[again] = replace(world.repo.drafts[again], status=state)

    if path == "tail":
        world.repo.drafts[made.clip_id] = replace(clip, status=FAILED)
        world.content._refund_if_not_delivered(  # noqa: SLF001
            tenant_id=TENANT_ID, draft_id=made.clip_id, revision=1
        )
    else:
        world.repo.drafts[made.clip_id] = replace(clip, status=DRAFTING)
        world.content._fail_waiting_clip(  # noqa: SLF001
            TENANT_ID,
            world.repo.drafts[made.clip_id],
            reason=cs.SCENE_BROKEN,
            detail=cs.SCENE_BROKEN_TEXT,
            give_back=[(scene, 1) for scene in made.scene_ids],
            stop_children=True,
        )

    assert world.repo.drafts[made.clip_id].status == FAILED
    assert [_charge(world, s) for s in (delivered, again)] == [(CHARGED, 1), other]


def test_creating_it_again_after_a_failure_holds_only_the_new_vista_previa() -> None:
    """ADR 50 §12.2 says an unchanged scene is reused; today «Crear» makes and charges a new
    one — the failed Clip's preview already came back, so the month holds one."""

    def explode() -> MediaOutcome:
        raise RuntimeError("boom")

    world = _world(media=SceneThenClip(explode))
    first = _create(world)
    _deliver_scenes(world, first)
    _run(world, first.clip_id)
    assert world.repo.drafts[first.clip_id].status == FAILED and _previews_used(world) == 0
    again = _create(world)
    assert set(again.scene_ids).isdisjoint(first.scene_ids)
    assert _previews_used(world) == 1
