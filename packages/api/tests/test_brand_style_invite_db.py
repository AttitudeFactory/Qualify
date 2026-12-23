"""m-25042560 against Postgres: who is owed Inicio's style message, row by row, that closing it
holds for the brand (not for the phone) and that nothing scheduled or waiting moves."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from packages.api.tests.test_campaigns_db import (
    TENANT_C,
    TENANT_D,
    _approved_post,
    _planner,
    _provision,
)
from qualify_shared.db.session import tenant_session
from sqlalchemy import Engine, event, text

from qualify_api.creative import brand_style, brand_style_samples
from qualify_api.creative import brand_style_invite as invite
from qualify_api.creative.brand_kit_store import BrandKitStore

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def switch_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")


def _business(tenant: UUID = TENANT_C) -> tuple[UUID, UUID, UUID]:
    """A brand of its own for this test, its owner and a connection."""
    _, user, conn = _provision(tenant, f"invite-{tenant}")
    with tenant_session(tenant) as session:
        brand = session.execute(
            text("INSERT INTO brands (tenant_id, name) VALUES (:t, :n) RETURNING id"),
            {"t": tenant, "n": f"Panadería {uuid4().hex[:8]}"},
        ).scalar_one()
    return brand, user, conn


def _material(monkeypatch: pytest.MonkeyPatch, *missing: str) -> None:
    """The business's material, lacking what is named."""
    photo = brand_style_samples.SamplePhoto(
        product_id=str(uuid4()),
        media_id=str(uuid4()),
        object_key="t/x/uploads/pan.jpg",
        name="Pan",
        width=1200,
        height=1200,
    )
    material = brand_style_samples.Material(
        business_name="Panadería",
        logo_key="" if "logo" in missing else "t/x/uploads/logo.png",
        photos=() if "photo" in missing else (photo,),
    )
    monkeypatch.setattr(brand_style_samples, "read_material", lambda *_a: material)


@pytest.mark.parametrize("missing", [(), ("photo",), ("logo",), ("logo", "photo")])
def test_a_business_that_already_creates_is_told_what_it_lacks(
    monkeypatch: pytest.MonkeyPatch, missing: tuple[str, ...]
) -> None:
    brand, _, conn = _business()
    _material(monkeypatch, *missing)
    assert invite.invite_missing(TENANT_C, brand) is None  # nothing created yet
    _approved_post(TENANT_C, brand, conn)
    assert invite.invite_missing(TENANT_C, brand) == missing


def test_the_real_material_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    brand, _, conn = _business()
    _approved_post(TENANT_C, brand, conn)
    assert invite.invite_missing(TENANT_C, brand) == ("logo", "photo")


def test_a_brand_with_a_style_or_a_round_sees_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    from packages.api.tests import test_brand_style_rounds_db as rounds_db

    asked_already = rounds_db.brand.__wrapped__()  # a brand with logo and products
    rounds_db._ask(asked_already)
    try:
        _, _, conn = _business(rounds_db.TENANT)
        _approved_post(rounds_db.TENANT, asked_already, conn)
        assert invite.invite_missing(rounds_db.TENANT, asked_already) is None
    finally:
        rounds_db._no_jobs_left.__wrapped__()  # a leftover job keeps a later round «pending»

    brand, _, conn = _business()
    _material(monkeypatch)
    _approved_post(TENANT_C, brand, conn)
    monkeypatch.setattr(brand_style, "active_style", lambda **_kw: object())  # a loaded style
    assert invite.invite_missing(TENANT_C, brand) is None


def test_closing_holds_for_the_brand_and_survives_other_saves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brand, user, conn = _business()
    second, _, _ = _business()
    _material(monkeypatch)
    for one in (brand, second):
        _approved_post(TENANT_C, one, conn)
    invite.close_invite(TENANT_C, brand)
    invite.close_invite(TENANT_C, brand)
    BrandKitStore().save_details(
        tenant_id=TENANT_C, brand_id=brand, user_id=user, documents={"connect": {}}
    )
    assert invite.invite_missing(TENANT_C, brand) is None
    assert invite.invite_missing(TENANT_C, second) == ()


def test_another_business_neither_reads_nor_closes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    brand, _, conn = _business()
    theirs, _, _ = _business(TENANT_D)
    _material(monkeypatch)
    _approved_post(TENANT_C, brand, conn)
    assert invite.invite_missing(TENANT_D, brand) is None  # RLS: not theirs to see
    invite.close_invite(TENANT_D, theirs)
    assert invite.invite_missing(TENANT_C, brand) == ()


def test_what_waits_or_is_scheduled_stays_as_it_was(monkeypatch: pytest.MonkeyPatch) -> None:
    brand, user, conn = _business()
    _material(monkeypatch)
    post = _approved_post(TENANT_C, brand, conn)
    _planner().schedule(
        tenant_id=TENANT_C,
        brand_id=brand,
        post_id=post,
        connection_id=conn,
        scheduled_at=datetime.now(UTC) + timedelta(days=2),
        scheduled_tz="America/Caracas",
        user_id=user,
    )

    def state() -> list[list[Any]]:
        tables = ("content_drafts", "image_assets", "calendar_events")
        with tenant_session(TENANT_C) as session:
            return [
                session.execute(text(f"SELECT * FROM {t} ORDER BY id")).all()  # noqa: S608
                for t in tables
            ]

    before = state()
    assert invite.invite_missing(TENANT_C, brand) == ()
    invite.close_invite(TENANT_C, brand)
    assert state() == before


def test_with_the_switch_off_there_is_no_query(monkeypatch: pytest.MonkeyPatch) -> None:
    brand, _, conn = _business()
    _approved_post(TENANT_C, brand, conn)
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    seen: list[str] = []

    def note(_c, _cur, statement, *_a) -> None:  # noqa: ANN001
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    try:
        assert invite.invite_missing(TENANT_C, brand) is None
    finally:
        event.remove(Engine, "before_cursor_execute", note)
    assert seen == []


def test_a_catalogue_photo_counts_without_a_cutout(monkeypatch: pytest.MonkeyPatch) -> None:
    from packages.api.tests import test_brand_style_rounds_db as rounds_db

    brand = rounds_db.brand.__wrapped__()  # logo and products, nothing asked for
    material = brand_style_samples.read_material(rounds_db.TENANT, brand)
    assert material.photos and not any(photo.cut for photo in material.photos)
    _, _, conn = _business(rounds_db.TENANT)
    _approved_post(rounds_db.TENANT, brand, conn)
    assert invite.invite_missing(rounds_db.TENANT, brand) == ()
