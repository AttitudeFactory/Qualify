"""A failed creation and its refund are ONE transaction: neither an error in the refund nor a
process that dies right after the failure can leave it failed and still charged, and it is
never given back twice.

`_dies_after_the_failure` is the process dying between the two old transactions: whatever ran
after the failure's commit never runs."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text

from qualify_api.creative import clip_avatar as ca
from qualify_api.creative import creations
from qualify_api.creative.dispatch import reap_stale_drafts
from qualify_api.creative.draft_mode import DRAFT_EXPIRED_TEXT
from qualify_api.creative.product_stickers import (
    MemoryProductReads,
    PostgresCharacterRepository,
    ProductPhoto,
    ProductStickerService,
    StartFailed,
    product_sticker_price,
)
from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX, FinalOutcome

from . import test_creative_part_final_db as finals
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


def test_a_refund_that_fails_takes_the_failure_with_it_and_the_next_pass_settles_both_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, content = made_world["tenant"], made_world["content"]
    part = made_world["made"].part_ids[0]
    monkeypatch.setattr(content, "_generate", _provider_breaks)
    broken, calls = _broken(1, creations.refund_in_session)
    monkeypatch.setattr(creations, "refund_in_session", broken)

    with pytest.raises(RuntimeError, match="ledger"):
        content.run_generation(tenant_id=tenant, draft_id=part)
    assert _status(tenant, part) == "drafting"  # never failed AND charged
    assert _rows_of(tenant, part).status == "charged"

    content.run_generation(tenant_id=tenant, draft_id=part)  # the worker's next pass
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("failed", "refunded")
    assert len(calls) >= 2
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
            with pytest.raises(RuntimeError, match="ledger"):
                content.run_generation(tenant_id=tenant, draft_id=part)
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("drafting", "charged")

    _make_stale(tenant, part)
    assert reap_stale_drafts(tenant_id=tenant) == 1
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("failed", "refunded")


def _outcome(made_world: dict[str, Any], draft: UUID, status: str, detail: str | None) -> None:
    """The write `_generate` ends in when it knows why it failed (or kept the version)."""
    made_world["repo"].finish_generation(
        tenant_id=made_world["tenant"],
        draft_id=draft,
        brand_id=made_world["brand"],
        new_status=status,
        failure_reason="provider_error" if status == "failed" else None,
        variants=(),
        usage=(),
        spent_usd=Decimal(0),
        failure_detail=detail,
    )


def test_a_failure_with_its_spend_gives_back_in_the_same_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, part = made_world["tenant"], made_world["made"].part_ids[0]
    broken, _ = _broken(1, creations.refund_in_session)
    monkeypatch.setattr(creations, "refund_in_session", broken)
    with pytest.raises(RuntimeError, match="ledger"):
        _outcome(made_world, part, "failed", None)
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("drafting", "charged")

    _outcome(made_world, part, "failed", None)
    assert (_status(tenant, part), _rows_of(tenant, part).status) == ("failed", "refunded")


def test_a_kept_previous_version_gives_back_the_new_attempt_and_keeps_the_delivered_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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

    _outcome(made_world, part, "generated", f"{KEPT_PREVIOUS_PREFIX} algo falló.")

    assert _status(tenant, part) == "generated"
    assert _charges_of(tenant, part) == [(1, "charged"), (2, "refunded")]


# -- a Clip and its children -----------------------------------------------------------


def test_a_failed_clip_gives_back_itself_and_its_parts_and_never_an_approval_charge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_world = _made(monkeypatch)
    tenant, made, content = made_world["tenant"], made_world["made"], made_world["content"]
    _approval_charged(tenant, made.part_ids[0])
    monkeypatch.setattr(content, "_generate", _provider_breaks)
    _dies_after_the_failure(content, monkeypatch)

    content.run_generation(tenant_id=tenant, draft_id=made.clip_id)

    assert _rows_of(tenant, made.clip_id).status == "refunded"
    assert _statuses(made_world) == {"parts": ["charged", "refunded"], "avatar": ["charged"]}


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

    with pytest.raises(RuntimeError, match="ledger"):
        fail()
    assert finals._part_blocks(tenant, ids)[1]["status"] == "rendering"  # noqa: SLF001
    fail()
    assert finals._part_blocks(tenant, ids)[1]["status"] == "failed"  # noqa: SLF001
    assert finals._seconds_left(brand, tenant) == charged + 4  # noqa: SLF001
    fail()  # its claim no longer holds the final: nothing written, nothing given
    assert len(calls) == 2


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
