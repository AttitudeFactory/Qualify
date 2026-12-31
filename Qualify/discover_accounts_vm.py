"""«Descubrir cuentas nuevas» in «Ideas para tus reels» — the screen of RF-07a (m-25119467)
and RF-07b (m-25119482), epic m-24872324 (`docs/epica-filtrado-reels.md`). Pure — no
database, no network — so every filter, every row and every sentence is tested offline
(`Qualify/test_discover_accounts_vm.py`).

Deivid's flow of 2026-11-27: the telescope opens a panel with the filters only («Canal»,
«Seguidores», «Lugar», «Vistas por video», «Interacción»); «Listo» turns the screen's list
into reel cards of the accounts the business does not follow yet
(`creators.discover_accounts`, free), one card per account — its most viewed reel —
each with «Seguir como inspiración» / «Seguir como competidor» (the owner's click, never a
job). The reels Qualify keeps (`public_reels`) show for free; for the first
`BRING_LIMIT` accounts with none, «Listo» brings them, paid once per account
(`creators.account_reels`). Under 8 accounts (`FEW_RESULTS`) «Buscar más cuentas en
TikTok» offers RF-07b's paid search (`creators.discover_paid`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode

from qualify_api.creators import discover_paid as paid
from qualify_api.creators.discover_accounts import (
    EMPTY_TEXT,
    FEW_RESULTS,
    FOLLOW_AS_COMPETITOR,
    FOLLOW_AS_INSPIRATION,
    FOLLOW_LABELS,
    FOLLOWER_BANDS,
    REELS_RUBRO_DAYS,
    RUBRO_BY_SEARCH,
    TITLE,
    VIEWS_SIGHTINGS,
    DiscoveredAccount,
    DiscoverFilters,
    reels_name_rubro,
)
from qualify_api.referentes import competitors
from qualify_api.referentes.discovery_seed import NICHE_LABELS, country_name
from qualify_api.referentes.reel_store import Idea, PublicReel
from qualify_api.referentes.reels import NETWORK_LABELS
from qualify_api.tenancy.locale import COUNTRIES

from . import catalog_vm, reels_ideas_vm
from .niche_labels_vm import NICHE_DISPLAY_LABELS
from .reels_filters_vm import account_key, parse_account_key, place_name

# --------------------------------------------------------------------------------------
# exact texts (the tickets' own words first)
# --------------------------------------------------------------------------------------

#: m-25119467, «Criterios de aceptación» — exact.
ENTRY_LABEL = TITLE
FOLLOW_INSPIRATION = FOLLOW_AS_INSPIRATION
FOLLOW_COMPETITOR = FOLLOW_AS_COMPETITOR
EMPTY = EMPTY_TEXT
#: m-25119482 — exact.
SEARCH_BUTTON = paid.SEARCH_BUTTON
FEW_TEXT = paid.FEW_RESULTS_TEXT
INSTAGRAM_TEXT = paid.INSTAGRAM_TEXT
DAILY_CAP_TEXT = paid.DAILY_CAP_TEXT
#: This view's own words when the search found nobody new (ux-designer, 2026-11-30): what to
#: try instead — «Lugar: Todas» only when a place is chosen (on «Todas» it would not help).
#: `paid.NO_NEW_TEXT` stays the backend's sentence for other callers.
NO_NEW_TEXT = (
    "No encontramos cuentas nuevas en TikTok. Prueba con «Lugar: Todas» o vuelve a buscar "
    "en unos días."
)
NO_NEW_TEXT_ALL_PLACES = "No encontramos cuentas nuevas en TikTok. Vuelve a buscar en unos días."
UNAVAILABLE_TEXT = paid.UNAVAILABLE_TEXT

#: Under the panel's title: what it does, and that following is only inside Qualify.
DESCRIPTION = (
    "Elige qué cuentas nuevas quieres ver. Seguir una solo la guarda aquí para darte "
    "ideas: no la sigue desde tu Instagram ni tu TikTok."
)
#: The rubros the view can keep to (the catalog's, never «otro»).
RUBRO_KEYS = frozenset(paid.RUBRO_QUERIES)
#: How many accounts without kept reels «Listo» may bring (1 read each, paid once).
BRING_LIMIT = 12
#: Over «Listo»: what bringing their reels may use (Deivid, 2026-11-27).
READS_NOTE = f"Para mostrarte sus reels usamos hasta {BRING_LIMIT} lecturas de tu mes."
#: Over the cards: what is on screen, and the way back.
VIEW_NOTICE = "Estás viendo reels de cuentas que aún no sigues."
#: The way back names the side the view was opened from (ux-designer, 2026-11-30).
BACK_LABEL = "Volver a tus inspiraciones"
BACK_TO_COMPETITORS = "Volver a tus competidores"
BACK_PLACE = "Tus inspiraciones"  # shown after «‹»; the phrases above are its names
COMPETITORS_PLACE = "Tus competidores"
CHANGE_FILTERS = "Cambiar filtros"
#: While their reels are brought (`progress_panel`).
BRINGING_TITLE = "Trayendo reels de cuentas nuevas: {done} de {total}"
#: The business's reads are spent: what is on screen stays.
DAILY_LIMIT_TEXT = competitors.DAILY_LIMIT_TEXT
MONTHLY_LIMIT_TEXT = competitors.MONTHLY_LIMIT_TEXT
#: Under the search's question, before it charges (ux-designer, 2026-11-30): what the
#: search itself uses (`paid.SEARCH_MAX_CREDITS`) and what bringing the reels may add.
SEARCH_READS_NOTE = (
    f"Buscar usa hasta {paid.SEARCH_MAX_CREDITS} lecturas de tu mes. Si encontramos cuentas, "
    f"traer sus reels usa hasta {BRING_LIMIT} más."
)
#: With no account at all, the question without «Encontramos pocas cuentas».
NONE_TEXT = "¿Quieres que busquemos en TikTok?"
#: The search's button while it runs (its words and its accessible name).
SEARCH_BUSY = "Buscando…"
#: No rubro to search for: the business's identity does not say one yet.
NO_RUBRO_TEXT = (
    "Para buscar en TikTok, primero elige la categoría de tu negocio en tu identidad de marca."
)
#: The search added accounts to the list / found some that the filters leave out.
FOUND_TEXT_ONE = "Sumamos 1 cuenta nueva de TikTok a la lista."
FOUND_TEXT = "Sumamos {n} cuentas nuevas de TikTok a la lista."
FILTERED_OUT_TEXT = (
    "Encontramos cuentas en TikTok, pero ninguna coincide con tus filtros. Prueba quitando alguno."
)
#: After «Seguir como…» (a toast): the account left the view for the owner's accounts.
FOLLOWED_INSPIRATION = "Listo: ahora {handle} está entre las cuentas que te inspiran."
FOLLOWED_COMPETITOR = "Listo: ahora {handle} está entre tus competidores."
#: The account already had a label (another tab): nothing was changed.
ALREADY_FOLLOWED = "{handle} ya estaba entre tus cuentas."
FOLLOW_FAILED = "No pudimos seguir esta cuenta. Inténtalo de nuevo."
LOAD_ERROR = "No pudimos cargar las cuentas. Inténtalo de nuevo."
DONE_LABEL = "Listo"
RESET_LABEL = "Quitar filtros"
FILTERS_LABEL = "Filtros"
#: The business has no rubro yet: the view shows no account (never another rubro's) and
#: reads nothing — only this, with the way to the category in the Brand Kit's «Tu rubro
#: y tus etiquetas» (Deivid, 2026-11-27: it saves `connect.sector` there now) and back.
NO_RUBRO_VIEW = (
    "Para mostrarte cuentas de tu rubro, primero elige la categoría de tu negocio en tu "
    "identidad de marca."
)
NO_RUBRO_ACTION = "Elegir mi categoría"
NO_RUBRO_HREF = f"{catalog_vm.BRAND_KIT_PATH}?" + urlencode(
    {
        catalog_vm.BRAND_SECTION_PARAM: "rubro",
        catalog_vm.RETURN_PARAM: catalog_vm.IDEAS_RETURN_PATH,
    }
)
#: The review of the account just followed (RF-07a, Deivid 2026-11-27), over the list.
FOLLOWED_READING = (
    "Estamos revisando sus reels con tus productos. La lista se actualiza sola en unos minutos."
)
FOLLOWED_NONE = "Revisamos sus reels y ninguno encaja con tus productos por ahora."
FOLLOWED_NO_REELS = "No encontramos reels recientes de esta cuenta para revisar."
FOLLOWED_SLOW = (
    "La revisión de sus reels está tardando más de lo normal. Vuelve en un rato para verlos."
)
#: How long the screen keeps waiting for that review (the RF-14 search's own patience).
FOLLOWED_PATIENCE_SECONDS = 15 * 60
#: The cards' accessible name.
LIST_LABEL = "Reels de cuentas nuevas"

# --------------------------------------------------------------------------------------
# filters
# --------------------------------------------------------------------------------------

AXIS_NETWORK = "network"
AXIS_FOLLOWERS = "followers"
#: Deivid, 2026-11-27: «Todas», «Tu país» and «Locales» (the business's city); the rubro
#: is always the business's own (no filter), and only names the paid search.
AXIS_PLACE = "place"
PLACE_COUNTRY = "country"
PLACE_LOCAL = "local"
AXIS_VIEWS = "views"
AXIS_ENGAGEMENT = "engagement"
AXES: tuple[str, ...] = (
    AXIS_NETWORK,
    AXIS_FOLLOWERS,
    AXIS_PLACE,
    AXIS_VIEWS,
    AXIS_ENGAGEMENT,
)
AXIS_LABELS: dict[str, str] = {
    AXIS_NETWORK: "Canal",
    AXIS_FOLLOWERS: "Seguidores",
    AXIS_PLACE: "Lugar",
    AXIS_VIEWS: "Vistas por video",
    AXIS_ENGAGEMENT: "Interacción",
}
#: The «no filter» option of each axis, first in its group.
ALL_LABELS: dict[str, str] = {
    AXIS_NETWORK: "Todos",
    AXIS_FOLLOWERS: "Todos",
    AXIS_PLACE: "Todas",
    AXIS_VIEWS: "Cualquiera",
    AXIS_ENGAGEMENT: "Cualquiera",
}
#: Thresholds the owner picks from (no free number to type on a phone).
VIEWS_OPTIONS: tuple[tuple[str, str], ...] = (
    ("1000", "Desde 1 mil"),
    ("10000", "Desde 10 mil"),
    ("100000", "Desde 100 mil"),
)
ENGAGEMENT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("0.01", "Desde 1 %"),
    ("0.03", "Desde 3 %"),
    ("0.05", "Desde 5 %"),
)
#: A short line under a group's name, where the word alone does not say it.
AXIS_HINTS: dict[str, str] = {
    AXIS_ENGAGEMENT: "Cuántos dan me gusta o comentan por cada 100 vistas.",
}

OPTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    AXIS_NETWORK: tuple(NETWORK_LABELS.items()),
    AXIS_FOLLOWERS: tuple((band.key, band.label) for band in FOLLOWER_BANDS),
    AXIS_PLACE: ((PLACE_COUNTRY, "Tu país"), (PLACE_LOCAL, "Locales")),
    AXIS_VIEWS: VIEWS_OPTIONS,
    AXIS_ENGAGEMENT: ENGAGEMENT_OPTIONS,
}


@dataclass(frozen=True)
class AccountsChoice:
    """The drawer's filters ("" = no filter on that axis). One value per axis — a radio
    group each, the fewest taps on a phone."""

    network: str = ""
    followers: str = ""
    place: str = ""
    views: str = ""
    engagement: str = ""

    @property
    def active(self) -> int:
        """How many axes narrow the list."""
        return sum(bool(getattr(self, f.name)) for f in fields(self))

    def value(self, axis: str) -> str:
        return str(getattr(self, axis))

    def to_filters(self, context: SearchContext | None = None) -> DiscoverFilters:
        """The backend's filters (`DiscoverFilters`); an unknown value is no filter. «Tu
        país» and «Locales» name the business's country and city (`context`); without
        them they filter nothing."""
        known = sanitized(self, context)
        where = context or SearchContext()
        return DiscoverFilters(
            networks=(known.network,) if known.network else (),
            follower_bands=(known.followers,) if known.followers else (),
            region_codes=(where.country_code,) if known.place == PLACE_COUNTRY else (),
            city_slug=where.city if known.place == PLACE_LOCAL else "",
            # always the business's own rubro (Deivid, 2026-11-27): never another one's
            business_rubro=where.rubro if where.rubro in paid.RUBRO_QUERIES else "",
            min_median_views=int(known.views) if known.views else None,
            min_engagement=float(known.engagement) if known.engagement else None,
        )


NO_CHOICE = AccountsChoice()


def sanitized(choice: AccountsChoice, context: SearchContext | None = None) -> AccountsChoice:
    """Drop any value that is not one of its axis' options (the browser sends strings);
    with a `context`, also «Tu país» / «Locales» when the business has no country / city."""
    known = AccountsChoice(
        **{
            axis: choice.value(axis) if choice.value(axis) in dict(OPTIONS[axis]) else ""
            for axis in AXES
        }
    )
    if context is not None and known.place:
        offered = {o["value"] for o in place_options(context)}
        if known.place not in offered:
            known = replace(known, place="")
    return known


def set_axis(choice: AccountsChoice, axis: str, value: str) -> AccountsChoice:
    """One axis set to `value` ("" = «Todos»); an unknown axis or value changes nothing."""
    if axis not in AXES:
        return choice
    value = str(value or "")
    if value and value not in dict(OPTIONS[axis]):
        return choice
    return replace(choice, **{axis: value})


def place_options(context: SearchContext) -> list[dict[str, str]]:
    """«Todas», «Tu país (Colombia)» when the business's country is known and «Locales
    (Cúcuta)» only when its identity names a city."""
    options = [{"value": "", "label": ALL_LABELS[AXIS_PLACE]}]
    if context.country_code:
        name = region_name(context.country_code)
        label = f"Tu país ({name})" if name else "Tu país"
        options.append({"value": PLACE_COUNTRY, "label": label})
    if context.city:
        options.append({"value": PLACE_LOCAL, "label": f"Locales ({place_name(context.city)})"})
    return options


def group_options(axis: str, context: SearchContext | None = None) -> list[dict[str, str]]:
    """«Todos» and the axis' options, as the drawer's radio rows (the place's depend on
    the business: `place_options`)."""
    if axis == AXIS_PLACE:
        return place_options(context or SearchContext())
    return [
        {"value": "", "label": ALL_LABELS[axis]},
        *({"value": value, "label": label} for value, label in OPTIONS[axis]),
    ]


# --------------------------------------------------------------------------------------
# rows
# --------------------------------------------------------------------------------------


def _decimal(value: float) -> str:
    """One decimal with a comma (half up, as a person rounds), without a trailing «,0»:
    4.5 → «4,5», 12.0 → «12», 1.25 → «1,3»."""
    rounded = Decimal(repr(float(value))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    text = f"{rounded:.1f}".replace(".", ",")
    return text[:-2] if text.endswith(",0") else text


def short_number(value: float) -> str:
    """How a person says a count: 950 → «950», 4_520 → «4,5 mil», 12_400 → «12 mil»,
    1_250_000 → «1,3 millones», 1_000_000 → «1 millón»."""
    n = max(0.0, float(value))
    if n < 1_000:
        return str(int(round(n)))
    if n < 10_000:
        return f"{_decimal(n / 1_000)} mil"
    if n < 999_500:
        return f"{int(round(n / 1_000))} mil"
    millions = _decimal(n / 1_000_000)
    return f"{millions} millón" if millions == "1" else f"{millions} millones"


def count_of(value: float, noun: str) -> str:
    """A count before its noun, as Spanish says it: «22 mil seguidores», but «2,5 millones
    de seguidores» and «1 millón de vistas» — a million takes «de»."""
    said = short_number(value)
    joiner = " de " if said.endswith(("millón", "millones")) else " "
    return f"{said}{joiner}{noun}"


def percent(fraction: float) -> str:
    """0.0321 → «3,2 %» (a fraction of views)."""
    return f"{_decimal(max(0.0, fraction) * 100)} %"


def region_name(code: str) -> str:
    if not code:
        return ""
    for country in COUNTRIES:
        if country.code == code:
            return country.name
    return country_name(code)


def facts_line(account: DiscoveredAccount) -> str:
    """Followers, region and rubro, the known ones: «12 mil seguidores · Colombia · Comida
    y bebida». "" when none is known."""
    parts: list[str] = []
    if account.followers is not None:
        parts.append(
            "1 seguidor" if account.followers == 1 else count_of(account.followers, "seguidores")
        )
    if region := region_name(account.region_code):
        parts.append(region)
    if account.rubro in NICHE_LABELS:
        parts.append(NICHE_DISPLAY_LABELS[account.rubro])
    return " · ".join(parts)


def reach_line(account: DiscoveredAccount) -> str:
    """Views per video and interaction, the known ones, in the filter's words: «4,5 mil
    vistas por video · 3,2 % de interacción». The pool's searches only give an average:
    «Unas 4,5 mil vistas por video», «Unos 1,6 millones de vistas por video» (millón is
    masculine), «Cerca de 1 millón de vistas por video»."""
    parts: list[str] = []
    if account.median_views is not None:
        views = count_of(account.median_views, "vistas por video")
        if account.views_source == VIEWS_SIGHTINGS:
            if views.startswith("1 millón"):
                about = "Cerca de"  # «Unos 1 millón» sounds wrong
            elif " de vistas" in views:
                about = "Unos"
            else:
                about = "Unas"
            views = f"{about} {views}"
        parts.append(views)
    if account.engagement is not None:
        parts.append(f"{percent(account.engagement)} de interacción")
    return " · ".join(parts)


def account_fields(account: DiscoveredAccount) -> dict[str, str]:
    """What a card says of its account (strings only: a Reflex var)."""
    handle = f"@{account.handle}"
    return {
        "account_key": account_key(account.network, account.handle),
        "facts": facts_line(account),
        "reach": reach_line(account),
        "inspiration_label": f"{FOLLOW_INSPIRATION}: {handle}",
        "competitor_label": f"{FOLLOW_COMPETITOR}: {handle}",
    }


def best_reel(reels: Sequence[PublicReel]) -> PublicReel | None:
    """The account's most viewed reel (the one its card shows); None without reels."""
    if not reels:
        return None
    return min(reels, key=lambda r: (-(r.views or 0), r.network, r.reel_id))


def new_account_card(
    account: DiscoveredAccount, reels: Sequence[PublicReel], *, now: datetime
) -> dict[str, str] | None:
    """One card of the view: the account's most viewed reel as the screen's reel card
    (`reels_ideas_vm.idea_card`) plus its account's fields. No verdict of this business
    exists for it — the product check only reviews followed accounts — so it is never
    «Tu producto» and never offers «Hacer uno parecido». None without reels."""
    reel = best_reel(reels)
    if reel is None:
        return None
    # RF-09: no badge on a new account's card (no rubro or 90-day measure of it is read
    # here); `idea_card` leaves every badge key empty, so nothing is painted
    card = reels_ideas_vm.idea_card(Idea(rank=0, window_days=0, reel=reel, verdict=None), now=now)
    card["rank"] = ""
    card["can_replicate"] = ""
    card["affinity"] = ""
    card.update(account_fields(account))
    return card


#: RF-07a (Deivid, 2026-11-27): while the account just followed is being reviewed, the
#: list shows its reels Qualify already keeps (free), its most viewed first, up to this
#: many — each with this line in place of «Hacer uno parecido» (not reviewed yet).
FOLLOWED_SHOWN = 12
FOLLOWED_PENDING_NOTE = "Lo estamos revisando con tus productos."
FOLLOWED_LIST_LABEL = "Reels de la cuenta que estamos revisando"
#: «Ninguno encaja» (and any other ended review with nothing to show) on the account's
#: side: the way back to every account of that side, in place of the empty state.
SHOW_ALL_INSPIRING = "Ver todas tus inspiraciones"
SHOW_ALL_COMPETITORS = "Ver todos tus competidores"
#: In «slow» the review is still looked at, less often (review of 2026-11-27).
FOLLOWED_SLOW_WATCH_MS = 60_000


def followed_cards(reels: Sequence[PublicReel], *, now: datetime) -> list[dict[str, str]]:
    """The reels kept of the account under review, in the screen's card shape: most viewed
    first, no rank, no affinity and never «Hacer uno parecido» — no verdict of this
    business exists for them yet. Empty without reels."""
    ordered = sorted(reels, key=lambda r: (-(r.views or 0), r.network, r.reel_id))
    out: list[dict[str, str]] = []
    for reel in ordered[:FOLLOWED_SHOWN]:
        # RF-09: no badge while it is reviewed (`idea_card` leaves every badge key empty)
        card = reels_ideas_vm.idea_card(
            Idea(rank=0, window_days=0, reel=reel, verdict=None), now=now
        )
        card["rank"] = ""
        card["can_replicate"] = ""
        card["affinity"] = ""
        out.append(card)
    return out


def to_bring(
    accounts: Sequence[DiscoveredAccount], kept: Mapping[tuple[str, str], object]
) -> list[DiscoveredAccount]:
    """The first `BRING_LIMIT` accounts with no reel kept: first the ones the rubro rule
    already lets in (review, profile), then the candidates only a search term named — they
    may not show once their reels are judged, so the credits go to the sure ones first
    (round 10). The view's order within each."""
    missing = [a for a in accounts if a.key not in kept]
    sure = [a for a in missing if a.rubro_evidence != RUBRO_BY_SEARCH]
    unsure = [a for a in missing if a.rubro_evidence == RUBRO_BY_SEARCH]
    return [*sure, *unsure][:BRING_LIMIT]


def shown_after_bring(
    account: DiscoveredAccount, reels: Sequence[PublicReel], rubro: str, *, now: datetime
) -> bool:
    """An account just brought shows only if the rubro rule lets it in: a candidate only a
    search term named is judged now by its reels' captions (`reels_name_rubro`, the last
    `REELS_RUBRO_DAYS`) — the credit is spent, but the screen never shows another
    rubro's reels (Deivid, 2026-11-27, round 10)."""
    if account.rubro_evidence != RUBRO_BY_SEARCH:
        return True
    since = now - timedelta(days=REELS_RUBRO_DAYS)
    captions = [r.caption for r in reels if r.taken_at is None or r.taken_at >= since]
    return reels_name_rubro(captions, rubro)


def bringing_title(done: int, total: int) -> str:
    return BRINGING_TITLE.format(done=done, total=total)


def bringing_percent(done: int, total: int) -> int:
    return 100 if total <= 0 else min(100, round(100 * done / total))


def without(shown: Sequence[Mapping[str, str]], key: str) -> list[dict[str, str]]:
    """The cards once an account is followed: its card leaves (it is labeled now)."""
    return [dict(r) for r in shown if r.get("account_key") != key]


def parse_key(key: str) -> tuple[str, str] | None:
    """`(network, handle)` of an account key; None for anything else."""
    return parse_account_key(key)


def follow_target(key: str, label: str, shown: Sequence[Mapping[str, str]]) -> tuple[str, str]:
    """`(network, handle)` of a «Seguir como…» press, or a ValueError: only an account on
    screen, only `referente` / `competencia`."""
    if label not in FOLLOW_LABELS:
        raise ValueError(f"not a follow label: {label!r}")
    if key not in {r.get("account_key") for r in shown}:
        raise ValueError("not an account on screen")
    pair = parse_account_key(key)
    if pair is None:
        raise ValueError(f"not an account key: {key!r}")
    return pair


def followed_text(label: str, handle: str, *, created: bool) -> str:
    if not created:
        return ALREADY_FOLLOWED.format(handle=handle)
    template = FOLLOWED_COMPETITOR if label == "competencia" else FOLLOWED_INSPIRATION
    return template.format(handle=handle)


def cap_notice(status: str, *, renewal: str = "") -> str:
    """The business's cap, in the owner's words ("" for any other status)."""
    if status == "daily_cap":
        return DAILY_LIMIT_TEXT
    if status == "monthly_cap":
        return MONTHLY_LIMIT_TEXT.format(renewal=renewal or "próximo mes")
    return ""


# --------------------------------------------------------------------------------------
# the paid search (RF-07b)
# --------------------------------------------------------------------------------------

SEARCH_NONE = ""  # enough accounts: nothing is offered
SEARCH_OFFER = "offer"  # «Encontramos pocas cuentas…» + the button
SEARCH_INSTAGRAM = "instagram"  # Instagram has no user search
SEARCH_CAPPED = "capped"  # the search's own budget (or the business's) is spent
SEARCH_NO_RUBRO = "no_rubro"  # nothing says what to search for


@dataclass(frozen=True)
class SearchContext:
    """What the search names, from the Brand Kit (`connect`): its rubro (a
    `RUBRO_QUERIES` key, "" when none), its city and its country."""

    rubro: str = ""
    city: str = ""
    country_code: str = ""


@dataclass(frozen=True)
class SearchPlan:
    """What «Buscar más cuentas en TikTok» would search: the rubro, the place and TikTok's
    region. `rubro` "" = nothing to search for."""

    rubro: str
    city: str
    region_code: str


def search_plan(choice: AccountsChoice, context: SearchContext) -> SearchPlan:
    """Always the business's own rubro, city and country (Deivid, 2026-11-27): what it
    finds is «Locales». The filters only choose what the list shows."""
    rubro = context.rubro if context.rubro in paid.RUBRO_QUERIES else ""
    return SearchPlan(rubro, context.city, context.country_code)


@dataclass(frozen=True)
class SearchOffer:
    mode: str
    text: str
    tone: str = "info"


def search_offer(
    *,
    total: int,
    choice: AccountsChoice,
    context: SearchContext,
    cap_text: str = "",
) -> SearchOffer:
    """Under the cards: nothing with `FEW_RESULTS` or more accounts; else the button, or why
    there is none — Instagram, the budget spent (`cap_text`, the backend's sentence), or no
    rubro to search for."""
    if total >= FEW_RESULTS:
        return SearchOffer(SEARCH_NONE, "")
    if sanitized(choice).network == "instagram":
        return SearchOffer(SEARCH_INSTAGRAM, INSTAGRAM_TEXT)
    if cap_text:
        return SearchOffer(SEARCH_CAPPED, cap_text, "warn")
    if not search_plan(choice, context).rubro:
        return SearchOffer(SEARCH_NO_RUBRO, NO_RUBRO_TEXT)
    return SearchOffer(SEARCH_OFFER, FEW_TEXT if total else NONE_TEXT)


@dataclass(frozen=True)
class SearchAnswer:
    """What the view says after a search: a sentence and its tone ("" = nothing)."""

    text: str
    tone: str


def after_search(
    status: str,
    message: str | None,
    *,
    before: int,
    after: int | None,
    place_chosen: bool = False,
) -> SearchAnswer:
    """The search's outcome in the owner's words. `before` / `after` are the list's totals
    around it (`after` None: the list could not be read again); `place_chosen`: «Lugar» is
    not «Todas», so trying «Todas» is worth saying when nothing new was found."""
    if status in ("daily_cap", "monthly_cap"):
        return SearchAnswer(message or DAILY_CAP_TEXT, "warn")
    if status == "instagram_unsupported":
        return SearchAnswer(INSTAGRAM_TEXT, "info")
    if status in ("unavailable", "error"):
        return SearchAnswer(UNAVAILABLE_TEXT, "error")
    if status == "enough_results":
        return SearchAnswer("", "")
    if message:  # nothing found: this view's own words, a cap's sentence as it comes
        if message == paid.NO_NEW_TEXT:
            message = NO_NEW_TEXT if place_chosen else NO_NEW_TEXT_ALL_PLACES
        return SearchAnswer(message, "info")
    if after is None:
        return SearchAnswer("", "")
    added = after - before
    if added <= 0:
        return SearchAnswer(FILTERED_OUT_TEXT, "info")
    return SearchAnswer(FOUND_TEXT_ONE if added == 1 else FOUND_TEXT.format(n=added), "ok")


__all__ = [
    "AXES",
    "AXIS_LABELS",
    "BRING_LIMIT",
    "ENTRY_LABEL",
    "NO_CHOICE",
    "AccountsChoice",
    "SearchContext",
    "account_fields",
    "after_search",
    "best_reel",
    "bringing_percent",
    "bringing_title",
    "cap_notice",
    "facts_line",
    "follow_target",
    "followed_text",
    "group_options",
    "new_account_card",
    "percent",
    "reach_line",
    "sanitized",
    "search_offer",
    "search_plan",
    "set_axis",
    "short_number",
    "to_bring",
    "without",
]
