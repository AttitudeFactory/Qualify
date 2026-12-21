"""`db`-marked tests of changing the words on a piece's image (m-25017288, ADR 49 §2.3)
against the compose Postgres: an owner's child layer in the same version, the slide moved to
the new still, the approval voided, the calendar date kept and put back by the next
approval, a published piece left alone, and another business seeing nothing."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import NamedTuple
from uuid import UUID, uuid4

import pytest
from qualify_creative.enums import ContentKind
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text

from qualify_api.creative import models as creative
from qualify_api.creative.fsm import APPROVED, GENERATED
from qualify_api.creative.image_pipeline import text_edit
from qualify_api.creative.media import LayerWrite
from qualify_api.creative.service import (
    ContentService,
    PostgresContentRepository,
    VariantWrite,
    _brief_row,
)
from qualify_api.planner.models import CalendarEvent

from .test_base_photos_db import _still
from .test_creative_media_byteplus import MemoryStore, _brief, _kit
from .test_piece_media_refs_db import _provision
from .test_text_edit import Composer, spec
from .test_v9_flyer_consumer import PHOTO

pytestmark = pytest.mark.db


class Business(NamedTuple):
    tenant: UUID
    brand: UUID
    user: UUID
    connection: UUID


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> dict[str, Business]:
    """Two fresh businesses per test: nothing left behind by one reaches the next."""
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")
    return {
        name: Business(tenant, *_provision(tenant))
        for name, tenant in (("a", uuid4()), ("b", uuid4()))
    }


class Brands:
    def kit(self, *, tenant_id: UUID, brand_id: UUID):  # noqa: ANN201
        return _kit()


def _service(composer: Composer, store: MemoryStore) -> ContentService:
    producer = SimpleNamespace(
        _store=store,
        _layer_composer=composer,
        _brand_name=lambda tenant_id, brand_id: "Marca",
        _logo=lambda kit, key=None: None,
    )
    return ContentService(
        router=None,
        pricing=None,
        credentials=None,
        voice_service=None,
        brand_service=Brands(),
        media=producer,
    )


def _piece(w: Business, store: MemoryStore) -> tuple[UUID, UUID]:
    """A generated image with its base photo and its root layer, as a generation writes it."""
    tenant, brand, user, _ = w
    draft_id = uuid4()
    brief = _brief(ContentKind.STATIC_FLYER).model_copy(update={"brand_id": brand})
    with tenant_session(tenant) as session:
        row = _brief_row(tenant, user, brief)
        session.add(row)
        session.flush()
        session.execute(
            text(
                "INSERT INTO content_drafts (id, tenant_id, brief_id, brand_id, status)"
                " VALUES (:d, :t, :brief, :b, 'drafting')"
            ),
            {"d": draft_id, "t": tenant, "brief": row.id, "b": brand},
        )
    layer = spec()
    sha = hashlib.sha256(PHOTO).hexdigest()
    still = _still(tenant, draft_id, 0)
    store.write(still.base.key, PHOTO)
    still = replace(
        still,
        base=replace(still.base, sha256=sha),
        params={**still.params, "composer": "layer_still", "base_sha256": sha},
        layer=LayerWrite(
            spec=layer,
            spec_sha256="a" * 64,
            layout_id="plate",
            layout_version=layer["layout_version"],
            model_id="claude-sonnet-5-5",
            prompt_version="capa-v1",
        ),
    )
    PostgresContentRepository().finish_generation(
        tenant_id=tenant,
        draft_id=draft_id,
        brand_id=brand,
        new_status=GENERATED,
        failure_reason=None,
        variants=(
            VariantWrite(
                ordinal=0,
                copy={"hook": "Hola", "caption": "Ven hoy", "cta": "Pide ya", "hashtags": []},
                fidelity={},
                model_id="claude-test",
                model_revision="",
            ),
        ),
        usage=(),
        spent_usd=Decimal(0),
        media=(still,),
    )
    with tenant_session(tenant) as session:
        variant = session.scalar(
            select(creative.CopyVariant.id).where(creative.CopyVariant.draft_id == draft_id)
        )
    return draft_id, variant


def _event(w: Business, draft: UUID, at: datetime, status: str = "scheduled") -> UUID:
    tenant, brand, user, connection = w
    event_id = uuid4()
    with tenant_session(tenant) as session:
        session.add(
            CalendarEvent(
                id=event_id,
                tenant_id=tenant,
                brand_id=brand,
                post_id=draft,
                connection_id=connection,
                scheduled_at=at,
                scheduled_tz="America/Bogota",
                status=status,
                created_by_user_id=user,
            )
        )
    return event_id


def _approve(service: ContentService, w: Business, draft: UUID, variant: UUID) -> None:
    service.approve(tenant_id=w.tenant, draft_id=draft, variant_id=variant, user_id=w.user)


def _state(w: Business, draft: UUID) -> SimpleNamespace:
    with tenant_session(w.tenant) as session:
        row = session.get(creative.ContentDraft, draft)
        asset = session.scalar(
            select(creative.ImageAsset).where(creative.ImageAsset.draft_id == draft)
        )
        layers = session.scalars(
            select(creative.PieceLayer)
            .where(creative.PieceLayer.draft_id == draft)
            .order_by(creative.PieceLayer.created_at)
        ).all()
        events = {
            e.id: (e.status, e.revision)
            for e in session.scalars(select(CalendarEvent).where(CalendarEvent.post_id == draft))
        }
        return SimpleNamespace(
            status=row.status,
            approved_revision=row.approved_revision,
            revision=row.revision,
            preview_key=row.preview_key,
            key=asset.object_key,
            params=dict(asset.params),
            layers=[
                (x.id, x.parent_layer_id, x.source, x.version_id, x.created_by, x.spec["title"])
                for x in layers
            ],
            events=events,
        )


def _edit(service: ContentService, w: Business, draft: UUID, layer: UUID, title: str):  # noqa: ANN202
    return service.edit_image_text(
        tenant_id=w.tenant,
        draft_id=draft,
        position=0,
        layer_id=layer,
        texts={"title": title},
        user_id=w.user,
    )


def _shown(service: ContentService, w: Business, draft: UUID) -> tuple:
    return service.image_text_slides(tenant_id=w.tenant, draft_id=draft)


def test_editing_voids_the_approval_and_approving_again_puts_the_date_back(world) -> None:
    w = world["a"]
    store, composer = MemoryStore(), Composer()
    service = _service(composer, store)
    draft, variant = _piece(w, store)
    _approve(service, w, draft, variant)
    now = datetime.now(UTC)
    future = _event(w, draft, now + timedelta(days=2))
    past = _event(w, draft, now - timedelta(hours=1))
    before = _state(w, draft)
    [shown] = _shown(service, w, draft)
    assert shown.position == 0 and shown.slots[0].value == "Tu shawarma, recién hecho"

    result = _edit(service, w, draft, shown.layer_id, "Hoy sí hay shawarma")

    assert result.changed and result.approval_voided and result.unscheduled == 2
    after = _state(w, draft)
    root, child = after.layers
    assert child[1] == root[0] == shown.layer_id and child[2] == "owner_edit"
    assert child[3] == root[3] and child[4] == w.user and child[5] == "Hoy sí hay shawarma"
    assert after.status == GENERATED and after.approved_revision is None
    assert after.revision == before.revision  # the same version
    assert after.key != before.key and after.preview_key == after.key and after.key in store.files
    assert {status for status, _ in after.events.values()} == {"cancelled"}

    again = _edit(service, w, draft, shown.layer_id, "Hoy sí hay shawarma")  # a double tap
    assert again.changed and len(composer.requests) == 1 and len(_state(w, draft).layers) == 2

    # a second change keeps the dates the first one remembered
    [second] = _shown(service, w, draft)
    assert second.layer_id == child[0]
    _edit(service, w, draft, second.layer_id, "Shawarma de hoy")
    assert len(_state(w, draft).params["unscheduled_events"]) == 2

    _approve(service, w, draft, variant)
    approved = _state(w, draft)
    assert approved.status == APPROVED
    assert approved.events[future] == ("scheduled", 2)
    assert approved.events[past] == ("cancelled", 1)  # never published on a past date
    assert "unscheduled_events" not in approved.params


@pytest.mark.parametrize(
    ("status", "said"),
    [("publishing", text_edit.PUBLISHING_TEXT), ("published", text_edit.PUBLISHED_TEXT)],
)
def test_a_piece_on_its_way_out_or_already_out_is_left_alone(world, status: str, said: str) -> None:
    w = world["a"]
    store, composer = MemoryStore(), Composer()
    service = _service(composer, store)
    draft, variant = _piece(w, store)
    _approve(service, w, draft, variant)
    [shown] = _shown(service, w, draft)
    _event(w, draft, datetime.now(UTC) - timedelta(minutes=1), status)
    before = _state(w, draft)
    assert _shown(service, w, draft) == ()
    with pytest.raises(text_edit.TextEditRefused) as refused:
        _edit(service, w, draft, shown.layer_id, "Otra cosa")
    assert str(refused.value) == said and composer.requests == []
    assert _state(w, draft) == before


def test_a_refused_compose_leaves_the_publication_as_it_was(world) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer("refuse"), store)
    draft, variant = _piece(w, store)
    _approve(service, w, draft, variant)
    _event(w, draft, datetime.now(UTC) + timedelta(days=1))
    [shown] = _shown(service, w, draft)
    before = _state(w, draft)
    with pytest.raises(text_edit.TextEditRefused):
        _edit(service, w, draft, shown.layer_id, "Otra cosa")
    assert _state(w, draft) == before and before.status == APPROVED


def test_another_business_sees_and_changes_nothing(world) -> None:
    w, other = world["a"], world["b"]
    store, composer = MemoryStore(), Composer()
    service = _service(composer, store)
    draft, _ = _piece(w, store)
    [shown] = _shown(service, w, draft)
    assert _shown(service, other, draft) == ()
    with pytest.raises(text_edit.TextEditRefused):
        _edit(service, other, draft, shown.layer_id, "Otra cosa")
    assert composer.requests == [] and len(_state(w, draft).layers) == 1
