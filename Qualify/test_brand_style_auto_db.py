"""`db`-marked (m-25042552): the triggers of the first round against the test Postgres. The logo
and the cutout arriving at once, or either one twice, end in one round with one job."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative import brand_style_samples as samples
from qualify_api.creative.worker.store import PostgresQueueStore
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from packages.api.tests import test_brand_style_rounds_db as rounds_db

from . import brand_style_auto as auto
from . import brand_style_choice_provider as provider

pytestmark = pytest.mark.db

TENANT = rounds_db.TENANT
AXES = ("formal_casual", "sober_enthusiastic", "technical_plain", "brief_elaborate")
brand = rounds_db.brand
_no_jobs_left = rounds_db._no_jobs_left


@pytest.fixture(autouse=True)
def _reviewed_photo(monkeypatch: pytest.MonkeyPatch, brand: UUID) -> Iterator[None]:
    """The switch on and the first photo with its approved cutout. The jobs leave the queue
    afterwards."""
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    monkeypatch.setattr(provider, "default_brand_id", lambda _tenant: brand)
    with tenant_session(TENANT) as session:  # a kit as «Tu marca» writes it
        session.execute(
            text("UPDATE brand_kits SET tone_axes = :axes WHERE brand_id = :b"),
            {"axes": json.dumps(dict.fromkeys(AXES, 50)), "b": brand},
        )
    media = samples.read_material(TENANT, brand).photos[0].media_id
    rounds_db._cutout(brand, UUID(media), "approved")
    yield
    with tenant_session(TENANT) as session:
        session.execute(text("UPDATE creative_jobs SET status = 'cancelled'"))
    PostgresQueueStore().recover(now=datetime.now(UTC) + timedelta(hours=1), tenant_ids=(TENANT,))


def _count(table: str, brand: UUID) -> int:
    with tenant_session(TENANT) as session:
        return session.execute(
            text(f"SELECT count(*) FROM {table} WHERE brand_id = :b"),  # noqa: S608
            {"b": brand},
        ).scalar_one()


def _at_once(*calls: Callable[[], Any]) -> None:
    ready = threading.Barrier(len(calls))

    def run(call: Callable[[], Any]) -> None:
        ready.wait()
        call()

    with ThreadPoolExecutor(len(calls)) as pool:
        for one in [pool.submit(run, call) for call in calls]:
            one.result()


def _logo(brand: UUID) -> None:
    auto.after_logo_save(TENANT, brand, "")


def _cutout(brand: UUID) -> None:
    auto.after_cutout_approved(TENANT, brand)


@pytest.mark.parametrize(
    "pair", [(_logo, _logo), (_cutout, _cutout), (_logo, _cutout)], ids=["logo", "cut", "both"]
)
def test_two_at_once_end_in_one_round(
    brand: UUID, pair: tuple[Callable[[UUID], None], ...]
) -> None:
    _at_once(*(lambda call=call: call(brand) for call in pair))
    assert _count("brand_style_rounds", brand) == 1
    with tenant_session(TENANT) as session:
        jobs = session.execute(
            text(
                "SELECT count(*) FROM creative_jobs j JOIN brand_style_rounds r "
                "ON r.id = j.brand_style_round_id WHERE r.brand_id = :b"
            ),
            {"b": brand},
        ).scalar_one()
    assert jobs == 1


def test_the_page_says_the_logo_changed_only_while_nothing_is_chosen(brand: UUID) -> None:
    _cutout(brand)
    assert provider.load_screen(TENANT).logo_changed is False
    with tenant_session(TENANT) as session:
        session.execute(
            text("UPDATE brand_kits SET logo_asset_key = :logo WHERE brand_id = :b"),
            {"logo": f"t/{TENANT}/uploads/other-{brand}.png", "b": brand},
        )
    assert provider.load_screen(TENANT).logo_changed is True
    assert provider.load_screen(TENANT, card=True).logo_changed is False
    assert _count("brand_style_rounds", brand) == 1
