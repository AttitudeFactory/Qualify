"""m-25418605: the dates of pieces, variations and Canva designs on the business's clock."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from qualify_api.creative.service import DraftDetail, VersionSummary
from qualify_api.planner import composition

from . import business_time, canva_provider, creative_provider, variations_provider

BOGOTA = "America/Bogota"  # UTC-5
MONTEVIDEO = "America/Montevideo"  # UTC-3
#: 02:30 UTC on the 22nd: still the 21st in both, written three ways.
INSTANTS = (
    datetime(2026, 12, 22, 2, 30, tzinfo=UTC),
    datetime(2026, 12, 22, 11, 30, tzinfo=timezone(timedelta(hours=9))),
    datetime(2026, 12, 22, 2, 30),
)
CLOCKS = (
    (BOGOTA, "21 dic 2026, 21:30", "21/12 21:30"),
    (MONTEVIDEO, "21 dic 2026, 23:30", "21/12 23:30"),
)


def _reads(monkeypatch: pytest.MonkeyPatch, module: object, zone: str) -> list[object]:
    """`module` reads `zone`; returns one entry per read."""
    reads: list[object] = []

    def read(tenant_id: object) -> ZoneInfo:
        reads.append(tenant_id)
        return ZoneInfo(zone)

    monkeypatch.setattr(module, "business_zone", read)
    return reads


@pytest.mark.parametrize("when", INSTANTS)
@pytest.mark.parametrize(("zone", "long", "short"), CLOCKS)
def test_each_screen_dates_on_the_business_clock(
    when: datetime, zone: str, long: str, short: str
) -> None:
    info = ZoneInfo(zone)
    assert creative_provider._format_dt(when, info) == long
    assert business_time.in_zone(when, info).strftime("%d/%m %H:%M") == short


def _drafts(monkeypatch: pytest.MonkeyPatch, records: list[object]) -> None:
    service = SimpleNamespace(list_drafts=lambda **_k: records)
    monkeypatch.setattr(creative_provider, "production_content_service", lambda: service)


@pytest.mark.parametrize(("zone", "long", "short"), CLOCKS)
def test_the_drafts_list_reads_the_zone_once(
    monkeypatch: pytest.MonkeyPatch, zone: str, long: str, short: str
) -> None:
    records = [
        SimpleNamespace(
            id=uuid4(), brief_id=uuid4(), status="generated", created_at=when, failure_reason=None
        )
        for when in INSTANTS
    ]
    _drafts(monkeypatch, records)

    class _Session:
        def __enter__(self) -> _Session:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def execute(self, _query: object) -> SimpleNamespace:
            return SimpleNamespace(all=lambda: [])

    monkeypatch.setattr(creative_provider, "tenant_session", lambda _t: _Session())
    reads = _reads(monkeypatch, creative_provider, zone)
    out = creative_provider.list_drafts(uuid4(), uuid4())
    assert [vm.created_label for vm in out] == [long] * 3 and len(reads) == 1


@pytest.mark.parametrize(("zone", "long", "short"), CLOCKS)
def test_the_variation_list_reads_the_zone_once(
    monkeypatch: pytest.MonkeyPatch, zone: str, long: str, short: str
) -> None:
    records = [
        SimpleNamespace(
            id=uuid4(),
            product_name="Shawarma",
            preset_key="escena_producto",
            requested_count=3,
            status="angles_ready",
            created_at=when,
            open_count=3,
            ready_count=0,
            failed_count=0,
        )
        for when in INSTANTS
    ]
    service = SimpleNamespace(list_sets=lambda **_k: records)
    monkeypatch.setattr(variations_provider, "_service", lambda: service)
    reads = _reads(monkeypatch, variations_provider, zone)
    out = variations_provider.list_variation_sets(uuid4(), uuid4())
    assert [vm.created_label for vm in out] == [short] * 3 and len(reads) == 1


def _link(exported_at: datetime | None) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        draft_id=uuid4(),
        media_type="image",
        status="exported",
        edit_url=None,
        exported_object_key=None,
        exported_at=exported_at,
        error=None,
    )


@pytest.mark.parametrize(("zone", "long", "short"), CLOCKS)
def test_canva_reads_the_zone_once_per_load(
    monkeypatch: pytest.MonkeyPatch, zone: str, long: str, short: str
) -> None:
    links = [_link(when) for when in INSTANTS]
    service = SimpleNamespace(
        links=lambda **_k: links,
        handle_return=lambda **_k: links[0],
        pull=lambda **_k: links[1],
    )
    monkeypatch.setattr(canva_provider, "production_canva_service", lambda: service)
    reads = _reads(monkeypatch, canva_provider, zone)
    out = canva_provider.canva_links(uuid4(), uuid4())
    assert [item["exported_at"] for item in out] == [short] * 3 and len(reads) == 1
    assert canva_provider.canva_return(uuid4(), uuid4(), "jwt")["exported_at"] == short
    assert canva_provider.canva_pull(uuid4(), uuid4(), uuid4())["exported_at"] == short
    assert len(reads) == 3


def test_nothing_to_date_reads_no_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    _drafts(monkeypatch, [])
    monkeypatch.setattr(
        variations_provider, "_service", lambda: SimpleNamespace(list_sets=lambda **_k: [])
    )
    monkeypatch.setattr(
        canva_provider,
        "production_canva_service",
        lambda: SimpleNamespace(links=lambda **_k: [_link(None)]),
    )
    reads = [
        _reads(monkeypatch, module, BOGOTA)
        for module in (creative_provider, variations_provider, canva_provider)
    ]
    assert creative_provider.list_drafts(uuid4(), uuid4()) == ()
    assert variations_provider.list_variation_sets(uuid4(), uuid4()) == ()
    assert canva_provider.canva_links(uuid4(), uuid4())[0]["exported_at"] == ""
    assert reads == [[], [], []]


def test_an_unreadable_zone_is_utc_and_only_names_the_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(_tenant_id: object) -> str:
        raise RuntimeError("secret dsn")

    monkeypatch.setattr(composition, "tenant_timezone", fail)
    with caplog.at_level(logging.WARNING):
        assert business_time.business_zone(uuid4()) == ZoneInfo("UTC")
    assert "RuntimeError" in caplog.text and "secret dsn" not in caplog.text


@pytest.mark.parametrize(("zone", "long", "short"), CLOCKS)
def test_a_piece_and_its_versions_read_the_zone_once(
    monkeypatch: pytest.MonkeyPatch, zone: str, long: str, short: str
) -> None:
    versions = tuple(
        VersionSummary(
            id=uuid4(),
            revision=revision,
            created_at=when,
            status="active",
            model_id="test",
            model_revision=None,
            spent_usd=Decimal(0),
        )
        for revision, when in enumerate(INSTANTS, start=1)
    )
    detail = DraftDetail(
        id=uuid4(),
        brand_id=uuid4(),
        brief_id=uuid4(),
        status="generated",
        failure_reason=None,
        selected_variant_id=None,
        voice_profile_version=None,
        pipeline_version="test",
        requires_ai_disclosure=False,
        approved_by=None,
        approved_at=None,
        created_at=INSTANTS[0],
        variants=(),
        image=None,
        # a previous version on screen: no download or editable texts to read
        is_version_preview=True,
        versions=versions,
    )
    monkeypatch.setattr(creative_provider, "_draft_costs", lambda *_: (None, ()))
    monkeypatch.setattr(creative_provider, "_retention", lambda *_: None)
    monkeypatch.setattr(
        creative_provider, "_brief_context", lambda *_, **__: (False, "", False, False)
    )
    reads = _reads(monkeypatch, creative_provider, zone)
    vm = creative_provider._detail_to_vm(uuid4(), detail)
    assert vm.created_label == long
    assert [version.created_label for version in vm.versions] == [long] * 3
    assert len(reads) == 1
