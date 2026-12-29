"""m-25112920 against Postgres: an avatar block is a child of its Clip in a slot of
migration 0119 (no migration of its own); the store finds the blocks, their kept video
and the stretches that are blocks' videos — never another business's (RLS); and a block
settling opens no `join` on its Clip (only a video by parts joins). No vendor is called."""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.creations import weight_for
from qualify_creative.enums import ContentFormat, ContentKind
from qualify_creative.schemas import ContentBrief, MediaInputs, SourceSegment
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, text

from qualify_api.creative import clip_avatar as ca
from qualify_api.creative import clip_avatar_unsent as unsent
from qualify_api.creative import job_queue as q
from qualify_api.creative import models as orm
from qualify_api.creative.parts import mark_parent_dirty
from qualify_api.creative.service import PostgresContentRepository, UnknownDraft

from . import test_content_service as base

pytestmark = pytest.mark.db


def _business(monkeypatch: pytest.MonkeyPatch) -> tuple[UUID, UUID, UUID]:
    monkeypatch.setattr(base, "DB_TENANT", uuid4())
    return base.seed_db_tenant()


def _clip(brand: UUID, tenant: UUID) -> ContentBrief:
    return ContentBrief.model_validate(
        {
            "brand_id": brand,
            "objective": "sale",
            "topic": "arepa de chócolo",
            "image_route": "from_upload",
            "source_media_key": f"uploads/{tenant}/a.mp4",
            "kind": ContentKind.CLIP,
            "format": ContentFormat.REELS_9_16,
            "variants_requested": 1,
            "media": MediaInputs(
                clip_reference_mode="local",
                segments=(
                    SourceSegment(key=f"uploads/{tenant}/a.mp4", start_s=0, end_s=4, speed=1),
                ),
            ),
        }
    )


def _world(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    tenant, brand, user = _business(monkeypatch)
    repo = PostgresContentRepository()
    clip_brief = _clip(brand, tenant)
    clip = repo.insert_brief_and_draft(
        tenant_id=tenant,
        user_id=user,
        brief=clip_brief,
        voice_profile_version=1,
        pipeline_version="creative-v1",
    )
    request = ca.AvatarBlockRequest(
        kind="presenter", script="Hola, soy Ana.", avatar_prompt="Mujer sonriente"
    )
    block = repo.insert_brief_and_draft(
        tenant_id=tenant,
        user_id=user,
        brief=ca.block_brief(clip_brief, request),
        voice_profile_version=1,
        pipeline_version="creative-v1",
        parent_draft_id=clip,
        part_index=1,
    )
    key = f"t/{tenant}/generated/{block}/r1/video.mp4"
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id IN (:c, :b)"),
            {"c": clip, "b": block},
        )
        session.add(
            orm.ImageAsset(
                tenant_id=tenant,
                draft_id=block,
                media_url=key,
                object_key=key,
                media_type="video",
                provider="omnihuman",
                model_id="omnihuman-1.5",
                params={"duration_seconds": 4.2, "model_revision": "omni15"},
            )
        )
    return {"tenant": tenant, "user": user, "clip": clip, "block": block, "key": key}


def test_the_store_finds_the_block_its_video_and_its_stretch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(monkeypatch)
    tenant, clip, block, key = world["tenant"], world["clip"], world["block"], world["key"]
    store = ca.PostgresClipAvatarStore()
    row = store.clip(tenant_id=tenant, clip_id=clip)
    assert row is not None and row.status == "generated" and row.parent_draft_id is None
    (found,) = store.blocks_of(tenant_id=tenant, clip_id=clip)
    assert (found.id, found.slot, found.kind, found.removed) == (block, 1, "presenter", False)
    video = store.block_video(tenant_id=tenant, block_id=block)
    assert video is not None and video.object_key == key and video.seconds == 4.2
    owned = f"uploads/{tenant}/a.mp4"
    sources = store.generated_sources(tenant_id=tenant, keys=[key, owned])
    assert list(sources) == [key]
    source = sources[key]
    assert source.block_id == block and source.clip_id == clip
    assert (source.provider, source.model_id, source.model_revision) == (
        "omnihuman",
        "omnihuman-1.5",
        "omni15",
    )
    # another business sees nothing of it (RLS)
    other = uuid4()
    assert store.clip(tenant_id=other, clip_id=clip) is None
    assert store.blocks_of(tenant_id=other, clip_id=clip) == ()
    assert store.generated_sources(tenant_id=other, keys=[key]) == {}
    assert source.block is True and source.ai_generated is True


def test_a_seedance_piece_reads_as_ai_and_an_own_composition_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The label's evidence as Postgres keeps it: a Seedance clip's asset is AI by its
    provider; our composition of the owner's photos (provider `qualify`, a draft that
    needs no disclosure) is not; neither is a block."""
    world = _world(monkeypatch)
    tenant, user = world["tenant"], world["user"]
    repo = PostgresContentRepository()
    made: dict[str, str] = {}
    for name, provider in (("seedance", "seedance"), ("own", "qualify")):
        draft = repo.insert_brief_and_draft(
            tenant_id=tenant,
            user_id=user,
            brief=_clip(_brand_of(tenant, world["clip"]), tenant),
            voice_profile_version=1,
            pipeline_version="creative-v1",
        )
        key = f"t/{tenant}/generated/{draft}/r1/video.mp4"
        with tenant_session(tenant) as session:
            session.execute(
                text("UPDATE content_drafts SET requires_ai_disclosure = false WHERE id = :d"),
                {"d": draft},
            )
            session.add(
                orm.ImageAsset(
                    tenant_id=tenant,
                    draft_id=draft,
                    media_url=key,
                    object_key=key,
                    media_type="video",
                    provider=provider,
                    model_id=f"{provider}-model",
                    params={"duration_seconds": 4.0},
                )
            )
        made[name] = key
    sources = ca.PostgresClipAvatarStore().generated_sources(
        tenant_id=tenant, keys=list(made.values())
    )
    seedance, own = sources[made["seedance"]], sources[made["own"]]
    assert (seedance.ai_generated, seedance.block) == (True, False)
    assert (own.ai_generated, own.block) == (False, False)


def _brand_of(tenant: UUID, draft: UUID) -> UUID:
    with tenant_session(tenant) as session:
        return session.scalar(
            text("SELECT brand_id FROM content_drafts WHERE id = :d"), {"d": draft}
        )


def test_the_slot_is_unique_under_the_clip(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import IntegrityError

    world = _world(monkeypatch)
    repo = PostgresContentRepository()
    with tenant_session(world["tenant"]) as session:
        brief_id = session.scalar(
            text("SELECT brief_id FROM content_drafts WHERE id = :b"), {"b": world["block"]}
        )
    brief = repo.get_brief(tenant_id=world["tenant"], brief_id=brief_id)
    assert brief is not None and brief.media.clip_avatar_block
    with pytest.raises(IntegrityError):
        repo.insert_brief_and_draft(
            tenant_id=world["tenant"],
            user_id=world["user"],
            brief=brief,
            voice_profile_version=1,
            pipeline_version="creative-v1",
            parent_draft_id=world["clip"],
            part_index=1,
        )


def test_a_block_settling_opens_no_join_on_its_clip(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    with tenant_session(world["tenant"]) as session:
        mark_parent_dirty(session, world["block"])
        runs = session.scalar(
            text("SELECT count(*) FROM creative_pipeline_runs WHERE draft_id = :c"),
            {"c": world["clip"]},
        )
    assert runs == 0


# ---------------------------------------------------------------------------
# review of 9ffa7eee: the queue finds the block's reservation; Deivid 2026-11-24: the
# daily cap of 3 blocks per business, counted by Postgres


def _service(env: dict[str, str]) -> tuple[ca.ClipAvatarService, Any]:
    from qualify_creative.pricing import JsonPricingTable
    from qualify_creative.router import CreativeRouter

    from qualify_api.creative.composition import DbBrandKitReader, DbVoiceProfileReader
    from qualify_api.creative.creations import PostgresCreationsLedger
    from qualify_api.creative.queue_dispatch import QueueDispatcher
    from qualify_api.creative.service import ContentService

    pricing = JsonPricingTable("v1")
    content = ContentService(
        router=CreativeRouter(
            {"anthropic": base.FakeCopyAdapter()}, pricing, base.StaticKeyResolver()
        ),
        pricing=pricing,
        credentials=base.StaticKeyResolver(),
        brand_service=DbBrandKitReader(),
        voice_service=DbVoiceProfileReader(),
        creations=PostgresCreationsLedger(),
    )
    content.dispatcher = QueueDispatcher(content.repository, pricing_version=pricing.version)
    return ca.ClipAvatarService(content, env=env), content


def _request() -> ca.AvatarBlockRequest:
    return ca.AvatarBlockRequest(
        kind="presenter", script="Hola, soy Ana.", avatar_prompt="Mujer sonriente"
    )


def test_the_queue_finds_a_blocks_reservation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review of 9ffa7eee (blocking): without its charge row the queue refused every
    block («generation reservation is no longer active») after Seedream and Seed Speech
    were paid. The job is claimed as the worker claims it and goes through the real
    `PipelineExecutor._validate_reservation`. No vendor is called."""
    from qualify_api.creative.worker.executor import JobContext
    from qualify_api.creative.worker.pipeline import PipelineExecutor

    world = _world(monkeypatch)
    tenant = world["tenant"]
    service, content = _service({ca.PRESENTER_SWITCH: "on"})
    block = service.create_block(
        tenant_id=tenant, user_id=world["user"], clip_id=world["clip"], request=_request()
    )
    # claimed as the worker claims it (setup only: the table's owner, as the queue tests)
    owner = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    with owner.begin() as connection:
        job = connection.execute(
            text("""
            UPDATE creative_jobs SET status = 'claimed', claim_token = 7,
                claimed_by = 'test-worker', lease_until = now() + interval '5 minutes'
            WHERE draft_id = :b RETURNING id, kind, revision, position, vendor_model, charge_id
        """),
            {"b": block},
        ).one()
    owner.dispose()
    with tenant_session(tenant) as session:
        charge = session.execute(
            text("SELECT status, request_kind, weight FROM creation_charges WHERE id = :c"),
            {"c": job.charge_id},
        ).one()
    assert (charge.status, charge.request_kind, charge.weight) == (
        "charged",
        "clip_avatar_block",
        0,
    )
    context = JobContext(
        job_id=job.id,
        tenant_id=tenant,
        draft_id=block,
        kind=job.kind,
        revision=job.revision,
        position=job.position,
        vendor_model=job.vendor_model,
        lane="now",
        vendor_priority=0,
        deadline=None,
        claim_token=7,
    )
    executor = PipelineExecutor(content, None, None, "omnihuman")
    executor._validate_reservation(context)
    # the control: what 9ffa7eee left (no charge row) is refused by the same check
    owner = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    with owner.begin() as connection:
        connection.execute(
            text("UPDATE creative_jobs SET charge_id = NULL WHERE id = :j"), {"j": job.id}
        )
    owner.dispose()
    with pytest.raises(ValueError, match="reservation is no longer active"):
        executor._validate_reservation(context)


def test_the_daily_cap_is_three_blocks_of_the_business_own_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(monkeypatch)  # its block was made today: it counts
    tenant, user, clip = world["tenant"], world["user"], world["clip"]
    service, _ = _service({ca.PRESENTER_SWITCH: "on"})
    store = ca.PostgresClipAvatarStore()
    assert store.blocks_made_today(tenant_id=tenant) == 1
    for _ in range(ca.AVATAR_DAILY_CAP - 1):
        service.create_block(tenant_id=tenant, user_id=user, clip_id=clip, request=_request())
    with tenant_session(tenant) as session:
        jobs_before = session.scalar(text("SELECT count(*) FROM creative_jobs"))
    with pytest.raises(ca.AvatarDailyCapReached):
        service.create_block(tenant_id=tenant, user_id=user, clip_id=clip, request=_request())
    with tenant_session(tenant) as session:
        assert session.scalar(text("SELECT count(*) FROM creative_jobs")) == jobs_before
        # one that failed before anything was paid (no usage with a cost) frees its place
        session.execute(
            text("UPDATE content_drafts SET status = 'failed' WHERE id = :b"),
            {"b": world["block"]},
        )
    assert store.blocks_made_today(tenant_id=tenant) == ca.AVATAR_DAILY_CAP - 1
    service.create_block(tenant_id=tenant, user_id=user, clip_id=clip, request=_request())
    assert store.blocks_made_today(tenant_id=tenant) == ca.AVATAR_DAILY_CAP
    # another business is not affected
    other_world = _world(monkeypatch)
    assert store.blocks_made_today(tenant_id=other_world["tenant"]) == 1
    # the business's next day frees the cap
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE content_drafts SET created_at = created_at - interval '1 day' "
                "WHERE parent_draft_id = :c"
            ),
            {"c": clip},
        )
    assert store.blocks_made_today(tenant_id=tenant) == 0


def test_pending_seconds_are_the_brands_uncharged_live_blocks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(monkeypatch)
    store = ca.PostgresClipAvatarStore()
    with tenant_session(world["tenant"]) as session:
        brand = session.scalar(
            text("SELECT brand_id FROM content_drafts WHERE id = :c"), {"c": world["clip"]}
        )
    assert store.pending_block_seconds(tenant_id=world["tenant"], brand_id=brand) == (
        1,
        ca.script_seconds("Hola, soy Ana."),
    )
    tenant = world["tenant"]

    def owed() -> tuple[int, int]:
        return store.pending_block_seconds(tenant_id=tenant, brand_id=brand)

    def run(sql: str) -> None:
        with tenant_session(tenant) as session:
            session.execute(text(sql), {"b": world["block"], "c": world["clip"]})

    # its Clip approved: it was charged then, or never will be — it owes nothing
    run("UPDATE content_drafts SET status = 'approved' WHERE id = :c")
    assert owed() == (0, 0)
    run("UPDATE content_drafts SET status = 'generated' WHERE id = :c")
    # made in another month, its Clip still waiting: it still owes (a block of the
    # 31st approved on the 1st)
    run("UPDATE content_drafts SET created_at = created_at - interval '40 days' WHERE id = :b")
    assert owed() == (1, ca.script_seconds("Hola, soy Ana."))
    # its Clip's files purged by the retention: it owes nothing any more
    run("UPDATE content_drafts SET media_purged_at = now() WHERE id = :c")
    assert owed() == (0, 0)
    run("UPDATE content_drafts SET media_purged_at = NULL WHERE id = :c")
    assert owed() == (1, ca.script_seconds("Hola, soy Ana."))
    run("UPDATE content_drafts SET status = 'failed' WHERE id = :b")
    assert owed() == (0, 0)


def test_the_same_request_key_gives_the_same_block_one_after_the_other_and_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A double click or a retry of the screen: the same request key makes ONE block,
    asked one after the other or by two threads at once — the second gets the first's
    draft, never an error, never a second row."""
    import threading

    world = _world(monkeypatch)
    tenant, user, clip = world["tenant"], world["user"], world["clip"]
    service, _ = _service({ca.PRESENTER_SWITCH: "on"})

    def ask(key: UUID) -> UUID:
        return service.create_block(
            tenant_id=tenant, user_id=user, clip_id=clip, request=_request(), request_key=key
        )

    def rows(key: UUID) -> int:
        with tenant_session(tenant) as session:
            return int(
                session.scalar(
                    text("SELECT count(*) FROM content_drafts WHERE request_key = :k"),
                    {"k": key},
                )
            )

    one_after = uuid4()
    first = ask(one_after)
    assert ask(one_after) == first and rows(one_after) == 1

    at_once = uuid4()
    start = threading.Barrier(2)
    answers: list[UUID] = []
    errors: list[BaseException] = []

    def racer() -> None:
        try:
            start.wait()
            answers.append(ask(at_once))
        except BaseException as exc:  # noqa: BLE001 — the test reports it
            errors.append(exc)

    threads = [threading.Thread(target=racer) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert errors == [] and len(answers) == 2
    assert answers[0] == answers[1] and rows(at_once) == 1


# ---------------------------------------------------------------------------
# m-25119867 (option B): the avatar chosen at the Clip's first «Crear», on Postgres


def _first_create(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from qualify_api.creative.queue_dispatch import SWITCH

    monkeypatch.setenv(SWITCH, "queue")
    for switch in (ca.PRESENTER_SWITCH, ca.ANIMATED_SWITCH):
        monkeypatch.setenv(switch, "on")
    tenant, brand, user = _business(monkeypatch)
    service, content = _service({ca.PRESENTER_SWITCH: "on"})
    return {"tenant": tenant, "brand": brand, "user": user, "service": service, "content": content}


def _create_b(world: dict[str, Any], **kw: Any) -> ca.ClipWithBlocks:
    return world["service"].create_clip_with_blocks(
        tenant_id=world["tenant"],
        brand_id=world["brand"],
        user_id=world["user"],
        brief=_clip(world["brand"], world["tenant"]),
        blocks=[ca.ClipAvatarPlacement(block=_request(), at=0)],
        **kw,
    )


def _count(tenant: UUID, sql: str, **params: Any) -> int:
    with tenant_session(tenant) as session:
        return int(session.scalar(text(sql), params) or 0)


def test_the_first_create_writes_the_clip_and_its_blocks_in_one_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _first_create(monkeypatch)
    tenant = world["tenant"]
    key = uuid4()
    made = _create_b(world, request_key=key)
    assert _create_b(world, request_key=key) == made  # the same «Crear» again
    store = ca.PostgresClipAvatarStore()
    clip = store.clip(tenant_id=tenant, clip_id=made.clip_id)
    assert clip is not None and clip.status == "drafting" and clip.parent_draft_id is None
    (block,) = store.blocks_of(tenant_id=tenant, clip_id=made.clip_id)
    assert block.id == made.block_ids[0] and block.slot == 1 and block.status == "drafting"
    brief = world["content"].repository.get_brief(tenant_id=tenant, brief_id=clip.brief_id)
    assert [(e.slot, e.at) for e in brief.media.clip_avatar_plan] == [(1, 0)]
    # each has its queued job (the reaper spares a draft with one) and its charge row
    for draft in (made.clip_id, made.block_ids[0]):
        queued = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND status = 'queued'"
        assert _count(tenant, queued, d=draft) == 1
        charges = "SELECT count(*) FROM creation_charges WHERE draft_id = :d"
        assert _count(tenant, charges, d=draft) == 1


def test_a_refused_first_create_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _first_create(monkeypatch)
    tenant = world["tenant"]
    for _ in range(ca.AVATAR_DAILY_CAP):
        _create_b(world)
    drafts = _count(tenant, "SELECT count(*) FROM content_drafts")
    jobs = _count(tenant, "SELECT count(*) FROM creative_jobs")
    with pytest.raises(ca.AvatarDailyCapReached) as refused:
        _create_b(world)
    assert refused.value.owner_message == ca.FIRST_CREATE_DAILY_CAP_TEXT
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == drafts
    assert _count(tenant, "SELECT count(*) FROM creative_jobs") == jobs


def test_a_block_settling_wakes_its_waiting_clip(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _first_create(monkeypatch)
    tenant = world["tenant"]
    made = _create_b(world)
    sql = (
        "SELECT dirty_version FROM creative_pipeline_runs "
        "WHERE draft_id = :c AND phase = 'generation'"
    )
    before = _count(tenant, sql, c=made.clip_id)
    with tenant_session(tenant) as session:
        mark_parent_dirty(session, made.block_ids[0])
    assert _count(tenant, sql, c=made.clip_id) == before + 1
    joins = "SELECT count(*) FROM creative_pipeline_runs WHERE draft_id = :c AND phase = 'join'"
    assert _count(tenant, joins, c=made.clip_id) == 0  # never a join on a Clip


def test_a_failed_clips_blocks_owe_nothing_on_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    """P6 (Deivid 2026-11-25): from the moment the Clip fails its blocks free the month."""
    world = _first_create(monkeypatch)
    tenant = world["tenant"]
    made = _create_b(world)
    store = ca.PostgresClipAvatarStore()
    assert store.pending_block_seconds(tenant_id=tenant, brand_id=world["brand"])[0] == 1
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'failed' WHERE id = :c"), {"c": made.clip_id}
        )
    assert store.pending_block_seconds(tenant_id=tenant, brand_id=world["brand"]) == (0, 0)


def test_the_clip_waits_then_takes_its_blocks_video_in_a_new_brief(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _first_create(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    made = _create_b(world)
    block = made.block_ids[0]
    record = content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    asked = content.repository.get_brief(tenant_id=tenant, brief_id=record.brief_id)
    with pytest.raises(ca.ClipBlocksWait):
        content._clip_plan_ready(tenant, record, asked)
    key = f"t/{tenant}/generated/{block}/r1/video.mp4"
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :b"), {"b": block}
        )
        session.add(
            orm.ImageAsset(
                tenant_id=tenant,
                draft_id=block,
                media_url=key,
                object_key=key,
                media_type="video",
                provider="omnihuman",
                model_id="omnihuman-1.5",
                params={"duration_seconds": 3.6},
            )
        )
    fresh, brief = content._clip_plan_ready(tenant, record, asked)
    assert fresh.brief_id != record.brief_id and fresh.status == "drafting"
    assert brief.media.clip_avatar_plan == ()
    assert brief.media.segments[0].key == key
    assert content.repository.get_brief(tenant_id=tenant, brief_id=fresh.brief_id) == brief
    # the brief the owner sent is still there
    assert content.repository.get_brief(tenant_id=tenant, brief_id=record.brief_id) == asked
    wait = world["service"].clip_wait(tenant_id=tenant, clip_id=made.clip_id)
    assert wait is not None and wait.state == "assembling"


# ---------------------------------------------------------------------------
# m-25119867 PR 2: retry, remove, the owner's 72 h, attention, the reaper — on Postgres


def _fail_block(tenant: UUID, block: UUID, *, paid: bool = False) -> None:
    with tenant_session(tenant) as session:
        session.execute(
            text("""
            UPDATE content_drafts SET status = 'failed', failure_reason = 'provider_error'
            WHERE id = :b
        """),
            {"b": block},
        )
        if paid:
            brand = session.scalar(
                text("SELECT brand_id FROM content_drafts WHERE id = :b"), {"b": block}
            )
            session.add(
                orm.CreativeUsageEvent(
                    tenant_id=tenant,
                    brand_id=brand,
                    draft_id=block,
                    provider="seedream",
                    model_id="seedream-4",
                    unit="piece",
                    input_tokens=0,
                    output_tokens=0,
                    cache_read_tokens=0,
                    cache_creation_tokens=0,
                    pieces=1,
                    cost_usd=0.03,
                    paid_by="platform",
                    pricing_table_version="v9",
                    occurred_at=datetime.now(UTC),
                )
            )


def _pass(world: dict[str, Any], clip: UUID) -> None:
    """One pass of the Clip's run outside the worker (no lease: the same writes)."""
    content, tenant = world["content"], world["tenant"]
    try:
        content.run_generation(tenant_id=tenant, draft_id=clip)
    except ca.ClipBlocksWait:
        pass


def test_retry_and_remove_on_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _first_create(monkeypatch)
    tenant, service = world["tenant"], world["service"]
    made = _create_b(world)
    block = made.block_ids[0]
    _fail_block(tenant, block, paid=True)
    _pass(world, made.clip_id)  # the failure is seen: its 72 h start
    wait = service.clip_wait(tenant_id=tenant, clip_id=made.clip_id)
    assert wait is not None and wait.needs_attention and wait.wait_until is not None
    assert service.clips_needing_attention(tenant_id=tenant) == 1
    used = ca.PostgresClipAvatarStore().blocks_made_today(tenant_id=tenant)
    assert used == 1  # the first attempt paid: it counts
    args = {"tenant_id": tenant, "user_id": world["user"], "clip_id": made.clip_id}
    assert service.retry_block(block_id=block, **args) == block
    assert service.retry_block(block_id=block, **args) == block  # a double tap: one attempt
    with tenant_session(tenant) as session:
        row = session.execute(
            text("SELECT status, revision, failure_detail FROM content_drafts WHERE id = :b"),
            {"b": block},
        ).one()
        charges = session.execute(
            text("SELECT revision, weight FROM creation_charges WHERE draft_id = :b ORDER BY 1"),
            {"b": block},
        ).all()
        jobs = session.scalar(
            text("""
            SELECT count(*) FROM creative_jobs
            WHERE draft_id = :b AND revision = 2 AND status = 'queued'
        """),
            {"b": block},
        )
    assert (row.status, row.revision, row.failure_detail) == ("drafting", 2, None)
    assert [(c.revision, c.weight) for c in charges] == [(1, 0), (2, 0)] and jobs == 1
    # ADR 50 §11 P1: the retry is one more avatar of the day
    assert ca.PostgresClipAvatarStore().blocks_made_today(tenant_id=tenant) == used + 1
    assert service.clips_needing_attention(tenant_id=tenant) == 0
    # it fails again before paying anything: that attempt no longer counts
    _fail_block(tenant, block)
    assert ca.PostgresClipAvatarStore().blocks_made_today(tenant_id=tenant) == used
    _pass(world, made.clip_id)
    remove = {k: v for k, v in args.items()}
    assert service.remove_block(block_id=block, **remove) is True
    assert service.remove_block(block_id=block, **remove) is False
    with tenant_session(tenant) as session:
        removed = session.scalar(
            text("SELECT part_removed_at IS NOT NULL FROM content_drafts WHERE id = :b"),
            {"b": block},
        )
        dirty = session.scalar(
            text("""
            SELECT dirty_version > prepared_version FROM creative_pipeline_runs
            WHERE draft_id = :c AND phase = 'generation'
        """),
            {"c": made.clip_id},
        )
    assert removed and dirty
    wait = service.clip_wait(tenant_id=tenant, clip_id=made.clip_id)
    assert wait is not None and wait.state == "assembling" and not wait.needs_attention


def test_the_owners_72_hours_on_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import timedelta

    world = _first_create(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    t0 = datetime.now(UTC)
    content._clip_avatar_clock = lambda: t0
    made = _create_b(world)
    _fail_block(tenant, made.block_ids[0])
    _pass(world, made.clip_id)
    content._clip_avatar_clock = lambda: t0 + timedelta(hours=72)
    _pass(world, made.clip_id)
    with tenant_session(tenant) as session:
        clip = session.execute(
            text("SELECT status, failure_reason, failure_detail FROM content_drafts WHERE id = :c"),
            {"c": made.clip_id},
        ).one()
        charge = session.scalar(
            text("SELECT status FROM creation_charges WHERE draft_id = :c AND revision = 1"),
            {"c": made.clip_id},
        )
    assert (clip.status, clip.failure_reason) == ("failed", ca.AVATAR_BLOCK_FAILED)
    assert clip.failure_detail == ca.AVATAR_BLOCK_FAILED_TEXT and charge == "refunded"
    assert world["service"].clips_needing_attention(tenant_id=tenant) == 0


def test_the_reaper_never_fails_a_clip_waiting_for_its_avatars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.dispatch import reap_stale_drafts

    world = _first_create(monkeypatch)
    tenant = world["tenant"]
    made = _create_b(world)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET updated_at = now() - interval '3 hours' WHERE id = :c"),
            {"c": made.clip_id},
        )
    reap_stale_drafts(tenant_id=tenant)
    with tenant_session(tenant) as session:
        status = session.scalar(
            text("SELECT status FROM content_drafts WHERE id = :c"), {"c": made.clip_id}
        )
    assert status == "drafting"  # its job is queued: spared, whatever its stamp


def test_the_72_hours_never_fail_a_clip_retried_meanwhile_on_postgres(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.queue_dispatch import CheckpointError

    world = _first_create(monkeypatch)
    tenant, content, service = world["tenant"], world["content"], world["service"]
    made = _create_b(world)
    _fail_block(tenant, made.block_ids[0])
    _pass(world, made.clip_id)
    stale = content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    service.retry_block(
        tenant_id=tenant, user_id=world["user"], clip_id=made.clip_id, block_id=made.block_ids[0]
    )
    with pytest.raises(CheckpointError):
        content._fail_waiting_clip(
            tenant, stale, reason=ca.AVATAR_BLOCK_FAILED, detail=ca.AVATAR_BLOCK_FAILED_TEXT
        )
    with tenant_session(tenant) as session:
        status = session.scalar(
            text("SELECT status FROM content_drafts WHERE id = :c"), {"c": made.clip_id}
        )
    assert status == "drafting"


def test_attention_counts_what_clip_wait_says(monkeypatch: pytest.MonkeyPatch) -> None:
    """`clips_needing_attention` and `ClipWait.needs_attention` agree: a block of a kind
    switched off, and an entry with no block, need the owner too."""
    world = _first_create(monkeypatch)
    tenant, service = world["tenant"], world["service"]
    made = _create_b(world)
    assert service.clips_needing_attention(tenant_id=tenant) == 0
    service._env = {}  # the presenter switched off while the Clip waits
    wait = service.clip_wait(tenant_id=tenant, clip_id=made.clip_id)
    assert wait is not None and wait.needs_attention
    assert service.clips_needing_attention(tenant_id=tenant) == 1
    service._env = {ca.PRESENTER_SWITCH: "on"}
    with tenant_session(tenant) as session:  # the plan's slot has no block any more
        session.execute(
            text("UPDATE content_drafts SET part_index = 6 WHERE id = :b"),
            {"b": made.block_ids[0]},
        )
    wait = service.clip_wait(tenant_id=tenant, clip_id=made.clip_id)
    assert wait is not None and wait.needs_attention
    assert service.clips_needing_attention(tenant_id=tenant) == 1


# -- m-25420979: one vista previa per avatar ----------------------------------------------


def _previews(world: dict[str, Any]) -> int:
    ledger = world["content"].creations
    return ledger.balance(tenant_id=world["tenant"], brand_id=world["brand"]).previews_used


def test_the_first_create_takes_one_preview_per_avatar_all_or_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_creative.creations import CreationPrice

    from qualify_api.creative.creations import NotEnoughCreations

    world = _first_create(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    key = uuid4()
    made = _create_b(world, request_key=key)
    assert _create_b(world, request_key=key) == made
    assert _previews(world) == 1
    ledger = world["content"].creations
    left = ledger.balance(tenant_id=tenant, brand_id=brand).previews_left
    ledger.charge(
        tenant_id=tenant,
        brand_id=brand,
        draft_id=made.clip_id,
        revision=2,
        price=CreationPrice("generated_video", 0, videos=left),
    )
    drafts = _count(tenant, "SELECT count(*) FROM content_drafts")
    jobs = _count(tenant, "SELECT count(*) FROM creative_jobs")
    with pytest.raises(NotEnoughCreations) as short:
        _create_b(world)
    assert (short.value.previews, short.value.previews_left) == (1, 0)
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == drafts
    assert _count(tenant, "SELECT count(*) FROM creative_jobs") == jobs


def test_a_block_that_fails_gives_its_preview_back_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _first_create(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    (block,) = _create_b(world).block_ids
    assert _previews(world) == 1
    _fail_block(tenant, block)
    for _ in range(2):
        content._refund_if_not_delivered(tenant_id=tenant, draft_id=block, revision=1)
    assert _previews(world) == 0


def test_a_block_that_kept_its_version_pays_its_seconds_on_that_versions_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The new attempt did not come out: it gave its vista previa back, and the block shows
    the version before. Its seconds are charged on THAT revision's row, never skipped on
    the refunded one (no video for free)."""
    from decimal import Decimal

    from qualify_api.creative.media import MediaWrite
    from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX, VariantWrite

    world = _first_create(monkeypatch)
    tenant, brand, content = world["tenant"], world["brand"], world["content"]
    made = _create_b(world)
    (block,) = made.block_ids
    repo, ledger = content.repository, content.creations
    key = f"t/{tenant}/generated/{block}/r1/video.mp4"
    variant = VariantWrite(
        ordinal=0,
        copy={"hook": "", "caption": "Hola", "script": ""},
        fidelity={"passed": True, "hard_failures": []},
        model_id="none",
        model_revision=None,
    )
    media = MediaWrite(
        position=0,
        media_type="video",
        media_url=key,
        object_key=key,
        width=480,
        height=854,
        aspect_ratio="9:16",
        model_id="omnihuman-1.5",
        provider="omnihuman",
        ai_generated=True,
        params={"duration_seconds": 4.2},
    )

    def finish(**kw: Any) -> None:
        repo.finish_generation(
            tenant_id=tenant,
            draft_id=block,
            brand_id=brand,
            new_status="generated",
            failure_reason=None,
            usage=(),
            spent_usd=Decimal(0),
            **kw,
        )

    finish(variants=(variant,), media=(media,))
    repo.bump_revision(tenant_id=tenant, draft_id=block)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'drafting' WHERE id = :b"), {"b": block}
        )
    ledger.charge(
        tenant_id=tenant,
        brand_id=brand,
        draft_id=block,
        revision=2,
        price=weight_for(
            repo.get_brief(
                tenant_id=tenant,
                brief_id=repo.get_draft(tenant_id=tenant, draft_id=block).brief_id,
            )
        ),
    )
    finish(variants=(), failure_detail=f"{KEPT_PREVIOUS_PREFIX} no salió.")
    content._refund_if_not_delivered(tenant_id=tenant, draft_id=block, revision=2)
    assert _previews(world) == 1  # the delivered version's; the failed attempt's is back

    clip_brief = _clip(brand, tenant)
    segment = SourceSegment(key=key, start_s=0, end_s=4.2, speed=1)
    clip_brief = clip_brief.model_copy(
        update={"media": clip_brief.media.model_copy(update={"segments": (segment,)})}
    )
    store = ca.PostgresClipAvatarStore()

    def charges() -> tuple[Any, ...]:
        return ca.clip_block_charges(
            tenant_id=tenant,
            clip_id=made.clip_id,
            brief=clip_brief,
            sources=lambda keys: store.generated_sources(tenant_id=tenant, keys=keys),
        )

    (charge,) = charges()
    assert (charge.revision, charge.seconds) == (1, 5)
    assert ledger.charged_videos_many(tenant_id=tenant, brand_id=brand, charges=(charge,)) == [
        charge
    ]
    assert charges() == ()  # once


# -- m-25420979: «Cancelar» a Clip of avatars --------------------------------------------


def _take_in_blocks(world: dict[str, Any], clip: UUID) -> None:
    """The Clip's pass once no block holds it: a brief without the plan, still queued."""
    content, tenant = world["content"], world["tenant"]
    record = content.repository.get_draft(tenant_id=tenant, draft_id=clip)
    brief = content.repository.get_brief(tenant_id=tenant, brief_id=record.brief_id)
    content._clip_plan_ready(tenant, record, brief)


def _block_made(world: dict[str, Any], block: UUID, seconds: float = 3.6) -> None:
    tenant = world["tenant"]
    key = f"t/{tenant}/generated/{block}/r1/video.mp4"
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :b"), {"b": block}
        )
        session.add(
            orm.ImageAsset(
                tenant_id=tenant,
                draft_id=block,
                media_url=key,
                object_key=key,
                media_type="video",
                provider="omnihuman",
                model_id="omnihuman-1.5",
                params={"duration_seconds": seconds},
            )
        )


def _rows(tenant: UUID, draft: UUID) -> list[tuple[str, str | None]]:
    with tenant_session(tenant) as session:
        return [
            (row.status, row.refund_reason)
            for row in session.execute(
                text(
                    "SELECT status, refund_reason FROM creation_charges "
                    "WHERE draft_id = :d ORDER BY revision"
                ),
                {"d": draft},
            )
        ]


def _assert_not_cancellable(world: dict[str, Any], made: ca.ClipWithBlocks) -> None:
    from qualify_api.creative.queue_visibility import (
        QueueCancellationUnavailable,
        cancel_queued,
        queue_status,
    )

    tenant = world["tenant"]
    status = queue_status(tenant_id=tenant, draft_id=made.clip_id, load={})
    assert status.queued and not status.can_cancel
    with pytest.raises(QueueCancellationUnavailable):
        cancel_queued(tenant_id=tenant, draft_id=made.clip_id)
    assert _rows(tenant, made.clip_id) == [("charged", None)]
    assert _rows(tenant, made.block_ids[0]) == [("charged", None)]


def test_a_clip_with_an_avatar_already_made_cannot_be_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _first_create(monkeypatch)
    made = _create_b(world)
    _block_made(world, made.block_ids[0])
    _take_in_blocks(world, made.clip_id)
    _assert_not_cancellable(world, made)


def test_an_avatar_made_and_then_removed_still_refuses_the_cancel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _first_create(monkeypatch)
    made = _create_b(world)
    _block_made(world, made.block_ids[0])
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text(
                "UPDATE content_drafts SET part_removed_at = now(), part_removed_by = :u "
                "WHERE id = :b"
            ),
            {"b": made.block_ids[0], "u": world["user"]},
        )
    _take_in_blocks(world, made.clip_id)
    _assert_not_cancellable(world, made)


def _removed_earlier(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], ca.ClipWithBlocks]:
    """Marked removed while never sent and still charged: as `remove_block` left it before
    m-25434848."""
    world = _first_create(monkeypatch)
    made = _create_b(world)
    assert world["content"].repository.mark_part_removed(
        tenant_id=world["tenant"], draft_id=made.block_ids[0], user_id=world["user"]
    )
    _take_in_blocks(world, made.clip_id)
    return world, made


def test_cancelling_before_any_avatar_was_sent_gives_every_preview_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.queue_visibility import cancel_queued, queue_status

    world, made = _removed_earlier(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    assert queue_status(tenant_id=tenant, draft_id=made.clip_id, load={}).can_cancel
    assert cancel_queued(tenant_id=tenant, draft_id=made.clip_id)
    assert _rows(tenant, block) == [("refunded", "queue_cancelled")]
    assert _previews(world) == 0
    jobs = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND status = 'queued'"
    assert _count(tenant, jobs, d=block) == 0
    status = queue_status(tenant_id=tenant, draft_id=made.clip_id, load={})
    assert (status.cancelled, status.refunded_previews) == (True, 1)


def test_cancelling_after_a_failed_avatar_was_removed_reads_nothing_more_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.queue_visibility import cancel_queued, queue_status

    world = _first_create(monkeypatch)
    tenant = world["tenant"]
    made = _create_b(world)
    (block,) = made.block_ids
    _fail_block(tenant, block)
    world["content"]._refund_if_not_delivered(tenant_id=tenant, draft_id=block, revision=1)
    assert world["service"].remove_block(
        tenant_id=tenant, user_id=world["user"], clip_id=made.clip_id, block_id=block
    )
    _take_in_blocks(world, made.clip_id)
    assert cancel_queued(tenant_id=tenant, draft_id=made.clip_id)
    assert _rows(tenant, block) == [("refunded", "provider_error")]
    assert _previews(world) == 0
    # the screen says «Cancelamos tu video.», never that a creation came back
    status = queue_status(tenant_id=tenant, draft_id=made.clip_id, load={})
    assert (status.cancelled, status.refunded_previews) == (True, 0)


def test_a_preview_given_back_before_the_cancel_is_not_counted_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.creations import refund_in_session
    from qualify_api.creative.queue_visibility import cancel_queued, queue_status

    world, made = _removed_unsent(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    with tenant_session(tenant) as session:  # given back when it was taken out
        assert refund_in_session(session, ((block, 1),), "removed_before_sent") == 1
    assert cancel_queued(tenant_id=tenant, draft_id=made.clip_id)
    assert _rows(tenant, block) == [("refunded", "removed_before_sent")]
    status = queue_status(tenant_id=tenant, draft_id=made.clip_id, load={})
    assert (status.cancelled, status.refunded_previews) == (True, 0)


def _at_once(*calls: Any) -> list[Any]:
    barrier = threading.Barrier(len(calls))

    def run(call: Any) -> Any:
        barrier.wait(timeout=10)
        try:
            return call()
        except Exception as exc:  # the loser of a race is refused, never half done
            return exc

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def _reversed(tenant: UUID) -> list[tuple[int, int]]:
    with tenant_session(tenant) as session:
        return [
            (row.units, row.reversed_units)
            for row in session.execute(
                text(
                    "SELECT units, reversed_units FROM creation_allocations "
                    "WHERE dimension = 'previews'"
                )
            )
        ]


def test_two_cancels_at_once_give_the_preview_back_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.queue_visibility import QueueCancellationUnavailable, cancel_queued

    world, made = _removed_earlier(monkeypatch)
    tenant = world["tenant"]

    def tap() -> bool:
        return cancel_queued(tenant_id=tenant, draft_id=made.clip_id)

    results = _at_once(tap, tap)
    assert results.count(True) == 1
    assert all(r in (True, False) or isinstance(r, QueueCancellationUnavailable) for r in results)
    assert _previews(world) == 0 and _reversed(tenant) == [(1, 1)]


def test_the_block_and_its_clip_failing_at_once_give_the_preview_back_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _first_create(monkeypatch)
    tenant, content = world["tenant"], world["content"]
    made = _create_b(world)
    (block,) = made.block_ids
    _fail_block(tenant, block)
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE content_drafts SET status = 'failed', failure_reason = 'render_error' "
                "WHERE id = :c"
            ),
            {"c": made.clip_id},
        )
    clip = content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    results = _at_once(
        lambda: content._refund_if_not_delivered(tenant_id=tenant, draft_id=block, revision=1),
        lambda: content._give_back_previews_of_failed_clip(tenant, clip),
    )
    assert results == [None, None]
    assert _previews(world) == 0 and _reversed(tenant) == [(1, 1)]


def test_a_clip_of_character_scenes_cancels_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    """The avatar rule leaves the scenes' alone: a made scene keeps its vista previa."""
    from qualify_creative.creations import character_scene_price
    from qualify_shared.db.session import tenant_unit_of_work

    from qualify_api.creative import character_scene as cs
    from qualify_api.creative.queue_visibility import cancel_queued, queue_status

    from .test_character_scene_db import _clip as scene_clip
    from .test_character_scene_db import _item as scene_item

    world = _first_create(monkeypatch)
    tenant, brand, content = world["tenant"], world["brand"], world["content"]
    repo, ledger = content.repository, content.creations
    item = scene_item(tenant, 0.0)
    clip_brief = scene_clip(brand, tenant, item)
    common = {
        "tenant_id": tenant,
        "user_id": world["user"],
        "voice_profile_version": 1,
        "pipeline_version": "creative-v1",
    }
    clip = repo.insert_brief_and_draft(brief=clip_brief, **common)
    scene = repo.insert_brief_and_draft(
        brief=cs.scene_brief(clip_brief, item), parent_draft_id=clip, part_index=1, **common
    )
    for draft, price in ((clip, weight_for(clip_brief)), (scene, character_scene_price(5))):
        ledger.charge(tenant_id=tenant, brand_id=brand, draft_id=draft, revision=1, price=price)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :s"), {"s": scene}
        )
    with tenant_unit_of_work(tenant):
        content.dispatcher.dispatch_generation(tenant_id=tenant, draft_id=clip)
    assert queue_status(tenant_id=tenant, draft_id=clip, load={}).can_cancel
    assert cancel_queued(tenant_id=tenant, draft_id=clip)
    assert _rows(tenant, clip) == [("refunded", "queue_cancelled")]
    assert _rows(tenant, scene) == [("charged", None)]


def test_seconds_charged_on_a_later_revision_are_never_charged_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The block shows its first version and its seconds are on revision 2's row."""
    from qualify_api.creative.creations import VideoCharge

    world = _first_create(monkeypatch)
    tenant, brand, content = world["tenant"], world["brand"], world["content"]
    made = _create_b(world)
    (block,) = made.block_ids
    _block_made(world, block)
    content.creations.charged_videos_many(
        tenant_id=tenant, brand_id=brand, charges=(VideoCharge(block, 2, 1, 5),)
    )
    key = f"t/{tenant}/generated/{block}/r1/video.mp4"
    clip_brief = _clip(brand, tenant)
    segment = SourceSegment(key=key, start_s=0, end_s=3.6, speed=1)
    clip_brief = clip_brief.model_copy(
        update={"media": clip_brief.media.model_copy(update={"segments": (segment,)})}
    )
    store = ca.PostgresClipAvatarStore()
    assert (
        ca.clip_block_charges(
            tenant_id=tenant,
            clip_id=made.clip_id,
            brief=clip_brief,
            sources=lambda keys: store.generated_sources(tenant_id=tenant, keys=keys),
        )
        == ()
    )


@pytest.mark.parametrize("retry_ends", ["expired", "switched off before it was sent"])
def test_a_delivered_take_still_charged_refuses_the_cancel(
    monkeypatch: pytest.MonkeyPatch, retry_ends: str
) -> None:
    """Delivered and refused for its length, then «Intentar de nuevo» ends with nothing
    and the avatar is removed: the first take keeps its vista previa."""
    from qualify_api.creative.queue_visibility import (
        QueueCancellationUnavailable,
        cancel_queued,
        queue_status,
    )

    world = _first_create(monkeypatch)
    tenant, service = world["tenant"], world["service"]
    made = _create_b(world)
    (block,) = made.block_ids
    _block_made(world, block, seconds=100)
    _pass(world, made.clip_id)  # too long with the owner's media: the Clip refuses it
    args = {"tenant_id": tenant, "user_id": world["user"], "clip_id": made.clip_id}
    assert service.retry_block(block_id=block, **args) == block
    if retry_ends == "expired":
        _fail_block(tenant, block)
        world["content"]._refund_if_not_delivered(tenant_id=tenant, draft_id=block, revision=2)
        assert service.remove_block(block_id=block, **args)
    else:
        assert ca.ClipAvatarService(world["content"], env={}).remove_block(block_id=block, **args)
    _take_in_blocks(world, made.clip_id)

    status = queue_status(tenant_id=tenant, draft_id=made.clip_id, load={})
    assert status.queued and not status.can_cancel
    with pytest.raises(QueueCancellationUnavailable):
        cancel_queued(tenant_id=tenant, draft_id=made.clip_id)
    assert _rows(tenant, block)[0] == ("charged", None)
    assert _rows(tenant, made.clip_id) == [("charged", None)]


def _waiting(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], ca.ClipWithBlocks]:
    """A Clip waiting for its one avatar, the avatar's kind switched off since."""
    world = _first_create(monkeypatch)
    made = _create_b(world)
    world["off"] = ca.ClipAvatarService(world["content"], env={})
    return world, made


def _remove(world: dict[str, Any], made: ca.ClipWithBlocks, index: int = 0) -> bool:
    return world["off"].remove_block(
        tenant_id=world["tenant"],
        user_id=world["user"],
        clip_id=made.clip_id,
        block_id=made.block_ids[index],
    )


def _sql(tenant: UUID, sql: str, **params: Any) -> None:
    with tenant_session(tenant) as session:
        session.execute(text(sql), params)


def _block_state(tenant: UUID, block: UUID) -> tuple[bool, str, list[str]]:
    """(removed, status, its jobs' statuses)."""
    with tenant_session(tenant) as session:
        row = session.execute(
            text(
                "SELECT part_removed_at IS NOT NULL AS removed, status "
                "FROM content_drafts WHERE id = :b"
            ),
            {"b": block},
        ).one()
        jobs = session.scalars(
            text("SELECT status FROM creative_jobs WHERE draft_id = :b"), {"b": block}
        ).all()
    return bool(row.removed), str(row.status), list(jobs)


_STEP_SQL = (
    "INSERT INTO creative_pipeline_steps "
    "(tenant_id, draft_id, revision, phase, step, request, result, error) "
    "SELECT tenant_id, id, revision, 'generation', {step}, '{{}}'::jsonb, {result}, {error} "
    "FROM content_drafts WHERE id = :b"
)
_LEASE_SQL = (
    "UPDATE creative_pipeline_runs SET lease_until = now() {sign} interval '5 minutes' "
    "WHERE draft_id = :b"
)
_JOB_SQL = "UPDATE creative_jobs SET {set} WHERE draft_id = :b"


@pytest.mark.parametrize(
    "before",
    [
        pytest.param([], id="not prepared, queued"),
        pytest.param([_LEASE_SQL.format(sign="-")], id="expired preparation turn"),
        pytest.param(
            [
                _STEP_SQL.format(step=0, result="'{}'::jsonb", error="NULL"),
                _STEP_SQL.format(step=1, result="'{}'::jsonb", error="NULL"),
            ],
            id="presenter and voice paid, video never asked for",
        ),
    ],
)
def test_removing_a_never_sent_avatar_gives_its_preview_back(
    monkeypatch: pytest.MonkeyPatch, before: list[str]
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    for sql in before:
        _sql(tenant, sql, b=block)
    assert _previews(world) == 1
    assert _remove(world, made) is True
    assert _remove(world, made) is False
    assert _rows(tenant, block) == [("refunded", "removed_before_sent")]
    assert _previews(world) == 0 and _reversed(tenant) == [(1, 1)]
    assert _block_state(tenant, block) == (True, "failed", ["cancelled"])
    assert (
        _count(
            tenant,
            "SELECT count(*) FROM creative_pipeline_runs "
            "WHERE draft_id = :b AND dirty_version > prepared_version",
            b=block,
        )
        == 0
    )
    assert _rows(tenant, made.clip_id) == [("charged", None)]


@pytest.mark.parametrize(
    "taken",
    [
        pytest.param(_LEASE_SQL.format(sign="+"), id="live preparation turn"),
        pytest.param(None, id="claimed"),
        pytest.param(
            _JOB_SQL.format(set="status = 'submitted', vendor_task_id = 'task-1'"),
            id="submitted",
        ),
        pytest.param(_JOB_SQL.format(set="vendor_task_id = 'task-1'"), id="queued again"),
        pytest.param(_STEP_SQL.format(step=0, result="NULL", error="'in_flight'"), id="in flight"),
        pytest.param(
            _STEP_SQL.format(step=0, result="NULL", error="'submission_uncertain'"),
            id="in doubt",
        ),
        pytest.param(
            "INSERT INTO creative_vendor_tasks "
            "(tenant_id, draft_id, revision, slot, provider, model_id, vendor_task_id) "
            "SELECT tenant_id, id, revision, 'video', 'omnihuman', 'omnihuman-1.5', 'task-1' "
            "FROM content_drafts WHERE id = :b",
            id="vendor task",
        ),
    ],
)
def test_removing_a_taken_avatar_only_marks_it(
    monkeypatch: pytest.MonkeyPatch, taken: str | None
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    held = None
    if taken is None:
        held = _take(tenant, block)  # claimed as the worker claims it
    else:
        _sql(tenant, taken, b=block)
    before = _block_state(tenant, block)
    assert _remove(world, made) is True
    assert _block_state(tenant, block) == (True, "drafting", before[2])
    assert _rows(tenant, block) == [("charged", None)] and _previews(world) == 1
    if held is not None:
        _let_go(tenant, *held)


def test_a_taken_avatar_that_then_fails_gives_its_own_preview_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    held = _take(tenant, block)
    assert _remove(world, made) is True
    _fail_block(tenant, block)
    world["content"]._refund_if_not_delivered(tenant_id=tenant, draft_id=block, revision=1)
    assert _previews(world) == 0 and _reversed(tenant) == [(1, 1)]
    _let_go(tenant, *held)


def test_removing_a_made_avatar_keeps_its_preview_used(monkeypatch: pytest.MonkeyPatch) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    _block_made(world, block)
    assert _remove(world, made) is True
    assert _rows(tenant, block) == [("charged", None)] and _previews(world) == 1


def _claim(session: Any, job: Any) -> Any:
    return q.claim_job(
        session,
        job_id=job.id,
        vendor_model=job.vendor_model,
        size=1000,
        worker_id="remove-race",
        lease=timedelta(minutes=5),
        now=datetime.now(UTC) + timedelta(minutes=1),
    )


def _due_job(tenant: UUID, block: UUID) -> Any:
    _sql(tenant, _JOB_SQL.format(set="not_before = now()"), b=block)
    with tenant_session(tenant) as session:
        return session.execute(
            text("SELECT id, vendor_model FROM creative_jobs WHERE draft_id = :b"), {"b": block}
        ).one()


def _take(tenant: UUID, block: UUID) -> tuple[Any, Any]:
    """The block's job claimed as the worker claims it: (job, claim)."""
    job = _due_job(tenant, block)
    with creative_worker_session() as session:
        claim = _claim(session, job)
    assert claim is not None
    return job, claim


def _let_go(tenant: UUID, job: Any, claim: Any) -> None:
    """Settle the claimed job and free its slot, so no test leaves the pool fuller."""
    with tenant_session(tenant) as session:
        q.settle_job(
            session,
            job_id=job.id,
            claim_token=claim.claim_token,
            status=q.FAILED,
            now=datetime.now(UTC),
        )
    with creative_worker_session() as session:
        q.release_slot(session, job_id=job.id, now=datetime.now(UTC))


def test_a_claim_that_holds_the_job_wins_over_the_removal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    job = _due_job(tenant, block)
    with creative_worker_session() as session:
        claim = _claim(session, job)
        assert claim is not None
        # the claim is not committed yet: busy, refused, nothing written
        with pytest.raises(ca.ClipAvatarRefused) as busy:
            _remove(world, made)
        assert busy.value.code == "busy"
        assert busy.value.owner_message == (
            "No pudimos hacerlo ahora. Inténtalo de nuevo en un momento."
        )
        assert _block_state(tenant, block) == (False, "drafting", ["queued"])
        assert _rows(tenant, block) == [("charged", None)]
    # committed: the job is taken, so the avatar is only marked
    assert _remove(world, made) is True
    assert _block_state(tenant, block) == (True, "drafting", ["claimed"])
    assert _rows(tenant, block) == [("charged", None)]
    _let_go(tenant, job, claim)


def test_a_removal_that_holds_the_job_wins_over_the_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    job = _due_job(tenant, block)
    real = unsent.refund_in_session
    during: list[Any] = []

    def claim_elsewhere() -> Any:
        with creative_worker_session() as session:
            return _claim(session, job)

    def racing(*args: Any) -> int:
        # the removal holds its locks and has not committed: another connection claims
        with ThreadPoolExecutor(1) as pool:
            during.append(pool.submit(claim_elsewhere).result(timeout=30))
        return real(*args)

    monkeypatch.setattr(unsent, "refund_in_session", racing)
    # a full pool would refuse the claim too: there must be room for it
    with creative_worker_session() as session:
        free = session.scalar(
            text(
                "SELECT count(*) FROM vendor_slots "
                "WHERE vendor_model = :pool AND holder_job_id IS NULL"
            ),
            {"pool": job.vendor_model},
        )
    assert free
    assert _remove(world, made) is True
    assert during == [None] and claim_elsewhere() is None
    assert _block_state(tenant, block) == (True, "failed", ["cancelled"])
    assert _previews(world) == 0


def test_a_preparation_row_held_elsewhere_refuses_with_nothing_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    with tenant_session(tenant) as session:
        session.execute(
            text("SELECT 1 FROM creative_pipeline_runs WHERE draft_id = :b FOR UPDATE"),
            {"b": block},
        )
        with pytest.raises(ca.ClipAvatarRefused) as busy:
            _remove(world, made)
        assert busy.value.code == "busy"
    assert _block_state(tenant, block) == (False, "drafting", ["queued"])
    assert _rows(tenant, block) == [("charged", None)]


def test_two_removals_at_once_give_the_preview_back_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _waiting(monkeypatch)
    tenant = world["tenant"]
    results = _at_once(lambda: _remove(world, made), lambda: _remove(world, made))
    assert sorted(results) == [False, True]
    assert _previews(world) == 0 and _reversed(tenant) == [(1, 1)]


def test_removing_an_unsent_retry_gives_back_only_that_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, service, (block,) = world["tenant"], world["service"], made.block_ids
    _block_made(world, block, seconds=100)
    _pass(world, made.clip_id)  # delivered, and the Clip refuses it as too long
    assert (
        service.retry_block(
            tenant_id=tenant, user_id=world["user"], clip_id=made.clip_id, block_id=block
        )
        == block
    )
    assert _remove(world, made) is True
    assert _rows(tenant, block) == [("charged", None), ("refunded", "removed_before_sent")]
    assert _previews(world) == 1


def test_removing_one_of_two_avatars_leaves_the_other(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _first_create(monkeypatch)
    made = world["service"].create_clip_with_blocks(
        tenant_id=world["tenant"],
        brand_id=world["brand"],
        user_id=world["user"],
        brief=_clip(world["brand"], world["tenant"]),
        blocks=[ca.ClipAvatarPlacement(block=_request(), at=at) for at in (0, 1)],
    )
    world["off"] = ca.ClipAvatarService(world["content"], env={})
    tenant, (first, second) = world["tenant"], made.block_ids
    assert _remove(world, made) is True
    assert _rows(tenant, first) == [("refunded", "removed_before_sent")]
    assert _rows(tenant, second) == [("charged", None)]
    assert _block_state(tenant, second) == (False, "drafting", ["queued"])
    assert _previews(world) == 1


def test_another_business_cannot_remove_or_lock_an_avatar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    other, _brand, user = _business(monkeypatch)
    with pytest.raises(UnknownDraft):
        world["off"].remove_block(
            tenant_id=other, user_id=user, clip_id=made.clip_id, block_id=block
        )
    with tenant_session(other) as session:
        assert unsent.lock_unsent(session, clip_id=made.clip_id, block_id=block) is None
    assert _block_state(tenant, block) == (False, "drafting", ["queued"])
    assert _rows(tenant, block) == [("charged", None)]


@pytest.mark.parametrize("held", ["block", "clip"])
def test_a_draft_held_elsewhere_refuses_instead_of_waiting(
    monkeypatch: pytest.MonkeyPatch, held: str
) -> None:
    """The crossed order: the removal holds the Clip's run while another session holds a
    draft (as a block that fails does) and then writes that run. It must not wait."""
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    target = block if held == "block" else made.clip_id
    monkeypatch.setattr(unsent, "BUSY_TRIES", 1)
    real = unsent.lock_unsent
    crossing: list[Any] = []
    with ThreadPoolExecutor(1) as holder:
        other = tenant_session(tenant)

        def take() -> Any:
            session = other.__enter__()
            session.execute(
                text("SELECT 1 FROM content_drafts WHERE id = :d FOR NO KEY UPDATE"),
                {"d": target},
            )
            return session

        def write_the_run(session: Any) -> None:
            mark_parent_dirty(session, block)  # waits for the run the removal holds
            other.__exit__(None, None, None)

        def crossed(session: Any, **kw: Any) -> int | None:
            revision = real(session, **kw)
            taken = holder.submit(take).result(timeout=30)
            crossing.append(holder.submit(write_the_run, taken))
            return revision

        monkeypatch.setattr(unsent, "lock_unsent", crossed)
        with pytest.raises(ca.ClipAvatarRefused) as busy:
            _remove(world, made)
        assert busy.value.code == "busy"
        assert crossing[0].result(timeout=30) is None
    assert _block_state(tenant, block) == (False, "drafting", ["queued"])
    assert _rows(tenant, block) == [("charged", None)]
    monkeypatch.setattr(unsent, "lock_unsent", real)
    assert _remove(world, made) is True
    assert _previews(world) == 0 and _reversed(tenant) == [(1, 1)]


def test_cancelling_after_a_removal_gives_nothing_back_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.queue_visibility import cancel_queued, queue_status

    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    assert _remove(world, made) is True
    _take_in_blocks(world, made.clip_id)
    assert cancel_queued(tenant_id=tenant, draft_id=made.clip_id)
    assert _rows(tenant, block) == [("refunded", "removed_before_sent")]
    assert _rows(tenant, made.clip_id) == [("refunded", "queue_cancelled")]
    assert _previews(world) == 0 and _reversed(tenant) == [(1, 1)]
    status = queue_status(tenant_id=tenant, draft_id=made.clip_id, load={})
    assert (status.cancelled, status.refunded_previews) == (True, 0)


def test_a_cancel_during_a_removal_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from qualify_api.creative.queue_visibility import QueueCancellationUnavailable, cancel_queued

    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    real = unsent.refund_in_session
    refused: list[Any] = []

    def racing(*args: Any) -> int:
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(cancel_queued, tenant_id=tenant, draft_id=made.clip_id)
            refused.append(future.exception(timeout=30))
        return real(*args)

    monkeypatch.setattr(unsent, "refund_in_session", racing)
    assert _remove(world, made) is True
    assert isinstance(refused[0], QueueCancellationUnavailable)
    assert _rows(tenant, block) == [("refunded", "removed_before_sent")]
    assert _rows(tenant, made.clip_id) == [("charged", None)]
    assert _previews(world) == 0 and _reversed(tenant) == [(1, 1)]


def test_a_removal_during_a_cancel_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from qualify_api.creative import queue_visibility as qv

    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    real = qv._cancel_scope
    refused: list[Any] = []

    def racing(*args: Any) -> Any:
        with ThreadPoolExecutor(1) as pool:
            refused.append(pool.submit(_remove, world, made).exception(timeout=30))
        return real(*args)

    monkeypatch.setattr(qv, "_cancel_scope", racing)
    with pytest.raises(qv.QueueCancellationUnavailable):
        qv.cancel_queued(tenant_id=tenant, draft_id=made.clip_id)
    assert isinstance(refused[0], ca.ClipAvatarRefused) and refused[0].code == "busy"
    assert _block_state(tenant, block) == (False, "drafting", ["queued"])
    assert _rows(tenant, block) == [("charged", None)]


def _fail_the_clip(world: dict[str, Any], clip: UUID) -> None:
    world["content"].repository.update_status(
        tenant_id=world["tenant"],
        draft_id=clip,
        new_status="failed",
        failure_reason="render_error",
    )


def test_the_clip_failing_during_a_removal_gives_the_preview_back_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    real = unsent.refund_in_session
    failing: list[Any] = []
    with ThreadPoolExecutor(1) as pool:

        def racing(*args: Any) -> int:
            # not waited for here: it needs the Clip the removal holds
            failing.append(pool.submit(_fail_the_clip, world, made.clip_id))
            return real(*args)

        monkeypatch.setattr(unsent, "refund_in_session", racing)
        assert _remove(world, made) is True
        assert failing[0].result(timeout=30) is None
    assert _rows(tenant, block) == [("refunded", "removed_before_sent")]
    assert _rows(tenant, made.clip_id) == [("refunded", "render_error")]
    assert _previews(world) == 0 and _reversed(tenant) == [(1, 1)]


def test_removing_after_the_clip_failed_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, made = _waiting(monkeypatch)
    tenant, (block,) = world["tenant"], made.block_ids
    _fail_the_clip(world, made.clip_id)
    with pytest.raises(ca.ClipAvatarRefused) as refused:
        _remove(world, made)
    assert refused.value.code == "clip_not_waiting"
    assert _rows(tenant, block) == [("refunded", "render_error")]
    assert _reversed(tenant) == [(1, 1)]
