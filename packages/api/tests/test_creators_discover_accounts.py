"""«Descubrir cuentas nuevas», offline (RF-07a, m-25119467).

Pins: only accounts the brand has not labeled (detractors included) are offered; a follow
is the owner's click, writes `referente`/`competencia` once and hides the account; filters,
default order and pagination; the `few_results` signal for RF-07b; two businesses never
see each other's labels; the module cannot reach a paid vendor.
"""

from __future__ import annotations

import ast
import inspect
from uuid import UUID, uuid4

import pytest

from qualify_api.creators import discover_accounts as da
from qualify_api.creators.discover_accounts import (
    DiscoveredAccount,
    DiscoverFilters,
    MemoryDiscoverStore,
    follow_account,
)
from qualify_api.referentes.repository import MemoryReferentesRepository


def _acc(handle: str, **facts: object) -> DiscoveredAccount:
    return DiscoveredAccount(network=str(facts.pop("network", "instagram")), handle=handle, **facts)  # type: ignore[arg-type]


def _world(*accounts: DiscoveredAccount) -> tuple[MemoryDiscoverStore, UUID, UUID]:
    repo = MemoryReferentesRepository()
    tenant, brand = uuid4(), uuid4()
    repo.add_brand(tenant_id=tenant, brand_id=brand)
    store = MemoryDiscoverStore(labels_repo=repo, brands={brand: tenant})
    for account in accounts:
        store.add(account)
    return store, tenant, brand


def _handles(store: MemoryDiscoverStore, tenant: UUID, brand: UUID, **kw: object) -> list[str]:
    filters = kw.pop("filters", DiscoverFilters())
    page = store.page(tenant_id=tenant, brand_id=brand, filters=filters, **kw)  # type: ignore[arg-type]
    return [a.handle for a in page.accounts]


def test_exact_client_texts() -> None:
    assert da.TITLE == "Descubrir cuentas nuevas"
    assert da.FOLLOW_AS_INSPIRATION == "Seguir como inspiración"
    assert da.FOLLOW_AS_COMPETITOR == "Seguir como competidor"
    assert da.EMPTY_TEXT == "Todavía no encontramos cuentas nuevas con estos filtros."
    assert da.FOLLOW_BUTTONS == {
        "referente": "Seguir como inspiración",
        "competencia": "Seguir como competidor",
    }


def test_labeled_accounts_never_offered_detractor_included() -> None:
    store, tenant, brand = _world(_acc("ref"), _acc("comp"), _acc("det"), _acc("nueva"))
    repo = store.labels_repo
    for handle, label in (("ref", "referente"), ("comp", "competencia"), ("det", "detractor")):
        repo.set_label(
            tenant_id=tenant, brand_id=brand, network="instagram", handle=handle, label=label
        )
    assert _handles(store, tenant, brand) == ["nueva"]


def test_follow_labels_and_hides_account() -> None:
    store, tenant, brand = _world(_acc("uno"), _acc("dos"))
    owner = uuid4()
    result = follow_account(
        store.labels_repo,
        tenant_id=tenant,
        brand_id=brand,
        labeled_by=owner,
        network="Instagram",
        handle="@UNO",
        label="competencia",
    )
    assert result.created
    assert (result.label.handle, result.label.label, result.label.labeled_by) == (
        "uno",
        "competencia",
        owner,
    )
    assert _handles(store, tenant, brand) == ["dos"]
    stored = store.labels_repo.labels(tenant_id=tenant, brand_id=brand)
    assert [(s.handle, s.label) for s in stored] == [("uno", "competencia")]


def test_follow_is_idempotent_and_never_overwrites() -> None:
    store, tenant, brand = _world(_acc("uno"))
    repo = store.labels_repo
    owner = uuid4()
    kw = dict(tenant_id=tenant, brand_id=brand, labeled_by=owner, network="instagram")
    first = follow_account(repo, handle="uno", label="referente", **kw)  # type: ignore[arg-type]
    again = follow_account(repo, handle="uno", label="competencia", **kw)  # type: ignore[arg-type]
    assert first.created and not again.created
    assert again.label.label == "referente"
    # a detractor mark is never turned into a follow
    repo.set_label(
        tenant_id=tenant, brand_id=brand, network="tiktok", handle="malo", label="detractor"
    )
    kept = follow_account(
        repo,
        tenant_id=tenant,
        brand_id=brand,
        labeled_by=owner,
        network="tiktok",
        handle="malo",
        label="referente",
    )
    assert not kept.created and kept.label.label == "detractor"
    assert len(repo.labels(tenant_id=tenant, brand_id=brand)) == 2


def test_only_the_business_rubro_never_another() -> None:
    """Deivid, 2026-11-27: the view always keeps to the business's rubro — the account
    review's when there is one, else what the account says of itself, else what its kept
    reels say; a search term alone only makes a candidate (round 10); nothing known means
    out."""
    from qualify_api.creators.discover_accounts import (
        RUBRO_BY_PROFILE,
        RUBRO_BY_REELS,
        RUBRO_BY_REVIEW,
        RUBRO_BY_SEARCH,
    )

    store, tenant, brand = _world()
    store.add(_acc("reviewed_food", rubro="food_drink"))
    store.add(_acc("reviewed_tech", rubro="technology"), text="receta de comida")
    store.add(_acc("bio_food"), text="Las mejores hamburguesas y comida rápida 🍔")
    store.add(_acc("cuenta_termino"), terms="recetas")
    store.add(_acc("nothing_known"))
    store.add(_acc("bio_code"), text="aprende a programar")
    # measured 2026-11-27: empty bio, found by «restaurantes», its reels are travel
    store.add(
        _acc("cuenta_ruido"),
        terms="restaurantes",
        captions=["Que frío hace aquí", "Nicaragua no es lo que parece!", "Me voy 🥺"],
    )
    # empty bio, found by «comida rapida», its reels are food
    store.add(
        _acc("cuenta_reels"),
        terms="comidarapida",
        captions=["la mejor comida de petare", "receta de arepas", "viaje"],
    )
    food = DiscoverFilters(business_rubro="food_drink")
    page = store.page(tenant_id=tenant, brand_id=brand, filters=food)
    assert {a.handle: a.rubro_evidence for a in page.accounts} == {
        "reviewed_food": RUBRO_BY_REVIEW,
        "bio_food": RUBRO_BY_PROFILE,
        "cuenta_reels": RUBRO_BY_REELS,
        "cuenta_termino": RUBRO_BY_SEARCH,  # a candidate: judged once its reels are brought
    }
    assert len(_handles(store, tenant, brand)) == 8  # no rule without a rubro


@pytest.mark.parametrize(
    ("handle", "rubro", "facts"),
    [
        # RUBRO-001, lost before the round-11 words (the business's own competition too)
        ("sayonara._burger", "food_drink", {}),
        ("woodmanburgers", "food_drink", {"hashtags": '["smashburger", "fries", "meal"]'}),
        ("4neeka", "food_drink", {"hashtags": '["burgertok", "burgerrecipe"]'}),
        ("hamburguesas_mati", "food_drink", {}),
        ("anniefoodie", "food_drink", {"hashtags": '["nycfood"]'}),
        ("tatechtips", "technology", {"hashtags": '["techtips"]'}),
    ],
)
def test_the_measured_lost_accounts_are_in_now(handle: str, rubro: str, facts: dict) -> None:
    """Their name, handle or hashtags name the rubro with the filter's words."""
    from qualify_api.creators.discover_accounts import RUBRO_BY_PROFILE, rubro_evidence

    profile = f"{facts.get('hashtags', '')} {handle}"
    assert rubro_evidence("", profile, (), "", rubro) == RUBRO_BY_PROFILE


@pytest.mark.parametrize(
    ("handle", "rubro", "profile", "terms"),
    [
        # RUBRO-001, in by a word that named the rubro in passing
        ("dailymail", "travel_lifestyle", "News, sport and celebrity 🌎", ""),
        ("childfree.clerb", "travel_lifestyle", '["childfreelifestyle", "dinks"]', ""),
        ("evtvmiami", "real_estate", '["propertymanagementflorida", "noticias"]', ""),
        ("cookinginthemidwest", "real_estate", "Recipes from my kitchen 🏡", ""),
        # a candidate only by «ia» in a local search term: never one now
        ("luisortega.oficial", "technology", "", "contenido sobre ia tachira"),
        # review of 2026-11-27: the round-11 words, never these
        ("petfood.store", "food_drink", "Tienda de petfood y dogfood", ""),
        ("foodbank_ny", "food_drink", "", ""),
        ("djtechno", "technology", "techno dj set", ""),
        ("makeup.pro", "technology", "makeup technique", ""),
        ("fitzgerald", "fitness_health", "", ""),
        # measured: «meme» / «comedy» brought these into humor, so they are not words of it
        ("gaminglife199", "entertainment", '["funnygaming", "gamingmemes"]', ""),
        ("tech", "entertainment", "building memes.ai", ""),
        ("technodivine1", "entertainment", '["drama", "comedy", "gameshow"]', ""),
    ],
)
def test_the_measured_strays_are_out_now(handle: str, rubro: str, profile: str, terms: str) -> None:
    from qualify_api.creators.discover_accounts import rubro_evidence

    assert rubro_evidence("", f"{profile} {handle}", (), terms, rubro) == ""


def test_the_referentes_search_keeps_its_own_taxonomy() -> None:
    """The round-11 words are the filter's only: «Negocios parecidos al tuyo» reads
    `discovery_seed.NICHE_TAXONOMY`, which did not change."""
    from qualify_api.creators.discover_accounts import filter_keywords
    from qualify_api.referentes.discovery_seed import NICHE_TAXONOMY, detect_niches

    assert "lifestyle" in NICHE_TAXONOMY["travel_lifestyle"]["keywords"]
    assert "burger" not in NICHE_TAXONOMY["food_drink"]["keywords"]
    assert "travel_lifestyle" in detect_niches("childfreelifestyle")
    assert "lifestyle" not in filter_keywords("travel_lifestyle")
    assert "burger" in filter_keywords("food_drink")
    assert not {"funny", "meme", "comedy"} & set(filter_keywords("entertainment"))


def test_the_reels_name_the_rubro_in_two_and_thirty_percent_of_them() -> None:
    from qualify_api.creators.discover_accounts import (
        REELS_RUBRO_MIN,
        REELS_RUBRO_SHARE,
        reels_name_rubro,
    )

    assert (REELS_RUBRO_MIN, REELS_RUBRO_SHARE) == (2, 0.3)
    food, other = "rica comida 🍔", "Que buena vista no?"
    assert not reels_name_rubro([], "food_drink")
    assert not reels_name_rubro([food], "food_drink")  # one reel is never enough
    # the local influencer of 2026-11-27: two sponsored meals in nine reels (22 %)
    assert not reels_name_rubro([food] * 2 + [other] * 7, "food_drink")
    assert reels_name_rubro([food] * 2 + [other] * 4, "food_drink")  # 33 %
    assert reels_name_rubro([food] * 10, "food_drink")
    assert not reels_name_rubro([food] * 10, "technology")


def test_the_ambiguous_words_of_a_bio_never_judge_a_caption() -> None:
    """Review of 2026-11-27: a song's credit, «hecho en casa» or an app name almost any
    reel — they still count in a bio, never in a caption."""
    from qualify_api.creators.discover_accounts import caption_keywords, reels_name_rubro

    songs = ["Música: Bad Bunny 🎵", "Sonido original - artista"] * 3
    homes = ["Pan hecho en casa", "Venta de ropa en la casa"] * 3
    assert not reels_name_rubro(songs, "entertainment")
    assert not reels_name_rubro(homes, "real_estate")
    assert reels_name_rubro(["Apartamento en arriendo", "Inmueble en venta"], "real_estate")
    assert "musica" not in caption_keywords("entertainment")
    assert "comida" in caption_keywords("food_drink")
    laughs = ["jajaja 😂", "no puede ser 😂"] * 3
    assert not reels_name_rubro(laughs, "entertainment")
    assert not reels_name_rubro(["a entrenar 💪"] * 4, "fitness_health")
    # every rubro keeps words for captions (an empty regex would match every caption)
    from qualify_api.referentes.discovery_seed import NICHE_TAXONOMY

    assert all(caption_keywords(r) for r in NICHE_TAXONOMY)


def test_only_the_last_years_reels_judge_an_account() -> None:
    from datetime import UTC, datetime, timedelta

    store, tenant, brand = _world()
    now = datetime(2026, 11, 27, tzinfo=UTC)
    old = now - timedelta(days=400)
    store.add(_acc("vieja"), captions=[(old, "rica comida"), (old, "comida casera")])
    food = DiscoverFilters(business_rubro="food_drink")
    page = store.page(tenant_id=tenant, brand_id=brand, filters=food, now=now)
    assert [a.handle for a in page.accounts] == []
    with pytest.raises(ValueError):
        DiscoverFilters(business_rubro="otro")


def test_the_rubro_regex_is_the_taxonomy_for_postgres() -> None:
    from qualify_api.creators.discover_accounts import rubro_regex

    rx = rubro_regex("fitness_health")
    assert "\\y" in rx and "\\b" not in rx and "comida" not in rx
    assert "comida" in rubro_regex("food_drink")
    from qualify_api.creators.discover_accounts import _FOLD_SQL

    lower, upper = _FOLD_SQL.split("'")[1], _FOLD_SQL.split("'")[3]
    assert len(lower) == len(upper) and "Ú" in lower and "ú" in lower


def test_locales_are_the_accounts_a_search_by_the_city_came_across() -> None:
    store, tenant, brand = _world()
    store.add(_acc("de_aqui"), cities=("San Cristóbal",))
    store.add(_acc("de_otra"), cities=("Cúcuta",))
    store.add(_acc("sin_ciudad"))
    local = DiscoverFilters(city_slug="san cristóbal")
    assert local.city_slug == "sancristobal"
    page = store.page(tenant_id=tenant, brand_id=brand, filters=local)
    assert [a.handle for a in page.accounts] == ["de_aqui"]
    assert _handles(store, tenant, brand) == ["de_aqui", "de_otra", "sin_ciudad"]


@pytest.mark.parametrize("label", ["detractor", "otro", ""])
def test_follow_only_as_inspiration_or_competitor(label: str) -> None:
    store, tenant, brand = _world(_acc("uno"))
    with pytest.raises(ValueError):
        follow_account(
            store.labels_repo,
            tenant_id=tenant,
            brand_id=brand,
            labeled_by=uuid4(),
            network="instagram",
            handle="uno",
            label=label,  # type: ignore[arg-type]
        )
    assert store.labels_repo.labels(tenant_id=tenant, brand_id=brand) == ()


def test_follow_needs_the_owner() -> None:
    store, tenant, brand = _world(_acc("uno"))
    with pytest.raises(ValueError):
        follow_account(
            store.labels_repo,
            tenant_id=tenant,
            brand_id=brand,
            labeled_by=None,  # type: ignore[arg-type]
            network="instagram",
            handle="uno",
            label="referente",
        )


def test_listing_writes_no_label() -> None:
    store, tenant, brand = _world(*(_acc(f"c{i}") for i in range(30)))
    for page in range(3):
        store.page(tenant_id=tenant, brand_id=brand, filters=DiscoverFilters(), page=page)
    store.suggested_filters(tenant_id=tenant, brand_id=brand)
    assert store.labels_repo.labels(tenant_id=tenant, brand_id=brand) == ()


def test_filters() -> None:
    store, tenant, brand = _world(
        _acc("small", followers=5_000, region_code="CO", rubro="food_drink", median_views=900.0),
        _acc("mid", followers=30_000, region_code="VE", rubro="food_drink", engagement=0.05),
        _acc(
            "big", followers=2_000_000, region_code="CO", rubro="fashion_beauty", median_views=1e6
        ),
        _acc("tt", network="tiktok", followers=None, region_code="UY", engagement=0.01),
    )
    f = DiscoverFilters
    assert _handles(store, tenant, brand, filters=f(networks=("TikTok",))) == ["tt"]
    assert set(
        _handles(store, tenant, brand, filters=f(follower_bands=("hasta_10k", "mas_1m")))
    ) == {
        "small",
        "big",
    }
    assert set(_handles(store, tenant, brand, filters=f(region_codes=("co",)))) == {"small", "big"}
    assert _handles(
        store, tenant, brand, filters=f(rubros=("food_drink",), region_codes=("VE",))
    ) == ["mid"]
    assert _handles(store, tenant, brand, filters=f(min_median_views=1_000)) == ["big"]
    assert _handles(store, tenant, brand, filters=f(min_engagement=0.02)) == ["mid"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"networks": ("facebook",)},
        {"follower_bands": ("enorme",)},
        {"region_codes": ("Colombia",)},
        {"rubros": ("astronautas",)},
        {"min_median_views": -1},
        {"min_engagement": float("nan")},
    ],
)
def test_bad_filters_refused(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        DiscoverFilters(**kwargs)


def test_default_order_views_then_interaction_then_followers() -> None:
    """Deivid, 2026-11-26 (option A): the most viewed first; a small account with high
    interaction no longer leads the list."""
    store, tenant, brand = _world(
        _acc("blank", followers=9_000_000),
        _acc("big_low", median_views=1e6, engagement=0.01, followers=1_000_000),
        _acc("small_high", median_views=2_000.0, engagement=0.09, followers=4_000),
        _acc("views_only", median_views=5e6),
        _acc("tie_engaged", median_views=2_000.0, engagement=0.2),
        _acc("tie_a", median_views=2_000.0, engagement=0.09, followers=4_000),
    )
    assert _handles(store, tenant, brand) == [
        "views_only",
        "big_low",
        "tie_engaged",  # same views: more interaction first
        "small_high",
        "tie_a",  # an exact tie: network, handle — the same order on every page
        "blank",
    ]


def test_pagination_is_total_and_stable() -> None:
    accounts = [_acc(f"c{i:02d}", followers=1_000) for i in range(25)]
    store, tenant, brand = _world(*accounts)
    seen: list[str] = []
    for page in range(3):
        result = store.page(
            tenant_id=tenant, brand_id=brand, filters=DiscoverFilters(), page=page, page_size=10
        )
        assert result.total == 25
        assert result.has_more == (page < 2)
        seen += [a.handle for a in result.accounts]
    assert seen == sorted(seen) and len(set(seen)) == 25
    with pytest.raises(ValueError):
        store.page(tenant_id=tenant, brand_id=brand, filters=DiscoverFilters(), page_size=51)


def test_few_results_is_only_a_signal() -> None:
    store, tenant, brand = _world(*(_acc(f"c{i}") for i in range(7)))
    page = store.page(tenant_id=tenant, brand_id=brand, filters=DiscoverFilters())
    assert page.few_results and page.total == 7
    store.add(_acc("c7"))
    assert not store.page(tenant_id=tenant, brand_id=brand, filters=DiscoverFilters()).few_results


def test_two_businesses_never_see_each_others_labels() -> None:
    repo = MemoryReferentesRepository()
    tenant_a, brand_a, tenant_b, brand_b = uuid4(), uuid4(), uuid4(), uuid4()
    repo.add_brand(tenant_id=tenant_a, brand_id=brand_a)
    repo.add_brand(tenant_id=tenant_b, brand_id=brand_b)
    store = MemoryDiscoverStore(labels_repo=repo, brands={brand_a: tenant_a, brand_b: tenant_b})
    store.add(_acc("compartida", region_code="CO", rubro="food_drink"))
    follow_account(
        repo,
        tenant_id=tenant_a,
        brand_id=brand_a,
        labeled_by=uuid4(),
        network="instagram",
        handle="compartida",
        label="competencia",
    )
    assert _handles(store, tenant_a, brand_a) == []
    assert _handles(store, tenant_b, brand_b) == ["compartida"]
    assert store.suggested_filters(tenant_id=tenant_b, brand_id=brand_b) == da.SuggestedFilters()
    assert store.suggested_filters(tenant_id=tenant_a, brand_id=brand_a) == da.SuggestedFilters(
        region_code="CO", rubro="food_drink"
    )
    with pytest.raises(ValueError):  # B cannot read through A's brand
        store.page(tenant_id=tenant_b, brand_id=brand_a, filters=DiscoverFilters())
    with pytest.raises(ValueError):  # nor label for it
        follow_account(
            repo,
            tenant_id=tenant_b,
            brand_id=brand_a,
            labeled_by=uuid4(),
            network="instagram",
            handle="otra",
            label="referente",
        )


def test_proposal_carries_no_other_business_data() -> None:
    fields = set(DiscoveredAccount.__dataclass_fields__)
    assert not {f for f in fields if any(w in f for w in ("tenant", "brand", "user", "term"))}


def test_band_of() -> None:
    assert da.band_of(None) == ""
    assert da.band_of(9_999) == "hasta_10k"
    assert da.band_of(10_000) == "10k_50k"
    assert da.band_of(1_000_000) == "mas_1m"


def test_module_cannot_reach_a_paid_vendor() -> None:
    tree = ast.parse(inspect.getsource(da))
    imported = {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    banned = ("vendors", "anthropic", "httpx", "scrapecreators", "usage", "claude")
    assert not [m for m in imported if any(b in m for b in banned)], imported
