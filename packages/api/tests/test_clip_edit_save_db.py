"""m-25389196 against Postgres: saving «Editar video» (`ClipAiPartActions.rearrange`).

Another business cannot save; saving over an old version or twice writes one version; an
approved Clip with its finals on the way is left alone; and an avatar moved or
removed is not made again and its seconds are charged once, also when the Clip had been
approved before — with no 1080p ordered twice. No vendor, no render, no R2."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import SourceSegment
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative.clip_ai_part_actions import ClipAiPartActions
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.parts import PartChangeRefused
from qualify_api.creative.service import UnknownDraft

from .test_clip_ai_parts_db import _count
from .test_clip_approved_edit_db import _calendar
from .test_clip_mixed_db import (
    _assembled,
    _charges_of,
    _final_jobs,
    _finish,
    _made,
    _rows_of,
    _video,
)
from .test_unfinishable_db import _used

pytestmark = pytest.mark.db


def _brief(world: dict[str, Any]) -> Any:
    repo, tenant = world["repo"], world["tenant"]
    draft = repo.get_draft(tenant_id=tenant, draft_id=world["made"].clip_id)
    return repo.get_brief(tenant_id=tenant, brief_id=draft.brief_id)


def _save(world: dict[str, Any], segments: Any, **more: Any) -> None:
    ClipAiPartActions(world["content"]).rearrange(
        tenant_id=more.pop("tenant_id", world["tenant"]),
        user_id=world["user"],
        clip_id=world["made"].clip_id,
        segments=tuple(segments),
        **more,
    )


def _revision(world: dict[str, Any], draft: UUID) -> int:
    return int(world["repo"].get_draft(tenant_id=world["tenant"], draft_id=draft).revision)


def _jobs(tenant: UUID, draft: UUID) -> int:
    return _count(tenant, "SELECT count(*) FROM creative_jobs WHERE draft_id = :d", d=draft)


def _approve(world: dict[str, Any]) -> None:
    tenant, clip = world["tenant"], world["made"].clip_id
    (variant,) = world["repo"].variants_for(tenant_id=tenant, draft_id=clip)
    world["content"].approve(
        tenant_id=tenant, draft_id=clip, variant_id=variant.id, user_id=world["user"]
    )


def _stretches(world: dict[str, Any]) -> list[dict[str, Any]]:
    """The stretches a video records it was made of, as the assembly does."""
    return [s.model_dump(mode="json") for s in _brief(world).media.segments]


def _laid(world: dict[str, Any]) -> None:
    """The Clip's shown video records the stretches of its recipe."""
    with tenant_session(world["tenant"]) as session:
        session.execute(
            text("""
            UPDATE image_assets a SET params = jsonb_set(
                COALESCE(a.params, '{}'::jsonb), '{local}',
                jsonb_build_object('segments', CAST(:s AS jsonb)))
            FROM content_drafts d
            WHERE d.id = a.draft_id AND d.id = :c AND a.media_type = 'video'
              AND a.version_id IS NOT DISTINCT FROM d.active_version_id
        """),
            {"c": world["made"].clip_id, "s": json.dumps(_stretches(world))},
        )


def _new_version_made(world: dict[str, Any]) -> None:
    """The Clip's saved version came out, as the worker leaves it."""
    tenant, clip = world["tenant"], world["made"].clip_id
    key = f"t/{tenant}/generated/{clip}/r{_revision(world, clip)}/local.mp4"
    _finish(world, clip, _video(key, "qualify", {"local": {"segments": _stretches(world)}}))
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :c"), {"c": clip}
        )


def test_another_business_cannot_save(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _made(monkeypatch)
    _assembled(world)
    before = _brief(world)
    with pytest.raises(UnknownDraft):
        _save(world, before.media.segments, tenant_id=uuid4())
    assert _revision(world, world["made"].clip_id) == 1 and _brief(world) == before


def test_saving_twice_or_over_an_old_version_writes_one_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made(monkeypatch)
    _assembled(world)
    tenant, clip = world["tenant"], world["made"].clip_id
    segments = _brief(world).media.segments
    _save(world, segments, expected_revision=1)
    charges, jobs = _charges_of(tenant, clip), _jobs(tenant, clip)
    with pytest.raises(ClipAiPartsRefused) as refused:
        _save(world, segments, expected_revision=1)
    assert refused.value.code == "clip_busy"
    _new_version_made(world)
    with pytest.raises(ClipAiPartsRefused) as refused:
        _save(world, segments, expected_revision=1)
    assert refused.value.code == "clip_moved"
    assert _revision(world, clip) == 2
    assert (_charges_of(tenant, clip), _jobs(tenant, clip)) == (charges, jobs)


def test_a_scheduled_clip_is_refused_by_the_calendar_and_spends_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Clip still reads `generated`: only the fence around the write sees the event."""
    world = _made(monkeypatch)
    _assembled(world)
    tenant, clip, repo = world["tenant"], world["made"].clip_id, world["repo"]

    def sql(statement: str, **params: Any) -> None:
        with tenant_session(tenant) as session:
            session.execute(text(statement), params)

    _calendar(
        SimpleNamespace(
            tenant=tenant, brand=world["brand"], user=world["user"], clip=clip, sql=sql
        ),
        "scheduled",
    )
    before = _brief(world)
    charges, jobs = _charges_of(tenant, clip), _jobs(tenant, clip)
    builds = repo.local_builds_today(tenant_id=tenant)
    with pytest.raises(PartChangeRefused):
        _save(world, before.media.segments, expected_revision=1)
    assert _revision(world, clip) == 1 and _brief(world) == before
    assert (_charges_of(tenant, clip), _jobs(tenant, clip)) == (charges, jobs)
    assert repo.local_builds_today(tenant_id=tenant) == builds


def test_an_approved_clip_with_finals_on_the_way_is_left_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made(monkeypatch)
    _assembled(world)
    _approve(world)
    tenant, made = world["tenant"], world["made"]
    finals = _final_jobs(tenant, made)
    drafts = (made.clip_id, *made.part_ids, *made.block_ids)
    rows = {d: _rows_of(tenant, d) for d in drafts}
    with pytest.raises(ClipAiPartsRefused) as refused:
        _save(world, _brief(world).media.segments)
    assert refused.value.code == "clip_busy"
    assert _final_jobs(tenant, made) == finals
    assert {d: _rows_of(tenant, d) for d in drafts} == rows
    assert _revision(world, made.clip_id) == 1


def _plain(segments: list[SourceSegment]) -> list[SourceSegment]:
    """The first block keeps no join."""
    return [segments[0].model_copy(update={"transition_in": None}), *segments[1:]]


@pytest.mark.parametrize("approved_before", [False, True])
@pytest.mark.parametrize("change", ["move", "remove"])
def test_an_avatar_edited_is_charged_once_and_no_final_is_ordered_twice(
    monkeypatch: pytest.MonkeyPatch, change: str, approved_before: bool
) -> None:
    world = _made(monkeypatch)
    _assembled(world)
    tenant, made, content = world["tenant"], world["made"], world["content"]
    (block,) = made.block_ids
    children = (*made.part_ids, block)
    if approved_before:
        _approve(world)
        paid = _used(world)
        content.reject(
            tenant_id=tenant, draft_id=made.clip_id, reason="otra", user_id=world["user"]
        )
    charged = {d: _rows_of(tenant, d) for d in children}
    jobs = {d: _jobs(tenant, d) for d in children}
    own, avatar, first, second = _brief(world).media.segments
    segments = {
        "move": [own, first, second, avatar],
        "remove": [own, first, second],
    }[change]
    _save(world, _plain(segments), expected_revision=_revision(world, made.clip_id))
    assert {d: _jobs(tenant, d) for d in children} == jobs
    assert _revision(world, block) == 1
    _new_version_made(world)
    _approve(world)

    # m-25460119: the discard cancelled the finals still in line; only the new ones stand
    cancelled = 1 if approved_before else 0
    assert _final_jobs(tenant, made) == {part: 1 + cancelled for part in made.part_ids}
    for part in made.part_ids:
        live = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND status <> 'cancelled'"
        assert _count(tenant, f"{live} AND kind = 'final'", d=part) == 1
    if approved_before:
        assert {d: _rows_of(tenant, d) for d in children} == charged
        # `_rows_of` reads revision 1 alone: the whole month's use is the same, once
        assert _used(world) == paid
        return
    row = _rows_of(tenant, block)
    expected = {"move": (1, 5), "remove": (0, 0)}[change]
    assert (row.videos, row.video_seconds) == expected
    assert all(_rows_of(tenant, part).videos == 1 for part in made.part_ids)
