"""m-25205601 «Probar esta parte» (ADR 50 §13), PR 1: one AI part of a Clip still being edited
is made before the Clip exists — a loose `CLIP` draft with a `try_key`, the SAME child «Crear»
would make, one vista previa in the same transaction, never listed as a piece.

Offline only: no BytePlus, Seedance or Claude is ever called — the copy vendor is a double,
the database a set of dicts. The Postgres side (migration 0195, RLS, the home counts, the
retention purge) is `test_try_ai_part_db.py`."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.creations import CreationPrice, load_weights, weight_for
from qualify_creative.enums import ContentKind

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.fsm import FAILED, GENERATED
from qualify_api.creative.part_extend import EXTEND_SWITCH
from qualify_api.creative.parts import PartsExtendUnavailable, PartsOverBudget
from qualify_api.creative.pieces import TOP_LEVEL_PIECE, orm_top_level_piece, top_level_piece
from qualify_api.creative.service import (
    AI_PART_TRY_NOT_A_PIECE,
    BudgetState,
    TryNotAPiece,
    check_part_link,
)
from qualify_api.creative.video_pipeline.ai_parts import (
    CLIP_AI_PARTS_SWITCH,
    CLIP_EXTEND_OWN_VIDEO_SWITCH,
)
from qualify_api.creative.video_pipeline.recipe import RecipeRefused

from .test_clip_ai_parts import (
    OTHER,
    World,
    _at,
    _block,
    _brief_of,
    _clip,
    _entry,
    _nothing_written,
    _own,
    _world,
    queue_on,
)
from .test_clip_avatar import BOTH_ON
from .test_content_service import BRAND_ID, TENANT_ID, USER_ID

__all__ = ["queue_on"]  # a fixture used by name


@pytest.fixture(autouse=True)
def _switches(queue_on: None, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: PT004
    monkeypatch.setenv(CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.delenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, raising=False)


def _try(world: World, brief: Any = None, entry_at: int = 0, **kw: Any) -> cap.AiPartTry:
    kw.setdefault("try_key", uuid4())
    return world.service.try_ai_part(
        tenant_id=TENANT_ID,
        brand_id=BRAND_ID,
        user_id=USER_ID,
        brief=brief or _clip(),
        entry_at=entry_at,
        **kw,
    )


def _price_rows(world: World) -> dict[UUID, Any]:
    assert world.ledger is not None
    return {draft: row for (draft, _), row in world.ledger.rows.items()}


# ---------------------------------------------------------------------------
# making a try


def test_try_charges_one_preview() -> None:
    world = _world()
    made = _try(world)
    draft = world.repo.drafts[made.draft_id]
    assert draft.try_key is not None and draft.parent_draft_id is None
    assert made.status == draft.status and made.fingerprint
    assert made.expires_at == draft.created_at + cap.CLIP_AI_PART_TRY_TTL
    # the SAME child «Crear» makes: ai_parts[0] is the second block of the timeline
    child = _brief_of(world, made.draft_id)
    assert child.kind is ContentKind.CLIP and child.media.ai_parts == ()
    assert child.media.part is not None and child.media.part.index == 2
    assert child.media.part.seconds == 4
    # exactly one charge row: one vista previa, nothing of the Clip
    rows = _price_rows(world)
    assert set(rows) == {made.draft_id}
    assert rows[made.draft_id].price.videos == 1
    assert [d for _, d in world.dispatcher.calls] == [made.draft_id]
    # no parent, no place: the CHECK of 0119 reads NULL for both
    assert made.draft_id not in world.repo.parents


def test_a_try_is_not_one_of_the_days_local_builds() -> None:
    from qualify_api.creative.local_cap import local_daily_cap

    world = _world()
    tries = local_daily_cap() + 2  # more than the local builds a business may make a day
    for n in range(tries):
        _try(world, _clip(entries=(_entry(4, description=f"Arepa número {n}"), _entry(5))))
    assert len(world.repo.drafts) == tries
    assert world.repo.local_builds_today(tenant_id=TENANT_ID) == 0


def test_try_same_key_returns_same_draft() -> None:
    world = _world()
    key = uuid4()
    first = _try(world, try_key=key)
    rows = dict(_price_rows(world))
    calls = list(world.dispatcher.calls)
    again = _try(world, try_key=key)
    assert again.draft_id == first.draft_id and again.fingerprint == first.fingerprint
    assert len(world.repo.drafts) == 1
    assert _price_rows(world).keys() == rows.keys() and world.dispatcher.calls == calls


def test_try_same_key_other_brief_returns_original() -> None:
    world = _world()
    key = uuid4()
    first = _try(world, try_key=key)
    other = _clip(entries=(_entry(4, description="Otra cosa muy distinta"), _entry(5)))
    again = _try(world, other, try_key=key)
    assert again.draft_id == first.draft_id
    assert len(world.repo.drafts) == 1 and len(_price_rows(world)) == 1


def test_a_live_identical_try_is_reused_without_charging() -> None:
    world = _world()
    first = _try(world)
    again = _try(world)  # another key, the same part
    assert again.draft_id == first.draft_id and again.fingerprint == first.fingerprint
    assert len(world.repo.drafts) == 1 and len(_price_rows(world)) == 1
    assert [d for _, d in world.dispatcher.calls] == [first.draft_id]
    # a changed part is another try, charged again
    changed = _clip(entries=(_entry(4, description="Una arepa con queso"), _entry(5)))
    third = _try(world, changed)
    assert third.draft_id != first.draft_id and len(_price_rows(world)) == 2


def test_a_failed_try_is_not_live_and_the_same_part_is_tried_again() -> None:
    world = _world()
    first = _try(world)
    world.repo.drafts[first.draft_id] = replace(world.repo.drafts[first.draft_id], status=FAILED)
    second = _try(world)
    assert second.draft_id != first.draft_id and len(_price_rows(world)) == 2


def test_try_refused_without_previews() -> None:
    world = _world(previews_used=load_weights().monthly_preview_quota)
    with pytest.raises(NotEnoughCreations):
        _try(world)
    _nothing_written(world)


def test_try_switch_off_charges_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CLIP_AI_PARTS_SWITCH, "off")
    world = _world()
    with pytest.raises(RecipeRefused) as refused:
        _try(world)
    assert {p.code for p in refused.value.problems} == {"switched_off"}
    _nothing_written(world)
    assert world.store.reads == 0


def test_try_over_budget_refused() -> None:
    world = _world()
    world.repo.budget = BudgetState(remaining_usd=Decimal("0.01"), hard_stop=True)
    with pytest.raises(PartsOverBudget):
        _try(world)
    _nothing_written(world)


def test_try_needs_an_ai_block_at_that_entry() -> None:
    world = _world()
    with pytest.raises(ValueError, match="no AI part"):
        _try(world, entry_at=7)
    _nothing_written(world)


def test_try_of_a_part_with_nothing_to_make_it_from_is_refused() -> None:
    world = _world()
    brief = _clip((_own(4.0), _block(0)), (_entry(description="  "),))
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _try(world, brief)
    assert refused.value.code == cap.NEEDS_DESCRIPTION_CODE
    _nothing_written(world)


def test_failed_try_gives_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """D7: a failed try gives back its own vista previa — and none of the «Clip fallido»
    give-backs (it is no Clip) runs for it."""
    world = _world()
    made = _try(world)
    calls: list[str] = []
    monkeypatch.setattr(
        world.content, "_give_back_broken_scenes", lambda *a, **k: calls.append("scenes")
    )
    monkeypatch.setattr(
        world.content, "_give_back_ai_parts_of_failed_clip", lambda *a, **k: calls.append("parts")
    )
    world.repo.drafts[made.draft_id] = replace(
        world.repo.drafts[made.draft_id], status=FAILED, failure_reason="provider_error"
    )
    world.content._refund_if_not_delivered(  # noqa: SLF001
        tenant_id=TENANT_ID, draft_id=made.draft_id, revision=1
    )
    assert _price_rows(world)[made.draft_id].status == "refunded"
    assert calls == []
    # a failed Clip with no try_key still runs them (the old behavior)
    clip = world.repo.seed_draft(_clip(), status=FAILED)
    world.content._refund_if_not_delivered(  # noqa: SLF001
        tenant_id=TENANT_ID, draft_id=clip, revision=1
    )
    assert calls == ["scenes", "parts"]


def test_a_try_asks_claude_nothing_when_it_is_made() -> None:
    """A try has no parent and no text to carry: it takes the empty text of a Clip's AI part —
    no copy call, cost 0 — instead of paying Claude for a text nobody shows."""
    world = _world()
    made = _try(world)
    router = world.content._router  # noqa: SLF001
    before = len(router.requests)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.draft_id)
    assert len(router.requests) == before == 0
    assert world.repo.drafts[made.draft_id].status == GENERATED
    (variant,) = world.repo.variants_for(tenant_id=TENANT_ID, draft_id=made.draft_id)
    assert variant.copy["hook"] == "" and variant.fidelity["clip_ai_part_without_text"] is True


def test_a_try_is_not_made_again_as_a_piece() -> None:
    """`recreate` («Crearla otra vez») refuses a try before anything is created or charged."""
    world = _world()
    made = _try(world)
    rows = dict(_price_rows(world))
    with pytest.raises(TryNotAPiece):
        world.content.recreate(tenant_id=TENANT_ID, draft_id=made.draft_id, user_id=USER_ID)
    assert len(world.repo.drafts) == 1 and _price_rows(world).keys() == rows.keys()


def test_another_brand_never_finds_the_try_by_its_key() -> None:
    world = _world()
    made = _try(world)
    key = world.repo.drafts[made.draft_id].try_key
    assert key is not None
    assert world.repo.draft_for_try(tenant_id=TENANT_ID, brand_id=BRAND_ID, try_key=key)
    assert world.repo.draft_for_try(tenant_id=TENANT_ID, brand_id=uuid4(), try_key=key) is None


def test_try_cannot_be_approved() -> None:
    """D8: neither approved nor regenerated on its own; nothing written or charged."""
    world = _world()
    made = _try(world)
    world.repo.drafts[made.draft_id] = replace(world.repo.drafts[made.draft_id], status=GENERATED)
    rows = dict(_price_rows(world))
    with pytest.raises(TryNotAPiece) as refused:
        world.content.approve(
            tenant_id=TENANT_ID, draft_id=made.draft_id, variant_id=uuid4(), user_id=USER_ID
        )
    assert refused.value.code == AI_PART_TRY_NOT_A_PIECE == "ai_part_try_not_a_piece"
    with pytest.raises(TryNotAPiece):
        world.content.reject(
            tenant_id=TENANT_ID,
            draft_id=made.draft_id,
            reason="x",
            user_id=USER_ID,
            regenerate=True,
        )
    assert world.repo.drafts[made.draft_id].status == GENERATED
    assert _price_rows(world).keys() == rows.keys()
    assert [d for _, d in world.dispatcher.calls] == [made.draft_id]


# ---------------------------------------------------------------------------
# «Sigue a la anterior»


def test_extend_own_try_needs_no_previous(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    monkeypatch.setenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, "on")
    world = _world()
    brief = _clip((_own(4.0, transition_in=None), _block(0)), (_entry(mode="extend"),))
    made = _try(world, brief)
    part = _brief_of(world, made.draft_id).media.part
    assert part is not None and part.mode == "extend"
    assert part.extend_own is not None and part.extend_own.end_s == 4.0
    assert len(_price_rows(world)) == 1


def test_extend_own_try_switch_off_charges_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    world = _world()
    brief = _clip((_own(4.0), _block(0)), (_entry(mode="extend"),))
    with pytest.raises(RecipeRefused) as refused:
        _try(world, brief)
    assert {p.code for p in refused.value.problems} == {"extend_after_own_media"}
    _nothing_written(world)


def test_extend_try_without_the_extend_switch_charges_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, "on")
    monkeypatch.delenv(EXTEND_SWITCH, raising=False)
    world = _world()
    with pytest.raises(PartsExtendUnavailable):
        _try(world, _clip((_own(4.0), _block(0)), (_entry(mode="extend"),)))
    _nothing_written(world)


def test_extend_try_after_avatar_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    monkeypatch.setenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, "on")
    world = _world(env=BOTH_ON)
    brief = _clip((_own(4.0, transition_in=None), _block(0)), (_entry(mode="extend"),))
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _try(world, brief, avatar_blocks=(_at(1),))
    assert refused.value.code == "extend_needs_block_before"
    _nothing_written(world)


def test_extend_try_after_another_ai_part_waits_for_its_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PR 1 leaves the chain to PR 3: the server refuses with an internal code and charges
    nothing."""
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    world = _world()
    take = uuid4()
    brief = _clip(
        (_block(0), _block(1)),
        (
            _entry(analysis_id=take, shot_indexes=(1,)),
            _entry(mode="extend", original_mode="extend", analysis_id=take, shot_indexes=(1,)),
        ),
    )
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _try(world, brief, entry_at=1)
    assert refused.value.code == cap.AI_PART_TRY_CHAIN_PENDING == "ai_part_try_chain_pending"
    _nothing_written(world)


# ---------------------------------------------------------------------------
# never a piece


def test_try_not_listed() -> None:
    """D3: the one definition of «a piece the owner sees» leaves a try out — as SQL text
    (raw queries) and as an ORM filter."""
    assert top_level_piece() == TOP_LEVEL_PIECE == "parent_draft_id IS NULL AND try_key IS NULL"
    assert top_level_piece("d") == "d.parent_draft_id IS NULL AND d.try_key IS NULL"
    from qualify_api.creative import models as orm

    sql = str(orm_top_level_piece(orm.ContentDraft))
    assert "parent_draft_id IS NULL" in sql and "try_key IS NULL" in sql


def test_check_part_link_try() -> None:
    """D2: a part with no parent and no place is valid only with a `try_key`, and only a
    part."""
    world = _world()
    made = _try(world)
    child = _brief_of(world, made.draft_id)
    key = uuid4()
    check_part_link(child, None, None, key)
    with pytest.raises(ValueError, match="parent"):
        check_part_link(child, None, None)  # loose and not a try
    with pytest.raises(ValueError, match="loose part"):
        check_part_link(child, uuid4(), 2, key)  # a try has no parent
    with pytest.raises(ValueError, match="loose part"):
        check_part_link(child, None, 2, key)  # nor a place
    with pytest.raises(ValueError, match="loose part"):
        check_part_link(_clip(), None, None, key)  # a Clip is no part
    check_part_link(child, uuid4(), 2)  # the usual child, unchanged


# ---------------------------------------------------------------------------
# the fingerprint


def _with_part(child: Any, **update: Any) -> Any:
    """`child` with its `media.part` changed (a pydantic copy, never the stored brief)."""
    part = child.media.part
    assert part is not None
    return child.model_copy(
        update={"media": child.media.model_copy(update={"part": part.model_copy(update=update)})}
    )


def _child_and_price(world: World) -> tuple[Any, CreationPrice, int, str]:
    made = _try(world)
    child = _brief_of(world, made.draft_id)
    draft = world.repo.drafts[made.draft_id]
    return child, weight_for(child), draft.voice_profile_version or 0, draft.pipeline_version


def test_fingerprint_deterministic() -> None:
    world = _world()
    child, price, voice, pipeline = _child_and_price(world)
    first = cap.part_fingerprint(child, voice_version=voice, pipeline_version=pipeline, price=price)
    again = cap.part_fingerprint(
        child.model_copy(deep=True), voice_version=voice, pipeline_version=pipeline, price=price
    )
    assert first == again and len(first) == 64
    # the service's own answer is the same one, stored or not
    other = _world()
    assert _try(other).fingerprint == first
    # wherever the block sits, the part is the same part: the place is not in it
    moved = _with_part(child, index=5)
    assert (
        cap.part_fingerprint(moved, voice_version=voice, pipeline_version=pipeline, price=price)
        == first
    )


@pytest.mark.parametrize(
    "change",
    [
        "voice_version",
        "pipeline_version",
        "price",
        "topic",
        "description",
        "seconds",
        "mode_reference_photo",
    ],
)
def test_fingerprint_changes_with_each_input(change: str) -> None:
    world = _world()
    child, price, voice, pipeline = _child_and_price(world)
    base = cap.part_fingerprint(child, voice_version=voice, pipeline_version=pipeline, price=price)
    kw: dict[str, Any] = {"voice_version": voice, "pipeline_version": pipeline, "price": price}
    brief = child
    if change == "voice_version":
        kw["voice_version"] = voice + 1
    elif change == "pipeline_version":
        kw["pipeline_version"] = pipeline + "-next"
    elif change == "price":
        kw["price"] = replace(price, videos=price.videos + 1)
    elif change == "topic":
        brief = child.model_copy(update={"topic": child.topic + " distinto"})
    elif change == "description":
        brief = _with_part(child, description="otra")
    elif change == "seconds":
        brief = _with_part(child, seconds=10)
    else:
        brief = child.model_copy(
            update={"media": child.media.model_copy(update={"clip_image_keys": (OTHER,)})}
        )
    assert cap.part_fingerprint(brief, **kw) != base


def test_a_try_of_another_part_gets_another_fingerprint() -> None:
    world = _world()
    one = _try(world, entry_at=0)
    two = _try(world, entry_at=1)
    assert one.fingerprint != two.fingerprint and one.draft_id != two.draft_id


def test_ttl_is_seven_days() -> None:
    assert cap.CLIP_AI_PART_TRY_TTL == timedelta(days=7)
