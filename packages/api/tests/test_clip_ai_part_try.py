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
from qualify_creative.schemas import ClipReference

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative.clip_avatar import virtual_brief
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
        world.content, "_give_back_scenes_of_failed_clip", lambda *a, **k: calls.append("scenes")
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
    assert cap.CLIP_AI_PART_TRY_TTL == timedelta(days=5)


# ---------------------------------------------------------------------------
# PR 2: «Crear» takes the tries (D10-D12) — adoption, expiry, give-back with the Clip


def _create(world: World, brief: Any = None, **kw: Any) -> cap.ClipWithAiParts:
    return world.service.create_clip_with_ai_parts(
        tenant_id=TENANT_ID, brand_id=BRAND_ID, user_id=USER_ID, brief=brief or _clip(), **kw
    )


def _charge_rows_of(world: World, draft: UUID) -> list[Any]:
    assert world.ledger is not None
    return [row for (d, _), row in world.ledger.rows.items() if d == draft]


def _reordered() -> Any:
    """The default Clip with its two AI blocks swapped on the timeline: entry 0 goes from
    the second AI block (slot 2) to the first (slot 1)."""
    return _clip((_own(4.0), _block(0, 4), _own(3.0, OTHER), _block(1)))


def test_create_adopts_try_no_second_charge() -> None:
    """Case 10, D10 + D11: the part «Crear» would make is the try — its parent is the new
    Clip, in its place, and nothing is charged or dispatched for it again."""
    world = _world()
    tried = _try(world)
    made = _create(world)
    # the try is part 2 of the Clip (the second AI block), the other part is a new draft
    assert tried.draft_id in made.part_ids and len(made.part_ids) == 2
    assert world.repo.parents[tried.draft_id] == (made.clip_id, 2)
    assert world.repo.drafts[tried.draft_id].parent_draft_id == made.clip_id
    assert world.repo.locked == 1 and world.repo.adopt_calls == 1  # the candidates were locked
    # one charge row per draft, the try's untouched: ONE vista previa for it, ever
    assert len(_charge_rows_of(world, tried.draft_id)) == 1
    assert _charge_rows_of(world, tried.draft_id)[0].status == "charged"
    other = next(p for p in made.part_ids if p != tried.draft_id)
    assert (
        len(_charge_rows_of(world, other)) == 1 and len(_charge_rows_of(world, made.clip_id)) == 1
    )
    assert len(_price_rows(world)) == 3
    # dispatched: the try once (when tried), the other part and the Clip now
    sent = [d for _, d in world.dispatcher.calls]
    assert sent.count(tried.draft_id) == 1 and other in sent and made.clip_id == sent[-1]
    # the Clip's parts, in their places: the part's own brief says where it sits
    assert [world.repo.parents[p][1] for p in made.part_ids] == [1, 2]


def test_create_with_exact_balance_after_adoption() -> None:
    """Case 11: with a vista previa left for ONE part, the part tried before makes the
    «Crear» fit; without the try the same «Crear» is refused and writes nothing."""
    quota = load_weights().monthly_preview_quota
    if quota <= 0:
        pytest.skip("this price table has no monthly vistas previas")
    world = _world(previews_used=quota - 2)
    _try(world)  # 1 left now
    made = _create(world)
    assert len(made.part_ids) == 2
    short = _world(previews_used=quota - 1)  # 1 left, two parts to make
    with pytest.raises(NotEnoughCreations):
        _create(short)
    _nothing_written(short)


def test_create_after_change_charges_new_part() -> None:
    """Case 12: the owner changed the part after trying it — another fingerprint, so the
    new part is made and charged and the old try stays loose."""
    world = _world()
    tried = _try(world)
    changed = _clip(entries=(_entry(4, description="Una arepa con queso"), _entry(5)))
    made = _create(world, changed)
    assert tried.draft_id not in made.part_ids
    assert world.repo.drafts[tried.draft_id].parent_draft_id is None
    assert tried.draft_id not in world.repo.parents
    assert len(_price_rows(world)) == 4  # the try, the Clip and its two new parts
    assert world.repo.adopt_calls == 0


def test_create_adopts_after_reorder_and_rewrites_index() -> None:
    """Case 13: the owner moved the block before «Crear» — the try is still taken, charged
    nothing, and its brief is written again with the new place (`check_part_link`)."""
    world = _world()
    tried = _try(world)
    assert _brief_of(world, tried.draft_id).media.part.index == 2  # type: ignore[union-attr]
    old_brief = world.repo.drafts[tried.draft_id].brief_id
    made = _create(world, _reordered())
    assert world.repo.parents[tried.draft_id] == (made.clip_id, 1)
    brief = _brief_of(world, tried.draft_id)
    assert brief.media.part is not None and brief.media.part.index == 1
    assert world.repo.drafts[tried.draft_id].brief_id != old_brief
    check_part_link(brief, made.clip_id, 1)  # the link holds for a part with a parent
    assert len(_charge_rows_of(world, tried.draft_id)) == 1 and len(_price_rows(world)) == 3


def test_create_replay_with_adopted_part() -> None:
    """Case 15: the same «Crear» (`request_key`) again makes and charges nothing — it
    answers with the Clip, the adopted part among its parts."""
    world = _world()
    tried = _try(world)
    key = uuid4()
    first = _create(world, request_key=key)
    rows, calls = dict(_price_rows(world)), list(world.dispatcher.calls)
    again = _create(world, request_key=key)
    assert again.clip_id == first.clip_id and tried.draft_id in again.part_ids
    assert set(again.part_ids) == set(first.part_ids)
    assert _price_rows(world).keys() == rows.keys() and world.dispatcher.calls == calls


def test_create_adopts_drafting_try() -> None:
    """Case 17 (P1 = A): a try still being made is taken too — not charged again, not sent
    again; the Clip waits for it like for any part, and a made one is taken the same."""
    world = _world()
    still = _try(world, entry_at=0)
    assert world.repo.drafts[still.draft_id].status == "drafting"
    done = _try(world, entry_at=1)
    world.repo.drafts[done.draft_id] = replace(world.repo.drafts[done.draft_id], status=GENERATED)
    made = _create(world)
    assert set(made.part_ids) == {still.draft_id, done.draft_id}
    assert world.repo.drafts[still.draft_id].status == "drafting"
    assert world.repo.drafts[done.draft_id].status == GENERATED
    assert len(_price_rows(world)) == 3  # the two tries and the Clip: no part charged anew
    sent = [d for _, d in world.dispatcher.calls]
    assert sent.count(still.draft_id) == 1 and sent.count(done.draft_id) == 1
    assert sent[-1] == made.clip_id and len(sent) == 3


def test_adopted_try_failing_waits_owner() -> None:
    """Case 18: an adopted try that fails gives back its own vista previa and the Clip waits
    for the owner (72 h): nothing else is given back, the Clip is not failed."""
    world = _world()
    tried = _try(world)
    made = _create(world)
    world.repo.drafts[tried.draft_id] = replace(
        world.repo.drafts[tried.draft_id], status=FAILED, failure_reason="provider_error"
    )
    world.content._refund_if_not_delivered(  # noqa: SLF001
        tenant_id=TENANT_ID, draft_id=tried.draft_id, revision=1
    )
    assert _charge_rows_of(world, tried.draft_id)[0].status == "refunded"
    other = next(p for p in made.part_ids if p != tried.draft_id)
    assert _charge_rows_of(world, other)[0].status == "charged"
    assert world.repo.drafts[made.clip_id].status == "drafting"
    rows = world.store.parts_of(tenant_id=TENANT_ID, clip_id=made.clip_id)
    assert {row.id: row.status for row in rows}[tried.draft_id] == FAILED


def test_failed_clip_gives_back_adopted_try_once() -> None:
    """Case 19 (D12): a Clip that fails gives back EVERY part's vista previa, the adopted
    try's among them (it has the Clip as parent now) — once; a try nobody took is left
    alone."""
    world = _world()
    adopted = _try(world, entry_at=1)
    loose = _try(world, _clip(entries=(_entry(4, description="Una arepa con queso"), _entry(5))))
    made = _create(world)
    assert adopted.draft_id in made.part_ids and loose.draft_id not in made.part_ids
    world.repo.drafts[made.clip_id] = replace(
        world.repo.drafts[made.clip_id], status=FAILED, failure_reason="render_error"
    )
    clip = world.repo.drafts[made.clip_id]
    world.content._give_back_ai_parts_of_failed_clip(TENANT_ID, clip)  # noqa: SLF001
    for part in made.part_ids:
        assert [r.status for r in _charge_rows_of(world, part)] == ["refunded"]
    assert [r.status for r in _charge_rows_of(world, loose.draft_id)] == ["charged"]
    again = dict(_price_rows(world))
    world.content._give_back_ai_parts_of_failed_clip(TENANT_ID, clip)  # noqa: SLF001
    assert {d: r.status for d, r in _price_rows(world).items()} == {
        d: r.status for d, r in again.items()
    }


def test_expired_try_not_adopted_and_kept_charged() -> None:
    """Case 9 (D9): after its 5 days a try is not taken — «Crear» makes the part anew — and
    nothing is given back for it: the owner got the video."""
    world = _world()
    tried = _try(world)
    created = world.repo.drafts[tried.draft_id].created_at
    world.clock[0] = created + cap.CLIP_AI_PART_TRY_TTL - timedelta(seconds=1)
    assert [t.draft_id for t in world.service.tries_of(TENANT_ID, BRAND_ID)] == [tried.draft_id]
    world.clock[0] = created + cap.CLIP_AI_PART_TRY_TTL + timedelta(seconds=1)
    assert world.service.tries_of(TENANT_ID, BRAND_ID) == ()
    made = _create(world)
    assert tried.draft_id not in made.part_ids
    assert tried.draft_id not in world.repo.parents
    assert [r.status for r in _charge_rows_of(world, tried.draft_id)] == ["charged"]
    assert len(_price_rows(world)) == 4


def test_tries_of_lists_only_live_unadopted_tries() -> None:
    """`tries_of` (for ED-08a): the brand's live tries, newest first, with their
    fingerprint and when they expire; a failed, adopted or other brand's one is not."""
    world = _world()
    one = _try(world, entry_at=0)
    two = _try(world, entry_at=1)
    gone = _try(world, _clip(entries=(_entry(4, description="Otra cosa"), _entry(5))))
    world.repo.drafts[gone.draft_id] = replace(world.repo.drafts[gone.draft_id], status=FAILED)
    listed = world.service.tries_of(TENANT_ID, BRAND_ID)
    assert {t.draft_id for t in listed} == {one.draft_id, two.draft_id}
    by_id = {t.draft_id: t for t in listed}
    assert by_id[one.draft_id].fingerprint == one.fingerprint
    for t in listed:
        created = world.repo.drafts[t.draft_id].created_at
        assert t.expires_at == created + cap.CLIP_AI_PART_TRY_TTL
    assert world.service.tries_of(TENANT_ID, uuid4()) == ()
    _create(world)
    assert world.service.tries_of(TENANT_ID, BRAND_ID) == ()  # both were taken by the Clip


def test_a_try_is_taken_by_one_part_only() -> None:
    """Two parts with the same fingerprint and ONE try: the try goes to one of them; the
    other is made and charged."""
    world = _world()
    same = _clip((_own(4.0), _block(0, 4), _own(3.0, OTHER), _block(1, 4)), (_entry(4), _entry(4)))
    world.service.try_ai_part(
        tenant_id=TENANT_ID,
        brand_id=BRAND_ID,
        user_id=USER_ID,
        brief=same,
        entry_at=1,
        try_key=uuid4(),
    )
    made = _create(world, same)
    assert len(world.repo.parents) == 2 and len(set(made.part_ids)) == 2
    assert world.repo.adopt_calls == 1
    assert len(_price_rows(world)) == 3  # the try, one new part, the Clip


def test_a_try_taken_meanwhile_rolls_the_create_back() -> None:
    """D10: fewer rows turned than chosen (another «Crear» took it first) is a refusal
    (`ai_part_try_taken`, «Vuelve a tocar «Crear»»), never a half adoption."""
    world = _world()
    tried = _try(world)
    world.repo.stolen.add(tried.draft_id)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _create(world)
    assert refused.value.code == cap.AI_PART_TRY_TAKEN == "ai_part_try_taken"
    assert "Vuelve a tocar" in refused.value.owner_message


def test_the_dollar_cap_counts_only_the_parts_not_adopted() -> None:
    """The cap of the month's dollars: an adopted part makes no new call to the provider, so
    a «Crear» that only fits because one part is a try passes; the same «Crear» without the
    try is refused before anything is charged."""
    from qualify_api.creative.parts import PartsService

    world = _world()
    tried = _try(world)
    one = PartsService(world.content).estimated_usd([_brief_of(world, tried.draft_id)])
    budget = BudgetState(remaining_usd=one * Decimal("1.5"), hard_stop=True)
    world.repo.budget = budget
    made = _create(world)
    assert tried.draft_id in made.part_ids and len(made.part_ids) == 2
    fresh = _world()
    fresh.repo.budget = budget
    with pytest.raises(PartsOverBudget):
        _create(fresh)
    _nothing_written(fresh)


def test_the_same_try_key_after_its_try_was_adopted_is_refused() -> None:
    """A `try_key` whose try is a part of a Clip is spent: asking again is refused
    (`ai_part_try_adopted`), nothing charged or sent."""
    world = _world()
    key = uuid4()
    tried = _try(world, try_key=key)
    _create(world)
    rows, calls = dict(_price_rows(world)), list(world.dispatcher.calls)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _try(world, try_key=key)
    assert refused.value.code == cap.AI_PART_TRY_ADOPTED == "ai_part_try_adopted"
    assert refused.value.owner_message == "Esta prueba ya está en tu video."
    assert _price_rows(world).keys() == rows.keys() and world.dispatcher.calls == calls
    assert world.repo.drafts[tried.draft_id].parent_draft_id is not None


@pytest.mark.parametrize(("days", "adopted"), [(4.9, True), (5.1, False)])
def test_a_try_is_adopted_only_under_five_days(days: float, adopted: bool) -> None:
    """Deivid, 2026-12-19: two days of margin under the provider's 7-day draft window — at
    4.9 days «Crear» takes the try; at 5.1 it makes the part anew and charges it."""
    world = _world()
    tried = _try(world)
    created = world.repo.drafts[tried.draft_id].created_at
    world.clock[0] = created + timedelta(days=days)
    made = _create(world)
    assert (tried.draft_id in made.part_ids) is adopted
    assert len(_price_rows(world)) == (3 if adopted else 4)
    assert cap.CLIP_AI_PART_TRY_TTL == timedelta(days=5)


def test_a_try_that_stops_being_live_between_read_and_lock_is_made_anew() -> None:
    """D10: a candidate that failed, was purged or was taken after the read and before the
    lock is not adopted: «Crear» makes that part anew, with exactly one charge row, and the
    try stays loose with its own charge as it was."""
    world = _world()
    tried = _try(world)
    world.repo.moved.add(tried.draft_id)
    made = _create(world)
    assert tried.draft_id not in made.part_ids and len(made.part_ids) == 2
    assert world.repo.adopt_calls == 0 and tried.draft_id not in world.repo.parents
    assert world.repo.drafts[tried.draft_id].parent_draft_id is None
    assert [r.status for r in _charge_rows_of(world, tried.draft_id)] == ["charged"]
    for part in made.part_ids:
        assert len(_charge_rows_of(world, part)) == 1
    # the try's own row, the Clip, and one row for EACH of its two parts
    assert len(_price_rows(world)) == 4


# ---------------------------------------------------------------------------
# m-25026640: the place of a reference is not part of the part


def _photo(name: str, start: float, end: float, row: int = 0) -> ClipReference:
    key = f"uploads/{TENANT_ID}/{name}.jpg"
    return ClipReference(kind="photo", key=key, start_s=start, end_s=end, row=row)


def _tracked(
    *refs: ClipReference,
    segments: tuple[Any, ...] | None = None,
    entries: tuple[Any, ...] | None = None,
) -> Any:
    """The default Clip (own 0-4 s, AI entry 1 at 4-9 s, own 9-12 s, AI entry 0) on the
    reference tracks."""
    return _clip(segments, entries, references_version=1, clip_references=refs)


def _shifted() -> Any:
    """A block added before and another after, and the own video in between trimmed: the
    part is now at 6-11 s and its photo moved with it, to another row."""
    segments = (_own(2.0, OTHER), _own(4.0), _block(1), _own(2.0, OTHER), _block(0, 4), _own(2.0))
    return _tracked(_photo("a", 6.5, 10.0, row=1), segments=segments)


def _fingerprint(brief: Any, entry_at: int = 1) -> str:
    return _try(_world(), brief, entry_at).fingerprint


def test_moving_or_trimming_another_block_keeps_the_try() -> None:
    before = _tracked(_photo("a", 4.5, 8.0))
    assert _fingerprint(_shifted()) == _fingerprint(before)
    world = _world()
    tried = _try(world, before, 1)
    made = _create(world, _shifted())
    assert tried.draft_id in made.part_ids
    assert len(_charge_rows_of(world, tried.draft_id)) == 1
    assert len(_price_rows(world)) == 3  # the try, the other part and the Clip


def test_an_avatar_added_before_keeps_the_try() -> None:
    brief = _clip(
        (_own(4.0), _block(0, 5), _own(10.0, OTHER)),
        (_entry(5),),
        references_version=1,
        clip_references=(_photo("a", 4.5, 8.0),),
    )
    world = _world(env=BOTH_ON)
    tried = _try(world, brief, 0)
    # the tracks are in seconds of the final video: the avatar before moves the photo too
    other = _world(env=BOTH_ON)
    plain = _clip((_own(4.0), _block(0, 5), _own(10.0, OTHER)), (_entry(5),))
    first = _create(other, plain, avatar_blocks=(_at(0),))
    clip = _brief_of(other, first.clip_id)
    waited = virtual_brief(clip, clip.media.clip_avatar_plan, TENANT_ID)
    lead = waited.media.segments[0].output_seconds
    moved = _clip(
        (_own(4.0), _block(0, 5), _own(10.0, OTHER)),
        (_entry(5),),
        references_version=1,
        clip_references=(_photo("a", 4.5 + lead, 8.0 + lead),),
    )
    made = _create(world, moved, avatar_blocks=(_at(0),))
    assert lead > 0 and tried.draft_id in made.part_ids
    assert len(_charge_rows_of(world, tried.draft_id)) == 1


def test_a_chain_tried_is_still_adopted_after_another_block_moves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    from qualify_api.creative import parts

    monkeypatch.setattr(parts, "check_split_parts_for_tenant", lambda **_: None)
    # both from one take of the reel, the second starting on the first one's last cut
    take = {"analysis_id": uuid4(), "shot_indexes": (1,)}
    entries = (_entry(5, **take), _entry(5, mode="extend", original_mode="extend", **take))

    def chain(lead: float) -> Any:
        segments = (_own(lead), _block(0), _block(1))
        return _tracked(
            _photo("a", lead + 0.5, lead + 4.0),
            _photo("b", lead + 5.5, lead + 9.0),
            segments=segments,
            entries=entries,
        )

    world = _world()
    tried = _try(world, chain(4.0), 1)
    tries = set(world.repo.drafts)
    assert len(tries) == 2
    made = _create(world, chain(2.0))
    assert tried.draft_id in made.part_ids and set(made.part_ids) == tries
    assert len(_price_rows(world)) == 3


@pytest.mark.parametrize("change", ["photo", "order", "not_under"])
def test_what_the_part_looks_at_changes_its_fingerprint(change: str) -> None:
    before = _tracked(_photo("a", 4.5, 6.0), _photo("b", 6.0, 8.0))
    after = {
        "photo": _tracked(_photo("c", 4.5, 6.0), _photo("b", 6.0, 8.0)),
        "order": _tracked(_photo("b", 4.5, 6.0), _photo("a", 6.0, 8.0)),
        "not_under": _tracked(_photo("a", 4.5, 6.0), _photo("b", 0.0, 3.0)),
    }[change]
    assert _fingerprint(after) != _fingerprint(before)


def test_trimming_the_own_video_an_extend_continues_changes_its_fingerprint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    monkeypatch.setenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, "on")

    def after_own(seconds: float) -> Any:
        segments = (_own(seconds, transition_in=None), _block(0))
        return _clip(segments, (_entry(mode="extend"),))

    assert _fingerprint(after_own(3.0), 0) != _fingerprint(after_own(4.0), 0)
