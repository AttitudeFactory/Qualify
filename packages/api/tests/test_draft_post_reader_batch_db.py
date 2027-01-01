"""`db`-marked tests for `DraftPostReader`'s batch reads (m-25408088): a list runs a fixed
number of statements whatever the number of pieces, and says of each piece what `get` says.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import _get_engine, tenant_session
from sqlalchemy import event

from qualify_api.creative import models as creative
from qualify_api.planner.draft_post_reader import DraftPostReader
from qualify_api.planner.post_reader import ApprovalStatus, PostSummary
from qualify_api.planner.publishable import REASON_TEXT, UnpublishableReason
from qualify_api.tenancy.models import Brand, Tenant

pytestmark = pytest.mark.db

TENANT_A = UUID("e5000000-0000-4000-8000-00000000ba7a")
TENANT_B = UUID("e5000000-0000-4000-8000-00000000ba7b")
NOW = datetime(2026, 10, 1, 12, tzinfo=UTC)
_READER = DraftPostReader(clock=lambda: NOW)


def _brand(tenant_id: UUID) -> UUID:
    """A new brand on every call: the lists are per brand, so runs never see each other."""
    with admin_session() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(
                Tenant(
                    id=tenant_id,
                    name=f"t-batch-{tenant_id.hex[-4:]}",
                    country="VE",
                    timezone="America/Caracas",
                    currency="USD",
                )
            )
            session.flush()
        brand = Brand(tenant_id=tenant_id, name=f"batch-{uuid4()}")
        session.add(brand)
        session.flush()
        return brand.id


def _variant(
    tenant_id: UUID,
    draft_id: UUID,
    caption: str,
    *,
    ordinal: int = 1,
    version_id: UUID | None = None,
) -> creative.CopyVariant:
    return creative.CopyVariant(
        id=uuid4(),
        tenant_id=tenant_id,
        draft_id=draft_id,
        version_id=version_id,
        ordinal=ordinal,
        copy={"hook": "Hola", "caption": caption, "cta": ""},
        model_id="m",
    )


def _image(
    tenant_id: UUID,
    draft_id: UUID,
    name: str,
    *,
    position: int = 0,
    port: str | None = None,
    media_type: str = "image",
    version_id: UUID | None = None,
    age: int = 0,
) -> creative.ImageAsset:
    extension, content_type = (
        ("mp4", "video/mp4") if media_type == "video" else ("jpg", "image/jpeg")
    )
    key = f"t/{tenant_id}/{draft_id}/{name}.{extension}"
    return creative.ImageAsset(
        tenant_id=tenant_id,
        draft_id=draft_id,
        version_id=version_id,
        media_url=key,
        object_key=key,
        content_type=content_type,
        media_type=media_type,
        position=position,
        output_port=port,
        width=1080,
        height=1350,
        created_at=NOW - timedelta(days=1, minutes=age),
    )


def _piece(
    session,  # noqa: ANN001
    tenant_id: UUID,
    brand_id: UUID,
    *,
    status: str = "approved",
    topic: str = "Promo",
    category: str | None = "galeria",
    age: int = 0,
    campaign_id: UUID | None = None,
) -> creative.ContentDraft:
    brief = creative.ContentBrief(
        tenant_id=tenant_id,
        brand_id=brand_id,
        objective="sale",
        topic=topic,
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
        status=status,
        category=category,
        pipeline_version="v1",
        approved_revision=1 if status == "approved" else None,
        created_at=NOW - timedelta(days=2, minutes=age),
        campaign_id=campaign_id,
    )
    session.add(draft)
    session.flush()
    return draft


def _select(session, draft: creative.ContentDraft, variant_id: UUID) -> None:  # noqa: ANN001
    session.flush()
    draft.selected_variant_id = variant_id
    session.flush()


def _foreign_variant() -> UUID:
    """A variant of another business: for this one, a `selected_variant_id` with no row."""
    brand_id = _brand(TENANT_B)
    with tenant_session(TENANT_B) as session:
        draft = _piece(session, TENANT_B, brand_id)
        variant = _variant(TENANT_B, draft.id, "De otro negocio")
        session.add(variant)
        session.flush()
        return variant.id


def _ports(tenant_id: UUID, draft_id: UUID) -> list[creative.ImageAsset]:
    return [
        _image(tenant_id, draft_id, "reel", port="reel", media_type="video", position=0),
        _image(tenant_id, draft_id, "feed", port="feed", position=1),
        _image(tenant_id, draft_id, "story", port="story", position=2),
    ]


def _mixed(count: int, *, all_approved: bool = False) -> tuple[UUID, list[UUID]]:
    """`count` pieces of a new brand, cycling five shapes. The first one has a selected
    variant that does not exist, ports and a campaign, so a single piece already takes
    every read a list can make."""
    brand_id = _brand(TENANT_A)
    foreign = _foreign_variant()
    ids: list[UUID] = []
    with tenant_session(TENANT_A) as session:
        campaign = creative.Campaign(
            tenant_id=TENANT_A, brand_id=brand_id, name=f"c-{uuid4()}"[:60], color="violet"
        )
        session.add(campaign)
        session.flush()
        for n in range(count):
            shape = n % 5
            status = "approved" if all_approved or shape in (0, 1, 3) else "generated"
            draft = _piece(
                session,
                TENANT_A,
                brand_id,
                status=status,
                age=n,
                campaign_id=campaign.id if shape == 0 else None,
            )
            variants = [_variant(TENANT_A, draft.id, f"Texto {n}.{o}", ordinal=o) for o in (2, 1)]
            session.add_all(variants)
            if shape == 0:  # selected row missing, ports
                _select(session, draft, foreign)
                session.add_all(_ports(TENANT_A, draft.id))
            elif shape == 1:  # selected, one image
                _select(session, draft, variants[0].id)
                session.add(_image(TENANT_A, draft.id, "one"))
            elif shape == 2:  # not selected, no images
                pass
            elif shape == 3:  # selected, ports
                _select(session, draft, variants[1].id)
                session.add_all(_ports(TENANT_A, draft.id))
            else:  # not selected, carousel
                session.add_all(
                    _image(TENANT_A, draft.id, f"s{i}", position=i, age=-i) for i in range(2)
                )
            session.flush()
            ids.append(draft.id)
    return brand_id, ids


@contextmanager
def _statements() -> Iterator[list[str]]:
    seen: list[str] = []

    def capture(conn, cursor, statement, parameters, context, executemany) -> None:  # noqa: ANN001
        seen.append(statement)

    engine = _get_engine()
    event.listen(engine, "before_cursor_execute", capture)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", capture)


def _count(read: Callable[[], object], expected: int) -> int:
    with _statements() as seen:
        result = read()
    assert len(result) == expected
    return len(seen)


@pytest.mark.parametrize(
    ("method", "sizes", "all_approved"),
    [
        ("list_for_brand", (1, 20, 200), False),
        ("list_schedulable", (1, 20, 100), True),
        ("get_many", (1, 20, 200), False),
    ],
)
def test_a_list_runs_the_same_statements_whatever_its_size(
    method: str, sizes: tuple[int, ...], all_approved: bool
) -> None:
    counts: dict[int, int] = {}
    for size in sizes:
        brand_id, ids = _mixed(size, all_approved=all_approved)
        if method == "get_many":
            read = lambda: _READER.get_many(tenant_id=TENANT_A, post_ids=ids)  # noqa: B023, E731
        else:
            listing = getattr(_READER, method)
            read = lambda: listing(tenant_id=TENANT_A, brand_id=brand_id)  # noqa: B023, E731
        counts[size] = _count(read, size)
    assert len(set(counts.values())) == 1, f"{method}: statements by size {counts}"


def _expected_batch() -> tuple[UUID, dict[str, UUID]]:
    brand_id = _brand(TENANT_A)
    foreign = _foreign_variant()
    ids: dict[str, UUID] = {}
    with tenant_session(TENANT_A) as session:

        def piece(name: str, age: int, **kwargs: object) -> creative.ContentDraft:
            draft = _piece(session, TENANT_A, brand_id, age=age, **kwargs)
            ids[name] = draft.id
            return draft

        selected = piece("selected", 0, topic="Elegida")
        first = _variant(TENANT_A, selected.id, "La primera", ordinal=1)
        chosen = _variant(TENANT_A, selected.id, "La elegida", ordinal=2)
        session.add_all([first, chosen, _image(TENANT_A, selected.id, "one")])
        _select(session, selected, chosen.id)

        fallback = piece("fallback", 1, status="generated", topic="")
        session.add_all(_variant(TENANT_A, fallback.id, f"Orden {o}", ordinal=o) for o in (3, 1, 2))

        ports = piece("ports", 2, topic="Salidas")
        variant = _variant(TENANT_A, ports.id, "Con salidas")
        session.add_all([variant, *_ports(TENANT_A, ports.id)])
        _select(session, ports, variant.id)

        versions = piece("versions", 3, status="generated", topic="Versiones")
        old, new = (
            creative.PieceVersion(
                id=uuid4(),
                tenant_id=TENANT_A,
                brand_id=brand_id,
                draft_id=versions.id,
                revision=revision,
            )
            for revision in (1, 2)
        )
        session.add_all([old, new])
        session.flush()
        versions.active_version_id = new.id
        session.add_all(
            [
                _variant(TENANT_A, versions.id, "Versión vieja", version_id=old.id),
                _variant(TENANT_A, versions.id, "Versión nueva", ordinal=2, version_id=new.id),
                _image(TENANT_A, versions.id, "old", version_id=old.id, age=30),
                # inserted newest first: the card follows `created_at`
                _image(TENANT_A, versions.id, "later", version_id=new.id, age=1),
                _image(TENANT_A, versions.id, "earlier", version_id=new.id, age=10),
            ]
        )

        missing = piece("missing", 4, topic="Sin fila")
        session.add(_variant(TENANT_A, missing.id, "La que queda"))
        _select(session, missing, foreign)

        borrowed = piece("borrowed", 5, topic="Ajena")
        session.add_all(
            [
                _variant(TENANT_A, borrowed.id, "Propia"),
                _image(TENANT_A, borrowed.id, "one"),
            ]
        )
        _select(session, borrowed, first.id)
    return brand_id, ids


def test_a_mixed_batch_says_of_each_piece_what_get_says() -> None:
    brand_id, ids = _expected_batch()
    listed = _READER.list_for_brand(tenant_id=TENANT_A, brand_id=brand_id)
    assert [s.post_id for s in listed] == list(ids.values())  # newest first
    by_name = {name: next(s for s in listed if s.post_id == ids[name]) for name in ids}

    for summary in listed:
        assert summary == _READER.get(tenant_id=TENANT_A, post_id=summary.post_id)
    assert _READER.get_many(tenant_id=TENANT_A, post_ids=ids.values()) == {
        s.post_id: s for s in listed
    }
    schedulable = _READER.list_schedulable(tenant_id=TENANT_A, brand_id=brand_id)
    assert schedulable == [by_name[name] for name in ("selected", "ports", "missing", "borrowed")]

    def facts(s: PostSummary) -> tuple[str, str, int, bool, str]:
        return s.title, s.caption_excerpt, s.asset_count, s.is_publishable, s.unpublishable_reason

    not_approved = REASON_TEXT[UnpublishableReason.NOT_APPROVED]
    no_copy = REASON_TEXT[UnpublishableReason.APPROVED_COPY_MISSING]
    assert facts(by_name["selected"]) == ("Elegida", "La elegida", 1, True, "")
    assert facts(by_name["fallback"]) == ("Orden 1", "Orden 1", 0, False, not_approved)
    assert facts(by_name["ports"]) == ("Salidas", "Con salidas", 3, True, "")
    assert facts(by_name["versions"]) == ("Versiones", "Versión nueva", 2, False, not_approved)
    assert facts(by_name["missing"]) == ("Sin fila", "La que queda", 0, False, no_copy)
    assert facts(by_name["borrowed"]) == ("Ajena", "La primera", 1, False, no_copy)

    assert by_name["selected"].approval is ApprovalStatus.APPROVED
    assert by_name["selected"].media_product_type == "IMAGE"
    assert by_name["fallback"].approval is ApprovalStatus.PENDING

    outputs = by_name["ports"].outputs
    assert [(o.port, o.media_product_type, o.is_publishable) for o in outputs] == [
        ("reel", "REELS", True),
        ("feed", "IMAGE", True),
        ("story", "STORIES", True),
    ]
    assert by_name["ports"].media_types == ("VIDEO", "IMAGE", "IMAGE")

    prefix = f"t/{TENANT_A}/{ids['versions']}"
    assert by_name["versions"].thumbnail_url == f"{prefix}/earlier.jpg"


def test_another_tenants_pieces_never_appear() -> None:
    brand_a, ids_a = _mixed(5)
    brand_b = _brand(TENANT_B)
    with tenant_session(TENANT_B) as session:
        other = _piece(session, TENANT_B, brand_b).id

    got = _READER.get_many(tenant_id=TENANT_A, post_ids=[*ids_a, other])
    assert set(got) == set(ids_a)
    assert _READER.get_many(tenant_id=TENANT_B, post_ids=ids_a) == {}
    assert _READER.list_for_brand(tenant_id=TENANT_B, brand_id=brand_a) == []
    assert _READER.list_schedulable(tenant_id=TENANT_B, brand_id=brand_a) == []
    assert _READER.list_for_brand(tenant_id=TENANT_A, brand_id=brand_b) == []


def test_only_a_failed_piece_says_why_and_when_it_failed() -> None:
    """m-25437694: «Por aprobar» dates a failure from the row the list already reads; an
    old failure has no reason; a part of a piece never appears on its own."""
    brand_id = _brand(TENANT_A)
    failed_at = NOW - timedelta(days=8)
    with tenant_session(TENANT_A) as session:
        reasons = {"kept": "provider_error", "old": None, "fine": None}
        ids = {}
        for name, reason in reasons.items():
            status = "generated" if name == "fine" else "failed"
            draft = _piece(session, TENANT_A, brand_id, status=status)
            draft.failure_reason = reason
            draft.updated_at = failed_at
            ids[name] = draft.id
        part = _piece(session, TENANT_A, brand_id, status="failed")
        part.parent_draft_id, part.part_index = ids["fine"], 1
        session.flush()

    posts = {p.post_id: p for p in _READER.list_for_brand(tenant_id=TENANT_A, brand_id=brand_id)}

    assert set(posts) == set(ids.values())
    assert {
        name: (posts[post_id].failure_reason, posts[post_id].failed_at and True)
        for name, post_id in ids.items()
    } == {"kept": ("provider_error", True), "old": ("", True), "fine": ("", None)}
    assert datetime.fromisoformat(posts[ids["old"]].failed_at) == failed_at
