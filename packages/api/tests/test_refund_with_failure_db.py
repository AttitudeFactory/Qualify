"""A failed creation and its refund are ONE transaction: neither an error in the refund nor a
process that dies right after the failure can leave it failed and still charged, and it is
never given back twice. An error in the refund loses nothing else either: the spend, the
version and why it failed are recorded once, and settling it later repeats no paid call.

`_dies_after_the_failure` is the process dying between the two old transactions: whatever ran
after the failure's commit never runs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.pricing import JsonPricingTable
from qualify_creative.router import CreativeRouter
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text

from qualify_api.creative import clip_avatar as ca
from qualify_api.creative import creations, dispatch
from qualify_api.creative import models as orm
from qualify_api.creative import service as service_module
from qualify_api.creative.composition import DbBrandKitReader, DbVoiceProfileReader
from qualify_api.creative.dispatch import reap_stale_drafts
from qualify_api.creative.draft_mode import DRAFT_EXPIRED_TEXT
from qualify_api.creative.media import MediaUsage
from qualify_api.creative.pipeline import CheckpointRouter, PipelineStore
from qualify_api.creative.product_stickers import (
    MemoryProductReads,
    PostgresCharacterRepository,
    ProductPhoto,
    ProductStickerService,
    StartFailed,
    product_sticker_price,
)
from qualify_api.creative.queue_dispatch import SWITCH, QueueDispatcher
from qualify_api.creative.service import (
    KEPT_PREVIOUS_PREFIX,
    ContentService,
    DraftExpired,
    FinalOutcome,
    UsageWrite,
)
from qualify_api.creative.worker.pipeline import PipelinePreparation

from . import test_content_service as base
from . import test_creative_part_final_db as finals
from . import test_gallery_finish_db as gallery
from .test_brand_month_spend_db import spent_usd
from .test_clip_mixed_db import (
    _approval_charged,
    _assembled,
    _charges_of,
    _made,
    _make_stale,
    _part_made,
    _reason_of,
    _rows_of,
    _statuses,
)

pytestmark = pytest.mark.db

world = finals.world  # the approved video by parts, with its fake vendor


def _given_back(tenant: UUID, draft: UUID) -> list[tuple[int, int]]:
    """(units, reversed units) of what paid the draft's first revision."""
    with tenant_session(tenant) as session:
        rows = session.execute(
            text("""
            SELECT a.units, a.reversed_units FROM creation_allocations a
            JOIN creation_charges c ON c.id = a.charge_id
            WHERE c.draft_id = :d AND c.revision = 1 ORDER BY a.dimension, a.seq
            """),
            {"d": draft},
        ).all()
    return [(row.units, row.reversed_units) for row in rows]


def _status(tenant: UUID, draft: UUID) -> str:
    with tenant_session(tenant) as session:
        return str(
            session.scalar(text("SELECT status FROM content_drafts WHERE id = :d"), {"d": draft})
        )


def _dated_now(tenant: UUID, draft: UUID) -> bool:
    """m-25437694: the failure is dated when it happened, not at the run's last sign."""
    with tenant_session(tenant) as session:
        return bool(
            session.scalar(
                text(
                    "SELECT updated_at > now() - interval '5 minutes' "
                    "FROM content_drafts WHERE id = :d"
                ),
                {"d": draft},
            )
        )


def _broken(times: int, real: Callable[..., Any]) -> tuple[Callable[..., Any], list[int]]:
    """`real`, failing its first `times` calls."""
    calls: list[int] = []

    def refund(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) <= times:
            raise RuntimeError("the ledger did not answer")
        return real(*args, **kwargs)

    return refund, calls


def _provider_breaks(*_: Any, **__: Any) -> None:
    raise RuntimeError("the provider broke")


def _dies_after_the_failure(content: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(content, "_refund_if_not_delivered", lambda **_: None)
    monkeypatch.setattr(content, "_refund_final_part", lambda *_a, **_k: None)


# -- a generation ----------------------------------------------------------------------


def test_a_failure_whose_process_dies_is_already_given_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, content = made_world["tenant"], made_world["content"]
    part, other = made_world["made"].part_ids
    monkeypatch.setattr(content, "_generate", _provider_breaks)
    _dies_after_the_failure(content, monkeypatch)

    content.run_generation(tenant_id=tenant, draft_id=part)

    assert _status(tenant, part) == "failed"
    assert _rows_of(tenant, part).status == "refunded"
    assert _reason_of(tenant, part) == "provider_error"
    assert _rows_of(tenant, other).status == "charged"  # the other part is still being made


def test_an_unexpected_failure_keeps_its_reason_until_its_refund_can_be_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, content = made_world["tenant"], made_world["content"]
    part = made_world["made"].part_ids[0]
    monkeypatch.setattr(content, "_generate", _provider_breaks)
    broken, calls = _broken(4, creations.refund_in_session)  # every try of the first run
    monkeypatch.setattr(creations, "refund_in_session", broken)

    content.run_generation(tenant_id=tenant, draft_id=part)
    assert _status(tenant, part) == "drafting"  # never failed AND charged
    assert _rows_of(tenant, part).status == "charged"

    monkeypatch.setattr(content, "_generate", lambda **_: pytest.fail("it ran again"))
    content.run_generation(tenant_id=tenant, draft_id=part)  # the worker's next pass
    assert _reason_of(tenant, part) == "provider_error"
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("failed", "refunded")
    assert len(calls) >= 5
    once = _given_back(tenant, part)
    assert all(units == back for units, back in once)

    # nothing gives it back again: another pass, the tail of the run, the reaper
    content.run_generation(tenant_id=tenant, draft_id=part)
    content._refund_if_not_delivered(tenant_id=tenant, draft_id=part, revision=1)  # noqa: SLF001
    reap_stale_drafts(tenant_id=tenant)
    assert _given_back(tenant, part) == once


def test_a_refund_that_keeps_failing_is_left_to_the_reaper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, content = made_world["tenant"], made_world["content"]
    part = made_world["made"].part_ids[0]
    monkeypatch.setattr(content, "_generate", _provider_breaks)
    with monkeypatch.context() as patch:
        patch.setattr(creations, "refund_in_session", _broken(99, _provider_breaks)[0])
        for _ in range(3):
            content.run_generation(tenant_id=tenant, draft_id=part)
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("drafting", "charged")

    _make_stale(tenant, part)
    assert not _dated_now(tenant, part)
    assert reap_stale_drafts(tenant_id=tenant) == 1
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("failed", "refunded")
    assert _reason_of(tenant, part) == "provider_error"  # its own, not the reaper's `timeout`
    assert _dated_now(tenant, part)


_PAID = UsageWrite(
    "byteplus", "paid-model", "second", 0, 0, 0, 0, Decimal("0.77"), "platform", "v1"
)


def _recorded(tenant: UUID, draft: UUID, model: str | None = None) -> dict[str, Any]:
    """What a run leaves whatever happens to its refund."""
    with tenant_session(tenant) as session:

        def rows(sql: str) -> list[tuple[Any, ...]]:
            return [tuple(row) for row in session.execute(text(sql), {"d": draft, "m": model})]

        return {
            "usage": rows("""SELECT model_id, cost_usd FROM creative_usage_events
                WHERE draft_id = :d AND (CAST(:m AS text) IS NULL OR model_id = :m)"""),
            "versions": rows("""SELECT revision, status, failure_reason, spent_usd
                FROM piece_versions WHERE draft_id = :d ORDER BY revision"""),
            "variants": rows("SELECT ordinal FROM copy_variants WHERE draft_id = :d"),
        }


def _outcome(made_world: dict[str, Any], draft: UUID, status: str, detail: str | None) -> None:
    """The write `_generate` ends in when it knows why it failed (or kept the version)."""
    made_world["repo"].finish_generation(
        tenant_id=made_world["tenant"],
        draft_id=draft,
        brand_id=made_world["brand"],
        new_status=status,
        failure_reason="provider_error" if status == "failed" else None,
        variants=(),
        usage=(_PAID,),
        spent_usd=_PAID.cost_usd,
        failure_detail=detail,
    )


def test_missing_base_photos_are_told_once_even_when_the_refund_breaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, part = made_world["tenant"], made_world["made"].part_ids[0]
    told: list[Any] = []
    monkeypatch.setattr(service_module, "record_base_photos", lambda *_a, **_k: ["base.jpg"])
    monkeypatch.setattr(service_module, "alert_missing_bases", lambda *args: told.append(args))
    broken, _ = _broken(1, creations.refund_in_session)
    monkeypatch.setattr(creations, "refund_in_session", broken)

    _outcome(made_world, part, "failed", None)
    assert _status(tenant, part) == "drafting"
    made_world["content"].run_generation(tenant_id=tenant, draft_id=part)
    assert _status(tenant, part) == "failed"
    assert told == [(tenant, part, ["base.jpg"])]


class _Unfaithful(base.FakeCopyAdapter):
    """A paid copy that breaks the business's facts, so the run fails `fidelity_rejected`."""

    def generate(self, request: Any, *, api_key: str) -> Any:
        made = super().generate(request, api_key=api_key)
        return replace(made, payload=base.copy_dict(caption="Arepa gourmet de chocolo"))


def _paid_failure(
    monkeypatch: pytest.MonkeyPatch, *, queue: bool
) -> tuple[ContentService, _Unfaithful, UUID, UUID, UUID]:
    """A real service over a paid copy that will be refused, its draft just created."""
    monkeypatch.setattr(base, "DB_TENANT", uuid4())
    if queue:
        monkeypatch.setenv(SWITCH, "queue")
    tenant, brand, user = base.seed_db_tenant()
    with tenant_session(tenant) as session:
        session.add(
            orm.CreativeEngineConfig(tenant_id=tenant, brand_id=brand, monthly_budget_cap_usd=50)
        )
    adapter, pricing = _Unfaithful(), JsonPricingTable("v1")
    router = CreativeRouter({"anthropic": adapter}, pricing, base.StaticKeyResolver())
    content = ContentService(
        router=CheckpointRouter(router, PipelineStore(), None),
        pricing=pricing,
        credentials=base.StaticKeyResolver(),
        brand_service=DbBrandKitReader(),
        voice_service=DbVoiceProfileReader(),
        creations=creations.PostgresCreationsLedger(),
        dispatcher=None,
    )
    if queue:
        content.dispatcher = QueueDispatcher(content.repository, pricing_version=pricing.version)
    brief = base.make_brief(1, brand_id=brand)
    draft = content.create_draft(tenant_id=tenant, brand_id=brand, brief=brief, user_id=user)
    return content, adapter, tenant, brand, draft


def _dirty(tenant: UUID, draft: UUID) -> bool:
    with tenant_session(tenant) as session:
        return bool(
            session.scalar(
                text("""SELECT bool_or(dirty_version > prepared_version)
                    FROM creative_pipeline_runs WHERE draft_id = :d"""),
                {"d": draft},
            )
        )


@pytest.mark.parametrize("queue", [False, True])
@pytest.mark.parametrize("breaks", [0, 1, 2, 3, 4, 9])
def test_refund_errors_lose_no_spend_version_text_nor_reason(
    monkeypatch: pytest.MonkeyPatch, breaks: int, queue: bool
) -> None:
    content, adapter, tenant, brand, draft = _paid_failure(monkeypatch, queue=queue)
    broken, _ = _broken(breaks, creations.refund_in_session)
    monkeypatch.setattr(creations, "refund_in_session", broken)

    def one_pass() -> None:
        if queue:
            PipelinePreparation(content, PipelineStore(), (tenant,))()
        else:
            content.run_generation(tenant_id=tenant, draft_id=draft)

    one_pass()
    first = _recorded(tenant, draft)
    ((_, cost),) = first["usage"]
    assert cost > 0
    assert first["versions"] == [(1, "failed", "fidelity_rejected", cost)]
    assert first["variants"] == [(0,)]
    assert spent_usd(tenant, brand) == cost
    state = (_status(tenant, draft), _rows_of(tenant, draft).status)
    assert state in (("failed", "refunded"), ("drafting", "charged"))
    if queue and state[0] == "drafting":
        assert _dirty(tenant, draft)  # its run is never left as finished

    for _ in range(9):
        one_pass()
    assert (_status(tenant, draft), _rows_of(tenant, draft).status) == ("failed", "refunded")
    assert _reason_of(tenant, draft) == "fidelity_rejected"
    assert _recorded(tenant, draft) == first
    assert spent_usd(tenant, brand) == cost
    assert adapter.calls == 1
    assert all(units == back for units, back in _given_back(tenant, draft))
    assert not queue or not _dirty(tenant, draft)


def test_a_connection_lost_in_the_refund_writes_the_whole_outcome_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content, adapter, tenant, brand, draft = _paid_failure(monkeypatch, queue=True)
    real, lost = creations.refund_in_session, []

    def lose(session: Any, *args: Any, **kwargs: Any) -> int:
        if len(lost) < 5:  # more than one run tries
            lost.append(1)
            session.connection().connection.driver_connection.close()
        return real(session, *args, **kwargs)

    monkeypatch.setattr(creations, "refund_in_session", lose)
    for _ in range(3):
        PipelinePreparation(content, PipelineStore(), (tenant,))()

    recorded = _recorded(tenant, draft)
    ((_, cost),) = recorded["usage"]
    assert recorded["versions"] == [(1, "failed", "fidelity_rejected", cost)]
    assert spent_usd(tenant, brand) == cost
    assert (_status(tenant, draft), _rows_of(tenant, draft).status) == ("failed", "refunded")
    assert (len(lost), adapter.calls) == (5, 1)


def test_the_slides_of_a_failed_carousel_survive_a_refund_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = base.seed_db_tenant()
    broken, _ = _broken(4, creations.refund_in_session)
    monkeypatch.setattr(creations, "refund_in_session", broken)
    service, media, _, draft = gallery._failed_gallery(seeded)  # noqa: SLF001
    assert _status(seeded[0], draft) == "drafting"
    service.run_generation(tenant_id=seeded[0], draft_id=draft)

    detail = service.get_draft(tenant_id=seeded[0], draft_id=draft)
    assert detail.status == "failed" and detail.failure_detail.startswith("Diapositiva 3")
    assert detail.kept_slides == 2  # what «Crear las que faltan» reuses
    assert len(media.calls) == 1


def test_one_draft_whose_refund_always_fails_does_not_stop_the_reaper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant = made_world["tenant"]
    bad, good = sorted(made_world["made"].part_ids)
    real = dispatch.refund_in_session

    def refund(session: Any, generations: Any, *args: Any, **kwargs: Any) -> int:
        pairs = list(generations)
        if any(draft == bad for draft, _ in pairs):
            session.execute(text("SELECT 1 / 0"))  # the transaction itself is broken
        return real(session, pairs, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(dispatch, "refund_in_session", refund)
        _make_stale(tenant, bad)
        _make_stale(tenant, good)
        assert reap_stale_drafts(tenant_id=tenant) == 1
    assert (_status(tenant, good), _rows_of(tenant, good).status) == ("failed", "refunded")
    assert (_status(tenant, bad), _rows_of(tenant, bad).status) == ("drafting", "charged")
    assert _dated_now(tenant, good)  # reaped an hour after it went silent

    assert reap_stale_drafts(tenant_id=tenant) == 1
    assert (_status(tenant, bad), _rows_of(tenant, bad).status) == ("failed", "refunded")


def test_a_failure_with_its_spend_is_recorded_once_and_settled_by_the_next_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, part = made_world["tenant"], made_world["made"].part_ids[0]
    broken, _ = _broken(1, creations.refund_in_session)
    monkeypatch.setattr(creations, "refund_in_session", broken)
    _outcome(made_world, part, "failed", None)
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("drafting", "charged")
    recorded = _recorded(tenant, part)
    assert recorded["usage"] == [("paid-model", Decimal("0.77"))]
    assert recorded["versions"] == [(1, "failed", "provider_error", Decimal("0.77"))]

    made_world["content"].run_generation(tenant_id=tenant, draft_id=part)
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("failed", "refunded")
    assert _recorded(tenant, part) == recorded


def test_a_second_write_of_the_same_revision_settles_the_refund_still_owed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A late pass of the same revision writes its outcome over a version already recorded:
    it records what it paid and settles the refund there, without waiting for the reaper."""
    made_world = _made(monkeypatch)
    tenant, part = made_world["tenant"], made_world["made"].part_ids[0]
    broken, _ = _broken(1, creations.refund_in_session)
    monkeypatch.setattr(creations, "refund_in_session", broken)
    _outcome(made_world, part, "failed", None)
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("drafting", "charged")
    recorded = _recorded(tenant, part)

    _outcome(made_world, part, "failed", None)

    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("failed", "refunded")
    assert _reason_of(tenant, part) == "provider_error"
    again = _recorded(tenant, part)
    assert again["versions"] == recorded["versions"]  # the version is never overwritten
    assert again["usage"] == recorded["usage"] * 2  # both passes paid


@pytest.mark.parametrize("by_the_reaper", [None, False, True])
def test_a_kept_previous_version_gives_back_the_new_attempt_and_keeps_the_delivered_one(
    monkeypatch: pytest.MonkeyPatch, by_the_reaper: bool | None
) -> None:
    """`by_the_reaper`: who settles it when its refund broke (None: it did not)."""
    made_world = _made(monkeypatch)
    tenant, part = made_world["tenant"], made_world["made"].part_ids[0]
    _part_made(made_world, part)  # delivered: revision 1 stays charged
    assert _rows_of(tenant, part).status == "charged"
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'drafting', revision = 2 WHERE id = :d"),
            {"d": part},
        )
        session.execute(
            text("""
            INSERT INTO creation_charges SELECT (jsonb_populate_record(cc, jsonb_build_object(
                'id', gen_random_uuid(), 'revision', 2))).*
            FROM creation_charges cc WHERE cc.draft_id = :d
            """),
            {"d": part},
        )

    if by_the_reaper is not None:
        broken, _ = _broken(1, creations.refund_in_session)
        monkeypatch.setattr(creations, "refund_in_session", broken)
    _outcome(made_world, part, "generated", f"{KEPT_PREVIOUS_PREFIX} algo falló.")
    if by_the_reaper is not None:
        assert _status(tenant, part) == "drafting"
        assert _charges_of(tenant, part) == [(1, "charged"), (2, "charged")]
    if by_the_reaper:
        _make_stale(tenant, part)
        assert reap_stale_drafts(tenant_id=tenant) == 1
    elif by_the_reaper is False:
        made_world["content"].run_generation(tenant_id=tenant, draft_id=part)

    kept = made_world["repo"].get_draft(tenant_id=tenant, draft_id=part)
    assert kept.failure_reason is None
    assert kept.failure_detail == f"{KEPT_PREVIOUS_PREFIX} algo falló."
    assert _status(tenant, part) == "generated"
    assert _charges_of(tenant, part) == [(1, "charged"), (2, "refunded")]


# -- a Clip and its children -----------------------------------------------------------


def test_a_failed_clip_gives_back_itself_and_its_parts_and_never_an_approval_charge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, made, content = made_world["tenant"], made_world["made"], made_world["content"]
    _approval_charged(tenant, made.part_ids[0])
    (avatar,) = made.block_ids
    row = _rows_of(tenant, avatar)
    assert (row.previews, row.videos, row.video_seconds) == (1, 0, 0)  # no approval charge
    monkeypatch.setattr(content, "_generate", _provider_breaks)
    _dies_after_the_failure(content, monkeypatch)

    content.run_generation(tenant_id=tenant, draft_id=made.clip_id)

    assert _rows_of(tenant, made.clip_id).status == "refunded"
    # m-25420979: a Clip never delivered gives back its avatar's vista previa too
    assert _statuses(made_world) == {"parts": ["charged", "refunded"], "avatar": ["refunded"]}


def test_a_failed_clip_keeps_an_avatar_that_has_an_approval_charge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, made, content = made_world["tenant"], made_world["made"], made_world["content"]
    _approval_charged(tenant, made.block_ids[0])
    monkeypatch.setattr(content, "_generate", _provider_breaks)
    _dies_after_the_failure(content, monkeypatch)

    content.run_generation(tenant_id=tenant, draft_id=made.clip_id)

    assert _rows_of(tenant, made.clip_id).status == "refunded"
    assert _statuses(made_world) == {"parts": ["refunded", "refunded"], "avatar": ["charged"]}


def test_a_delivered_clip_that_fails_keeps_what_it_delivered_charged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, made = made_world["tenant"], made_world["made"]
    _assembled(made_world)
    before = _statuses(made_world)
    with tenant_session(tenant) as session:  # another version, charged apart (not here)
        session.execute(
            text("UPDATE content_drafts SET status = 'drafting', revision = 2 WHERE id = :d"),
            {"d": made.clip_id},
        )

    _outcome(made_world, made.clip_id, "failed", None)

    assert _status(tenant, made.clip_id) == "failed"
    assert _statuses(made_world) == before
    assert _charges_of(tenant, made.clip_id) == [(1, "charged")]


def test_a_waiting_clip_that_fails_gives_back_its_own_creations_in_that_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, made, content = made_world["tenant"], made_world["made"], made_world["content"]

    content._fail_waiting_clip(  # noqa: SLF001
        tenant,
        made_world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id),
        reason=ca.AVATAR_BLOCK_FAILED,
        detail=ca.AVATAR_BLOCK_FAILED_TEXT,
        stop_children=True,
    )

    assert _rows_of(tenant, made.clip_id).status == "refunded"


@pytest.mark.parametrize("inside_a_run", [False, True])
def test_a_child_can_still_reference_its_clip_while_the_clip_is_failed(
    monkeypatch: pytest.MonkeyPatch, inside_a_run: bool
) -> None:
    """The failing Clip waits for its children's rows: held FOR UPDATE, a child settling
    meanwhile (it references its Clip) and the Clip would wait for each other."""
    from qualify_api.creative.pipeline import PipelineStore, preparing

    made_world = _made(monkeypatch)
    tenant, made = made_world["tenant"], made_world["made"]
    real = creations.refund_clip_previews_in_session
    referenced: list[UUID] = []

    def then_reference(*args: Any, **kwargs: Any) -> int:
        from qualify_shared.db.session import _get_engine  # noqa: PLC0415

        with _get_engine().begin() as other:  # another transaction, as the settling child's
            other.execute(text("SET LOCAL lock_timeout = '2s'"))
            other.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
            referenced.append(
                other.scalar(
                    text("SELECT id FROM content_drafts WHERE id = :d FOR KEY SHARE"),
                    {"d": made.clip_id},
                )
            )
        return real(*args, **kwargs)

    monkeypatch.setattr(creations, "refund_clip_previews_in_session", then_reference)
    if inside_a_run:
        with tenant_session(tenant) as session:
            session.execute(
                text("""
                INSERT INTO creative_pipeline_runs
                    (tenant_id, draft_id, revision, phase, pipeline_version)
                VALUES (:t, :d, 1, 'generation', 'test') ON CONFLICT DO NOTHING
                """),
                {"t": tenant, "d": made.clip_id},
            )
        run = PipelineStore().acquire(tenant, made.clip_id, 1, "generation")
        assert run is not None
        with preparing(run):
            _outcome(made_world, made.clip_id, "failed", None)
    else:
        _outcome(made_world, made.clip_id, "failed", None)

    assert referenced == [made.clip_id]
    assert _status(tenant, made.clip_id) == "failed"


# -- the final of an approved video ----------------------------------------------------


def test_a_failed_final_whose_process_dies_is_already_given_back_once(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _, media, tenant, brand, _, _, ids = world
    real = service._refund_final_part  # noqa: SLF001
    _dies_after_the_failure(service, monkeypatch)
    media.fail.add(ids[1])
    left = finals._seconds_left(brand, tenant)  # noqa: SLF001
    finals._approve(world)  # noqa: SLF001
    finals._finals_and_join(world)  # noqa: SLF001

    assert finals._part_blocks(tenant, ids)[1]["status"] == "failed"  # noqa: SLF001
    assert finals._seconds_left(brand, tenant) == left - 5 - 6  # noqa: SLF001 — its 4 s back

    asset = _final_asset(tenant, ids[1])
    real(tenant, ids[1], "final_failed", (asset,))
    service.repository.set_video_draft(
        tenant_id=tenant,
        asset_id=asset,
        changes={"status": "failed", "error": DRAFT_EXPIRED_TEXT},
    )
    assert finals._seconds_left(brand, tenant) == left - 5 - 6  # noqa: SLF001


def _final_asset(tenant: UUID, draft: UUID) -> UUID:
    with tenant_session(tenant) as session:
        return session.scalars(
            text("SELECT id FROM image_assets WHERE draft_id = :d AND params ? 'draft'"),
            {"d": draft},
        ).one()


def test_a_final_is_never_failed_without_its_refund(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _, _, tenant, brand, _, _, ids = world
    finals._approve(world)  # noqa: SLF001
    charged = finals._seconds_left(brand, tenant)  # noqa: SLF001
    asset = _final_asset(tenant, ids[1])
    service.repository.set_video_draft(
        tenant_id=tenant, asset_id=asset, changes={"status": "rendering", "claim": "c1"}
    )
    broken, calls = _broken(1, creations.refund_final_in_session)
    monkeypatch.setattr(creations, "refund_final_in_session", broken)

    def fail() -> None:
        service.repository.fail_final(tenant_id=tenant, asset_id=asset, claim="c1", error="x")

    fail()
    assert finals._part_blocks(tenant, ids)[1]["status"] == "rendering"  # noqa: SLF001
    fail()
    assert finals._part_blocks(tenant, ids)[1]["status"] == "failed"  # noqa: SLF001
    assert finals._seconds_left(brand, tenant) == charged + 4  # noqa: SLF001
    fail()  # its claim no longer holds the final: nothing written, nothing given
    assert len(calls) == 2


@pytest.mark.parametrize("breaks", [0, 1, 2, 3, 7])
def test_refund_errors_of_a_queued_final_lose_no_spend_and_leave_its_run_undone(
    world: Any, monkeypatch: pytest.MonkeyPatch, breaks: int
) -> None:
    service, _, media, tenant, brand, _, _, ids = world
    paid = MediaUsage("byteplus", "paid-final", "second", 4, Decimal("0.77"))
    real = media.finalize

    def finalize(**kwargs: Any) -> FinalOutcome:
        made = real(**kwargs)
        return replace(made, usage=(paid,)) if made.failure else made

    monkeypatch.setattr(media, "finalize", finalize)
    media.fail.add(ids[1])
    finals._approve(world)  # noqa: SLF001
    charged = finals._seconds_left(brand, tenant)  # noqa: SLF001
    broken, _ = _broken(breaks, creations.refund_final_in_session)
    monkeypatch.setattr(creations, "refund_final_in_session", broken)

    for _ in range(4):
        finals._worker_pass(service, tenant)  # noqa: SLF001
        assert _recorded(tenant, ids[1], "paid-final")["usage"] == [("paid-final", Decimal("0.77"))]
        status = finals._part_blocks(tenant, ids)[1]["status"]  # noqa: SLF001
        back = finals._seconds_left(brand, tenant) - charged  # noqa: SLF001
        assert (status, back) in (("failed", 4), ("rendering", 0))
        assert _dirty(tenant, ids[1]) is (status == "rendering")  # its run is not finished

    block = finals._part_blocks(tenant, ids)[1]  # noqa: SLF001
    assert (block["status"], block["error"]) == ("failed", "Seedance falló")
    assert "final_failure_due" not in block
    assert media.finals.count(ids[1]) == 1  # the vendor is asked once


@pytest.mark.parametrize("breaks", [1, 3, 4, 5])
def test_an_inline_final_is_never_given_back_without_its_failure(
    world: Any, monkeypatch: pytest.MonkeyPatch, breaks: int
) -> None:
    service, _, _, tenant, brand, _, _, ids = world
    finals._approve(world)  # noqa: SLF001
    charged = finals._seconds_left(brand, tenant)  # noqa: SLF001
    broken, _ = _broken(breaks, creations.refund_final_in_session)
    monkeypatch.setattr(creations, "refund_final_in_session", broken)
    asset = _final_asset(tenant, ids[1])
    paid = MediaUsage("byteplus", "paid-final", "second", 4, Decimal("0.77"))
    failed = FinalOutcome(failure="provider_error", detail="falló", usage=(paid,))

    service._settle_final(tenant, ids[1], brand, asset, None, failed)  # noqa: SLF001
    status = finals._part_blocks(tenant, ids)[1]["status"]  # noqa: SLF001
    back = finals._seconds_left(brand, tenant) - charged  # noqa: SLF001
    assert (status == "failed", back) == ((True, 4) if breaks < 4 else (False, 0))
    assert _recorded(tenant, ids[1], "paid-final")["usage"] == [("paid-final", Decimal("0.77"))]


def test_a_final_ordered_again_owes_nothing_of_the_order_that_failed(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _, _, tenant, brand, _, _, ids = world
    finals._approve(world)  # noqa: SLF001
    charged = finals._seconds_left(brand, tenant)  # noqa: SLF001
    asset = _final_asset(tenant, ids[1])
    monkeypatch.setattr(creations, "refund_final_in_session", _broken(9, _provider_breaks)[0])
    failed = FinalOutcome(failure="provider_error", detail="falló")
    service._settle_final(tenant, ids[1], brand, asset, None, failed)  # noqa: SLF001
    assert finals._part_blocks(tenant, ids)[1]["final_failure_due"]["error"] == "falló"  # noqa: SLF001

    monkeypatch.undo()
    (row,) = service.repository.draft_videos_for(tenant_id=tenant, draft_id=ids[1])
    service._order_finals(tenant, ids[1], (row,))  # noqa: SLF001
    assert service.repository.settle_due_final(tenant_id=tenant, asset_id=asset) is True
    assert "final_failure_due" not in finals._part_blocks(tenant, ids)[1]  # noqa: SLF001
    assert finals._seconds_left(brand, tenant) == charged  # noqa: SLF001


@pytest.mark.parametrize("whole_video", [False, True])
def test_retrying_an_expired_final_keeps_it_expired_and_given_back(
    world: Any, whole_video: bool
) -> None:
    service, _, media, tenant, brand, _, parent, ids = world
    finals._approve(world)  # noqa: SLF001
    charged = finals._seconds_left(brand, tenant)  # noqa: SLF001
    service.repository.set_video_draft(
        tenant_id=tenant,
        asset_id=_final_asset(tenant, ids[1]),
        changes={"status": "rendering", "rendering_at": 1.0, "created_at": 1.0},
    )
    before = finals._part_blocks(tenant, ids)  # noqa: SLF001

    for _ in range(2):
        if whole_video:  # m-25419928: the video can no longer be completed: only settled
            service.retry_final(tenant_id=tenant, draft_id=parent)
        else:
            with pytest.raises(DraftExpired):
                service.retry_final(tenant_id=tenant, draft_id=ids[1])
        blocks = finals._part_blocks(tenant, ids)  # noqa: SLF001
        assert (blocks[1]["status"], blocks[1]["error"]) == ("failed", DRAFT_EXPIRED_TEXT)
        assert finals._seconds_left(brand, tenant) == charged + 4  # noqa: SLF001
        assert (blocks[0], blocks[2]) == (before[0], before[2])  # the others are not ordered
    assert media.finals == []


def test_the_write_of_a_failed_final_is_tried_again_when_its_refund_breaks(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _, _, tenant, brand, _, _, ids = world
    _dies_after_the_failure(service, monkeypatch)
    finals._approve(world)  # noqa: SLF001
    charged = finals._seconds_left(brand, tenant)  # noqa: SLF001
    asset = _final_asset(tenant, ids[1])
    broken, calls = _broken(1, creations.refund_final_in_session)
    monkeypatch.setattr(creations, "refund_final_in_session", broken)

    service._settle_final(  # noqa: SLF001
        tenant, ids[1], brand, asset, None, FinalOutcome(failure="provider_error", detail="falló")
    )

    assert finals._part_blocks(tenant, ids)[1]["status"] == "failed"  # noqa: SLF001
    assert finals._seconds_left(brand, tenant) == charged + 4  # noqa: SLF001
    assert len(calls) == 2


# -- a sticker character ---------------------------------------------------------------


def test_a_character_that_cannot_be_stored_leaves_no_charge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, brand, user = made_world["tenant"], made_world["brand"], made_world["user"]
    photo = ProductPhoto(uuid4(), "Arepa", uuid4(), "k")
    products = MemoryProductReads()
    products.photos, products.brand_of = [photo], {photo.product_id: brand}
    character = uuid4()

    class Dies(PostgresCharacterRepository):
        def insert_with_job(self, _character: Any) -> Any:
            raise RuntimeError("the row could not be written")

    ledger = creations.PostgresCreationsLedger()
    monkeypatch.setattr(ledger, "refund", lambda **_: False)  # the old give-back never runs
    service = ProductStickerService(
        repo=Dies(),
        products=products,
        ledger=ledger,
        library=None,  # type: ignore[arg-type]
        id_factory=lambda: character,
        unit_of_work=tenant_unit_of_work,
    )

    with pytest.raises(StartFailed):
        service.request_character(
            tenant,
            brand,
            photo.product_id,
            user,
            accepted_creations=product_sticker_price().weight,
        )

    assert _charges_of(tenant, character) == []
