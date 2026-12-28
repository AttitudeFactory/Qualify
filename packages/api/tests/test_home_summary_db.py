"""`read_home_counts` against the real database (m-24842962, NAV-4): the counts respect
RLS — two tenants, each sees only its own.

Fresh tenant ids per run: the app role cannot DELETE `threads`/`messages`, so reusing
fixed ids would let earlier runs leak into the exact counts asserted here.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.home import read_home_counts
from qualify_api.tenancy.models import Tenant, User

pytestmark = pytest.mark.db

NOW = datetime.now(UTC)

_THREAD = text(
    """
    INSERT INTO threads (id, tenant_id, connection_id, channel, external_thread_id, status,
                         last_message_at, last_inbound_at)
    VALUES (:id, :tenant_id, :connection_id, :channel, :ext, 'open', :at, :at)
    """
)
_MESSAGE = text(
    """
    INSERT INTO messages (id, tenant_id, thread_id, connection_id, external_message_id,
                          direction, text, posted_at, shape_version)
    VALUES (:id, :tenant_id, :thread_id, :connection_id, :ext, :direction, 'hola', :at,
            'test')
    """
)


def _tenant_with_connection(name: str) -> tuple[UUID, UUID]:
    tenant_id = uuid4()
    with admin_session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                name=f"home-{name}-{tenant_id.hex[:6]}",
                country="CO",
                timezone="America/Bogota",
                currency="COP",
            )
        )
        session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant_id, email=f"u-{uuid4()}@home.co", display_name="U")
        session.add_all([app, user])
        session.flush()
        app_id, user_id = app.id, user.id
    with tenant_session(tenant_id) as session:
        connection = SocialConnection(
            tenant_id=tenant_id,
            platform_app_id=app_id,
            platform="instagram",
            account_type="business",
            external_account_id=f"ig-{uuid4().hex[:12]}",
            linked_page_id="page-1",
            granted_scopes=["instagram_manage_messages"],
            status="active",
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(connection)
        session.flush()
        return tenant_id, connection.id


def _dm_waiting(tenant_id: UUID, connection_id: UUID, *, channel: str = "dm") -> None:
    """A thread whose last message is an unread inbound one: someone is waiting."""
    thread_id = uuid4()
    with tenant_session(tenant_id) as session:
        session.execute(
            _THREAD,
            {
                "id": thread_id,
                "tenant_id": tenant_id,
                "connection_id": connection_id,
                "channel": channel,
                "ext": uuid4().hex,
                "at": NOW - timedelta(hours=1),
            },
        )
        session.execute(
            _MESSAGE,
            {
                "id": uuid4(),
                "tenant_id": tenant_id,
                "thread_id": thread_id,
                "connection_id": connection_id,
                "ext": uuid4().hex,
                "direction": "inbound",
                "at": NOW - timedelta(hours=1),
            },
        )


def test_each_tenant_counts_only_its_own() -> None:
    tenant_a, conn_a = _tenant_with_connection("a")
    tenant_b, conn_b = _tenant_with_connection("b")
    _dm_waiting(tenant_a, conn_a)
    for _ in range(3):
        _dm_waiting(tenant_b, conn_b)
    _dm_waiting(tenant_b, conn_b, channel="whatsapp")

    a = read_home_counts(tenant_a, now=NOW)
    b = read_home_counts(tenant_b, now=NOW)

    assert (a.people_waiting, a.messages_week_dm, a.messages_week_whatsapp) == (1, 1, 0)
    assert (b.people_waiting, b.messages_week_dm, b.messages_week_whatsapp) == (3, 3, 1)
    assert a.instagram_connected and b.instagram_connected
    assert not a.has_publication and a.drafts_to_approve == 0


def test_a_tenant_with_nothing_reads_zeros() -> None:
    tenant_id, _conn = _tenant_with_connection("empty")
    counts = read_home_counts(tenant_id, now=NOW)
    assert counts.people_waiting == counts.messages_week == counts.mentions_week == 0
    assert counts.instagram_connected


def _draft_with_preview(tenant_id: UUID, *, created: datetime, status: str = "draft") -> None:
    """A generated publication whose video is a vista previa made at `created`."""
    from qualify_api.creative.models import ContentBrief, ContentDraft, ImageAsset
    from qualify_api.tenancy.models import Brand

    with admin_session() as session:
        brand = Brand(tenant_id=tenant_id, name=f"home-brand-{uuid4().hex[:6]}")
        session.add(brand)
        session.flush()
        brand_id = brand.id
    with tenant_session(tenant_id) as session:
        brief = ContentBrief(
            tenant_id=tenant_id,
            brand_id=brand_id,
            objective="sale",
            topic="shawarma mixto",
            platform="instagram",
            format="reels_9_16",
            intent="organic",
            content_type="product",
            image_route="template_only",
            kind="clip",
        )
        session.add(brief)
        session.flush()
        draft = ContentDraft(
            tenant_id=tenant_id,
            brand_id=brand_id,
            brief_id=brief.id,
            status="generated",
            pipeline_version="creative-v2",
        )
        session.add(draft)
        session.flush()
        session.add(
            ImageAsset(
                tenant_id=tenant_id,
                draft_id=draft.id,
                media_url=f"generated/{tenant_id}/{draft.id}/clip.mp4",
                object_key=f"generated/{tenant_id}/{draft.id}/clip.mp4",
                position=0,
                params={"draft": {"status": status, "created_at": created.timestamp()}},
            )
        )


def test_videos_about_to_expire_are_counted_from_two_days_before() -> None:
    """Founder 2026-10-24: a vista previa lasts 7 days; Inicio warns from 2 days before."""
    tenant_id, _conn = _tenant_with_connection("expiring")
    _draft_with_preview(tenant_id, created=NOW - timedelta(days=6))  # 1 day left: counted
    _draft_with_preview(tenant_id, created=NOW - timedelta(days=5, hours=1))  # counted
    _draft_with_preview(tenant_id, created=NOW - timedelta(days=2))  # 5 days left: not yet
    _draft_with_preview(tenant_id, created=NOW - timedelta(days=8))  # expired: not counted
    _draft_with_preview(tenant_id, created=NOW - timedelta(days=6), status="final")
    assert read_home_counts(tenant_id, now=NOW).videos_expiring_soon == 2


def _video_row(
    tenant_id: UUID, draft_id: UUID, block: dict[str, str], version_id: UUID | None = None
) -> None:
    from qualify_api.creative.models import ImageAsset

    key = f"generated/{tenant_id}/{draft_id}/{uuid4().hex}.mp4"
    with tenant_session(tenant_id) as session:
        session.add(
            ImageAsset(
                tenant_id=tenant_id,
                draft_id=draft_id,
                media_url=key,
                object_key=key,
                media_type="video",
                position=0,
                version_id=version_id,
                params={"draft": block},
            )
        )


def _piece(
    tenant_id: UUID,
    block: dict[str, str],
    *,
    approval: str = "approved",
    parent_id: UUID | None = None,
    part_index: int | None = None,
    media: dict[str, object] | None = None,
) -> tuple[UUID, UUID]:
    """A Clip (or, with `parent_id`, one of its AI parts) with one video; (draft, brand)."""
    from qualify_api.creative.models import ContentBrief, ContentDraft
    from qualify_api.tenancy.models import Brand

    with admin_session() as session:
        brand = Brand(tenant_id=tenant_id, name=f"home-brand-{uuid4().hex[:6]}")
        session.add(brand)
        session.flush()
        brand_id = brand.id
    with tenant_session(tenant_id) as session:
        brief = ContentBrief(
            tenant_id=tenant_id,
            brand_id=brand_id,
            objective="sale",
            topic="shawarma mixto",
            platform="instagram",
            format="reels_9_16",
            intent="organic",
            content_type="product",
            image_route="template_only",
            kind="clip",
            media=media or {},
        )
        session.add(brief)
        session.flush()
        draft = ContentDraft(
            tenant_id=tenant_id,
            brand_id=brand_id,
            brief_id=brief.id,
            status=approval,
            pipeline_version="creative-v2",
            parent_draft_id=parent_id,
            part_index=part_index,
        )
        session.add(draft)
        session.flush()
        draft_id = draft.id
    _video_row(tenant_id, draft_id, block)
    return draft_id, brand_id


def _clip(tenant_id: UUID, status: str = "clip_final_pending", **piece: str) -> UUID:
    return _piece(tenant_id, {"finish": "clip_final", "status": status}, **piece)[0]


def _part(tenant_id: UUID, clip_id: UUID, status: str, index: int = 1) -> UUID:
    return _piece(
        tenant_id,
        {"status": status},
        parent_id=clip_id,
        part_index=index,
        media={"part": {}},
    )[0]


def _new_version(tenant_id: UUID, draft_id: UUID, block: dict[str, str]) -> None:
    """The draft now shows a second version, with `block`; its first video stays as old."""
    from qualify_api.creative.models import ContentDraft, PieceVersion

    with tenant_session(tenant_id) as session:
        draft = session.get(ContentDraft, draft_id)
        versions = [
            PieceVersion(
                id=uuid4(),
                tenant_id=tenant_id,
                brand_id=draft.brand_id,
                draft_id=draft_id,
                revision=number,
                status="active",
                model_id="test",
                pipeline_version="creative-v2",
                requires_ai_disclosure=False,
            )
            for number in (1, 2)
        ]
        session.add_all(versions)
        session.flush()
        first, second = (version.id for version in versions)
        session.execute(
            text("UPDATE image_assets SET version_id = :v WHERE draft_id = :d"),
            {"v": first, "d": draft_id},
        )
        draft.active_version_id = second
    _video_row(tenant_id, draft_id, block, second)


def _failed_finals(tenant_id: UUID) -> int:
    """Inicio's count, checked against the list its notice opens: they never differ."""
    from Qualify.final_review_provider import failed_candidate_ids

    count = read_home_counts(tenant_id, now=NOW).finals_failed
    listed = failed_candidate_ids(tenant_id)
    assert len(listed) == len(set(listed)) == count
    return count


def _assembly_failed(tenant_id: UUID) -> None:
    _clip(tenant_id, "clip_final_failed")


def _one_part_failed(tenant_id: UUID) -> None:
    clip = _clip(tenant_id)
    _part(tenant_id, clip, "failed")
    _part(tenant_id, clip, "part_final", 2)


def _two_parts_failed(tenant_id: UUID) -> None:
    clip = _clip(tenant_id)
    _part(tenant_id, clip, "failed")
    _part(tenant_id, clip, "failed", 2)


def _scene_failed(tenant_id: UUID) -> None:
    from qualify_api.creative.models import ContentBrief, ContentDraft

    scene = _part(tenant_id, _clip(tenant_id), "failed")
    with tenant_session(tenant_id) as session:
        brief = session.get(ContentBrief, session.get(ContentDraft, scene).brief_id)
        brief.kind, brief.media = "character_scene", {}


def _removed_part_failed(tenant_id: UUID) -> None:
    part = _part(tenant_id, _clip(tenant_id), "failed")
    with tenant_session(tenant_id) as session:
        user = session.execute(text("SELECT id FROM users LIMIT 1")).scalar_one()
        session.execute(
            text(
                "UPDATE content_drafts SET part_removed_at = now(), part_removed_by = :u "
                "WHERE id = :d"
            ),
            {"u": user, "d": part},
        )


def _old_part_version_failed(tenant_id: UUID) -> None:
    part = _part(tenant_id, _clip(tenant_id), "failed")
    _new_version(tenant_id, part, {"status": "rendering"})


def _old_clip_version_failed(tenant_id: UUID) -> None:
    clip = _clip(tenant_id, "clip_final_failed")
    _new_version(tenant_id, clip, {"finish": "clip_final", "status": "clip_final_pending"})


def _unapproved_part_failed(tenant_id: UUID) -> None:
    _piece(
        tenant_id,
        {"status": "failed"},
        approval="generated",
        parent_id=_clip(tenant_id),
        part_index=1,
        media={"part": {}},
    )


def _avatar_block_failed(tenant_id: UUID) -> None:
    """An avatar block is a `clip` child without `media.part`: not an AI part of the Clip."""
    _piece(tenant_id, {"status": "failed"}, parent_id=_clip(tenant_id), part_index=1)


def _video_by_parts_failed(tenant_id: UUID) -> None:
    """A part of a «Video por partes» (`shot_video`) is outside this rule."""
    from qualify_api.creative.models import ContentBrief, ContentDraft

    parent, _ = _piece(tenant_id, {"status": "final_ready"})
    part = _part(tenant_id, parent, "failed")
    with tenant_session(tenant_id) as session:
        for draft_id in (parent, part):
            brief = session.get(ContentBrief, session.get(ContentDraft, draft_id).brief_id)
            brief.kind, brief.media = "shot_video", {}


def _waiting(tenant_id: UUID) -> None:
    clip = _clip(tenant_id)
    _part(tenant_id, clip, "rendering")
    _part(tenant_id, clip, "draft", 2)


def _ready(tenant_id: UUID) -> None:
    _part(tenant_id, _clip(tenant_id, "final_ready"), "failed")


def _not_approved(tenant_id: UUID) -> None:
    _clip(tenant_id, "clip_final_failed", approval="generated")


def _plain_video_failed(tenant_id: UUID) -> None:
    _piece(tenant_id, {"status": "failed"})


@pytest.mark.parametrize(
    ("make", "expected"),
    [
        (_assembly_failed, 1),
        (_one_part_failed, 1),
        (_two_parts_failed, 1),
        (_scene_failed, 1),
        (_removed_part_failed, 0),
        (_old_part_version_failed, 0),
        (_old_clip_version_failed, 0),
        (_unapproved_part_failed, 0),
        (_avatar_block_failed, 0),
        (_video_by_parts_failed, 0),
        (_waiting, 0),
        (_ready, 0),
        (_not_approved, 0),
        (_plain_video_failed, 1),
    ],
)
def test_a_failed_video_final_is_counted_once_and_listed(
    make: Callable[[UUID], None], expected: int
) -> None:
    """m-25406906: a Clip's failed final (its assembly or a part's) warns on Inicio."""
    tenant_id, _conn = _tenant_with_connection("final")
    make(tenant_id)
    assert _failed_finals(tenant_id) == expected


def test_the_list_names_the_clip_not_its_failed_part() -> None:
    from Qualify.final_review_provider import failed_candidate_ids

    tenant_id, _conn = _tenant_with_connection("final-id")
    clip = _clip(tenant_id)
    _part(tenant_id, clip, "failed")
    assert failed_candidate_ids(tenant_id) == (str(clip),)


def test_another_business_failed_clip_is_not_counted() -> None:
    mine, _ = _tenant_with_connection("final-mine")
    other, _ = _tenant_with_connection("final-other")
    _one_part_failed(other)
    assert (_failed_finals(mine), _failed_finals(other)) == (0, 1)
