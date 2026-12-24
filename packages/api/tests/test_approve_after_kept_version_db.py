"""m-25406928 against Postgres: a piece that shows the version of an EARLIER revision (the
new version was cancelled or failed) is charged its month's seconds on the row of the
generation it shows, as a plain approval. Real service, ledger and queue; no vendor, no
worker."""

from __future__ import annotations

import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import CopyPayload
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import models as orm
from qualify_api.creative import versions
from qualify_api.creative.creations import NotEnoughCreations, PostgresCreationsLedger
from qualify_api.creative.draft_mode import draft_summary
from qualify_api.creative.queue_visibility import cancel_queued, queue_status

from .test_cancel_keeps_version_db import _another, _brief, _rows, _state
from .test_clip_ai_part_actions_db import _came_back, _Made
from .test_clip_ai_parts import (
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_clip_ai_parts_db import _world
from .test_clip_cancel_db import _approve as _approve_clip
from .test_clip_cancel_db import _made_clip
from .test_clip_cancel_db import _redo as _redo_part

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
]

SECONDS = 5


def _piece(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], UUID, UUID]:
    """A Seedance clip with its 480p draft, waiting for approval."""
    world = _world(monkeypatch)
    content = world["content"] = world["service"]._content  # noqa: SLF001
    brief = _brief(world, "clip")
    brief = brief.model_copy(
        update={"media": type(brief.media)(duration_seconds=SECONDS)},
    )
    tenant = world["tenant"]
    draft = content.create_draft(
        tenant_id=tenant, brand_id=world["brand"], user_id=world["user"], brief=brief
    )
    variant = uuid4()
    key = f"t/{tenant}/generated/{draft}/r1/video.mp4"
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
                copy={"hook": "Hola", "caption": "Arepa", "cta": "Pide", "hashtags": ["#a"]},
                fidelity={"passed": True, "failures": []},
                model_id="fake",
            )
        )
        session.add(
            orm.ImageAsset(
                tenant_id=tenant,
                draft_id=draft,
                media_url=key,
                object_key=key,
                media_type="video",
                model_id="fake",
                params={"draft": {"status": "draft", "created_at": time.time(), "task_id": "t"}},
            )
        )
        session.flush()
        record = session.get(orm.ContentDraft, draft)
        record.status = "generated"
        versions.snapshot_current(session, record)
    return world, draft, variant


def _cancel(world: dict[str, Any], draft: UUID) -> None:
    _another(world, draft)
    assert cancel_queued(tenant_id=world["tenant"], draft_id=draft)


def _fail(world: dict[str, Any], draft: UUID) -> None:
    """A new version that did not come out, as `run_generation` leaves it."""
    _another(world, draft)
    content, tenant = world["content"], world["tenant"]
    record = content.repository.get_draft(tenant_id=tenant, draft_id=draft)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status='failed' WHERE draft_id=:d AND revision=:r"),
            {"d": draft, "r": record.revision},
        )
    content._keep_previous_version(  # noqa: SLF001
        tenant_id=tenant, draft=record, usage=[], spent=Decimal(0)
    )
    content._refund_if_not_delivered(  # noqa: SLF001
        tenant_id=tenant, draft_id=draft, revision=record.revision
    )


def _edit(world: dict[str, Any], variant: UUID) -> None:
    copy = CopyPayload(hook="Hola", caption="Arepa caliente", cta="Pide", hashtags=["#a"])
    assert not world["content"].edit_variant(
        tenant_id=world["tenant"], variant_id=variant, copy=copy, user_id=world["user"]
    )


def _approve(world: dict[str, Any], draft: UUID, variant: UUID) -> None:
    world["content"].approve(
        tenant_id=world["tenant"], draft_id=draft, variant_id=variant, user_id=world["user"]
    )


def _used(world: dict[str, Any]) -> int:
    ledger = PostgresCreationsLedger()
    return ledger.balance(tenant_id=world["tenant"], brand_id=world["brand"]).videos_used


def _videos(world: dict[str, Any], draft: UUID) -> list[tuple[Any, ...]]:
    """(revision, videos, video_seconds, finals given back) of each row that was charged."""
    return _rows(
        world["tenant"],
        "SELECT revision, videos, video_seconds, "
        "coalesce(cardinality(final_refunded_assets), 0) "
        "FROM creation_charges WHERE draft_id=:d AND videos > 0 ORDER BY revision",
        d=draft,
    )


def _finals(world: dict[str, Any], draft: UUID) -> int:
    return len(
        _rows(
            world["tenant"],
            "SELECT id FROM creative_jobs WHERE draft_id=:d AND kind='final'",
            d=draft,
        )
    )


def _quote(world: dict[str, Any], draft: UUID) -> int | None:
    quote = world["content"].approval_videos(tenant_id=world["tenant"], draft_id=draft)
    return None if quote is None else quote[0]


def _asset(world: dict[str, Any], draft: UUID) -> UUID:
    return _rows(world["tenant"], "SELECT id FROM image_assets WHERE draft_id=:d", d=draft)[0][0]


def _block(world: dict[str, Any], draft: UUID) -> dict[str, Any]:
    return _rows(
        world["tenant"], "SELECT params->'draft' FROM image_assets WHERE draft_id=:d", d=draft
    )[0][0]


def _final_fails(world: dict[str, Any], draft: UUID) -> None:
    content, tenant = world["content"], world["tenant"]
    asset = _asset(world, draft)
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_jobs SET status='failed', vendor_task_id='v1', "
                "last_error='failed' WHERE draft_id=:d AND kind='final' AND status='queued'"
            ),
            {"d": draft},
        )
    content._fail_final(tenant, asset, None, "no salio")  # noqa: SLF001
    content._refund_final_part(tenant, draft, "final_failed", (asset,))  # noqa: SLF001


#: Approving a plain clip: what every path below must equal.
PLAIN = (SECONDS, [(1, 1, SECONDS, 0)], 1)


def _outcome(world: dict[str, Any], draft: UUID) -> tuple[Any, ...]:
    return _used(world), _videos(world, draft), _finals(world, draft)


def test_a_plain_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    assert _quote(world, draft) == SECONDS
    _approve(world, draft, variant)
    assert _outcome(world, draft) == PLAIN


@pytest.mark.parametrize("lost", [_cancel, _fail], ids=["a_cancelled", "b_failed"])
def test_approving_the_version_kept_charges_it(monkeypatch: pytest.MonkeyPatch, lost: Any) -> None:
    world, draft, variant = _piece(monkeypatch)
    lost(world, draft)
    assert _state(world["tenant"], draft)[0][:2] == ("generated", 2)
    # the screen's video notice has something to say about the video that stayed
    state = world["content"].video_drafts_state(tenant_id=world["tenant"], draft_id=draft)
    assert state is not None and draft_summary(list(state[1]), approved=False)[0] == "draft"
    assert _quote(world, draft) == SECONDS  # i. what is said is what is charged
    _approve(world, draft, variant)
    assert _outcome(world, draft) == PLAIN


@pytest.mark.parametrize("lost", [_cancel, _fail], ids=["cancelled", "failed"])
def test_c_without_seconds_left_nothing_is_approved_nor_ordered(
    monkeypatch: pytest.MonkeyPatch, lost: Any
) -> None:
    world, draft, variant = _piece(monkeypatch)
    lost(world, draft)
    ledger = PostgresCreationsLedger()
    tenant, brand = world["tenant"], world["brand"]
    month = ledger.balance(tenant_id=tenant, brand_id=brand).video_quota
    ledger.charge_videos(
        tenant_id=tenant,
        brand_id=brand,
        draft_id=uuid4(),
        revision=1,
        videos=1,
        seconds=month,
    )
    with pytest.raises(NotEnoughCreations):
        _approve(world, draft, variant)
    assert _state(tenant, draft)[0][0] == "generated"
    assert (_used(world), _videos(world, draft), _finals(world, draft)) == (month, [], 0)


@pytest.mark.parametrize("lost", [_cancel, _fail], ids=["cancelled", "failed"])
def test_d_an_approved_piece_is_not_charged_nor_finished_twice(
    monkeypatch: pytest.MonkeyPatch, lost: Any
) -> None:
    world, draft, variant = _piece(monkeypatch)
    _approve(world, draft, variant)
    lost(world, draft)
    assert _quote(world, draft) is None
    _approve(world, draft, variant)
    assert _outcome(world, draft) == PLAIN


@pytest.mark.parametrize("lost", [None, _cancel, _fail], ids=["plain", "e_cancelled", "failed"])
def test_e_a_failed_final_gives_back_once_and_its_retry(
    monkeypatch: pytest.MonkeyPatch, lost: Any
) -> None:
    world, draft, variant = _piece(monkeypatch)
    if lost is not None:
        lost(world, draft)
    _approve(world, draft, variant)
    _final_fails(world, draft)
    assert _outcome(world, draft) == (0, [(1, 1, SECONDS, 1)], 1)
    world["content"]._refund_final_part(  # noqa: SLF001
        world["tenant"], draft, "again", (_asset(world, draft),)
    )
    assert _used(world) == 0
    world["content"].retry_final(tenant_id=world["tenant"], draft_id=draft)
    # the retried final is not charged again, and no second row is opened for it
    assert (_used(world), _videos(world, draft)) == (0, [(1, 1, SECONDS, 1)])
    assert _block(world, draft)["charge_revision"] == 1


@pytest.mark.parametrize("lost", [None, _cancel], ids=["plain", "after_a_cancel"])
def test_cancelling_the_queued_final_gives_back_on_the_row_that_paid(
    monkeypatch: pytest.MonkeyPatch, lost: Any
) -> None:
    world, draft, variant = _piece(monkeypatch)
    if lost is not None:
        lost(world, draft)
    _approve(world, draft, variant)
    assert cancel_queued(tenant_id=world["tenant"], draft_id=draft)
    assert (_used(world), _videos(world, draft)) == (0, [(1, 1, SECONDS, 1)])


def test_f_two_cancels_then_approve(monkeypatch: pytest.MonkeyPatch) -> None:
    world, draft, variant = _piece(monkeypatch)
    _cancel(world, draft)
    _cancel(world, draft)
    assert _state(world["tenant"], draft)[0][:2] == ("generated", 3)
    _approve(world, draft, variant)
    assert _outcome(world, draft) == PLAIN


@pytest.mark.parametrize("before", [True, False], ids=["edit_then_cancel", "cancel_then_edit"])
def test_g_an_edited_text_around_a_cancel(monkeypatch: pytest.MonkeyPatch, before: bool) -> None:
    world, draft, variant = _piece(monkeypatch)
    if before:
        _edit(world, variant)
    _cancel(world, draft)
    if not before:
        _edit(world, variant)
    assert _quote(world, draft) == SECONDS
    _approve(world, draft, variant)
    assert _outcome(world, draft) == PLAIN
    _edit(world, variant)  # approved, edited and approved again: never twice
    assert _quote(world, draft) is None
    _approve(world, draft, variant)
    assert _outcome(world, draft) == PLAIN


def _cancel_clip(clip: _Made) -> None:
    _redo_part(clip)
    assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    status = queue_status(tenant_id=clip.tenant, draft_id=clip.clip)
    assert status.cancelled and status.kept_previous


def _fail_part(clip: _Made) -> None:
    """The part's new version does not come out: the Clip keeps the previous one."""
    _redo_part(clip)
    _came_back(clip.tenant, clip.parts[0])
    clip.fail()
    assert clip.draft().status == "generated"


@pytest.mark.parametrize(
    "lost", [None, _cancel_clip, _fail_part], ids=["plain", "h_cancelled", "h_failed"]
)
def test_h_a_clip_with_ai_parts(
    monkeypatch: pytest.MonkeyPatch, lost: Callable[[_Made], None] | None
) -> None:
    clip = _made_clip(monkeypatch)
    if lost:
        lost(clip)
    ledger = PostgresCreationsLedger()
    brand = clip.world["brand"]
    quote = clip.content.approval_videos(tenant_id=clip.tenant, draft_id=clip.clip)
    assert quote is not None and quote[0] == SECONDS
    _approve_clip(clip)
    assert ledger.balance(tenant_id=clip.tenant, brand_id=brand).videos_used == SECONDS
    charged = _rows(
        clip.tenant,
        "SELECT draft_id, revision, videos, video_seconds FROM creation_charges WHERE videos > 0",
    )
    assert charged == [(clip.parts[0], 1, 1, SECONDS)]
