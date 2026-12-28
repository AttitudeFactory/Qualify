"""m-25388360 (PR 2) against Postgres: «Editar» an approved Clip makes a new piece. The Clip
and its parts are generated, assembled, approved and finished by the code that does it for
real (the local assembly over an in-memory object store; no vendor, no R2), then copied and
trimmed. The original is compared row by row and byte by byte."""

from __future__ import annotations

import io
import json
import os
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.enums import FailureReason
from qualify_creative.schemas import CopiedFrom, SourceSegment, VideoPartPlan
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.memory import MemoryObjectStore
from sqlalchemy import create_engine, text

from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_approved_edit as edit
from qualify_api.creative import parts
from qualify_api.creative.clip_avatar import db_generated_sources
from qualify_api.creative.draft_mode import DRAFT_EXPIRED_TEXT, DRAFT_READY
from qualify_api.creative.local_cap import LocalDailyCapReached
from qualify_api.creative.media import MediaOutcome, MediaWrite
from qualify_api.creative.part_extend import EXTEND_SWITCH
from qualify_api.creative.service import UnknownDraft
from qualify_api.creative.video_pipeline import local

from .test_clip_ai_parts import (
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_clip_ai_parts_db import _clip, _count, _create
from .test_clip_ai_parts_db import _world as _parts_world
from .test_video_pipeline_local import _video_bytes

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
]

MP4 = "video/mp4"
#: The businesses the current test made (`_leave_nothing_to_find`).
_BUSINESSES: list[UUID] = []


@pytest.fixture(autouse=True)
def _leave_nothing_to_find() -> Iterator[None]:
    """The database is shared by the whole run, and some jobs search every business: the
    retention purge takes a purged video with unpurged parts whatever its dates, and the
    calendar publishes what is due. Undo both, also when the test failed."""
    _BUSINESSES.clear()
    yield
    for tenant in _BUSINESSES:
        with tenant_session(tenant) as session:
            session.execute(text("UPDATE content_drafts SET media_purged_at = NULL"))
            session.execute(text("UPDATE calendar_events SET status = 'cancelled'"))


@pytest.fixture(scope="module")
def footage() -> Iterator[dict[float, bytes]]:
    yield {4.0: _video_bytes(4.0), 5.0: _video_bytes(5.0)}


class _Store:
    """The media store the assembly reads and keeps through, over the object store."""

    def __init__(self, objects: MemoryObjectStore) -> None:
        self.objects = objects

    def read(self, key: str) -> bytes:
        if key not in self.objects.objects:
            raise FileNotFoundError(key)
        return self.objects.objects[key]

    def write(self, key: str, data: bytes) -> None:
        if key not in self.objects.objects:
            self.objects.put(key, io.BytesIO(data), "")


class _Saver:
    def __init__(self, store: _Store, folder: str, prefix: str) -> None:
        self.store, self.folder, self.prefix = store, folder, prefix

    def __call__(self, name: str, data: bytes, content_type: str) -> str:
        key = f"{self.folder}/{self.prefix}{name}"
        self.store.write(key, data)
        return key

    optional = __call__


class _Media:
    """The producer: an AI part is a ready file (no vendor); a Clip is really assembled."""

    fail_parts = False

    def __init__(self, tenant: UUID, store: _Store, part: bytes, *, drafted: bool) -> None:
        self.tenant, self.store, self.part, self.drafted = tenant, store, part, drafted

    def produce(self, *, draft_id: UUID, brief: Any, revision: int = 1, **_: Any) -> MediaOutcome:
        folder = f"t/{self.tenant}/generated/{draft_id}/r{revision}"
        if brief.media.part is None:
            return self._assemble(draft_id, brief, folder, "")
        if self.fail_parts:
            return MediaOutcome(failure=FailureReason.PROVIDER_ERROR.value)
        key = _Saver(self.store, folder, "")("video.mp4", self.part, MP4)
        params: dict[str, Any] = {
            "duration_seconds": "5.0",  # as Seedance answers it: text
            "part": {"index": 1, "seconds": 5, "mode": "reference", "made_seconds": 5.0},
        }
        if self.drafted:
            params["draft"] = {
                "finish": "clip",
                "status": DRAFT_READY,
                "task_id": f"task-{draft_id}",
                "model": "seedance",
                "created_at": int(datetime.now(UTC).timestamp()),
            }
        return MediaOutcome(
            media=(
                MediaWrite(
                    position=0,
                    media_type="video",
                    media_url=key,
                    object_key=key,
                    width=1080,
                    height=1920,
                    aspect_ratio="9:16",
                    model_id="dreamina-seedance-2-0",
                    provider="seedance",
                    content_type=MP4,
                    params=params,
                    ai_generated=True,
                ),
            )
        )

    def assemble_clip_final(
        self, *, draft_id: UUID, brief: Any, revision: int, aliases: Any, **_: Any
    ) -> tuple[MediaOutcome, str | None]:
        folder = f"t/{self.tenant}/generated/{draft_id}/r{revision}"
        return self._assemble(draft_id, brief, folder, "final-", aliases), "a" * 64

    def _assemble(
        self, draft_id: UUID, brief: Any, folder: str, prefix: str, aliases: Any = None
    ) -> MediaOutcome:
        aliases = dict(aliases or {})
        keys = [s.key for s in brief.media.segments if s.kind == "video"]
        found = dict(db_generated_sources(self.tenant, [*keys, *aliases.values()]))
        found.update({final: found[before] for final, before in aliases.items() if before in found})
        return local.produce_local(
            tenant_id=self.tenant,
            draft_id=draft_id,
            brief=brief,
            store=self.store,
            save=_Saver(self.store, folder, prefix),
            allowed=True,
            generated_sources=found,
        )


def _with_extended_part(brief: Any) -> Any:
    analysis = uuid4()
    shots = {"analysis_id": analysis, "seconds": 5}
    media = brief.media
    return brief.model_copy(
        update={
            "media": media.model_copy(
                update={
                    "segments": (
                        *media.segments,
                        SourceSegment(kind="ai_part", key="ai_part:1", start_s=0, end_s=5),
                    ),
                    "ai_parts": (
                        VideoPartPlan(
                            mode="reference", description="La arepa", shot_indexes=(0, 1), **shots
                        ),
                        VideoPartPlan(
                            mode="extend",
                            description="La mesa",
                            shot_indexes=(1,),
                            original_mode="extend",
                            **shots,
                        ),
                    ),
                }
            )
        }
    )


class _Approved:
    """A Clip with one AI part, approved (and its final assembled when the part was a
    vendor draft), with the owner's own text."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        footage: dict[float, bytes],
        *,
        drafted: bool = True,
        extended: bool = False,
    ) -> None:
        self.world = _parts_world(monkeypatch)
        self.tenant, self.user = self.world["tenant"], self.world["user"]
        _BUSINESSES.append(self.tenant)
        self.brand = self.world["brand"]
        self.content = self.world["service"]._content  # noqa: SLF001
        self.repo = self.content.repository
        self.objects = MemoryObjectStore()
        self.gate = ObjectGate(self.objects)
        store = _Store(self.objects)
        store.write(f"uploads/{self.tenant}/a.mp4", footage[4.0])
        self.media = _Media(self.tenant, store, footage[5.0], drafted=drafted)
        self.content._media = self.media  # noqa: SLF001
        brief = _clip(self.brand, self.tenant)
        if extended:  # «Nueva», then «Sigue a la anterior» (its reel check is not read)
            monkeypatch.setenv(EXTEND_SWITCH, "draft")
            monkeypatch.setattr(parts, "check_split_parts_for_tenant", lambda **_: None)
            brief = _with_extended_part(brief)
        made = _create(self.world, brief=brief)
        self.clip, self.made_parts = made.clip_id, made.part_ids
        self.part = self.made_parts[0]
        for part in self.made_parts:
            assert self.generate(part).status == "generated"
        assert self.generate(self.clip).status == "generated"
        (variant,) = self.repo.variants_for(tenant_id=self.tenant, draft_id=self.clip)
        self.repo.set_edited_copy(
            tenant_id=self.tenant,
            variant_id=variant.id,
            edited_copy={**variant.copy, "caption": "Texto del dueño"},
        )
        self.approve(self.clip)
        if drafted:
            self.finish(self.clip, *self.made_parts)
        self.edit = edit.ClipApprovedEdit(self.content, objects=self.gate)

    def generate(self, draft_id: UUID) -> Any:
        self.content.run_generation(tenant_id=self.tenant, draft_id=draft_id)
        self.sql("UPDATE creative_jobs SET status = 'succeeded' WHERE draft_id = :d", d=draft_id)
        return self.draft(draft_id)

    def approve(self, clip: UUID) -> None:
        (variant,) = self.repo.variants_for(tenant_id=self.tenant, draft_id=clip)
        self.content.approve(
            tenant_id=self.tenant, draft_id=clip, variant_id=variant.id, user_id=self.user
        )

    def finish(self, clip: UUID, *parts_made: UUID) -> None:
        """Each part's 1080p kept (no vendor), then the Clip's final really assembled."""
        for part in parts_made:
            self.keep_final(part)
        assert self.content.run_clip_final(tenant_id=self.tenant, clip_id=clip)

    def keep_final(self, part: UUID) -> None:
        key = f"t/{self.tenant}/generated/{part}/r1/final-1080.mp4"
        if key not in self.objects.objects:
            self.media.store.write(key, self.media.part)
        self.sql(
            """
            UPDATE image_assets SET params = jsonb_set(params, '{draft}',
                (params->'draft') || jsonb_build_object(
                    'status', 'part_final', 'part_final_key', CAST(:k AS text),
                    'raw_final', jsonb_build_object('duration_seconds', '5.0')))
            WHERE draft_id = :p AND params ? 'draft'
        """,
            k=key,
            p=part,
        )

    def draft(self, draft_id: UUID) -> Any:
        return self.repo.get_draft(tenant_id=self.tenant, draft_id=draft_id)

    def sql(self, statement: str, **params: Any) -> None:
        with tenant_session(self.tenant) as session:
            session.execute(text(statement), params)

    def rows(self, statement: str, **params: Any) -> list[tuple[Any, ...]]:
        with tenant_session(self.tenant) as session:
            return [tuple(row) for row in session.execute(text(statement), params)]

    def trim(
        self, *, clip: UUID | None = None, part: UUID | None = None, end: float = 2.0, **kw: Any
    ) -> edit.ApprovedTrim:
        return self.edit.trim_approved(
            tenant_id=self.tenant,
            user_id=self.user,
            clip_id=clip or self.clip,
            trims=((part or self.part, 0.0, end),),
            attempt_key=kw.pop("key", None) or uuid4(),
        )

    def view(self, clip: UUID | None = None) -> Any:
        return self.edit.approved_edit_view(tenant_id=self.tenant, clip_id=clip or self.clip)

    def parts_of(self, clip: UUID) -> tuple[UUID, ...]:
        found = cap.PostgresAiPartsStore().parts_of(tenant_id=self.tenant, clip_id=clip)
        return tuple(p.id for p in found)

    def original(self, *ids: UUID) -> list[Any]:
        """Everything stored of these pieces, the calendar and every file under them."""
        out: list[Any] = []
        for draft in ids or (self.clip, self.part):
            for table, column in (
                ("content_drafts", "id"),
                ("piece_versions", "draft_id"),
                ("copy_variants", "draft_id"),
                ("image_assets", "draft_id"),
                ("creation_charges", "draft_id"),
                ("calendar_events", "post_id"),
                ("creative_jobs", "draft_id"),
            ):
                out.append(
                    self.rows(
                        f"SELECT to_jsonb(t) FROM {table} t WHERE {column} = :d ORDER BY id",  # noqa: S608
                        d=draft,
                    )
                )
            prefix = f"t/{self.tenant}/generated/{draft}/"
            out.append(
                sorted((k, v) for k, v in self.objects.objects.items() if k.startswith(prefix))
            )
        return out

    def pieces(self) -> tuple[int, int, int]:
        """(drafts, charge rows, queued jobs) of the business."""
        return (
            _count(self.tenant, "SELECT count(*) FROM content_drafts"),
            _count(self.tenant, "SELECT count(*) FROM creation_charges"),
            _count(self.tenant, "SELECT count(*) FROM creative_jobs WHERE status = 'queued'"),
        )


def _calendar(world: _Approved, status: str) -> None:
    """A calendar event of the approved Clip in `status`."""
    connection = uuid4()
    with admin_session() as session:
        app = PlatformApp(app_id=str(uuid4()), secret_ref="test", api_version="v26.0")
        session.add(app)
        session.flush()
        app_id = app.id
    with tenant_session(world.tenant) as session:
        session.add(
            SocialConnection(
                id=connection,
                tenant_id=world.tenant,
                brand_id=world.brand,
                platform_app_id=app_id,
                platform="instagram",
                account_type="business",
                external_account_id=str(uuid4().int)[:12],
                linked_page_id="7",
                granted_scopes=[],
                status="active",
                access_posture="development",
                current_credential_version=1,
                connected_by_user_id=world.user,
            )
        )
    attempt = None
    if status != "scheduled":
        attempt = uuid4()
        world.sql(
            """
            INSERT INTO publish_attempts (id, tenant_id, connection_id, idempotency_key,
                media_product_type, adapter_version, status, published_media_id, settled_at)
            VALUES (:a, :t, :c, :k, 'REELS', 'test', 'published', '777', now())
        """,
            a=attempt,
            t=world.tenant,
            c=connection,
            k=str(uuid4()),
        )
    world.sql(
        """
        INSERT INTO calendar_events (id, tenant_id, brand_id, post_id, connection_id,
            scheduled_at, scheduled_tz, status, publish_attempt_id, created_by_user_id, destination)
        VALUES (:e, :t, :b, :d, :c, now(), 'America/Bogota', :s, :a, :u, 'reel')
    """,
        e=uuid4(),
        t=world.tenant,
        b=world.brand,
        d=world.clip,
        c=connection,
        s=status,
        a=attempt,
        u=world.user,
    )


# -- end to end --------------------------------------------------------------------------------


@pytest.mark.parametrize("drafted", [True, False], ids=["vendor-draft", "final-already"])
def test_the_copy_is_made_trimmed_assembled_and_approved_for_free(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    drafted: bool,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage, drafted=drafted)
    tenant, content, repo = world.tenant, world.content, world.repo
    charged = "SELECT COALESCE(sum(videos), 0) FROM creation_charges WHERE draft_id = :d"
    assert _count(tenant, charged, d=world.part) == 1  # the original was paid for
    before = world.original()
    view = world.view()
    assert view.can_edit and view.copied_from is None
    assert [(p.part_id, p.usable_s) for p in view.parts] == [(world.part, 5.0)]
    builds = repo.local_builds_today(tenant_id=tenant)

    made = world.trim()
    assert made.outcome == "created"
    copy = made.draft_id
    (part,) = world.parts_of(copy)
    assert world.original() == before
    # one local build, and the only charge row of the copy is that build's (no videos)
    assert repo.local_builds_today(tenant_id=tenant) == builds + 1
    charges = "SELECT draft_id, revision, videos FROM creation_charges WHERE draft_id IN (:c, :p)"
    assert world.rows(charges, c=copy, p=part) == [(copy, 2, 0)]
    # the part: `generated`, nothing to charge nor to finish
    record = world.draft(part)
    assert (record.status, record.parent_draft_id, record.part_index) == ("generated", copy, 1)
    assert content._videos_of(tenant, record) == (0, 0)  # noqa: SLF001
    assert content._waiting_drafts(tenant, part) == ()  # noqa: SLF001
    brief = repo.get_brief(tenant_id=tenant, brief_id=world.draft(copy).brief_id)
    assert brief.media.copied_from.draft_id == world.clip
    assert brief.media.derived_from_brief_id is not None
    part_brief = repo.get_brief(tenant_id=tenant, brief_id=record.brief_id)
    assert part_brief.media.copied_from.draft_id == world.part
    # no path of the copy points into the original
    for table in ("image_assets", "content_drafts", "content_briefs"):
        column = "params" if table == "image_assets" else "preview_key"
        if table == "content_briefs":
            column = "media"
        key = "draft_id" if table == "image_assets" else "id"
        ids = (copy, part) if table != "content_briefs" else (world.draft(copy).brief_id,) * 2
        stored = str(
            world.rows(
                f"SELECT {column} FROM {table} WHERE {key} IN (:a, :b)",  # noqa: S608
                a=ids[0],
                b=ids[1],
            )
        )
        for source in (world.clip, world.part):
            assert f"generated/{source}/" not in stored

    # still being assembled when its detail opens: that is when its notice shows
    assert world.draft(copy).status == "drafting"
    assert world.generate(copy).status == "generated"
    (variant,) = repo.variants_for(tenant_id=tenant, draft_id=copy)
    assert (variant.edited_copy or variant.copy)["caption"] == "Texto del dueño"
    (video,) = repo.media_for(tenant_id=tenant, draft_id=copy)
    (first,) = repo.media_for(tenant_id=tenant, draft_id=world.clip)
    assert video.params["duration_seconds"] < first.params["duration_seconds"]
    assert video.object_key.startswith(f"t/{tenant}/generated/{copy}/")
    assert world.view(copy).copied_from.draft_id == world.clip

    paid = "SELECT COALESCE(sum(videos), 0) FROM creation_charges"
    spent = _count(tenant, paid)
    world.approve(copy)
    if drafted:
        assert content.run_clip_final(tenant_id=tenant, clip_id=copy)
    assert world.draft(copy).status == "approved"
    assert world.draft(part).status == "approved"
    assert _count(tenant, paid) == spent  # approving the copy costs nothing
    assert world.original() == before

    # editing the approved copy: a copy of the copy
    copy_before = world.original(copy, part)
    again = world.trim(clip=copy, part=part, end=1.5)
    assert again.outcome == "created" and again.draft_id not in (copy, world.clip)
    assert world.generate(again.draft_id).status == "generated"
    assert world.original(copy, part) == copy_before
    assert world.original() == before


@pytest.mark.parametrize("state", ["approved", "scheduled", "publishing", "published"])
def test_the_approved_original_is_untouched_in_every_state(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    state: str,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage)
    if state != "approved":
        _calendar(world, state)
    if state in ("publishing", "published"):
        status = "staged" if state == "publishing" else "published"
        world.sql("UPDATE content_drafts SET status = :s WHERE id = :d", s=status, d=world.clip)
    before = world.original()
    assert world.view().can_edit
    assert world.trim().outcome == "created"
    assert world.original() == before


def test_the_origin_is_never_the_callers(
    monkeypatch: pytest.MonkeyPatch,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _parts_world(monkeypatch)
    content = world["service"]._content  # noqa: SLF001
    brief = _clip(world["brand"], world["tenant"])
    origin = CopiedFrom(draft_id=uuid4(), revision=1, version_id=uuid4())
    # its own stretch only: an AI block is checked with the recipe the parts give it
    claimed = brief.model_copy(
        update={
            "media": brief.media.model_copy(
                update={
                    "segments": brief.media.segments[:1],
                    "ai_parts": (),
                    "copied_from": origin,
                }
            )
        }
    )
    inputs = content.new_draft_inputs(
        tenant_id=world["tenant"], brand_id=world["brand"], brief=claimed
    )
    assert inputs.brief.media.copied_from is None
    assert "copied_from" not in inputs.brief.media.model_dump()
    assert claimed.media.model_dump()["copied_from"]["draft_id"] == origin.draft_id


@pytest.mark.parametrize("drafted", [True, False], ids=["vendor-draft", "final-already"])
def test_a_copied_part_whose_change_failed_is_still_not_charged(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    drafted: bool,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage, drafted=drafted, extended=True)
    tenant, content = world.tenant, world.content
    copy = world.trim().draft_id
    assert world.generate(copy).status == "generated"
    _, second = world.parts_of(copy)
    paid = "SELECT COALESCE(sum(videos), 0) FROM creation_charges WHERE status <> 'refunded'"
    rows = "SELECT count(*) FROM creation_charges WHERE videos > 0"
    spent, charges = _count(tenant, paid), _count(tenant, rows)

    shown = world.draft(second).active_version_id
    act.ClipAiPartActions(content).change_part_mode(
        tenant_id=tenant, user_id=world.user, clip_id=copy, part_id=second, mode="reference"
    )
    world.media.fail_parts = True
    assert world.generate(second).status == "generated"  # it keeps the version it had
    world.media.fail_parts = False
    assert world.generate(copy).status == "generated"
    record = world.draft(second)
    assert record.active_version_id == shown
    brief = world.repo.get_brief(tenant_id=tenant, brief_id=record.brief_id)
    assert brief.media.copied_from is None  # the draft's brief is the change's
    assert content._videos_of(tenant, record) == (0, 0)  # noqa: SLF001
    assert content.approval_videos(tenant_id=tenant, draft_id=copy) is None

    world.approve(copy)
    assert world.draft(copy).status == "approved"
    assert (_count(tenant, paid), _count(tenant, rows)) == (spent, charges)


@pytest.mark.parametrize("drafted", [True, False], ids=["vendor-draft", "final-already"])
def test_a_copied_part_made_again_is_charged_once(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    drafted: bool,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage, drafted=drafted)
    tenant, content = world.tenant, world.content
    copy = world.trim().draft_id
    assert world.generate(copy).status == "generated"
    (part,) = world.parts_of(copy)
    shown = world.draft(part).active_version_id

    act.ClipAiPartActions(content).redo_part(
        tenant_id=tenant, user_id=world.user, clip_id=copy, part_id=part
    )
    assert world.generate(part).status == "generated"
    assert world.generate(copy).status == "generated"
    record = world.draft(part)
    assert record.active_version_id != shown
    brief = world.repo.get_brief(tenant_id=tenant, brief_id=record.brief_id)
    assert brief.media.copied_from is not None  # the mark stays: the revision tells them apart
    assert content._videos_of(tenant, record) == (1, 5)  # noqa: SLF001

    charged = (
        "SELECT draft_id, revision, videos, video_seconds FROM creation_charges "
        "WHERE draft_id IN (:c, :p) AND videos > 0"
    )
    assert world.rows(charged, c=copy, p=part) == []
    world.approve(copy)
    assert world.rows(charged, c=copy, p=part) == [(part, 2, 1, 5)]


def test_the_copys_picture_never_points_into_the_originals_folder(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage)
    # a picture of the original's folder that no brief nor `params` names: not copied
    loose = f"t/{world.tenant}/generated/{world.clip}/r9/loose.jpg"
    world.sql("UPDATE content_drafts SET preview_key = :k WHERE id = :d", k=loose, d=world.clip)
    copy = world.trim().draft_id
    ((preview,),) = world.rows("SELECT preview_key FROM content_drafts WHERE id = :d", d=copy)
    assert preview.startswith(f"t/{world.tenant}/generated/{copy}/")
    assert preview in world.objects.objects


# -- repeated taps and refusals ----------------------------------------------------------------


def test_a_repeated_tap_one_open_copy_and_an_unchanged_trim(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage)
    count = world.pieces()
    assert world.trim(end=5.0) == edit.ApprovedTrim("unchanged", None)
    assert world.pieces() == count
    key = uuid4()
    made = world.trim(key=key)
    count, files = world.pieces(), len(world.objects.objects)
    assert world.trim(key=key) == made
    assert world.trim(end=3.0) == edit.ApprovedTrim("open_copy", made.draft_id)
    assert (world.pieces(), len(world.objects.objects)) == (count, files)
    view = world.view()
    assert (view.can_edit, view.code, view.open_copy_id) == (False, "open_copy", made.draft_id)
    assert view.owner_message == edit.OPEN_COPY_TEXT


def test_another_business_sees_and_copies_nothing(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage)
    other = _parts_world(monkeypatch)
    files = set(world.objects.objects)
    before = world.original()
    assert world.edit.approved_edit_view(tenant_id=other["tenant"], clip_id=world.clip) is None
    with pytest.raises(UnknownDraft):
        world.edit.trim_approved(
            tenant_id=other["tenant"],
            user_id=other["user"],
            clip_id=world.clip,
            trims=((world.part, 0.0, 2.0),),
            attempt_key=uuid4(),
        )
    assert set(world.objects.objects) == files and world.original() == before


@pytest.mark.parametrize(
    "step", ["copy", "rows", "trim", "moved", "unapproved_meanwhile", "purged_meanwhile"]
)
def test_a_failure_at_any_step_leaves_no_piece(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    step: str,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage)
    count = world.pieces()
    briefs = _count(world.tenant, "SELECT count(*) FROM content_briefs")

    def boom(*_: Any, **__: Any) -> None:
        raise RuntimeError(step)

    real_copy = world.edit._copy_files  # noqa: SLF001

    def then(statement: str) -> Any:
        def copy_files(*args: Any) -> None:
            real_copy(*args)
            world.sql(statement, d=world.clip)

        return copy_files

    expected: Any = RuntimeError
    if step == "copy":
        monkeypatch.setattr(world.gate, "copy_object", boom)
        expected = cap.ClipAiPartsRefused
    elif step == "rows":
        real = world.edit._insert_piece  # noqa: SLF001
        seen: list[int] = []

        def second(*args: Any, **kwargs: Any) -> None:
            seen.append(1)
            if len(seen) == 2:
                boom()
            real(*args, **kwargs)

        monkeypatch.setattr(world.edit, "_insert_piece", second)
    elif step == "trim":
        monkeypatch.setattr(world.edit, "_new_version", boom)
    elif step == "moved":
        monkeypatch.setattr(
            world.edit,
            "_copy_files",
            then("UPDATE content_drafts SET revision = revision + 1 WHERE id = :d"),
        )
        expected = cap.ClipAiPartsRefused
    elif step == "unapproved_meanwhile":
        monkeypatch.setattr(
            world.edit,
            "_copy_files",
            then("UPDATE content_drafts SET status = 'generated' WHERE id = :d"),
        )
        expected = cap.ClipAiPartsRefused
    else:
        monkeypatch.setattr(
            world.edit,
            "_copy_files",
            then("UPDATE content_drafts SET media_purged_at = now() WHERE id = :d"),
        )
        expected = cap.ClipAiPartsRefused
    with pytest.raises(expected) as refused:
        world.trim()
    if expected is cap.ClipAiPartsRefused:
        codes = {
            "copy": "copy_failed",
            "moved": "original_changed",
            "unapproved_meanwhile": "not_approved",
            "purged_meanwhile": "purged",
        }
        assert refused.value.code == codes[step]
    assert world.pieces() == count
    assert _count(world.tenant, "SELECT count(*) FROM content_briefs") == briefs


def test_what_is_known_beforehand_is_said_by_the_read(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage)
    count, files = world.pieces(), len(world.objects.objects)

    def refused(code: str) -> None:
        view = world.view()
        assert (view.can_edit, view.code) == (False, code), view
        assert view.owner_message
        if code != "local_daily_cap_reached":
            with pytest.raises(cap.ClipAiPartsRefused) as raised:
                world.trim()
            assert raised.value.code == code
        assert (world.pieces(), len(world.objects.objects)) == (count, files)

    def block(draft: UUID, changes: str) -> None:
        world.sql(
            "UPDATE image_assets SET params = jsonb_set(params, '{draft}', "
            "(params->'draft') || CAST(:c AS jsonb)) WHERE draft_id = :d AND params ? 'draft'",
            c=changes,
            d=draft,
        )

    block(world.part, '{"status": "rendering", "rendering_at": 9999999999}')
    refused("part_final_pending")
    block(world.part, '{"status": "failed"}')
    refused("part_final_failed")
    block(world.part, f'{{"status": "failed", "error": "{DRAFT_EXPIRED_TEXT}"}}')
    refused("part_final_expired")
    block(world.part, '{"status": "part_final", "error": null}')
    block(world.clip, '{"status": "clip_final_pending"}')
    refused("final_pending")
    block(world.clip, '{"status": "clip_final_failed"}')
    refused("final_failed")
    block(world.clip, '{"status": "final_ready"}')
    assert world.view().can_edit

    monkeypatch.setenv("QUALIFY_LOCAL_DAILY_CAP", "1")  # the original's build spent it
    refused("local_daily_cap_reached")
    with pytest.raises(LocalDailyCapReached):
        world.trim()
    assert (world.pieces(), len(world.objects.objects)) == (count, files)
    monkeypatch.delenv("QUALIFY_LOCAL_DAILY_CAP")

    world.sql("UPDATE content_drafts SET media_purged_at = now() WHERE id = :d", d=world.part)
    refused("purged")
    world.sql("UPDATE content_drafts SET media_purged_at = NULL WHERE id = :d", d=world.part)
    world.sql("UPDATE content_drafts SET status = 'generated' WHERE id = :d", d=world.clip)
    assert world.view() == edit.ApprovedEditView(False)


def _failed_job(world: _Approved, **job: Any) -> None:
    """The part's last final job, as the worker left it (only its role writes it)."""
    fields = {"status": "failed", "final_attempt": 0, "finished_at": datetime.now(UTC), **job}
    sets = ", ".join(f"{name} = :{name}" for name in fields)
    owner = create_engine(os.environ["QUALIFY_MIGRATION_DSN"])
    with owner.begin() as conn:
        conn.execute(
            text(f"UPDATE creative_jobs SET {sets} WHERE draft_id = :d AND kind = 'final'"),
            {"d": world.part, **fields},
        )
    owner.dispose()


def _part_block(world: _Approved, **changes: Any) -> None:
    """The approved part's final as `changes` says, not kept any more; the Clip waits."""
    world.sql(
        "UPDATE image_assets SET params = jsonb_set(params, '{draft}', "
        "((params->'draft') - 'raw_final' - 'part_final_key') || CAST(:c AS jsonb)) "
        "WHERE draft_id = :d AND params ? 'draft'",
        c=json.dumps(changes),
        d=world.part,
    )
    world.sql(
        "UPDATE image_assets SET params = jsonb_set(params, '{draft,status}', "
        "'\"clip_final_pending\"') WHERE draft_id = :d AND params ? 'draft'",
        d=world.clip,
    )


_OLD = 1_000_000_000  # a `rendering` this old was left by a dead process
_FINALS = {
    "in doubt": ({"status": "failed", "failure_reason": "submission_uncertain"}, {}, "final_gone"),
    "cancelled": ({"status": "failed", "failure_reason": "cancelled"}, {}, "final_gone"),
    "no attempts left": (
        {"status": "failed"},
        {"vendor_task_id": "t", "last_error": "failed", "final_attempt": 2},
        "final_gone",
    ),
    "no time left": (
        {"status": "failed", "final_deadline": "2020-01-01T00:00:00+00:00"},
        {},
        "final_gone",
    ),
    "paid, unclosed past its link": (
        {"status": "rendering", "rendering_at": _OLD},
        {"vendor_task_id": "t", "last_error": "finish_failed", "hours": 25},
        "part_final_pending",  # until `final_recovery` closes it (m-25419928)
    ),
    "paid and lost": (
        {"status": "failed", "final_lost": True},
        {"vendor_task_id": "t", "last_error": "final_lost", "hours": 25},
        "final_gone",
    ),
    "paid, unclosed still recoverable": (
        {"status": "rendering", "rendering_at": _OLD},
        {"vendor_task_id": "t", "last_error": "finish_failed", "hours": 23},
        "part_final_pending",
    ),
    "failed with a retry left": (
        {"status": "failed"},
        {"vendor_task_id": "t", "last_error": "failed"},
        "part_final_failed",
    ),
}


@pytest.mark.parametrize("case", list(_FINALS))
def test_a_final_nothing_can_bring_is_not_told_to_be_retried_or_awaited(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    case: str,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage)
    block, job, code = _FINALS[case]
    job = dict(job)
    if hours := job.pop("hours", 0):
        job["finished_at"] = datetime.now(UTC) - timedelta(hours=hours)
    jobs = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND kind = 'final'"
    assert _count(world.tenant, jobs, d=world.part) == 1
    _failed_job(world, **job)
    _part_block(world, **block)
    before, count, files = world.original(), world.pieces(), len(world.objects.objects)

    view = world.view()
    assert (view.can_edit, view.code) == (False, code), view
    if code == "final_gone":
        assert view.owner_message == edit.FINAL_GONE_TEXT
    with pytest.raises(cap.ClipAiPartsRefused) as raised:
        world.trim()
    assert raised.value.code == code
    assert (world.original(), world.pieces(), len(world.objects.objects)) == (before, count, files)


def test_the_screen_reads_the_parts_of_an_approved_clip_only_when_asked_to(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    from Qualify.creative_provider import clip_ai_parts_read

    world = _Approved(monkeypatch, footage)
    before = world.original()
    (plain,) = clip_ai_parts_read(world.tenant, world.clip)
    (asked,) = clip_ai_parts_read(world.tenant, world.clip, approved=True)
    assert (plain.state, plain.made_s) == ("ready", 0.0)
    assert asked.state == "to_review" and asked.made_s > 1 and asked.places == plain.places
    assert clip_ai_parts_read(uuid4(), world.clip, approved=True) == ()  # another business
    assert world.original() == before


@pytest.mark.parametrize("status", ["scheduled", "publishing", "published"])
def test_only_a_date_that_can_still_be_cancelled_is_said_of_the_approved_one(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    status: str,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    from Qualify.planner_provider import cancellable_date_href

    world = _Approved(monkeypatch, footage)
    assert cancellable_date_href(world.tenant, world.clip) == ""  # no date
    _calendar(world, status)
    before = world.original()
    href = cancellable_date_href(world.tenant, world.clip)
    assert world.original() == before  # nothing is cancelled nor changed
    if status != "scheduled":
        assert href == ""
        return
    # its final is ready but not confirmed: the event would open the review, with no cancel
    assert href.startswith("/planner?semana=") and "ficha" not in href
    world.sql(  # with no preview/final step left there is nothing to confirm
        "UPDATE image_assets SET params = params - 'draft' WHERE draft_id IN (:c, :p)",
        c=world.clip,
        p=world.part,
    )
    href = cancellable_date_href(world.tenant, world.clip)
    ((event,),) = world.rows("SELECT id FROM calendar_events WHERE post_id = :d", d=world.clip)
    assert href.startswith("/planner?semana=") and href.endswith(f"&ficha={event}")
    assert cancellable_date_href(uuid4(), world.clip) == ""  # another business
    when = "UPDATE calendar_events SET scheduled_at = now() + :s * interval '1 day'"
    world.sql(when, s=-3)  # «Venció»
    assert cancellable_date_href(world.tenant, world.clip) == ""
    world.sql(when, s=3)
    assert cancellable_date_href(world.tenant, world.clip) != ""
    world.sql("UPDATE calendar_events SET status = 'cancelled'")
    assert cancellable_date_href(world.tenant, world.clip) == ""


# -- two connections at once -------------------------------------------------------------------


def _together(*calls: Any) -> list[Any]:
    out: list[Any] = [None] * len(calls)

    def run(at: int) -> None:
        try:
            out[at] = calls[at]()
        except Exception as exc:  # noqa: BLE001 — the outcome under test
            out[at] = exc

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    return out


@pytest.mark.parametrize("same_tap", [True, False], ids=["one-tap-twice", "two-tabs"])
def test_two_saves_at_once_make_one_copy(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    same_tap: bool,
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage)
    drafts, _, _ = world.pieces()
    both = threading.Barrier(2)
    real = world.edit._copy_files  # noqa: SLF001

    def copy_files(*args: Any) -> None:
        real(*args)
        both.wait(timeout=60)  # both read the original before either writes

    monkeypatch.setattr(world.edit, "_copy_files", copy_files)
    key = uuid4()
    first, second = _together(
        lambda: world.trim(key=key), lambda: world.trim(key=key if same_tap else uuid4())
    )
    assert first.draft_id == second.draft_id
    outcomes = sorted((first.outcome, second.outcome))
    assert outcomes == (["created", "created"] if same_tap else ["created", "open_copy"])
    assert world.pieces()[0] == drafts + 2  # one Clip and its one part
    versions = "SELECT count(*) FROM creation_charges WHERE draft_id = :d AND revision = 2"
    assert _count(world.tenant, versions, d=first.draft_id) == 1


def test_two_trims_of_one_made_clip_at_once_make_one_version(
    monkeypatch: pytest.MonkeyPatch,
    footage: dict[float, bytes],
    assemble_at_the_sources_size: None,
    assembly_files: None,
    no_normalize_jobs: None,
) -> None:
    world = _Approved(monkeypatch, footage)
    copy = world.trim().draft_id
    assert world.generate(copy).status == "generated"
    (part,) = world.parts_of(copy)
    actions = act.ClipAiPartActions(world.content)
    both = threading.Barrier(2)
    real = actions._write_and_dispatch  # noqa: SLF001

    def write_and_dispatch(*args: Any) -> Any:
        both.wait(timeout=60)  # both read the Clip before either writes
        return real(*args)

    monkeypatch.setattr(actions, "_write_and_dispatch", write_and_dispatch)

    def trim() -> Any:
        return actions.trim_parts(
            tenant_id=world.tenant,
            user_id=world.user,
            clip_id=copy,
            trims=((part, 0.0, 1.5),),
        )

    outcomes = _together(trim, trim)
    refused = [o for o in outcomes if isinstance(o, Exception)]
    assert [getattr(o, "code", o) for o in refused] == ["clip_moved"]
    assert world.draft(copy).revision == 3
    queued = "SELECT count(*) FROM creative_jobs WHERE draft_id = :d AND revision = 3"
    assert _count(world.tenant, queued, d=copy) == 1
