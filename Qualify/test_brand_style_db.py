"""`db`-marked (m-25042545): going back to a previous style against the test Postgres — who
is recorded, one row per confirmation, and another business's style refused under RLS."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from qualify_api.auth import start_brand_kit_draft
from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_models as orm
from qualify_api.tenancy.models import User
from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.brand_system.validator import BrandContext
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from . import brand_style_provider as provider
from .connections_provider import acting_user_id
from .creative_provider import default_brand_id

pytestmark = pytest.mark.db

_SAMPLE = (
    Path(__file__).parents[1]
    / "packages/creative/tests/fixtures/brand_style_compiled.library_v1.json"
)


def _business() -> tuple[UUID, UUID]:
    email = f"estilo-{uuid4().hex[:10]}@example.com"
    tenant = start_brand_kit_draft(
        email, country="CO", timezone="America/Bogota", currency="COP"
    ).tenant_id
    brand = default_brand_id(tenant)
    assert brand is not None
    return tenant, brand


def _style(tenant: UUID, brand: UUID, name: str) -> UUID:
    """A stored `ported_v0` style, chosen as the brand's."""
    doc = json.loads(_SAMPLE.read_text("utf-8"))["document"]
    doc["name"] = name
    pieces = list(doc["recipes"])
    version = brand_style.save_version(
        tenant_id=tenant,
        brand_id=brand,
        version=brand_style.NewStyleVersion(
            origin="ported",
            schema_version="ported_v0",
            doc=doc,
            brand=BrandContext(
                business_name="Negocio",
                product_names=[],
                places=[],
                has_second_price=False,
                image_ids=set(),
            ),
            render=brand_style.RenderGate(
                doc_sha256=brand_style.doc_sha256(doc),
                library_version=None,
                reports=[
                    PieceReport(piece=p, price_drawn=True, smallest_text_scale=1) for p in pieces
                ],
                priced=dict.fromkeys(pieces, True),
            ),
            pipeline_version="test",
        ),
    )
    brand_style.activate(
        tenant_id=tenant,
        brand_id=brand,
        version_id=version,
        kind="choose",
        request_key=str(uuid4()),
        actor_user_id=None,
    )
    return version


def _log(tenant: UUID) -> list[tuple[UUID, str, UUID | None]]:
    with tenant_session(tenant) as session:
        rows = session.scalars(
            select(orm.BrandStyleActivation).order_by(orm.BrandStyleActivation.created_at)
        )
        return [(row.version_id, row.kind, row.actor_user_id) for row in rows]


def test_going_back_records_who_once() -> None:
    tenant, brand = _business()
    assert provider.load_styles(tenant) == ({}, [])
    first = _style(tenant, brand, "Azul horno")
    second = _style(tenant, brand, "Noche morada")
    login, user = uuid4(), acting_user_id(tenant)
    with admin_session() as session:
        session.get(User, user).auth_user_id = login

    key = uuid4().hex
    for request_key in (key, key, uuid4().hex):  # a retry, then another tab
        provider.go_back(tenant, first, request_key=request_key, auth_user_id=str(login))
    assert _log(tenant)[2:] == [(first, "rollback", user)]
    current, previous = provider.load_styles(tenant)
    assert current["id"] == str(first) and [row["id"] for row in previous] == [str(second)]
    assert current["accent"].startswith("#")


def test_two_tabs_at_once_record_one_change() -> None:
    tenant, brand = _business()
    first = _style(tenant, brand, "Azul horno")
    _style(tenant, brand, "Noche morada")
    ready = threading.Barrier(2)

    def confirm() -> None:
        ready.wait()
        provider.go_back(tenant, first, request_key=uuid4().hex, auth_user_id="")

    with ThreadPoolExecutor(2) as pool:
        results = [pool.submit(confirm) for _ in range(2)]
    for result in results:
        result.result()
    assert len(_log(tenant)) == 3


def test_another_business_s_style_is_refused() -> None:
    tenant, brand = _business()
    other, other_brand = _business()
    _style(tenant, brand, "Azul horno")
    theirs = _style(other, other_brand, "Verde huerta")
    with pytest.raises(brand_style.StyleVersionNotFound):
        provider.go_back(tenant, theirs, request_key=uuid4().hex, auth_user_id="")
    assert len(_log(tenant)) == 1 and len(_log(other)) == 1
