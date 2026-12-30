"""`db`-marked (m-25389196): what «Editar video» reads of a made Clip against the test
Postgres — its own with the revision, nothing for another business, and why an approved or
an expired one does not open."""

from __future__ import annotations

import json
from collections.abc import Callable
from uuid import UUID, uuid4

import pytest
from qualify_api.auth import start_brand_kit_draft
from qualify_api.creative.clip_avatar import AvatarBlockRequest, block_brief
from qualify_api.creative.queue_dispatch import SWITCH
from qualify_api.creative.service import PostgresContentRepository
from qualify_creative.enums import ContentFormat, ContentKind
from qualify_creative.schemas import ContentBrief, MediaInputs, PartRef, SourceSegment
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from . import clip_made_editor_provider as made_provider
from . import creative_provider as provider
from .connections_provider import acting_user_id

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def _queue_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """A made Clip only opens with the generation queue on, as saving needs it."""
    monkeypatch.setenv(SWITCH, "queue")


def _business() -> tuple[UUID, UUID, UUID]:
    email = f"negocio-{uuid4().hex[:8]}@example.com"
    tenant = start_brand_kit_draft(
        email, country="CO", timezone="America/Bogota", currency="COP"
    ).tenant_id
    brand = provider.default_brand_id(tenant)
    user = acting_user_id(tenant)
    assert brand is not None and user is not None
    return tenant, brand, user


def _made_clip(tenant: UUID, brand: UUID, user: UUID) -> UUID:
    """A Clip of one own video, «Por aprobar» with a done version, at revision 3."""
    source = f"uploads/{tenant}/a.mp4"
    brief = ContentBrief.model_validate(
        {
            "brand_id": brand,
            "objective": "sale",
            "topic": "arepa",
            "image_route": "from_upload",
            "source_media_key": source,
            "kind": ContentKind.CLIP,
            "format": ContentFormat.REELS_9_16,
            "variants_requested": 1,
            "media": MediaInputs(
                clip_reference_mode="local",
                segments=(SourceSegment(key=source, start_s=0, end_s=4, speed=1),),
            ),
        }
    )
    draft = PostgresContentRepository().insert_brief_and_draft(
        tenant_id=tenant,
        user_id=user,
        brief=brief,
        voice_profile_version=1,
        pipeline_version="creative-v1",
    )
    version = uuid4()
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "INSERT INTO piece_versions (id, tenant_id, brand_id, draft_id, revision, status)"
                " VALUES (:v, :t, :b, :d, 3, 'active')"
            ),
            {"v": version, "t": tenant, "b": brand, "d": draft},
        )
        session.execute(
            text(
                "UPDATE content_drafts SET status = 'generated', revision = 3,"
                " active_version_id = :v WHERE id = :d"
            ),
            {"v": version, "d": draft},
        )
    return draft


def _set(tenant: UUID, draft: UUID, assignment: str) -> None:
    with tenant_session(tenant) as session:
        session.execute(text(f"UPDATE content_drafts SET {assignment} WHERE id = :d"), {"d": draft})


def test_an_own_clip_is_read_with_its_revision_and_only_by_its_business() -> None:
    tenant, brand, user = _business()
    clip = _made_clip(tenant, brand, user)

    read = made_provider.read_made_clip(tenant, clip)

    assert read is not None and read.clip is not None
    assert (read.reason, read.revision) == ("", 3)
    assert [block.kind for block in read.clip.blocks] == ["video"]
    other, _, _ = _business()
    assert made_provider.read_made_clip(other, clip) is None


@pytest.mark.parametrize(
    ("assignment", "reason"),
    [("status = 'approved'", "approved"), ("media_purged_at = now()", "purged")],
)
def test_an_approved_or_expired_clip_says_why_it_does_not_open(
    assignment: str, reason: str
) -> None:
    tenant, brand, user = _business()
    clip = _made_clip(tenant, brand, user)
    _set(tenant, clip, assignment)
    try:
        read = made_provider.read_made_clip(tenant, clip)

        assert read is not None
        assert (read.reason, read.clip) == (reason, None)
    finally:
        # a purged row left behind is picked up by other `db` tests
        _set(tenant, clip, "media_purged_at = NULL")


def _version(tenant: UUID, brand: UUID, draft: UUID, revision: int, *, active: bool) -> UUID:
    version = uuid4()
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "INSERT INTO piece_versions (id, tenant_id, brand_id, draft_id, revision, status)"
                " VALUES (:v, :t, :b, :d, :r, 'active')"
            ),
            {"v": version, "t": tenant, "b": brand, "d": draft, "r": revision},
        )
    if active:
        _set(tenant, draft, f"active_version_id = '{version}'")
    return version


def _asset(tenant: UUID, draft: UUID, version: UUID, key: str, params: dict) -> None:
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "INSERT INTO image_assets (id, tenant_id, draft_id, version_id, media_url,"
                " object_key, content_type, width, height, media_type, params)"
                " VALUES (:i, :t, :d, :v, 'unused', :k, 'video/mp4', 90, 160, 'video',"
                " CAST(:p AS jsonb))"
            ),
            {
                "i": uuid4(),
                "t": tenant,
                "d": draft,
                "v": version,
                "k": key,
                "p": json.dumps(params),
            },
        )


def _part_brief(clip: ContentBrief) -> ContentBrief:
    """The brief of an AI part of `clip`, as `check_part_link` takes it."""
    media = MediaInputs(part=PartRef(index=1, mode="reference", seconds=4), duration_seconds=4)
    return ContentBrief.model_validate({**clip.model_dump(), "media": media})


def _avatar_brief(clip: ContentBrief) -> ContentBrief:
    """The brief of an avatar block of `clip`."""
    request = AvatarBlockRequest(
        kind="presenter", script="Hola, pide el tuyo.", avatar_prompt="Una mujer sonriente"
    )
    return block_brief(clip, request)


def _child(
    tenant: UUID, user: UUID, parent: UUID, make: Callable[[ContentBrief], ContentBrief]
) -> tuple[UUID, str]:
    """A child of `parent` with the brief `make` gives, and a file key of its."""
    repo = PostgresContentRepository()
    with tenant_session(tenant) as session:
        brief_id = session.execute(
            text("SELECT brief_id FROM content_drafts WHERE id = :d"), {"d": parent}
        ).scalar_one()
    clip = repo.get_brief(tenant_id=tenant, brief_id=brief_id)
    assert clip is not None
    child = repo.insert_brief_and_draft(
        tenant_id=tenant,
        user_id=user,
        brief=make(clip),
        voice_profile_version=1,
        pipeline_version="creative-v1",
        parent_draft_id=parent,
        part_index=1,
    )
    return child, f"t/{tenant}/generated/{child}/{uuid4()}.mp4"


def _plays(tenant: UUID, clip: UUID, key: str) -> None:
    """The Clip's recipe plays `key` after its own video."""
    with tenant_session(tenant) as session:
        session.execute(
            text(
                "UPDATE content_briefs SET media = jsonb_set(media, '{segments}',"
                " (media->'segments') || CAST(:s AS jsonb)) WHERE id ="
                " (SELECT brief_id FROM content_drafts WHERE id = :d)"
            ),
            {"s": json.dumps([{"key": key, "start_s": 0, "end_s": 4}]), "d": clip},
        )


def test_a_clip_whose_active_version_has_a_final_does_not_open() -> None:
    tenant, brand, user = _business()
    clip = _made_clip(tenant, brand, user)
    with tenant_session(tenant) as session:
        version = session.execute(
            text("SELECT active_version_id FROM content_drafts WHERE id = :d"), {"d": clip}
        ).scalar_one()
    _asset(tenant, clip, version, f"t/{tenant}/generated/{clip}/final.mp4", {"clip_final": {}})

    read = made_provider.read_made_clip(tenant, clip)

    assert read is not None and (read.reason, read.clip) == ("has_final", None)


def test_a_file_of_an_older_version_of_a_part_is_that_parts_and_is_not_trimmed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_CLIP_AI_PARTS", "on")
    tenant, brand, user = _business()
    clip = _made_clip(tenant, brand, user)
    part, old = _child(tenant, user, clip, _part_brief)
    params = {"duration_seconds": 5, "part": {"made_seconds": 5.0}}
    _asset(tenant, part, _version(tenant, brand, part, 1, active=False), old, params)
    new = f"t/{tenant}/generated/{part}/{uuid4()}.mp4"
    _asset(tenant, part, _version(tenant, brand, part, 2, active=True), new, params)
    _plays(tenant, clip, old)

    read = made_provider.read_made_clip(tenant, clip)

    assert read is not None and read.clip is not None
    block = read.clip.blocks[1]
    assert (block.kind, block.part_id, block.trim_code) == ("ai_part", part, "part_not_in_video")
    assert read.files[1] == ("block-2", old)


@pytest.mark.parametrize(("own", "kind"), [(True, "avatar"), (False, "video")])
def test_only_an_avatar_of_this_clip_is_its_avatar(own: bool, kind: str) -> None:
    tenant, brand, user = _business()
    clip = _made_clip(tenant, brand, user)
    parent = clip if own else _made_clip(tenant, brand, user)
    avatar, key = _child(tenant, user, parent, _avatar_brief)
    _asset(tenant, avatar, _version(tenant, brand, avatar, 1, active=True), key, {})
    _plays(tenant, clip, key)

    read = made_provider.read_made_clip(tenant, clip)

    assert read is not None and read.clip is not None
    assert [block.kind for block in read.clip.blocks] == ["video", kind]


def test_a_clip_with_a_removed_part_does_not_open_with_the_switch_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_CLIP_AI_PARTS", "off")
    tenant, brand, user = _business()
    clip = _made_clip(tenant, brand, user)
    part, _key = _child(tenant, user, clip, _part_brief)
    assert PostgresContentRepository().mark_part_removed(
        tenant_id=tenant, draft_id=part, user_id=user
    )

    read = made_provider.read_made_clip(tenant, clip)

    assert read is not None and (read.reason, read.clip) == ("ai_parts_off", None)


def test_a_part_adopted_from_a_try_is_read_as_a_part(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_CLIP_AI_PARTS", "on")
    tenant, brand, user = _business()
    clip = _made_clip(tenant, brand, user)
    repo = PostgresContentRepository()
    with tenant_session(tenant) as session:
        brief_id = session.execute(
            text("SELECT brief_id FROM content_drafts WHERE id = :d"), {"d": clip}
        ).scalar_one()
    own = repo.get_brief(tenant_id=tenant, brief_id=brief_id)
    assert own is not None
    loose = repo.insert_brief_and_draft(
        tenant_id=tenant,
        user_id=user,
        brief=_part_brief(own),
        voice_profile_version=1,
        pipeline_version="creative-v1",
        try_key=uuid4(),
    )
    assert repo.adopt_tries(tenant_id=tenant, clip_id=clip, places=((loose, 1),)) == {loose}
    key = f"t/{tenant}/generated/{loose}/{uuid4()}.mp4"
    params = {"duration_seconds": 4, "part": {"made_seconds": 4.0}}
    _asset(tenant, loose, _version(tenant, brand, loose, 1, active=True), key, params)
    _plays(tenant, clip, key)

    read = made_provider.read_made_clip(tenant, clip)

    assert read is not None and read.clip is not None
    block = read.clip.blocks[1]
    assert (block.kind, block.part_id, block.trim_code) == ("ai_part", loose, "")
    assert block.made == (0.0, 4.0)
