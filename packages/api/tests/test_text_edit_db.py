"""`db`-marked tests of changing the words on a piece's image (m-25017288, ADR 49 §2.3)
against the compose Postgres: an owner's child layer in the same version, the slide moved to
the new still, the approval voided, the calendar date kept and put back by the next
approval, a published piece left alone, and another business seeing nothing."""

from __future__ import annotations

import hashlib
from contextlib import nullcontext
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
    KEPT_PREVIOUS_PREFIX,
    ContentService,
    PostgresContentRepository,
    VariantWrite,
    _brief_row,
)
from qualify_api.planner import draft_post_reader
from qualify_api.planner.draft_post_reader import DraftPostReader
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


def _piece(w: Business, store: MemoryStore, slides: int = 1) -> tuple[UUID, UUID]:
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

    def slide(position: int):  # noqa: ANN202
        still = _still(tenant, draft_id, position)
        store.write(still.base.key, PHOTO)
        return replace(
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
        media=tuple(slide(position) for position in range(slides)),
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


def _seen(service: ContentService, w: Business, draft: UUID) -> str:
    """What the publication's screen shows now."""
    return text_edit.images_seen(service._repo.media_for(tenant_id=w.tenant, draft_id=draft))


def _approve(
    service: ContentService, w: Business, draft: UUID, variant: UUID, seen: str | None = None
) -> None:
    service.approve(
        tenant_id=w.tenant,
        draft_id=draft,
        variant_id=variant,
        user_id=w.user,
        seen=_seen(service, w, draft) if seen is None else seen,
    )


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
                (x.id, x.parent_layer_id, x.source, x.version_id, x.created_by, x.spec.get("title"))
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
    assert text_edit.HOLD_KEY not in after.params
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


def _failure_note(w: Business, draft: UUID, note: str | None = None) -> str | None:
    """Writes `note` when given; returns the draft's note."""
    with tenant_session(w.tenant) as session:
        row = session.get(creative.ContentDraft, draft)
        if note is not None:
            row.failure_detail = note
        return row.failure_detail


@pytest.mark.parametrize(
    ("step", "note", "stays"),
    [
        ("ok", f"{KEPT_PREVIOUS_PREFIX} algo falló. Se mantiene la versión anterior.", False),
        ("refuse", f"{KEPT_PREVIOUS_PREFIX} algo falló. Se mantiene la versión anterior.", True),
        ("ok", "Otra nota de la publicación.", True),
    ],
    ids=["saved", "not-saved", "another-note"],
)
def test_saving_new_words_ends_the_new_version_did_not_come_out_notice(
    world, step: str, note: str, stays: bool
) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer(step), store)
    draft, _ = _piece(w, store)
    [shown] = _shown(service, w, draft)
    _failure_note(w, draft, note)

    with pytest.raises(text_edit.TextEditRefused) if step == "refuse" else nullcontext():
        _edit(service, w, draft, shown.layer_id, "Hoy sí hay shawarma")

    assert _failure_note(w, draft) == (note if stays else None)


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


def test_the_old_words_cannot_go_out_while_the_new_ones_are_drawn(world) -> None:
    w = world["a"]
    store, composer = MemoryStore(), Composer()
    service = _service(composer, store)
    draft, variant = _piece(w, store)
    _approve(service, w, draft, variant)
    due = _event(w, draft, datetime.now(UTC) - timedelta(seconds=1))
    old_screen = _seen(service, w, draft)
    [shown] = _shown(service, w, draft)
    during: dict = {}

    def meanwhile() -> None:
        during["state"] = _state(w, draft)
        for act in (
            lambda: _approve(service, w, draft, variant, seen=old_screen),
            lambda: _edit(service, w, draft, shown.layer_id, "Otra más"),
        ):
            with pytest.raises(ValueError) as refused:
                act()
            during.setdefault("said", []).append(str(refused.value))

    composer.during = meanwhile
    _edit(service, w, draft, shown.layer_id, "Hoy sí hay shawarma")

    held = during["state"]
    assert held.status == GENERATED and held.approved_revision is None
    assert held.events[due] == ("cancelled", 1)  # the calendar worker cannot claim it
    assert during["said"] == [text_edit.HELD_TEXT, text_edit.BUSY_TEXT]


@pytest.mark.parametrize("step", ["refuse", "outage", "drop_price"])
def test_a_compose_that_fails_puts_the_held_publication_back(world, step: str) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer(step), store)
    draft, variant = _piece(w, store)
    _approve(service, w, draft, variant)
    _event(w, draft, datetime.now(UTC) + timedelta(days=1))
    [shown] = _shown(service, w, draft)
    before = _state(w, draft)
    with pytest.raises(text_edit.TextEditRefused):
        _edit(service, w, draft, shown.layer_id, "Otra cosa")
    assert _state(w, draft) == before


def test_an_image_changed_elsewhere_is_never_approved_unseen(world) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer(), store)
    draft, variant = _piece(w, store)
    old_screen = _seen(service, w, draft)
    [shown] = _shown(service, w, draft)
    event = _event(w, draft, datetime.now(UTC) + timedelta(days=1))
    _edit(service, w, draft, shown.layer_id, "Hoy sí hay shawarma")

    for seen, said in (
        (old_screen, text_edit.SEEN_CHANGED_TEXT),
        ("", text_edit.SEEN_CHANGED_TEXT),
    ):
        with pytest.raises(text_edit.ApprovalUnseen) as refused:
            _approve(service, w, draft, variant, seen=seen)
        assert refused.value.detail == said
    with pytest.raises(text_edit.ApprovalUnseen) as refused:  # a card that sends nothing
        service.approve(tenant_id=w.tenant, draft_id=draft, variant_id=variant, user_id=w.user)
    assert refused.value.detail == text_edit.OPEN_IT_TEXT
    refused_state = _state(w, draft)
    assert refused_state.status == GENERATED and refused_state.events[event] == ("cancelled", 1)

    _approve(service, w, draft, variant)
    assert _state(w, draft).events[event] == ("scheduled", 2)


@pytest.mark.parametrize("approve_the", ["new", "older"])
def test_the_date_comes_back_with_whichever_version_is_approved(world, approve_the: str) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer(), store)
    draft, variant = _piece(w, store)
    _approve(service, w, draft, variant)
    event = _event(w, draft, datetime.now(UTC) + timedelta(days=1))
    with tenant_session(w.tenant) as session:
        first = session.get(creative.ContentDraft, draft).active_version_id
    [shown] = _shown(service, w, draft)
    _edit(service, w, draft, shown.layer_id, "Hoy sí hay shawarma")

    # «Pedir otra versión»: a new revision with its own picture
    repo = service._repo
    repo.bump_revision(tenant_id=w.tenant, draft_id=draft)
    repo.update_status(
        tenant_id=w.tenant, draft_id=draft, new_status="drafting", failure_reason=None
    )
    repo.finish_generation(
        tenant_id=w.tenant,
        draft_id=draft,
        brand_id=w.brand,
        new_status=GENERATED,
        failure_reason=None,
        variants=(
            VariantWrite(
                ordinal=0,
                copy={"hook": "Otra", "caption": "Ven", "cta": "Pide", "hashtags": []},
                fidelity={},
                model_id="claude-test",
                model_revision="",
            ),
        ),
        usage=(),
        spent_usd=Decimal(0),
        media=(_still(w.tenant, draft, 0),),
    )
    with tenant_session(w.tenant) as session:
        latest = session.get(creative.ContentDraft, draft).active_version_id
        by_version = dict(
            session.execute(
                select(creative.CopyVariant.version_id, creative.CopyVariant.id).where(
                    creative.CopyVariant.draft_id == draft
                )
            ).all()
        )
    assert latest != first

    if approve_the == "new":
        _approve(service, w, draft, by_version[latest])
    else:
        screen = service.preview_version(tenant_id=w.tenant, draft_id=draft, version_id=first)
        service.approve_version(
            tenant_id=w.tenant,
            draft_id=draft,
            version_id=first,
            variant_id=by_version[first],
            user_id=w.user,
            seen=text_edit.images_seen(screen.media),
        )

    with tenant_session(w.tenant) as session:
        assert session.get(CalendarEvent, event).status == "scheduled"


def test_a_publication_that_cannot_be_put_back_is_not_said_to_be_as_it_was(
    world, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer("outage"), store)
    draft, variant = _piece(w, store)
    _approve(service, w, draft, variant)
    [shown] = _shown(service, w, draft)

    def down(*args: object) -> bool:
        raise ConnectionError("database down")

    monkeypatch.setattr(text_edit, "_release", down)
    with pytest.raises(text_edit.TextEditRefused) as refused:
        _edit(service, w, draft, shown.layer_id, "Otra cosa")
    assert str(refused.value) == text_edit.STUCK_TEXT
    assert _state(w, draft).status == GENERATED  # held: «Por aprobar», not «como estaba»


def test_a_never_edited_piece_is_not_approved_without_what_was_seen(world) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer(), store)
    draft, variant = _piece(w, store)
    with pytest.raises(text_edit.ApprovalUnseen):
        service.approve(tenant_id=w.tenant, draft_id=draft, variant_id=variant, user_id=w.user)
    assert _state(w, draft).status == GENERATED
    # what a card or the event panel reads is the same value the gate checks
    post = DraftPostReader().get(tenant_id=w.tenant, post_id=draft)
    assert post.images_seen == _seen(service, w, draft) != ""
    _approve(service, w, draft, variant, seen=post.images_seen)
    assert _state(w, draft).status == APPROVED


def _card(w: Business, draft: UUID):  # noqa: ANN202
    return DraftPostReader().get(tenant_id=w.tenant, post_id=draft)


def test_a_carousel_edited_past_its_cover_is_refused_on_every_tap(world) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer(), store)
    untouched, untouched_variant = _piece(w, store, slides=2)
    assert _card(w, untouched).images_seen.startswith(text_edit.COVER_ONLY)
    _approve(service, w, untouched, untouched_variant, seen=_card(w, untouched).images_seen)
    assert _state_status(w, untouched) == APPROVED

    draft, variant = _piece(w, store, slides=2)
    [_, second] = _shown(service, w, draft)
    service.edit_image_text(
        tenant_id=w.tenant,
        draft_id=draft,
        position=1,
        layer_id=second.layer_id,
        texts={"title": "Hoy sí hay shawarma"},
        user_id=w.user,
    )
    for _tap in range(2):
        with pytest.raises(text_edit.ApprovalUnseen) as refused:
            _approve(service, w, draft, variant, seen=_card(w, draft).images_seen)
        assert refused.value.detail == text_edit.OPEN_IT_TEXT
    assert _state_status(w, draft) == GENERATED
    _approve(service, w, draft, variant)  # «Revisar publicación»: every slide on screen
    assert _state_status(w, draft) == APPROVED


def test_an_edit_between_the_two_reads_never_pairs_the_old_picture_with_the_new_value(
    world, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer(), store)
    draft, _ = _piece(w, store)
    [shown] = _shown(service, w, draft)
    read = draft_post_reader._images_by_draft
    edits: list[bool] = []

    def edited_meanwhile(session, draft_ids):  # noqa: ANN001, ANN202 — the draft row is read
        monkeypatch.setattr(draft_post_reader, "_images_by_draft", read)
        _edit(service, w, draft, shown.layer_id, "Hoy sí hay shawarma")
        edits.append(True)
        return read(session, draft_ids)

    monkeypatch.setattr(draft_post_reader, "_images_by_draft", edited_meanwhile)
    card = _card(w, draft)
    assert edits
    with tenant_session(w.tenant) as session:
        asset = session.scalar(
            select(creative.ImageAsset).where(creative.ImageAsset.draft_id == draft)
        )
        assert card.thumbnail_url == asset.media_url == asset.object_key
    assert card.images_seen == _seen(service, w, draft)


def _state_status(w: Business, draft: UUID) -> str:
    with tenant_session(w.tenant) as session:
        return session.get(creative.ContentDraft, draft).status


def _next_still(w: Business, draft: UUID, position: int):  # noqa: ANN202
    """A later revision's picture: its own key, as a generation writes it."""
    still = _still(w.tenant, draft, position)
    key = still.object_key.replace("/r1/", "/r2/")
    return replace(still, media_url=key, object_key=key)


def test_a_carousel_regenerated_elsewhere_is_not_approved_with_the_old_cards_value(world) -> None:
    w = world["a"]
    store = MemoryStore()
    service = _service(Composer(), store)
    draft, _ = _piece(w, store, slides=2)
    old_card = _card(w, draft).images_seen
    repo = service._repo
    repo.bump_revision(tenant_id=w.tenant, draft_id=draft)
    repo.update_status(
        tenant_id=w.tenant, draft_id=draft, new_status="drafting", failure_reason=None
    )
    repo.finish_generation(
        tenant_id=w.tenant,
        draft_id=draft,
        brand_id=w.brand,
        new_status=GENERATED,
        failure_reason=None,
        variants=(
            VariantWrite(
                ordinal=0,
                copy={"hook": "Otra", "caption": "Ven", "cta": "Pide", "hashtags": []},
                fidelity={},
                model_id="claude-test",
                model_revision="",
            ),
        ),
        usage=(),
        spent_usd=Decimal(0),
        media=tuple(_next_still(w, draft, position) for position in (0, 1)),
    )
    with tenant_session(w.tenant) as session:
        version = session.get(creative.ContentDraft, draft).active_version_id
        variant = session.scalar(
            select(creative.CopyVariant.id).where(creative.CopyVariant.version_id == version)
        )
    for _tap in range(2):  # a card that was not repainted
        with pytest.raises(text_edit.ApprovalUnseen) as refused:
            _approve(service, w, draft, variant, seen=old_card)
        assert refused.value.detail == text_edit.SEEN_CHANGED_TEXT
    assert _state_status(w, draft) == GENERATED
    _approve(service, w, draft, variant, seen=_card(w, draft).images_seen)  # repainted
    assert _state_status(w, draft) == APPROVED
