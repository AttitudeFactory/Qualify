"""m-25406928 against Postgres: «Cancelar» over a new version of a piece that already had a
good one gives that version back instead of failing the piece. Real service, ledger, queue
and RLS; no vendor is called and no worker runs."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.enums import AdImageMode, ContentFormat, ContentKind
from qualify_creative.schemas import CarouselSlide, ContentBrief
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import job_queue as q
from qualify_api.creative import models as orm
from qualify_api.creative import versions
from qualify_api.creative.clip_avatar import ClipAvatarService
from qualify_api.creative.creations import PostgresCreationsLedger
from qualify_api.creative.queue_visibility import (
    QueueCancellationUnavailable,
    QueueStatus,
    cancel_queued,
    queue_status,
)

from .test_clip_ai_parts_db import _clip, _world

pytestmark = pytest.mark.db

_KINDS = ("clip", "avatar_video", "static_flyer", "carousel")


def _brief(world: dict[str, Any], kind: str) -> ContentBrief:
    brief = _clip(world["brand"], world["tenant"])
    if kind == "clip":  # a Clip of the owner's own video, with no AI part
        media = brief.media.model_copy(
            update={"segments": brief.media.segments[:1], "ai_parts": ()}
        )
        return brief.model_copy(update={"media": media})
    update: dict[str, Any] = {
        "kind": ContentKind(kind),
        "format": ContentFormat.FEED_4_5,
        "media": type(brief.media)(),
    }
    if kind == "avatar_video":
        update["format"] = ContentFormat.REELS_9_16
        update["media"] = type(brief.media)(
            voice_id="v1", avatar_look_id="look-1", duration_seconds=5
        )
    if kind == "carousel":
        slides = (CarouselSlide(source="generated"), CarouselSlide(source="generated"))
        update["media"] = type(brief.media)(slides=slides)
    return ContentBrief.model_validate({**brief.model_dump(), **update})


def _scalar(tenant: UUID, sql: str, **params: Any) -> Any:
    with tenant_session(tenant) as session:
        return session.execute(text(sql), params).scalar()


def _rows(tenant: UUID, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    with tenant_session(tenant) as session:
        return [tuple(row) for row in session.execute(text(sql), params).all()]


def _state(tenant: UUID, draft: UUID) -> tuple[Any, ...]:
    """Everything a cancel may write."""
    return (
        *_rows(
            tenant,
            "SELECT status, revision, brief_id, failure_reason, active_version_id "
            "FROM content_drafts WHERE id = :d",
            d=draft,
        ),
        *_rows(
            tenant, "SELECT id, status FROM creative_jobs WHERE draft_id=:d ORDER BY id", d=draft
        ),
        *_rows(
            tenant,
            "SELECT revision, status, refunded_at FROM creation_charges "
            "WHERE draft_id = :d ORDER BY revision",
            d=draft,
        ),
    )


def _generated(tenant: UUID, draft: UUID, kind: str) -> UUID:
    """The generation came out, as the worker leaves it: a copy, a file, a saved version."""
    variant = uuid4()
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :d"), {"d": draft}
        )
        session.add(
            orm.CopyVariant(
                id=variant,
                tenant_id=tenant,
                draft_id=draft,
                ordinal=1,
                copy={"hook": "Hola", "caption": "Arepa", "cta": "Pide", "hashtags": []},
                fidelity={"passed": True, "failures": []},
                model_id="fake",
            )
        )
        video = kind in ("clip", "avatar_video")
        key = f"t/{tenant}/generated/{draft}/r1/file.{'mp4' if video else 'jpg'}"
        session.add(
            orm.ImageAsset(
                tenant_id=tenant,
                draft_id=draft,
                media_url=key,
                object_key=key,
                media_type="video" if video else "image",
                model_id="fake",
                params={},
            )
        )
        session.flush()
        record = session.get(orm.ContentDraft, draft)
        record.status = "generated"
        versions.snapshot_current(session, record)
    return variant


def _piece(monkeypatch: pytest.MonkeyPatch, kind: str) -> tuple[dict[str, Any], UUID, UUID]:
    world = _world(monkeypatch)
    content = world["content"] = world["service"]._content  # noqa: SLF001
    draft = content.create_draft(
        tenant_id=world["tenant"],
        brand_id=world["brand"],
        user_id=world["user"],
        brief=_brief(world, kind),
    )
    return world, draft, _generated(world["tenant"], draft, kind)


def _another(world: dict[str, Any], draft: UUID) -> None:
    """«Pedir otra versión»."""
    world["content"].reject(
        tenant_id=world["tenant"],
        draft_id=draft,
        reason="otra",
        user_id=world["user"],
        regenerate=True,
    )


def _status(tenant: UUID, draft: UUID) -> Any:
    return queue_status(tenant_id=tenant, draft_id=draft, load={})


def _charged(tenant: UUID, draft: UUID) -> list[tuple[Any, ...]]:
    sql = "SELECT revision, status FROM creation_charges WHERE draft_id = :d ORDER BY revision"
    return _rows(tenant, sql, d=draft)


def _assert_version_back(tenant: UUID, draft: UUID) -> None:
    status, revision, brief_id, failure, version = _state(tenant, draft)[0]
    assert (status, revision, failure) == ("generated", 2, None)
    assert brief_id == _scalar(tenant, "SELECT brief_id FROM piece_versions WHERE id=:v", v=version)
    queued = "SELECT count(*) FROM creative_jobs WHERE draft_id=:d AND status='queued'"
    assert _scalar(tenant, queued, d=draft) == 0
    assert _charged(tenant, draft) == [(1, "charged"), (2, "refunded")]


@pytest.mark.parametrize("kind", _KINDS)
def test_cancelling_another_version_keeps_the_one_before(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    world, draft, variant = _piece(monkeypatch, kind)
    tenant = world["tenant"]
    _another(world, draft)
    before = _status(tenant, draft)
    assert before.can_cancel and before.cancels_change and not before.first_video
    assert before.video is (kind in ("clip", "avatar_video"))
    given = _rows(
        tenant,
        "SELECT previews, weight FROM creation_charges WHERE draft_id=:d AND revision=2",
        d=draft,
    )[0]

    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    _assert_version_back(tenant, draft)
    # read again (a reload): the same, and only what was really given back
    status = _status(tenant, draft)
    assert status.cancelled and status.kept_previous and not status.can_cancel
    assert (status.refunded_previews, status.refunded_creations) == given
    assert status.video is (kind in ("clip", "avatar_video"))
    # double click: nothing more written or given back
    after = _state(tenant, draft)
    assert not cancel_queued(tenant_id=tenant, draft_id=draft)
    assert _state(tenant, draft) == after
    world["content"].approve(
        tenant_id=tenant, draft_id=draft, variant_id=variant, user_id=world["user"]
    )
    assert _state(tenant, draft)[0][0] == "approved"
    assert not _status(tenant, draft).cancelled


def test_an_approved_piece_goes_back_to_waiting_for_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, variant = _piece(monkeypatch, "static_flyer")
    tenant = world["tenant"]
    world["content"].approve(
        tenant_id=tenant, draft_id=draft, variant_id=variant, user_id=world["user"]
    )
    _another(world, draft)
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    _assert_version_back(tenant, draft)


def test_a_marked_change_gives_the_brief_of_the_shown_version_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The path of «colocar un bloque» (`_new_version`, `owner_rebuild`)."""
    world, draft, _ = _piece(monkeypatch, "clip")
    tenant = world["tenant"]
    avatar = ClipAvatarService(world["content"], env={"QUALIFY_CREATIVE_DISPATCHER": "queue"})
    clip, brief = avatar._clip(tenant, draft)  # noqa: SLF001
    changed = brief.model_copy(update={"topic": "otro tema"})
    avatar._new_version(tenant, world["user"], clip, changed)  # noqa: SLF001
    assert _state(tenant, draft)[0][2] != clip.brief_id

    assert _status(tenant, draft).cancels_change
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    _assert_version_back(tenant, draft)
    assert _state(tenant, draft)[0][2] == clip.brief_id


@pytest.mark.parametrize("kind", _KINDS)
def test_a_first_creation_still_fails_as_a_whole(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    world = _world(monkeypatch)
    tenant = world["tenant"]
    draft = world["service"]._content.create_draft(  # noqa: SLF001
        tenant_id=tenant,
        brand_id=world["brand"],
        user_id=world["user"],
        brief=_brief(world, kind),
    )
    before = _status(tenant, draft)
    assert before.can_cancel and not before.cancels_change
    assert before.first_video is (kind in ("clip", "avatar_video"))
    given = _given(tenant, draft)
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    assert _state(tenant, draft)[0][0] == "failed"
    after = _status(tenant, draft)
    assert after.cancelled and not after.kept_previous
    assert (after.refunded_previews, after.refunded_creations) == given
    assert after.video is (kind in ("clip", "avatar_video"))
    # another business reads nothing of it
    assert _status(uuid4(), draft) == QueueStatus()


def _given(tenant: UUID, draft: UUID) -> tuple[Any, ...]:
    sql = "SELECT previews, weight FROM creation_charges WHERE draft_id=:d AND revision=1"
    return _rows(tenant, sql, d=draft)[0]


@pytest.mark.parametrize(
    ("kind", "slides", "creations"),
    [("static_flyer", 0, 1), ("carousel", 4, 2), ("carousel", 8, 3)],
)
def test_a_first_image_cancel_reads_what_its_size_cost(
    monkeypatch: pytest.MonkeyPatch, kind: str, slides: int, creations: int
) -> None:
    world = _world(monkeypatch)
    tenant = world["tenant"]
    brief = _brief(world, kind)
    if slides:
        generated = tuple(CarouselSlide(source="generated") for _ in range(slides))
        media = type(brief.media)(slides=generated)
        brief = ContentBrief.model_validate({**brief.model_dump(), "media": media})
    draft = world["service"]._content.create_draft(  # noqa: SLF001
        tenant_id=tenant, brand_id=world["brand"], user_id=world["user"], brief=brief
    )
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    after = _status(tenant, draft)
    assert (after.refunded_previews, after.refunded_creations) == (0, creations)


@pytest.mark.parametrize("case", ["own_photo", "unlimited", "no_charge"])
def test_a_first_cancel_that_gave_nothing_back_claims_nothing(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    world = _world(monkeypatch)
    tenant = world["tenant"]
    brief = _brief(world, "static_flyer")
    if case == "own_photo":
        media = brief.media.model_copy(
            update={
                "ad_mode": AdImageMode.OWN_PHOTO,
                "product_keys": (f"t/{tenant}/uploads/1.jpg",),
            }
        )
        brief = ContentBrief.model_validate({**brief.model_dump(), "media": media.model_dump()})
    draft = world["service"]._content.create_draft(  # noqa: SLF001
        tenant_id=tenant, brand_id=world["brand"], user_id=world["user"], brief=brief
    )
    if case == "unlimited":
        balance = PostgresCreationsLedger().balance(tenant_id=tenant, brand_id=world["brand"])
        monkeypatch.setattr(
            PostgresCreationsLedger,
            "balance",
            lambda *_a, **_kw: replace(balance, unlimited=True),
        )
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    if case == "no_charge":  # an old record
        with tenant_session(tenant) as session:
            session.execute(
                text(
                    "DELETE FROM creation_allocations WHERE charge_id IN "
                    "(SELECT id FROM creation_charges WHERE draft_id=:d)"
                ),
                {"d": draft},
            )
            session.execute(text("DELETE FROM creation_charges WHERE draft_id=:d"), {"d": draft})
    after = _status(tenant, draft)
    assert after.cancelled
    assert (after.refunded_previews, after.refunded_creations) == (0, 0)


def test_only_the_last_cancel_of_a_piece_is_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, _ = _piece(monkeypatch, "static_flyer")
    tenant = world["tenant"]
    for revision in (2, 3):
        _another(world, draft)
        assert cancel_queued(tenant_id=tenant, draft_id=draft)
        status = _status(tenant, draft)
        sql = "SELECT previews, weight FROM creation_charges WHERE draft_id=:d AND revision=:r"
        (given,) = _rows(tenant, sql, d=draft, r=revision)
        assert (status.refunded_previews, status.refunded_creations) == given


def test_a_loose_try_is_not_given_a_version_back(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, _ = _piece(monkeypatch, "clip")
    tenant = world["tenant"]
    _another(world, draft)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET try_key = :k WHERE id = :d"),
            {"k": uuid4(), "d": draft},
        )
    assert not _status(tenant, draft).cancels_change
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    assert _state(tenant, draft)[0][0] == "failed"


def test_the_worker_claiming_first_refuses_the_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, _ = _piece(monkeypatch, "static_flyer")
    tenant = world["tenant"]
    _another(world, draft)
    job, pool = _rows(
        tenant,
        "SELECT id, vendor_model FROM creative_jobs WHERE draft_id=:d AND revision=2",
        d=draft,
    )[0]
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET not_before = now() - interval '1 minute' WHERE id=:j"),
            {"j": job},
        )
    at = datetime.now(UTC) + timedelta(minutes=1)
    with creative_worker_session() as session:
        claim = q.claim_job(
            session,
            job_id=job,
            vendor_model=pool,
            size=1000,
            worker_id="first",
            lease=timedelta(minutes=5),
            now=at,
        )
        assert claim is not None
    before = _state(tenant, draft)
    assert not _status(tenant, draft).can_cancel
    with pytest.raises(QueueCancellationUnavailable):
        cancel_queued(tenant_id=tenant, draft_id=draft)
    assert _state(tenant, draft) == before
    # ended: an expired lease here would be recovered by the queue's own tests
    with tenant_session(tenant) as session:
        q.settle_job(session, job_id=job, claim_token=claim.claim_token, status=q.FAILED, now=at)
    with creative_worker_session() as session:
        q.release_slot(session, job_id=job, now=at)


def test_two_tabs_give_it_back_once(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, _ = _piece(monkeypatch, "static_flyer")
    tenant = world["tenant"]
    _another(world, draft)
    together = Barrier(2)

    def cancel() -> bool:
        together.wait(timeout=30)
        try:
            return cancel_queued(tenant_id=tenant, draft_id=draft)
        except QueueCancellationUnavailable:
            return False

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(lambda _: cancel(), range(2)))
    assert results == [False, True]
    _assert_version_back(tenant, draft)


@pytest.mark.parametrize("made", [False, True], ids=["first_run", "another_version"])
def test_a_part_of_a_video_by_parts_is_as_before(
    monkeypatch: pytest.MonkeyPatch, made: bool
) -> None:
    world, draft, _ = _piece(monkeypatch, "clip")
    tenant = world["tenant"]
    parent = world["content"].create_draft(
        tenant_id=tenant,
        brand_id=world["brand"],
        user_id=world["user"],
        brief=_brief(world, "static_flyer"),
    )
    if made:
        _another(world, draft)
    else:
        draft = world["content"].create_draft(
            tenant_id=tenant,
            brand_id=world["brand"],
            user_id=world["user"],
            brief=_brief(world, "clip"),
        )
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET parent_draft_id=:p, part_index=1 WHERE id=:d"),
            {"p": parent, "d": draft},
        )
    before = _status(tenant, draft)
    assert before.can_cancel and not before.cancels_change and not before.first_video
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    assert _state(tenant, draft)[0][0] == "failed"


@pytest.mark.parametrize("approved", [False, True], ids=["never_approved", "approved"])
def test_it_says_whether_it_has_to_be_approved_again(
    monkeypatch: pytest.MonkeyPatch, approved: bool
) -> None:
    world, draft, variant = _piece(monkeypatch, "static_flyer")
    tenant = world["tenant"]
    approve = dict(tenant_id=tenant, draft_id=draft, variant_id=variant, user_id=world["user"])
    if approved:
        world["content"].approve(**approve)
    _another(world, draft)
    assert _status(tenant, draft).was_approved is approved
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    assert _status(tenant, draft).was_approved is approved  # read again, as after a reload
    # asked again while it waits to be approved: it was not approved this time
    _another(world, draft)
    assert not _status(tenant, draft).was_approved
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    assert not _status(tenant, draft).was_approved


def test_the_notice_is_gone_once_the_words_of_an_image_are_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, _ = _piece(monkeypatch, "static_flyer")
    tenant = world["tenant"]
    _another(world, draft)
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    assert _status(tenant, draft).cancelled
    with tenant_session(tenant) as session:  # as `text_edit` saves the new words
        session.execute(
            text("UPDATE image_assets SET updated_at = :now WHERE draft_id = :d"),
            {"now": datetime.now(UTC), "d": draft},
        )
    assert _status(tenant, draft) == QueueStatus()


def test_a_plan_without_a_limit_is_told_of_nothing_given_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, _ = _piece(monkeypatch, "static_flyer")
    tenant = world["tenant"]
    _another(world, draft)
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    assert _status(tenant, draft).refunded_creations == 1
    balance = PostgresCreationsLedger.balance
    monkeypatch.setattr(
        PostgresCreationsLedger,
        "balance",
        lambda self, **kw: replace(balance(self, **kw), unlimited=True),
    )
    status = _status(tenant, draft)
    assert status.kept_previous
    assert (status.refunded_previews, status.refunded_creations) == (0, 0)


def test_the_pipeline_stamp_of_the_version_comes_back(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, _ = _piece(monkeypatch, "static_flyer")
    tenant = world["tenant"]
    stamp = "SELECT pipeline_version FROM content_drafts WHERE id = :d"
    before = _scalar(tenant, stamp, d=draft)
    _another(world, draft)
    with tenant_session(tenant) as session:  # a newer pipeline stamped the new version
        session.execute(
            text("UPDATE content_drafts SET pipeline_version = 'newer' WHERE id = :d"),
            {"d": draft},
        )
    assert cancel_queued(tenant_id=tenant, draft_id=draft)
    assert _scalar(tenant, stamp, d=draft) == before


def test_a_piece_whose_files_were_purged_has_nothing_to_go_back_to(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, draft, _ = _piece(monkeypatch, "static_flyer")
    tenant = world["tenant"]
    _another(world, draft)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET media_purged_at = now() WHERE id = :d"), {"d": draft}
        )
    assert not _status(tenant, draft).cancels_change
