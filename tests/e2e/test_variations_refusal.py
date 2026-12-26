"""A refused or failed action of «Variaciones» on a phone: the reason is brought into view
(it sits at the top of the page, far above the button). m-25384385: «Aprobar» on a tile
whose image changed elsewhere. m-25389576: a failed «Generar los ángulos», and «Intentar
de nuevo» on a failed group. Sets and pieces are seeded straight in the local database: no
image model, no object is written, and the angles call has no way to reach Claude.
"""

from __future__ import annotations

import os
import re
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from .conftest import expect

_REASON = "La imagen cambió desde que la abriste. Mírala y apruébala de nuevo."
_NOT_SAVED = "No pudimos guardar tus ideas. Inténtalo de nuevo."
#: with no key (or, in the harness's app, a closed port) this is how the call ends
_NO_IDEAS = re.compile("^No pudimos preparar tus ideas")
_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
#: The harness's app cannot reach Claude (`stubs/sitecustomize.py`); an app started by
#: hand has to declare it has no key, so a tap here never pays for a call.
_no_paid_call = pytest.mark.skipif(
    bool(os.environ.get("QUALIFY_E2E_BASE_URL"))
    and os.environ.get("QUALIFY_E2E_NO_ANTHROPIC") != "1",
    reason="the app given may have a key: start it without one and set QUALIFY_E2E_NO_ANTHROPIC=1",
)


def _shot(page, name: str) -> None:  # noqa: ANN001
    if _SHOTS:
        page.screenshot(path=str(Path(_SHOTS) / f"{name}-375.png"))


def _seed_product(tenant_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    """One catalog product with no photos; (brand, product)."""
    from qualify_api.catalog.service import CatalogService
    from qualify_api.creative.media import LocalMediaStore
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
    product_id = CatalogService(store=LocalMediaStore(Path("uploaded_files"))).create_product(
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=None,
        name="Arepa de queso",
        description="",
        category="",
    )
    return brand_id, product_id


def _seed_ideas(
    tenant_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[uuid.UUID, uuid.UUID, tuple[uuid.UUID, ...]]:
    """A group of three ideas for that product; (brand, set, angles)."""
    from qualify_api.creative.angle_sets import AngleSetWrite, PostgresAngleSetRepository
    from qualify_creative.angles import CreativeAngle

    brand_id, product_id = _seed_product(tenant_id)
    repo = PostgresAngleSetRepository()
    set_id = repo.insert_set(
        AngleSetWrite(
            tenant_id=tenant_id,
            brand_id=brand_id,
            product_id=product_id,
            preset_key="escena_producto",
            requested_count=3,
            product_name="Arepa de queso",
            price_label="",
            price_missing=True,
            created_by=user_id,
        )
    )
    angle_ids = repo.insert_angles(
        tenant_id=tenant_id,
        set_id=set_id,
        angles=[
            CreativeAngle(position=n, title=f"Idea {n}", scene="Mesa de madera") for n in (1, 2, 3)
        ],
    )
    return brand_id, set_id, angle_ids


def _set_statuses(tenant_id: uuid.UUID) -> list[str]:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant_id) as session:
        rows = session.execute(text("SELECT status FROM creative_angle_sets ORDER BY created_at"))
        return list(rows.scalars())


def _seed(tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[uuid.UUID]:
    """A set of three angles whose composed pieces wait for review; their drafts."""
    from qualify_api.creative import models as orm
    from qualify_api.creative.angle_sets import (
        ANGLE_QUEUED,
        SET_COMPLETED,
        PostgresAngleSetRepository,
    )
    from qualify_api.creative.media import MediaWrite
    from qualify_api.creative.service import PostgresContentRepository, VariantWrite, _brief_row
    from qualify_creative.enums import BriefObjective, ContentKind, ImageRoute
    from qualify_creative.schemas import ContentBrief
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    brand_id, set_id, angle_ids = _seed_ideas(tenant_id, user_id)
    repo = PostgresAngleSetRepository()
    drafts = []
    for angle_id in angle_ids:
        draft_id = uuid.uuid4()
        brief = ContentBrief(
            brand_id=brand_id,
            objective=BriefObjective.SALE,
            topic="Arepa de queso",
            image_route=ImageRoute.TEMPLATE_ONLY,
            kind=ContentKind.STATIC_FLYER,
            format=ContentKind.STATIC_FLYER.default_format,
        )
        with tenant_session(tenant_id) as session:
            row = _brief_row(tenant_id, user_id, brief)
            session.add(row)
            session.flush()
            session.execute(
                text(
                    "INSERT INTO content_drafts (id, tenant_id, brief_id, brand_id, status)"
                    " VALUES (:d, :t, :brief, :b, 'drafting')"
                ),
                {"d": draft_id, "t": tenant_id, "brief": row.id, "b": brand_id},
            )
        key = f"t/{tenant_id}/generated/{draft_id}/r1/slide-1.jpg"
        PostgresContentRepository().finish_generation(
            tenant_id=tenant_id,
            draft_id=draft_id,
            brand_id=brand_id,
            new_status="generated",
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
            media=(
                MediaWrite(
                    position=0,
                    media_type="image",
                    media_url=key,
                    object_key=key,
                    width=1080,
                    height=1350,
                    aspect_ratio="4:5",
                    model_id="seedream-test",
                    provider="seedream",
                    params={"composer": "layer_still"},
                    content_type="image/jpeg",
                    ai_generated=True,
                    rendered_prompt="scene",
                ),
            ),
        )
        repo.update_angle(
            tenant_id=tenant_id, angle_id=angle_id, status=ANGLE_QUEUED, draft_id=draft_id
        )
        drafts.append(draft_id)
    repo.update_set(tenant_id=tenant_id, set_id=set_id, status=SET_COMPLETED)
    with tenant_session(tenant_id) as session:
        assert session.get(orm.CreativeAngleSet, set_id) is not None
    return drafts


def _change_image(tenant_id: uuid.UUID, draft_id: uuid.UUID) -> None:
    """What another tab does when it changes the words: the slide moves to a new still."""
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    with tenant_session(tenant_id) as session:
        session.execute(
            text("UPDATE image_assets SET object_key = object_key || '-v2' WHERE draft_id = :d"),
            {"d": draft_id},
        )


def test_a_changed_image_is_refused_in_sight_on_a_phone(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    page = signed_up_page
    tenant_id = page._qualify_e2e_tenant_id
    drafts = _seed(tenant_id, page._qualify_e2e_user_id)
    page.set_viewport_size({"width": 375, "height": 700})
    page.goto(f"{app_server}/create?modo=variaciones")
    page.get_by_text("Arepa de queso").first.click()
    approve = page.get_by_role("button", name=re.compile("^Aprobar$")).last
    expect(approve).to_be_visible()
    _change_image(tenant_id, drafts[-1])
    approve.scroll_into_view_if_needed()

    approve.click()

    expect(page.get_by_text(_REASON)).to_be_in_viewport()
    with tenant_session(tenant_id) as session:
        status = session.scalar(
            text("SELECT status FROM content_drafts WHERE id = :d"), {"d": drafts[-1]}
        )
    assert status == "generated"


@_no_paid_call
def test_a_failed_group_is_tried_again_from_its_screen(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    from qualify_api.creative.angle_sets import SET_FAILED, PostgresAngleSetRepository

    page = signed_up_page
    tenant_id = page._qualify_e2e_tenant_id
    # ideas stored and then not marked ready: a failed group that keeps its row on the list
    _, set_id, _ = _seed_ideas(tenant_id, page._qualify_e2e_user_id)
    PostgresAngleSetRepository().update_set(
        tenant_id=tenant_id,
        set_id=set_id,
        status=SET_FAILED,
        failure_reason="provider_error",
        failure_detail=_NOT_SAVED,
    )
    page.set_viewport_size({"width": 375, "height": 700})
    page.goto(f"{app_server}/create?modo=variaciones")
    page.get_by_text("Arepa de queso").first.click()
    expect(page.get_by_text(_NOT_SAVED)).to_be_visible()
    retry = page.get_by_role("button", name="Intentar de nuevo")
    expect(retry).to_be_visible()
    assert retry.bounding_box()["height"] >= 44
    _shot(page, "variaciones-grupo-fallido")

    retry.click()

    expect(page.get_by_text(_NO_IDEAS)).to_be_in_viewport(timeout=60_000)
    assert _set_statuses(tenant_id) == ["failed", "failed"]  # creation ran once more


@_no_paid_call
def test_a_failed_generation_is_said_in_sight_on_a_phone(app_server: str, signed_up_page) -> None:  # noqa: ANN001
    page = signed_up_page
    tenant_id = page._qualify_e2e_tenant_id
    _seed_product(tenant_id)
    page.set_viewport_size({"width": 375, "height": 700})
    page.goto(f"{app_server}/create?modo=variaciones")
    page.get_by_text("Arepa de queso").first.click()
    generate = page.get_by_role("button", name="Generar los ángulos")
    expect(generate).to_be_enabled()
    # the owner reads down to the last step, leaving the top of the screen behind
    page.get_by_text("Revisa y genera los ángulos").evaluate(
        "el => el.scrollIntoView({block: 'center'})"
    )
    intro = page.get_by_text(re.compile("^Cada idea pone el mismo producto"))
    expect(intro).not_to_be_in_viewport()

    generate.click()

    expect(page.get_by_text(_NO_IDEAS)).to_be_in_viewport(timeout=60_000)
    _shot(page, "variaciones-error-al-generar")
    assert _set_statuses(tenant_id) == ["failed"]


@_no_paid_call
@pytest.mark.skipif(
    bool(os.environ.get("QUALIFY_E2E_BASE_URL"))
    and os.environ.get("QUALIFY_BRAND_STYLE", "").strip().lower() != "on",
    reason="the app given has no QUALIFY_BRAND_STYLE=on",
)
def test_a_retry_behind_the_style_choice_brings_the_block_into_sight(
    app_server: str, signed_up_page
) -> None:  # noqa: ANN001
    from qualify_api.creative.angle_sets import SET_FAILED, PostgresAngleSetRepository

    from .conftest import OBJECTS_DIR
    from .style_fixtures import ask_round, complete_brand, finish_round, give_material

    page = signed_up_page
    tenant_id = page._qualify_e2e_tenant_id
    _, set_id, _ = _seed_ideas(tenant_id, page._qualify_e2e_user_id)
    PostgresAngleSetRepository().update_set(
        tenant_id=tenant_id,
        set_id=set_id,
        status=SET_FAILED,
        failure_reason="provider_error",
        failure_detail=_NOT_SAVED,
    )
    # styles wait for the owner's choice (m-25195547)
    give_material(tenant_id)
    complete_brand(tenant_id, page._qualify_e2e_user_id, spoken=True)
    finish_round(tenant_id, ask_round(tenant_id), OBJECTS_DIR, count=4)
    page.set_viewport_size({"width": 375, "height": 700})
    page.goto(f"{app_server}/create?modo=variaciones")
    block = page.locator("#q-style-gate").get_by_role("heading")
    expect(block).to_be_visible(timeout=20_000)
    # the earlier groups stay under the block; the failed one opens without it
    page.get_by_text("Arepa de queso").first.click()
    retry = page.get_by_role("button", name="Intentar de nuevo")
    expect(retry).to_be_visible()
    expect(block).to_have_count(0)
    retry.click()

    expect(block).to_be_in_viewport(timeout=60_000)
    _shot(page, "variaciones-reintento-bloqueado")
    expect(page.get_by_text(_NO_IDEAS)).to_have_count(0)  # never a red error
    assert _set_statuses(tenant_id) == ["failed"]  # nothing was created, nothing paid
