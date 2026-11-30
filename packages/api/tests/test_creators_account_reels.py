"""An account's videos in «Descubrir cuentas nuevas», offline (RF-07a/b, m-25119467;
paid reads approved by Deivid on 2026-11-27).

Every vendor answer comes from an `httpx.MockTransport` that records each request; the
gate books in the in-memory usage store the repo-wide conftest installs. Pins:

- reels already kept are shown for 0 credits; an account read once is never paid again,
  even when it had no video;
- a read is one page, booked as `reels_list` to the business and brand, kept in
  `vendor_payloads` and cited by every stored reel;
- the business's caps stop it before any call, with the account left unread;
- two threads, two businesses: one pays, the other reads what was kept;
- one business's spend never shows in another's usage.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest

from qualify_api.creators import account_reels as ar
from qualify_api.creators.repository import MemoryCreatorPoolRepository
from qualify_api.referentes import reel_runs
from qualify_api.referentes.reel_store import MemoryReelRunStore, PublicReel
from qualify_api.vendors import scrapecreators as sc
from qualify_api.vendors import usage

NOW = datetime.now(UTC)
PATH = "/v3/tiktok/profile/videos"


def _item(n: int) -> dict[str, Any]:
    """One `aweme_list[]` item of `/v3/tiktok/profile/videos` (the fields `_tiktok_reel`
    reads). Synthetic: no real person."""
    return {
        "aweme_id": f"v{n}",
        "create_time": int((NOW - timedelta(days=n + 1)).timestamp()),
        "desc": f"video {n}",
        "statistics": {"play_count": 1000 * (n + 1), "digg_count": 50, "comment_count": 3},
        "video": {"duration": 15000},
    }


class Vendor:
    def __init__(
        self, items: int = 4, *, status: int = 200, delay: float = 0.0, more: bool = False
    ) -> None:
        self.items = items
        self.more = more
        self.status = status
        self.delay = delay
        self.requests: list[httpx.Request] = []
        self._lock = threading.Lock()

    def handler(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            self.requests.append(request)
        assert request.url.path == PATH
        if self.delay:
            threading.Event().wait(self.delay)
        if self.status != 200:
            return httpx.Response(self.status, json={"success": False})
        body: dict[str, Any] = {
            "aweme_list": [_item(n) for n in range(self.items)],
            "credits_charged": 1,
        }
        if self.more:
            body.update(max_cursor="next-page", has_more=True)
        return httpx.Response(200, json=body)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


@pytest.fixture(autouse=True)
def _api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPECREATORS_API_KEY", "test-key-not-real")


def _ledger() -> usage.InMemoryUsageStore:
    store = usage.store()
    assert isinstance(store, usage.InMemoryUsageStore)  # conftest installs it
    return store


class World:
    def __init__(self) -> None:
        self.store = MemoryReelRunStore()
        self.pool = MemoryCreatorPoolRepository()

    def business(self) -> tuple[UUID, UUID]:
        tenant, brand = uuid4(), uuid4()
        _ledger().zones[tenant] = "America/Bogota"
        return tenant, brand

    def bring(
        self, tenant: UUID, brand: UUID, vendor: Vendor, handle: str = "sabor_cucuta"
    ) -> ar.AccountReels:
        return ar.bring_account_reels(
            tenant_id=tenant,
            brand_id=brand,
            requested_by=uuid4(),
            network="tiktok",
            handle=handle,
            store=self.store,
            pool=self.pool,
            client=vendor.client(),
            clock=lambda: NOW,
        )


def _events(tenant: UUID) -> list[usage.UsageEvent]:
    return list(_ledger().of(tenant))


def test_the_cli_price_one_page_one_credit() -> None:
    assert ar.MAX_PAGES == 1 and ar.FEATURE == sc.FEATURE_REELS_LIST


def test_a_first_touch_pays_one_page_keeps_it_and_cites_it() -> None:
    world = World()
    tenant, brand = world.business()
    vendor = Vendor(items=4)
    outcome = world.bring(tenant, brand, vendor)
    assert outcome.status == "fetched" and outcome.credits == 1
    assert len(vendor.requests) == 1
    assert vendor.requests[0].url.params["handle"] == "sabor_cucuta"
    (event,) = _events(tenant)
    assert (event.brand_id, event.feature, event.credits) == (brand, sc.FEATURE_REELS_LIST, 1)
    assert {r.reel_id for r in outcome.reels} == {"v0", "v1", "v2", "v3"}
    (payload_id,) = outcome.payload_ids
    assert {r.source_payload_id for r in outcome.reels} == {payload_id}
    assert {r.parser_version for r in outcome.reels} == {sc.REEL_PARSER_VERSION}
    # kept in the global table: the stored read sees them
    assert len(ar.stored(world.store, tenant, "tiktok", "sabor_cucuta", now=NOW)) == 4
    state = world.store.account(tenant, "tiktok", "sabor_cucuta")
    assert state is not None and state.page1_at is not None and state.credits_total == 1
    assert state.refresh_lock_until is None  # the lock is released


def test_reels_kept_are_shown_for_free_to_every_business() -> None:
    world = World()
    tenant, brand = world.business()
    world.bring(tenant, brand, Vendor())
    other, other_brand = world.business()
    vendor = Vendor()
    again = world.bring(other, other_brand, vendor)
    assert again.status == "stored" and again.credits == 0 and len(again.reels) == 4
    assert vendor.requests == [] and _events(other) == []


def test_an_account_without_videos_is_read_once() -> None:
    world = World()
    tenant, brand = world.business()
    first = world.bring(tenant, brand, Vendor(items=0))
    assert first.status == "empty" and first.credits == 1
    vendor = Vendor(items=0)
    second = world.bring(tenant, brand, vendor)
    assert second.status == "empty" and vendor.requests == []
    assert len(_events(tenant)) == 1


def test_a_missing_account_is_read_once_and_a_failure_can_be_tried_again() -> None:
    world = World()
    tenant, brand = world.business()
    assert world.bring(tenant, brand, Vendor(status=404), "nadie").status == "empty"
    vendor = Vendor()
    assert world.bring(tenant, brand, vendor, "nadie").status == "empty"
    assert vendor.requests == []
    failed = world.bring(tenant, brand, Vendor(status=500), "falla")
    assert failed.status == "error"
    retried = world.bring(tenant, brand, Vendor(), "falla")
    assert retried.status == "fetched"


def _spend(tenant: UUID, credits: int, at: datetime = NOW) -> None:
    event = usage.UsageEvent(
        tenant,
        None,
        usage.SCRAPECREATORS,
        sc.FEATURE_REELS_LIST,
        credits,
        usage.usd_per_credit() * credits,
        usage.PRICING_TABLE_VERSION,
        f"k:{uuid4()}",
        created_at=at,
    )
    assert _ledger().book(event, capped=False) is None


def test_the_business_daily_cap_stops_it_before_any_call() -> None:
    world = World()
    tenant, brand = world.business()
    _spend(tenant, usage.DAILY_CAP)
    vendor = Vendor()
    outcome = world.bring(tenant, brand, vendor)
    assert outcome.status == "daily_cap" and vendor.requests == []
    # the account stays unread and unlocked: another business may still bring it
    state = world.store.account(tenant, "tiktok", "sabor_cucuta")
    assert state is None or (state.page1_at is None and state.refresh_lock_until is None)
    other, other_brand = world.business()
    assert world.bring(other, other_brand, Vendor()).status == "fetched"


def test_the_business_monthly_cap_stops_it_too() -> None:
    world = World()
    tenant, brand = world.business()
    earlier = NOW - timedelta(days=2)
    if (
        earlier.astimezone(ZoneInfo("America/Bogota")).month
        != NOW.astimezone(ZoneInfo("America/Bogota")).month
    ):
        pytest.skip("too early in the month to spend on another day of it")
    _spend(tenant, usage.MONTHLY_CAP, at=earlier)
    vendor = Vendor()
    assert world.bring(tenant, brand, vendor).status == "monthly_cap"
    assert vendor.requests == []


def test_two_taps_at_once_pay_once() -> None:
    world = World()
    tenant, brand = world.business()
    other, other_brand = world.business()
    vendor = Vendor(delay=0.2)
    results: list[ar.AccountReels] = []

    def tap(t: UUID, b: UUID) -> None:
        results.append(world.bring(t, b, vendor))

    threads = [
        threading.Thread(target=tap, args=(tenant, brand)),
        threading.Thread(target=tap, args=(tenant, brand)),
        threading.Thread(target=tap, args=(other, other_brand)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(vendor.requests) == 1
    assert sorted(r.status for r in results) == ["fetched", "stored", "stored"]
    assert len(_events(tenant)) + len(_events(other)) == 1


def test_a_paid_page_that_cannot_be_kept_is_never_paid_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = World()
    tenant, brand = world.business()

    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("postgres down")

    monkeypatch.setattr(world.store, "upsert_reels", broken)
    first = world.bring(tenant, brand, Vendor())
    assert first.status == "error" and first.credits == 1
    state = world.store.account(tenant, "tiktok", "sabor_cucuta")
    assert state is not None and state.page1_at is not None
    assert state.refresh_lock_until is None
    vendor = Vendor()
    assert world.bring(tenant, brand, vendor).status == "empty"
    assert vendor.requests == [] and len(_events(tenant)) == 1


def test_the_whole_page_is_kept_and_the_runs_reuse_it() -> None:
    """Deivid, 2026-11-27: what a tap paid is reused by the reels runs (the weekly run, «Ver
    sus reels ahora») of an account followed meanwhile — under the runs' own freshness rule
    (`reel_runs._refresh_need`: a walk under 72 h that covers the run's days)."""
    world = World()
    tenant, brand = world.business()
    # the account's whole list fits the page (no next cursor): it covers any window
    outcome = world.bring(tenant, brand, Vendor(items=30))
    assert len(outcome.reels) == 30  # every reel of the page is kept, none trimmed
    state = world.store.account(tenant, "tiktok", "sabor_cucuta")
    assert state is not None and state.covered_days == ar.SHOWN_DAYS
    assert reel_runs._refresh_need(state, 30, NOW) is None  # the weekly run reads nothing
    assert reel_runs._refresh_need(state, 90, NOW) is None
    later = NOW + reel_runs.FULL_WALK_TTL
    assert reel_runs._refresh_need(state, 30, later) == "full"  # past the rule: as always


def test_a_page_with_more_covers_only_back_to_its_oldest_reel() -> None:
    world = World()
    tenant, brand = world.business()
    world.bring(tenant, brand, Vendor(items=4, more=True))
    state = world.store.account(tenant, "tiktok", "sabor_cucuta")
    assert state is not None and state.covered_days == 4
    # a 30-day run still walks it (the page does not cover its days)
    assert reel_runs._refresh_need(state, 30, NOW) == "full"


def test_a_pinned_old_post_never_claims_more_days() -> None:
    """A pinned post leads a page whatever its date: the coverage is the LAST item's, the
    runs' own cut — never the oldest stamp."""
    page = sc.ReelPage(
        path=PATH,
        params={"handle": "x"},
        payload={},
        reels=[],
        next_cursor="next",
        stamps=(
            int((NOW - timedelta(days=700)).timestamp()),  # pinned, two years old
            int((NOW - timedelta(days=1)).timestamp()),
            int((NOW - timedelta(days=10)).timestamp()),
        ),
    )
    assert ar.covered_days([page], NOW) == 10
    assert ar.covered_days([sc.ReelPage(PATH, {}, {}, [], "next", ())], NOW) == 0
    assert ar.covered_days([sc.ReelPage(PATH, {}, {}, [], None, ())], NOW) == ar.SHOWN_DAYS


def test_a_read_held_by_another_process_is_busy_and_pays_nothing() -> None:
    world = World()
    tenant, brand = world.business()
    assert world.store.try_lock_account(
        tenant, "tiktok", "sabor_cucuta", now=NOW, until=NOW + timedelta(minutes=1)
    )
    vendor = Vendor()
    assert world.bring(tenant, brand, vendor).status == "busy"
    assert vendor.requests == [] and _events(tenant) == []


def test_needs_the_owner_and_a_known_network() -> None:
    world = World()
    tenant, brand = world.business()
    for kwargs in ({"requested_by": None}, {"network": "youtube"}, {"handle": "  "}):
        args: dict[str, Any] = {
            "tenant_id": tenant,
            "brand_id": brand,
            "requested_by": uuid4(),
            "network": "tiktok",
            "handle": "x",
            "store": world.store,
            "pool": world.pool,
            "client": Vendor().client(),
        }
        args.update(kwargs)
        with pytest.raises(ValueError):
            ar.bring_account_reels(**args)


def test_stored_reels_older_than_a_year_are_not_shown() -> None:
    world = World()
    tenant, _ = world.business()
    world.store.upsert_reels(
        tenant,
        [
            PublicReel(
                network="tiktok",
                reel_id="old",
                handle="viejo",
                taken_at=NOW - timedelta(days=400),
                metrics_at=NOW,
                parser_version=1,
            )
        ],
    )
    assert ar.stored(world.store, tenant, "tiktok", "viejo", now=NOW) == []
