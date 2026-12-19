"""m-25205601 «Probar esta parte» (ADR 50 §13), PR 3, against Postgres: «Sigue a la anterior»
tried CHAINED to the try of the part before it.

One touch makes the chain in ONE transaction under the business's lock, with ONE `charge_many`
(all or nothing); the second try finds the file of the first across two loose drafts
(`DbPreviousParts`, D14) and waits for it, is let go when it settles (`release_next_try_extend`,
D15) and fails — giving its vista previa back once — when the first did not come out; «Crear»
takes the chain by its longest valid prefix in the same `UPDATE … FROM (VALUES …)` as a single
try. No vendor is called: a try is settled by hand, as the worker would leave it."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import SourceSegment, VideoPartPlan
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.fsm import FAILED
from qualify_api.creative.part_extend import (
    EXTEND_SWITCH,
    PREVIOUS_TRY_FAILED_TEXT,
    DbPreviousParts,
)
from qualify_api.creative.service import PostgresContentRepository

from .test_clip_ai_parts_db import _clip, _count, _world
from .test_try_adoption_db import _create, _draft, _fail_clip_waiting

pytestmark = pytest.mark.db

TAKE = UUID("0f8a3c52-0000-4000-8000-000000000001")  # the one take of the reel they come from
CHARGES = "SELECT count(*) FROM creation_charges WHERE draft_id = :d"
REFUNDED = "SELECT count(*) FROM creation_charges WHERE draft_id = :d AND status = 'refunded'"


def _chain(brand: UUID, tenant: UUID, parts: int = 2, *, first: str | None = None) -> Any:
    """The owner's stretch, then `parts` AI parts one right after the other: the first a new
    part, every other a «Sigue a la anterior» of the same take (`first`: another description)."""
    base = _clip(brand, tenant)
    own = f"uploads/{tenant}/a.mp4"
    take = {"analysis_id": TAKE, "shot_indexes": (1,)}
    entries = [
        VideoPartPlan(mode="reference", seconds=5, description=first or "La arepa servida", **take),
        *(
            VideoPartPlan(
                mode="extend",
                original_mode="extend",
                seconds=5,
                description=f"Sigue {n}",
                **take,
            )
            for n in range(1, parts)
        ),
    ]
    media = base.media.model_copy(
        update={
            "segments": (
                SourceSegment(key=own, start_s=0, end_s=4, speed=1),
                *(
                    SourceSegment(kind="ai_part", key=f"ai_part:{n}", start_s=0, end_s=5)
                    for n in range(parts)
                ),
            ),
            "ai_parts": tuple(entries),
        }
    )
    return base.model_copy(update={"media": media})


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from qualify_api.creative import parts

    monkeypatch.setattr(parts, "check_split_parts_for_tenant", lambda **_: None)
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    return _world(monkeypatch)


def _touch(world: dict[str, Any], brief: Any, entry_at: int, **kw: Any) -> cap.AiPartTry:
    kw.setdefault("try_key", uuid4())
    return world["service"].try_ai_part(
        tenant_id=world["tenant"],
        brand_id=world["brand"],
        user_id=world["user"],
        brief=brief,
        entry_at=entry_at,
        **kw,
    )


def _content(world: dict[str, Any]) -> Any:
    return world["service"]._content  # noqa: SLF001


def _previews_used(world: dict[str, Any]) -> int:
    balance = _content(world).creations.balance(tenant_id=world["tenant"], brand_id=world["brand"])
    return int(balance.previews_used)


def _follows(tenant: UUID, draft: UUID) -> UUID | None:
    stored = PostgresContentRepository().get_brief(
        tenant_id=tenant, brief_id=_draft(tenant, draft).brief_id
    )
    assert stored is not None and stored.media.part is not None
    return stored.media.part.follows_try


def _settle_ok(world: dict[str, Any], draft: UUID) -> str:
    """The try came out: the generation runs (the REAL completion, so its hook runs), and its
    video — the file a «Sigue a la anterior» continues — is kept on its active version."""
    tenant = world["tenant"]
    _content(world).run_generation(tenant_id=tenant, draft_id=draft)
    key = f"t/{tenant}/generated/{draft}/r1/queue-{uuid4()}.bin"
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "INSERT INTO image_assets (tenant_id, draft_id, version_id, media_url, "
                "object_key, media_type, position, params) "
                "SELECT tenant_id, id, active_version_id, 'https://example.invalid/p.mp4', "
                ":k, 'video', 0, CAST(:p AS jsonb) FROM content_drafts WHERE id = :d"
            ),
            {
                "d": draft,
                "k": key,
                "p": json.dumps({"part": {"raw_key": key}, "draft": {"created_at": time.time()}}),
            },
        )
    return key


def _run_row(tenant: UUID, draft: UUID) -> tuple[int, int] | None:
    with tenant_session(tenant) as session:
        row = session.execute(
            text(
                "SELECT dirty_version, prepared_version FROM creative_pipeline_runs "
                "WHERE draft_id = :d AND phase = 'generation'"
            ),
            {"d": draft},
        ).first()
    return (int(row[0]), int(row[1])) if row is not None else None


def _prepared(tenant: UUID, draft: UUID) -> None:
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creative_pipeline_runs SET prepared_version = dirty_version "
                "WHERE draft_id = :d AND phase = 'generation'"
            ),
            {"d": draft},
        )


def _fail(world: dict[str, Any], draft: UUID) -> None:
    """The try failed the way the worker leaves it (`update_status`, which wakes the try that
    follows it), and its vista previa goes back if it was not delivered (D7)."""
    tenant = world["tenant"]
    _content(world).repository.update_status(
        tenant_id=tenant, draft_id=draft, new_status=FAILED, failure_reason="part_failed"
    )
    _content(world)._refund_if_not_delivered(  # noqa: SLF001
        tenant_id=tenant, draft_id=draft, revision=1
    )


# -- case 24: E waits for A, and is let go ---------------------------------------------------


def test_extend_try_waits_then_runs(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant)
    made = _touch(world, brief, 1)
    first, second = made.chain
    assert _follows(tenant, second) == first and _follows(tenant, first) is None
    # A is being made: E waits, with no previous file to continue
    assert DbPreviousParts()(tenant_id=tenant, draft_id=second).state == "waiting"
    _prepared(tenant, second)  # its preparation ran and deferred: nothing left to do
    dirty, prepared = _run_row(tenant, second) or (0, 0)
    assert dirty == prepared
    # A settles (the real completion): E's preparation is let go — and finds A's file
    key = _settle_ok(world, first)
    dirty, prepared = _run_row(tenant, second) or (0, 0)
    assert dirty > prepared
    found = DbPreviousParts()(tenant_id=tenant, draft_id=second)
    assert found.state == "ready" and found.source is not None
    assert found.source.key == key and found.source.draft_id == first and found.source.index == 1
    # another business never reads it (RLS)
    assert DbPreviousParts()(tenant_id=uuid4(), draft_id=second).state == "missing"


# -- cases 28 and 44: A fails with E waiting -------------------------------------------------


def test_previous_fails_extend_refunded_once(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    used = _previews_used(world)
    first, second = _touch(world, _chain(brand, tenant), 1).chain
    assert _previews_used(world) == used + 2
    _prepared(tenant, second)
    _fail(world, first)
    # the hook woke E: it runs again, finds A failed, and fails without a call to the provider
    dirty, prepared = _run_row(tenant, second) or (0, 0)
    assert dirty > prepared
    lookup = DbPreviousParts()(tenant_id=tenant, draft_id=second)
    assert lookup.state == "missing" and lookup.detail == PREVIOUS_TRY_FAILED_TEXT
    _fail(world, second)
    for _ in range(2):  # the hook may run twice: the ledger gives back once
        _content(world)._refund_if_not_delivered(  # noqa: SLF001
            tenant_id=tenant, draft_id=second, revision=1
        )
        _content(world)._refund_if_not_delivered(  # noqa: SLF001
            tenant_id=tenant, draft_id=first, revision=1
        )
    assert _count(tenant, REFUNDED, d=first) == 1 and _count(tenant, REFUNDED, d=second) == 1
    assert _previews_used(world) == used  # the balance is exactly as before the touch


def test_double_try_previous_fails_both_refunded_once(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    used = _previews_used(world)
    first, second = _touch(world, _chain(brand, tenant), 1).chain
    _fail(world, first)
    _fail(world, second)
    assert _count(tenant, CHARGES, d=first) == 1 and _count(tenant, CHARGES, d=second) == 1
    assert _count(tenant, REFUNDED, d=first) == 1 and _count(tenant, REFUNDED, d=second) == 1
    assert _previews_used(world) == used


# -- R8: the previous try expired while E waited --------------------------------------------


def test_extend_waiting_on_expired_previous_fails(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    first, second = _touch(world, _chain(brand, tenant), 1).chain
    assert DbPreviousParts()(tenant_id=tenant, draft_id=second).state == "waiting"
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET created_at = now() - interval '8 days' WHERE id = :d"),
            {"d": first},
        )
    lookup = DbPreviousParts()(tenant_id=tenant, draft_id=second)
    assert lookup.state == "missing" and lookup.detail == PREVIOUS_TRY_FAILED_TEXT


# -- R9: the lookup finds the same file before and after the Clip takes both ----------------


def test_previous_lookup_same_before_and_after_adoption(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant)
    first, second = _touch(world, brief, 1).chain
    key = _settle_ok(world, first)
    before = DbPreviousParts()(tenant_id=tenant, draft_id=second)
    made = _create(world, brief)
    assert made.part_ids == (first, second)
    after = DbPreviousParts()(tenant_id=tenant, draft_id=second)
    assert before.state == after.state == "ready"
    assert before.source is not None and after.source is not None
    assert (before.source.draft_id, before.source.key) == (first, key)
    assert (after.source.draft_id, after.source.key) == (first, key)
    assert before.source.index == after.source.index == 1


# -- case 29: the chain is taken whole, one charge row each ---------------------------------


def test_chain_adopted_one_charge_row_each(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant)
    first, second = _touch(world, brief, 1).chain
    made = _create(world, brief)
    assert made.part_ids == (first, second)
    for draft, place in ((first, 1), (second, 2)):
        row = _draft(tenant, draft)
        assert (row.parent_draft_id, row.part_index) == (made.clip_id, place)
        assert _count(tenant, CHARGES, d=draft) == 1
    assert _count(tenant, CHARGES, d=made.clip_id) == 1
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 3
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == 3
    assert _follows(tenant, second) == first  # the link stays on the brief
    # the Clip's parts read as its two AI parts, in order
    rows = cap.PostgresAiPartsStore().parts_of(tenant_id=tenant, clip_id=made.clip_id)
    assert [r.id for r in rows] == [first, second]


# -- case 34: the Clip fails or expires with the chain taken --------------------------------


def test_clip_expiry_gives_back_whole_chain_once(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant)
    first, second = _touch(world, brief, 1).chain
    made = _create(world, brief)
    paid = _previews_used(world)
    # E still waits for A when the Clip's wait runs out: it is failed and its job cancelled
    _fail_clip_waiting(world, made.clip_id)
    with tenant_session(tenant) as session:
        for draft in (first, second):
            status = session.scalar(
                text("SELECT status FROM content_drafts WHERE id = :d"), {"d": draft}
            )
            assert status == "failed"
    for _ in range(2):  # the worker's own give-back finds nothing more
        for draft in (first, second):
            _content(world)._refund_if_not_delivered(  # noqa: SLF001
                tenant_id=tenant, draft_id=draft, revision=1
            )
    assert _count(tenant, REFUNDED, d=first) == 1 and _count(tenant, REFUNDED, d=second) == 1
    assert _previews_used(world) == paid - 2


# -- case 35: two «Crear» at once on the same chain -----------------------------------------


def test_two_concurrent_creates_whole_chain_or_nothing(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant)
    first, second = _touch(world, brief, 1).chain
    barrier = Barrier(2)

    def go() -> cap.ClipWithAiParts:
        barrier.wait()
        return _create(world, brief, request_key=uuid4())

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(go) for _ in range(2)]
        results = [f.result() for f in futures]
    owners = [r for r in results if first in r.part_ids]
    others = [r for r in results if first not in r.part_ids]
    assert len(owners) == 1 and len(others) == 1
    # the one that took A took E too; the other made both of its own — never half a chain
    assert owners[0].part_ids == (first, second)
    assert second not in others[0].part_ids and len(others[0].part_ids) == 2
    assert _draft(tenant, second).parent_draft_id == owners[0].clip_id
    assert _count(tenant, CHARGES, d=first) == 1 and _count(tenant, CHARGES, d=second) == 1
    # the chain's two, two Clips, two parts of the other Clip: one charge row each
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 6


# -- case 36: the one UPDATE brings back fewer rows than it was asked ----------------------


def test_partial_update_rolls_back(world: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant)
    first, second = _touch(world, brief, 1).chain
    drafts = _count(tenant, "SELECT count(*) FROM content_drafts")
    charges = _count(tenant, "SELECT count(*) FROM creation_charges")
    real = PostgresContentRepository.adopt_tries

    def partial(self: Any, *, tenant_id: UUID, clip_id: UUID, places: Any) -> Any:
        # another «Crear» took the second one between the SELECT and the UPDATE
        return real(self, tenant_id=tenant_id, clip_id=clip_id, places=list(places)[:1])

    monkeypatch.setattr(PostgresContentRepository, "adopt_tries", partial)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _create(world, brief)
    assert refused.value.code == cap.AI_PART_TRY_TAKEN
    for draft in (first, second):
        row = _draft(tenant, draft)
        assert (row.parent_draft_id, row.part_index) == (None, None)
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == drafts
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == charges


# -- case 38: E is never taken without its A ------------------------------------------------


def test_extend_never_adopted_without_its_previous(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant)
    first, second = _touch(world, brief, 1).chain
    # a Clip whose second part changed takes A alone
    changed = _chain(brand, tenant)
    parts = list(changed.media.ai_parts)
    parts[1] = parts[1].model_copy(update={"description": "Otra continuación"})
    other = changed.model_copy(
        update={"media": changed.media.model_copy(update={"ai_parts": tuple(parts)})}
    )
    one = _create(world, other)
    assert first in one.part_ids and second not in one.part_ids
    # E is loose and follows an A that is a part of another Clip: a Clip with the original
    # recipe makes BOTH anew — it never takes E, whose file would not be the one it shows
    two = _create(world, brief)
    assert first not in two.part_ids and second not in two.part_ids and len(two.part_ids) == 2
    row = _draft(tenant, second)
    assert (row.parent_draft_id, row.part_index) == (None, None)
    assert cap.ClipAiPartsService  # (imported to keep the module's names together)


# -- cases 39-40: the double touch, in one transaction -------------------------------------


def test_double_try_one_transaction(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    made = _touch(world, _chain(brand, tenant), 1)
    first, second = made.chain
    assert made.charged_previews == 2
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == 2
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 2
    assert _follows(tenant, second) == first
    with tenant_session(tenant) as session:
        drafts = session.execute(
            text("SELECT xmin::text FROM content_drafts WHERE id IN (:a, :b)"),
            {"a": first, "b": second},
        ).all()
        charges = session.execute(
            text("SELECT xmin::text FROM creation_charges WHERE draft_id IN (:a, :b)"),
            {"a": first, "b": second},
        ).all()
    assert len({row[0] for row in (*drafts, *charges)}) == 1  # ONE transaction wrote all four
    queued = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND status = 'queued'"
    assert _count(tenant, queued, d=first) == 1 and _count(tenant, queued, d=second) == 1


def test_double_try_short_balance_writes_nothing(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, brand = world["tenant"], world["brand"]
    creations = _content(world).creations
    real = creations.balance(tenant_id=tenant, brand_id=brand)
    if real.preview_quota <= 0:
        pytest.skip("this price table has no monthly vistas previas")
    monkeypatch.setattr(
        creations,
        "balance",
        lambda **_: replace(real, previews_used=real.preview_quota - 1),  # ONE left
    )
    used = real.previews_used
    with pytest.raises(NotEnoughCreations):
        _touch(world, _chain(brand, tenant), 1)
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == 0
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 0
    assert _count(tenant, "SELECT count(*) FROM creative_jobs") == 0
    monkeypatch.undo()
    assert _previews_used(world) == used


# -- case 41: the same double touch again ---------------------------------------------------


def test_double_try_replayed_no_charge(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant)
    key = uuid4()
    first = _touch(world, brief, 1, try_key=key)
    used = _previews_used(world)
    again = _touch(world, brief, 1, try_key=key)
    assert again.chain == first.chain and again.charged_previews == 0
    assert _previews_used(world) == used
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == 2
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 2
    # and the same chain under another key is the live one: nothing new either
    other = _touch(world, brief, 1)
    assert other.chain == first.chain and other.charged_previews == 0


# -- case 42: two double touches at once ----------------------------------------------------


def _two_at_once(world: dict[str, Any], keys: tuple[UUID, UUID]) -> list[cap.AiPartTry]:
    """Both touches carry what the screen showed: two vistas previas."""
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant)
    barrier = Barrier(2)

    def go(key: UUID) -> cap.AiPartTry:
        barrier.wait()
        return _touch(world, brief, 1, try_key=key, expected_previews=2)

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(go, key) for key in keys]
        return [f.result() for f in futures]


def test_concurrent_double_tries_same_key(world: dict[str, Any]) -> None:
    tenant = world["tenant"]
    key = uuid4()
    one, two = _two_at_once(world, (key, key))
    assert one.chain == two.chain and len(one.chain) == 2
    assert sorted((one.charged_previews, two.charged_previews)) == [0, 2]
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == 2
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 2


def test_concurrent_double_tries_other_keys(world: dict[str, Any]) -> None:
    tenant = world["tenant"]
    one, two = _two_at_once(world, (uuid4(), uuid4()))
    assert one.chain == two.chain and len(one.chain) == 2  # the second reused the first's (P5)
    assert sorted((one.charged_previews, two.charged_previews)) == [0, 2]
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == 2
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 2


# -- cases 45 and 45b: the chain of three ---------------------------------------------------


def test_three_untried_refused_no_rows_no_charge(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    used = _previews_used(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _touch(world, _chain(brand, tenant, 3), 2)
    assert refused.value.code == cap.AI_PART_TRY_CHAIN_TOO_LONG
    assert refused.value.owner_message == "Primero prueba la parte 1; después podrás probar esta."
    assert _count(tenant, "SELECT count(*) FROM content_drafts") == 0
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 0
    assert _previews_used(world) == used


def test_long_chain_cascade_refunds_all(world: dict[str, Any]) -> None:
    """A tried (1 vista previa), then F (E and F: 2): A fails, E fails with it, then F — each
    wakes the next, and the three give their vista previa back once."""
    tenant, brand = world["tenant"], world["brand"]
    brief = _chain(brand, tenant, 3)
    used = _previews_used(world)
    root = _touch(world, brief, 0)
    last = _touch(world, brief, 2)
    assert last.charged_previews == 2 and len(last.chain) == 3 and last.chain[0] == root.draft_id
    a, e, f = last.chain
    assert (_follows(tenant, e), _follows(tenant, f)) == (a, e)
    assert _previews_used(world) == used + 3
    _prepared(tenant, e)
    _prepared(tenant, f)
    _fail(world, a)
    dirty, prepared = _run_row(tenant, e) or (0, 0)
    assert dirty > prepared  # A failing let E go
    assert DbPreviousParts()(tenant_id=tenant, draft_id=e).state == "missing"
    _fail(world, e)
    dirty, prepared = _run_row(tenant, f) or (0, 0)
    assert dirty > prepared  # and E failing, F
    assert DbPreviousParts()(tenant_id=tenant, draft_id=f).state == "missing"
    _fail(world, f)
    for draft in (a, e, f):
        assert _count(tenant, REFUNDED, d=draft) == 1
    assert _previews_used(world) == used


# -- the try is never a piece, chained or not -----------------------------------------------


def test_a_chain_is_not_listed_as_pieces(world: dict[str, Any]) -> None:
    tenant, brand = world["tenant"], world["brand"]
    first, second = _touch(world, _chain(brand, tenant), 1).chain
    listed = PostgresContentRepository().list_drafts(
        tenant_id=tenant, brand_id=brand, status=None, limit=50, offset=0
    )
    assert not {first, second} & {d.id for d in listed}
    tries = {t.draft_id: t for t in world["service"].tries_of(tenant, brand)}
    assert set(tries) == {first, second} and tries[second].chain == (first, second)
    assert tries[second].expires_at <= tries[first].expires_at


# -- the follower of a try something else failed is woken (D15) ----------------------------


def test_reaper_failing_the_previous_wakes_and_refunds_the_extend(
    world: dict[str, Any],
) -> None:
    from qualify_api.creative.dispatch import reap_stale_drafts

    tenant, brand = world["tenant"], world["brand"]
    used = _previews_used(world)
    first, second = _touch(world, _chain(brand, tenant), 1).chain
    _prepared(tenant, second)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status = 'failed' WHERE draft_id = :d"), {"d": first}
        )
        session.execute(
            text("UPDATE content_drafts SET updated_at = now() - interval '3 hours' WHERE id = :d"),
            {"d": first},
        )
    reap_stale_drafts(tenant_id=tenant)
    assert _draft(tenant, first).status == "failed" and _draft(tenant, second).status == "drafting"
    dirty, prepared = _run_row(tenant, second) or (0, 0)
    assert dirty > prepared  # the reaper woke it
    assert DbPreviousParts()(tenant_id=tenant, draft_id=second).state == "missing"
    _fail(world, second)
    for draft in (first, second):
        _content(world)._refund_if_not_delivered(  # noqa: SLF001
            tenant_id=tenant, draft_id=draft, revision=1
        )
        assert _count(tenant, REFUNDED, d=draft) == 1
    assert _previews_used(world) == used


def test_clip_failing_with_adopted_previous_wakes_the_loose_extend(
    world: dict[str, Any],
) -> None:
    tenant, brand = world["tenant"], world["brand"]
    used = _previews_used(world)
    first, second = _touch(world, _chain(brand, tenant), 1).chain
    changed = _chain(brand, tenant)
    parts = list(changed.media.ai_parts)
    parts[1] = parts[1].model_copy(update={"description": "Otra continuación"})
    other = changed.model_copy(
        update={"media": changed.media.model_copy(update={"ai_parts": tuple(parts)})}
    )
    clip = _create(world, other)
    assert first in clip.part_ids and second not in clip.part_ids  # A adopted, E loose
    _prepared(tenant, second)
    _fail_clip_waiting(world, clip.clip_id)  # the Clip's wait ran out: A fails with it
    assert _draft(tenant, first).status == "failed" and _draft(tenant, second).status == "drafting"
    dirty, prepared = _run_row(tenant, second) or (0, 0)
    assert dirty > prepared  # E was woken
    assert DbPreviousParts()(tenant_id=tenant, draft_id=second).state == "missing"
    _fail(world, second)
    for _ in range(2):
        _content(world)._refund_if_not_delivered(  # noqa: SLF001
            tenant_id=tenant, draft_id=second, revision=1
        )
    assert _count(tenant, REFUNDED, d=first) == 1 and _count(tenant, REFUNDED, d=second) == 1
    # the Clip's own charge is not an AI part's: only the two tries came back
    assert _previews_used(world) <= used + 1


def test_previous_settled_with_an_expired_provider_draft_is_missing(
    world: dict[str, Any],
) -> None:
    tenant, brand = world["tenant"], world["brand"]
    first, second = _touch(world, _chain(brand, tenant), 1).chain
    _settle_ok(world, first)
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE image_assets SET params = jsonb_set(params, '{draft,created_at}', "
                "to_jsonb(extract(epoch FROM now() - interval '8 days'))) WHERE draft_id = :d"
            ),
            {"d": first},
        )
    lookup = DbPreviousParts()(tenant_id=tenant, draft_id=second)
    assert lookup.state == "missing" and lookup.detail == PREVIOUS_TRY_FAILED_TEXT
