"""m-25129407 against Postgres: the owner's actions on a Clip's AI parts write in ONE
transaction under the Clip's fence — the charge first, then the part's new revision, its
queued job, and (on a made Clip) the Clip's next version with its local-build row; a
refusal writes nothing; the same tap twice makes one attempt; the store finds a part's
files and never another business's (RLS). No vendor is called."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import SourceSegment, VideoPartPlan
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative import creations, parts
from qualify_api.creative import models as orm
from qualify_api.creative.dispatch import reap_stale_drafts
from qualify_api.creative.media import MediaWrite
from qualify_api.creative.part_extend import EXTEND_SWITCH
from qualify_api.creative.queue_dispatch import CheckpointError
from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX, RECENT_OPENINGS, _openings
from qualify_api.creative.video_pipeline.ai_parts import CLIP_AI_PARTS_SWITCH

from .test_clip_ai_parts import (
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_clip_ai_parts_db import _clip, _count, _create
from .test_clip_ai_parts_db import _world as _parts_world
from .test_clip_keeps_text import _Producer
from .test_clip_mixed_db import _make_stale

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
]


def _world(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    world = _parts_world(monkeypatch)
    content = world["service"]._content  # noqa: SLF001
    world["actions"] = act.ClipAiPartActions(content)
    world["content"] = content
    return world


def _status(tenant: UUID, draft: UUID) -> tuple[str, int]:
    with tenant_session(tenant) as session:
        row = session.execute(
            text("SELECT status, revision FROM content_drafts WHERE id = :d"), {"d": draft}
        ).first()
    assert row is not None
    return str(row.status), int(row.revision)


def _fail(tenant: UUID, part: UUID) -> None:
    with tenant_session(tenant) as session:
        session.execute(
            text("""
            UPDATE content_drafts SET status = 'failed', failure_reason = 'provider_error'
            WHERE id = :p
        """),
            {"p": part},
        )
        session.execute(
            text("UPDATE creative_jobs SET status = 'failed' WHERE draft_id = :p"), {"p": part}
        )
    # its generation's own refund at its revision
    from qualify_api.creative.creations import PostgresCreationsLedger

    PostgresCreationsLedger().refund(
        tenant_id=tenant, draft_id=part, revision=1, reason="provider_error"
    )


def _made(tenant: UUID, part: UUID) -> str:
    key = f"t/{tenant}/generated/{part}/r1/video.mp4"
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :p"), {"p": part}
        )
        session.execute(
            text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :p"), {"p": part}
        )
        session.add(
            orm.ImageAsset(
                tenant_id=tenant,
                draft_id=part,
                media_url=key,
                object_key=key,
                media_type="video",
                provider="seedance",
                model_id="dreamina-seedance-2-0",
                params={"duration_seconds": 5.0, "part": {"seconds": 5, "mode": "reference"}},
            )
        )
    return key


def test_retry_writes_the_part_again_in_one_go_and_a_double_tap_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(monkeypatch)
    tenant, user = world["tenant"], world["user"]
    made = _create(world)
    part = made.part_ids[0]
    _fail(tenant, part)
    brief_before = (
        world["content"].repository.get_draft(tenant_id=tenant, draft_id=made.clip_id).brief_id
    )
    args = {"tenant_id": tenant, "user_id": user, "clip_id": made.clip_id, "part_id": part}
    assert world["actions"].retry_part(**args) == part
    assert _status(tenant, part) == ("drafting", 2)
    charge = "SELECT count(*) FROM creation_charges WHERE draft_id = :d AND revision = 2"
    assert _count(tenant, charge, d=part) == 1
    queued = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND status = 'queued'"
    assert _count(tenant, queued, d=part) == 1
    # the waiting Clip's brief is written again: a pass that read before cannot fail it
    clip = world["content"].repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    assert clip.brief_id != brief_before and clip.status == "drafting"
    # the same tap again: one attempt
    assert world["actions"].retry_part(**args) == part
    assert _status(tenant, part) == ("drafting", 2)
    assert _count(tenant, queued, d=part) == 1
    assert _count(tenant, "SELECT count(*) FROM creation_charges WHERE draft_id = :d", d=part) == 2


def test_a_refused_retry_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant, user = world["tenant"], world["user"]
    made = _create(world)
    part = made.part_ids[0]
    _fail(tenant, part)
    charges = _count(tenant, "SELECT count(*) FROM creation_charges")
    monkeypatch.setenv(CLIP_AI_PARTS_SWITCH, "off")
    with pytest.raises(cap.ClipAiPartsRefused):
        world["actions"].retry_part(
            tenant_id=tenant, user_id=user, clip_id=made.clip_id, part_id=part
        )
    assert _status(tenant, part) == ("failed", 1)
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == charges


def test_redo_on_a_made_clip_writes_the_part_and_the_clips_next_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    made = _create(world)
    part = made.part_ids[0]
    key = _made(tenant, part)
    store = cap.PostgresAiPartsStore()
    assert store.played(tenant_id=tenant, clip_id=made.clip_id, keys=[key]) == {key: part}
    assert store.played(tenant_id=uuid4(), clip_id=made.clip_id, keys=[key]) == {}  # RLS
    # the Clip as its first assembly leaves it: the part a stretch of its file, `generated`
    clip = content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    asked = content.repository.get_brief(tenant_id=tenant, brief_id=clip.brief_id)
    video = store.part_video(tenant_id=tenant, part_id=part)
    assert video is not None
    resolved = cap.resolve(asked, {0: video}).brief
    resolved = resolved.model_copy(
        update={"media": resolved.media.model_copy(update={"derived_from_brief_id": clip.brief_id})}
    )
    content.repository.replace_brief(
        tenant_id=tenant, draft_id=made.clip_id, user_id=user, brief=resolved
    )
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :c"),
            {"c": made.clip_id},
        )
        session.execute(
            text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :c"),
            {"c": made.clip_id},
        )
    world["actions"].redo_part(tenant_id=tenant, user_id=user, clip_id=made.clip_id, part_id=part)
    assert _status(tenant, part) == ("drafting", 2)
    assert _status(tenant, made.clip_id) == ("drafting", 2)
    local = (
        "SELECT count(*) FROM creation_charges WHERE draft_id = :d AND revision = 2 "
        "AND request_kind = 'local_video'"
    )
    assert _count(tenant, local, d=made.clip_id) == 1  # the owner's assembly counts
    queued = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND status = 'queued'"
    assert _count(tenant, queued, d=part) == 1
    assert _count(tenant, queued, d=made.clip_id) == 1


def test_remove_marks_the_part_and_writes_nothing_else(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    brief = _clip(world["brand"], tenant)
    own = brief.media.segments[0]
    brief = brief.model_copy(
        update={
            "media": brief.media.model_copy(
                update={
                    "segments": (
                        *brief.media.segments,
                        SourceSegment(key=own.key, start_s=0, end_s=3, speed=1),
                    )
                }
            )
        }
    )
    made = _create(world, brief=brief)
    part = made.part_ids[0]
    _fail(tenant, part)
    charges = _count(tenant, "SELECT count(*) FROM creation_charges")
    assert world["actions"].remove_part(
        tenant_id=tenant, user_id=user, clip_id=made.clip_id, part_id=part
    )
    removed = "SELECT count(*) FROM content_drafts WHERE id = :p AND part_removed_at IS NOT NULL"
    assert _count(tenant, removed, p=part) == 1
    assert _count(tenant, "SELECT count(*) FROM creation_charges") == charges
    (row,) = cap.PostgresAiPartsStore().parts_of(tenant_id=tenant, clip_id=made.clip_id)
    assert row.removed and row.changed_at is not None and row.mode == "reference"
    assert not world["actions"].remove_part(
        tenant_id=tenant, user_id=user, clip_id=made.clip_id, part_id=part
    )
    assert content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id).status == (
        "drafting"
    )


def test_the_owners_clock_starts_when_the_part_failed_not_at_its_old_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review of m-25129407: a failure does not always write `updated_at` (a part that
    waited long, or reaped); its vista previa given back says when it failed."""
    from datetime import UTC, datetime, timedelta

    world = _world(monkeypatch)
    tenant = world["tenant"]
    made = _create(world)
    part = made.part_ids[0]
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET updated_at = now() - interval '5 days' WHERE id = :p"),
            {"p": part},
        )
    _fail(tenant, part)
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET updated_at = now() - interval '5 days' WHERE id = :p"),
            {"p": part},
        )
    (row,) = cap.PostgresAiPartsStore().parts_of(tenant_id=tenant, clip_id=made.clip_id)
    assert row.changed_at is not None
    assert row.changed_at > datetime.now(UTC) - timedelta(hours=1)


def _asset_of(tenant: UUID, part: UUID) -> tuple[UUID, dict[str, Any]]:
    with tenant_session(tenant) as session:
        row = session.execute(
            text("SELECT id, params FROM image_assets WHERE draft_id = :p"),
            {"p": part},
        ).one()
    return row.id, row.params


def test_set_part_trim_writes_only_the_trim_in_the_asset_and_never_across_businesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """m-25205615: `set_part_trim` puts `trim_start_s` / `trim_end_s` in the part file's
    `params.part` and touches nothing else; another business cannot write it (RLS); the
    same trim again leaves the row as it is."""
    world = _world(monkeypatch)
    tenant = world["tenant"]
    made = _create(world)
    part = made.part_ids[0]
    _made(tenant, part)
    asset, before = _asset_of(tenant, part)
    store = cap.PostgresAiPartsStore()

    store.set_part_trim(tenant_id=tenant, asset_id=asset, start_s=1.5, end_s=4.0)
    _, after = _asset_of(tenant, part)
    assert after["part"] == {**before["part"], "trim_start_s": 1.5, "trim_end_s": 4.0}
    assert {k: v for k, v in after.items() if k != "part"} == {
        k: v for k, v in before.items() if k != "part"
    }
    video = store.part_video(tenant_id=tenant, part_id=part)
    assert video is not None
    from qualify_api.creative.part_join import part_span

    assert part_span(video.params)[0] == 1.5

    # the same trim again: the row is the same
    store.set_part_trim(tenant_id=tenant, asset_id=asset, start_s=1.5, end_s=4.0)
    assert _asset_of(tenant, part)[1] == after

    # another business: its session sees no such row, so nothing is written
    other = _world(monkeypatch)["tenant"]
    store.set_part_trim(tenant_id=other, asset_id=asset, start_s=0.0, end_s=1.0)
    assert _asset_of(tenant, part)[1] == after

    # m-25400156: the wish is written beside the trim, never across businesses, and
    # undoing a trim keeps it
    wish = {"trim": [1.5, 4.0], "cuts": [[1.5, 4.0, 0.0, 5.0]]}
    store.set_cut_wish(tenant_id=other, asset_id=asset, wish=wish)
    assert _asset_of(tenant, part)[1] == after
    store.set_cut_wish(tenant_id=tenant, asset_id=asset, wish=wish)
    assert _asset_of(tenant, part)[1]["part"] == {**after["part"], "cut_wish": wish}
    store.restore_part_trim(tenant_id=tenant, asset_id=asset, start_s=None, end_s=None)
    restored = _asset_of(tenant, part)[1]["part"]
    assert restored["cut_wish"] == wish and "trim_start_s" not in restored


@pytest.mark.parametrize("settled_by", ["its run", "the next pass", "the reaper", "a new run"])
def test_a_trim_keeps_the_text_and_one_that_does_not_come_out_is_undone(
    settled_by: str,
    monkeypatch: pytest.MonkeyPatch,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    """m-25388633 against Postgres: the trim's Clip version keeps the owner's text with no
    usage row; a version that does not come out gives back, in one write, the brief and the
    part's interval of the one shown — never across businesses (RLS)."""
    world = _world(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    producer = _Producer(tenant)
    content._media = producer  # noqa: SLF001
    made = _create(world)
    part = made.part_ids[0]
    _made(tenant, part)
    with tenant_session(tenant) as session:
        session.execute(
            text("""
            UPDATE image_assets SET params = jsonb_set(params, '{part,made_seconds}', '5.0')
            WHERE draft_id = :p
        """),
            {"p": part},
        )
    repo = content.repository

    def run() -> Any:
        content.run_generation(tenant_id=tenant, draft_id=made.clip_id)
        with tenant_session(tenant) as session:
            session.execute(
                text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :c"),
                {"c": made.clip_id},
            )
        return repo.get_draft(tenant_id=tenant, draft_id=made.clip_id)

    assert run().status == "generated"
    (variant,) = repo.variants_for(tenant_id=tenant, draft_id=made.clip_id)
    repo.set_edited_copy(
        tenant_id=tenant,
        variant_id=variant.id,
        edited_copy={**variant.copy, "caption": "Texto del dueño"},
    )
    shown = repo.get_draft(tenant_id=tenant, draft_id=made.clip_id).brief_id
    asset, before = _asset_of(tenant, part)
    usage = "SELECT count(*) FROM creative_usage_events WHERE draft_id = :d"
    used = _count(tenant, usage, d=made.clip_id)
    trim = {
        "tenant_id": tenant,
        "user_id": user,
        "clip_id": made.clip_id,
        "part_id": part,
        "start_s": 0.0,
        "end_s": 2.0,
    }

    producer.fails = True
    world["actions"].trim_part(**trim)
    assert _asset_of(tenant, part)[1]["part"]["trim_end_s"] == 2.0
    if settled_by == "a new run":  # the connection broke: nothing was saved, nor said done
        real = creations.refund_in_session

        def lose(session: Any, *args: Any, **kwargs: Any) -> int:
            session.connection().connection.driver_connection.close()
            return real(session, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(creations, "refund_in_session", lose)
            with pytest.raises(CheckpointError):
                run()
        assert repo.get_draft(tenant_id=tenant, draft_id=made.clip_id).status == "drafting"
    elif settled_by != "its run":  # its refund broke: settled, and the trim undone, later
        with monkeypatch.context() as patch:
            patch.setattr(creations, "refund_in_session", lambda *_a, **_k: 1 / 0)
            assert run().status == "drafting"
        assert _asset_of(tenant, part)[1]["part"]["trim_end_s"] == 2.0
    if settled_by == "the reaper":
        _make_stale(tenant, made.clip_id)
        assert reap_stale_drafts(tenant_id=tenant) == 1
        failed = repo.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    else:
        failed = run()
    assert (failed.status, failed.brief_id) == ("generated", shown)
    assert failed.failure_detail.startswith(KEPT_PREVIOUS_PREFIX)
    assert failed.failure_detail.endswith("Para intentarlo otra vez, vuelve a hacer el cambio.")
    given_back = "SELECT count(*) FROM creation_charges WHERE draft_id = :d AND status = 'refunded'"
    assert _count(tenant, given_back, d=made.clip_id) == 1
    assert _asset_of(tenant, part)[1] == before

    producer.fails = False
    asked = world["actions"].trim_part(**trim)
    assert asked != shown
    other = _world(monkeypatch)["tenant"]
    now = repo.get_draft(tenant_id=tenant, draft_id=made.clip_id)
    assert not repo.restore_brief(
        tenant_id=other,
        draft_id=made.clip_id,
        revision=now.revision,
        brief_id=shown,
        note="x",
    )
    cap.PostgresAiPartsStore().restore_part_trim(
        tenant_id=other, asset_id=asset, start_s=None, end_s=None
    )
    assert _asset_of(tenant, part)[1]["part"]["trim_end_s"] == 2.0
    assert not repo.restore_brief(
        tenant_id=tenant,
        draft_id=made.clip_id,
        revision=now.revision,
        brief_id=uuid4(),
        note="x",
    )
    done = run()
    assert (done.status, done.brief_id) == ("generated", asked)
    (kept,) = repo.variants_for(tenant_id=tenant, draft_id=made.clip_id)
    assert kept.copy["caption"] == "Texto del dueño"
    assert kept.fidelity["inherited_from"] == str(variant.id)
    assert _count(tenant, usage, d=made.clip_id) == used
    # the copied texts are not new openings: only the one Claude wrote counts
    with tenant_session(tenant) as session:
        copied = session.scalar(
            text(
                "SELECT count(*) FROM copy_variants WHERE draft_id = :d "
                "AND fidelity->>'inherited_from' IS NOT NULL"
            ),
            {"d": made.clip_id},
        )
    assert copied == 1
    assert repo.recent_openings(tenant_id=tenant, brand_id=world["brand"]) == _openings(
        [variant.copy]
    )


# -- m-25388633: undoing a change that did not come out ----------------------------------------

LOCAL_USAGE = "SELECT count(*) FROM creative_usage_events WHERE draft_id = :d"


def _part_made(tenant: UUID, part: UUID) -> str:
    """`_made`, with the length its file was measured at (what a trim reads)."""
    key = _made(tenant, part)
    with tenant_session(tenant) as session:
        session.execute(
            text("""
            UPDATE image_assets SET params = jsonb_set(params, '{part,made_seconds}', '5.0')
            WHERE draft_id = :p
        """),
            {"p": part},
        )
    return key


def _came_back(tenant: UUID, part: UUID) -> None:
    """A part asked again whose new version did not come out: it keeps the one it had."""
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :p"), {"p": part}
        )
        session.execute(
            text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :p"), {"p": part}
        )


class _Made:
    """A made Clip (its AI parts: `entries`) whose owner edited its text."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, entries: int = 1) -> None:
        self.world = _world(monkeypatch)
        self.tenant, self.user = self.world["tenant"], self.world["user"]
        self.content = self.world["content"]
        self.repo = self.content.repository
        self.producer = _Producer(self.tenant)
        self.content._media = self.producer  # noqa: SLF001
        brief = _clip(self.world["brand"], self.tenant)
        if entries == 2:  # «Nueva», then «Sigue a la anterior» (its reel check is not read)
            monkeypatch.setenv(EXTEND_SWITCH, "draft")
            monkeypatch.setattr(parts, "check_split_parts_for_tenant", lambda **_: None)
            analysis = uuid4()
            media = brief.media
            brief = brief.model_copy(
                update={
                    "media": media.model_copy(
                        update={
                            "segments": (
                                *media.segments,
                                SourceSegment(kind="ai_part", key="ai_part:1", start_s=0, end_s=5),
                            ),
                            "ai_parts": (
                                VideoPartPlan(
                                    mode="reference",
                                    seconds=5,
                                    description="La arepa",
                                    analysis_id=analysis,
                                    shot_indexes=(0, 1),
                                ),
                                VideoPartPlan(
                                    mode="extend",
                                    seconds=5,
                                    description="La mesa",
                                    analysis_id=analysis,
                                    shot_indexes=(1,),
                                    original_mode="extend",
                                ),
                            ),
                        }
                    )
                }
            )
        made = _create(self.world, brief=brief)
        self.clip, self.parts = made.clip_id, made.part_ids
        for part in self.parts:
            _part_made(self.tenant, part)
        assert self.run().status == "generated"
        (variant,) = self.variants()
        self.repo.set_edited_copy(
            tenant_id=self.tenant,
            variant_id=variant.id,
            edited_copy={**variant.copy, "caption": "Texto del dueño"},
        )
        self.usage = _count(self.tenant, LOCAL_USAGE, d=self.clip)

    def run(self) -> Any:
        self.content.run_generation(tenant_id=self.tenant, draft_id=self.clip)
        with tenant_session(self.tenant) as session:
            session.execute(
                text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :c"),
                {"c": self.clip},
            )
        return self.draft()

    def fail(self) -> None:
        self.producer.fails = True
        assert self.run().status == "generated"
        self.producer.fails = False

    def draft(self) -> Any:
        return self.repo.get_draft(tenant_id=self.tenant, draft_id=self.clip)

    def brief(self, draft_id: UUID | None = None) -> Any:
        draft = self.repo.get_draft(tenant_id=self.tenant, draft_id=draft_id or self.clip)
        return self.repo.get_brief(tenant_id=self.tenant, brief_id=draft.brief_id)

    def variants(self) -> Any:
        return self.repo.variants_for(tenant_id=self.tenant, draft_id=self.clip)

    def text_kept(self) -> None:
        assert self.run().status == "generated"
        (kept,) = self.variants()
        assert (kept.edited_copy or kept.copy)["caption"] == "Texto del dueño"
        assert _count(self.tenant, LOCAL_USAGE, d=self.clip) == self.usage

    def args(self, part: UUID) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant,
            "user_id": self.user,
            "clip_id": self.clip,
            "part_id": part,
        }

    def trim(self, part: UUID) -> None:
        self.world["actions"].trim_part(**self.args(part), start_s=0.0, end_s=2.0)

    def rearrange(self) -> None:
        segments = self.brief().media.segments
        self.world["actions"].rearrange(
            tenant_id=self.tenant,
            user_id=self.user,
            clip_id=self.clip,
            segments=tuple(
                reversed([s.model_copy(update={"transition_in": None}) for s in segments])
            ),
        )


@pytest.mark.parametrize("second", ["trim", "rearrange"])
def test_a_paid_part_stays_when_a_later_change_does_not_come_out(
    monkeypatch: pytest.MonkeyPatch,
    second: str,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    made = _Made(monkeypatch)
    added = made.world["actions"].add_part(
        tenant_id=made.tenant,
        user_id=made.user,
        clip_id=made.clip,
        entry=VideoPartPlan(mode="reference", seconds=5, description="La mesa"),
        position=2,
    )
    _part_made(made.tenant, added)
    made.fail()
    assert made.draft().failure_detail.endswith("Se mantiene la versión anterior.")
    after_add = made.brief()
    assert len(after_add.media.segments) == 3
    if second == "trim":
        made.trim(made.parts[0])
    else:
        made.rearrange()
    made.fail()
    assert made.brief() == after_add


def test_a_trim_after_a_redo_that_did_not_come_out_can_be_asked_again(
    monkeypatch: pytest.MonkeyPatch,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    made = _Made(monkeypatch)
    part = made.parts[0]
    made.world["actions"].redo_part(**made.args(part))
    _came_back(made.tenant, part)
    made.fail()
    assert made.draft().failure_detail.endswith("Se mantiene la versión anterior.")
    given_back = "SELECT count(*) FROM creation_charges WHERE draft_id = :d AND status = 'refunded'"
    assert _count(made.tenant, given_back, d=made.clip) == 1
    before = made.brief()
    made.trim(part)
    made.fail()
    assert made.brief() == before
    made.trim(part)
    assert made.draft().status == "drafting"
    made.text_kept()


def test_another_mode_keeps_the_text_and_its_part_never_undoes_the_clips_trim(
    monkeypatch: pytest.MonkeyPatch,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    made = _Made(monkeypatch, entries=2)
    first, second = made.parts
    made.trim(first)
    made.text_kept()
    _, trimmed = _asset_of(made.tenant, first)
    made.world["actions"].change_part_mode(**made.args(second), mode="reference")
    assert made.brief(second).media.owner_rebuild is None
    child = made.repo.get_draft(tenant_id=made.tenant, draft_id=second)
    made.content._keep_previous_version(  # noqa: SLF001
        tenant_id=made.tenant, draft=child, usage=[], spent=Decimal(0)
    )
    assert _asset_of(made.tenant, first)[1] == trimmed
    _came_back(made.tenant, second)
    made.text_kept()


@pytest.mark.parametrize("fails", [False, True], ids=["comes-out", "fails"])
def test_a_placed_block_keeps_the_text_or_is_taken_back(
    monkeypatch: pytest.MonkeyPatch,
    fails: bool,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    made = _Made(monkeypatch)
    request = ca.AvatarBlockRequest(
        kind="presenter", script="Hola, soy Ana.", avatar_prompt="Mujer sonriente"
    )
    block = made.repo.insert_brief_and_draft(
        tenant_id=made.tenant,
        user_id=made.user,
        brief=ca.block_brief(made.brief(), request),
        voice_profile_version=1,
        pipeline_version="creative-v1",
        parent_draft_id=made.clip,
        part_index=6,
    )
    key = f"t/{made.tenant}/generated/{block}/r1/video.mp4"
    with tenant_session(made.tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :b"), {"b": block}
        )
        session.add(
            orm.ImageAsset(
                tenant_id=made.tenant,
                draft_id=block,
                media_url=key,
                object_key=key,
                media_type="video",
                provider="omnihuman",
                model_id="omnihuman-1.5",
                params={"duration_seconds": 4.0},
            )
        )
    service = ca.ClipAvatarService(made.content, env={ca.PRESENTER_SWITCH: "on"})
    before = made.brief()
    place = {
        "tenant_id": made.tenant,
        "user_id": made.user,
        "clip_id": made.clip,
        "block_id": block,
        "at": 0,
    }
    service.place_block(**place)
    if fails:
        made.fail()
        assert made.brief() == before
        service.place_block(**place)
    made.text_kept()
    assert made.brief().media.segments[0].key == key


def test_an_unreadable_brief_still_closes_the_failure(
    monkeypatch: pytest.MonkeyPatch,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    made = _Made(monkeypatch)
    made.trim(made.parts[0])

    def unreadable(**_: Any) -> None:
        raise ValueError("unreadable")

    monkeypatch.setattr(made.repo, "get_brief", unreadable)
    assert made.run().status == "generated"


def test_copied_texts_leave_the_recent_openings_to_the_ones_written_or_edited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Eight or more copies newer than a piece never push its opening out of the window;
    a copy its owner edited is an opening of its own."""
    world = _world(monkeypatch)
    tenant, user, repo = world["tenant"], world["user"], world["content"].repository
    brief = _clip(world["brand"], tenant)
    older, copies = (
        repo.insert_brief_and_draft(
            tenant_id=tenant,
            user_id=user,
            brief=brief,
            voice_profile_version=1,
            pipeline_version="creative-v1",
        )
        for _ in range(2)
    )
    start = datetime.now(UTC)

    def variant(draft: UUID, n: int, hook: str, **over: Any) -> orm.CopyVariant:
        return orm.CopyVariant(
            tenant_id=tenant,
            draft_id=draft,
            ordinal=over.pop("ordinal", 0),
            copy={"hook": hook, "cta": ""},
            fidelity=over.pop("fidelity", {"passed": True}),
            model_id="claude",
            created_at=start + timedelta(seconds=n),
            **over,
        )

    copied = {"passed": True, "inherited_from": str(uuid4())}
    with tenant_session(tenant) as session:
        session.add(variant(older, 0, "Apertura antigua"))
        for n in range(RECENT_OPENINGS + 1):
            session.add(variant(copies, n + 1, f"Copia {n}", ordinal=n, fidelity=copied))
    assert repo.recent_openings(tenant_id=tenant, brand_id=world["brand"]) == ("Apertura antigua",)

    with tenant_session(tenant) as session:
        session.add(
            variant(
                copies,
                50,
                "Copia editada",
                ordinal=RECENT_OPENINGS + 1,
                fidelity=copied,
                edited_copy={"hook": "Gancho del dueño", "cta": ""},
            )
        )
    assert repo.recent_openings(tenant_id=tenant, brand_id=world["brand"]) == (
        "Gancho del dueño",
        "Apertura antigua",
    )


def _made_long(world: dict[str, Any], part: UUID) -> str:
    """The part's new version, 8 s long, written as the generator writes it
    (`finish_generation`: its own version row, made the active one)."""
    tenant, repo = world["tenant"], world["content"].repository
    _, revision = _status(tenant, part)
    key = f"t/{tenant}/generated/{part}/r{revision}/video.mp4"
    meta = {"seconds": 5, "generation_seconds": 8, "made_seconds": 8.0, "mode": "reference"}
    repo.finish_generation(
        tenant_id=tenant,
        draft_id=part,
        brand_id=world["brand"],
        new_status="generated",
        failure_reason=None,
        variants=(),
        usage=(),
        spent_usd=Decimal("0"),
        media=(
            MediaWrite(
                position=0,
                media_type="video",
                media_url=key,
                object_key=key,
                width=480,
                height=854,
                aspect_ratio="9:16",
                model_id="dreamina-seedance-2-0",
                provider="seedance",
                params={"duration_seconds": 8.0, "part": meta},
            ),
        ),
        expected_revision=revision,
    )
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :p"), {"p": part}
        )
    return key


def _active_version(tenant: UUID, part: UUID) -> UUID:
    with tenant_session(tenant) as session:
        found = session.scalar(
            text("SELECT active_version_id FROM content_drafts WHERE id = :p"), {"p": part}
        )
    assert found is not None
    return found


def test_a_part_made_again_after_a_trim_keeps_the_owners_stretch(
    monkeypatch: pytest.MonkeyPatch,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    """m-25390354: `trim_parts` -> `redo_part` -> assembly against Postgres; the old file's
    params are read through `tenant_session`, never across businesses (RLS)."""
    world = _world(monkeypatch)
    tenant, user, content = world["tenant"], world["user"], world["content"]
    content._media = _Producer(tenant)  # noqa: SLF001
    made = _create(world)
    part = made.part_ids[0]
    old_key = _made_long(world, part)
    first = _active_version(tenant, part)

    def run() -> Any:
        content.run_generation(tenant_id=tenant, draft_id=made.clip_id)
        with tenant_session(tenant) as session:
            session.execute(
                text("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :c"),
                {"c": made.clip_id},
            )
        return content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)

    def stretch(key: str) -> tuple[float, float]:
        draft = content.repository.get_draft(tenant_id=tenant, draft_id=made.clip_id)
        brief = content.repository.get_brief(tenant_id=tenant, brief_id=draft.brief_id)
        (seg,) = [s for s in brief.media.segments if s.key == key]
        return seg.start_s, seg.end_s

    assert run().status == "generated"
    args = {"tenant_id": tenant, "user_id": user, "clip_id": made.clip_id}
    world["actions"].trim_parts(**args, trims=((part, 3.0, 8.0),))
    assert run().status == "generated"
    assert stretch(old_key) == (3.0, 8.0)

    world["actions"].redo_part(**args, part_id=part)
    new_key = _made_long(world, part)
    assert _active_version(tenant, part) != first
    assert run().status == "generated"
    assert stretch(new_key) == (3.0, 8.0)

    store = cap.PostgresAiPartsStore()
    read = {"clip_id": made.clip_id, "keys": [old_key]}
    assert store.file_params(tenant_id=tenant, **read)[old_key]["part"]["trim_start_s"] == 3.0
    # another Clip of the same business never reads this one's files
    assert store.played(tenant_id=tenant, **read) == {old_key: part}
    sibling = {"clip_id": _create(world).clip_id, "keys": [old_key]}
    assert store.played(tenant_id=tenant, **sibling) == {}
    assert store.file_params(tenant_id=tenant, **sibling) == {}
    other = _world(monkeypatch)["tenant"]
    assert store.file_params(tenant_id=other, **read) == {}
