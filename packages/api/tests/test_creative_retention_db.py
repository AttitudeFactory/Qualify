"""`db` tests for piece retention (m-24828907, migration 0076): the facts read through
RLS, the purge against a recording gate (dry run and real), the purge log's isolation and
append-only grants, and the production tenant discovery.

Provisioning through `admin_session`; everything under test through `tenant_session`.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from botocore.exceptions import ClientError
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.gate import DeleteRefused, ObjectGate, StoredObject
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import DBAPIError

from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.creative import media_thumbnails, purged_media
from qualify_api.creative import models as creative
from qualify_api.creative.models import (
    ContentDraft,
    ContentDraftPurgeWarning,
    ContentDraftWarningBatch,
    ImageAsset,
)
from qualify_api.creative.pieces import DbPieceFiles
from qualify_api.creative.retention import (
    RETENTION,
    RetentionState,
    piece_prefix,
    purge_expired_pieces,
    purge_pending_objects,
    read_facts,
    retention_of,
    tenants_with_expired_pieces,
    tenants_with_pending_objects,
)
from qualify_api.creative.retention_job import run_piece_purge
from qualify_api.creative.retention_mail import (
    retry_tenant_warnings,
    send_tenant_warnings,
    warning_review_ids,
)
from qualify_api.mail import FakeMailer, MailError, MailRejected, OutgoingMail, ResendMailer
from qualify_api.planner.draft_post_reader import DraftPostReader
from qualify_api.planner.models import CalendarEvent
from qualify_api.planner.post_reader import NotPublishable, UnpublishableReason
from qualify_api.tenancy.models import Brand, Tenant, TenantMember, User
from qualify_api.whatsapp.attachments import PostgresAttachmentReads
from qualify_api.whatsapp.models import WhatsAppOutboxItem

pytestmark = pytest.mark.db

# Distinct from every other schema-test module's tenants.
TENANT_A = UUID("a0000000-0000-4000-8000-000000000907")
TENANT_B = UUID("b0000000-0000-4000-8000-000000000907")
NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)


def _provision(tenant_id: UUID, name: str) -> tuple[UUID, UUID, UUID]:
    """(brand_id, user_id, connection_id), idempotent for the tenant and brand."""
    with admin_session() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(
                Tenant(
                    id=tenant_id,
                    name=name,
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        brand = session.scalar(select(Brand).where(Brand.tenant_id == tenant_id))
        if brand is None:
            brand = Brand(tenant_id=tenant_id, name=f"retention-{name}")
            session.add(brand)
            session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant_id, email=f"r-{uuid4()}@a.co", display_name="U")
        session.add_all([app, user])
        session.flush()
        brand_id, app_id, user_id = brand.id, app.id, user.id
    with tenant_session(tenant_id) as session:
        conn = SocialConnection(
            tenant_id=tenant_id,
            platform_app_id=app_id,
            platform="instagram",
            account_type="business",
            external_account_id=f"ig-{uuid4()}",
            linked_page_id="page-1",
            granted_scopes=["basic"],
            status="active",
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(conn)
        session.flush()
        return brand_id, user_id, conn.id


def _piece(
    tenant_id: UUID,
    brand_id: UUID,
    *,
    generated_days_ago: float | None,
    r2: bool = True,
    parent: UUID | None = None,
    part_index: int | None = None,
) -> UUID:
    """A draft with one image generated `generated_days_ago` days before NOW (no image
    at all with None), in R2 or in the legacy local store. With `parent`, a part of
    that video by parts (ADR 44 child draft, m-24921069)."""
    with tenant_session(tenant_id) as session:
        brief = creative.ContentBrief(
            tenant_id=tenant_id,
            brand_id=brand_id,
            objective="sale",
            topic="Retención",
            platform="instagram",
            format="feed_4_5",
            intent="organic",
            content_type="promotion",
            image_route="template_only",
        )
        session.add(brief)
        session.flush()
        draft = creative.ContentDraft(
            tenant_id=tenant_id,
            brief_id=brief.id,
            brand_id=brand_id,
            status="approved",
            pipeline_version="test",
            category="galeria",
            revision=2,
            approved_revision=2,
            parent_draft_id=parent,
            part_index=part_index,
        )
        session.add(draft)
        session.flush()
        if generated_days_ago is not None:
            key = (
                f"{piece_prefix(tenant_id, draft.id)}r2/a.jpg"
                if r2
                else f"generated/{tenant_id}/{draft.id}/a.jpg"
            )
            session.add(
                creative.ImageAsset(
                    tenant_id=tenant_id,
                    draft_id=draft.id,
                    media_url=key,
                    object_key=key,
                    content_type="image/jpeg",
                    created_at=NOW - timedelta(days=generated_days_ago),
                )
            )
        return draft.id


def _event(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    connection_id: UUID,
    post_id: UUID,
    *,
    status: str,
    days_from_now: float,
) -> None:
    with tenant_session(tenant_id) as session:
        session.add(
            CalendarEvent(
                tenant_id=tenant_id,
                brand_id=brand_id,
                post_id=post_id,
                connection_id=connection_id,
                scheduled_at=NOW + timedelta(days=days_from_now),
                scheduled_tz="America/Bogota",
                status=status,
                destination="post",
                created_by_user_id=user_id,
            )
        )


class RecordingGate:
    """Stands in for `ObjectGate.delete_prefix`: a fixed listing per prefix, every call
    recorded, optional failure for one prefix."""

    def __init__(self, sizes: dict[str, list[int]] | None = None, fail: str = "") -> None:
        self.sizes = sizes or {}
        self.fail = fail
        self.calls: list[tuple[UUID, str, bool]] = []

    def delete_prefix(
        self, tenant_id: UUID, prefix: str, *, execute: bool = False, last: object = None
    ) -> object:
        self.calls.append((tenant_id, prefix, execute))
        if prefix == self.fail:
            raise RuntimeError("R2 down")
        found = self.sizes.get(prefix, [])

        class _Found:
            objects = len(found)
            bytes = sum(found)

        if execute:
            self.sizes[prefix] = []
        return _Found()


def _purged_at(tenant_id: UUID, draft_id: UUID) -> datetime | None:
    with tenant_session(tenant_id) as session:
        return session.get(creative.ContentDraft, draft_id).media_purged_at


def _log(tenant_id: UUID, draft_id: UUID) -> list[creative.ContentDraftPurge]:
    with tenant_session(tenant_id) as session:
        rows = session.scalars(
            select(creative.ContentDraftPurge)
            .where(creative.ContentDraftPurge.draft_id == draft_id)
            .order_by(creative.ContentDraftPurge.purged_at)
        ).all()
        session.expunge_all()
        return list(rows)


# -- facts ---------------------------------------------------------------------------------


def test_facts_read_the_newest_r2_file_and_the_extending_events() -> None:
    brand, user, conn = _provision(TENANT_A, "A")
    draft = _piece(TENANT_A, brand, generated_days_ago=100)
    _event(TENANT_A, brand, user, conn, draft, status="published", days_from_now=-40)
    _event(TENANT_A, brand, user, conn, draft, status="failed", days_from_now=-5)
    _event(TENANT_A, brand, user, conn, draft, status="cancelled", days_from_now=10)
    with tenant_session(TENANT_A) as session:
        facts = read_facts(session, TENANT_A, [draft])[draft]
    assert facts.generated_at == NOW - timedelta(days=100)
    assert facts.last_event_at == NOW - timedelta(days=40)  # failed/cancelled do not count
    assert facts.held is False and facts.purged_at is None


def _whatsapp_send(
    tenant_id: UUID, connection_id: UUID, draft_id: UUID, *, status: str, days_ago: float
) -> None:
    """An outbox row that sent (or tried to send) the piece from a chat (0123)."""
    with tenant_session(tenant_id) as session:
        session.add(
            WhatsAppOutboxItem(
                tenant_id=tenant_id,
                connection_id=connection_id,
                thread_id=None,
                kind="reply",
                payload={
                    "messaging_product": "whatsapp",
                    "to": "573001",
                    "type": "image",
                    "image": {"id": "media-1"},
                },
                status=status,
                sent_at=NOW - timedelta(days=days_ago) if status == "sent" else None,
                attachment={"kind": "piece", "draft_id": str(draft_id)},
            )
        )


def test_a_piece_sent_over_whatsapp_10_days_ago_is_not_purged() -> None:
    """ADR 39 (c), founder decision 2026-11-04 (m-24945888)."""
    brand, _, conn = _provision(TENANT_A, "A")
    sent = _piece(TENANT_A, brand, generated_days_ago=100)
    _whatsapp_send(TENANT_A, conn, sent, status="sent", days_ago=10)
    refused = _piece(TENANT_A, brand, generated_days_ago=100)
    _whatsapp_send(TENANT_A, conn, refused, status="failed", days_ago=10)
    with tenant_session(TENANT_A) as session:
        facts = read_facts(session, TENANT_A, [sent, refused])
    assert facts[sent].last_whatsapp_at == NOW - timedelta(days=10)
    assert facts[refused].last_whatsapp_at is None
    # Another tenant never sees the send.
    with tenant_session(TENANT_B) as session:
        assert read_facts(session, TENANT_B, [sent]) == {}
    gate = RecordingGate()
    purge_expired_pieces(tenant_id=TENANT_A, gate=gate, now=NOW, execute=True)
    touched = {prefix for _, prefix, _ in gate.calls}
    assert piece_prefix(TENANT_A, sent) not in touched and _purged_at(TENANT_A, sent) is None
    assert piece_prefix(TENANT_A, refused) in touched


def test_a_scheduled_event_holds_the_piece() -> None:
    brand, user, conn = _provision(TENANT_A, "A")
    draft = _piece(TENANT_A, brand, generated_days_ago=200)
    _event(TENANT_A, brand, user, conn, draft, status="scheduled", days_from_now=-120)
    with tenant_session(TENANT_A) as session:
        verdict = retention_of(session, TENANT_A, [draft], NOW)[draft]
    assert verdict.state is RetentionState.HELD


def test_a_legacy_local_piece_and_a_piece_without_files_are_out_of_scope() -> None:
    brand, _, _ = _provision(TENANT_A, "A")
    legacy = _piece(TENANT_A, brand, generated_days_ago=200, r2=False)
    empty = _piece(TENANT_A, brand, generated_days_ago=None)
    with tenant_session(TENANT_A) as session:
        assert retention_of(session, TENANT_A, [legacy, empty], NOW) == {}


def test_another_tenant_reads_no_facts() -> None:
    brand, _, _ = _provision(TENANT_A, "A")
    _provision(TENANT_B, "B")
    draft = _piece(TENANT_A, brand, generated_days_ago=100)
    with tenant_session(TENANT_B) as session:
        assert read_facts(session, TENANT_B, [draft]) == {}


# -- the purge -----------------------------------------------------------------------------


def test_a_dry_run_logs_once_and_marks_nothing() -> None:
    brand, _, _ = _provision(TENANT_A, "A")
    draft = _piece(TENANT_A, brand, generated_days_ago=95)
    prefix = piece_prefix(TENANT_A, draft)
    gate = RecordingGate({prefix: [10, 20]})
    for _ in range(2):
        report = purge_expired_pieces(tenant_id=TENANT_A, gate=gate, now=NOW, execute=False)
        assert draft in {piece.draft_id for piece in report.purged}
    assert _purged_at(TENANT_A, draft) is None
    log = _log(TENANT_A, draft)
    assert len(log) == 1  # the second dry run did not log the same piece again
    assert (log[0].object_count, log[0].byte_count, log[0].dry_run) == (2, 30, True)
    assert log[0].prefix == prefix
    assert log[0].expired_at == NOW - timedelta(days=95) + RETENTION
    assert all(execute is False for _, _, execute in gate.calls)


def test_a_real_purge_deletes_logs_and_marks_and_is_idempotent() -> None:
    brand, _, _ = _provision(TENANT_A, "A")
    draft = _piece(TENANT_A, brand, generated_days_ago=91)
    prefix = piece_prefix(TENANT_A, draft)
    gate = RecordingGate({prefix: [5, 5, 5]})
    report = purge_expired_pieces(tenant_id=TENANT_A, gate=gate, now=NOW, execute=True)
    assert (TENANT_A, prefix, True) in gate.calls
    assert report.executed and draft in {piece.draft_id for piece in report.purged}
    assert _purged_at(TENANT_A, draft) == NOW
    assert [(row.object_count, row.dry_run) for row in _log(TENANT_A, draft)] == [(3, False)]
    with tenant_session(TENANT_A) as session:
        assert retention_of(session, TENANT_A, [draft], NOW)[draft].is_purged

    gate.calls.clear()
    again = purge_expired_pieces(tenant_id=TENANT_A, gate=gate, now=NOW, execute=True)
    assert draft not in {piece.draft_id for piece in again.purged}
    assert all(call[1] != prefix for call in gate.calls)


def test_the_purge_spares_recent_held_and_republished_pieces() -> None:
    brand, user, conn = _provision(TENANT_A, "A")
    recent = _piece(TENANT_A, brand, generated_days_ago=60)
    held = _piece(TENANT_A, brand, generated_days_ago=200)
    _event(TENANT_A, brand, user, conn, held, status="publishing", days_from_now=-1)
    republished = _piece(TENANT_A, brand, generated_days_ago=200)
    _event(TENANT_A, brand, user, conn, republished, status="published", days_from_now=-30)
    gate = RecordingGate()
    purge_expired_pieces(tenant_id=TENANT_A, gate=gate, now=NOW, execute=True)
    touched = {prefix for _, prefix, _ in gate.calls}
    for draft in (recent, held, republished):
        assert piece_prefix(TENANT_A, draft) not in touched
        assert _purged_at(TENANT_A, draft) is None


def test_a_failing_piece_is_not_marked_and_does_not_stop_the_others() -> None:
    brand, _, _ = _provision(TENANT_A, "A")
    broken = _piece(TENANT_A, brand, generated_days_ago=300)
    fine = _piece(TENANT_A, brand, generated_days_ago=299)
    gate = RecordingGate(fail=piece_prefix(TENANT_A, broken))
    report = purge_expired_pieces(tenant_id=TENANT_A, gate=gate, now=NOW, execute=True)
    assert (broken, "RuntimeError") in report.errors
    assert _purged_at(TENANT_A, broken) is None and _log(TENANT_A, broken) == []
    assert _purged_at(TENANT_A, fine) == NOW


def test_the_purge_never_reaches_another_tenants_piece() -> None:
    brand_b, _, _ = _provision(TENANT_B, "B")
    _provision(TENANT_A, "A")
    foreign = _piece(TENANT_B, brand_b, generated_days_ago=300)
    gate = RecordingGate()
    purge_expired_pieces(tenant_id=TENANT_A, gate=gate, now=NOW, execute=True)
    assert all(tenant == TENANT_A for tenant, _, _ in gate.calls)
    assert piece_prefix(TENANT_B, foreign) not in {prefix for _, prefix, _ in gate.calls}
    assert _purged_at(TENANT_B, foreign) is None


def test_discovery_lists_only_tenants_with_expired_pieces() -> None:
    brand_a, _, _ = _provision(TENANT_A, "A")
    _piece(TENANT_A, brand_a, generated_days_ago=120)
    found = tenants_with_expired_pieces(NOW)
    assert TENANT_A in found
    # m-24973446: a tenant with objects R2 kept (pending) is found whatever the date
    assert set(tenants_with_expired_pieces(NOW - timedelta(days=10_000))) == set(
        tenants_with_pending_objects()
    )


def test_the_job_purges_exactly_its_scope() -> None:
    brand_a, _, _ = _provision(TENANT_A, "A")
    brand_b, _, _ = _provision(TENANT_B, "B")
    mine = _piece(TENANT_A, brand_a, generated_days_ago=150)
    theirs = _piece(TENANT_B, brand_b, generated_days_ago=150)
    gate = RecordingGate()
    reports = run_piece_purge([TENANT_A], execute=True, now=NOW, gate=gate)
    assert [report.tenant_id for report in reports] == [TENANT_A]
    assert _purged_at(TENANT_A, mine) == NOW
    assert _purged_at(TENANT_B, theirs) is None


def _approve(tenant_id: UUID, draft_id: UUID) -> None:
    """Give the piece a selected copy variant, so only the purge can block it."""
    with tenant_session(tenant_id) as session:
        variant = creative.CopyVariant(
            tenant_id=tenant_id,
            draft_id=draft_id,
            ordinal=0,
            copy={"hook": "¡Nuevo!", "caption": "Sabor", "cta": "Pide ya"},
            model_id="test",
        )
        session.add(variant)
        session.flush()
        session.get(creative.ContentDraft, draft_id).selected_variant_id = variant.id


def test_a_purged_piece_reads_as_purged_unpublishable_and_without_media() -> None:
    brand, _, _ = _provision(TENANT_A, "A")
    draft = _piece(TENANT_A, brand, generated_days_ago=95)
    _approve(TENANT_A, draft)
    reader = DraftPostReader(clock=lambda: NOW)

    before = reader.get(tenant_id=TENANT_A, post_id=draft)
    assert before is not None and before.is_publishable
    assert before.retention_state == "expired" and before.thumbnail_url

    purge_expired_pieces(tenant_id=TENANT_A, gate=RecordingGate(), now=NOW, execute=True)

    after = reader.get(tenant_id=TENANT_A, post_id=draft)
    assert after is not None
    assert after.retention_state == "purged"
    assert not after.is_publishable and after.thumbnail_url is None
    verdict = reader.get_publishable(tenant_id=TENANT_A, post_id=draft)
    assert isinstance(verdict, NotPublishable)
    assert verdict.reason is UnpublishableReason.MEDIA_PURGED


def test_a_warned_piece_carries_its_deadline_and_countdown() -> None:
    brand, _, _ = _provision(TENANT_A, "A")
    draft = _piece(TENANT_A, brand, generated_days_ago=80)
    summary = DraftPostReader(clock=lambda: NOW).get(tenant_id=TENANT_A, post_id=draft)
    assert summary is not None
    assert summary.retention_state == "warning" and summary.purge_days_left == 10
    assert summary.purge_deadline == (NOW + timedelta(days=10)).isoformat()


def test_the_pieces_picker_no_longer_offers_a_purged_piece() -> None:
    brand, _, _ = _provision(TENANT_A, "A")
    draft = _piece(TENANT_A, brand, generated_days_ago=95)
    key = f"{piece_prefix(TENANT_A, draft)}r2/a.jpg"
    files = DbPieceFiles()
    assert files.file(tenant_id=TENANT_A, brand_id=brand, object_key=key) is not None
    purge_expired_pieces(tenant_id=TENANT_A, gate=RecordingGate(), now=NOW, execute=True)
    assert files.file(tenant_id=TENANT_A, brand_id=brand, object_key=key) is None
    listed = files.files(tenant_id=TENANT_A, brand_id=brand, limit=500)
    assert key not in {piece.object_key for piece in listed}


# -- the log's grants and isolation (0076) -------------------------------------------------


def test_the_purge_log_is_append_only_for_the_app_role() -> None:
    for statement in (
        "UPDATE content_draft_purges SET object_count = 0 WHERE false",
        "DELETE FROM content_draft_purges WHERE false",
    ):
        with pytest.raises(DBAPIError) as exc:
            with tenant_session(TENANT_A) as session:
                session.execute(text(statement))
        assert "permission denied" in str(exc.value).lower()


def test_the_purge_log_is_isolated_by_tenant_and_by_the_nullif() -> None:
    brand, _, _ = _provision(TENANT_A, "A")
    _provision(TENANT_B, "B")
    draft = _piece(TENANT_A, brand, generated_days_ago=95)
    purge_expired_pieces(
        tenant_id=TENANT_A,
        gate=RecordingGate({piece_prefix(TENANT_A, draft): [1]}),
        now=NOW,
        execute=False,
    )
    with tenant_session(TENANT_B) as session:
        assert session.scalars(select(creative.ContentDraftPurge)).all() == []
    with tenant_session(TENANT_A) as session:
        session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        assert session.scalar(text("SELECT count(*) FROM content_draft_purges")) == 0
    with pytest.raises(DBAPIError):
        with tenant_session(TENANT_B) as session:
            session.add(
                creative.ContentDraftPurge(
                    tenant_id=TENANT_A,
                    draft_id=draft,
                    prefix="x/",
                    object_count=0,
                    byte_count=0,
                    dry_run=True,
                    expired_at=NOW,
                )
            )


def test_warning_once_per_deadline_grouped_and_isolated_with_retry() -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    brand, user, connection = _provision(tenant_a, "warning-A")
    other_brand, _, _ = _provision(tenant_b, "warning-B")
    foreign_piece = _piece(tenant_b, other_brand, generated_days_ago=80)
    auth_id = uuid4()
    with tenant_session(tenant_a) as session:
        session.execute(update(User).where(User.id == user).values(auth_user_id=auth_id))
        session.add(TenantMember(tenant_id=tenant_a, user_id=user, role="owner"))
    first = _piece(tenant_a, brand, generated_days_ago=80)
    second = _piece(tenant_a, brand, generated_days_ago=75)
    held = _piece(tenant_a, brand, generated_days_ago=80)
    _piece(tenant_a, brand, generated_days_ago=50)
    _piece(tenant_a, brand, generated_days_ago=90)
    with tenant_session(tenant_a) as session:
        session.add(
            CalendarEvent(
                tenant_id=tenant_a,
                brand_id=brand,
                scheduled_tz="UTC",
                post_id=held,
                connection_id=connection,
                scheduled_at=NOW - timedelta(days=1),
                status="scheduled",
                created_by_user_id=user,
            )
        )
    mailer = FakeMailer()

    def verify(uid, email):
        return email if uid == auth_id else None

    assert (
        send_tenant_warnings(tenant_a, NOW, mailer=mailer, verify=verify, draft_ids=[foreign_piece])
        == 0
    )
    assert mailer.sent == []
    assert send_tenant_warnings(tenant_a, NOW, mailer=mailer, verify=verify) == 1
    assert "Los archivos de estas 2 piezas" in mailer.sent[0].text
    assert (
        send_tenant_warnings(tenant_a, NOW + timedelta(days=1), mailer=mailer, verify=verify) == 0
    )
    with tenant_session(tenant_a) as session:
        rows = session.scalars(
            select(ContentDraftPurgeWarning).where(
                ContentDraftPurgeWarning.draft_id.in_([first, second])
            )
        ).all()
        assert len(rows) == 2
        warning_id = rows[0].id
    with tenant_session(tenant_b) as session:
        assert session.get(ContentDraftPurgeWarning, warning_id) is None
    with pytest.raises(DBAPIError), tenant_session(tenant_b) as session:
        session.add(
            ContentDraftPurgeWarning(
                tenant_id=tenant_a,
                draft_id=first,
                recipient="forbidden@example.test",
                stage="window_15d",
                deadline=NOW,
                notified_at=NOW,
            )
        )
        session.flush()
    # A second independent warning is sent only during the last 24 hours.
    last_day = NOW + timedelta(days=9, hours=12)
    assert send_tenant_warnings(tenant_a, last_day, mailer=mailer, verify=verify) == 1
    assert "24 horas" in mailer.sent[-1].text
    assert send_tenant_warnings(tenant_a, last_day, mailer=mailer, verify=verify) == 0
    with tenant_session(tenant_a) as session:
        stages = session.scalars(
            select(ContentDraftPurgeWarning.stage).where(ContentDraftPurgeWarning.draft_id == first)
        ).all()
        assert set(stages) == {"window_15d", "last_day"}
    # New generation extends the deadline; first daily pass sees it active, then warns again.
    with tenant_session(tenant_a) as session:
        session.execute(
            update(ImageAsset).where(ImageAsset.draft_id == first).values(created_at=NOW)
        )

    class FailingMailer:
        def send(self, mail):
            raise MailError("offline failure")

    later = NOW + timedelta(days=75)
    assert send_tenant_warnings(tenant_a, later, mailer=FailingMailer(), verify=verify) == 0
    assert send_tenant_warnings(tenant_a, later, mailer=mailer, verify=verify) == 1
    assert send_tenant_warnings(tenant_a, later, mailer=mailer, verify=verify) == 0


class _FailingWarningMailer:
    def send(self, mail: OutgoingMail) -> str | None:
        raise MailError("offline transport failure")


def _warning_account() -> tuple[UUID, UUID, UUID, UUID, UUID]:
    tenant = uuid4()
    brand, user, connection = _provision(tenant, "frozen-warning")
    auth_id = uuid4()
    with tenant_session(tenant) as session:
        session.execute(update(User).where(User.id == user).values(auth_user_id=auth_id))
        session.add(TenantMember(tenant_id=tenant, user_id=user, role="owner"))
    return tenant, brand, user, connection, auth_id


def test_warning_retry_after_unknown_acceptance_keeps_frozen_http_body_and_key(monkeypatch) -> None:
    tenant, brand, _, _, auth_id = _warning_account()
    first = _piece(tenant, brand, generated_days_ago=80)
    with tenant_session(tenant) as session:
        session.execute(
            update(ContentDraft).where(ContentDraft.id == first).values(title="First piece")
        )
    requests = []
    accepted = {}

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    def post(url: str, **kwargs):
        key = kwargs["headers"]["Idempotency-Key"]
        requests.append(deepcopy(kwargs))
        # Another transaction can see the batch before the first HTTP request.
        with tenant_session(tenant) as session:
            staged = session.scalar(
                select(ContentDraftWarningBatch).where(
                    ContentDraftWarningBatch.idempotency_key == key
                )
            )
            assert staged is not None and staged.sent_at is None
            expected_first = NOW if len(requests) <= 2 else NOW + timedelta(days=1)
            assert staged.first_attempt_at == expected_first
            assert staged.payload["mail"]["html"] == kwargs["json"]["html"]
        if len(requests) == 1:
            accepted[key] = kwargs["json"]
            raise httpx.ReadTimeout(
                "provider accepted; response lost", request=httpx.Request("POST", url)
            )
        if key in accepted:
            assert kwargs["json"] == accepted[key]
        else:
            accepted[key] = kwargs["json"]
        return httpx.Response(200, json={"id": "provider-" + key})

    monkeypatch.setattr("qualify_api.mail.httpx.post", post)
    monkeypatch.setenv("QUALIFY_PUBLIC_URL", "https://original.example.test")
    assert (
        send_tenant_warnings(
            tenant, NOW, mailer=ResendMailer("fake", "from@example.test"), verify=verify
        )
        == 0
    )
    second = _piece(tenant, brand, generated_days_ago=75)
    with tenant_session(tenant) as session:
        session.execute(
            update(ContentDraft).where(ContentDraft.id == second).values(title="New piece B")
        )
        session.execute(
            update(ContentDraft).where(ContentDraft.id == first).values(title="Changed title A")
        )
    monkeypatch.setenv("QUALIFY_PUBLIC_URL", "https://changed.example.test")
    # Recreate the client, like a worker restart; only the database retains the retry.
    assert (
        send_tenant_warnings(
            tenant, NOW, mailer=ResendMailer("fake", "from@example.test"), verify=verify
        )
        == 1
    )
    assert requests[0] == requests[1]
    assert "First piece" in requests[1]["json"]["text"]
    assert "New piece B" not in requests[1]["json"]["text"]
    assert len(accepted) == 1
    with tenant_session(tenant) as session:
        ledger = session.scalars(select(ContentDraftPurgeWarning.draft_id)).all()
        assert ledger == [first]
        batch = session.scalar(select(ContentDraftWarningBatch))
        assert batch.sent_at is not None
    assert (
        send_tenant_warnings(
            tenant,
            NOW + timedelta(days=1),
            mailer=ResendMailer("fake", "from@example.test"),
            verify=verify,
        )
        == 1
    )
    assert requests[2]["headers"]["Idempotency-Key"] != requests[1]["headers"]["Idempotency-Key"]
    assert "New piece B" in requests[2]["json"]["text"]
    assert "Changed title A" not in requests[2]["json"]["text"]
    with tenant_session(tenant) as session:
        ledger = session.scalars(select(ContentDraftPurgeWarning.draft_id)).all()
        assert sorted(ledger) == sorted([first, second])


@pytest.mark.parametrize("piece_count", [1, 8])
def test_warning_thumbnail_and_ledger_queries_are_batched_after_dedup(
    monkeypatch, piece_count: int
) -> None:
    from qualify_shared.db.session import _get_engine

    from qualify_api.creative import retention_mail as module

    tenant, brand, _, _, auth_id = _warning_account()
    ids = {_piece(tenant, brand, generated_days_ago=80) for _ in range(piece_count)}
    seen = []
    thumbnail_ids = []
    actual = module._thumbnail_urls

    def thumbnails(session, draft_ids):
        thumbnail_ids.append(set(draft_ids))
        return actual(session, draft_ids)

    monkeypatch.setattr(module, "_thumbnail_urls", thumbnails)

    def capture(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    def count_thumbnail() -> int:
        return sum(
            sql.lstrip().upper().startswith("SELECT") and "image_assets.media_url" in sql
            for sql in seen
        )

    def count_ledger() -> int:
        return sum(
            sql.lstrip().upper().startswith("SELECT") and "FROM content_draft_purge_warnings" in sql
            for sql in seen
        )

    engine = _get_engine()
    event.listen(engine, "before_cursor_execute", capture)
    try:
        assert send_tenant_warnings(tenant, NOW, mailer=FakeMailer(), verify=verify) == 1
        assert count_thumbnail() == 1 and count_ledger() == 1
        assert thumbnail_ids == [ids]
        seen.clear()
        thumbnail_ids.clear()
        assert send_tenant_warnings(tenant, NOW, mailer=FakeMailer(), verify=verify) == 0
        assert count_thumbnail() == 0 and count_ledger() == 1
        assert thumbnail_ids == []
        new = _piece(tenant, brand, generated_days_ago=80)
        seen.clear()
        assert send_tenant_warnings(tenant, NOW, mailer=FakeMailer(), verify=verify) == 1
        assert count_thumbnail() == 1 and count_ledger() == 1
        assert thumbnail_ids == [{new}]
    finally:
        event.remove(engine, "before_cursor_execute", capture)


@pytest.mark.parametrize("change", ["scheduled", "publishing", "renewed", "expired", "unconfirmed"])
def test_warning_frozen_batch_revalidates_membership_deadline_and_protection(change: str) -> None:
    tenant, brand, user, connection, auth_id = _warning_account()
    piece = _piece(tenant, brand, generated_days_ago=80)

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    assert send_tenant_warnings(tenant, NOW, mailer=_FailingWarningMailer(), verify=verify) == 0
    moment = NOW
    if change in ("scheduled", "publishing"):
        _event(tenant, brand, user, connection, piece, status=change, days_from_now=1)
    if change == "renewed":
        with tenant_session(tenant) as session:
            session.execute(
                update(ImageAsset).where(ImageAsset.draft_id == piece).values(created_at=NOW)
            )
    if change == "expired":
        moment += timedelta(days=10)
    if change == "unconfirmed":

        def verify(uid: UUID, email: str) -> str | None:
            return None

    recording = FakeMailer()
    assert send_tenant_warnings(tenant, moment, mailer=recording, verify=verify) == 0
    assert recording.sent == []
    with tenant_session(tenant) as session:
        old = session.scalar(select(ContentDraftWarningBatch))
        assert old.needs_review_at is not None and old.sent_at is None
        assert old.cancelled_at is None
        assert session.scalars(select(ContentDraftPurgeWarning)).all() == []
    if change == "renewed":
        assert (
            send_tenant_warnings(tenant, NOW + timedelta(days=75), mailer=recording, verify=verify)
            == 1
        )
        with tenant_session(tenant) as session:
            rows = session.scalars(select(ContentDraftWarningBatch)).all()
            assert len(rows) == 2 and len({row.idempotency_key for row in rows}) == 2


def test_warning_identity_provider_outage_does_not_cancel_the_frozen_retry() -> None:
    tenant, brand, _, _, auth_id = _warning_account()
    _piece(tenant, brand, generated_days_ago=80)

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    assert send_tenant_warnings(tenant, NOW, mailer=_FailingWarningMailer(), verify=verify) == 0

    def unavailable(uid: UUID, email: str) -> str | None:
        raise RuntimeError("identity provider unavailable")

    assert send_tenant_warnings(tenant, NOW, mailer=FakeMailer(), verify=unavailable) == 0
    with tenant_session(tenant) as session:
        row = session.scalar(select(ContentDraftWarningBatch))
        assert row.sent_at is None and row.cancelled_at is None
    assert send_tenant_warnings(tenant, NOW, mailer=FakeMailer(), verify=verify) == 1


def test_warning_outbox_is_tenant_isolated_and_payload_is_not_editable() -> None:
    tenant, brand, _, _, auth_id = _warning_account()
    other = uuid4()
    _provision(other, "other-outbox")
    _piece(tenant, brand, generated_days_ago=80)

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    assert send_tenant_warnings(tenant, NOW, mailer=_FailingWarningMailer(), verify=verify) == 0
    with tenant_session(tenant) as session:
        row = session.scalar(select(ContentDraftWarningBatch))
        batch_id = row.id
    with tenant_session(other) as session:
        assert session.get(ContentDraftWarningBatch, batch_id) is None
    with pytest.raises(DBAPIError), tenant_session(other) as session:
        session.add(
            ContentDraftWarningBatch(
                tenant_id=tenant,
                brand_id=brand,
                recipient="test@example.test",
                stage="window_15d",
                idempotency_key=str(uuid4()),
                payload={"mail": {}, "pieces": []},
            )
        )
        session.flush()
    with pytest.raises(DBAPIError), tenant_session(tenant) as session:
        session.execute(
            update(ContentDraftWarningBatch)
            .where(ContentDraftWarningBatch.id == batch_id)
            .values(payload={})
        )


@pytest.mark.parametrize("hours", [22.99, 23.0, 24.0])
def test_warning_unknown_acceptance_retry_stops_before_provider_window(hours: float) -> None:
    tenant, brand, _, _, auth_id = _warning_account()
    first = _piece(tenant, brand, generated_days_ago=80)

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    assert send_tenant_warnings(tenant, NOW, mailer=_FailingWarningMailer(), verify=verify) == 0
    with tenant_session(tenant) as session:
        old = session.scalar(select(ContentDraftWarningBatch))
        batch_id, payload, key = old.id, deepcopy(old.payload), old.idempotency_key
        assert old.first_attempt_at == NOW
    recording = FakeMailer()
    count = retry_tenant_warnings(
        tenant, NOW + timedelta(hours=hours), mailer=recording, verify=verify
    )
    if hours < 23:
        assert count == 1 and recording.sent[0].idempotency_key == key
        assert warning_review_ids(tenant) == []
        return
    assert count == 0 and recording.sent == []
    assert warning_review_ids(tenant) == [batch_id]
    second = _piece(tenant, brand, generated_days_ago=75)
    # Stopped A stays reserved while the next daily pass can send new B.
    assert (
        send_tenant_warnings(tenant, NOW + timedelta(hours=hours), mailer=recording, verify=verify)
        == 1
    )
    assert str(second) in recording.sent[0].text and str(first) not in recording.sent[0].text
    assert (
        send_tenant_warnings(tenant, NOW + timedelta(days=2), mailer=recording, verify=verify) == 0
    )
    with tenant_session(tenant) as session:
        old = session.get(ContentDraftWarningBatch, batch_id)
        assert old.payload == payload and old.idempotency_key == key and old.sent_at is None
        assert old.needs_review_at is not None
        assert session.scalars(select(ContentDraftPurgeWarning.draft_id)).all() == [second]
    # The final-day reminder is an independent stage, not reserved by the earlier one.
    assert (
        send_tenant_warnings(
            tenant, NOW + timedelta(days=9, hours=12), mailer=recording, verify=verify
        )
        == 1
    )
    assert str(first) in recording.sent[-1].text and "24 horas" in recording.sent[-1].text


def test_warning_definitive_rejection_can_retry_next_day_without_unknown_cutoff() -> None:
    tenant, brand, _, _, auth_id = _warning_account()
    _piece(tenant, brand, generated_days_ago=80)

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    class Rejected:
        def send(self, mail: OutgoingMail) -> str | None:
            raise MailRejected("provider explicitly rejected this request")

    assert send_tenant_warnings(tenant, NOW, mailer=Rejected(), verify=verify) == 0
    with tenant_session(tenant) as session:
        batch = session.scalar(select(ContentDraftWarningBatch))
        key = batch.idempotency_key
        assert batch.first_attempt_at is None
    recording = FakeMailer()
    assert (
        retry_tenant_warnings(tenant, NOW + timedelta(days=1), mailer=recording, verify=verify) == 1
    )
    assert recording.sent[0].idempotency_key == key
    assert warning_review_ids(tenant) == []


def test_warning_minute_retry_does_not_discover_new_pieces() -> None:
    tenant, brand, _, _, auth_id = _warning_account()
    _piece(tenant, brand, generated_days_ago=80)

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    assert send_tenant_warnings(tenant, NOW, mailer=_FailingWarningMailer(), verify=verify) == 0
    new = _piece(tenant, brand, generated_days_ago=75)
    recording = FakeMailer()
    assert (
        retry_tenant_warnings(tenant, NOW + timedelta(minutes=1), mailer=recording, verify=verify)
        == 1
    )
    assert str(new) not in recording.sent[0].text
    assert (
        retry_tenant_warnings(tenant, NOW + timedelta(minutes=2), mailer=recording, verify=verify)
        == 0
    )
    assert (
        send_tenant_warnings(tenant, NOW + timedelta(days=1), mailer=recording, verify=verify) == 1
    )
    assert str(new) in recording.sent[-1].text


def test_warning_uncertain_batch_protection_reserves_all_original_piece_identities() -> None:
    tenant, brand, user, connection, auth_id = _warning_account()
    first = _piece(tenant, brand, generated_days_ago=80)
    second = _piece(tenant, brand, generated_days_ago=80)

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    assert send_tenant_warnings(tenant, NOW, mailer=_FailingWarningMailer(), verify=verify) == 0
    _event(tenant, brand, user, connection, first, status="scheduled", days_from_now=1)
    new = _piece(tenant, brand, generated_days_ago=80)
    recording = FakeMailer()
    assert send_tenant_warnings(tenant, NOW, mailer=recording, verify=verify) == 1
    assert str(new) in recording.sent[0].text
    assert str(first) not in recording.sent[0].text and str(second) not in recording.sent[0].text
    assert len(warning_review_ids(tenant)) == 1
    assert send_tenant_warnings(tenant, NOW, mailer=recording, verify=verify) == 0


def test_warning_safe_cancel_does_not_miss_a_new_piece_entering_its_final_day() -> None:
    tenant, brand, _, _, auth_id = _warning_account()
    first = _piece(tenant, brand, generated_days_ago=89.5)

    def verify(uid: UUID, email: str) -> str | None:
        return email if uid == auth_id else None

    class Rejected:
        def send(self, mail: OutgoingMail) -> str | None:
            raise MailRejected("definitive rejection before acceptance")

    assert send_tenant_warnings(tenant, NOW, mailer=Rejected(), verify=verify) == 0
    with tenant_session(tenant) as session:
        original = session.scalar(select(ContentDraftWarningBatch))
        batch_id = original.id
        assert original.first_attempt_at is None
    second = _piece(tenant, brand, generated_days_ago=88.5)
    recording = FakeMailer()
    assert (
        send_tenant_warnings(tenant, NOW + timedelta(days=1), mailer=recording, verify=verify) == 1
    )
    assert str(second) in recording.sent[0].text and str(first) not in recording.sent[0].text
    with tenant_session(tenant) as session:
        original = session.get(ContentDraftWarningBatch, batch_id)
        assert original.cancelled_at is not None and original.needs_review_at is None
        assert session.scalars(select(ContentDraftPurgeWarning.draft_id)).all() == [second]


# -- m-24973446: logical purge while the bucket refuses deletes under `t/` (0139) ----------


class LockedStore:
    """The raw store under a REAL `ObjectGate`: lists like R2, and — while `locked` —
    refuses every delete the way the production bucket does (lock rule on `t/`)."""

    def __init__(self, sizes: dict[str, int], *, refusal: Exception | None = None) -> None:
        self.objects = dict(sizes)
        self.locked = True
        self.refusal = refusal or ClientError(
            {"Error": {"Code": "ObjectLockedByBucketPolicy", "Message": "locked"}},
            "DeleteObjects",
        )
        self.delete_calls = 0

    def list_prefix(self, prefix: str):  # noqa: ANN201
        for key, size in sorted(self.objects.items()):
            if key.startswith(prefix):
                yield StoredObject(key=key, size=size)

    def delete_keys(self, keys) -> None:  # noqa: ANN001
        self.delete_calls += 1
        if self.locked:
            raise self.refusal
        for key in keys:
            self.objects.pop(key, None)


def _locked_piece(tenant_id: UUID, brand_id: UUID, store: LockedStore) -> UUID:
    draft = _piece(tenant_id, brand_id, generated_days_ago=100)
    prefix = piece_prefix(tenant_id, draft)
    store.objects.update({f"{prefix}r2/a.jpg": 10, f"{prefix}r1/old.jpg": 5})
    return draft


def _marks(tenant_id: UUID, draft_id: UUID) -> tuple[datetime | None, datetime | None]:
    with tenant_session(tenant_id) as session:
        row = session.get(creative.ContentDraft, draft_id)
        return row.media_purged_at, row.media_objects_pending_at


def test_a_refused_delete_purges_the_piece_for_the_app_and_keeps_track_of_its_objects() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "locked")
    store = LockedStore({})
    draft = _locked_piece(tenant, brand, store)
    _approve(tenant, draft)

    report = purge_expired_pieces(tenant_id=tenant, gate=ObjectGate(store), now=NOW, execute=True)

    assert report.errors == [] and report.logical_only == 1
    assert [(p.draft_id, p.objects, p.bytes, p.logical_only) for p in report.purged] == [
        (draft, 2, 15, True)
    ]
    assert _marks(tenant, draft) == (NOW, NOW)
    log = _log(tenant, draft)
    assert [(r.object_count, r.byte_count, r.dry_run, r.logical_only) for r in log] == [
        (2, 15, False, True)
    ]
    assert len(store.objects) == 2  # R2 kept them

    # Every reader hides it: «Contenido eliminado», not publishable, not offered as input,
    # not in WhatsApp «Tus piezas», and every byte door refuses its keys.
    reader = DraftPostReader(clock=lambda: NOW)
    summary = reader.get(tenant_id=tenant, post_id=draft)
    assert summary is not None and summary.retention_state == "purged"
    assert summary.thumbnail_url is None and not summary.is_publishable
    verdict = reader.get_publishable(tenant_id=tenant, post_id=draft)
    assert isinstance(verdict, NotPublishable)
    assert verdict.reason is UnpublishableReason.MEDIA_PURGED
    key = f"{piece_prefix(tenant, draft)}r2/a.jpg"
    assert DbPieceFiles().file(tenant_id=tenant, brand_id=brand, object_key=key) is None
    assert draft not in {row.id for row in PostgresAttachmentReads().pieces(tenant, brand)}
    assert PostgresAttachmentReads().piece(tenant, draft) is None
    purged_media.clear_cache()
    assert purged_media.is_purged_object(tenant, key)
    assert purged_media.is_purged_object(tenant, f"{piece_prefix(tenant, draft)}r1/old.jpg")
    purged_media.clear_cache()


def test_a_purge_whose_delete_succeeds_behaves_exactly_as_before() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "unlocked")
    store = LockedStore({})
    store.locked = False
    draft = _locked_piece(tenant, brand, store)
    report = purge_expired_pieces(tenant_id=tenant, gate=ObjectGate(store), now=NOW, execute=True)
    assert report.logical_only == 0 and store.objects == {}
    assert _marks(tenant, draft) == (NOW, None)
    assert [(r.dry_run, r.logical_only) for r in _log(tenant, draft)] == [(False, False)]


@pytest.mark.parametrize(
    "outage",
    [
        RuntimeError("R2 down"),
        ClientError({"Error": {"Code": "SlowDown", "Message": "x"}}, "DeleteObjects"),
        DeleteRefused(1, ("InternalError",)),
    ],
)
def test_an_outage_is_not_a_refusal_and_marks_nothing(outage: Exception) -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "outage")
    store = LockedStore({}, refusal=outage)
    draft = _locked_piece(tenant, brand, store)
    report = purge_expired_pieces(tenant_id=tenant, gate=ObjectGate(store), now=NOW, execute=True)
    assert [d for d, _ in report.errors] == [draft] and report.purged == []
    assert _marks(tenant, draft) == (None, None) and _log(tenant, draft) == []


def test_the_per_key_refusal_of_the_store_is_a_logical_purge_too() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "perkey")
    store = LockedStore({}, refusal=DeleteRefused(2, ("AccessDenied",)))
    draft = _locked_piece(tenant, brand, store)
    purge_expired_pieces(tenant_id=tenant, gate=ObjectGate(store), now=NOW, execute=True)
    assert _marks(tenant, draft) == (NOW, NOW)


def test_a_dry_run_never_tries_to_delete_and_marks_nothing() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "dry")
    store = LockedStore({})
    draft = _locked_piece(tenant, brand, store)
    report = purge_expired_pieces(tenant_id=tenant, gate=ObjectGate(store), now=NOW, execute=False)
    assert store.delete_calls == 0 and report.pending is None
    assert _marks(tenant, draft) == (None, None)


def test_the_pending_pass_deletes_once_deletes_work_and_never_unpurges() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "pending")
    store = LockedStore({})
    draft = _locked_piece(tenant, brand, store)
    gate = ObjectGate(store)
    purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    later = NOW + timedelta(days=3)

    dry = purge_pending_objects(tenant_id=tenant, gate=gate, now=later, execute=False)
    assert [(p.draft_id, p.objects) for p in dry.deleted] == [(draft, 2)]
    assert _marks(tenant, draft) == (NOW, NOW) and len(_log(tenant, draft)) == 1

    still = purge_pending_objects(tenant_id=tenant, gate=gate, now=later, execute=True)
    assert (still.refused, still.deleted) == (1, [])
    assert _marks(tenant, draft) == (NOW, NOW)

    store.locked = False
    done = purge_pending_objects(tenant_id=tenant, gate=gate, now=later, execute=True)
    assert [(p.draft_id, p.objects, p.bytes) for p in done.deleted] == [(draft, 2, 15)]
    assert store.objects == {}
    assert _marks(tenant, draft) == (NOW, None)  # still purged; nothing left to delete
    log = _log(tenant, draft)
    assert [(r.logical_only, r.dry_run, r.object_count) for r in log] == [
        (True, False, 2),
        (False, False, 2),
    ]
    again = purge_pending_objects(tenant_id=tenant, gate=gate, now=later, execute=True)
    assert again.candidates == 0


def test_the_daily_run_probes_the_pending_pieces_and_stops_at_the_first_refusal() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "probe")
    store = LockedStore({})
    first, second = (_locked_piece(tenant, brand, store) for _ in range(2))
    gate = ObjectGate(store)
    purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    calls = store.delete_calls

    daily = run_piece_purge([tenant], execute=True, now=NOW + timedelta(days=1), gate=gate)
    assert daily[0].pending is not None
    assert (daily[0].pending.candidates, daily[0].pending.refused) == (2, 1)
    assert store.delete_calls == calls + 1  # one refused call, not one per piece

    store.locked = False
    run_piece_purge([tenant], execute=True, now=NOW + timedelta(days=2), gate=gate)
    assert _marks(tenant, first)[1] is None and _marks(tenant, second)[1] is None
    assert store.objects == {}


class ThumbnailLockedStore(LockedStore):
    """Old enough originals delete; the newer thumbnails are still locked."""

    def __init__(self, *, refusal: Exception | None = None) -> None:
        super().__init__({}, refusal=refusal)
        self.requests: list[list[str]] = []

    def delete_keys(self, keys) -> None:  # noqa: ANN001
        self.delete_calls += 1
        self.requests.append(list(keys))
        if self.locked and any(key.endswith("-thumb640.webp") for key in keys):
            raise self.refusal
        for key in keys:
            self.objects.pop(key, None)


def _thumbnailed_piece(tenant_id: UUID, brand_id: UUID, store: LockedStore) -> UUID:
    draft = _locked_piece(tenant_id, brand_id, store)
    store.objects[f"{piece_prefix(tenant_id, draft)}r2/a-jpg-thumb640.webp"] = 1
    return draft


def test_a_refused_thumbnail_keeps_no_original_and_does_not_stop_the_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative import retention

    tenant = uuid4()
    brand, _, _ = _provision(tenant, "thumbs")
    store = ThumbnailLockedStore()
    drafts = [_thumbnailed_piece(tenant, brand, store) for _ in range(3)]
    gate = ObjectGate(store)
    report = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert report.logical_only == 3
    assert all(key.endswith("-thumb640.webp") for key in store.objects)  # originals gone
    originals, thumbnail = store.requests[:2]
    assert len(originals) == 2 and len(thumbnail) == 1

    later = NOW + timedelta(days=1)
    calls = store.delete_calls
    pending = purge_pending_objects(
        tenant_id=tenant, gate=gate, now=later, execute=True, probe=True
    )
    assert (pending.candidates, pending.refused) == (3, 3)
    assert store.delete_calls == calls + 3
    assert all(_marks(tenant, draft) == (NOW, later) for draft in drafts)  # still pending

    monkeypatch.setattr(retention, "THUMBNAIL_REFUSAL_CAP", 2)
    capped = purge_pending_objects(
        tenant_id=tenant, gate=gate, now=later + timedelta(days=1), execute=True, probe=True
    )
    assert capped.refused == 2

    store.locked = False
    done = purge_pending_objects(tenant_id=tenant, gate=gate, now=later, execute=True)
    assert len(done.deleted) == 3 and store.objects == {}


def test_a_refused_original_still_stops_the_probe_after_a_thumbnail_one() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "mixed")
    thumbs = ThumbnailLockedStore()
    first = _thumbnailed_piece(tenant, brand, thumbs)
    gate = ObjectGate(thumbs)
    purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)

    locked = LockedStore(dict(thumbs.objects))
    others = [_locked_piece(tenant, brand, locked) for _ in range(2)]
    purge_expired_pieces(tenant_id=tenant, gate=ObjectGate(locked), now=NOW, execute=True)
    with tenant_session(tenant) as session:  # the thumbnail-only piece goes first
        session.execute(
            update(creative.ContentDraft)
            .where(creative.ContentDraft.id == first)
            .values(media_objects_pending_at=NOW - timedelta(days=1))
        )
    calls = locked.delete_calls
    report = purge_pending_objects(
        tenant_id=tenant, gate=ObjectGate(locked), now=NOW, execute=True, probe=True
    )
    # its only request (the thumbnail) is refused and it goes on; the next one stops it
    assert (report.candidates, report.refused) == (3, 2)
    assert locked.delete_calls == calls + 2 and others


def test_pending_discovery_and_the_pass_are_tenant_isolated() -> None:
    mine, theirs = uuid4(), uuid4()
    brand_a, _, _ = _provision(mine, "pa")
    brand_b, _, _ = _provision(theirs, "pb")
    store = LockedStore({})
    draft_a = _locked_piece(mine, brand_a, store)
    draft_b = _locked_piece(theirs, brand_b, store)
    gate = ObjectGate(store)
    for tenant in (mine, theirs):
        purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    found = tenants_with_pending_objects()
    assert {mine, theirs} <= set(found)
    assert mine in tenants_with_expired_pieces(NOW - timedelta(days=10_000))  # pending counts

    store.locked = False
    purge_pending_objects(tenant_id=mine, gate=gate, now=NOW, execute=True)
    assert _marks(mine, draft_a)[1] is None
    assert _marks(theirs, draft_b) == (NOW, NOW)  # never reached from the other tenant
    assert any(key.startswith(piece_prefix(theirs, draft_b)) for key in store.objects)
    with tenant_session(theirs) as session:
        assert session.get(creative.ContentDraft, draft_a) is None  # RLS
    purged_media.clear_cache()
    key_a = f"{piece_prefix(mine, draft_a)}r2/a.jpg"
    assert not purged_media.is_purged_object(theirs, key_a)  # not a key of that tenant
    purged_media.clear_cache()


def test_pending_without_purged_is_refused_by_the_schema() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "check")
    draft = _piece(tenant, brand, generated_days_ago=1)
    with pytest.raises(DBAPIError), tenant_session(tenant) as session:
        session.execute(
            update(creative.ContentDraft)
            .where(creative.ContentDraft.id == draft)
            .values(media_objects_pending_at=NOW)
        )


class SilentlyKeepingStore(LockedStore):
    """Answers every delete without error — and keeps the objects (R2's answer to its
    lock rule was never measured; it might be this)."""

    def delete_keys(self, keys) -> None:  # noqa: ANN001
        self.delete_calls += 1
        if not self.locked:
            for key in keys:
                self.objects.pop(key, None)


def test_a_delete_that_returns_but_keeps_the_objects_is_a_logical_purge() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "silent")
    store = SilentlyKeepingStore({})
    draft = _locked_piece(tenant, brand, store)
    gate = ObjectGate(store)
    report = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert report.errors == [] and report.logical_only == 1
    assert _marks(tenant, draft) == (NOW, NOW)
    assert [(r.object_count, r.logical_only) for r in _log(tenant, draft)] == [(2, True)]

    # the pending pass does not believe it either, until the objects are really gone
    kept = purge_pending_objects(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert (kept.refused, kept.deleted) == (1, []) and _marks(tenant, draft) == (NOW, NOW)
    store.locked = False
    done = purge_pending_objects(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert [p.draft_id for p in done.deleted] == [draft] and _marks(tenant, draft) == (NOW, None)


def test_a_failing_pending_probe_never_costs_the_days_expiry_purge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative import retention

    def broken(**_kwargs: object) -> object:
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(retention, "purge_pending_objects", broken)
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "probe-down")
    store = LockedStore({})
    store.locked = False
    draft = _locked_piece(tenant, brand, store)
    report = purge_expired_pieces(tenant_id=tenant, gate=ObjectGate(store), now=NOW, execute=True)
    assert report.pending is None and report.errors == []
    assert _marks(tenant, draft) == (NOW, None) and store.objects == {}


# -- parts of a video by parts (m-24921069, ADR 44) -----------------------------------------


def _video_with_parts(
    tenant_id: UUID, brand_id: UUID, *, video_days_ago: float | None, parts_days_ago: float
) -> tuple[UUID, list[UUID]]:
    video = _piece(tenant_id, brand_id, generated_days_ago=video_days_ago)
    parts = [
        _piece(
            tenant_id, brand_id, generated_days_ago=parts_days_ago, parent=video, part_index=index
        )
        for index in (1, 2)
    ]
    return video, parts


def test_a_100_day_old_part_of_a_scheduled_video_is_held_and_never_purged() -> None:
    tenant = uuid4()
    brand, user, conn = _provision(tenant, "parts-held")
    video, parts = _video_with_parts(tenant, brand, video_days_ago=100, parts_days_ago=100)
    # Scheduled long ago and still not out: past every deadline, but the publisher will
    # still read the files — the whole family is held.
    _event(tenant, brand, user, conn, video, status="scheduled", days_from_now=-95)
    with tenant_session(tenant) as session:
        verdicts = retention_of(session, tenant, [video, *parts], NOW)
    assert {verdicts[d].state for d in (video, *parts)} == {RetentionState.HELD}
    assert {verdicts[d].deadline for d in parts} == {verdicts[video].deadline}
    gate = RecordingGate()
    report = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert report.candidates == 0 and report.purged == []
    assert {prefix for _, prefix, _ in gate.calls}.isdisjoint(
        {piece_prefix(tenant, d) for d in (video, *parts)}
    )
    assert all(_purged_at(tenant, d) is None for d in (video, *parts))


def test_a_100_day_old_part_of_a_recently_used_video_keeps_the_videos_deadline() -> None:
    tenant = uuid4()
    brand, user, conn = _provision(tenant, "parts-used")
    video, parts = _video_with_parts(tenant, brand, video_days_ago=100, parts_days_ago=100)
    _event(tenant, brand, user, conn, video, status="published", days_from_now=-10)
    _whatsapp_send(tenant, conn, video, status="sent", days_ago=5)
    with tenant_session(tenant) as session:
        verdicts = retention_of(session, tenant, [video, *parts], NOW)
    for draft in (video, *parts):
        assert verdicts[draft].state is RetentionState.ACTIVE
        assert verdicts[draft].deadline == NOW - timedelta(days=5) + RETENTION
    gate = RecordingGate()
    purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert {prefix for _, prefix, _ in gate.calls}.isdisjoint(
        {piece_prefix(tenant, d) for d in (video, *parts)}
    )


def test_a_recently_regenerated_part_keeps_its_old_video_alive() -> None:
    """A video whose joined file is 100 days old but whose part was regenerated 10 days
    ago is one piece used 10 days ago — and a video with no file of its own yet is
    judged by its parts' files."""
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "parts-regen")
    video, parts = _video_with_parts(tenant, brand, video_days_ago=100, parts_days_ago=10)
    bare, bare_parts = _video_with_parts(tenant, brand, video_days_ago=None, parts_days_ago=80)
    with tenant_session(tenant) as session:
        verdicts = retention_of(session, tenant, [video, *parts, bare, *bare_parts], NOW)
    assert verdicts[video].deadline == NOW - timedelta(days=10) + RETENTION
    assert verdicts[bare].state is RetentionState.WARNING
    assert {verdicts[d].state for d in bare_parts} == {RetentionState.WARNING}


def test_no_warning_is_ever_listed_for_a_part_only_for_its_video() -> None:
    from qualify_api.creative import retention_mail

    tenant = uuid4()
    brand, _, _ = _provision(tenant, "parts-warn")
    video, parts = _video_with_parts(tenant, brand, video_days_ago=80, parts_days_ago=80)
    with tenant_session(tenant) as session:
        groups, live = retention_mail._live_pieces(session, tenant, NOW, None)
        scoped, _ = retention_mail._live_pieces(session, tenant, NOW, {video, *parts})
    assert set(live) == {video}
    listed = [piece.draft_id for pieces in groups.values() for piece in pieces]
    assert listed == [video]
    assert [p.draft_id for pieces in scoped.values() for p in pieces] == [video]


def test_purging_the_video_purges_its_parts_once() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "parts-purge")
    video, parts = _video_with_parts(tenant, brand, video_days_ago=120, parts_days_ago=95)
    folders = {piece_prefix(tenant, d): [10] for d in (video, *parts)}
    gate = RecordingGate(dict(folders))
    report = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert report.candidates == 1 and report.errors == []
    assert [p.draft_id for p in report.purged] == [*parts, video]  # parts first, video last
    assert {prefix for _, prefix, execute in gate.calls if execute} == set(folders)
    due = NOW - timedelta(days=95) + RETENTION
    for draft in (video, *parts):
        assert _marks(tenant, draft) == (NOW, None)
        log = _log(tenant, draft)
        assert [(r.prefix, r.dry_run, r.logical_only, r.expired_at) for r in log] == [
            (piece_prefix(tenant, draft), False, False, due)
        ]
    purged_media.clear_cache()
    assert purged_media.is_purged_object(tenant, f"{piece_prefix(tenant, parts[0])}r2/a.jpg")
    purged_media.clear_cache()

    gate.calls.clear()
    again = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert again.purged == [] and gate.calls == []
    assert all(len(_log(tenant, d)) == 1 for d in (video, *parts))


def test_a_failing_part_folder_leaves_the_whole_family_unmarked_for_the_next_run() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "parts-fail")
    video, parts = _video_with_parts(tenant, brand, video_days_ago=120, parts_days_ago=120)
    gate = RecordingGate(fail=piece_prefix(tenant, parts[1]))
    report = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert report.errors == [(video, "RuntimeError")] and report.purged == []
    assert all(_marks(tenant, d) == (None, None) for d in (video, *parts))
    gate.fail = ""
    retry = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert {p.draft_id for p in retry.purged} == {video, *parts}
    assert all(_marks(tenant, d) == (NOW, None) for d in (video, *parts))


def test_a_refused_delete_purges_the_video_and_its_parts_for_the_app_only() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "parts-locked")
    store = LockedStore({})
    video, parts = _video_with_parts(tenant, brand, video_days_ago=100, parts_days_ago=100)
    for draft in (video, *parts):
        store.objects[f"{piece_prefix(tenant, draft)}r2/a.jpg"] = 7
    report = purge_expired_pieces(tenant_id=tenant, gate=ObjectGate(store), now=NOW, execute=True)
    assert report.errors == [] and report.logical_only == 3
    assert all(_marks(tenant, d) == (NOW, NOW) for d in (video, *parts))
    assert len(store.objects) == 3  # the bucket kept them

    again = purge_expired_pieces(tenant_id=tenant, gate=ObjectGate(store), now=NOW, execute=True)
    assert again.purged == [] and all(len(_log(tenant, d)) == 1 for d in (video, *parts))

    store.locked = False
    done = purge_pending_objects(
        tenant_id=tenant, gate=ObjectGate(store), now=NOW, execute=True, probe=True
    )
    assert {p.draft_id for p in done.deleted} == {video, *parts} and store.objects == {}
    assert all(_marks(tenant, d) == (NOW, None) for d in (video, *parts))


def test_a_part_left_behind_under_a_purged_video_goes_at_the_next_run() -> None:
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "parts-late")
    video, parts = _video_with_parts(tenant, brand, video_days_ago=120, parts_days_ago=120)
    gate = RecordingGate()
    first = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert first.candidates == 1 and first.folders == 3
    # Made after its video went (fresh files): unmarked, its own key still served.
    late = _piece(tenant, brand, generated_days_ago=1, parent=video, part_index=3)
    late_key = f"{piece_prefix(tenant, late)}r2/a.jpg"
    purged_media.clear_cache()
    assert not purged_media.is_purged_object(tenant, late_key)
    assert tenant in tenants_with_expired_pieces(NOW)

    gate = RecordingGate({piece_prefix(tenant, late): [4, 4]})
    second = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert second.candidates == 1 and second.errors == []
    assert [(p.draft_id, p.objects) for p in second.purged] == [(late, 2)]
    assert {prefix for _, prefix, _ in gate.calls} == {piece_prefix(tenant, late)}
    assert _marks(tenant, late) == (NOW, None)
    assert all(len(_log(tenant, d)) == 1 for d in (video, *parts, late))
    purged_media.clear_cache()
    assert purged_media.is_purged_object(tenant, late_key)
    purged_media.clear_cache()

    gate.calls.clear()
    third = purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert third.candidates == 0 and gate.calls == []
    assert tenant not in tenants_with_expired_pieces(NOW)


def test_a_generation_landing_while_its_folder_is_deleted_is_left_pending() -> None:
    """A part's generation written between the delete of its folder and the mark: the
    part is purged with its objects pending, so `purge_pending_objects` deletes them."""
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "parts-landing")
    video, parts = _video_with_parts(tenant, brand, video_days_ago=120, parts_days_ago=120)
    landing = piece_prefix(tenant, parts[0])

    class LandingGate(RecordingGate):
        def delete_prefix(
            self, tenant_id: UUID, prefix: str, *, execute: bool = False, last: object = None
        ) -> object:
            found = super().delete_prefix(tenant_id, prefix, execute=execute)
            if execute and prefix == landing:
                key = f"{landing}r3/late.jpg"
                with tenant_session(tenant) as session:
                    session.add(
                        creative.ImageAsset(
                            tenant_id=tenant,
                            draft_id=parts[0],
                            media_url=key,
                            object_key=key,
                            content_type="image/jpeg",
                        )
                    )
            return found

    purge_expired_pieces(tenant_id=tenant, gate=LandingGate(), now=NOW, execute=True)
    assert _marks(tenant, parts[0]) == (NOW, NOW)
    assert _marks(tenant, parts[1]) == (NOW, None) and _marks(tenant, video) == (NOW, None)
    assert _pending_drafts(tenant) == {parts[0]}


class CopyLandingStore(LockedStore):
    """Deletes what existed before; a copy written during the run lands after the purge
    listed the folder, and is kept (the bucket's lock)."""

    def __init__(self, sizes: dict[str, int]) -> None:
        super().__init__(sizes)
        self.locked = False
        self.land = ""

    def delete_keys(self, keys) -> None:  # noqa: ANN001
        self.delete_calls += 1
        if any(key.endswith("-thumb640.webp") for key in keys):
            raise self.refusal
        for key in keys:
            self.objects.pop(key, None)

    def list_prefix(self, prefix: str):  # noqa: ANN201
        found = list(super().list_prefix(prefix))
        if self.land and self.delete_calls:  # after the listing that checks the delete
            self.objects[self.land], self.land = 3, ""
        yield from found


@pytest.mark.parametrize("pending_pass", [False, True])
def test_a_copy_written_before_the_purge_commits_is_left_pending(pending_pass: bool) -> None:
    """The writer asked before the mark was committed, so only the purge can see its copy."""
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "copy-before-mark")
    store = CopyLandingStore({})
    draft = _locked_piece(tenant, brand, store)  # type: ignore[arg-type]
    gate = ObjectGate(store)
    small = f"{piece_prefix(tenant, draft)}r2/a-jpg-thumb640.webp"
    if pending_pass:
        store.locked, land = True, store.delete_keys

        def refuse(keys) -> None:  # noqa: ANN001
            raise store.refusal

        store.delete_keys = refuse  # type: ignore[method-assign]
        purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
        store.delete_keys, store.land = land, small  # type: ignore[method-assign]
        store.delete_calls = 0
        purge_pending_objects(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    else:
        store.land = small
        purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert set(store.objects) == {small}
    assert _marks(tenant, draft) == (NOW, NOW)


def test_a_copy_written_after_the_purge_commits_is_queued_by_its_writer() -> None:
    """The purge listed an empty folder and left nothing pending; the render then writes,
    finds the piece purged and, its delete refused, queues it once."""
    tenant = uuid4()
    brand, _, _ = _provision(tenant, "copy-after-mark")
    store = CopyLandingStore({})
    draft = _locked_piece(tenant, brand, store)  # type: ignore[arg-type]
    gate = ObjectGate(store)
    purge_expired_pieces(tenant_id=tenant, gate=gate, now=NOW, execute=True)
    assert _marks(tenant, draft) == (NOW, None)

    small = f"{piece_prefix(tenant, draft)}r2/a-jpg-thumb640.webp"
    store.objects[small] = 3
    media_thumbnails._discard(gate, tenant, small)
    purged_at, queued_at = _marks(tenant, draft)
    assert purged_at == NOW and queued_at is not None
    media_thumbnails._discard(gate, tenant, small)
    assert _marks(tenant, draft) == (NOW, queued_at)
    assert _pending_drafts(tenant) == {draft}


def test_only_a_purged_piece_of_the_tenant_can_be_queued() -> None:
    tenant, other = uuid4(), uuid4()
    brand, _, _ = _provision(tenant, "queue-guard")
    _provision(other, "queue-guard-other")
    draft = _piece(tenant, brand, generated_days_ago=1)
    purged_media.mark_objects_pending(tenant, draft, NOW)
    assert _marks(tenant, draft) == (None, None)
    with tenant_session(tenant) as session:
        session.get(creative.ContentDraft, draft).media_purged_at = NOW
    purged_media.mark_objects_pending(other, draft, NOW)
    assert _marks(tenant, draft) == (NOW, None)


def _pending_drafts(tenant: UUID) -> set[UUID]:
    with tenant_session(tenant) as session:
        return set(
            session.scalars(
                select(ContentDraft.id).where(ContentDraft.media_objects_pending_at.is_not(None))
            )
        )
