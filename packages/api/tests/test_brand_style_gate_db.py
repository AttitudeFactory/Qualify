"""m-25195547 against Postgres: what blocks «elige cómo se verá tu marca», row by row of the
spec's states, and that a direct call to the server writes nothing."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from packages.api.tests import test_brand_style_rounds_db as rounds_db
from packages.api.tests.test_brand_style_rounds_db import OTHER, TENANT, Stand, _ask, _brand
from packages.api.tests.test_planner_monthly_post_job import MOTHERS_DAY
from qualify_creative.enums import ContentKind
from qualify_shared.db.session import tenant_session
from sqlalchemy import Engine, event, text

from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_gate as gate
from qualify_api.creative.composition import production_content_service
from qualify_api.planner.monthly_post_job import TemplateProduct, event_brief

pytestmark = pytest.mark.db

brand = rounds_db.brand  # the fixture: a business with its logo and two products
_no_jobs_left = rounds_db._no_jobs_left  # leftover jobs keep a later round «pending»

GATED = (ContentKind.STATIC_FLYER, ContentKind.CAROUSEL, ContentKind.TEMPLATE)


@pytest.fixture(autouse=True)
def switch_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")


def _options(brand_id: UUID, tenant: UUID = TENANT) -> int:
    return gate.options_to_choose(tenant, brand_id)


def _round(brand_id: UUID, *, count: int = 4) -> list[UUID]:
    """One round asked for and worked by the real worker; 0 options: it fails."""
    stand = Stand()
    stand.claude.answer = stand.claude.answer[:count]
    done = stand.work(_ask(brand_id))
    return [a.version_id for a in done.accepted]


def _brief(brand_id: UUID, kind: ContentKind):  # noqa: ANN202
    product = TemplateProduct("Pan de queso", ("t/x/uploads/pan.jpg",))
    return event_brief(brand_id, MOTHERS_DAY, kind, product=product)


def _rows() -> dict[str, int]:
    tables = (
        "content_briefs",
        "content_drafts",
        "creation_charges",
        "creative_jobs",
        "creative_angle_sets",
    )
    with tenant_session(TENANT) as session:
        return {
            t: session.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()  # noqa: S608
            for t in tables
        }


@pytest.fixture
def queries() -> Iterator[list[str]]:
    seen: list[str] = []

    def note(_conn, _cursor, statement, *_args) -> None:  # noqa: ANN001
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    yield seen
    event.remove(Engine, "before_cursor_execute", note)


def test_nothing_blocks_without_an_option(brand: UUID) -> None:
    assert _options(brand) == 0  # nothing asked for, or no logo and no photo
    stand = Stand()
    asked = _ask(brand)
    assert _options(brand) == 0  # preparing the first one
    stand.claude.answer = []
    stand.work(asked)
    assert _options(brand) == 0  # failed, with nothing to choose


@pytest.mark.parametrize("count", [1, 4])
def test_ready_options_block_and_stay_blocking_over_later_rounds(brand: UUID, count: int) -> None:
    made = _round(brand, count=count)
    assert len(made) == count == _options(brand)
    later = Stand()
    asked = _ask(brand)
    assert _options(brand) == count  # another round on its way
    later.claude.answer = []
    later.work(asked)
    assert _options(brand) == count  # and failed


def test_with_no_rounds_left_the_last_options_still_block(brand: UUID) -> None:
    from qualify_api.creative import brand_style_rounds as br

    for _ in range(br.FREE_ROUNDS):
        _round(brand)
    with pytest.raises(br.NoRoundsLeft):
        _ask(brand)
    assert _options(brand) == 4  # only the newest round's, none marked


def test_the_marked_ones_of_earlier_rounds_count_too(brand: UUID) -> None:
    first = _round(brand)
    brand_style.set_favorite(
        tenant_id=TENANT, brand_id=brand, version_id=first[0], favorite=True, user_id=None
    )
    _round(brand)
    assert _options(brand) == 5


def test_a_chosen_style_ends_the_wait(brand: UUID) -> None:
    made = _round(brand)
    brand_style.activate(
        tenant_id=TENANT,
        brand_id=brand,
        version_id=made[0],
        kind="choose",
        request_key=uuid4().hex,
        actor_user_id=None,
    )
    assert _options(brand) == 0


def test_options_whose_images_are_gone_count_as_none(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    _round(brand)
    monkeypatch.setattr(brand_style, "choosable", lambda **_kw: set())
    assert _options(brand) == 0


def test_choosable_leaves_out_what_is_not_there(brand: UUID) -> None:
    made = _round(brand)
    asked = [*made, uuid4()]
    kept = brand_style.choosable(tenant_id=TENANT, brand_id=brand, version_ids=asked)
    assert kept == set(made)
    other = _brand()
    assert not brand_style.choosable(tenant_id=TENANT, brand_id=other, version_ids=made)


def test_another_brand_and_another_business_are_free(brand: UUID) -> None:
    _round(brand)
    assert _options(_brand()) == 0
    assert _options(_brand(OTHER), OTHER) == 0
    assert _options(brand, OTHER) == 0  # RLS: not theirs to see


def test_an_unreadable_state_blocks_nothing_and_is_logged(
    brand: UUID, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _round(brand)

    def down(**_kw: object) -> None:
        raise RuntimeError("database down")

    monkeypatch.setattr(brand_style, "active_style", down)
    with caplog.at_level(logging.WARNING, logger=gate.__name__):
        assert _options(brand) == 0
        gate.require_style_choice(TENANT, brand)
    assert "brand_style_gate.not_read" in caplog.text


def test_with_the_switch_off_nothing_is_blocked_or_queried(
    brand: UUID, monkeypatch: pytest.MonkeyPatch, queries: list[str]
) -> None:
    _round(brand)
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    queries.clear()
    assert _options(brand) == 0
    gate.require_style_choice(TENANT, brand)
    assert queries == []


@pytest.mark.parametrize("kind", GATED)
def test_a_direct_call_is_refused_with_nothing_written(brand: UUID, kind: ContentKind) -> None:
    _round(brand)
    before = _rows()
    with pytest.raises(gate.StyleChoiceRequired) as refused:
        production_content_service().create_draft(
            tenant_id=TENANT, brand_id=brand, brief=_brief(brand, kind), user_id=uuid4()
        )
    assert refused.value.options == 4
    assert _rows() == before


def test_the_angles_are_refused_before_anything_is_saved_or_paid(brand: UUID) -> None:
    from Qualify.variations_provider import _service

    _round(brand)
    before = _rows()
    with pytest.raises(gate.StyleChoiceRequired):
        _service().create_set(
            tenant_id=TENANT,
            brand_id=brand,
            user_id=uuid4(),
            product_id=uuid4(),
            preset_key="whatever",
        )
    assert _rows() == before


def test_the_month_card_says_it_waits_only_for_what_takes_the_design(brand: UUID) -> None:
    from Qualify.monthly_post_provider import style_waits

    from qualify_api.planner.monthly_post import MonthlyPostSetting

    _round(brand)

    def waits(kind: ContentKind, enabled: bool = True) -> bool:
        return style_waits(TENANT, str(brand), MonthlyPostSetting(enabled=enabled, kind=kind))

    assert waits(ContentKind.STATIC_FLYER) and waits(ContentKind.CAROUSEL)
    assert not waits(ContentKind.CLIP)
    assert not waits(ContentKind.STATIC_FLYER, enabled=False)


def test_a_read_that_fails_in_the_database_does_not_stop_a_queued_creation(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Production's mode: the draft, its charge and its job are one transaction, and the
    rule is read inside it."""
    from packages.api.tests import test_content_service as base
    from qualify_creative.pricing import JsonPricingTable
    from qualify_creative.router import CreativeRouter

    from qualify_api.creative.composition import DbBrandKitReader, DbVoiceProfileReader
    from qualify_api.creative.queue_dispatch import QueueDispatcher
    from qualify_api.creative.service import ContentService

    monkeypatch.setattr(base, "DB_TENANT", uuid4())
    tenant, brand_id, user = base.seed_db_tenant()
    pricing = JsonPricingTable("v1")
    service = ContentService(
        router=CreativeRouter(
            {"anthropic": base.FakeCopyAdapter()}, pricing, base.StaticKeyResolver()
        ),
        pricing=pricing,
        credentials=base.StaticKeyResolver(),
        brand_service=DbBrandKitReader(),
        voice_service=DbVoiceProfileReader(),
    )
    service.dispatcher = QueueDispatcher(service._repo, pricing_version=pricing.version)

    def broken(**_kw: object) -> None:
        with tenant_session(tenant) as session:
            session.execute(text("SELECT 1 / 0"))

    monkeypatch.setattr(brand_style, "active_style", broken)
    with caplog.at_level(logging.WARNING, logger=gate.__name__):
        draft = service.create_draft(
            tenant_id=tenant,
            brand_id=brand_id,
            user_id=user,
            brief=base.make_brief(brand_id=brand_id),
        )
    assert "brand_style_gate.not_read" in caplog.text
    with tenant_session(tenant) as session:
        queued = session.execute(
            text("SELECT count(*) FROM creative_jobs WHERE draft_id = :d"), {"d": draft}
        ).scalar_one()
    assert queued == 1
