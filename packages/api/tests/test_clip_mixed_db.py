"""m-25354788 (ADR 50 §14, step 4) against Postgres: the money and the approval of a Clip
with avatar blocks AND «parte con IA» blocks.

One «Crear» charges once (the Clip's price and one vista previa per AI part; the avatars at
weight 0); a part that fails gives back only its own preview; a Clip that fails gives back
the previews of ALL its parts and never touches an avatar (charged only on approval);
approving charges the avatars' seconds and the parts' together, all or nothing; the finals
are ordered for the AI parts only and the assembly with them keeps the track order and the
joins; and the joint wait writes one mail row per Clip and pass. No vendor, no render."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.creations import weight_for
from qualify_creative.schemas import EffectUse, SourceSegment, VideoPartPlan
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative import clip_avatar_mail as cm
from qualify_api.creative import clip_final as cf
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.media import MediaWrite
from qualify_api.creative.service import VariantWrite
from qualify_api.creative.video_pipeline.recipe import CLIP_BLOCK_TRANSITIONS_SWITCH

from .test_clip_ai_parts_db import _avatar, _clip, _count, _world
from .test_clip_avatar_db import _fail_block
from .test_clip_avatar_mail_db import RecordingMailer, _member, _rows, _send

pytestmark = pytest.mark.db

FADE = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.5})


def _key(tenant: UUID, draft: UUID) -> str:
    return f"t/{tenant}/generated/{draft}/r1/video.mp4"


def _made(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A mixed Clip created in ONE «Crear»: the owner's stretch, an avatar (slot 3, after
    the owner's stretch) and two AI parts, the second one blending in with a fade."""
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
    made = world["service"].create_clip_with_ai_parts(
        tenant_id=tenant,
        brand_id=brand,
        user_id=world["user"],
        brief=base.model_copy(update={"media": media}),
        avatar_blocks=(_avatar(at=1),),
    )
    content = world["service"]._content  # noqa: SLF001
    return {**world, "made": made, "content": content, "repo": content.repository, "own": own}


def _variant() -> VariantWrite:
    return VariantWrite(
        ordinal=0,
        copy={"hook": "", "caption": "Pruébala hoy", "script": ""},
        fidelity={"passed": True, "hard_failures": []},
        model_id="none",
        model_revision=None,
    )


def _video(key: str, provider: str, params: dict[str, Any]) -> MediaWrite:
    return MediaWrite(
        position=0,
        media_type="video",
        media_url=key,
        object_key=key,
        width=480,
        height=854,
        aspect_ratio="9:16",
        model_id="dreamina-seedance-2-0" if provider == "seedance" else "omnihuman-1.5",
        provider=provider,
        ai_generated=True,
        params=params,
    )


def _finish(world: dict[str, Any], draft: UUID, media: MediaWrite) -> None:
    world["repo"].finish_generation(
        tenant_id=world["tenant"],
        draft_id=draft,
        brand_id=world["brand"],
        new_status="generated",
        failure_reason=None,
        variants=(_variant(),),
        usage=(),
        spent_usd=Decimal(0),
        media=(media,),
    )


def _part_made(world: dict[str, Any], part: UUID) -> None:
    """The part's 480p vendor draft, as the worker leaves it."""
    draft = {
        "status": "draft",
        "task_id": f"cgt-{part}",
        "created_at": time.time(),
        "model": "dreamina-seedance-2-0",
        "duration_seconds": 5,
        "finish": "video",
    }
    params = {"duration_seconds": 5.0, "part": {"seconds": 5, "mode": "reference"}, "draft": draft}
    _finish(world, part, _video(_key(world["tenant"], part), "seedance", params))


def _avatar_made(world: dict[str, Any], block: UUID) -> None:
    params = {"duration_seconds": 4.2, "model_revision": "omni15"}
    _finish(world, block, _video(_key(world["tenant"], block), "omnihuman", params))


def _everything_made(world: dict[str, Any]) -> None:
    for part in world["made"].part_ids:
        _part_made(world, part)
    _avatar_made(world, world["made"].block_ids[0])


def _rows_of(tenant: UUID, draft: UUID) -> Any:
    with tenant_session(tenant) as session:
        return session.execute(
            text("""
            SELECT status, weight, previews, videos, video_seconds, videos_charged_at
            FROM creation_charges WHERE draft_id = :d AND revision = 1
        """),
            {"d": draft},
        ).one()


def _previews_per_part() -> int:
    from qualify_creative.creations import load_weights

    return 1 if load_weights().monthly_preview_quota > 0 else 0


# -- 1. one «Crear» charges once ---------------------------------------------------------


def test_a_mixed_create_charges_the_clip_and_one_preview_per_part_and_the_avatar_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    clip_brief = world["repo"].get_brief(
        tenant_id=tenant,
        brief_id=world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id).brief_id,
    )
    price = weight_for(clip_brief)
    clip = _rows_of(tenant, made.clip_id)
    assert (clip.status, clip.weight, clip.videos) == ("charged", price.weight, 0)
    previews = _previews_per_part()
    for part in made.part_ids:
        row = _rows_of(tenant, part)
        assert (row.status, row.previews, row.videos, row.video_seconds) == (
            "charged",
            previews,
            0,
            0,
        )
    (block,) = made.block_ids
    row = _rows_of(tenant, block)  # the avatar: weight 0, its seconds wait for the approval
    assert (row.status, row.weight, row.previews, row.videos, row.video_seconds) == (
        "charged",
        0,
        0,
        0,
        0,
    )
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == 4  # one row per draft
    assert ca.PostgresClipAvatarStore().blocks_made_today(tenant_id=tenant) == 1


# -- 2. one part fails: only its preview comes back ----------------------------------------


def test_a_part_failing_gives_back_only_its_preview_and_never_touches_the_avatar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    first, second = made.part_ids
    (block,) = made.block_ids
    before = {d: _rows_of(tenant, d) for d in (made.clip_id, second, block)}
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE content_drafts SET status = 'failed', failure_reason = 'provider_error' "
                "WHERE id = :p"
            ),
            {"p": first},
        )
    content._refund_if_not_delivered(tenant_id=tenant, draft_id=first, revision=1)  # noqa: SLF001
    assert _rows_of(tenant, first).status == "refunded"
    for draft, row in before.items():
        assert _rows_of(tenant, draft) == row  # the Clip, the other part, the avatar: as were
    # the avatar still counts toward the day's cap: nothing of it was freed or spent
    assert ca.PostgresClipAvatarStore().blocks_made_today(tenant_id=tenant) == 1
    assert (
        _count(
            tenant, "SELECT status = 'drafting' FROM content_drafts WHERE id = :c", c=made.clip_id
        )
        == 1
    )  # the Clip waits for the owner, not failed
    # the ledger never gives back twice
    content._refund_if_not_delivered(tenant_id=tenant, draft_id=first, revision=1)  # noqa: SLF001
    assert _rows_of(tenant, first).status == "refunded"


# -- 3. the Clip fails: every part's preview back, the avatar's seconds untouched -------------


def _statuses(world: dict[str, Any]) -> dict[str, list[str]]:
    made, tenant = world["made"], world["tenant"]
    return {
        "parts": [_rows_of(tenant, p).status for p in made.part_ids],
        "avatar": [_rows_of(tenant, b).status for b in made.block_ids],
    }


def test_a_clip_failed_by_an_expired_avatar_gives_back_all_its_parts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    (block,) = made.block_ids
    _part_made(world, made.part_ids[0])  # one part made, the other still being made
    t0 = datetime.now(UTC).replace(microsecond=0)
    content._clip_avatar_clock = lambda: t0  # noqa: SLF001
    _fail_block(tenant, block)

    def one_pass() -> None:
        try:
            content.run_generation(tenant_id=tenant, draft_id=made.clip_id)
        except ca.ClipBlocksWait:
            pass

    one_pass()  # the failure is seen: the owner's 72 h start
    assert _statuses(world) == {"parts": ["charged", "charged"], "avatar": ["charged"]}
    content._clip_avatar_clock = lambda: t0 + timedelta(hours=72)  # noqa: SLF001
    one_pass()
    with tenant_session(tenant) as session:
        clip = session.execute(
            text("SELECT status, failure_reason FROM content_drafts WHERE id = :c"),
            {"c": made.clip_id},
        ).one()
    assert (clip.status, clip.failure_reason) == ("failed", ca.AVATAR_BLOCK_FAILED)
    # ALL its parts' previews are back (the made one and the one still being made) ...
    assert _statuses(world)["parts"] == ["refunded", "refunded"]
    # ... and the avatar's row is as it was: nothing was ever charged for its seconds
    row = _rows_of(tenant, block)
    assert (row.videos, row.video_seconds, row.weight) == (0, 0, 0)


def test_a_clip_failing_for_any_reason_gives_back_every_parts_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`_give_back_ai_parts_of_failed_clip`: a Clip whose assembly broke (not a part,
    not the avatar) still gives back every part's preview, and only those."""
    world = _made(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    _everything_made(world)
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE content_drafts SET status = 'failed', failure_reason = 'render_error' "
                "WHERE id = :c"
            ),
            {"c": made.clip_id},
        )
    clip = world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id)
    content._give_back_ai_parts_of_failed_clip(tenant, clip)  # noqa: SLF001
    assert _statuses(world) == {"parts": ["refunded", "refunded"], "avatar": ["charged"]}
    assert _rows_of(tenant, made.block_ids[0]).videos == 0
    content._give_back_ai_parts_of_failed_clip(tenant, clip)  # noqa: SLF001
    assert _statuses(world)["parts"] == ["refunded", "refunded"]  # never twice


def test_a_retry_charged_before_the_failure_write_comes_back_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review of m-25354788: the failure was decided on revision r of a part, and an
    «Intentar de nuevo» charged r+1 before the write. The write reads the children under
    their lock and gives back every preview still charged: r+1 comes back, and r only once."""
    world = _made(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    stale = cap.PostgresAiPartsStore().parts_of(tenant_id=tenant, clip_id=made.clip_id)
    assert {row.revision for row in stale} == {1}
    part = made.part_ids[0]
    with tenant_session(tenant) as session:
        session.execute(
            text("""
            INSERT INTO creation_charges
                (id, tenant_id, brand_id, draft_id, revision, request_kind, weight,
                 monthly_quota, weights_version, pricing_table_version, period_month, status,
                 previews, monthly_preview_quota, videos, video_seconds, monthly_video_quota)
            SELECT gen_random_uuid(), tenant_id, brand_id, draft_id, 2, request_kind, weight,
                   monthly_quota, weights_version, pricing_table_version, period_month, status,
                   previews, monthly_preview_quota, videos, video_seconds, monthly_video_quota
            FROM creation_charges WHERE draft_id = :d AND revision = 1
        """),
            {"d": part},
        )
        session.execute(text("UPDATE content_drafts SET revision = 2 WHERE id = :d"), {"d": part})
    clip = world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id)
    content._fail_clip_giving_back(  # noqa: SLF001
        tenant, clip, reason=cap.AI_PART_EXPIRED, detail=cap.AI_PART_EXPIRED_TEXT, parts=stale
    )
    with tenant_session(tenant) as session:
        states = session.execute(
            text("SELECT revision, status FROM creation_charges WHERE draft_id = :d ORDER BY 1"),
            {"d": part},
        ).all()
    assert [(r.revision, r.status) for r in states] == [(1, "refunded"), (2, "refunded")]
    assert _statuses(world) == {"parts": ["refunded", "refunded"], "avatar": ["charged"]}
    content._give_back_ai_parts_of_failed_clip(tenant, clip)  # noqa: SLF001
    assert _statuses(world)["parts"] == ["refunded", "refunded"]  # never twice


def _copy_charge(tenant: UUID, source: UUID, draft: UUID, **set_: Any) -> None:
    """A charge row for `draft` shaped as `source`'s revision 1, with `set_` overrides."""
    with tenant_session(tenant) as session:
        session.execute(
            text("""
            INSERT INTO creation_charges
                (id, tenant_id, brand_id, draft_id, revision, request_kind, weight,
                 monthly_quota, weights_version, pricing_table_version, period_month, status,
                 previews, monthly_preview_quota, videos, video_seconds, monthly_video_quota)
            SELECT gen_random_uuid(), tenant_id, brand_id, :n, revision, request_kind, weight,
                   monthly_quota, weights_version, pricing_table_version, period_month, status,
                   previews, monthly_preview_quota, videos, video_seconds, monthly_video_quota
            FROM creation_charges WHERE draft_id = :s AND revision = 1
        """),
            {"n": draft, "s": source},
        )
        for column, value in set_.items():
            session.execute(
                text(f"UPDATE creation_charges SET {column} = :v WHERE draft_id = :n"),  # noqa: S608
                {"v": value, "n": draft},
            )


def test_scenes_expiring_keeps_the_made_scene_charged_and_gives_back_the_failed_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """m-25354788 (review): `ScenesExpired` fails the Clip with `stop_children`. The general
    give-back reads only the Clip's AI parts, never an approval charge: a scene already made
    keeps its own charge (P2) and the failed one comes back through the gate's `give_back`."""
    from qualify_creative.schemas import (
        CharacterSceneBackground,
        CharacterSceneItem,
        CharacterSceneProduct,
    )

    from qualify_api.creative import character_scene as cs

    world = _made(monkeypatch)
    tenant, made, content, repo = world["tenant"], world["made"], world["content"], world["repo"]
    clip = repo.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    clip_brief = repo.get_brief(tenant_id=tenant, brief_id=clip.brief_id)
    done, failed = uuid4(), uuid4()
    for slot, draft, status in ((5, done, "generated"), (6, failed, "failed")):
        item = CharacterSceneItem(
            character_id=uuid4(),
            product=CharacterSceneProduct(product_id=uuid4(), photo_key=f"uploads/{tenant}/p.jpg"),
            background=CharacterSceneBackground(key=f"uploads/{tenant}/l.jpg"),
            line="¡Mira esto!",
            start=float(slot),
            duration=5,
        )
        repo.insert_brief_and_draft(
            tenant_id=tenant,
            user_id=world["user"],
            brief=cs.scene_brief(clip_brief, item),
            voice_profile_version=1,
            pipeline_version="creative-v1",
            draft_id=draft,
            parent_draft_id=made.clip_id,
            part_index=slot,
        )
        _copy_charge(tenant, made.part_ids[0], draft)
        with tenant_session(tenant) as session:
            session.execute(
                text("UPDATE content_drafts SET status = :s WHERE id = :d"),
                {"s": status, "d": draft},
            )
    # an approval charge on an AI part is never given back from here (A2)
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE creation_charges SET videos = 1, video_seconds = 5, "
                "videos_charged_at = now(), videos_period_month = period_month "
                "WHERE draft_id = :d"
            ),
            {"d": made.part_ids[1]},
        )
    content._fail_waiting_clip(  # noqa: SLF001
        tenant,
        clip,
        reason=cs.SCENE_FAILED,
        detail=cs.SCENE_FAILED_TEXT,
        give_back=[(failed, 1)],
        stop_children=True,
    )
    assert _rows_of(tenant, done).status == "charged"  # made: keeps its own (P2)
    assert _rows_of(tenant, failed).status == "refunded"  # never delivered: back
    assert _rows_of(tenant, made.part_ids[0]).status == "refunded"  # an AI part: back
    assert _rows_of(tenant, made.part_ids[1]).status == "charged"  # an approval charge: kept
    assert _rows_of(tenant, made.block_ids[0]).status == "charged"  # the avatar: untouched


# -- 4. approving: avatar seconds and parts together, all or nothing ------------------------


def _assembled(world: dict[str, Any]) -> Any:
    """Both kinds made, the Clip taking them in a new brief and made from it: the Clip
    waits for the owner's approval. Returns (clip record, its variant)."""
    tenant, made, content, repo = world["tenant"], world["made"], world["content"], world["repo"]
    _everything_made(world)
    record = repo.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    asked = repo.get_brief(tenant_id=tenant, brief_id=record.brief_id)
    fresh, brief = content._clip_children_ready(tenant, record, asked)  # noqa: SLF001
    world["brief"] = brief
    key = f"t/{tenant}/generated/{made.clip_id}/r1/local.mp4"
    _finish(world, fresh.id, _video(key, "qualify", {"local": {}}))
    (variant,) = repo.variants_for(tenant_id=tenant, draft_id=made.clip_id)
    return fresh, variant


def _drain_month_to(world: dict[str, Any], left: int) -> None:
    """Spend the business's month of video until `left` is all that is left."""
    tenant, brand, made = world["tenant"], world["brand"], world["made"]
    ledger = world["content"].creations
    now = ledger.balance(tenant_id=tenant, brand_id=brand).videos_left
    assert now > left, "the plan's month is smaller than this test needs"
    ledger.charge_videos(
        tenant_id=tenant,
        brand_id=brand,
        draft_id=made.clip_id,
        revision=1,
        videos=now - left,
        seconds=now - left,
    )
    assert ledger.balance(tenant_id=tenant, brand_id=brand).videos_left == left


def test_approving_charges_the_avatar_and_the_parts_together_or_not_at_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    ledger, user = content.creations, world["user"]
    _, variant = _assembled(world)
    (block,) = made.block_ids
    charged_rows = (*made.part_ids, block)
    # 10 s of parts and the avatar's seconds need more than the 9 s left; each alone fits
    _drain_month_to(world, 9)
    with pytest.raises(NotEnoughCreations):
        content.approve(
            tenant_id=tenant, draft_id=made.clip_id, variant_id=variant.id, user_id=user
        )
    for draft in charged_rows:
        row = _rows_of(tenant, draft)
        assert (row.videos, row.video_seconds, row.videos_charged_at) == (0, 0, None)
    assert world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id).status == "generated"
    for part in made.part_ids:
        assert world["repo"].get_draft(tenant_id=tenant, draft_id=part).status == "generated"
    assert _final_jobs(tenant, made) == {}
    assert ledger.balance(tenant_id=tenant, brand_id=world["brand"]).videos_left == 9

    # the month grows back: the same approval charges all of it, once
    assert ledger.uncharge_videos(tenant_id=tenant, draft_id=made.clip_id, revision=1)
    before = ledger.balance(tenant_id=tenant, brand_id=world["brand"]).videos_left
    content.approve(tenant_id=tenant, draft_id=made.clip_id, variant_id=variant.id, user_id=user)
    assert world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id).status == "approved"
    rows = {d: _rows_of(tenant, d) for d in charged_rows}
    assert all(row.videos == 1 and row.video_seconds > 0 for row in rows.values())
    assert all(row.videos_charged_at is not None for row in rows.values())
    spent = sum(row.video_seconds for row in rows.values())
    assert ledger.balance(tenant_id=tenant, brand_id=world["brand"]).videos_left == before - spent
    # a double tap: nothing more charged
    content.approve(tenant_id=tenant, draft_id=made.clip_id, variant_id=variant.id, user_id=user)
    assert {d: _rows_of(tenant, d) for d in charged_rows} == rows


def _final_jobs(tenant: UUID, made: Any) -> dict[UUID, int]:
    out: dict[UUID, int] = {}
    for draft in (made.clip_id, *made.part_ids, *made.block_ids):
        n = _count(
            tenant,
            "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND kind = 'final'",
            d=draft,
        )
        if n:
            out[draft] = n
    return out


# -- 5. the finals: 1080p for the parts only, the assembly in track order ------------------------


def test_the_finals_are_ordered_for_the_ai_parts_only(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _made(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    _, variant = _assembled(world)
    content.approve(
        tenant_id=tenant, draft_id=made.clip_id, variant_id=variant.id, user_id=world["user"]
    )
    assert set(_final_jobs(tenant, made)) == set(made.part_ids)  # never the avatar, nor the Clip
    (video,) = [
        m
        for m in world["repo"].media_for(tenant_id=tenant, draft_id=made.clip_id)
        if m.media_type == "video"
    ]
    assert video.params["draft"]["status"] == cf.CLIP_FINAL_PENDING
    assert video.params["draft"]["children"] == [str(p) for p in made.part_ids]  # no avatar


def _final_of(tenant: UUID, part: UUID, slot: int, seconds: float) -> cf.ChildFinal:
    return cf.ChildFinal(
        kind="ai_part",
        draft_id=part,
        slot=slot,
        revision=1,
        asset_id=uuid4(),
        preview_key=_key(tenant, part),
        final_key=f"t/{tenant}/generated/{part}/r1/final.mp4",
        seconds=seconds,
    )


def test_the_final_assembly_keeps_the_track_order_the_avatar_and_the_joins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made(monkeypatch)
    tenant, made = world["tenant"], world["made"]
    _assembled(world)
    brief = world["brief"]
    first, second = made.part_ids
    (block,) = made.block_ids
    swaps = {
        _key(tenant, first): _final_of(tenant, first, 1, 4.9),
        _key(tenant, second): _final_of(tenant, second, 2, 5.0),
    }
    final = cf.final_brief(brief, swaps)
    before, after = brief.media.segments, final.media.segments
    # track order: the owner's stretch, the avatar (slot 3's place), the two parts
    assert [s.key for s in before] == [
        world["own"],
        _key(tenant, block),
        _key(tenant, first),
        _key(tenant, second),
    ]
    assert [s.key for s in after] == [
        world["own"],
        _key(tenant, block),  # the avatar's span stays as it is: the 1080p is for parts
        swaps[_key(tenant, first)].final_key,
        swaps[_key(tenant, second)].final_key,
    ]
    assert after[0] == before[0] and after[1] == before[1]
    # the same joins: the second part still blends in with its fade, the others cut
    assert [s.transition_in for s in after] == [s.transition_in for s in before]
    assert after[3].transition_in == FADE
    # the same cut, trimmed only where the final is a hair shorter
    assert (after[2].start_s, after[2].end_s) == (0, 4.9)
    assert (after[3].start_s, after[3].end_s) == (0, 5)
    assert final.media.clip_avatar_plan == brief.media.clip_avatar_plan == ()
    assert cap.has_ai_part_blocks(brief) is False  # the preview played files, not entries


# -- 6. the joint wait, end to end ---------------------------------------------------------------


def test_both_kinds_failing_in_one_pass_are_one_wait_and_one_mail_row_per_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made(monkeypatch)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    _member(tenant, world["user"])
    (block,) = made.block_ids
    first = made.part_ids[0]
    t0 = datetime.now(UTC).replace(microsecond=0)
    content._clip_avatar_clock = lambda: t0  # noqa: SLF001
    _part_made(world, made.part_ids[1])
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE content_drafts SET status = 'failed', failure_reason = 'provider_error' "
                "WHERE id = :p"
            ),
            {"p": first},
        )
    _fail_block(tenant, block)

    def one_pass() -> None:
        try:
            content.run_generation(tenant_id=tenant, draft_id=made.clip_id)
        except ca.ClipBlocksWait:
            pass

    one_pass()
    for _ in range(2):  # read again: nothing new
        one_pass()
    (row,) = _rows(tenant)  # ONE row for the Clip and the pass, both kinds in it
    assert row.failed_at == t0 and set(row.block_ids) == {first, block}
    assert row.idempotency_key == cm.failure_key(tenant, made.clip_id, row.kind, t0)
    # one wait: the Clip is still drafting (it never failed), with one sign of life
    assert (
        _count(
            tenant, "SELECT status = 'drafting' FROM content_drafts WHERE id = :c", c=made.clip_id
        )
        == 1
    )
    mailer = RecordingMailer()
    assert _send(tenant, mailer, t0 + timedelta(minutes=1)) == 1
    assert _send(tenant, mailer, t0 + timedelta(minutes=2)) == 0
    (mail,) = mailer.sent
    assert f"/drafts/{made.clip_id}" in mail.text

    # a later pass with a NEW failure (the avatar retried and failing again) is one more row
    t1 = t0 + timedelta(hours=2)
    content._clip_avatar_clock = lambda: t1  # noqa: SLF001
    service = ca.ClipAvatarService(content, env={ca.PRESENTER_SWITCH: "on"})
    service.retry_block(
        tenant_id=tenant, user_id=world["user"], clip_id=made.clip_id, block_id=block
    )
    _fail_block(tenant, block)
    one_pass()
    assert [r.failed_at for r in _rows(tenant)] == [t0, t1]
