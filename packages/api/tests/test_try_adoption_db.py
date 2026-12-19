"""m-25205601 «Probar esta parte» (ADR 50 §13), PR 2, against Postgres: «Crear» takes the tries.

The adoption is ONE `UPDATE … FROM (VALUES …) RETURNING` under the business's lock, after a
`SELECT … FOR UPDATE` of the candidates: the try is charged once (its own row, never a second),
a refused or broken «Crear» leaves it loose and untouched, two «Crear» at once never take it
twice, a reordered block gets its brief rewritten so `check_part_link` holds, and a Clip that
fails or expires gives back an adopted try's vista previa with the others' — and never a try
nobody took. No vendor is called."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import EffectUse, SourceSegment, VideoPartPlan
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.service import PostgresContentRepository, check_part_link
from qualify_api.creative.video_pipeline.recipe import CLIP_BLOCK_TRANSITIONS_SWITCH

from .test_clip_ai_parts_db import _avatar, _clip, _count, _world
from .test_clip_avatar_db import _fail_block
from .test_clip_mixed_db import (
    _assembled,
    _everything_made,
    _final_jobs,
    _rows_of,
    _statuses,
)

pytestmark = pytest.mark.db

FADE = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.5})
STATUS = "SELECT status FROM content_drafts WHERE id = :d"
REFUNDED = "SELECT count(*) FROM creation_charges WHERE draft_id = :d AND status = 'refunded'"
CHARGES = "SELECT count(*) FROM creation_charges WHERE draft_id = :d"


def _two(brand: UUID, tenant: UUID, *, swapped: bool = False) -> Any:
    """The Clip of `_clip` with TWO AI blocks: the owner's stretch, then entry 0, then entry 1
    (`swapped`: entry 1 first). Entry 0 sits in slot 1, or slot 2 when swapped."""
    base = _clip(brand, tenant)
    own = f"uploads/{tenant}/a.mp4"
    blocks = [
        SourceSegment(kind="ai_part", key="ai_part:0", start_s=0, end_s=5),
        SourceSegment(kind="ai_part", key="ai_part:1", start_s=0, end_s=5),
    ]
    if swapped:
        blocks.reverse()
    media = base.media.model_copy(
        update={
            "segments": (SourceSegment(key=own, start_s=0, end_s=4, speed=1), *blocks),
            "ai_parts": (
                VideoPartPlan(mode="reference", seconds=5, description="La arepa servida"),
                VideoPartPlan(mode="reference", seconds=5, description="La arepa con queso"),
            ),
        }
    )
    return base.model_copy(update={"media": media})


def _try(world: dict[str, Any], brief: Any, entry_at: int = 0, **kw: Any) -> cap.AiPartTry:
    return world["service"].try_ai_part(
        tenant_id=world["tenant"],
        brand_id=world["brand"],
        user_id=world["user"],
        brief=brief,
        entry_at=entry_at,
        try_key=uuid4(),
        **kw,
    )


def _create(world: dict[str, Any], brief: Any, **kw: Any) -> cap.ClipWithAiParts:
    return world["service"].create_clip_with_ai_parts(
        tenant_id=world["tenant"],
        brand_id=world["brand"],
        user_id=world["user"],
        brief=brief,
        **kw,
    )


def _draft(tenant: UUID, draft: UUID) -> Any:
    with tenant_session(tenant) as session:
        return session.execute(
            text(
                "SELECT parent_draft_id, part_index, brief_id, status FROM content_drafts "
                "WHERE id = :d"
            ),
            {"d": draft},
        ).one()


def _fail_clip_waiting(world: dict[str, Any], clip: UUID) -> None:
    """The Clip fails the way a waiting one does (the owner's wait ran out): every part of it
    — read as `PostgresAiPartsStore.parts_of` reads them — gives its vista previa back."""
    tenant = world["tenant"]
    content = world["service"]._content  # noqa: SLF001
    draft = content.repository.get_draft(tenant_id=tenant, draft_id=clip)
    rows = cap.PostgresAiPartsStore().parts_of(tenant_id=tenant, clip_id=clip)
    content._fail_waiting_clip(  # noqa: SLF001
        tenant,
        draft,
        reason=cap.AI_PART_EXPIRED,
        detail=cap.AI_PART_EXPIRED_TEXT,
        give_back=[(row.id, row.revision) for row in rows],
        stop_children=True,
    )


# -- case 10: one charge row per part --------------------------------------------------------


def test_one_charge_row_per_part(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    brief = _two(brand, tenant)
    tried = _try(world, brief, entry_at=0)
    made = _create(world, brief)
    assert tried.draft_id in made.part_ids and len(made.part_ids) == 2
    row = _draft(tenant, tried.draft_id)
    assert (row.parent_draft_id, row.part_index) == (made.clip_id, 1)
    # one row per draft: the try's own (charged when it was tried), the other part, the Clip
    for draft in (*made.part_ids, made.clip_id):
        assert _count(tenant, CHARGES, d=draft) == 1
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 3
    assert (
        _count(tenant, "SELECT count(*) FROM content_drafts") == 3
    )  # the try, the other part, the Clip
    # the try is queued once (when it was tried); «Crear» queued the other part and the Clip
    queued = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d"
    assert _count(tenant, queued, d=tried.draft_id) == 1
    other = next(p for p in made.part_ids if p != tried.draft_id)
    assert _count(tenant, queued, d=other) == 1 and _count(tenant, queued, d=made.clip_id) == 1
    # the Clip's parts read as the AI parts of the Clip, the adopted try among them
    rows = cap.PostgresAiPartsStore().parts_of(tenant_id=tenant, clip_id=made.clip_id)
    assert [r.id for r in rows][0] == tried.draft_id and len(rows) == 2


# -- case 13: reordered ---------------------------------------------------------------------


def test_check_part_link_holds_after_adoption(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant, brand, user = world["tenant"], world["brand"], world["user"]
    tried = _try(world, _two(brand, tenant), entry_at=0)  # entry 0 is slot 1
    before = _draft(tenant, tried.draft_id)
    made = _create(world, _two(brand, tenant, swapped=True))  # now entry 0 is slot 2
    after = _draft(tenant, tried.draft_id)
    assert (after.parent_draft_id, after.part_index) == (made.clip_id, 2)
    assert after.brief_id != before.brief_id  # the brief was written again with the new place
    repo = PostgresContentRepository()
    stored = repo.get_brief(tenant_id=tenant, brief_id=after.brief_id)
    assert stored is not None and stored.media.part is not None and stored.media.part.index == 2
    check_part_link(stored, after.parent_draft_id, after.part_index)
    assert _count(tenant, CHARGES, d=tried.draft_id) == 1
    # an adopted part is a part like any other: its brief can be replaced again («otra versión»)
    repo.replace_brief(tenant_id=tenant, draft_id=tried.draft_id, user_id=user, brief=stored)


# -- case 14: two «Crear» at once ----------------------------------------------------------


def test_two_concurrent_creates_one_adopts(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    brief = _clip(brand, tenant)
    tried = _try(world, brief)
    barrier = Barrier(2)

    def go() -> cap.ClipWithAiParts:
        barrier.wait()
        return _create(world, brief, request_key=uuid4())

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(go) for _ in range(2)]
        results = [f.result() for f in futures]
    owners = [r for r in results if tried.draft_id in r.part_ids]
    others = [r for r in results if tried.draft_id not in r.part_ids]
    assert len(owners) == 1 and len(others) == 1  # one takes it, the other makes its own part
    parent = _draft(tenant, tried.draft_id).parent_draft_id
    assert parent == owners[0].clip_id
    assert _count(tenant, CHARGES, d=tried.draft_id) == 1
    (new_part,) = others[0].part_ids
    assert _count(tenant, CHARGES, d=new_part) == 1
    # the try, two Clips, one new part: one charge row each, no more
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 4


# -- case 16: a refused «Crear» takes nothing ------------------------------------------------


def test_refused_create_rolls_back_adoption(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    brief = _two(brand, tenant)
    tried = _try(world, brief, entry_at=0)
    swapped = _two(brand, tenant, swapped=True)
    loose = _draft(tenant, tried.draft_id)
    content = world["service"]._content  # noqa: SLF001
    drafts = _count(tenant, "SELECT count(*) FROM content_drafts")
    charges = _count(tenant, "SELECT count(*) FROM creation_charges")

    def untouched() -> None:
        row = _draft(tenant, tried.draft_id)
        assert (row.parent_draft_id, row.part_index, row.brief_id) == (None, None, loose.brief_id)
        assert _count(tenant, "SELECT count(*) FROM content_drafts") == drafts
        assert _count(tenant, "SELECT count(*) FROM creation_charges") == charges
        assert _count(tenant, CHARGES, d=tried.draft_id) == 1

    # (a) a failure AFTER the adoption (the charge breaks): the UPDATE and the rewritten brief
    # (the block moved) go with the whole transaction
    real = content.creations.charge_many
    monkeypatch.setattr(
        content.creations, "charge_many", lambda **_: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    with pytest.raises(RuntimeError, match="boom"):
        _create(world, swapped)
    monkeypatch.setattr(content.creations, "charge_many", real)
    untouched()
    # (b) not enough vistas previas for what is left to make
    shortfall = type(content.creations.balance(tenant_id=tenant, brand_id=brand)).shortfall
    with monkeypatch.context() as patched:
        patched.setattr(
            type(content.creations.balance(tenant_id=tenant, brand_id=brand)),
            "shortfall",
            lambda self, price: NotEnoughCreations(),
        )
        with pytest.raises(NotEnoughCreations):
            _create(world, swapped)
    assert shortfall is type(content.creations.balance(tenant_id=tenant, brand_id=brand)).shortfall
    untouched()
    # (c) the avatar's daily cap
    monkeypatch.setenv(ca.PRESENTER_SWITCH, "on")
    elsewhere = _clip(brand, tenant)  # three avatars fill the day, on a part that is not the try
    elsewhere = elsewhere.model_copy(
        update={
            "media": elsewhere.media.model_copy(
                update={"ai_parts": (VideoPartPlan(mode="reference", seconds=5, description="X"),)}
            )
        }
    )
    _create(world, elsewhere, avatar_blocks=(_avatar(0), _avatar(0), _avatar(0)))
    drafts = _count(tenant, "SELECT count(*) FROM content_drafts")
    charges = _count(tenant, "SELECT count(*) FROM creation_charges")
    with pytest.raises(ca.AvatarDailyCapReached):
        _create(world, swapped, avatar_blocks=(_avatar(0),))
    untouched()
    # and the same «Crear» then takes it
    made = _create(world, swapped)
    assert tried.draft_id in made.part_ids


# -- case 19: the Clip fails or expires ----------------------------------------------------


def test_clip_expiry_gives_back_adopted_try(monkeypatch: pytest.MonkeyPatch) -> None:
    """D12: the adopted try is inside the filter of `_fail_waiting_clip` (parent = the Clip,
    an AI part with a charged vista previa): it comes back with the other part, once."""
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    brief = _two(brand, tenant)
    tried = _try(world, brief, entry_at=0)
    made = _create(world, brief)
    rows = cap.PostgresAiPartsStore().parts_of(tenant_id=tenant, clip_id=made.clip_id)
    assert tried.draft_id in {r.id for r in rows}
    _fail_clip_waiting(world, made.clip_id)
    for part in made.part_ids:
        assert _count(tenant, REFUNDED, d=part) == 1
        with tenant_session(tenant) as session:
            assert session.scalar(text(STATUS), {"d": part}) == "failed"
    # the ledger never gives back twice
    content = world["service"]._content  # noqa: SLF001
    content._give_back_parts(  # noqa: SLF001
        tenant, [(p, 1) for p in made.part_ids], "again"
    )
    for part in made.part_ids:
        assert _count(tenant, REFUNDED, d=part) == 1


def test_ai_part_failed_gives_back_adopted_try(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Clip failing for any reason (`_give_back_ai_parts_of_failed_clip`, no lock) sees the
    adopted try too — and gives it back exactly once."""
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    brief = _two(brand, tenant)
    tried = _try(world, brief, entry_at=1)
    made = _create(world, brief)
    assert tried.draft_id in made.part_ids
    content = world["service"]._content  # noqa: SLF001
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE content_drafts SET status = 'failed', failure_reason = 'render_error' "
                "WHERE id = :c"
            ),
            {"c": made.clip_id},
        )
    clip = content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    for _ in range(2):  # twice: the second one gives nothing
        content._give_back_ai_parts_of_failed_clip(tenant, clip)  # noqa: SLF001
    for part in made.part_ids:
        assert _count(tenant, REFUNDED, d=part) == 1


# -- case 23: a try nobody took -------------------------------------------------------------


def test_unadopted_try_untouched_by_clip_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """D12: a try with no parent is outside both give-back filters — another Clip failing or
    expiring never gives back, fails or touches it."""
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    brief = _two(brand, tenant)
    kept = _try(world, brief, entry_at=1)
    other = brief.model_copy(
        update={
            "media": brief.media.model_copy(
                update={
                    "ai_parts": (
                        VideoPartPlan(mode="reference", seconds=5, description="Un helado"),
                        VideoPartPlan(mode="reference", seconds=5, description="Una torta"),
                    )
                }
            )
        }
    )
    made = _create(world, other)  # none of its parts matches the try
    assert kept.draft_id not in made.part_ids
    _fail_clip_waiting(world, made.clip_id)
    content = world["service"]._content  # noqa: SLF001
    clip = content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    content._give_back_ai_parts_of_failed_clip(tenant, clip)  # noqa: SLF001
    assert _count(tenant, REFUNDED, d=kept.draft_id) == 0
    row = _draft(tenant, kept.draft_id)
    assert (row.parent_draft_id, row.part_index, row.status) == (None, None, "drafting")
    charged = "SELECT status FROM creation_charges WHERE draft_id = :d AND revision = 1"
    with tenant_session(tenant) as session:
        assert session.scalar(text(charged), {"d": kept.draft_id}) == "charged"
    for part in made.part_ids:
        assert _count(tenant, REFUNDED, d=part) == 1


# -- cases 20 and 21: a mixed Clip with a tried part -----------------------------------------


def _mixed_with_try(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """`test_clip_mixed_db._made`, with the first AI part TRIED before «Crear»: the owner's
    stretch, an avatar (slot 3) and two AI parts, the second one blending in with a fade."""
    monkeypatch.setenv(ca.PRESENTER_SWITCH, "on")
    monkeypatch.setenv(CLIP_BLOCK_TRANSITIONS_SWITCH, "on")
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    base = _clip(brand, tenant)
    own = f"uploads/{tenant}/a.mp4"
    media = base.media.model_copy(
        update={
            "segments": (
                SourceSegment(key=own, start_s=0, end_s=4, speed=1),
                SourceSegment(kind="ai_part", key="ai_part:0", start_s=0, end_s=5),
                SourceSegment(
                    kind="ai_part", key="ai_part:1", start_s=0, end_s=5, transition_in=FADE
                ),
            ),
            "ai_parts": (
                VideoPartPlan(mode="reference", seconds=5, description="La arepa servida"),
                VideoPartPlan(mode="reference", seconds=5, description="La arepa con queso"),
            ),
        }
    )
    brief = base.model_copy(update={"media": media})
    tried = _try(world, brief, entry_at=0, avatar_blocks=(_avatar(at=1),))
    made = world["service"].create_clip_with_ai_parts(
        tenant_id=tenant,
        brand_id=brand,
        user_id=world["user"],
        brief=brief,
        avatar_blocks=(_avatar(at=1),),
    )
    assert tried.draft_id in made.part_ids  # the Clip's avatar plan changed nothing of the part
    content = world["service"]._content  # noqa: SLF001
    return {
        **world,
        "made": made,
        "tried": tried,
        "content": content,
        "repo": content.repository,
        "own": own,
    }


def test_mixed_clip_avatar_expiry_refunds_parts_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Case 20: the avatar's wait ran out — every AI part's vista previa comes back, the
    adopted try's included; the avatar (weight 0) is as it was."""
    world = _mixed_with_try(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    (block,) = made.block_ids
    t0 = datetime.now(UTC).replace(microsecond=0)
    content._clip_avatar_clock = lambda: t0  # noqa: SLF001
    _fail_block(tenant, block)

    def one_pass() -> None:
        try:
            content.run_generation(tenant_id=tenant, draft_id=made.clip_id)
        except ca.ClipBlocksWait:
            pass

    one_pass()
    assert _statuses(world) == {"parts": ["charged", "charged"], "avatar": ["charged"]}
    content._clip_avatar_clock = lambda: t0 + timedelta(hours=72)  # noqa: SLF001
    one_pass()
    assert _statuses(world)["parts"] == ["refunded", "refunded"]
    assert world["tried"].draft_id in made.part_ids
    row = _rows_of(tenant, block)
    assert (row.videos, row.video_seconds, row.weight) == (0, 0, 0)  # the avatar: untouched


def test_approve_clip_with_adopted_try(monkeypatch: pytest.MonkeyPatch) -> None:
    """Case 21: the Clip is approved with the tried part in it — the seconds of every part
    and the avatar are charged together; the adopted try's vista previa was already paid
    (its row is the same one, never a second)."""
    world = _mixed_with_try(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    _, variant = _assembled(world)
    charged_rows = (*made.part_ids, *made.block_ids)
    previews = {d: _rows_of(tenant, d).previews for d in made.part_ids}
    content.approve(
        tenant_id=tenant, draft_id=made.clip_id, variant_id=variant.id, user_id=world["user"]
    )
    repo = world["repo"]
    assert repo.get_draft(tenant_id=tenant, draft_id=made.clip_id).status == "approved"
    rows = {d: _rows_of(tenant, d) for d in charged_rows}
    assert all(row.videos == 1 and row.video_seconds > 0 for row in rows.values())
    assert {d: rows[d].previews for d in made.part_ids} == previews  # the vista previa: as paid
    assert _count(tenant, CHARGES, d=world["tried"].draft_id) == 1
    assert _final_jobs(tenant, made).keys() >= set(made.part_ids)
    _ = _everything_made  # imported for the mixed suite's helpers (kept together)


def test_only_the_chosen_tries_are_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """D10: `lock_tries` locks the chosen ids only and checks them again under the lock —
    one that failed meanwhile, or that is not loose, is not returned."""
    world = _world(monkeypatch)
    tenant, brand = world["tenant"], world["brand"]
    brief = _two(brand, tenant)
    one, two = _try(world, brief, entry_at=0), _try(world, brief, entry_at=1)
    repo = PostgresContentRepository()
    since = datetime.now(UTC) - timedelta(days=7)
    ids = [one.draft_id, two.draft_id]
    assert repo.lock_tries(tenant_id=tenant, brand_id=brand, ids=ids, since=since) == set(ids)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'failed' WHERE id = :d"), {"d": two.draft_id}
        )
    assert repo.lock_tries(tenant_id=tenant, brand_id=brand, ids=ids, since=since) == {one.draft_id}
    assert repo.lock_tries(tenant_id=uuid4(), brand_id=brand, ids=ids, since=since) == set()
    assert repo.lock_tries(tenant_id=tenant, brand_id=brand, ids=[], since=since) == set()
