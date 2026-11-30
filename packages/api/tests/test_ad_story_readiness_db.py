"""HIS-2 (m-25130282): each cause a historia cannot be a story ad, read against real
Postgres and RLS. Each case changes one fact of a ready piece and puts it back."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from packages.api.tests.test_ad_audience_db import audience_world as shared_audience_world
from packages.api.tests.test_ad_unpublished_db import publish
from packages.api.tests.test_ad_unpublished_db import unpublished_world as shared_unpublished
from qualify_shared.db.connection_purge import connection_purge_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.ads.enhancements import FEATURES
from qualify_api.ads.enhancements_service import save_brand_enhancements
from qualify_api.ads.story_readiness import StoryBlock, story_block
from qualify_api.tenancy.acting import acting_login

pytestmark = pytest.mark.db
audience_world = shared_audience_world
unpublished_world = shared_unpublished

_CASES = [
    (StoryBlock.NOT_APPROVED, "UPDATE content_drafts SET status='draft' WHERE id=:draft"),
    (StoryBlock.EDITED, "UPDATE content_drafts SET revision=revision+1 WHERE id=:draft"),
    (StoryBlock.FILES_DELETED, "UPDATE content_drafts SET media_purged_at=now() WHERE id=:draft"),
    (StoryBlock.NO_VERTICAL, "UPDATE image_assets SET height=width WHERE id=:vertical"),
    (  # approved long ago: no longer «cover on its way» (m-25188222)
        StoryBlock.VIDEO_WITHOUT_COVER,
        """WITH old AS (UPDATE content_drafts SET approved_at=now()-interval '1 day'
          WHERE id=:draft) UPDATE image_assets SET media_type='video',content_type='video/mp4'
          WHERE id=:vertical""",
    ),
    (StoryBlock.NO_AD_ACCOUNT, "UPDATE ad_accounts SET selected=false WHERE id=:account"),
    (StoryBlock.RECONNECT, "UPDATE ad_accounts SET available=false WHERE id=:account"),
    (StoryBlock.CURRENCY, "UPDATE ad_accounts SET currency='USD' WHERE id=:account"),
]


def _ids(source) -> dict:
    return {
        "draft": source.draft_id,
        "vertical": source.vertical.asset_id,
        "account": source.account_id,
    }


@pytest.mark.parametrize(("expected", "change"), _CASES, ids=[c[0].value for c in _CASES])
def test_each_cause_is_named(unpublished_world, expected: StoryBlock, change: str) -> None:
    source, _, login, _ = unpublished_world
    with acting_login(login):
        assert story_block(source.tenant_id, source.draft_id) is None
    with tenant_session(source.tenant_id) as session:
        session.execute(text(change), _ids(source))
    with acting_login(login):
        assert story_block(source.tenant_id, source.draft_id) == expected


def test_another_business_only_sees_a_missing_piece(unpublished_world) -> None:
    source, *_ = unpublished_world
    assert story_block(uuid4(), source.draft_id) == StoryBlock.MISSING
    assert story_block(source.tenant_id, uuid4()) == StoryBlock.MISSING


def test_a_chat_button_saved_in_the_piece(unpublished_world) -> None:
    source, _, login, _ = unpublished_world
    variant = uuid4()
    copy = {"caption": "Texto", "ads_cta_type": "WHATSAPP_MESSAGE", "ads_destination_url": ""}
    with tenant_session(source.tenant_id) as session:
        session.execute(
            text("""INSERT INTO copy_variants (id,tenant_id,draft_id,ordinal,copy,model_id)
          VALUES(:id,:tenant,:draft,0,CAST(:copy AS jsonb),'fixture')"""),
            {
                "id": variant,
                "tenant": source.tenant_id,
                "draft": source.draft_id,
                "copy": json.dumps(copy | {"ads_destination_url": "https://example.org"}),
            },
        )
        session.execute(
            text("UPDATE content_drafts SET selected_variant_id=:variant WHERE id=:draft"),
            {"variant": variant, "draft": source.draft_id},
        )
    with acting_login(login):
        assert story_block(source.tenant_id, source.draft_id) == StoryBlock.BUTTON


def test_brand_letting_meta_change_its_ads(unpublished_world) -> None:
    source, _, login, _ = unpublished_world
    with acting_login(login):
        save_brand_enhancements(
            tenant_id=source.tenant_id,
            brand_id=source.brand_id,
            values=dict.fromkeys(FEATURES, False) | {FEATURES[0]: True},
            expected_version=0,
        )
        assert story_block(source.tenant_id, source.draft_id) == StoryBlock.ENHANCEMENTS


def test_missing_permission_to_advertise(unpublished_world) -> None:
    source, _, login, _ = unpublished_world
    with connection_purge_session(source.tenant_id) as session:
        session.execute(
            text("DELETE FROM ad_oauth_credentials WHERE connection_id=:connection"),
            {"connection": source.connection_id},
        )
    with acting_login(login):
        assert story_block(source.tenant_id, source.draft_id) == StoryBlock.AD_PERMISSION


def test_a_historia_qualify_published_can_still_be_a_story_ad(unpublished_world) -> None:
    """Epic D1: the story ad is a new 9:16 creative, so publication is never a cause."""
    source, _, login, actor = unpublished_world
    publish(source, actor)
    with acting_login(login):
        assert story_block(source.tenant_id, source.draft_id) is None


def test_reading_the_causes_never_waits_on_the_brand_row(unpublished_world) -> None:
    """Approval locks the brand row (`read_policy`); a page load reads around it."""
    source, _, login, _ = unpublished_world

    def read() -> StoryBlock | None:
        with acting_login(login):
            return story_block(source.tenant_id, source.draft_id)

    with tenant_session(source.tenant_id) as session, ThreadPoolExecutor(1) as pool:
        session.execute(
            text("SELECT id FROM brands WHERE id=:id FOR UPDATE"), {"id": source.brand_id}
        )
        assert pool.submit(read).result(timeout=10) is None


_AS_VIDEO = """UPDATE image_assets SET media_type='video',content_type='video/mp4'
  WHERE id=:vertical"""
_FAILED_COVER = """INSERT INTO piece_story_covers (tenant_id,draft_id,version_id,source_asset_id,
  source_object_key,state,pipeline_version,failure_reason)
SELECT tenant_id,draft_id,version_id,id,object_key,'failed','story-cover-v1','no_frame'
FROM image_assets WHERE id=:vertical"""


@pytest.mark.parametrize(
    ("approved", "failed", "expected"),
    [
        ("now()", False, StoryBlock.COVER_PENDING),
        ("now()", True, StoryBlock.COVER_FAILED),
        ("now()-interval '1 day'", True, StoryBlock.COVER_FAILED),
        ("now()-interval '1 day'", False, StoryBlock.VIDEO_WITHOUT_COVER),
    ],
)
def test_a_video_historias_cover_says_whether_it_is_coming_or_failed(
    unpublished_world, approved: str, failed: bool, expected: StoryBlock
) -> None:
    """m-25188222: a cover the worker could not make, or one still on its way, is named;
    another business never sees either."""
    source, _, login, _ = unpublished_world
    with tenant_session(source.tenant_id) as session:
        session.execute(
            text(f"UPDATE content_drafts SET approved_at={approved} WHERE id=:draft"),
            _ids(source),
        )
        session.execute(text(_AS_VIDEO), _ids(source))
        if failed:
            session.execute(text(_FAILED_COVER), _ids(source))
    with acting_login(login):
        assert story_block(source.tenant_id, source.draft_id) == expected
        assert story_block(uuid4(), source.draft_id) == StoryBlock.MISSING
