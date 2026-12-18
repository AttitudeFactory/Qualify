"""«Descubrir cuentas nuevas» on «Ideas para tus reels» (RF-07a m-25119467, RF-07b
m-25119482; Deivid's flow of 2026-11-27): the filters' panel, «Listo», and the screen's
view of new accounts — over the real backend rules, offline.

The shared pool, the labels and the stored reels are the backend's in-memory twins; usage
is booked in the in-memory ledger the repo-wide conftest installs; the only vendor is an
`httpx.MockTransport` that records every request. No test reaches ScrapeCreators or
Anthropic. Pins:

- the panel holds the filters only; «Listo» turns the screen into reel cards of the
  accounts the business does not follow, one per account, in the view's order;
- kept reels are free; «Listo» brings at most 12 accounts, 1 read each, paid once per
  account — another business reuses what one paid;
- the business's cap stops the bringing and keeps what is on screen; a failed read is not
  shown; leaving stops it;
- «Seguir como inspiración / competidor» on a card labels the account with the owner's id
  and the card leaves (never «detractor», never for another business);
- «Lugar» (Tu país / Locales) filters the view; RF-07b's paid search joins the view.
"""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from qualify_api.creators import discover_paid as paid
from qualify_api.creators.discover_accounts import (
    DiscoveredAccount,
    MemoryDiscoverStore,
)
from qualify_api.creators.repository import MemoryCreatorPoolRepository
from qualify_api.referentes.reel_store import MemoryReelRunStore, PublicReel
from qualify_api.referentes.repository import MemoryReferentesRepository
from qualify_api.vendors import usage

from . import discover_accounts_provider as provider
from . import discover_accounts_view as view
from . import discover_accounts_vm as vm

TENANT_A = UUID("a0000000-0000-4000-8000-0000000000a1")
TENANT_B = UUID("b0000000-0000-4000-8000-0000000000b2")
USER_A = UUID("c0000000-0000-4000-8000-0000000000c1")
USER_B = UUID("c0000000-0000-4000-8000-0000000000c2")


def _video(handle: str) -> dict[str, Any]:
    """One `search_item_list[]` item of `/v1/tiktok/search/keyword` (the shape the backend
    tests use). Synthetic handles: no real person."""
    return {
        "aweme_info": {
            "aweme_id": f"v-{handle}",
            "region": "CO",
            "author": {"unique_id": handle, "nickname": handle.title(), "follower_count": 9000},
            "statistics": {"play_count": 4000, "digg_count": 200, "comment_count": 10},
        }
    }


REELS_PATH = "/v3/tiktok/profile/videos"


class Vendor:
    """The keyword search (five new accounts per answer) and an account's reels list
    (`reels` items, or `reels_status`); every request recorded, each kind apart."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.reel_requests: list[httpx.Request] = []
        self.reels = 3
        self.reels_status = 200
        #: what each brought reel says (round 10: a candidate shows only if they name the
        #: rubro)
        self.caption = "arepa rellena #comida"
        self._lock = threading.Lock()

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == REELS_PATH:
            with self._lock:
                self.reel_requests.append(request)
            if self.reels_status != 200:
                return httpx.Response(self.reels_status, json={"success": False})
            now = int(datetime.now(UTC).timestamp())
            handle = request.url.params["handle"]
            items = [
                {
                    "aweme_id": f"{handle}-traido{i}",
                    "create_time": now - (i + 1) * 86_400,
                    "desc": self.caption,
                    "statistics": {"play_count": 900 * (i + 1), "digg_count": 9},
                    "video": {"duration": 12_000},
                }
                for i in range(self.reels)
            ]
            return httpx.Response(200, json={"aweme_list": items, "credits_charged": 1})
        with self._lock:
            self.requests.append(request)
        assert request.url.path == paid.PATH
        body = {
            "success": True,
            "search_item_list": [_video(f"nueva{i}") for i in range(5)],
            "credits_charged": 1,
        }
        return httpx.Response(200, json=body)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


def _ledger() -> usage.InMemoryUsageStore:
    store = usage.store()
    assert isinstance(store, usage.InMemoryUsageStore)  # the repo-wide conftest's
    return store


class World:
    """Two businesses over one shared pool."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.labels = MemoryReferentesRepository()
        self.discover = MemoryDiscoverStore(labels_repo=self.labels)
        self.pool = paid.MemoryPaidSearchPool(MemoryCreatorPoolRepository(), self.discover)
        self.vendor = Vendor()
        self.brands = {TENANT_A: uuid4(), TENANT_B: uuid4()}
        for tenant, brand in self.brands.items():
            self.labels.add_brand(tenant_id=tenant, brand_id=brand)
            self.discover.brands[brand] = tenant
            _ledger().zones[tenant] = "America/Bogota"
        monkeypatch.setenv("SCRAPECREATORS_API_KEY", "test-key-not-real")
        monkeypatch.setattr(provider, "discover_store", lambda: self.discover)
        monkeypatch.setattr(provider, "labels_repository", lambda: self.labels)
        monkeypatch.setattr(provider, "paid_pool", lambda tenant: self.pool)
        monkeypatch.setattr(provider, "http_client", self.vendor.client)
        monkeypatch.setattr(
            provider,
            "load_connect",
            lambda tenant, brand: {"sector": "food_drink", "city": "Cúcuta", "country_code": "CO"},
        )
        monkeypatch.setattr(view, "default_brand_id", lambda tenant: self.brands.get(tenant))
        self.city = "Cúcuta"
        self.sector = "food_drink"
        monkeypatch.setattr(provider, "load_country", lambda tenant: "CO")
        monkeypatch.setattr(
            provider,
            "load_connect",
            lambda tenant, brand: {"sector": self.sector, "city": self.city},
        )
        self.reels = MemoryReelRunStore()
        monkeypatch.setattr(provider, "reel_store", lambda: self.reels)
        # RF-07a: the review of a followed account is the RF-05 read, queued in this store
        from qualify_api.referentes import reel_runs

        monkeypatch.setattr(reel_runs, "default_store", lambda: self.reels)
        self.payloads = MemoryCreatorPoolRepository()
        monkeypatch.setattr(provider, "payload_pool", lambda tenant: self.payloads)

    def videos(self, key: str, n: int) -> None:
        """`n` stored reels of the account (what any business's runs kept)."""
        network, handle = key.split(":")
        now = datetime.now(UTC)
        self.reels.upsert_reels(
            TENANT_A,
            [
                PublicReel(
                    network=network,
                    reel_id=f"{handle}-{i}",
                    handle=handle,
                    taken_at=now - timedelta(days=3 + i),
                    metrics_at=now - timedelta(hours=2),
                    parser_version=1,
                    caption="arepa rellena",
                    views=1_000 * (i + 1),
                )
                for i in range(n)
            ],
        )

    def accounts(
        self,
        n: int,
        *,
        network: str = "tiktok",
        region: str = "CO",
        cities: tuple[str, ...] = (),
        prefix: str = "cuenta",
    ) -> list[str]:
        keys = []
        for i in range(n):
            handle = f"{prefix}{i:02d}"
            self.discover.add(
                DiscoveredAccount(
                    network=network,
                    handle=handle,
                    followers=20_000 - i,  # the default order: cuenta00 first
                    region_code=region,
                    rubro="food_drink",
                ),
                seen_times=n - i,
                cities=cities,
            )
            keys.append(f"{network}:{handle}")
        return keys

    def label(self, tenant: UUID, key: str, label: str) -> None:
        network, handle = key.split(":")
        self.labels.set_label(
            tenant_id=tenant,
            brand_id=self.brands[tenant],
            network=network,
            handle=handle,
            label=label,
            labeled_by=None,
        )

    def labels_of(self, tenant: UUID) -> dict[str, str]:
        return {
            f"{lb.network}:{lb.handle}": lb.label
            for lb in self.labels.labels(tenant_id=tenant, brand_id=self.brands[tenant])
        }

    def spent(self, tenant: UUID) -> list[usage.UsageEvent]:
        return list(_ledger().of(tenant))


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    return World(monkeypatch)


class _Proxy:
    """`async with state` and `get_state(AuthState)` for a background handler run off the
    app (the harness of `test_reels_discovery`)."""

    def __init__(self, state: Any, auth: Any) -> None:
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "auth", auth)

    async def __aenter__(self) -> _Proxy:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get_state(self, cls: Any) -> Any:
        from .auth_state import AuthState
        from .discover_reels import DiscoverReelsState

        if cls is DiscoverReelsState:  # the reels screen's side under the view
            return self.__dict__.get("reels") or SimpleNamespace(filter_kind="referente")
        assert cls is AuthState
        return self.auth

    def __getattr__(self, name: str) -> Any:
        return getattr(self.state, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self.state, name, value)


def _drawer(tenant: UUID = TENANT_A, user: UUID = USER_A) -> tuple[Any, _Proxy]:
    state = view.DiscoverAccountsState()
    auth = SimpleNamespace(session_tenant_id=str(tenant), _session_user_id=str(user))
    return state, _Proxy(state, auth)


S = view.DiscoverAccountsState


async def _show(proxy: _Proxy, **filters: str) -> None:
    """The telescope, the filters, «Listo» — and the whole view (its reads and bringing)."""
    S.open_drawer.fn(proxy, False)
    await S.prepare.fn(proxy)
    for axis, value in filters.items():
        S.set_filter.fn(proxy, axis, value)
    S.done.fn(proxy)
    await S.show_new.fn(proxy)


def _shown(state: Any) -> list[str]:
    return [c["account_key"] for c in state.cards]


# --------------------------------------------------------------------------------------


async def test_the_panel_holds_the_filters_and_listo_turns_the_screen(world: World) -> None:
    keys = world.accounts(3)
    for key in keys:
        world.videos(key, 2)
    state, proxy = _drawer()
    S.open_drawer.fn(proxy, False)
    await S.prepare.fn(proxy)
    assert state.drawer_open and not state.showing
    assert [o["label"] for o in state.place_options] == [
        "Todas",
        "Tu país (Colombia)",
        "Locales (Cúcuta)",
    ]
    S.done.fn(proxy)
    assert not state.drawer_open and state.showing
    await S.show_new.fn(proxy)
    assert _shown(state) == keys
    # each card is its account's most viewed reel, with the account's words
    first = state.cards[0]
    assert first["id"] == "cuenta00-1" and first["handle"] == "@cuenta00"
    assert first["inspiration_label"] == "Seguir como inspiración: @cuenta00"
    assert first["can_replicate"] == "" and first["affinity"] == ""
    # all were kept: nothing was paid
    assert world.vendor.reel_requests == [] and world.spent(TENANT_A) == []
    assert not state.bringing and state.cap_text == ""


async def test_only_accounts_the_business_does_not_follow(world: World) -> None:
    keys = world.accounts(4)
    for key in keys:
        world.videos(key, 1)
    world.label(TENANT_A, keys[0], "referente")
    world.label(TENANT_A, keys[1], "detractor")
    state, proxy = _drawer()
    await _show(proxy)
    assert _shown(state) == keys[2:]
    assert world.labels_of(TENANT_A) == {keys[0]: "referente", keys[1]: "detractor"}


async def test_listo_brings_at_most_12_accounts_once_each(world: World) -> None:
    keys = world.accounts(15)
    world.videos(keys[0], 1)  # kept: free
    state, proxy = _drawer()
    await _show(proxy)
    # 14 without reels: the first 12 in the view's order are brought, 1 read each
    brought = {r.url.params["handle"] for r in world.vendor.reel_requests}
    assert brought == {k.split(":")[1] for k in keys[1:13]}
    assert len(world.vendor.reel_requests) == 12
    events = world.spent(TENANT_A)
    assert len(events) == 12 and {e.feature for e in events} == {"reels_list"}
    assert _shown(state) == keys[:13]  # in the view's order
    assert (state.bring_done, state.bring_total, state.bringing) == (12, 12, False)
    # «Listo» again: the 12 are kept now, only the next ones are brought
    S.done.fn(proxy)
    await S.show_new.fn(proxy)
    assert len(world.vendor.reel_requests) == 14
    assert _shown(state) == keys


async def test_another_business_reuses_what_one_paid(world: World) -> None:
    keys = world.accounts(3)
    _, proxy_a = _drawer(TENANT_A, USER_A)
    await _show(proxy_a)
    assert len(world.vendor.reel_requests) == 3
    state_b, proxy_b = _drawer(TENANT_B, USER_B)
    await _show(proxy_b)
    assert _shown(state_b) == keys
    assert len(world.vendor.reel_requests) == 3  # nothing paid again
    assert len(world.spent(TENANT_A)) == 3 and world.spent(TENANT_B) == []


async def test_the_business_cap_stops_it_and_keeps_what_is_shown(world: World) -> None:
    keys = world.accounts(4)
    world.videos(keys[3], 1)
    event = usage.UsageEvent(
        TENANT_A,
        None,
        usage.SCRAPECREATORS,
        "reels_list",
        usage.DAILY_CAP - 1,
        usage.usd_per_credit() * (usage.DAILY_CAP - 1),
        usage.PRICING_TABLE_VERSION,
        f"k:{uuid4()}",
    )
    assert _ledger().book(event, capped=False) is None
    state, proxy = _drawer()
    await _show(proxy)
    # one read left: the first account is brought, the second hits the cap
    assert len(world.vendor.reel_requests) == 1
    assert _shown(state) == [keys[0], keys[3]]
    assert state.cap_text == vm.DAILY_LIMIT_TEXT and not state.bringing


async def test_an_account_whose_read_fails_is_not_shown(world: World) -> None:
    keys = world.accounts(2)
    world.vendor.reels_status = 500
    state, proxy = _drawer()
    await _show(proxy)
    assert state.cards == [] and state.bring_done == 2 and not state.bringing
    assert state.cap_text == ""
    del keys


async def test_follow_from_a_card_goes_to_its_side_filtered(world: World) -> None:
    """Deivid, 2026-11-27: after «Seguir como…» the view closes and the screen shows the
    account's side with «Cuenta» = it alone."""
    keys = world.accounts(3)
    for key in keys:
        world.videos(key, 1)
    state, proxy = _drawer()
    await _show(proxy)
    events = await S.follow.fn(proxy, keys[1], "competencia")
    assert not state.showing and state.cards == []
    assert "show_followed" in str(events) and "review_followed" in str(events)
    assert world.labels_of(TENANT_A) == {keys[1]: "competencia"}


async def test_while_the_followed_account_is_reviewed_its_kept_reels_show(
    world: World, monkeypatch: Any
) -> None:
    """Deivid, 2026-11-27: the account's side with «Cuenta» = it never shows «No hay reels
    con estos filtros» under «Estamos revisando…»: its reels already kept show (free),
    without «Hacer uno parecido»; when the review ends, the list read again replaces them."""
    keys = world.accounts(2)
    world.videos(keys[0], 3)
    state, proxy = _drawer()
    await _show(proxy)
    paid, spent = list(world.vendor.reel_requests), list(world.spent(TENANT_A))
    await S.follow.fn(proxy, keys[0], "competencia")
    await S.review_followed.fn(proxy, keys[0])
    assert state.followed_pending
    cards = state.followed_cards
    assert [c["id"] for c in cards] == ["cuenta00-2", "cuenta00-1", "cuenta00-0"]
    assert all(c["can_replicate"] == "" and c["affinity"] == "" for c in cards)
    # free: nothing read from the vendor, nothing booked, past what «Listo» brought
    assert world.vendor.reel_requests == paid and world.spent(TENANT_A) == spent
    monkeypatch.setattr(
        provider, "followed_read_state", lambda *_: provider.FollowedRead("done", "", ideas=2)
    )
    await S.watch_followed.fn(proxy)
    assert not state.followed_pending and state.followed_cards == []
    # an account with no reel kept: only the notice, no card
    monkeypatch.setattr(provider, "kept_reels", lambda *_, **__: {})
    await S.review_followed.fn(proxy, keys[0])
    assert state.followed_pending and state.followed_cards == []


def test_the_review_shows_kept_reels_in_place_of_the_empty_list() -> None:
    import inspect

    from . import discover_reels
    from .discover_reels import discover_view

    rendered = str(discover_view().render())
    assert vm.FOLLOWED_PENDING_NOTE in rendered and vm.FOLLOWED_LIST_LABEL in rendered
    assert vm.SHOW_ALL_INSPIRING in rendered and vm.SHOW_ALL_COMPETITORS in rendered
    assert "listitem" in rendered  # every card of the grids is an item of its list
    # only when «Cuenta» is exactly that account: other accounts' reels are never hidden
    assert "filter_accounts.length() == 1" in inspect.getsource(discover_reels._ideas)


async def test_a_slow_review_is_still_looked_at_and_the_list_comes_back(
    world: World, monkeypatch: Any
) -> None:
    keys = world.accounts(1)
    world.videos(keys[0], 2)
    state, proxy = _drawer()
    await _show(proxy)
    await S.follow.fn(proxy, keys[0], "referente")
    await S.review_followed.fn(proxy, keys[0])
    state._followed_since -= vm.FOLLOWED_PATIENCE_SECONDS + 1
    monkeypatch.setattr(
        provider, "followed_read_state", lambda *_: provider.FollowedRead("reading", "…")
    )
    await S.watch_followed.fn(proxy)
    assert state.followed_state == "slow" and state.followed_pending and state.followed_cards
    monkeypatch.setattr(
        provider, "followed_read_state", lambda *_: provider.FollowedRead("done", "", ideas=2)
    )
    done = await S.watch_followed.fn(proxy)  # «tardando» keeps looking, once a minute
    assert "refilter" in str(done)
    assert not state.followed_pending and state.followed_cards == []


async def test_kept_reels_read_after_the_review_ended_are_not_kept(
    world: World, monkeypatch: Any
) -> None:
    keys = world.accounts(1)
    world.videos(keys[0], 2)
    state, proxy = _drawer()
    await _show(proxy)
    await S.follow.fn(proxy, keys[0], "referente")

    def ended_meanwhile(*_: Any, **__: Any) -> dict[Any, Any]:
        state.followed_state = "done"  # the clock painted the end before this read came back
        return {}

    monkeypatch.setattr(provider, "kept_reels", ended_meanwhile)
    await S.review_followed.fn(proxy, keys[0])
    assert state.followed_cards == []


async def test_none_fits_offers_every_account_of_the_side_not_an_empty_state(
    world: World, monkeypatch: Any
) -> None:
    """Deivid, 2026-11-27: a review that ended with no idea leaves its notice and «Ver todas
    tus inspiraciones» / «Ver todos tus competidores», which takes «Cuenta» off — never
    «No hay reels con estos filtros» under «ninguno encaja»."""
    from .discover_reels import DiscoverReelsState

    keys = world.accounts(1)
    world.videos(keys[0], 1)
    state, proxy = _drawer()
    await _show(proxy)
    await S.follow.fn(proxy, keys[0], "competencia")
    await S.review_followed.fn(proxy, keys[0])
    monkeypatch.setattr(
        provider,
        "followed_read_state",
        lambda *_: provider.FollowedRead("done", "", empty_reason=provider.NONE_FIT),
    )
    await S.watch_followed.fn(proxy)
    assert state.followed_ended and state.followed_text == vm.FOLLOWED_NONE
    reels = DiscoverReelsState()
    reels._brand_id, reels._cards_tenant_id = str(uuid4()), str(TENANT_A)
    reels.filter_kind, reels.filter_accounts = "competencia", [keys[0]]
    events = DiscoverReelsState.show_all_accounts.fn(reels)
    assert reels.filter_accounts == [] and reels.filter_kind == "competencia"
    assert "forget_followed" in str(events) and "refilter" in str(events)
    S.forget_followed.fn(state)
    assert not state.followed_ended and state.followed_key == ""


async def test_the_account_followed_as_inspiration_is_queued_for_review(world: World) -> None:
    """Deivid, 2026-11-27: following queues the RF-05 read of that one account — an
    inspiring one too — once a day; the screen only queues, the reels-worker pays."""
    keys = world.accounts(2)
    for key in keys:
        world.videos(key, 1)
    state, proxy = _drawer()
    await _show(proxy)
    await S.follow.fn(proxy, keys[0], "referente")
    await S.review_followed.fn(proxy, keys[0])
    (run,) = world.reels.competitor_runs(TENANT_A, world.brands[TENANT_A])
    assert (run.account_network, run.account_handle) == ("tiktok", "cuenta00")
    assert (state.followed_state, state.followed_text) == ("reading", vm.FOLLOWED_READING)
    await S.review_followed.fn(proxy, keys[0])  # the same day: the same read
    assert len(world.reels.competitor_runs(TENANT_A, world.brands[TENANT_A])) == 1
    assert world.vendor.reel_requests == [] and world.spent(TENANT_A) == []
    # the other business has no read
    assert world.reels.competitor_runs(TENANT_B, world.brands[TENANT_B]) == []


async def test_the_review_ends_with_its_ideas_or_says_none_fits(
    world: World, monkeypatch: Any
) -> None:
    keys = world.accounts(1)
    world.videos(keys[0], 1)
    state, proxy = _drawer()
    await _show(proxy)
    await S.follow.fn(proxy, keys[0], "referente")
    await S.review_followed.fn(proxy, keys[0])
    answers = iter(
        [
            provider.FollowedRead("reading", "…"),
            provider.FollowedRead("done", "Listo.", ideas=0, empty_reason=provider.NONE_FIT),
        ]
    )
    monkeypatch.setattr(provider, "followed_read_state", lambda *_: next(answers))
    assert await S.watch_followed.fn(proxy) is None  # still reading: nothing to read again
    done = await S.watch_followed.fn(proxy)
    assert "refilter" in str(done)  # the list is read again
    assert state.followed_text == vm.FOLLOWED_NONE
    assert vm.FOLLOWED_NONE == "Revisamos sus reels y ninguno encaja con tus productos por ahora."
    # with ideas, nothing is said: the list shows them
    await S.review_followed.fn(proxy, keys[0])
    monkeypatch.setattr(
        provider, "followed_read_state", lambda *_: provider.FollowedRead("done", "", ideas=3)
    )
    await S.watch_followed.fn(proxy)
    assert state.followed_text == "" and state.followed_state == "done"
    # no idea because nothing recent was there, or the account could not be read: said so
    for reason, text in (
        (provider.NO_REELS, vm.FOLLOWED_NO_REELS),
        (
            provider.READ_FAILED,
            "No pudimos leer sus reels ahora. Inténtalo de nuevo en unos minutos.",
        ),
    ):
        await S.review_followed.fn(proxy, keys[0])
        monkeypatch.setattr(
            provider,
            "followed_read_state",
            lambda *_, r=reason: provider.FollowedRead("done", "", empty_reason=r),
        )
        await S.watch_followed.fn(proxy)
        assert state.followed_text == text


async def test_why_a_finished_read_left_no_idea(world: World) -> None:
    from qualify_api.referentes.reel_store import ACCOUNT_ERROR

    keys = world.accounts(2)
    world.videos(keys[0], 2)
    run = SimpleNamespace(finished_at=datetime.now(UTC), days=30)
    assert provider._why_no_idea(world.reels, TENANT_A, run, "tiktok", "cuenta00") == (
        provider.NONE_FIT
    )
    assert provider._why_no_idea(world.reels, TENANT_A, run, "tiktok", "cuenta01") == (
        provider.NO_REELS
    )
    now = datetime.now(UTC)
    world.reels.finish_account(
        TENANT_A, "tiktok", "cuenta00", now=now, status=ACCOUNT_ERROR, page1=False
    )
    assert provider._why_no_idea(world.reels, TENANT_A, run, "tiktok", "cuenta00") == (
        provider.READ_FAILED
    )


async def test_the_review_says_the_cap_and_when_it_is_slow(world: World, monkeypatch: Any) -> None:
    keys = world.accounts(1)
    world.videos(keys[0], 1)
    state, proxy = _drawer()
    await _show(proxy)
    await S.follow.fn(proxy, keys[0], "competencia")
    await S.review_followed.fn(proxy, keys[0])
    state._followed_since -= vm.FOLLOWED_PATIENCE_SECONDS + 1
    monkeypatch.setattr(
        provider, "followed_read_state", lambda *_: provider.FollowedRead("reading", "…")
    )
    await S.watch_followed.fn(proxy)
    assert (state.followed_state, state.followed_text) == ("slow", vm.FOLLOWED_SLOW)
    state.followed_state = "reading"
    monkeypatch.setattr(
        provider,
        "followed_read_state",
        lambda *_: provider.FollowedRead("limit", vm.DAILY_LIMIT_TEXT),
    )
    await S.watch_followed.fn(proxy)
    assert (state.followed_text, state.followed_tone) == (vm.DAILY_LIMIT_TEXT, "warn")


async def test_the_way_back_names_and_returns_to_the_side_it_was_opened_from(
    world: World,
) -> None:
    """ux-designer, 2026-11-30: opened over the competitors' reels, «Volver a tus
    competidores» goes back there; over the inspiring ones, «Volver a tus inspiraciones»."""
    from .discover_reels import DiscoverReelsState

    world.accounts(1)
    state, proxy = _drawer()
    object.__setattr__(proxy, "reels", SimpleNamespace(filter_kind="competencia"))
    await _show(proxy)
    assert state.opened_side == "competencia"
    back = S.leave.fn(proxy)
    assert "show_side" in str(back) and not state.showing
    reels = DiscoverReelsState()
    reels._brand_id, reels._cards_tenant_id = str(uuid4()), str(TENANT_A)
    reels.filter_kind = "competencia"
    assert DiscoverReelsState.show_side.fn(reels, "competencia") is None  # already there
    assert "refilter" in str(DiscoverReelsState.show_side.fn(reels, "referente"))
    assert reels.filter_kind == "referente"
    object.__setattr__(proxy, "reels", SimpleNamespace(filter_kind="referente"))
    await _show(proxy)
    assert state.opened_side == "referente"
    assert vm.BACK_TO_COMPETITORS == "Volver a tus competidores"
    assert vm.BACK_LABEL == "Volver a tus inspiraciones"


def test_the_view_says_what_the_search_costs_and_hides_it_while_bringing() -> None:
    import inspect

    from qualify_api.creators import discover_paid as paid_mod

    assert vm.SEARCH_READS_NOTE == (
        f"Buscar usa hasta {paid_mod.SEARCH_MAX_CREDITS} lecturas de tu mes. Si encontramos "
        f"cuentas, traer sus reels usa hasta {vm.BRING_LIMIT} más."
    )
    block = inspect.getsource(view._search_block)
    assert "rx.cond(S.bringing, rx.fragment(), offer)" in block
    assert "S.bringing |" not in block  # hidden, never only greyed out
    assert vm.NO_NEW_TEXT == (
        "No encontramos cuentas nuevas en TikTok. Prueba con «Lugar: Todas» o vuelve a "
        "buscar en unos días."
    )
    # the backend's sentence stays for other callers; this view says its own
    assert paid_mod.NO_NEW_TEXT != vm.NO_NEW_TEXT
    answer = vm.after_search("searched", paid_mod.NO_NEW_TEXT, before=1, after=1)
    assert answer.text == vm.NO_NEW_TEXT_ALL_PLACES
    # the view passes whether «Lugar» is chosen
    assert "place_chosen=bool(choice.place)" in inspect.getsource(view.DiscoverAccountsState)
    assert "categoría" in vm.NO_RUBRO_TEXT and "rubro" not in vm.NO_RUBRO_TEXT
    assert "_button_link(vm.NO_RUBRO_ACTION" in inspect.getsource(view.new_accounts_view)


async def test_a_bar_control_closes_the_view_first(world: World) -> None:
    """Deivid's default (2026-11-27): a filter, the side button or the search used over
    the view closes it, and the list comes back with the change applied."""
    from .discover_reels import DiscoverReelsState

    keys = world.accounts(1)
    world.videos(keys[0], 1)
    state, proxy = _drawer()
    await _show(proxy)
    reels = DiscoverReelsState()
    reels._brand_id, reels._cards_tenant_id = str(uuid4()), str(TENANT_A)
    events = DiscoverReelsState.set_filter.fn(reels, "network", "tiktok")
    assert "hide" in str(events) and "refilter" in str(events)
    S.hide.fn(proxy)
    assert not state.showing and state.cards == []
    S.hide.fn(proxy)  # nothing open: nothing happens
    assert not state.showing


def test_the_screen_shows_the_followed_account_on_its_side() -> None:
    from .discover_reels import DiscoverReelsState

    reels = DiscoverReelsState()
    reels._brand_id, reels._cards_tenant_id = str(uuid4()), str(TENANT_A)
    reels.filter_network, reels.filter_duration = "instagram", "under_15"
    DiscoverReelsState.show_followed.fn(reels, "tiktok:cuenta01", "competencia")
    assert reels.filter_kind == "competencia" and reels.filter_accounts == ["tiktok:cuenta01"]
    # another channel or duration never hides the account just followed
    assert (reels.filter_network, reels.filter_duration, reels.filter_region) == ("", "", "")
    assert reels.filtering
    DiscoverReelsState.show_followed.fn(reels, "tiktok:cuenta02", "referente")
    assert reels.filter_kind == "referente" and reels.filter_accounts == ["tiktok:cuenta02"]
    assert DiscoverReelsState.show_followed.fn(reels, "tiktok:x", "detractor") is None
    # the phone's «Filtros» icon carries how many filters narrow the list
    assert reels.filters_count == "1"  # the account
    reels.filter_accounts = []
    assert reels.filters_count == ""


async def test_follow_from_a_card_labels_with_the_owners_id(world: World) -> None:
    keys = world.accounts(3)
    for key in keys:
        world.videos(key, 1)
    state, proxy = _drawer()
    await _show(proxy)
    await S.follow.fn(proxy, keys[0], "referente")
    await _show(proxy)
    await S.follow.fn(proxy, keys[1], "competencia")
    await _show(proxy)
    assert world.labels_of(TENANT_A) == {keys[0]: "referente", keys[1]: "competencia"}
    stored = world.labels.labels(tenant_id=TENANT_A, brand_id=world.brands[TENANT_A])
    assert {lb.labeled_by for lb in stored} == {USER_A}
    assert _shown(state) == [keys[2]]
    # never «detractor», never an account not on screen
    await S.follow.fn(proxy, keys[2], "detractor")
    await S.follow.fn(proxy, "tiktok:nadie", "referente")
    assert keys[2] not in world.labels_of(TENANT_A)
    # the other business still sees them; nothing of A is written for it
    state_b, proxy_b = _drawer(TENANT_B, USER_B)
    await _show(proxy_b)
    assert set(keys) <= set(_shown(state_b)) and world.labels_of(TENANT_B) == {}


async def test_a_session_on_another_business_follows_for_nobody(world: World) -> None:
    keys = world.accounts(2)
    for key in keys:
        world.videos(key, 1)
    state, proxy = _drawer()
    await _show(proxy)
    proxy.auth.session_tenant_id = str(TENANT_B)
    await S.follow.fn(proxy, keys[0], "referente")
    assert world.labels_of(TENANT_A) == {} and world.labels_of(TENANT_B) == {}


async def test_the_way_back_returns_to_the_inspiring_side(world: World) -> None:
    keys = world.accounts(2)
    for key in keys:
        world.videos(key, 1)
    state, proxy = _drawer()
    await _show(proxy)
    back = S.leave.fn(proxy)
    assert not state.showing and state.cards == []
    assert "show_side" in str(back) and "referente" in str(back)


async def test_leaving_stops_the_bringing(world: World, monkeypatch: Any) -> None:
    keys = world.accounts(5)
    state, proxy = _drawer()
    real = provider.bring_reels
    calls: list[str] = []

    def bring_and_leave(*args: Any, **kwargs: Any) -> Any:
        calls.append(args[-1])
        if len(calls) == 2:
            S.leave.fn(proxy)  # the owner goes back while the second is read
        return real(*args, **kwargs)

    monkeypatch.setattr(provider, "bring_reels", bring_and_leave)
    await _show(proxy)
    assert len(calls) == 2 and not state.showing
    del keys


async def test_an_account_followed_while_bringing_is_not_paid(
    world: World, monkeypatch: Any
) -> None:
    keys = world.accounts(3)
    state, proxy = _drawer()
    real = provider.bring_reels
    calls: list[str] = []

    def bring_and_drop(*args: Any, **kwargs: Any) -> Any:
        calls.append(args[-1])
        if len(calls) == 1:  # the owner follows the third account meanwhile
            state._order = [k for k in state._order if k != keys[2]]
        return real(*args, **kwargs)

    monkeypatch.setattr(provider, "bring_reels", bring_and_drop)
    await _show(proxy)
    assert calls == ["cuenta00", "cuenta01"]
    assert len(world.vendor.reel_requests) == 2


async def test_only_the_business_rubro_shows(world: World) -> None:
    """Deivid, 2026-11-27: never another rubro's reels. Reviewed accounts keep to their
    rubro; the others count when what they say of themselves names the business's."""
    food = world.accounts(2)  # rubro food_drink (reviewed)
    code = world.accounts(2, prefix="code")
    unknown = world.accounts(2, prefix="nuevo")
    for key in code:
        world.discover.pool = [
            replace(a, rubro="technology") if f"{a.network}:{a.handle}" == key else a
            for a in world.discover.pool
        ]
    for key in unknown:
        world.discover.pool = [
            replace(a, rubro="") if f"{a.network}:{a.handle}" == key else a
            for a in world.discover.pool
        ]
    world.discover.texts[("tiktok", "nuevo00")] = "las mejores hamburguesas 🍔"
    for key in [*food, *code, *unknown]:
        world.videos(key, 1)
    state, proxy = _drawer()
    await _show(proxy)
    # reviewed food accounts and the one whose bio names it; never technology nor unknown
    assert sorted(_shown(state)) == sorted([*food, "tiktok:nuevo00"])


async def test_a_business_without_a_rubro_sees_no_account(world: World) -> None:
    """Deivid, 2026-11-27 (round 11): a business with no rubro never sees the pool
    unfiltered nor pays a read for it — not the free view, not «Listo»'s 12 reads, not
    «Buscar más cuentas en TikTok», not the candidates; it gets the notice and the way
    to «Tu rubro y tus etiquetas»."""
    world.accounts(2)  # no reel kept: «Listo» would bring them if it went on
    world.discover.add(
        DiscoveredAccount(network="tiktok", handle="candidata", followers=1), terms="comida"
    )
    world.sector = ""
    state, proxy = _drawer()
    await _show(proxy)
    assert state.missing_rubro and state.cards == [] and state.total == 0
    assert not state.bringing and state.bring_total == 0
    assert world.vendor.reel_requests == [] and world.spent(TENANT_A) == []
    # the paid search is never offered nor run
    assert state.search_mode != vm.SEARCH_OFFER
    assert await S.search_more.fn(proxy) is None
    assert world.vendor.requests == []
    # and the backend refuses the unfiltered pool on its own
    from qualify_api.creators.discover_accounts import DiscoverFilters

    page = provider.page(TENANT_A, world.brands[TENANT_A], DiscoverFilters())
    assert page.accounts == () and page.total == 0
    for network in ("tiktok", "instagram"):
        with pytest.raises(ValueError):
            provider.search_more(
                TENANT_A,
                world.brands[TENANT_A],
                USER_A,
                vm.AccountsChoice(network=network),
                vm.SearchContext(),
            )


def test_the_no_rubro_notice_leads_to_the_category() -> None:
    """Deivid, 2026-11-27: «Elegir mi categoría» opens «Tu rubro y tus etiquetas» in the
    Brand Kit — which saves `connect.sector` now — with the way back to the ideas."""
    from .brand_kit_editor import SECTION_KEYS
    from .brand_rubro_vm import RUBRO_SECTION
    from .discover_reels import discover_view

    assert vm.NO_RUBRO_HREF == "/brand/kit?seccion=rubro&volver=%2Fcreate%3Fmodo%3Dideas"
    assert RUBRO_SECTION == "rubro" and RUBRO_SECTION in SECTION_KEYS
    import json

    rendered = str(discover_view().render())
    for text in (vm.NO_RUBRO_VIEW, vm.NO_RUBRO_ACTION):
        assert json.dumps(text)[1:-1].replace("\\", "\\\\") in rendered
    assert "/brand/kit?seccion=rubro" in rendered


async def test_a_category_chosen_in_the_brand_kit_filters_on_the_way_back(
    world: World, monkeypatch: Any
) -> None:
    """End to end (Deivid, 2026-11-27): no rubro → the notice, no account, no read; the
    owner picks «Comida y bebida» in «Tu rubro y tus etiquetas» (`save_rubro`, the write
    the section makes) → back on the ideas, «Listo» reads it and shows the rubro's
    accounts. The cached context of the first «Listo» does not hide it."""
    from . import brand_finish

    keys = world.accounts(2)
    for key in keys:
        world.videos(key, 1)
    world.sector = ""
    state, proxy = _drawer()
    await _show(proxy)
    assert state.missing_rubro and state.cards == []
    assert world.vendor.reel_requests == [] and world.spent(TENANT_A) == []

    class Store:
        def update_document_keys(self, **kwargs: Any) -> None:
            assert kwargs["document"] == "connect"
            world.sector = kwargs["values"].get("sector", world.sector)

    brand_finish.save_rubro(
        TENANT_A, world.brands[TENANT_A], USER_A, "", [], sector="food_drink", store=Store()
    )
    await _show(proxy)
    assert not state.missing_rubro
    assert sorted(_shown(state)) == sorted(keys)
    assert world.vendor.reel_requests == [] and world.spent(TENANT_A) == []


async def test_lugar_filters_the_view(world: World) -> None:
    keys = [
        *world.accounts(2, region="CO"),
        *world.accounts(2, network="instagram", region="UY", prefix="uy"),
        *world.accounts(2, network="instagram", region="CO", cities=("cúcuta",), prefix="local"),
    ]
    for key in keys:
        world.videos(key, 1)
    state, proxy = _drawer()
    await _show(proxy, place=vm.PLACE_LOCAL)
    assert _shown(state) == ["instagram:local00", "instagram:local01"]
    await _show(proxy, place=vm.PLACE_COUNTRY)
    assert len(state.cards) == 4


async def test_no_locales_for_a_business_without_a_city(world: World) -> None:
    world.city = ""
    world.accounts(2, cities=("cúcuta",))
    state, proxy = _drawer()
    await _show(proxy, place=vm.PLACE_LOCAL)
    assert [o["value"] for o in state.place_options] == ["", vm.PLACE_COUNTRY]
    assert state.f_place == "" and len(state.cards) == 2


async def test_nothing_matching_says_the_tickets_sentence(world: World) -> None:
    state, proxy = _drawer()
    await _show(proxy)
    assert state.cards == [] and state.total == 0
    assert state.search_mode == vm.SEARCH_OFFER  # 0 < 8: the paid search is offered


async def test_a_candidate_shows_only_once_its_reels_name_the_rubro(world: World) -> None:
    """Round 10 (Deivid, 2026-11-27): an account only a search term named is brought last
    and shown only if its reels' captions name the business's rubro — the credit is
    spent, but another rubro's reels never reach the screen."""
    world.accounts(1)  # a reviewed food account, no reel kept
    world.discover.add(
        DiscoveredAccount(network="tiktok", handle="viajera", followers=90_000),
        terms="restaurantes",
    )
    world.vendor.caption = "Nicaragua no es lo que parece!"
    state, proxy = _drawer()
    await _show(proxy)
    brought = [r.url.params["handle"] for r in world.vendor.reel_requests]
    assert brought == ["cuenta00", "viajera"]  # the sure one first, though «viajera» ranks
    # the reviewed account shows whatever its captions say; the candidate, judged by its
    # travel captions, does not
    assert [c["handle"] for c in state.cards] == ["@cuenta00"]
    world.vendor.caption = "arepa rellena #comida"
    world.discover.add(
        DiscoveredAccount(network="tiktok", handle="comelona", followers=80_000),
        terms="comida",
    )
    await _show(proxy)
    assert "@comelona" in [c["handle"] for c in state.cards]


async def test_the_paid_search_brings_accounts_that_join_the_view(world: World) -> None:
    world.accounts(2)
    state, proxy = _drawer()
    await _show(proxy)
    assert state.search_mode == vm.SEARCH_OFFER
    again = await S.search_more.fn(proxy)
    assert len(world.vendor.requests) == 1
    assert world.vendor.requests[0].url.params["query"] == "comida cúcuta"
    assert state.answer_text == "Sumamos 5 cuentas nuevas de TikTok a la lista."
    assert again is not None  # the view is read again
    await S.show_new.fn(proxy)
    assert len(state.cards) == 7
    assert state.answer_text == "Sumamos 5 cuentas nuevas de TikTok a la lista."
    assert world.labels_of(TENANT_A) == {}


async def test_an_unreadable_list_says_try_again(world: World, monkeypatch: Any) -> None:
    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("postgres down")

    monkeypatch.setattr(provider, "page", broken)
    state, proxy = _drawer()
    await _show(proxy)
    assert state.load_error == vm.LOAD_ERROR and not state.loading


def test_the_screen_draws_it_with_the_system() -> None:
    from .discover_reels import discover_view

    rendered = str(discover_view().render())
    assert view.ENTRY_EMPTY_ID in rendered and view.ENTRY_CHIP_ID in rendered
    assert "q-reels-option" in rendered  # the filters are the sheet's option rows
    assert "q-progress-fill" in rendered  # the bringing's progress_panel
    assert "Volver a tus inspiraciones" in rendered


async def test_the_cards_brought_later_read_the_r2_copy(world: World, monkeypatch: Any) -> None:
    """m-25205412: a card that arrives while the reels are brought goes through the same
    `with_stored_videos` as the first ones, so it plays the copy in R2."""
    world.accounts(3)
    seen: list[str] = []

    def stored(tenant_id: Any, cards: Any) -> list[dict[str, str]]:
        seen.extend(c["account_key"] for c in cards)
        return [{**c, "play": "/avatar/source/copy"} for c in cards]

    monkeypatch.setattr(provider, "with_stored_videos", stored)
    state, proxy = _drawer()
    await _show(proxy)
    assert state.cards and len(seen) >= len(state.cards)
    assert all(c["play"] == "/avatar/source/copy" for c in state.cards)
