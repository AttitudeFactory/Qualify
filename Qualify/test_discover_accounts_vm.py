"""«Descubrir cuentas nuevas» — the view model (RF-07a m-25119467, RF-07b m-25119482):
the tickets' exact words, the filters and what they ask the backend, each row's two plain
lines, and when «Buscar más cuentas en TikTok» shows (only under 8, only TikTok, never
with the budget spent) and what it says after. Pure, offline."""

from __future__ import annotations

from typing import Any

import pytest
from qualify_api.creators import discover_paid as paid
from qualify_api.creators.discover_accounts import (
    FEW_RESULTS,
    VIEWS_PUBLIC_REELS,
    VIEWS_SIGHTINGS,
    DiscoveredAccount,
    DiscoverFilters,
)

from . import discover_accounts_vm as vm


def test_the_tickets_words_are_exact() -> None:
    assert vm.ENTRY_LABEL == "Descubrir cuentas nuevas"
    assert vm.FOLLOW_INSPIRATION == "Seguir como inspiración"
    assert vm.FOLLOW_COMPETITOR == "Seguir como competidor"
    assert vm.EMPTY == "Todavía no encontramos cuentas nuevas con estos filtros."
    assert vm.SEARCH_BUTTON == "Buscar más cuentas en TikTok"
    assert vm.DAILY_CAP_TEXT == (
        "Hoy ya se alcanzó el límite de búsquedas de tu negocio. Inténtalo mañana."
    )
    assert vm.INSTAGRAM_TEXT == "Por ahora la búsqueda de cuentas nuevas solo funciona en TikTok."


def test_every_filter_is_offered_in_spanish_and_the_rubro_is_not_one() -> None:
    """Deivid, 2026-11-27: no «Rubro» filter (always the business's own); the place is
    «Todas», «Tu país» or «Locales»."""
    assert [vm.AXIS_LABELS[a] for a in vm.AXES] == [
        "Canal",
        "Seguidores",
        "Lugar",
        "Vistas por video",
        "Interacción",
    ]
    for axis in vm.AXES:
        options = vm.group_options(axis, CONTEXT)
        assert options[0]["value"] == ""  # «Todos» / «Todas» first, the no-filter option
        assert len(options) >= 3
    assert [o["label"] for o in vm.group_options(vm.AXIS_PLACE, CONTEXT)] == [
        "Todas",
        "Tu país (Colombia)",
        "Locales (Cúcuta)",
    ]


def test_the_city_is_written_as_a_person_writes_it() -> None:
    from . import reels_filters_vm as rf

    assert rf.place_name("tachira") == "Tachira"  # no accent guessed
    assert rf.place_name("san cristóbal") == "San Cristóbal"
    assert rf.place_name("PUERTO DE LA CRUZ") == "Puerto de la Cruz"
    assert rf.place_name("San Cristóbal") == "San Cristóbal"  # typed with capitals: kept
    assert rf.place_name("  ") == ""
    context = vm.SearchContext(rubro="food_drink", city="tachira", country_code="VE")
    assert vm.place_options(context)[-1]["label"] == "Locales (Tachira)"
    # RF-02b's «País» chip has the same city under «Locales»
    assert rf.region_options("Venezuela", "tachira")[-1]["detail"] == "Tachira"
    # the filter still matches the sightings' slug of the original text
    local = vm.set_axis(vm.NO_CHOICE, vm.AXIS_PLACE, vm.PLACE_LOCAL)
    assert local.to_filters(context).city_slug == "tachira"


def test_locales_only_when_the_business_has_a_city() -> None:
    no_city = vm.SearchContext(rubro="food_drink", country_code="VE")
    assert [o["label"] for o in vm.place_options(no_city)] == ["Todas", "Tu país (Venezuela)"]
    local = vm.set_axis(vm.NO_CHOICE, vm.AXIS_PLACE, vm.PLACE_LOCAL)
    # a «Locales» held from before is no filter for a business without a city
    assert vm.sanitized(local, no_city).place == ""
    assert local.to_filters(no_city) == DiscoverFilters(business_rubro="food_drink")


def test_a_choice_asks_the_backend_for_exactly_those_filters() -> None:
    choice = vm.NO_CHOICE
    for axis, value in (
        (vm.AXIS_NETWORK, "tiktok"),
        (vm.AXIS_FOLLOWERS, "10k_50k"),
        (vm.AXIS_PLACE, vm.PLACE_COUNTRY),
        (vm.AXIS_VIEWS, "10000"),
        (vm.AXIS_ENGAGEMENT, "0.03"),
    ):
        choice = vm.set_axis(choice, axis, value)
    assert choice.active == 5
    assert choice.to_filters(CONTEXT) == DiscoverFilters(
        business_rubro="food_drink",
        networks=("tiktok",),
        follower_bands=("10k_50k",),
        region_codes=("CO",),
        min_median_views=10_000,
        min_engagement=0.03,
    )
    local = vm.set_axis(vm.NO_CHOICE, vm.AXIS_PLACE, vm.PLACE_LOCAL)
    assert local.to_filters(CONTEXT) == DiscoverFilters(
        city_slug="cucuta", business_rubro="food_drink"
    )
    # the business's rubro is always the rule, never a choice
    assert vm.NO_CHOICE.to_filters(CONTEXT) == DiscoverFilters(business_rubro="food_drink")
    assert vm.NO_CHOICE.to_filters(vm.SearchContext()) == DiscoverFilters()


def test_an_unknown_value_from_the_browser_is_never_a_filter() -> None:
    assert vm.set_axis(vm.NO_CHOICE, vm.AXIS_PLACE, "UY") == vm.NO_CHOICE
    assert vm.set_axis(vm.NO_CHOICE, "rubro", "food_drink") == vm.NO_CHOICE
    assert vm.set_axis(vm.NO_CHOICE, "likes", "100") == vm.NO_CHOICE
    forged = vm.AccountsChoice(views="'; drop", place="XX")
    assert forged.to_filters(CONTEXT) == DiscoverFilters(business_rubro="food_drink")


@pytest.mark.parametrize(
    ("value", "said"),
    [
        (0, "0"),
        (950, "950"),
        (4_520, "4,5 mil"),
        (4_000, "4 mil"),
        (12_400, "12 mil"),
        (999_400, "999 mil"),
        (999_600, "1 millón"),
        (1_250_000, "1,3 millones"),
    ],
)
def test_counts_read_as_a_person_says_them(value: int, said: str) -> None:
    assert vm.short_number(value) == said


def _account(**kwargs: object) -> DiscoveredAccount:
    base: dict[str, object] = {"network": "tiktok", "handle": "sabor_cucuta"}
    base.update(kwargs)
    return DiscoveredAccount(**base)  # type: ignore[arg-type]


def test_a_card_says_what_is_known_of_its_account() -> None:
    fields = vm.account_fields(
        _account(
            followers=12_400,
            region_code="CO",
            rubro="food_drink",
            median_views=4_520,
            views_source=VIEWS_PUBLIC_REELS,
            engagement=0.0321,
        )
    )
    assert fields == {
        "account_key": "tiktok:sabor_cucuta",
        "facts": "12 mil seguidores · Colombia · Comida y bebida",
        "reach": "4,5 mil vistas por video · 3,2 % de interacción",
        "inspiration_label": "Seguir como inspiración: @sabor_cucuta",
        "competitor_label": "Seguir como competidor: @sabor_cucuta",
    }


def test_a_million_takes_de_and_a_thousand_does_not() -> None:
    assert vm.facts_line(_account(followers=2_500_000)) == "2,5 millones de seguidores"
    assert vm.facts_line(_account(followers=1_000_000)) == "1 millón de seguidores"
    assert vm.facts_line(_account(followers=22_000)) == "22 mil seguidores"
    assert (
        vm.reach_line(_account(median_views=1_600_000, views_source=VIEWS_SIGHTINGS))
        == "Unos 1,6 millones de vistas por video"
    )
    assert vm.reach_line(_account(median_views=1_000_000)) == "1 millón de vistas por video"
    assert vm.reach_line(_account(median_views=950)) == "950 vistas por video"


def test_an_average_from_the_searches_is_called_an_average() -> None:
    assert vm.reach_line(_account(median_views=800, views_source=VIEWS_SIGHTINGS)) == (
        "Unas 800 vistas por video"
    )
    assert vm.reach_line(_account(median_views=344_000, views_source=VIEWS_SIGHTINGS)) == (
        "Unas 344 mil vistas por video"
    )
    assert vm.reach_line(_account(median_views=1_000_000, views_source=VIEWS_SIGHTINGS)) == (
        "Cerca de 1 millón de vistas por video"
    )


def test_unknown_facts_leave_no_gap_nor_a_lone_separator() -> None:
    fields = vm.account_fields(_account(rubro="otro"))
    assert fields["facts"] == "" and fields["reach"] == ""
    assert vm.facts_line(_account(followers=1)) == "1 seguidor"


def _reel(reel_id: str, views: int, handle: str = "sabor_cucuta") -> Any:
    from datetime import UTC, datetime, timedelta

    from qualify_api.referentes.reel_store import PublicReel

    now = datetime(2026, 11, 27, 12, tzinfo=UTC)
    return PublicReel(
        network="tiktok",
        reel_id=reel_id,
        handle=handle,
        taken_at=now - timedelta(days=5),
        metrics_at=now - timedelta(days=1),
        parser_version=1,
        caption="arepa",
        views=views,
    )


def test_the_followed_accounts_kept_reels_most_viewed_first_never_to_make_again() -> None:
    from datetime import UTC, datetime

    now = datetime(2026, 11, 27, 12, tzinfo=UTC)
    reels = [_reel(f"r{i:02d}", 100 * (i + 1)) for i in range(15)]
    cards = vm.followed_cards(reels, now=now)
    assert len(cards) == vm.FOLLOWED_SHOWN == 12
    assert [c["id"] for c in cards[:2]] == ["r14", "r13"]
    assert all(c["can_replicate"] == "" and c["rank"] == "" for c in cards)
    assert vm.followed_cards([], now=now) == []
    assert vm.FOLLOWED_PENDING_NOTE == "Lo estamos revisando con tus productos."


def test_the_sure_accounts_are_brought_before_the_candidates() -> None:
    from dataclasses import replace

    sure = [replace(_account(), handle=f"seguro{i}", rubro_evidence="profile") for i in range(3)]
    unsure = [replace(_account(), handle=f"quizas{i}", rubro_evidence="search") for i in range(3)]
    order = [unsure[0], sure[0], unsure[1], sure[1], sure[2], unsure[2]]
    assert [a.handle for a in vm.to_bring(order, {})] == [
        "seguro0",
        "seguro1",
        "seguro2",
        "quizas0",
        "quizas1",
        "quizas2",
    ]


def test_a_brought_candidate_is_judged_by_its_reels() -> None:
    from dataclasses import replace
    from datetime import UTC, datetime

    now = datetime(2026, 11, 27, 12, tzinfo=UTC)
    candidate = replace(_account(), rubro_evidence="search")
    food = [replace(_reel(f"f{i}", 100), caption="rica comida") for i in range(2)]
    travel = [replace(_reel(f"t{i}", 100), caption="me voy de viaje") for i in range(3)]
    assert vm.shown_after_bring(candidate, food + travel, "food_drink", now=now)  # 40 %
    assert not vm.shown_after_bring(candidate, travel, "food_drink", now=now)
    # an account the profile already names is never judged again
    sure = replace(_account(), rubro_evidence="profile")
    assert vm.shown_after_bring(sure, travel, "food_drink", now=now)


def test_a_card_is_the_accounts_most_viewed_reel() -> None:
    from datetime import UTC, datetime

    now = datetime(2026, 11, 27, 12, tzinfo=UTC)
    card = vm.new_account_card(
        _account(followers=9_000), [_reel("a", 100), _reel("b", 900), _reel("c", 300)], now=now
    )
    assert card is not None
    assert card["id"] == "b" and card["handle"] == "@sabor_cucuta"
    assert card["account_key"] == "tiktok:sabor_cucuta" and card["facts"] == "9 mil seguidores"
    # never «Tu producto», never «Hacer uno parecido»: no verdict of this business exists
    assert (card["affinity"], card["can_replicate"], card["rank"]) == ("", "", "")
    assert vm.new_account_card(_account(), [], now=now) is None


def test_new_account_and_pending_cards_carry_no_badge() -> None:
    """RF-09 (m-25119466): a new account's card and a reel under review share the reel
    card, but no badge is measured for them — every badge key is present and empty, so
    the overlay paints nothing and the cover is just «Ver el reel aquí»."""
    from datetime import UTC, datetime

    from . import reels_badges_vm

    now = datetime(2026, 11, 27, 12, tzinfo=UTC)
    reels = [_reel("a", 100), _reel("b", 9_000)]
    shown = [vm.new_account_card(_account(), reels, now=now), *vm.followed_cards(reels, now=now)]
    for card in shown:
        assert card is not None
        assert {k: card[k] for k in reels_badges_vm.NO_BADGES} == reels_badges_vm.NO_BADGES


def test_listo_brings_the_first_12_without_kept_reels() -> None:
    accounts = [_account(handle=f"c{i:02d}") for i in range(15)]
    kept = {("tiktok", "c00"): [object()], ("tiktok", "c05"): [object()]}
    wanted = vm.to_bring(accounts, kept)
    assert vm.BRING_LIMIT == 12 and len(wanted) == 12
    assert [a.handle for a in wanted] == [f"c{i:02d}" for i in range(1, 15) if i != 5][:12]
    assert vm.READS_NOTE == "Para mostrarte sus reels usamos hasta 12 lecturas de tu mes."
    assert vm.bringing_title(3, 12) == "Trayendo reels de cuentas nuevas: 3 de 12"
    assert (vm.bringing_percent(3, 12), vm.bringing_percent(0, 0)) == (25, 100)


def test_the_cap_in_the_owners_words() -> None:
    assert "Inténtalo mañana" in vm.cap_notice("daily_cap")
    monthly = vm.cap_notice("monthly_cap", renewal="1 de diciembre")
    assert "Este mes" in monthly and "1 de diciembre" in monthly
    assert vm.cap_notice("fetched") == "" and vm.cap_notice("error") == ""


def test_following_takes_only_an_account_on_screen_and_never_detractor() -> None:
    shown = [{"account_key": "tiktok:sabor_cucuta"}]
    assert vm.follow_target("tiktok:sabor_cucuta", "referente", shown) == (
        "tiktok",
        "sabor_cucuta",
    )
    for label in ("detractor", "otro"):
        with pytest.raises(ValueError):
            vm.follow_target("tiktok:sabor_cucuta", label, shown)
    with pytest.raises(ValueError):
        vm.follow_target("tiktok:otra", "competencia", shown)
    assert vm.without([*shown, {"account_key": "tiktok:b"}], "tiktok:sabor_cucuta") == [
        {"account_key": "tiktok:b"}
    ]
    assert vm.followed_text("competencia", "@x", created=True) == (
        "Listo: ahora @x está entre tus competidores."
    )


CONTEXT = vm.SearchContext(rubro="food_drink", city="Cúcuta", country_code="CO")


def test_the_search_shows_only_under_eight_accounts() -> None:
    assert FEW_RESULTS == 8
    offer = vm.search_offer(total=8, choice=vm.NO_CHOICE, context=CONTEXT)
    assert offer.mode == vm.SEARCH_NONE
    offer = vm.search_offer(total=7, choice=vm.NO_CHOICE, context=CONTEXT)
    assert (offer.mode, offer.text) == (vm.SEARCH_OFFER, paid.FEW_RESULTS_TEXT)
    none = vm.search_offer(total=0, choice=vm.NO_CHOICE, context=CONTEXT)
    # nothing at all: never «Encontramos pocas cuentas» under «Todavía no encontramos…»
    assert (none.mode, none.text) == (vm.SEARCH_OFFER, "¿Quieres que busquemos en TikTok?")


def test_instagram_says_the_search_is_only_for_tiktok() -> None:
    instagram = vm.set_axis(vm.NO_CHOICE, vm.AXIS_NETWORK, "instagram")
    offer = vm.search_offer(total=2, choice=instagram, context=CONTEXT)
    assert (offer.mode, offer.text) == (vm.SEARCH_INSTAGRAM, vm.INSTAGRAM_TEXT)


def test_a_spent_budget_says_its_sentence_instead_of_the_button() -> None:
    offer = vm.search_offer(
        total=2, choice=vm.NO_CHOICE, context=CONTEXT, cap_text=paid.DAILY_CAP_TEXT
    )
    assert (offer.mode, offer.text, offer.tone) == (vm.SEARCH_CAPPED, paid.DAILY_CAP_TEXT, "warn")


def test_without_a_rubro_it_asks_for_one_and_offers_no_button() -> None:
    offer = vm.search_offer(total=2, choice=vm.NO_CHOICE, context=vm.SearchContext())
    assert offer.mode == vm.SEARCH_NO_RUBRO
    assert "identidad de marca" in offer.text and "Filtros" not in offer.text


def test_the_search_always_names_the_business_rubro_and_city() -> None:
    """Deivid, 2026-11-27: whatever the filters, the paid search names the business's
    rubro and city — what it brings is «Locales»."""
    assert vm.search_plan(vm.NO_CHOICE, CONTEXT) == vm.SearchPlan("food_drink", "Cúcuta", "CO")
    country = vm.set_axis(vm.NO_CHOICE, vm.AXIS_PLACE, vm.PLACE_COUNTRY)
    assert vm.search_plan(country, CONTEXT) == vm.SearchPlan("food_drink", "Cúcuta", "CO")
    otro = vm.SearchContext(rubro="otro", city="Cúcuta", country_code="CO")
    assert vm.search_plan(vm.NO_CHOICE, otro).rubro == ""


def test_what_the_view_says_after_a_search() -> None:
    found = vm.after_search("searched", None, before=2, after=5)
    assert (found.text, found.tone) == ("Sumamos 3 cuentas nuevas de TikTok a la lista.", "ok")
    one = vm.after_search("cached", None, before=2, after=3)
    assert one.text == "Sumamos 1 cuenta nueva de TikTok a la lista."
    assert vm.after_search("searched", None, before=2, after=2).text == vm.FILTERED_OUT_TEXT
    # nothing new: this view's own sentence (ux-designer, 2026-11-30) — «Lugar: Todas» is
    # only suggested when a place is chosen; on «Todas» it would not help
    assert vm.after_search("searched", paid.NO_NEW_TEXT, before=2, after=2).text == (
        "No encontramos cuentas nuevas en TikTok. Vuelve a buscar en unos días."
    )
    chosen = vm.after_search("searched", paid.NO_NEW_TEXT, before=2, after=2, place_chosen=True)
    assert chosen.text == vm.NO_NEW_TEXT and "«Lugar: Todas»" in chosen.text
    capped = vm.after_search("daily_cap", paid.DAILY_CAP_TEXT, before=2, after=2)
    assert (capped.text, capped.tone) == (paid.DAILY_CAP_TEXT, "warn")
    failed = vm.after_search("error", paid.UNAVAILABLE_TEXT, before=2, after=None)
    assert (failed.text, failed.tone) == (paid.UNAVAILABLE_TEXT, "error")
    assert vm.after_search("enough_results", None, before=9, after=9).text == ""


def test_no_text_uses_an_english_word() -> None:
    texts = [
        vm.DESCRIPTION,
        vm.READS_NOTE,
        vm.NO_RUBRO_VIEW,
        vm.SEARCH_READS_NOTE,
        vm.VIEW_NOTICE,
        vm.BACK_LABEL,
        vm.CHANGE_FILTERS,
        vm.BRINGING_TITLE,
        vm.NONE_TEXT,
        vm.SEARCH_BUSY,
        vm.NO_RUBRO_TEXT,
        vm.FOUND_TEXT,
        vm.FILTERED_OUT_TEXT,
        vm.FOLLOWED_INSPIRATION,
        vm.FOLLOWED_COMPETITOR,
        vm.ALREADY_FOLLOWED,
        vm.FOLLOW_FAILED,
        vm.LOAD_ERROR,
        *vm.AXIS_LABELS.values(),
        *vm.ALL_LABELS.values(),
        *vm.AXIS_HINTS.values(),
        *(o["label"] for axis in vm.AXES for o in vm.group_options(axis, CONTEXT)),
    ]
    words = " ".join(texts).lower()
    for english in ("post", "feed", "inbox", "engagement", "followers", "views", "brand kit"):
        assert english not in words
