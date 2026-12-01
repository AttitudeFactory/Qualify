"""«Ideas para tus reels» («Descubrir reels» in the code) — the Reflex app's side, without
the network.

ADR 42 R7 (m-24854854): opening the screen only reads what the persistent run stored; it
never reads ScrapeCreators nor asks the model. These pin that — an empty database shows
the empty state with ZERO paid calls and no write but the «last opened» mark, a stored
`ok` run shows with its date, a brand without a run gets its first one queued and the
screen waits for it, reading again for free until the owner leaves — plus what only the
app knows: the brand brief built from the search seed, the Brand Kit and the catalog, and
the signed cover route. The pipeline's own tests live with it
(`packages/api/tests/test_referentes_reel_runs.py`); the screen's words and dates in
`test_reels_ideas_vm.py`."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from qualify_api.referentes import (
    MemoryReferentesRepository,
    NewDiscoveredAccount,
    NewDiscoveryPhase,
    reel_runs,
    reels,
    reels_ai,
)
from qualify_api.referentes.reel_store import (
    STATUS_CHECK_FAILED,
    STATUS_OK,
    STATUS_QUEUED,
    TRIGGER_MANUAL,
    TRIGGER_WEEKLY,
    MemoryReelRunStore,
    NewIdea,
    NewVerdict,
    PublicReel,
)

from . import reels_discovery as rd
from . import reels_filters_vm

TENANT = UUID("a0000000-0000-4000-8000-000000000001")
NOW = 1_800_000_000.0
DAY = 24 * 3600


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPECREATORS_API_KEY", "test-key")


@pytest.fixture
def store() -> tuple[MemoryReferentesRepository, UUID]:
    repo = MemoryReferentesRepository()
    brand = uuid4()
    repo.add_brand(tenant_id=TENANT, brand_id=brand)
    accounts = (
        NewDiscoveredAccount(
            network="instagram",
            handle="foodie",
            card={"handle": "@foodie", "network": "Instagram", "kind": "creador"},
        ),
        NewDiscoveredAccount(
            network="tiktok",
            handle="rival",
            card={"handle": "@rival", "network": "TikTok", "kind": "marca"},
        ),
    )
    repo.save_phase(
        NewDiscoveryPhase(
            tenant_id=TENANT,
            brand_id=brand,
            phase_key="sector",
            algorithm_version=1,
            seed_signature="s",
            seed={"handle": "burgerco", "terms": ["hamburguesería"], "hashtags": []},
            title="Sector",
            accounts=accounts,
        )
    )
    manual = (
        NewDiscoveredAccount(
            network="instagram",
            handle="makeupqueen",
            card={"handle": "@makeupqueen", "network": "Instagram", "manual": "1", "fits": "no"},
        ),
        NewDiscoveredAccount(
            network="tiktok",
            handle="vecino",
            card={"handle": "@vecino", "network": "TikTok", "manual": "1", "fits": "si"},
        ),
        NewDiscoveredAccount(
            network="otro", handle="sinredes", card={"handle": "@sinredes", "manual": "1"}
        ),
    )
    repo.save_phase(
        NewDiscoveryPhase(
            tenant_id=TENANT,
            brand_id=brand,
            phase_key="manual",
            algorithm_version=1,
            seed_signature="manual",
            seed={"handle": "burgerco", "hashtags": []},
            title="Agregados a mano",
            accounts=manual,
            source="operator",
        )
    )
    for network, handle, label in (
        ("instagram", "foodie", "referente"),
        ("tiktok", "rival", "competencia"),
        ("instagram", "makeupqueen", "referente"),
        ("tiktok", "vecino", "referente"),
        ("otro", "sinredes", "referente"),
    ):
        repo.set_label(
            tenant_id=TENANT,
            brand_id=brand,
            network=network,
            handle=handle,
            label=label,
            labeled_by=None,
        )
    return repo, brand


@pytest.fixture(autouse=True)
def _no_kit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Brand Kit's and the catalog's doors go to Postgres; here they answer empty
    unless a test says otherwise."""
    monkeypatch.setattr(rd, "_kit_form", lambda tenant, brand: None)
    monkeypatch.setattr(rd, "_products", lambda tenant, brand: ())


def test_the_brief_is_rebuilt_from_the_search_seed(store: Any) -> None:
    repo, brand = store
    brief = rd.brand_brief(TENANT, brand, repository=repo)
    assert brief is not None and brief.rubro == ("hamburguesería",)
    assert brief.products == () and brief.publishes == ()  # no kit, no catalog: thinner


def test_the_brief_carries_the_brand_kit_and_the_catalog(store: Any) -> None:
    """§ request 2026-10-15: the Brand Kit (positioning, audience, what it publishes),
    the catalog's products and EVERY hashtag reach the rubro check."""
    from types import SimpleNamespace

    repo, brand = store
    kit = SimpleNamespace(
        positioning="Smash burgers callejeras",
        audience="Jóvenes de 18 a 35",
        do_examples="¡Pilla esta costra!\n\nMano, llégate hoy.",
    )
    products = [{"name": "smash doble"}, {"name": " super smash "}, {"name": ""}]
    brief = rd.brand_brief(
        TENANT,
        brand,
        repository=repo,
        kit_form=lambda tenant, b: kit,
        products=lambda tenant, b: products,
    )
    assert brief is not None
    assert (
        brief.positioning == "Smash burgers callejeras" and brief.audience == "Jóvenes de 18 a 35"
    )
    assert brief.publishes == ("¡Pilla esta costra!", "Mano, llégate hoy.")
    assert brief.products == ("smash doble", "super smash")

    # a kit that cannot be read only thins the brief, never breaks the discovery
    def broken(tenant: Any, b: Any) -> Any:
        raise RuntimeError("db down")

    thin = rd.brand_brief(TENANT, brand, repository=repo, kit_form=broken, products=broken)
    assert thin is not None and thin.products == () and thin.positioning == ""


def test_the_brief_keeps_every_hashtag_of_the_seed() -> None:
    from .creator_discovery import DiscoverySeed

    seed = DiscoverySeed(
        handle="x",
        niches=("food_drink",),
        hashtags=("hamburguesas", "burger"),
        chosen_hashtags=("smashburger", "burger"),
        catalog_hashtags=("comidarapida",),
    )
    repo = MemoryReferentesRepository()
    brand = uuid4()
    repo.add_brand(tenant_id=TENANT, brand_id=brand)
    repo.save_phase(
        NewDiscoveryPhase(
            tenant_id=TENANT,
            brand_id=brand,
            phase_key="sector",
            algorithm_version=1,
            seed_signature="s",
            seed={
                "handle": "x",
                "niches": ["food_drink"],
                "hashtags": [
                    {"tag": "hamburguesas", "origin": "profile"},
                    {"tag": "burger", "origin": "profile"},
                    {"tag": "smashburger", "origin": "operator"},
                    {"tag": "comidarapida", "origin": "catalog"},
                ],
            },
            title="Sector",
            accounts=(),
        )
    )
    brief = rd.brand_brief(TENANT, brand, repository=repo)
    assert brief is not None
    assert brief.hashtags == ("hamburguesas", "burger", "smashburger", "comidarapida")
    del seed


def _reel(handle: str, reel_id: str, days_ago: float, views: int, caption: str) -> dict:
    return {
        "id": reel_id,
        "network": "instagram",
        "handle": handle,
        "url": f"https://www.instagram.com/reel/{reel_id}/",
        "caption": caption,
        "cover": f"https://scontent.cdninstagram.com/{reel_id}.jpg",
        "takenAt": NOW - days_ago * DAY,
        "views": views,
        "likes": views // 10,
        "comments": 1,
        "shares": None,
        "seconds": 12,
        "sound": "",
    }


# --------------------------------------------------------------------------------------
# the app's cover route and the card's player
# --------------------------------------------------------------------------------------


async def test_a_live_reel_cover_passes_through_and_is_never_kept() -> None:
    """R12 (m-24854859): the run's R2 copy replaced the disk cache under `avatars/reels/`;
    the signed live path is a pass-through under the cover rules (the network's CDN only,
    no redirects), fetched again on each request and kept nowhere."""
    from .avatar_proxy import resolve_reel_cover

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=b"jpeg-bytes", headers={"content-type": "image/jpeg"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        url = "https://scontent.cdninstagram.com/A.jpg"
        first = await resolve_reel_cover("instagram", "A", url, client=client)
        again = await resolve_reel_cover("instagram", "A", url, client=client)
        no_url = await resolve_reel_cover("instagram", "Z", "", client=client)
        foreign = await resolve_reel_cover(
            "instagram", "B", "https://evil.example/x.jpg", client=client
        )
        bad_id = await resolve_reel_cover("instagram", "../x", url, client=client)
    assert first == again == (b"jpeg-bytes", "image/jpeg") and len(calls) == 2
    assert no_url is None and foreign is None and bad_id is None


def test_a_reel_plays_in_the_networks_own_player() -> None:
    """§ 2026-10-15: seen inside Qualify without downloading — the official embeds."""
    ig = reels.reel_card(_reel("foodie", "DecE2c8x7c_", 1, 10, "x"), 1, NOW)
    assert ig["embed"] == "https://www.instagram.com/reel/DecE2c8x7c_/embed/"
    tt = reels.reel_card(
        {**_reel("vecino", "7681392167478250765", 1, 10, "x"), "network": "tiktok"}, 1, NOW
    )
    assert tt["embed"].startswith("https://www.tiktok.com/player/v1/7681392167478250765?")


async def test_the_cover_route_serves_only_paths_it_signed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from . import avatar_proxy as ap

    async def resolved(network: str, reel_id: str, url: str, **_: Any) -> tuple[bytes, str]:
        return b"jpeg", "image/jpeg"

    monkeypatch.setattr(ap, "resolve_reel_cover", resolved)
    path = rd.cover_path(_reel("foodie", "A", 1, 10, "x"))
    assert path.startswith("/avatar/reel/instagram/A?u=https%3A%2F%2F") and "&s=" in path
    forged = path.replace("A.jpg", "B.jpg")  # another image under the same reel
    unsigned = path.split("&s=")[0]
    transport = httpx.ASGITransport(app=ap.avatar_api)
    async with httpx.AsyncClient(transport=transport, base_url="http://qualify") as client:
        assert (await client.get(path)).status_code == 200
        assert (await client.get(forged)).status_code == 404
        assert (await client.get(unsigned)).status_code == 404
        assert (await client.get(unsigned + "&s=%C3%B1")).status_code == 404  # non-ASCII


def test_the_brief_is_built_by_the_service_with_the_apps_doors(store: Any) -> None:
    """ADR 42 R4 (m-24854848): the brief builder moved to `qualify_api.referentes
    .brand_brief` so the worker can build it alone; the app's adapter gives the same brief
    as the service handed the same doors, and both trust the search phases in the same
    order as the referentes search."""
    from qualify_api.referentes import brand_brief as shared

    from . import creator_discovery, referentes_provider, referentes_review

    repo, brand = store
    kit = type("Kit", (), {"positioning": "p", "audience": "a", "do_examples": "uno\ndos"})()
    rows = ({"name": "Smash"},)
    via_app = rd.brand_brief(
        TENANT, brand, repository=repo, kit_form=lambda t, b: kit, products=lambda t, b: rows
    )
    via_service = shared.brand_brief(
        TENANT, brand, repository=repo, kit_form=lambda t, b: kit, products=lambda t, b: rows
    )
    assert via_app == via_service and via_app is not None
    assert via_app.publishes == ("uno", "dos") and via_app.products == ("Smash",)
    assert shared.DISCOVERY_PHASES == creator_discovery.PHASES
    assert referentes_provider.rebuild_seed({"handle": "x", "terms": ["t"]}) == (
        shared.rebuild_seed({"handle": "x", "terms": ["t"]})
    )
    seed = shared.rebuild_seed({"handle": "x", "terms": ["t"], "niches": ["comida"]})
    assert referentes_review.brand_brief(seed) == shared.seed_brief(seed)


# --------------------------------------------------------------------------------------
# the screen reads only what is stored (ADR 42 R7, m-24854854)
# --------------------------------------------------------------------------------------

#: Wednesday 4 November 2026, 10:00 in Bogotá — the screen's clock in these tests.
CLOCK = datetime(2026, 11, 4, 15, 0, tzinfo=UTC)
#: The weekly run of that week: Monday 2 November, 06:05 in Bogotá.
MONDAY = datetime(2026, 11, 2, 11, 5, tzinfo=UTC)


class _FrozenClock(datetime):
    @classmethod
    def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
        return CLOCK if tz is not None else CLOCK.replace(tzinfo=None)


class _Proxy:
    """`async with state` and `get_state` for a background handler run off the app (the
    same harness as `test_reel_replication`)."""

    def __init__(self, state: Any, auth: Any) -> None:
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "auth", auth)

    async def __aenter__(self) -> _Proxy:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get_state(self, cls: Any) -> Any:
        from .auth_state import AuthState

        assert cls is AuthState
        return self.auth

    def __getattr__(self, name: str) -> Any:
        return getattr(self.state, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self.state, name, value)


class _World:
    """One business: its reels runs (`MemoryReelRunStore`), its referentes, and every
    door the screen may touch, recorded."""

    def __init__(self, repo: MemoryReferentesRepository, brand: UUID) -> None:
        self.runs = MemoryReelRunStore()
        self.repo = repo
        self.brand = brand
        self.opened: list[tuple[UUID, UUID]] = []
        self.first_runs: list[tuple[UUID, UUID]] = []
        self.reads: list[bool] = []
        self.paid: list[str] = []
        self.analyses: Any = None
        #: RF-02b «País»: the business's country as `tenants.country` gives it and its city
        #: as the Brand Kit's `connect.city` does ("" = none known), and the (tenant,
        #: brand) pairs the city was read for.
        self.home = ""
        self.city = ""
        self.city_reads: list[tuple[UUID, UUID]] = []

    def ok_run(self, *, finished: datetime = MONDAY, ideas: int = 2) -> UUID:
        """What the worker leaves after a weekly run: reels, verdicts, ideas, `ok`."""
        run = self.runs.enqueue(
            TENANT,
            self.brand,
            trigger=TRIGGER_WEEKLY,
            run_date=finished.date(),
            days=30,
            pipeline_version="test",
            now=finished - timedelta(minutes=5),
        )
        claimed = self.runs.claim(TENANT, run.id, now=finished - timedelta(minutes=4))
        assert claimed is not None and claimed.started_at is not None
        stored = [
            PublicReel(
                network="instagram",
                reel_id=f"R{n}",
                handle="foodie",
                taken_at=finished - timedelta(days=n + 2),
                metrics_at=finished - timedelta(hours=1),
                parser_version=1,
                caption="Smash burger doble",
                views=10_000 - n,
                transcript="la mejor smash" if n == 0 else None,
                transcript_at=finished if n == 0 else None,
            )
            for n in range(ideas)
        ]
        self.runs.upsert_reels(TENANT, stored)
        verdicts = self.runs.save_verdicts(
            TENANT,
            self.brand,
            [
                NewVerdict(
                    network="instagram",
                    reel_id=reel.reel_id,
                    brief_hash="b",
                    input_hash=f"i{reel.reel_id}",
                    fits=True,
                    model_id="claude",
                    prompt_version="p",
                    affinity="producto",
                )
                for reel in stored
            ],
        )
        by_reel = {v.reel_id: v for v in verdicts.values()}
        self.runs.save_ideas(
            TENANT,
            self.brand,
            run.id,
            [
                NewIdea("instagram", reel.reel_id, n, 7, by_reel[reel.reel_id].id)
                for n, reel in enumerate(stored, 1)
            ],
            started_at=claimed.started_at,
        )
        self.runs.finish(
            TENANT,
            run.id,
            status=STATUS_OK,
            now=finished,
            credits=0,
            cost_usd=Decimal("0"),
            brief_hash="b",
            started_at=claimed.started_at,
        )
        return run.id


@pytest.fixture
def world(store: Any, monkeypatch: pytest.MonkeyPatch) -> _World:
    """The `store` business (two readable referentes and a search seed: accounts and a
    brief) wired into the screen; every paid door fails the test if touched."""
    from . import discover_reels, referentes_provider

    repo, brand = store
    world = _World(repo, brand)
    monkeypatch.setattr(discover_reels, "default_brand_id", lambda tenant: brand)
    monkeypatch.setattr(referentes_provider, "REPOSITORY", repo)
    monkeypatch.setattr(reel_runs, "default_store", lambda: world.runs)
    # RF-02: the filtered read (RF-01) over the same runs and labels, in memory
    from qualify_api.referentes import reviewed_reels

    monkeypatch.setattr(
        reviewed_reels,
        "default_library",
        lambda: reviewed_reels.MemoryReviewedReelsStore(world.runs, repo),
    )
    monkeypatch.setattr(rd, "_business_timezone", lambda tenant: "America/Bogota")

    # RF-02b «País»: the business's country (`tenants.country`) and city (the Brand Kit's
    # `connect.city`), offline ("" = unknown)
    def business_city(tenant: UUID, brand: UUID) -> str:
        world.city_reads.append((tenant, brand))
        return world.city

    monkeypatch.setattr(rd, "business_city", business_city)
    monkeypatch.setattr(rd, "business_country", lambda tenant: world.home)
    # RF-09: the reel badges over the same stored reels (global tables) and no Brand Kit
    from qualify_api.referentes import reel_badges

    monkeypatch.setattr(
        reel_badges,
        "default_store",
        lambda: reel_badges.MemoryReelBadgeStore(world.runs.reels.values()),
    )
    monkeypatch.setattr(reviewed_reels, "_load_connect", lambda tenant, brand: {})
    # UI-1: the reels' shared analyses (global tables) in memory
    from qualify_api.referentes import reel_analysis
    from qualify_api.referentes.reel_analysis_store import InMemoryAnalysisStore

    world.analyses = InMemoryAnalysisStore()
    monkeypatch.setattr(reel_analysis, "default_store", lambda: world.analyses)
    monkeypatch.setattr(rd, "datetime", _FrozenClock)

    def mark_opened(tenant: UUID, brand: UUID, *, store: Any = None) -> None:
        world.opened.append((tenant, brand))

    def ensure_first_run(tenant: UUID, brand: UUID, *, store: Any = None) -> bool:
        """Like the backend's: this week's weekly run, queued only when there is none."""
        world.first_runs.append((tenant, brand))
        if world.runs.latest_run(tenant, brand) is not None:
            return False
        reel_runs.enqueue_run(
            tenant, brand, TRIGGER_WEEKLY, run_date=MONDAY.date(), store=world.runs
        )
        return True

    # the backend lands both doors in this same PR (decisions of 2026-11-04)
    monkeypatch.setattr(reel_runs, "mark_opened", mark_opened, raising=False)
    monkeypatch.setattr(reel_runs, "ensure_first_run", ensure_first_run, raising=False)

    def paid(name: str) -> Any:
        def call(*_: Any, **__: Any) -> Any:
            world.paid.append(name)
            raise AssertionError(f"opening the screen called {name}")

        return call

    from qualify_api.vendors import scrapecreators

    for name in (
        "metered_get",
        "fetch_reels",
        "fetch_instagram_transcript",
        "fetch_tiktok_captions",
        "fetch_profile",
    ):
        monkeypatch.setattr(scrapecreators, name, paid(f"scrapecreators.{name}"))
    monkeypatch.setattr(reels_ai, "review_reels", paid("reels_ai.review_reels"))
    monkeypatch.setattr(reel_runs, "run", paid("reel_runs.run"))
    monkeypatch.setattr(httpx.Client, "send", paid("httpx.Client.send"))
    monkeypatch.setattr(httpx.AsyncClient, "send", paid("httpx.AsyncClient.send"))

    real = rd.load_ideas

    def load_ideas(tenant: UUID, brand: UUID, **kwargs: Any) -> Any:
        world.reads.append(kwargs.get("first_run", True))
        return real(tenant, brand, **kwargs)

    monkeypatch.setattr(rd, "load_ideas", load_ideas)
    return world


def _screen_state(tenant: str = str(TENANT)) -> tuple[Any, _Proxy]:
    from types import SimpleNamespace

    from .discover_reels import DiscoverReelsState

    state = DiscoverReelsState()
    return state, _Proxy(state, SimpleNamespace(session_tenant_id=tenant))


async def _open(proxy: _Proxy) -> None:
    from .discover_reels import DiscoverReelsState

    await DiscoverReelsState.load.fn(proxy)


async def test_opening_with_an_empty_database_shows_the_empty_state_and_pays_nothing(
    world: _World,
) -> None:
    """The acceptance test of R7: no accounts, no run — the empty state, ZERO calls to
    the vendor or the model, and no write but the «last opened» mark."""
    for label in world.repo.labels(tenant_id=TENANT, brand_id=world.brand):
        world.repo.set_label(
            tenant_id=TENANT,
            brand_id=world.brand,
            network=label.network,
            handle=label.handle,
            label="competencia",
            labeled_by=None,
        )
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_NO_ACCOUNTS
    assert state.title == "Aún no hay cuentas que te inspiren"
    assert state.action == "Elegir cuentas" and state.reels == []
    assert world.paid == [] and world.runs.writes == 0 and world.first_runs == []
    assert world.opened == [(TENANT, world.brand)]  # the «last opened» mark (R8's rule)


async def test_a_stored_ok_run_shows_at_once_with_its_date(world: _World) -> None:
    world.ok_run()
    writes = world.runs.writes
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_IDEAS and state.load_error == ""
    assert state.title == "Ideas de esta semana"
    assert state.body == "Listas desde el lunes 2. Las próximas llegan el lunes 9."
    assert [c["key"] for c in state.reels] == ["instagram:R0", "instagram:R1"]
    assert state.reels[0]["transcript"] == "la mejor smash"  # the stored one, not fetched
    assert world.paid == [] and world.runs.writes == writes  # read-only
    assert world.reads == [True] and world.first_runs == []


async def test_each_idea_says_what_its_analysis_saw_in_one_read(world: _World) -> None:
    """UI-1 (design §13.7): «Aparece una persona» when a face was seen, «Aún no lo revisamos»
    without an `ok`; the ideas never disappear for it, and nothing is paid."""
    from qualify_api.referentes.reel_analysis_store import AnalysisRecord
    from qualify_api.referentes.reel_analysis_types import (
        ANALYSIS_VERSION,
        OBSERVED,
        STATUS_OK,
        ShotAnalysis,
    )

    world.ok_run()
    seen = AnalysisRecord(
        id=uuid4(),
        network="instagram",
        post_id="R0",
        analysis_version=ANALYSIS_VERSION,
        status=STATUS_OK,
        post_url="https://www.instagram.com/reel/R0/",
        created_at=MONDAY,
    )
    world.analyses.put(seen, [ShotAnalysis(0, 0, 2, visible_faces=OBSERVED)])
    state, proxy = _screen_state()
    await _open(proxy)
    assert [(c["key"], c["analysis"]) for c in state.reels] == [
        ("instagram:R0", "person"),
        ("instagram:R1", "not_analyzed"),
    ]
    assert world.paid == []


async def test_unreadable_analyses_leave_the_ideas_without_pills(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from qualify_api.referentes import reel_analysis

    def down(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("database down")

    world.ok_run()
    monkeypatch.setattr(reel_analysis, "analysis_badges", down)
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_IDEAS and state.load_error == ""
    assert [c["analysis"] for c in state.reels] == ["", ""]


async def _tick(proxy: _Proxy, *, after_a_while: bool = True) -> None:
    """One beat of the «preparando» screen's browser clock (`_ticker`)."""
    from .discover_reels import DiscoverReelsState

    if after_a_while:
        proxy.state._read_at = 0.0  # the last read was a while ago
    await DiscoverReelsState.tick.fn(proxy, "")


async def test_a_brand_without_a_run_gets_its_first_one_and_the_screen_waits_for_it(
    world: _World,
) -> None:
    """Option A (founder, 2026-11-04): opening queues the first run (the worker pays, not
    the screen); the screen says it is being prepared, and its browser clock reads the
    view again — free, never queueing — until the run ends."""
    state, proxy = _screen_state()
    await _open(proxy)
    assert world.first_runs == [(TENANT, world.brand)]  # queued once, by the open
    assert state.screen == rd.reels_ideas_vm.SCREEN_PREPARING and state.waiting
    assert state.body == (
        "Tardan unos minutos. Puedes seguir con otra cosa: quedan guardadas aquí."
    )
    # the worker finishes the run meanwhile
    queued = world.runs.latest_run(TENANT, world.brand)
    assert queued is not None and queued.status == STATUS_QUEUED
    world.runs.runs.pop(queued.id)
    world.ok_run(finished=CLOCK - timedelta(minutes=1))
    await _tick(proxy)
    assert world.reads == [True, False]  # the clock's read never queues
    assert world.first_runs == [(TENANT, world.brand)] and len(world.opened) == 1
    # the first run is this week's weekly run: dated the day it was ready
    assert state.screen == rd.reels_ideas_vm.SCREEN_IDEAS and len(state.reels) == 2
    assert state.title == "Ideas de esta semana"
    assert state.body == "Listas desde el miércoles 4. Las próximas llegan el lunes 9."
    assert not state.waiting and world.paid == []


async def test_the_clock_reads_only_while_the_screen_waits_and_never_after_leaving(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    reel_runs.enqueue_run(TENANT, world.brand, TRIGGER_MANUAL, store=world.runs)  # in flight
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_PREPARING and world.reads == [True]
    await _tick(proxy, after_a_while=False)  # its first beat comes right after the read
    assert world.reads == [True]
    await _tick(proxy)
    assert world.reads == [True, False] and world.first_runs == []
    # the owner leaves while a read is in flight: it never paints
    real = rd.load_ideas
    world.ok_run(finished=CLOCK - timedelta(minutes=1))

    def leave_meanwhile(tenant: UUID, brand: UUID, **kwargs: Any) -> Any:
        state.leave()
        return real(tenant, brand, **kwargs)

    monkeypatch.setattr(rd, "load_ideas", leave_meanwhile)
    await _tick(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_PREPARING
    # on a screen that does not wait the clock does nothing
    state.screen, state.waiting = rd.reels_ideas_vm.SCREEN_IDEAS, False
    reads = list(world.reads)
    await _tick(proxy)
    assert world.reads == reads


async def test_a_run_in_line_too_long_stops_the_spinner_and_looks_again_on_demand(
    world: _World,
) -> None:
    """UX review 3: past 10 min in line — counted from the run's `queued_at`, so a reload
    or a deploy never restarts it — no spinner; «Ver si ya están» reads once more."""
    world.runs.enqueue(
        TENANT,
        world.brand,
        trigger=TRIGGER_MANUAL,
        run_date=CLOCK.date(),
        days=30,
        pipeline_version="test",
        now=CLOCK - timedelta(minutes=11),
    )
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_SLOW and not state.waiting
    assert (state.title, state.action) == ("Están tardando más de lo normal", "Ver si ya están")
    await _open(proxy)  # «Ver si ya están» is one more read
    assert world.reads == [True, True] and world.first_runs == []


def _failed_run(world: _World, *, minutes_ago: int, attempts: int) -> None:
    """A run that ended `check_failed` `minutes_ago`, claimed `attempts` times."""
    run = world.runs.enqueue(
        TENANT,
        world.brand,
        trigger=TRIGGER_MANUAL,
        run_date=CLOCK.date(),
        days=30,
        pipeline_version="test",
        now=CLOCK - timedelta(minutes=minutes_ago + 5),
    )
    claimed = None
    for _ in range(attempts):  # each attempt is a claim (the worker puts it back in line)
        world.runs.runs[run.id] = dataclasses.replace(world.runs.runs[run.id], status=STATUS_QUEUED)
        claimed = world.runs.claim(TENANT, run.id, now=CLOCK - timedelta(minutes=minutes_ago + 4))
    assert claimed is not None and claimed.started_at is not None
    assert claimed.attempts == attempts
    world.runs.finish(
        TENANT,
        run.id,
        status=STATUS_CHECK_FAILED,
        now=CLOCK - timedelta(minutes=minutes_ago),
        credits=0,
        cost_usd=Decimal("0"),
        brief_hash="b",
        started_at=claimed.started_at,
    )


async def test_a_failed_check_tried_again_keeps_reading_until_its_ideas_arrive(
    world: _World,
) -> None:
    """UX re-check 1: while the worker will try the failed check again, the screen keeps
    reading from the browser and offers «Ver si ya están»."""
    _failed_run(world, minutes_ago=2, attempts=1)
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_CHECK_FAILED and state.waiting
    assert (state.action, state.action_to) == ("Ver si ya están", rd.reels_ideas_vm.ACTION_REREAD)
    assert state.body.endswith("Lo intentamos de nuevo en unos minutos.")
    world.ok_run(finished=CLOCK - timedelta(minutes=1))  # the retry found ideas
    await _tick(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_IDEAS and not state.waiting
    assert world.paid == []


async def test_a_failed_check_with_its_retries_spent_offers_to_create(world: _World) -> None:
    _failed_run(world, minutes_ago=30, attempts=reel_runs.MAX_ATTEMPTS)
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_CHECK_FAILED and not state.waiting
    assert state.body.endswith("Lo intentamos de nuevo el lunes 9.")
    assert (state.action, state.action_to) == (
        "Crear una publicación",
        rd.reels_ideas_vm.ACTION_CREATE,
    )


def test_create_a_publication_goes_back_to_the_create_flow() -> None:
    from .creative_state import CreativeState

    creative = CreativeState()
    creative.gen_mode = "discover"
    fired = CreativeState.open_create_options.fn(creative)
    assert creative.gen_mode == "create" and creative.create_options_open
    assert "create-kind-options" in str(fired)  # on a phone, the options come into view
    creative.gen_mode = "discover"
    creative.is_submitting = True  # a piece is being created (`gen_generating`)
    assert CreativeState.open_create_options.fn(creative) is None
    assert creative.gen_mode == "discover"  # never while a piece is being made


async def test_a_failed_opened_mark_never_costs_the_owner_the_screen(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(reel_runs, "mark_opened", broken, raising=False)
    world.ok_run()
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.screen == rd.reels_ideas_vm.SCREEN_IDEAS and state.load_error == ""


async def test_an_unreadable_database_says_try_again_and_reads_again(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_: Any, **__: Any) -> Any:
        raise RuntimeError("connection refused")

    monkeypatch.setattr(rd, "load_ideas", down)
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.load_error == rd.reels_ideas_vm.LOAD_ERROR and state.screen == ""
    assert world.paid == []


async def test_a_read_for_a_tenant_that_logged_out_never_paints(world: _World) -> None:
    world.ok_run()
    state, proxy = _screen_state()
    real_get_state = proxy.get_state

    async def logged_out_meanwhile(cls: Any) -> Any:
        auth = await real_get_state(cls)
        if state._load_id and world.reads:  # after the read: another session now
            auth.session_tenant_id = "c0000000-0000-4000-8000-000000000003"
        return auth

    object.__setattr__(proxy, "get_state", logged_out_meanwhile)
    await _open(proxy)
    assert state.screen == "" and state.reels == []


# --------------------------------------------------------------------------------------
# the view
# --------------------------------------------------------------------------------------


def test_the_view_has_every_state_and_nothing_that_pays() -> None:
    import inspect

    from . import discover_reels
    from .discover_reels import discover_view

    rendered = str(discover_view().render())
    assert "q-dr-grid" in rendered and "Detalles" in rendered
    assert "Hacer uno parecido" in rendered and "Lo que se dice" in rendered
    assert "Replicar" not in rendered and "replicar" not in rendered
    assert "aria-busy" in rendered.replace("ariaBusy", "aria-busy")  # skeletons, not a spinner
    for gone in ("Actualizar", '"Leer"', "Ver transcripci", "Esta semana", "Este mes"):
        assert gone not in rendered, gone  # «Actualizar», 90 días, the paid transcript
    for gone in ("Todos los referentes", "Plataforma", "cargo extra", "fromNow"):
        assert gone not in rendered, gone
    source = inspect.getsource(discover_reels)
    for door in ("cached_discover", "discover(", "transcript_for", "load_quarter", "metered"):
        assert door not in source, door
    # the one clock is the «preparando» screen's: no heartbeat anywhere else
    # the one browser clock, mounted only while the screen waits
    assert source.count("interval=") == 1
    view_source = inspect.getsource(discover_reels.discover_view)
    assert "_ticker()" in view_source and "DiscoverReelsState.waiting" in view_source
    # UX re-check 1: the failures' «Crear una publicación» goes back to the create flow
    assert "open_create_options" in rendered
    # UX review 4: the empty states lead to «Negocios parecidos al tuyo» and back
    assert "/brand/kit?seccion=referentes&volver=%2Fcreate%3Fmodo%3Dideas" in rendered
    # founder, 2026-11-04: a newer failed run over stored ideas is said calmly
    ideas_source = inspect.getsource(discover_reels._ideas)
    assert '"info"' in ideas_source and '"warn"' not in ideas_source


def test_a_reel_plays_inside_its_card_one_at_a_time() -> None:
    """§ 2026-10-15: no dialog — the card swaps its cover for the network's player."""
    from .discover_reels import DiscoverReelsState, discover_view

    state = DiscoverReelsState()
    state.play("instagram:A")
    state.play("tiktok:7")  # starting another stops the first (its iframe unmounts)
    assert state.playing_key == "tiktok:7"
    state.leave()  # leaving the view stops it too
    assert state.playing_key == ""
    rendered = str(discover_view().render())
    assert '"video"' in rendered and "iframe" in rendered and "q-dr-more-panel" in rendered
    # the reel plays in its card, never in a dialog (RF-02's phone sheet is the filter
    # bar's, not the player's)
    import reflex as rx

    from .discover_reels import _reel_tile

    tile = str(rx.foreach(DiscoverReelsState.reels, _reel_tile).render())
    assert "iframe" in tile and "dialog" not in tile.lower()
    state.video_failed("tiktok:7")
    state.video_failed("tiktok:7")
    assert state.failed_videos == ["tiktok:7"]  # its MP4 died: the embed takes over
    state.cover_failed("instagram:A")
    state.cover_failed("instagram:A")
    assert state.failed_covers == ["instagram:A"]  # its cover expired: the placeholder
    state.toggle_details("instagram:A")
    state.toggle_details("tiktok:7")
    state.toggle_details("instagram:A")
    assert state.expanded == ["tiktok:7"]


def test_a_card_whose_cover_fails_shows_the_placeholder() -> None:
    import reflex as rx

    from .discover_reels import DiscoverReelsState, _reel_tile

    rendered = str(rx.foreach(DiscoverReelsState.reels, _reel_tile).render())
    assert "onError" in rendered and "cover_failed" in rendered
    assert "failed_covers" in rendered and "film" in rendered.lower()


def test_the_cards_stay_on_the_backend_and_only_the_product_reaches_the_browser() -> None:
    from .discover_reels import DiscoverReelsState

    state = DiscoverReelsState()
    state._cards = [
        {"key": "instagram:A", "affinity": "producto"},
        {"key": "instagram:B", "affinity": "categoria"},
        {"key": "instagram:C", "affinity": "rubro"},  # never shown
    ]
    assert [c["key"] for c in state.reels] == ["instagram:A", "instagram:B"]
    assert "_cards" in DiscoverReelsState.get_fields()
    assert "_cards" not in DiscoverReelsState.vars
    deps = DiscoverReelsState.computed_vars["reels"]._deps(objclass=DiscoverReelsState)
    assert "_cards" in deps[DiscoverReelsState.get_full_name()]  # it recomputes on a read


def test_the_adapter_never_reaches_a_paid_door() -> None:
    """Nothing in the app's door to the stored ideas reads the vendor or asks the model."""
    import inspect

    source = inspect.getsource(rd)
    for door in ("scrapecreators", "review_reels", "reel_runs.run(", "cached_discover"):
        assert door not in source, door


# --------------------------------------------------------------------------------------
# RF-02 (m-25119460): the filter bar and «Más reels revisados»
# --------------------------------------------------------------------------------------


def _reviewed(
    world: _World,
    specs: list[tuple[str, str, str, float | None]],
    *,
    cover_url: str | None = None,
    read_at: datetime = MONDAY - timedelta(hours=1),
) -> None:
    """Reels the run reviewed and KEPT but did not make ideas: `(network, handle,
    reel_id, duration_s)`, judged for the shown run's brief (`b`)."""
    stored = [
        PublicReel(
            network=network,
            reel_id=reel_id,
            handle=handle,
            taken_at=MONDAY - timedelta(days=5),
            # the cover's link is read with the figures (`cover_url_at` = `metrics_at`)
            metrics_at=read_at,
            parser_version=1,
            caption="Smash burger",
            views=1_000 - n,
            duration_s=duration,
            cover_url=cover_url,
        )
        for n, (network, handle, reel_id, duration) in enumerate(specs)
    ]
    world.runs.upsert_reels(TENANT, stored)
    world.runs.save_verdicts(
        TENANT,
        world.brand,
        [
            NewVerdict(
                network=reel.network,
                reel_id=reel.reel_id,
                brief_hash="b",
                input_hash=f"i{reel.reel_id}",
                fits=True,
                model_id="claude",
                prompt_version="p",
                affinity="producto",
            )
            for reel in stored
        ],
    )


async def _filter(proxy: _Proxy, asked: Any) -> None:
    """A filter event's answer: when it asks for a read (`refilter`), run it."""
    from .discover_reels import DiscoverReelsState

    if asked is not None:
        await DiscoverReelsState.refilter.fn(proxy)


async def test_filtering_reads_what_is_stored_and_never_pays(world: _World) -> None:
    """«Canal», «Duración»: one more read of what is stored — never the vendor, the model,
    a first run or the «last opened» mark; the ideas are RF-01's `ideas`, filtered."""
    world.ok_run()
    _reviewed(
        world,
        [
            ("instagram", "foodie", "M1", 12.0),
            ("instagram", "makeupqueen", "M2", 40.0),
            ("tiktok", "vecino", "T1", 20.0),
        ],
    )
    state, proxy = _screen_state()
    await _open(proxy)
    assert [c["key"] for c in state.reels] == ["instagram:R0", "instagram:R1"]
    assert [c["key"] for c in state.more_reels] == ["instagram:M1", "instagram:M2", "tiktok:T1"]
    assert state.filter_values == {
        "network": "Todos",
        "account": "Todas",
        "duration": "Todas",
        "region": "Todos",
    }
    opened, writes = list(world.opened), world.runs.writes

    await _filter(proxy, state.set_filter("network", "tiktok"))
    assert state.filter_network == "tiktok" and state.filters_on
    assert state.reels == [] and [c["key"] for c in state.more_reels] == ["tiktok:T1"]
    assert state.screen == rd.reels_ideas_vm.SCREEN_IDEAS and state.empty_kind == ""

    await _filter(proxy, state.set_filter("network", ""))
    await _filter(proxy, state.set_filter("duration", "lt15"))
    assert [c["key"] for c in state.more_reels] == ["instagram:M1"]
    assert state.filter_values["duration"] == "Menos de 15 segundos"

    assert world.paid == [] and world.first_runs == [] and world.opened == opened
    assert world.runs.writes == writes  # read-only
    assert world.reads[0] is True and set(world.reads[1:]) == {False}  # never queues


async def test_no_empty_state_flashes_while_a_filter_is_applied(world: _World) -> None:
    """Deivid, 2026-11-26: a Duración filter that left nothing, then «Todas» — for a moment
    «Elegir cuentas» flashed: the bar's new values reached the screen before the read
    began, and were judged against the old (empty) lists. Now the change itself marks the
    read in flight, and no empty state nor note shows until the new lists land."""
    world.ok_run()
    _reviewed(world, [("tiktok", "vecino", "T1", 20.0)])
    state, proxy = _screen_state()
    await _open(proxy)
    await _filter(proxy, state.set_filter("network", "tiktok"))
    await _filter(proxy, state.set_filter("duration", "gte60"))
    assert state.reels == [] and state.more_reels == []
    assert state.empty_kind == reels_filters_vm.EMPTY_FILTERS and not state.filtering
    # «Todas»: the handler's own state change, before the read runs
    asked = state.set_filter("duration", "")
    assert state.filtering  # same delta as the new value
    assert state.empty_kind == "" and not state.no_ideas_left and not state.no_ideas_filtered
    for handler in (lambda: state.toggle_account("tiktok:vecino"), state.reset_filters):
        state.filtering = False
        if handler() is not None:
            assert state.filtering
    state.filtering = True
    await _filter(proxy, asked)  # the new lists land
    assert not state.filtering and [c["key"] for c in state.more_reels] == ["tiktok:T1"]
    assert state.empty_kind == ""
    # a newer full read supersedes a filtered one: the screen never stays busy
    state.filtering = True
    await _open(proxy)
    assert not state.filtering


async def test_reset_brings_everything_back_to_all(world: _World) -> None:
    world.ok_run()
    _reviewed(world, [("tiktok", "vecino", "T1", 20.0)])
    state, proxy = _screen_state()
    await _open(proxy)
    await _filter(proxy, state.set_filter("network", "tiktok"))
    await _filter(proxy, state.set_filter("duration", "gte60"))
    assert state.empty_kind == reels_filters_vm.EMPTY_FILTERS  # nothing left: said
    await _filter(proxy, state.reset_filters())
    assert not state.filters_on and state.empty_kind == ""
    assert set(state.filter_values.values()) == {"Todos", "Todas"}
    assert [c["key"] for c in state.reels] == ["instagram:R0", "instagram:R1"]
    assert [c["key"] for c in state.more_reels] == ["tiktok:T1"]
    assert state.reset_filters() is None  # nothing to reset: no read


async def test_accounts_one_or_several_from_the_labelled_ones(world: _World) -> None:
    world.ok_run()
    _reviewed(
        world,
        [("instagram", "makeupqueen", "M2", 40.0), ("tiktok", "vecino", "T1", 20.0)],
    )
    state, proxy = _screen_state()
    await _open(proxy)
    # labelled accounts on a network only, of the side on screen (Deivid, 2026-11-27:
    # inspiring and competitors never mix); never `otro:sinredes`
    assert [o["key"] for o in state.account_options] == [
        "instagram:foodie",
        "instagram:makeupqueen",
        "tiktok:vecino",
    ]
    assert state.toggle_account("tiktok:rival") is None  # the other side's: not offered
    await _filter(proxy, state.toggle_account("tiktok:vecino"))
    await _filter(proxy, state.toggle_account("instagram:foodie"))
    assert state.filter_values["account"] == "2 cuentas"
    assert [c["key"] for c in state.reels] == ["instagram:R0", "instagram:R1"]
    assert [c["key"] for c in state.more_reels] == ["tiktok:T1"]
    assert state.toggle_account("instagram:stranger") is None  # not offered: no read
    await _filter(proxy, state.all_accounts())
    assert state.filter_accounts == [] and len(state.more_reels) == 2
    assert world.paid == []


async def test_competitors_before_rf05_say_they_are_coming(world: _World) -> None:
    """No `competencia` account read yet: the competitors' side says so plainly."""
    world.ok_run()
    state, proxy = _screen_state()
    await _open(proxy)
    await _filter(proxy, state.toggle_side())
    assert state.filter_kind == "competencia"
    assert [o["key"] for o in state.account_options] == ["tiktok:rival"]
    assert state.reels == [] and state.more_reels == []
    assert state.screen == rd.reels_ideas_vm.SCREEN_IDEAS  # the run still has ideas
    assert state.empty_kind == reels_filters_vm.EMPTY_COMPETITORS
    # its way on, «Ver cuentas que te inspiran»: Inspiradores, no competitor account left
    await _filter(proxy, state.toggle_account("tiktok:rival"))
    await _filter(proxy, state.show_inspiring())
    assert (state.filter_kind, state.filter_accounts) == ("referente", [])
    assert [c["key"] for c in state.reels] == ["instagram:R0", "instagram:R1"]
    assert state.empty_kind == ""
    assert world.paid == []


async def test_one_list_of_16_ideas_first_then_ver_mas(world: _World) -> None:
    """RF-13 (Deivid, 2026-11-25): one list — the 2 ideas first, then 14 reviewed reels,
    16 in all — and «Ver más» brings the next 16 while more exist; free."""
    from .discover_reels import DiscoverReelsState

    world.ok_run()
    _reviewed(world, [("instagram", "foodie", f"M{n:02d}", 20.0) for n in range(31)])
    state, proxy = _screen_state()
    await _open(proxy)
    assert [c["key"] for c in state.reels] == ["instagram:R0", "instagram:R1"]
    assert len(state.reels) + len(state.more_reels) == reels_filters_vm.LIST_PAGE == 16
    assert state.more_reels[0]["id"] == "M00" and state.has_more
    # while a filtered read is in flight (Enter on the focused button) nothing is paged:
    # that read restarts the list and its offset
    state.filtering = True
    await DiscoverReelsState.load_more.fn(proxy)
    assert len(state.more_reels) == 14 and world.reads == [True]
    state.filtering = False
    await DiscoverReelsState.load_more.fn(proxy)  # the next 16: from the 15th reviewed
    assert len(state.more_reels) == 30 and state.has_more
    await DiscoverReelsState.load_more.fn(proxy)
    assert len(state.more_reels) == 31 and not state.has_more
    assert [c["id"] for c in state.more_reels] == [f"M{n:02d}" for n in range(31)]  # none twice
    # a reel of the second list never offers «Hacer uno parecido» (its video was not kept)
    assert {c["can_replicate"] for c in state.more_reels} == {""}
    assert world.paid == [] and world.first_runs == []


async def test_an_expired_cover_of_an_older_reel_shows_the_placeholder(world: _World) -> None:
    """Only the ideas keep a copy of their cover (R2); an older reel's CDN link lives ~4
    days: past it the card gets no picture — the placeholder, never a broken image."""
    world.ok_run()
    cover = "https://scontent.cdninstagram.com/v/{}.jpg"
    _reviewed(
        world,
        [("instagram", "foodie", "OLD", 20.0)],
        cover_url=cover.format("old"),
        read_at=CLOCK - timedelta(days=5),
    )
    _reviewed(
        world,
        [("instagram", "foodie", "NEW", 20.0)],
        cover_url=cover.format("new"),
        read_at=CLOCK - timedelta(days=1),
    )
    state, proxy = _screen_state()
    await _open(proxy)
    covers = {c["id"]: c["cover"] for c in state.more_reels}
    assert covers["OLD"] == ""  # the placeholder, «La imagen ya no está disponible»
    assert covers["NEW"].startswith("/avatar/reel/instagram/NEW?")  # still fresh: shown


async def test_a_business_never_sees_another_ones_reels_or_accounts(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two businesses on the same screen: B sees none of A's reels, accounts or filters —
    every read is scoped by the logged-in tenant."""
    from . import discover_reels

    world.ok_run()
    _reviewed(world, [("tiktok", "vecino", "T1", 20.0)])
    other = UUID("b0000000-0000-4000-8000-000000000002")
    other_brand = uuid4()
    world.repo.add_brand(tenant_id=other, brand_id=other_brand)
    monkeypatch.setattr(
        discover_reels,
        "default_brand_id",
        lambda tenant: world.brand if tenant == TENANT else other_brand,
    )
    state, proxy = _screen_state()
    await _open(proxy)
    await _filter(proxy, state.set_filter("network", "tiktok"))
    assert state.more_reels and state.account_options
    proxy.auth.session_tenant_id = str(other)  # another business logs in, same tab
    await _open(proxy)
    assert state.reels == [] and state.more_reels == [] and state.account_options == []
    assert not state.filters_on  # A's filters are not B's
    assert state.screen != rd.reels_ideas_vm.SCREEN_IDEAS


def test_the_bar_has_every_filter_in_plain_spanish(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    import reflex as rx

    from . import discover_accounts_view
    from .discover_reels import discover_view

    # the bar's words only: «Descubrir cuentas nuevas» (RF-07a) has its own «Región» filter
    monkeypatch.setattr(
        discover_accounts_view, "discover_accounts_drawers", lambda **_: rx.fragment()
    )

    rendered = str(discover_view().render())

    def shown(text: str) -> bool:
        """`text` in the render, as is or with its non-ASCII escaped («Duraci\\u00f3n»)."""
        escaped = json.dumps(text)[1:-1]
        return any(form in rendered for form in (text, escaped, escaped.replace("\\", "\\\\")))

    for text in (
        "Canal",
        "Cuenta",
        "Duración",
        "Restablecer filtros",
        "Instagram",
        "TikTok",
        # the side button's words are state (`side_texts`), not in the render
        "Menos de 15 segundos",
        "De 15 a 30 segundos",
        "De 30 a 60 segundos",
        "Más de 60 segundos",
        "No hay reels con estos filtros. Prueba quitando alguno.",
        "Ver más",
        "La imagen ya no está disponible",
        # RF-02b (m-25119463)
        "País",
    ):
        assert shown(text), text
    # «País»'s options are state (what the business has): before its place is read, none
    from .discover_reels import DiscoverReelsState

    assert [o["label"] for o in DiscoverReelsState().region_options] == ["Todos"]
    assert not shown("Tipo de cuenta")  # no «Tipo» chip (Deivid, 2026-11-27)
    assert '"search"' in rendered and "radiogroup" in rendered  # labelled, focusable
    assert "q-drawer--bottom" in rendered  # the phone's sheet from the bottom
    for gone in ("Ordenar", "Detractor", "Últimos", "Objetivo"):
        assert not shown(gone), gone  # out (decision 2 and 3; RF-11 waits)
    # RF-13: no heading over the list, no line under it (Deivid, 2026-11-25)
    for gone in (
        "Más reels revisados",
        "Pueden haber salido reels nuevos",
        "Estos son solo para mirar",
        "Ninguna idea coincide",
    ):
        assert not shown(gone), gone


def test_the_bar_is_drawn_with_the_system_only() -> None:
    """RF-13 (m-25120327): no `.q-rf-*` rule or class left — the bar, its dropdowns, the
    chips, the sheet and the option rows are Radix pieces under the Liquid Glass skin
    and the `drawer` primitive; no box behind the bar; 44 px targets; the unchecked boxes
    and rings are drawn; the focus goes back to the chip that opened the sheet."""
    import inspect

    from . import discover_reels

    rendered = str(discover_reels.discover_view().render())
    assets = Path(__file__).resolve().parent.parent / "assets"
    for sheet in assets.glob("*.css"):
        assert ".q-rf-" not in sheet.read_text(encoding="utf-8"), sheet.name
    assert "q-rf-" not in rendered and "q-rf-" not in inspect.getsource(discover_reels)
    bar = inspect.getsource(discover_reels._filter_bar)
    import re

    for gone in ("position", "sticky", "rx.el.button", "rx.color("):
        assert gone not in bar, gone  # nothing of its own
    assert not re.search(r"#[0-9a-fA-F]{3,8}", bar)  # no colour written by hand
    # Deivid 2026-11-26: a soft panel of the system behind the filters — never the dark
    # box he took away (`--q-dialog-fill`)
    assert "background=T.CARD_BG" in bar and "border_radius=T.RADIUS_CARD" in bar
    assert "q-dialog-fill" not in bar
    row = inspect.getsource(discover_reels._option_row)
    assert 'variant="ghost"' in row and "min_height=_TARGET" in row and "role=role" in row
    # Deivid 2026-11-26: mark and words on the left edge, under the group's name — the
    # system's class, since Radix's base button centres a button's content
    assert "class_name=_OPTION_CLASS" in row and 'padding="0.35rem 0.75rem"' in row
    css = (Path(__file__).resolve().parent.parent / "assets" / "qualify-creative.css").read_text(
        encoding="utf-8"
    )
    assert f".{discover_reels._OPTION_CLASS}.rt-Button {{ justify-content: flex-start;" in css
    assert discover_reels._MARKS == {
        "radio": ("circle-dot", "circle"),
        "checkbox": ("square-check", "square"),  # an empty box when not chosen
    }
    assert discover_reels._TARGET == "44px"
    button = inspect.getsource(discover_reels._filter_button)
    assert "rx.button(" in button and "min_height=_TARGET" in button
    # never cut off, never broken letter by letter: a real ellipsis (Radix's `truncate`
    # reaches Reflex 0.10 as an invalid CSS rule — the bug seen live at 375 px)
    assert "**_ELLIPSIS" in inspect.getsource(discover_reels._chip_face)
    assert 'flex="1 1 auto"' in button and 'overflow="hidden"' in button  # never past its share
    assert "**_ELLIPSIS" in inspect.getsource(discover_reels._filters_button)
    assert "truncate=" not in inspect.getsource(discover_reels)
    assert '"truncate"' not in rendered
    assert discover_reels._ELLIPSIS == {
        "white_space": "nowrap",
        "overflow": "hidden",
        "text_overflow": "ellipsis",
    }
    assert "white-space" in rendered or "whiteSpace" in rendered
    # the sheet gives the focus back to «Filtros», however it closes
    assert discover_reels.FILTERS_BUTTON_ID in rendered
    assert discover_reels.FILTERS_BUTTON_ID in discover_reels.SHEET_FOCUS_SCRIPT
    assert "SHEET_FOCUS_SCRIPT" in inspect.getsource(discover_reels._sheet)
    ideas = inspect.getsource(discover_reels._ideas)
    assert "S.title" not in ideas and "S.body" not in ideas  # «Ideas de hace N días» gone
    assert "section(" not in ideas and "_pager()" in ideas


async def test_no_idea_left_but_reviewed_reels_says_so_never_a_dead_end(world: _World) -> None:
    """RF-13 review: no idea left with no filter on, reviewed reels shown — the list says
    why none offers «Hacer uno parecido» and how to get ideas («Elegir cuentas»)."""
    import inspect

    from . import discover_reels

    world.ok_run(ideas=0)
    _reviewed(world, [("instagram", "foodie", "M1", 12.0)])
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.reels == [] and len(state.more_reels) == 1 and state.empty_kind == ""
    assert state.no_ideas_left
    await _filter(proxy, state.set_filter("network", "instagram"))
    assert not state.no_ideas_left  # a filter left the ideas out: nothing to explain
    ideas = inspect.getsource(discover_reels._ideas)
    assert "S.no_ideas_left" in ideas and "_no_ideas_left()" in ideas
    shown = inspect.getsource(discover_reels._no_ideas_left)
    assert "NO_IDEAS_LEFT_ACTION" in shown and "ACCOUNTS_HREF" in shown


def test_a_reviewed_reel_says_it_is_only_to_look_at() -> None:
    """ux-designer on RF-13 (Deivid, 2026-11-26): where an idea has «Hacer uno parecido»,
    a reviewed reel has a grey line — styled as `CANNOT_REPLICATE` — saying why not."""
    import inspect

    from . import discover_reels

    assert reels_filters_vm.MORE_ONLY_LOOK == (
        "Este es solo para inspirarte: no se puede hacer uno parecido."
    )
    tile = inspect.getsource(discover_reels._tile)
    more = tile[tile.index("if more:") : tile.index("else:")]
    assert "MORE_ONLY_LOOK" in more and "q-dr-replicate-help" in more
    assert "T.TEXT_MUTED" in more and 'size="2"' in more
    rendered = str(discover_reels.discover_view().render())
    assert "solo para inspirarte" in rendered


async def test_filters_that_leave_no_idea_to_make_again_say_so(world: _World) -> None:
    """ux-designer on RF-13: a filter on and no idea that can be made again — the place of
    «Ya no quedan ideas…» says it, with no new button (the bar has «Restablecer
    filtros»); with no filter on, that note is not shown."""
    import inspect

    from . import discover_reels

    world.ok_run()
    _reviewed(world, [("tiktok", "vecino", "T1", 20.0)])
    state, proxy = _screen_state()
    await _open(proxy)
    assert not state.no_ideas_filtered and not state.no_ideas_left  # ideas, no filter
    await _filter(proxy, state.set_filter("network", "tiktok"))
    assert state.reels == [] and state.more_reels and state.empty_kind == ""
    assert state.no_ideas_filtered and not state.no_ideas_left
    await _filter(proxy, state.reset_filters())
    assert not state.no_ideas_filtered
    # a filter that keeps ideas, even ones whose video was not kept (their own card says
    # `CANNOT_REPLICATE`): nothing to ask — never «Quita alguno» over visible ideas
    await _filter(proxy, state.set_filter("network", "instagram"))
    assert state.reels
    state._cards = [{**c, "can_replicate": ""} for c in state._cards]
    assert not state.no_ideas_filtered
    assert reels_filters_vm.NO_IDEAS_FILTERED == (
        "Con estos filtros no queda ninguna idea para hacer uno parecido. Quita alguno para verlas."
    )
    ideas = inspect.getsource(discover_reels._ideas)
    note = ideas[ideas.index("S.no_ideas_filtered") : ideas.index("grid,")]
    assert "NO_IDEAS_FILTERED" in note and "rx.button" not in note


async def test_the_list_ends_with_the_next_monday(world: _World) -> None:
    """ux-designer on RF-13: once nothing is left to page, a grey centred line under the
    list says when the next ideas come; while «Ver más» has more, it is not shown."""
    import inspect
    import re

    from . import discover_reels
    from .discover_reels import DiscoverReelsState

    world.ok_run()
    _reviewed(world, [("instagram", "foodie", f"M{n:02d}", 20.0) for n in range(20)])
    state, proxy = _screen_state()
    await _open(proxy)
    assert re.fullmatch(
        r"Eso es todo por ahora\. Las próximas ideas llegan el lunes \d{1,2}\.", state.end_note
    )
    assert state.has_more  # the line waits under «Ver más»
    await DiscoverReelsState.load_more.fn(proxy)
    assert not state.has_more and state.end_note
    pager = inspect.getsource(discover_reels._pager)
    end = pager[pager.index("S.has_more,") :]
    assert end.index("rx.button(") < end.index("S.end_note")  # the else of has_more
    assert 'S.end_note != ""' in pager and 'text_align="center"' in pager
    # no date, no line: a screen without ideas leaves it empty
    assert rd.reels_ideas_vm.IdeasScreen(rd.reels_ideas_vm.SCREEN_NO_IDEAS).end_note == ""


async def test_ideas_hide_the_no_ideas_note(world: _World) -> None:
    world.ok_run()
    _reviewed(world, [("instagram", "foodie", "M1", 12.0)])
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.reels and not state.no_ideas_left


def test_a_chip_shows_one_word_and_names_itself_in_full() -> None:
    """RF-13 (Deivid 2026-11-26): a desktop chip shows its short name with no filter
    («Tipo», not «Tipo de cuenta») and only its value with one; a screen reader and
    `title` get the full «Tipo de cuenta: Todos». The popovers keep the long words."""
    import inspect

    from . import discover_reels

    assert reels_filters_vm.CHIP_LABELS == {
        "network": "Canal",
        "kind": "Tipo",
        "account": "Cuenta",
        "duration": "Duración",
        "region": "País",
    }
    face = inspect.getsource(discover_reels._chip_face)
    # the face is the state's `chip_texts` (`reels_filters_vm.phone_chip`, tested there)
    assert "_chip_text(axis)" in face
    assert "AXIS_LABELS" not in face  # never «Tipo de cuenta» on a chip's face
    button = inspect.getsource(discover_reels._filter_button)
    assert "*_chip_face(axis)" in button
    assert "aria_label=_chip_text(axis, name=True)" in button
    assert "title=_chip_text(axis, name=True)" in button
    assert 'variant=rx.cond(on, "soft", "surface")' in button
    # like a select (Deivid, 2026-11-26): the filters share the width in equal parts,
    # the word on the left and the chevron on the right
    for needed in ('flex="1 1 auto"', 'justify_content="space-between"', "min_width=_CHIP_MIN"):
        assert needed in button, needed
    # the popovers' options keep the long words («Menos de 15 segundos»)
    assert "_axis_options(axis, close=True)" in inspect.getsource(discover_reels._dropdown)
    assert "_single_options(axis, close=close)" in inspect.getsource(discover_reels._axis_options)


async def test_the_chip_texts_follow_the_filters(world: _World) -> None:
    """`chip_texts`: what the chips say and are named, from the bar's values."""
    world.ok_run()
    state, proxy = _screen_state()
    await _open(proxy)
    assert "kind" not in state.chip_texts  # no «Tipo» chip (Deivid, 2026-11-27)
    assert state.side_texts["face"] == "Competidores"
    await _filter(proxy, state.toggle_side())
    await _filter(proxy, state.set_filter("duration", "gte60"))
    assert state.side_texts["face"] == "Inspiraciones" and state.on_competitors
    assert state.chip_texts["duration"] == "> 60 s"
    assert state.chip_texts["duration_name"] == "Duración: > 60 s (más de 60 segundos)"
    assert state.filter_values["duration"] == "Más de 60 segundos"  # the sheet's words


def test_the_wide_bar_is_one_line_that_fills_the_bar() -> None:
    """Deivid, 2026-11-26: a filter on sent chips to a second row at ~1180 px, and then
    the five chips looked crammed in the middle of a wide bar. Now ONE line that never
    wraps (so no chip is ever alone) and fills the bar: the four filters in equal parts,
    then «Competidores» and «Quitar filtros» at their natural width."""
    import inspect

    from . import discover_reels
    from . import reels_competitors_vm as rc

    bar = inspect.getsource(discover_reels._filter_bar)
    wide = bar[: bar.index("class_name=_WIDE_CLASS")]
    order = [
        wide.index("_dropdown(axis)) for axis in reels_filters_vm.AXES)"),
        wide.index("_side_button(chip=False)"),
        wide.index("_reset_button()"),
    ]
    assert order == sorted(order)
    row = bar[bar.index("class_name=_WIDE_CLASS") : bar.index("class_name=_NARROW_CLASS")]
    assert 'wrap="nowrap"' in row and 'width="100%"' in row and 'justify="center"' not in row
    assert "_chip_group" not in inspect.getsource(discover_reels)
    assert discover_reels._CHIP_MIN == "5.5rem"
    # the short words, the long ones in the accessible names (WCAG 2.5.3)
    assert reels_filters_vm.RESET_SHORT == "Quitar filtros" and rc.PICKER_SHORT == "Competidores"
    assert "reels_filters_vm.RESET_SHORT" in inspect.getsource(discover_reels._reset_button)
    side = inspect.getsource(discover_reels._side_button)
    assert "aria_label=S.side_texts" in side and "title=S.side_texts" in side


def test_the_phone_bar_is_filtros_and_competidores_side_by_side() -> None:
    """Deivid, 2026-11-26: on a phone ONE line of equal buttons — «Filtros» (with « · N»)
    and «Competidores»; «Filtros» opens one sheet with every axis under its name, «Quitar
    filtros» and «Listo» in its foot; the focus goes back to «Filtros»."""
    import inspect

    from . import discover_reels

    bar = inspect.getsource(discover_reels._filter_bar)
    phone = bar.split("class_name=_WIDE_CLASS")[1]
    assert "_filters_button()" in phone and "_side_button(chip=True)" in phone
    for gone in ("_chip(", "_reset_button(", "_chip_pair"):
        assert gone not in phone, gone  # no chips, no «Quitar filtros» in the phone's bar
    assert 'wrap="nowrap"' in phone
    # equal parts of the line (room for RF-14's third button)
    assert discover_reels._PHONE_SLOT["flex"] == "1 1 0"
    # which row shows is a container query on the BAR's width, not the window's (Deivid's
    # live tests: at 768 and 1024 px the sidebar and «¿Qué creamos?» leave the bar ~376 px
    # and «Competidores» dropped alone): the two buttons below 700 px of bar, chips above
    import re

    assert "breakpoints" not in inspect.getsource(discover_reels._filter_bar)
    assert "class_name=BAR_CLASS" in bar and "class_name=_NARROW_CLASS" in bar
    css = (Path(__file__).resolve().parent.parent / "assets" / "qualify-creative.css").read_text(
        encoding="utf-8"
    )
    assert ".q-reels-bar { container-type: inline-size; }" in css
    assert ".q-reels-bar .q-reels-bar__wide { display: none; }" in css
    assert ".q-reels-bar .q-reels-bar__narrow { display: flex; }" in css
    query = re.search(r"@container \(min-width: (\d+)px\) \{(.*?)\n\}", css, re.S)
    # RF-02b (2026-11-27): four chips, the side button, two icons and room for «Descubrir
    # cuentas nuevas» (sum in the CSS comment)
    assert query and int(query.group(1)) == discover_reels.WIDE_FROM_PX == 780
    assert ".q-reels-bar .q-reels-bar__wide { display: flex; }" in query.group(2)
    assert ".q-reels-bar .q-reels-bar__narrow { display: none; }" in query.group(2)
    rule_block = css[css.index(".q-reels-bar {") : css.index("@container")]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb|hsl", rule_block)  # no colour by hand
    button = inspect.getsource(discover_reels._filters_button)
    for needed in ('"sliders-horizontal"', "**_PHONE_SLOT", "min_height=_TARGET", "**_ELLIPSIS"):
        assert needed in button, needed
    assert "aria_label=S.filters_texts" in button and "id=FILTERS_BUTTON_ID" in button
    assert "_PHONE_SLOT\n            if chip" in inspect.getsource(discover_reels._side_button)
    sheet = inspect.getsource(discover_reels._sheet)
    assert "_sheet_group(axis)) for axis in reels_filters_vm.AXES" in sheet
    assert "S.filters_on" in sheet and "RESET_SHORT" in sheet and "DONE_LABEL" in sheet
    assert "title=reels_filters_vm.FILTERS_LABEL" in sheet
    group = inspect.getsource(discover_reels._sheet_group)
    assert "AXIS_LABELS[axis]" in group and "close=False" in group  # long words, stays open
    rendered = str(discover_reels._filter_bar().render())
    for axis_name in ("Canal", "Cuenta"):  # (accented names are escaped in the render)
        assert axis_name in rendered


async def test_the_filtros_sheet_stays_open_while_choosing(world: _World) -> None:
    """Every choice applies at once and the sheet stays open; Escape or «Listo» close it;
    «Quitar filtros» resets everything. The button says how many filters are on."""
    world.ok_run()
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.filters_texts == {"face": "Filtros", "name": "Filtros: ninguno activo"}
    state.open_filters()
    assert state.sheet == "all"
    await _filter(proxy, state.set_filter("network", "instagram"))
    assert state.sheet == "all" and state.filter_network == "instagram"
    assert state.filters_texts == {"face": "Filtros · 1", "name": "Filtros: 1 activo"}
    await _filter(proxy, state.set_filter("duration", "lt15"))
    assert state.filters_texts == {"face": "Filtros · 2", "name": "Filtros: 2 activos"}
    state.sheet_changed(False)  # Escape
    assert state.sheet == ""
    state.open_filters()
    await _filter(proxy, state.reset_filters())
    assert not state.filters_on and state.sheet == ""
    state.open_filters()
    state._claim_cards("another-tenant")  # another business: the sheet closes
    assert state.sheet == ""


def test_the_search_button_sits_after_competitors_with_one_live_region() -> None:
    """RF-14, ux-designer (Deivid, 2026-11-26): `radar` icon, before «Quitar filtros» so it
    never moves, «Buscando…» as words and name, one `role="status"` always mounted."""
    import inspect

    from . import discover_reels

    button = inspect.getsource(discover_reels._search_button)
    # Deivid, 2026-11-26: `radar` on both faces (with words and icon-only), never the
    # magnifier of a field to type in, nor `refresh-cw` («Intentar de nuevo»)
    assert button.count('rx.icon("radar"') == 1  # one icon, shared by both faces
    assert 'rx.icon("search"' not in button and 'rx.icon("refresh-cw"' not in button
    rendered = str(discover_reels.discover_view().render())
    assert rendered.count("LucideRadar") == 2  # the wide bar's button and the narrow one
    assert 'aria_hidden="true", display="inline-flex"' in button  # the spinner's role hidden
    assert "S.search_label" in button
    bar = inspect.getsource(discover_reels._filter_bar)
    assert bar.index("_side_button(chip=False)") < bar.index("_search_button(icon_only=False)")
    assert bar.index("_search_button(icon_only=False)") < bar.index("_reset_button()")
    ideas = inspect.getsource(discover_reels._ideas)
    assert ideas.count('role="status"') == 1
    assert 'callout(reels_search_vm.SEARCHING_NOTICE, "info", live=False)' in ideas


def test_quitar_filtros_is_a_44px_icon_last_on_the_wide_bar() -> None:
    """Option B (Deivid, 2026-11-26): on the wide bar «Quitar filtros» is only its icon,
    the 44 px square, named «Quitar filtros» (accessible name and `title`), after the
    search button; the narrow bar keeps it with its words in the panel's foot."""
    import inspect

    from . import discover_reels

    reset = inspect.getsource(discover_reels._reset_button)
    assert "rx.icon_button(" in reset and 'rx.icon("rotate-ccw"' in reset
    assert "min_width=_TARGET" in reset and "min_height=_TARGET" in reset
    assert "aria_label=reels_filters_vm.RESET_SHORT" in reset
    assert "title=reels_filters_vm.RESET_SHORT" in reset
    assert "outline" not in reset  # the skin's own focus ring, never taken away
    # pressed, it goes away with the filters: the focus moves to the search button
    assert "rx.call_script(RESET_FOCUS_SCRIPT)" in reset
    assert discover_reels.SEARCH_BUTTON_ID in discover_reels.RESET_FOCUS_SCRIPT
    bar = inspect.getsource(discover_reels._filter_bar)
    wide = bar[: bar.index("class_name=_WIDE_CLASS")]
    assert wide.index("_search_button(icon_only=False)") < wide.index("_reset_button()")
    assert "RESET_SHORT" in inspect.getsource(discover_reels._sheet)  # words in the foot


async def test_filtros_opens_from_the_right_on_a_wider_window(world: _World) -> None:
    """Option C (Deivid, 2026-11-26): the narrow bar's «Filtros» asks the browser whether
    the window is a phone's (640 px or less): there, the sheet from the bottom; wider,
    the same panel from the right, as «Tus competidores» — two `drawer`s, one open."""
    import inspect

    from . import discover_reels

    assert discover_reels.PHONE_MAX_PX == 640
    assert discover_reels.PHONE_MEDIA == "window.matchMedia('(max-width: 640px)').matches"
    button = inspect.getsource(discover_reels._filters_button)
    assert "rx.call_script(PHONE_MEDIA, callback=S.open_filters)" in button
    bar = inspect.getsource(discover_reels._filter_bar)
    assert "_sheet(bottom=True)" in bar and "_sheet(bottom=False)" in bar
    sheet = inspect.getsource(discover_reels._sheet)
    assert 'side="bottom" if bottom else "right"' in sheet
    assert "S.sheet_bottom if bottom else ~S.sheet_bottom" in sheet
    # however either closes, the focus goes back to «Filtros»
    assert "on_close_auto_focus=rx.call_script(SHEET_FOCUS_SCRIPT)" in sheet
    # rendered: the «Filtros» panel, once from the bottom and once from the right («Tus
    # competidores» lives in «Negocios parecidos al tuyo» now, m-25142823) — and «Descubrir
    # cuentas nuevas» (RF-07a), the same two sides
    rendered = str(discover_reels.discover_view().render())
    assert rendered.count("q-drawer--bottom") == 2
    assert rendered.count('"q-drawer"') == 2

    world.ok_run()
    state, proxy = _screen_state()
    await _open(proxy)
    state.open_filters(False)  # a desktop window
    assert state.sheet == "all" and state.sheet_bottom is False
    state.sheet_changed(False)
    state.open_filters(True)  # a phone
    assert state.sheet == "all" and state.sheet_bottom is True


# --------------------------------------------------------------------------------------
# RF-02b, round of 2026-11-27 (Deivid): «País» = «Todas» / «Tu país» / «Locales», and the
# side button (inspiring ⇄ competitors) instead of the «Tipo» chip
# --------------------------------------------------------------------------------------


def _library_with_places(world: _World, monkeypatch: pytest.MonkeyPatch) -> Any:
    """ONE in-memory RF-01 library for the whole test, so the accounts' countries
    (`creators.region_code`) and sightings (`creator_sightings.term`) set on it are the
    ones every read sees."""
    from qualify_api.referentes import reviewed_reels

    library = reviewed_reels.MemoryReviewedReelsStore(world.runs, world.repo)
    monkeypatch.setattr(reviewed_reels, "default_library", lambda: library)
    return library


async def test_tu_pais_and_locales_narrow_what_is_stored(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A business in Cúcuta, Colombia: «Tu país» keeps the accounts known to be in
    Colombia, «Locales» those seen under a search term naming Cúcuta, «Todas» everything
    (also accounts with no known place). Postgres only: never the vendor, the model, a
    first run nor a write."""
    library = _library_with_places(world, monkeypatch)
    world.home, world.city = "CO", "Cúcuta"
    world.ok_run()  # the ideas are @foodie's, its place unknown
    _reviewed(
        world,
        [("instagram", "makeupqueen", "M2", 40.0), ("tiktok", "vecino", "T1", 20.0)],
    )
    library.set_facts("instagram", "makeupqueen", region="VE")
    library.set_facts("tiktok", "vecino", region="CO")
    library.add_sighting("tiktok", "vecino", "comida cúcuta")
    library.add_sighting("instagram", "makeupqueen", "maquillaje venezuela")
    state, proxy = _screen_state()
    await _open(proxy)
    assert world.city_reads == [(TENANT, world.brand)]
    assert state.region_options == [
        {"value": "", "label": "Todos", "detail": ""},
        {"value": "pais", "label": "Tu país", "detail": "Colombia"},
        {"value": "local", "label": "Locales", "detail": "Cúcuta"},
    ]
    assert state.has_places and state.filter_values["region"] == "Todos"
    assert {c["key"] for c in state.more_reels} == {"instagram:M2", "tiktok:T1"}
    opened, writes = list(world.opened), world.runs.writes

    await _filter(proxy, state.set_filter("region", "pais"))
    assert state.reels == []  # an unknown country never matches
    assert [c["key"] for c in state.more_reels] == ["tiktok:T1"]
    assert state.chip_texts["region"] == "Colombia"
    assert state.chip_texts["region_name"] == "País: Colombia"
    assert state.filters_texts == {"face": "Filtros · 1", "name": "Filtros: 1 activo"}

    await _filter(proxy, state.set_filter("region", "local"))
    assert [c["key"] for c in state.more_reels] == ["tiktok:T1"]
    assert state.chip_texts["region"] == "Cúcuta"
    library.sightings.clear()
    await _filter(proxy, state.set_filter("region", ""))
    await _filter(proxy, state.set_filter("region", "local"))
    assert state.more_reels == [] and state.reels == []
    assert state.empty_kind == reels_filters_vm.EMPTY_FILTERS  # said, never a mute list

    await _filter(proxy, state.reset_filters())
    assert state.filter_region == "" and not state.filters_on
    assert state.filter_kind == "referente"  # «Restablecer filtros» keeps the side
    assert [c["key"] for c in state.reels] == ["instagram:R0", "instagram:R1"]
    assert world.paid == [] and world.first_runs == [] and world.opened == opened
    assert world.runs.writes == writes  # read-only


async def test_pais_shows_only_what_the_business_has(world: _World) -> None:
    """No city: no «Locales»; no country nor city: no «País» at all; a value the business
    no longer offers goes back to «Todas»; another business never keeps the first one's
    places."""
    import inspect

    from . import discover_reels

    world.ok_run()
    world.home, world.city = "UY", ""
    state, proxy = _screen_state()
    await _open(proxy)
    assert [o["value"] for o in state.region_options] == ["", "pais"]
    assert state.region_options[1]["detail"] == "Uruguay" and state.has_places
    state.filter_region = "local"  # a stale value
    world.home = ""
    await _open(proxy)
    assert state.region_options == [{"value": "", "label": "Todos", "detail": ""}]
    assert not state.has_places and state.filter_region == ""
    state.region_options = reels_filters_vm.region_options("Colombia", "Cúcuta")
    state._claim_cards("another-tenant")
    assert [o["value"] for o in state.region_options] == [""]
    assert "_only_with_places(axis, _dropdown(axis))" in inspect.getsource(
        discover_reels._filter_bar
    )
    assert "rx.cond(DiscoverReelsState.has_places" in inspect.getsource(
        discover_reels._only_with_places
    )
    assert world.paid == []


async def test_ver_mas_keeps_the_place(world: _World, monkeypatch: pytest.MonkeyPatch) -> None:
    """«Ver más» reads the next page with the same «País»."""
    from .discover_reels import DiscoverReelsState

    library = _library_with_places(world, monkeypatch)
    world.home, world.city = "CO", "Cúcuta"
    world.ok_run(ideas=0)
    specs = [("tiktok", "vecino", f"T{n}", 20.0) for n in range(20)]
    _reviewed(world, [*specs, ("instagram", "makeupqueen", "M2", 40.0)])
    library.add_sighting("tiktok", "vecino", "#cucutafood")
    state, proxy = _screen_state()
    await _open(proxy)
    await _filter(proxy, state.set_filter("region", "local"))
    assert len(state.more_reels) == reels_filters_vm.LIST_PAGE and state.has_more
    await DiscoverReelsState.load_more.fn(proxy)
    keys = [c["key"] for c in state.more_reels]
    assert len(keys) == 20 and all(k.startswith("tiktok:") for k in keys)
    assert world.paid == []


async def test_the_side_button_switches_and_the_screen_reopens_on_inspirations(
    world: _World,
) -> None:
    """Deivid, 2026-11-27: always opens on the inspiring accounts' reels; «Competidores»
    shows only the competitors' — «Cuenta» then offers only theirs — and «Inspiraciones»
    goes back; leaving the screen and coming back opens on the inspiring side again."""
    world.ok_run()
    state, proxy = _screen_state()
    await _open(proxy)
    assert state.filter_kind == "referente" and not state.on_competitors
    assert state.side_texts == {
        "face": "Competidores",
        "name": "Ver reels de tus competidores",
        "other": "Inspiraciones",
    }
    assert "tiktok:rival" not in [o["key"] for o in state.account_options]
    await _filter(proxy, state.toggle_account("instagram:foodie"))
    await _filter(proxy, state.toggle_side())
    assert state.on_competitors and state.filter_accounts == []  # the other side's account
    assert [o["key"] for o in state.account_options] == ["tiktok:rival"]
    assert state.side_texts["face"] == "Inspiraciones"
    assert not state.filters_on  # the side is not a filter
    assert state.reels == []  # no idea of a competitor
    state.leave()
    assert state.filter_kind == "referente"
    await _open(proxy)
    assert [c["key"] for c in state.reels] == ["instagram:R0", "instagram:R1"]
    assert world.paid == []


def test_the_side_button_is_one_width_and_says_where_it_goes() -> None:
    """LiquidOS rules: a Radix button of the skin, the 44 px target, `soft` on the
    competitors' side; both faces in one grid cell (the other invisible) so the bar never
    jumps; named in full (it contains the face). The search button is untouched."""
    import inspect

    from . import discover_reels

    side = inspect.getsource(discover_reels._side_button)
    for needed in (
        "rx.button(",
        "min_height=_TARGET",
        'variant=rx.cond(on, "soft", "surface")',
        "class_name=_SIDE_CLASS",
        "class_name=_SIDE_GHOST_CLASS",
        'aria_hidden="true"',
        "on_click=S.toggle_side",
    ):
        assert needed in side, needed
    assert "aria_pressed" not in side  # its words change: a pressed state would say it twice
    css = (Path(__file__).resolve().parent.parent / "assets" / "qualify-creative.css").read_text(
        encoding="utf-8"
    )
    assert ".q-reels-side { display: inline-grid;" in css
    assert ".q-reels-side > span { grid-area: 1 / 1;" in css
    assert ".q-reels-side > .q-reels-side__ghost { visibility: hidden; }" in css
    search = inspect.getsource(discover_reels._search_button)
    assert search.count('rx.icon("radar"') == 1


def test_descubrir_cuentas_nuevas_sits_beside_the_side_button() -> None:
    """RF-07a (m-25119467): always on the bar, both sides, every width (Deivid,
    2026-11-27) — on the wide row right after the side button, its icon until
    `DISCOVER_WORDS_FROM_PX` of bar (after the search words); on the narrow row its 44 px
    telescope: [Filtros · N | side | telescope | search]. Not in the «Filtros» panel."""
    import inspect
    import re

    from . import discover_accounts_view, discover_reels

    bar = inspect.getsource(discover_reels._filter_bar)
    wide = bar[bar.index("class_name=_WIDE_CLASS") - 600 : bar.index("class_name=_WIDE_CLASS")]
    assert wide.index("_side_button(chip=False)") < wide.index("accounts_view.bar_button()")
    assert wide.index("accounts_view.bar_button()") < wide.index("_search_button(")
    narrow = bar[bar.index("class_name=_WIDE_CLASS") : bar.index("class_name=_NARROW_CLASS")]
    order = [
        narrow.index("_filters_button()"),
        narrow.index("_side_button(chip=True)"),
        narrow.index("accounts_view.bar_button(narrow=True)"),
        narrow.index("_search_button(icon_only=True)"),
    ]
    assert order == sorted(order)
    assert "accounts_view" not in inspect.getsource(discover_reels._sheet)
    css = (Path(__file__).resolve().parent.parent / "assets" / "qualify-creative.css").read_text(
        encoding="utf-8"
    )
    words = re.search(
        r"@container \(min-width: (\d+)px\) \{\n  \.q-reels-bar \.q-reels-bar__discover-words", css
    )
    assert words and int(words.group(1)) == discover_reels.DISCOVER_WORDS_FROM_PX == 1130
    assert discover_reels.DISCOVER_WORDS_FROM_PX > discover_reels.SEARCH_WORDS_FROM_PX
    assert ".q-reels-bar .q-reels-bar__discover-words { display: none; }" in css
    button = inspect.getsource(discover_accounts_view.bar_button)
    for needed in ("BAR_WORDS_CLASS", "min_height=_TARGET", "aria_label=", "title="):
        assert needed in button
    assert discover_accounts_view.ENTRY_ICON == "telescope"
    # closing the drawer gives the focus back to what opened it
    assert "__qDiscoverOpener" in discover_accounts_view._focus_script(("x",))
    # the narrow row's cut (the sums in the CSS rule): «Filtros» words from 368 px of bar;
    # the side button is its words only there (8e51a998), the telescope and the search
    # are always whole
    found = re.search(
        r"@container \(min-width: (\d+)px\) \{\n(?:  [^\n]*\n)*?  \.q-reels-bar \."
        r"q-reels-bar__filters-words \{ display: inline",
        css,
    )
    assert found and int(found.group(1)) == discover_reels.FILTERS_WORDS_FROM_PX == 368
    assert "q-reels-side__icon" not in css
    narrow_button = inspect.getsource(discover_accounts_view.bar_button)
    assert "rx.icon_button(" in narrow_button and "ENTRY_CHIP_ID" in narrow_button
    app = [
        p
        for p in Path(__file__).resolve().parent.glob("*.py")
        if not p.name.startswith("test_") and p.name != "discover_accounts_view.py"
    ]
    assert not any('"telescope"' in p.read_text(encoding="utf-8") for p in app)


def test_the_search_words_wait_for_a_wider_bar() -> None:
    """RF-14's words show from `SEARCH_WORDS_FROM_PX` of bar."""
    import re

    from . import discover_reels

    css = (Path(__file__).resolve().parent.parent / "assets" / "qualify-creative.css").read_text(
        encoding="utf-8"
    )
    words = re.search(
        r"@container \(min-width: (\d+)px\) \{\n  \.q-reels-bar \.q-reels-bar__search-words", css
    )
    assert words and int(words.group(1)) == discover_reels.SEARCH_WORDS_FROM_PX == 920
    assert discover_reels.SEARCH_WORDS_FROM_PX > discover_reels.WIDE_FROM_PX == 780


def test_the_business_place_is_read_through_its_doors(monkeypatch: pytest.MonkeyPatch) -> None:
    """`business_country`: `tenants.country` through the locale door (`tenant_session`);
    `business_city`: the Brand Kit's `connect.city`; unreadable, "" — the option only
    disappears."""
    from qualify_api.tenancy import locale

    tenant, brand = uuid4(), uuid4()
    monkeypatch.setattr(
        locale,
        "read_business_locale",
        lambda t: locale.BusinessLocale(country="ve", timezone="America/Caracas", currency="USD"),
    )
    assert rd.business_country(tenant) == "VE"
    monkeypatch.setattr(locale, "read_business_locale", lambda t: None)
    assert rd.business_country(tenant) == ""

    def broken(*_: Any) -> Any:
        raise RuntimeError("db down")

    monkeypatch.setattr(locale, "read_business_locale", broken)
    assert rd.business_country(tenant) == ""
    assert rd.country_name("CO") == "Colombia" and rd.country_name("AR") == ""
    seen: list[tuple[UUID, UUID]] = []

    def connect(t: UUID, b: UUID) -> dict[str, str]:
        seen.append((t, b))
        return {"city": "  San  Cristóbal "}

    assert rd.business_city(tenant, brand, connect=connect) == "San Cristóbal"
    assert seen == [(tenant, brand)]
    assert rd.business_city(tenant, brand, connect=lambda t, b: {}) == ""
    assert rd.business_city(tenant, brand, connect=broken) == ""


# --------------------------------------------------------------------------------------
# RF-09 (m-25119466): the badges reach every list of the screen
# --------------------------------------------------------------------------------------


async def test_the_badges_reach_the_ideas_the_reviewed_reels_and_the_next_page(
    world: _World,
) -> None:
    """«En ascenso · x5» on a reviewed reel of the first page and on the same reel read by
    «Ver más» (`more_reviewed`); every card carries the badge keys (empty when not
    earned) next to its analysis pill — read from what is stored, never paid."""
    world.ok_run()
    _reviewed(world, [("instagram", "foodie", f"F{n}", 12.0) for n in range(4)])
    star = world.runs.reels[("instagram", "F0")]
    world.runs.upsert_reels(TENANT, [dataclasses.replace(star, views=5_000, metrics_at=MONDAY)])
    state, proxy = _screen_state()
    await _open(proxy)
    rising = {c["key"]: c["lift_figure"] for c in state.more_reels if c["rising"]}
    assert rising == {"instagram:F0": "x5"}
    (f0,) = [c for c in state.more_reels if c["key"] == "instagram:F0"]
    assert f0["cover_label"] == (
        "Ver el reel aquí. En ascenso: 5 veces las vistas que suele tener esta cuenta."
    )
    # the ideas get theirs too, next to their analysis pill; the figure only with the badge
    assert state.reels and all("analysis" in card for card in state.reels)
    assert any(card["lift_figure"] for card in state.reels)  # an idea of `ok_run` rises
    for card in [*state.reels, *state.more_reels]:
        assert (card["rising"] != "") == (card["lift_figure"] != "") and card["top_rubro"] == ""
        assert card["cover_label"].startswith("Ver el reel aquí")
    cards, _ = rd.more_reviewed(TENANT, world.brand, offset=0)
    assert [c["lift_figure"] for c in cards if c["key"] == "instagram:F0"] == ["x5"]
    assert world.paid == []
