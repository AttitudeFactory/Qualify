"""«Descubrir cuentas nuevas» — free discovery from the shared pool (RF-07a, m-25119467).

Epic m-24872324, `docs/epica-filtrado-reels.md` (cost option B: the shared pool first, a paid
search only afterwards — RF-07b). A business is offered public accounts the pool already
knows (`creators`, fed by every business's searches through `creator_sightings`) that it
has not labeled yet, and the owner may follow one as inspiration (`referente`) or as a
competitor (`competencia`).

## What this module guarantees

- **Free.** Listing and filtering read Postgres only: `creators`, `creator_sightings`,
  `public_reels` (global, migrations 0036 / 0117 / 0182) and the business's own
  `brand_account_labels`. No ScrapeCreators, no Claude, no `vendor_usage_events` row. When
  fewer than `FEW_RESULTS` accounts match, the page says so (`few_results`) and stops:
  RF-07b decides whether to pay.
- **Never reveals other businesses.** The global tables name no tenant (0117's rule); the
  only per-tenant table read is `brand_account_labels`, through `tenant_session` (RLS with
  the `NULLIF(current_setting('app.tenant_id', true), '')::uuid` policy) and filtered to the
  brand. Nothing returned says how many businesses saw or follow an account, nor which
  search terms found it.
- **«Locales»** (`DiscoverFilters.city_slug`, Deivid 2026-11-27): an account some search by
  that city came across — a `creator_sightings` row with its `city_slug` (written by the
  Referentes search seeded with the business's city, and by RF-07b's paid search when its
  query names the city). The slug never says which business searched.
- **Never proposes what the brand already labeled** — `referente`, `competencia` and,
  above all, `detractor` (epic decision 3: detractors are out of the epic).
- **Assisted, never autonomous.** `follow_account` is the only write, it needs the owner's
  user id (the click), it only ever writes `referente` / `competencia`, it goes through
  `ReferentesRepository.set_label`, and it is idempotent: a second click, or an account
  that already has any label, leaves the stored label as it is (see `follow_account` for
  the one race it does not close).

## Each fact and where it came from (`*_source`)

- followers — `profile` (a profile read backed the row, `creators.read_at`) or `search`
  (the count a search feed showed); "" when unknown.
- region / rubro — `creators.region_source` / `rubro_source` from RF-04
  (`creators/region_rubro.py`): free sources for the region, the account review for the
  rubro.
- views — `public_reels`: the median views of the account's stored reels that are at least
  `metrics.MATURITY_DAYS` old and show their counts (`metrics.is_measurable`), from
  `metrics.MIN_SAMPLE` reels up; else `sightings`: the average views per post the pool's
  searches saw (`creators.views_seen / posts_seen`, also from `MIN_SAMPLE` posts) — an
  average, not a median, so the screen must say «promedio» for it; else none.
- interaction — `(likes + comments) / views`: the median over the same reels
  (`metrics.engagement_rate`), else the searches' totals when they saw some likes or
  comments (hidden likes read 0, which means unknown); else none.

## Default order (the screen offers no «Ordenar por», epic decision)

Deivid, 2026-11-26 (option A, after testing it live): interaction first put small,
unrelated accounts on top (music, programming); the list now leads with reach.

1. more views per video (the `median_views` figure; unknowns last);
2. higher interaction (unknowns last);
3. more followers (unknowns last);
4. how often the pool's searches came across the account (`creator_sightings.times`) — a
   relevance signal; never shown;
5. network, handle — a total order, so pages never repeat or skip an account.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from qualify_api.creators.metrics import MATURITY_DAYS, MIN_SAMPLE
from qualify_api.creators.models import NETWORKS
from qualify_api.referentes.ai import RUBRO_OTHER, RUBROS, normalize_country
from qualify_api.referentes.discovery_seed import NICHE_TAXONOMY, _fold, _slug
from qualify_api.referentes.repository import (
    AccountLabel,
    ReferentesRepository,
    normalize_handle,
)
from qualify_api.tenancy.models import Brand

#: Version of this read (ranking + what each fact means). Bump when either changes.
DISCOVER_VERSION = "discover-accounts-3"

#: Under this many matches the page carries `few_results`, the signal RF-07b reads to
#: decide whether a paid search is worth it. Nothing is paid here.
FEW_RESULTS = 8

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50

#: The two labels the owner can give from this list (never `detractor`).
FOLLOW_LABELS: tuple[str, ...] = ("referente", "competencia")
FollowLabel = Literal["referente", "competencia"]

#: Why an account not reviewed yet is in the business's rubro (Deivid, 2026-11-27, round
#: 10): `RUBRO_BY_REVIEW` the account review gave it that rubro; `RUBRO_BY_PROFILE` its
#: bio, category or hashtags name it; `RUBRO_BY_REELS` the captions of its kept reels do,
#: in `REELS_RUBRO_MIN` of them and at least `REELS_RUBRO_SHARE` of the ones of the last
#: `REELS_RUBRO_DAYS`; `RUBRO_BY_SEARCH` only a search term that found it does and no reel
#: of it is kept — a CANDIDATE: the screen brings its reels and judges them before it ever
#: shows it. A search term alone never shows an account (searches bring noise: measured
#: 2026-11-27, a travel creator found by «restaurantes», 0 of 8 reels about food).
RUBRO_BY_REVIEW = "review"
RUBRO_BY_PROFILE = "profile"
RUBRO_BY_REELS = "reels"
RUBRO_BY_SEARCH = "search"
#: Measured on `qualify_rf05_live`, 2026-11-27 (food_drink): accounts found only by a term
#: scored 0/8, 0/7 and 2/9 (a local influencer with two sponsored meals) against 10/10 for
#: a food creator; food accounts named by their profile score 50–100 % in Spanish. 2 reels
#: AND 30 % keeps the two sponsored meals out and every Spanish food account in.
REELS_RUBRO_MIN = 2
REELS_RUBRO_SHARE = 0.3
#: The reels judged: those of the last year, the window the view shows them from
#: (`creators.account_reels.SHOWN_DAYS`).
REELS_RUBRO_DAYS = 365

#: Sources of each fact (see the module docstring).
FOLLOWERS_PROFILE = "profile"
FOLLOWERS_SEARCH = "search"
VIEWS_PUBLIC_REELS = "public_reels"
VIEWS_SIGHTINGS = "sightings"

#: Exact client-facing texts (ticket m-25119467, «Criterios de aceptación»).
TITLE = "Descubrir cuentas nuevas"
FOLLOW_AS_INSPIRATION = "Seguir como inspiración"
FOLLOW_AS_COMPETITOR = "Seguir como competidor"
EMPTY_TEXT = "Todavía no encontramos cuentas nuevas con estos filtros."
FOLLOW_BUTTONS: dict[str, str] = {
    "referente": FOLLOW_AS_INSPIRATION,
    "competencia": FOLLOW_AS_COMPETITOR,
}

Key = tuple[str, str]


@dataclass(frozen=True)
class FollowerBand:
    """A followers range, `low <= followers < high` (`high=None`: no ceiling)."""

    key: str
    label: str
    low: int
    high: int | None


FOLLOWER_BANDS: tuple[FollowerBand, ...] = (
    FollowerBand("hasta_10k", "Hasta 10 mil", 0, 10_000),
    FollowerBand("10k_50k", "De 10 mil a 50 mil", 10_000, 50_000),
    FollowerBand("50k_200k", "De 50 mil a 200 mil", 50_000, 200_000),
    FollowerBand("200k_1m", "De 200 mil a 1 millón", 200_000, 1_000_000),
    FollowerBand("mas_1m", "Más de 1 millón", 1_000_000, None),
)
_BANDS_BY_KEY = {band.key: band for band in FOLLOWER_BANDS}


@dataclass(frozen=True)
class DiscoverFilters:
    """What the owner filters by. Empty = no filter on that fact; within one fact the
    values are alternatives (OR), across facts all must hold (AND). A threshold filter
    leaves out the accounts whose figure is unknown."""

    networks: tuple[str, ...] = ()
    follower_bands: tuple[str, ...] = ()
    region_codes: tuple[str, ...] = ()
    rubros: tuple[str, ...] = ()
    min_median_views: int | None = None
    #: A fraction: 0.03 = 3 % interaction.
    min_engagement: float | None = None
    #: «Locales» (Deivid, 2026-11-27): accounts a search by this city came across
    #: (`creator_sightings.city_slug`, the slug of `city_slug_of`). "" = no filter.
    city_slug: str = ""
    #: The business's own rubro (a `RUBROS` key other than `otro`), always applied by the
    #: screen (Deivid, 2026-11-27): an account is in it when the account review gave it
    #: that rubro, or — not reviewed yet — when its bio, category or hashtags name it, or
    #: its kept reels' captions do (`rubro_evidence`); one only a search term names comes
    #: as a candidate (`RUBRO_BY_SEARCH`). "" = no rubro rule.
    business_rubro: str = ""

    def __post_init__(self) -> None:
        networks = tuple(dict.fromkeys(n.strip().lower() for n in self.networks))
        bad = [n for n in networks if n not in NETWORKS]
        if bad:
            raise ValueError(f"networks must be among {NETWORKS}, got {bad}")
        bands = tuple(dict.fromkeys(self.follower_bands))
        bad = [b for b in bands if b not in _BANDS_BY_KEY]
        if bad:
            raise ValueError(f"unknown follower bands {bad}")
        regions = tuple(dict.fromkeys(normalize_country(r) for r in self.region_codes))
        if "" in regions:
            raise ValueError(f"not a country code among {self.region_codes}")
        rubros = tuple(dict.fromkeys(self.rubros))
        bad = [r for r in rubros if r not in RUBROS]
        if bad:
            raise ValueError(f"rubros must be among {RUBROS}, got {bad}")
        if self.min_median_views is not None and self.min_median_views < 0:
            raise ValueError("min_median_views must be >= 0")
        if self.min_engagement is not None and not (
            math.isfinite(self.min_engagement) and self.min_engagement >= 0
        ):
            raise ValueError("min_engagement must be a finite fraction >= 0")
        object.__setattr__(self, "networks", networks)
        object.__setattr__(self, "follower_bands", bands)
        object.__setattr__(self, "region_codes", regions)
        object.__setattr__(self, "rubros", rubros)
        object.__setattr__(self, "city_slug", city_slug_of(self.city_slug))
        if self.business_rubro and self.business_rubro not in NICHE_TAXONOMY:
            raise ValueError(f"business_rubro must be one of {tuple(NICHE_TAXONOMY)}")


@dataclass(frozen=True)
class DiscoveredAccount:
    """One proposal, with what the owner needs to decide and where each fact came from."""

    network: str
    handle: str
    full_name: str = ""
    avatar_url: str = ""
    profile_url: str = ""
    followers: int | None = None
    followers_source: str = ""
    region_code: str = ""
    region_source: str = ""
    rubro: str = ""
    rubro_source: str = ""
    median_views: float | None = None
    views_source: str = ""
    views_sample: int = 0
    engagement: float | None = None
    engagement_source: str = ""
    engagement_sample: int = 0
    #: Why it is in the business's rubro (`RUBRO_BY_*`); "" without a rubro rule.
    rubro_evidence: str = ""

    @property
    def key(self) -> Key:
        return (self.network, self.handle)


@dataclass(frozen=True)
class DiscoverPage:
    accounts: tuple[DiscoveredAccount, ...]
    page: int
    page_size: int
    total: int
    #: Fewer than `FEW_RESULTS` accounts match: RF-07b may offer a paid search. Never acted
    #: on here.
    few_results: bool
    version: str = DISCOVER_VERSION

    @property
    def has_more(self) -> bool:
        return (self.page + 1) * self.page_size < self.total


@dataclass(frozen=True)
class FollowResult:
    label: AccountLabel
    #: False when the account already had a label — it was left untouched (idempotent).
    created: bool


@dataclass(frozen=True)
class SuggestedFilters:
    """Starting filters from the brand's own labeled accounts: their most common region
    and rubro. Empty when the brand has none with that fact."""

    region_code: str = ""
    rubro: str = ""


# --------------------------------------------------------------------------------------
# pure rules, shared by both stores
# --------------------------------------------------------------------------------------


def _page_args(page: int, page_size: int) -> tuple[int, int]:
    if page < 0:
        raise ValueError("page must be >= 0")
    if not 1 <= page_size <= MAX_PAGE_SIZE:
        raise ValueError(f"page_size must be between 1 and {MAX_PAGE_SIZE}")
    return page, page_size


def matches(account: DiscoveredAccount, filters: DiscoverFilters) -> bool:
    if filters.networks and account.network not in filters.networks:
        return False
    if filters.follower_bands:
        if account.followers is None:
            return False
        if not any(
            band.low <= account.followers and (band.high is None or account.followers < band.high)
            for band in (_BANDS_BY_KEY[k] for k in filters.follower_bands)
        ):
            return False
    if filters.region_codes and account.region_code not in filters.region_codes:
        return False
    if filters.rubros and account.rubro not in filters.rubros:
        return False
    if filters.min_median_views is not None and (
        account.median_views is None or account.median_views < filters.min_median_views
    ):
        return False
    return filters.min_engagement is None or (
        account.engagement is not None and account.engagement >= filters.min_engagement
    )


def order_key(account: DiscoveredAccount, seen_times: int = 0) -> tuple[Any, ...]:
    """The default order (module docstring), as an ascending sort key."""
    return (
        -(account.median_views if account.median_views is not None else -math.inf),
        -(account.engagement if account.engagement is not None else -math.inf),
        -(account.followers if account.followers is not None else -1),
        -seen_times,
        account.network,
        account.handle,
    )


def city_slug_of(city: str) -> str:
    """The slug a sighting keeps for a city (`creator_sightings.city_slug`): «San
    Cristóbal» → «sancristobal» — the rule the searches write it with
    (`discovery_seed._slug`)."""
    return _slug(str(city or ""))


#: Lower case and the Spanish accents folded, as `discovery_seed._fold` reads a text.
_FOLD_SQL = (
    "translate(lower({x}), 'áàäâãåéèëêíìïîóòöôõúùüûñçÁÀÄÂÃÅÉÈËÊÍÌÏÎÓÒÖÔÕÚÙÜÛÑÇ', "
    "'aaaaaaeeeeiiiiooooouuuuncaaaaaaeeeeiiiiooooouuuunc')"
)


#: RUBRO-001 (Deivid approved, 2026-11-27, round 11): the words this filter adds to and
#: drops from the taxonomy's, measured on 140 accounts labeled by hand
#: (`docs/modelos-generativos/medicion-rubro-descubrir-cuentas-20261127.md`). Kept here,
#: not in `discovery_seed.NICHE_TAXONOMY`: the Referentes search («Negocios parecidos al
#: tuyo») reads that one and was not measured with them.
FILTER_EXTRA: dict[str, tuple[str, ...]] = {
    # «#nycfood», «smashburgers», «hamburguesas_mati»: the food accounts it was losing
    # review of 2026-11-27: never «petfood», «dogfood», «catfood» nor «foodbank»
    "food_drink": (
        "burger",
        "hamburgues",
        r"\bsmash",
        "recipe",
        "cooking",
        r"(?<!pet)(?<!dog)(?<!cat)food(?!bank)",
    ),
    # never «techno» nor «technique»
    "technology": (r"\btech(?!n)", "coding", "gadget"),
    # the handle is read now: never «fitzgerald»
    "fitness_health": (r"\bfit(?!z)",),
    # entertainment gains none: «funny» let in four accounts of other rubros, and «meme» /
    # «comedy» three («gamingmemes», «memes.ai», a gaming «comedy» tag) for one regained
    # (RUBRO-001 «Después del ajuste»; Deivid, 2026-11-27)
}
FILTER_DROP: dict[str, frozenset[str]] = {
    # a globe on a news account, «childfreelifestyle»
    "travel_lifestyle": frozenset({"\U0001f30e", "lifestyle"}),
    # a house on a recipes account, «propertymanagementflorida»
    "real_estate": frozenset({"\U0001f3e1", "property"}),
    # `food` without its boundary covers it
    "food_drink": frozenset({r"\bfood"}),
    "fitness_health": frozenset({r"\bfit"}),
}
#: Never read in a search term: «contenido sobre ia tachira» made 482 local accounts
#: technology candidates (RUBRO-001).
TERM_AMBIGUOUS: frozenset[str] = frozenset({r"\bia\b"})


def filter_keywords(rubro: str) -> list[str]:
    """The words this filter reads a profile with: the taxonomy's, `FILTER_DROP` out,
    `FILTER_EXTRA` in."""
    drop = FILTER_DROP.get(rubro, frozenset())
    words = [k for k in NICHE_TAXONOMY[rubro]["keywords"] if k not in drop]
    return list(dict.fromkeys([*words, *FILTER_EXTRA.get(rubro, ())]))


def term_keywords(rubro: str) -> list[str]:
    """The words a search term is read with (`TERM_AMBIGUOUS` out)."""
    return [k for k in filter_keywords(rubro) if k not in TERM_AMBIGUOUS]


def _postgres_regex(keywords: Sequence[str]) -> str:
    return "(" + "|".join(k.replace("\\b", "\\y") for k in keywords) + ")"


def _names(text: str, keywords: Sequence[str]) -> bool:
    folded = _fold(text)
    return any(re.search(k, folded) for k in keywords)


def rubro_regex(rubro: str) -> str:
    """`filter_keywords` as one Postgres regex, the word boundaries in Postgres' spelling."""
    return _postgres_regex(filter_keywords(rubro))


def term_regex(rubro: str) -> str:
    """`term_keywords` as one Postgres regex."""
    return _postgres_regex(term_keywords(rubro))


#: The taxonomy's words a bio can carry but a caption cannot: in captions they name
#: almost any reel (a song's credit, «hecho en casa», «venta de ropa», an app, a hotel
#: on a trip) — review of 2026-11-27, round 10. Left out of the captions' rule only.
CAPTION_AMBIGUOUS: frozenset[str] = frozenset(
    {
        r"venta de",
        r"\bcasa[s]?\b",
        r"musica",
        r"music",
        r"artista",
        r"artist",
        r"blogger",
        r"lifestyle",
        r"estilo de vida",
        r"hotel",
        r"aventura",
        r"\btour",
        r"\bapp\b",
        r"internet",
        r"\bia\b",
        r"health",
        r"\bsport",
        r"\bfit",
        r"running",
        r"academ",
        r"colegio",
        r"school",
        r"\bschool",
        r"\bstyle\b",
        r"salon",
        # laughing and flexing go on reels of any rubro (re-review of 2026-11-27)
        "😂",
        "💪",
    }
)


def caption_keywords(rubro: str) -> list[str]:
    """The filter's words a caption is judged with (`CAPTION_AMBIGUOUS` left out)."""
    return [k for k in filter_keywords(rubro) if k not in CAPTION_AMBIGUOUS]


def caption_regex(rubro: str) -> str:
    """`caption_keywords` as one Postgres regex (word boundaries in Postgres' spelling)."""
    return _postgres_regex(caption_keywords(rubro))


def reels_name_rubro(captions: Sequence[str], business_rubro: str) -> bool:
    """The captions (and their hashtags) of an account's reels name the rubro often
    enough: in `REELS_RUBRO_MIN` of them and at least `REELS_RUBRO_SHARE` of all. Free:
    the taxonomy's own words, the ambiguous ones out (`caption_keywords`)."""
    if not captions or business_rubro not in NICHE_TAXONOMY:
        return False
    words = caption_keywords(business_rubro)
    hits = sum(1 for c in captions if _names(c, words))
    return hits >= REELS_RUBRO_MIN and hits >= REELS_RUBRO_SHARE * len(captions)


def rubro_evidence(
    account_rubro: str,
    profile: str,
    captions: Sequence[str],
    terms: str,
    business_rubro: str,
) -> str:
    """The business's rubro rule (Deivid, 2026-11-27, round 10), as the `RUBRO_BY_*` that
    lets the account in, or "" (out). An account the review gave a rubro is in only with
    that same rubro; one not reviewed yet when its profile (bio, category, hashtags, its
    name and handle) names it, else when its kept reels' captions do; with no reel kept,
    a search term that found it makes it a candidate only. Nothing known → out (never
    another rubro's reels). Without a rubro rule every account is in (`RUBRO_BY_REVIEW`)."""
    if not business_rubro:
        return RUBRO_BY_REVIEW
    if account_rubro:
        return RUBRO_BY_REVIEW if account_rubro == business_rubro else ""
    if business_rubro not in NICHE_TAXONOMY:
        return ""
    if _names(profile, filter_keywords(business_rubro)):
        return RUBRO_BY_PROFILE
    if captions:
        return RUBRO_BY_REELS if reels_name_rubro(captions, business_rubro) else ""
    return RUBRO_BY_SEARCH if _names(terms, term_keywords(business_rubro)) else ""


def in_business_rubro(
    account_rubro: str,
    profile: str,
    business_rubro: str,
    *,
    captions: Sequence[str] = (),
    terms: str = "",
) -> bool:
    """`rubro_evidence` as a yes/no (a candidate counts: it is shown only once judged)."""
    return bool(rubro_evidence(account_rubro, profile, captions, terms, business_rubro))


def _check_follow_label(label: str) -> str:
    if label not in FOLLOW_LABELS:
        raise ValueError(f"an owner follows as one of {FOLLOW_LABELS}, got {label!r}")
    return label


def follow_account(
    repo: ReferentesRepository,
    *,
    tenant_id: UUID,
    brand_id: UUID,
    labeled_by: UUID,
    network: str,
    handle: str,
    label: FollowLabel,
) -> FollowResult:
    """«Seguir como inspiración / competidor» — the owner's click, never a job.

    Writes `brand_account_labels` through `ReferentesRepository.set_label`
    (`tenant_session`, RLS, `ON CONFLICT` on `uq_account_label`). Idempotent: when the
    account already carries any label for this brand (the same click twice, another tab,
    or a detractor mark) the stored label is returned as it is and nothing is written.

    The check and the write are two statements (`set_label` upserts and is shared with the
    Referentes wizard, so it is reused as it is): only a label written by the same owner in
    another tab in between those two statements could be replaced. The list never offers
    a labeled account, so that needs two screens racing on the same account."""
    if labeled_by is None:
        raise ValueError("following an account needs the owner who clicked")
    chosen = _check_follow_label(label)
    net = network.strip().lower()
    if net not in NETWORKS:
        raise ValueError(f"network must be one of {NETWORKS}, got {network!r}")
    hand = normalize_handle(handle)
    for existing in repo.labels(tenant_id=tenant_id, brand_id=brand_id):
        if (existing.network, existing.handle) == (net, hand):
            return FollowResult(label=existing, created=False)
    stored = repo.set_label(
        tenant_id=tenant_id,
        brand_id=brand_id,
        network=net,
        handle=hand,
        label=chosen,
        labeled_by=labeled_by,
    )
    return FollowResult(label=stored, created=True)


def _suggest(facts: Iterable[tuple[str, str]]) -> SuggestedFilters:
    regions: Counter[str] = Counter()
    rubros: Counter[str] = Counter()
    for region, rubro in facts:
        if region:
            regions[region] += 1
        if rubro and rubro != RUBRO_OTHER:
            rubros[rubro] += 1

    def top(counter: Counter[str]) -> str:
        # Most common; ties go to the alphabetically first, so the suggestion is stable.
        return min(counter, key=lambda v: (-counter[v], v)) if counter else ""

    return SuggestedFilters(region_code=top(regions), rubro=top(rubros))


# --------------------------------------------------------------------------------------
# stores
# --------------------------------------------------------------------------------------


class DiscoverStore(Protocol):
    def page(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        filters: DiscoverFilters,
        page: int = 0,
        page_size: int = DEFAULT_PAGE_SIZE,
        now: datetime | None = None,
    ) -> DiscoverPage:
        """The brand's proposals, filtered, in the default order. Raises `ValueError` for
        a brand the tenant does not own."""
        ...

    def suggested_filters(self, *, tenant_id: UUID, brand_id: UUID) -> SuggestedFilters: ...


@dataclass
class MemoryDiscoverStore:
    """Offline twin of `PostgresDiscoverStore`: a pool of accounts whose facts are already
    derived, and the labels of a `ReferentesRepository` (so a follow hides the account)."""

    labels_repo: ReferentesRepository
    pool: list[DiscoveredAccount] = field(default_factory=list)
    seen_times: dict[Key, int] = field(default_factory=dict)
    #: The city slugs the pool's searches came across each account in.
    cities: dict[Key, set[str]] = field(default_factory=dict)
    #: What each account says of itself (bio, category, hashtags), for the rubro rule of an
    #: account not reviewed yet.
    texts: dict[Key, str] = field(default_factory=dict)
    #: The search terms that found each account (`creator_sightings.term`).
    terms: dict[Key, str] = field(default_factory=dict)
    #: The captions of each account's kept reels, with when each was posted (None =
    #: unknown); `page` judges those of the last `REELS_RUBRO_DAYS`, as the SQL does.
    captions: dict[Key, list[tuple[datetime | None, str]]] = field(default_factory=dict)
    private: set[Key] = field(default_factory=set)
    brands: dict[UUID, UUID] = field(default_factory=dict)  # brand → tenant

    def add(
        self,
        account: DiscoveredAccount,
        *,
        seen_times: int = 0,
        cities: Iterable[str] = (),
        text: str = "",
        terms: str = "",
        captions: Iterable[str | tuple[datetime | None, str]] = (),
    ) -> None:
        account = replace(account, handle=normalize_handle(account.handle))
        self.pool = [a for a in self.pool if a.key != account.key] + [account]
        self.seen_times[account.key] = seen_times
        if text:
            self.texts[account.key] = f"{self.texts.get(account.key, '')} {text}".strip()
        if terms:
            self.terms[account.key] = f"{self.terms.get(account.key, '')} {terms}".strip()
        self.captions.setdefault(account.key, []).extend(
            c if isinstance(c, tuple) else (None, c) for c in captions
        )
        self.cities.setdefault(account.key, set()).update(
            slug for slug in (city_slug_of(c) for c in cities) if slug
        )

    def _check_brand(self, tenant_id: UUID, brand_id: UUID) -> None:
        if self.brands.get(brand_id) != tenant_id:
            raise ValueError("brand not found for this tenant")

    def _labeled(self, tenant_id: UUID, brand_id: UUID) -> set[Key]:
        return {
            (label.network, label.handle)
            for label in self.labels_repo.labels(tenant_id=tenant_id, brand_id=brand_id)
        }

    def page(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        filters: DiscoverFilters,
        page: int = 0,
        page_size: int = DEFAULT_PAGE_SIZE,
        now: datetime | None = None,
    ) -> DiscoverPage:
        page, page_size = _page_args(page, page_size)
        self._check_brand(tenant_id, brand_id)
        labeled = self._labeled(tenant_id, brand_id)
        since = (now or datetime.now(UTC)) - timedelta(days=REELS_RUBRO_DAYS)

        def evidence(a: DiscoveredAccount) -> str:
            if not filters.business_rubro:
                return ""
            return rubro_evidence(
                a.rubro,
                f"{self.texts.get(a.key, '')} {a.full_name} {a.handle}",
                [c for at, c in self.captions.get(a.key, ()) if at is None or at >= since],
                self.terms.get(a.key, ""),
                filters.business_rubro,
            )

        found = sorted(
            (
                replace(a, rubro_evidence=evidence(a))
                for a in self.pool
                if a.key not in labeled
                and a.key not in self.private
                and matches(a, filters)
                and (not filters.city_slug or filters.city_slug in self.cities.get(a.key, ()))
                and (not filters.business_rubro or evidence(a))
            ),
            key=lambda a: order_key(a, self.seen_times.get(a.key, 0)),
        )
        start = page * page_size
        return DiscoverPage(
            accounts=tuple(found[start : start + page_size]),
            page=page,
            page_size=page_size,
            total=len(found),
            few_results=len(found) < FEW_RESULTS,
        )

    def suggested_filters(self, *, tenant_id: UUID, brand_id: UUID) -> SuggestedFilters:
        self._check_brand(tenant_id, brand_id)
        followed = {
            (label.network, label.handle)
            for label in self.labels_repo.labels(tenant_id=tenant_id, brand_id=brand_id)
            if label.label in FOLLOW_LABELS
        }
        return _suggest((a.region_code, a.rubro) for a in self.pool if a.key in followed)


#: The whole read in one statement, filtered as early as possible: `candidates` applies the
#: owner's filters on `creators`' own columns (index `ix_creators_region_rubro`) and drops
#: the brand's labeled accounts, and only those accounts' reels and sightings are
#: aggregated. `:brand_id` filters the brand's labels; RLS on `brand_account_labels`
#: already limits them to the session's tenant. The global tables are read only as
#: aggregates per account — nothing per tenant comes out of them.
_POOL_SQL = """
WITH {term_hits}base AS MATERIALIZED (
    SELECT c.*, {profile_hit} AS profile_hit, {term_hit} AS term_hit
    FROM creators c
    WHERE NOT c.is_private AND NOT c.missing AND {base_where}
      AND NOT EXISTS (
          SELECT 1 FROM brand_account_labels l
          WHERE l.brand_id = :brand_id AND l.network = c.network AND l.handle = c.handle
      )
),
candidates AS MATERIALIZED (
    SELECT * FROM (
        SELECT c.*, {evidence} AS rubro_evidence FROM base c {reels_join}
    ) k
    WHERE {evidence_filter}
),
reel_stats AS (
    SELECT r.network, r.handle,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY r.views::float8) AS median_views,
           count(*) AS views_sample,
           percentile_cont(0.5) WITHIN GROUP (
               ORDER BY (coalesce(r.likes, 0) + coalesce(r.comments, 0))::float8 / r.views
           ) FILTER (WHERE r.likes IS NOT NULL) AS engagement,
           count(*) FILTER (WHERE r.likes IS NOT NULL) AS engagement_sample
    FROM public_reels r
    JOIN candidates c ON c.network = r.network AND c.handle = r.handle
    WHERE r.views > 0 AND NOT r.counts_hidden AND r.taken_at <= :mature_before
    GROUP BY r.network, r.handle
),
seen AS (
    SELECT s.network, s.handle, sum(s.times) AS seen_times
    FROM creator_sightings s
    JOIN candidates c ON c.network = s.network AND c.handle = s.handle
    GROUP BY s.network, s.handle
),
pool AS (
    SELECT c.network, c.handle, c.full_name, c.avatar_url, c.profile_url, c.followers,
           CASE WHEN c.followers IS NULL THEN ''
                WHEN c.read_at IS NOT NULL THEN :followers_profile
                ELSE :followers_search END AS followers_source,
           c.region_code, c.region_source, c.rubro, c.rubro_source,
           CASE WHEN rs.views_sample >= :min_sample THEN rs.median_views
                WHEN {seen_views} THEN c.views_seen::float8 / c.posts_seen END AS median_views,
           CASE WHEN rs.views_sample >= :min_sample THEN :views_reels
                WHEN {seen_views} THEN :views_sightings
                ELSE '' END AS views_source,
           CASE WHEN rs.views_sample >= :min_sample THEN rs.views_sample
                WHEN {seen_views} THEN c.posts_seen
                ELSE 0 END AS views_sample,
           CASE WHEN rs.engagement_sample >= :min_sample THEN rs.engagement
                WHEN {seen_engagement}
                     THEN (c.likes_seen + c.comments_seen)::float8 / c.views_seen END
               AS engagement,
           CASE WHEN rs.engagement_sample >= :min_sample THEN :views_reels
                WHEN {seen_engagement} THEN :views_sightings
                ELSE '' END AS engagement_source,
           CASE WHEN rs.engagement_sample >= :min_sample THEN rs.engagement_sample
                WHEN {seen_engagement} THEN c.posts_seen
                ELSE 0 END AS engagement_sample,
           coalesce(s.seen_times, 0) AS seen_times,
           c.rubro_evidence
    FROM candidates c
    LEFT JOIN reel_stats rs ON rs.network = c.network AND rs.handle = c.handle
    LEFT JOIN seen s ON s.network = c.network AND s.handle = c.handle
)
"""

#: The searches' figures count once enough posts were seen with views; their interaction
#: only when some likes or comments were seen too (Instagram hides likes: a 0 there means
#: «unknown», not «nobody answers»).
_SEEN_VIEWS = "(c.posts_seen >= :min_sample AND c.views_seen > 0)"
_SEEN_ENGAGEMENT = (
    "(c.posts_seen >= :min_sample AND c.views_seen > 0 AND c.likes_seen + c.comments_seen > 0)"
)

# Handles compare byte-wise (COLLATE "C"), as Python's `str` order in `order_key` does.
_PAGE_SQL = """
SELECT network, handle, full_name, avatar_url, profile_url, followers, followers_source,
       region_code, region_source, rubro, rubro_source, median_views, views_source,
       views_sample, engagement, engagement_source, engagement_sample, rubro_evidence,
       count(*) OVER () AS total
FROM pool
WHERE {derived_where}
ORDER BY median_views DESC NULLS LAST, engagement DESC NULLS LAST,
         followers DESC NULLS LAST, seen_times DESC,
         network COLLATE "C", handle COLLATE "C"
LIMIT :limit OFFSET :offset
"""

_COUNT_SQL = "SELECT count(*) FROM pool WHERE {derived_where}"


def _where(filters: DiscoverFilters) -> tuple[str, str, dict[str, Any]]:
    """The filters as SQL — the same rules as `matches`: the ones on `creators`' own
    columns (applied in `candidates`) and the ones on derived figures (over `pool`)."""
    base: list[str] = ["TRUE"]
    derived: list[str] = ["TRUE"]
    params: dict[str, Any] = {}
    if filters.networks:
        base.append("c.network = ANY(:f_networks)")
        params["f_networks"] = list(filters.networks)
    if filters.follower_bands:
        bands = []
        for i, key in enumerate(filters.follower_bands):
            band = _BANDS_BY_KEY[key]
            params[f"f_low{i}"] = band.low
            if band.high is None:
                bands.append(f"c.followers >= :f_low{i}")
            else:
                params[f"f_high{i}"] = band.high
                bands.append(f"(c.followers >= :f_low{i} AND c.followers < :f_high{i})")
        base.append("(" + " OR ".join(bands) + ")")
    if filters.region_codes:
        base.append("c.region_code = ANY(:f_regions)")
        params["f_regions"] = list(filters.region_codes)
    if filters.rubros:
        base.append("c.rubro = ANY(:f_rubros)")
        params["f_rubros"] = list(filters.rubros)
    if filters.business_rubro:
        # the rule itself is `rubro_evidence`, computed once per account in `candidates`
        params.update(
            f_rubro=filters.business_rubro,
            f_rubro_rx=rubro_regex(filters.business_rubro),
            f_caption_rx=caption_regex(filters.business_rubro),
            f_term_rx=term_regex(filters.business_rubro),
            f_reels_min=REELS_RUBRO_MIN,
            f_reels_share=REELS_RUBRO_SHARE,
            by_review=RUBRO_BY_REVIEW,
            by_profile=RUBRO_BY_PROFILE,
            by_reels=RUBRO_BY_REELS,
            by_search=RUBRO_BY_SEARCH,
        )
    if filters.city_slug:
        base.append(
            "EXISTS (SELECT 1 FROM creator_sightings cs WHERE cs.network = c.network "
            "AND cs.handle = c.handle AND cs.city_slug = :f_city)"
        )
        params["f_city"] = filters.city_slug
    if filters.min_median_views is not None:
        derived.append("median_views >= :f_min_views")
        params["f_min_views"] = filters.min_median_views
    if filters.min_engagement is not None:
        derived.append("engagement >= :f_min_engagement")
        params["f_min_engagement"] = filters.min_engagement
    return " AND ".join(base), " AND ".join(derived), params


#: What an account says of itself: bio, category, hashtags, and (RUBRO-001) its display
#: name and handle — «anniefoodie», «hamburguesas_mati».
_PROFILE_SQL = _FOLD_SQL.format(
    x="concat_ws(' ', c.bio, c.category, c.hashtags::text, c.full_name, c.handle)"
)
#: `rubro_evidence` in SQL (round 10): the account's kept reels of the last
#: `REELS_RUBRO_DAYS` — how many, and how many whose caption names the rubro — read only
#: for an account the review and the profile left undecided (index
#: `ix_public_reels_account`); the others never touch `public_reels`.
_REELS_JOIN = (
    "LEFT JOIN LATERAL (SELECT count(*) AS n, count(*) FILTER (WHERE "
    + _FOLD_SQL.format(x="r.caption")
    + " ~ :f_caption_rx) AS hit FROM public_reels r WHERE c.rubro = '' "
    "AND NOT c.profile_hit AND r.network = c.network "
    "AND r.handle = c.handle AND r.taken_at >= :f_reels_since) rk ON TRUE"
)
#: The accounts a search term naming the rubro came across — one pass over the sightings.
_TERM_HITS_SQL = (
    "term_hits AS MATERIALIZED (SELECT DISTINCT rs.network, rs.handle "
    "FROM creator_sightings rs WHERE " + _FOLD_SQL.format(x="rs.term") + " ~ :f_term_rx),\n"
)
_TERM_HIT_SQL = (
    "EXISTS (SELECT 1 FROM term_hits th WHERE th.network = c.network AND th.handle = c.handle)"
)
#: Each regex runs once per account: `base` (materialized) keeps the profile's and the
#: terms' answers, `candidates` (materialized) the verdict it is then filtered by.
_EVIDENCE_SQL = (
    "CASE WHEN c.rubro = :f_rubro THEN :by_review "
    "WHEN c.rubro <> '' THEN '' "
    "WHEN c.profile_hit THEN :by_profile "
    "WHEN rk.n > 0 THEN CASE WHEN rk.hit >= :f_reels_min AND rk.hit >= :f_reels_share * rk.n "
    "THEN :by_reels ELSE '' END "
    "WHEN c.term_hit THEN :by_search "
    "ELSE '' END"
)


def _pool_sql(base_where: str, filters: DiscoverFilters | None = None) -> str:
    ruled = filters is not None and bool(filters.business_rubro)
    return _POOL_SQL.format(
        base_where=base_where,
        seen_views=_SEEN_VIEWS,
        seen_engagement=_SEEN_ENGAGEMENT,
        reels_join=_REELS_JOIN if ruled else "",
        evidence=_EVIDENCE_SQL if ruled else "''",
        evidence_filter="k.rubro_evidence <> ''" if ruled else "TRUE",
        term_hits=_TERM_HITS_SQL if ruled else "",
        profile_hit=f"({_PROFILE_SQL} ~ :f_rubro_rx)" if ruled else "FALSE",
        term_hit=_TERM_HIT_SQL if ruled else "FALSE",
    )


def _brand_owned(session: Session, tenant_id: UUID, brand_id: UUID) -> bool:
    # `brands` is RLS-scoped: under `tenant_session` another tenant's brand is not there.
    return (
        session.scalar(select(Brand.id).where(Brand.id == brand_id, Brand.tenant_id == tenant_id))
        is not None
    )


def _account(row: Any) -> DiscoveredAccount:
    return DiscoveredAccount(
        network=row.network,
        handle=row.handle,
        full_name=row.full_name,
        avatar_url=row.avatar_url,
        profile_url=row.profile_url,
        followers=row.followers,
        followers_source=row.followers_source,
        region_code=row.region_code,
        region_source=row.region_source,
        rubro=row.rubro,
        rubro_source=row.rubro_source,
        median_views=None if row.median_views is None else float(row.median_views),
        views_source=row.views_source,
        views_sample=int(row.views_sample),
        engagement=None if row.engagement is None else float(row.engagement),
        engagement_source=row.engagement_source,
        engagement_sample=int(row.engagement_sample),
        rubro_evidence=row.rubro_evidence or "",
    )


def discover_page_in(
    session: Session,
    *,
    brand_id: UUID,
    filters: DiscoverFilters,
    page: int = 0,
    page_size: int = DEFAULT_PAGE_SIZE,
    now: datetime | None = None,
) -> DiscoverPage:
    """`PostgresDiscoverStore.page` inside a session the caller opened with
    `tenant_session` (the brand check is the caller's)."""
    page, page_size = _page_args(page, page_size)
    base_where, derived_where, params = _where(filters)
    pool = _pool_sql(base_where, filters)
    moment = now or datetime.now(UTC)
    if filters.business_rubro:
        params["f_reels_since"] = moment - timedelta(days=REELS_RUBRO_DAYS)
    params.update(
        brand_id=brand_id,
        mature_before=moment - timedelta(days=MATURITY_DAYS),
        min_sample=MIN_SAMPLE,
        followers_profile=FOLLOWERS_PROFILE,
        followers_search=FOLLOWERS_SEARCH,
        views_reels=VIEWS_PUBLIC_REELS,
        views_sightings=VIEWS_SIGHTINGS,
        limit=page_size,
        offset=page * page_size,
    )
    rows = session.execute(text(pool + _PAGE_SQL.format(derived_where=derived_where)), params).all()
    if rows:
        total = int(rows[0].total)
    elif page == 0:
        total = 0
    else:
        # Past the last page: the window count is gone with the rows; count once more.
        sql = pool + _COUNT_SQL.format(derived_where=derived_where)
        total = int(session.scalar(text(sql), params) or 0)
    return DiscoverPage(
        accounts=tuple(_account(r) for r in rows),
        page=page,
        page_size=page_size,
        total=total,
        few_results=total < FEW_RESULTS,
    )


class PostgresDiscoverStore:
    """All access through `tenant_session`: RLS scopes `brand_account_labels` and `brands`;
    the global pool tables are read as per-account aggregates only."""

    def page(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        filters: DiscoverFilters,
        page: int = 0,
        page_size: int = DEFAULT_PAGE_SIZE,
        now: datetime | None = None,
    ) -> DiscoverPage:
        _page_args(page, page_size)
        with tenant_session(tenant_id) as session:
            if not _brand_owned(session, tenant_id, brand_id):
                raise ValueError("brand not found for this tenant")
            return discover_page_in(
                session, brand_id=brand_id, filters=filters, page=page, page_size=page_size, now=now
            )

    def suggested_filters(self, *, tenant_id: UUID, brand_id: UUID) -> SuggestedFilters:
        with tenant_session(tenant_id) as session:
            if not _brand_owned(session, tenant_id, brand_id):
                raise ValueError("brand not found for this tenant")
            rows = session.execute(
                text(
                    "SELECT c.region_code, c.rubro FROM brand_account_labels l "
                    "JOIN creators c ON c.network = l.network AND c.handle = l.handle "
                    "WHERE l.brand_id = :brand_id AND l.label = ANY(:labels)"
                ),
                {"brand_id": brand_id, "labels": list(FOLLOW_LABELS)},
            ).all()
        return _suggest((r[0], r[1]) for r in rows)


def band_of(followers: int | None) -> str:
    """The band key a followers count falls in ("" when unknown) — for the screen's chip."""
    if followers is None:
        return ""
    for band in FOLLOWER_BANDS:
        if band.low <= followers and (band.high is None or followers < band.high):
            return band.key
    return ""


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "DISCOVER_VERSION",
    "EMPTY_TEXT",
    "FEW_RESULTS",
    "FOLLOWER_BANDS",
    "FOLLOW_AS_COMPETITOR",
    "FOLLOW_AS_INSPIRATION",
    "FOLLOW_BUTTONS",
    "FOLLOW_LABELS",
    "MAX_PAGE_SIZE",
    "TITLE",
    "DiscoverFilters",
    "DiscoverPage",
    "DiscoverStore",
    "DiscoveredAccount",
    "FollowResult",
    "FollowerBand",
    "MemoryDiscoverStore",
    "PostgresDiscoverStore",
    "SuggestedFilters",
    "band_of",
    "city_slug_of",
    "REELS_RUBRO_DAYS",
    "REELS_RUBRO_MIN",
    "REELS_RUBRO_SHARE",
    "RUBRO_BY_PROFILE",
    "RUBRO_BY_REELS",
    "RUBRO_BY_REVIEW",
    "RUBRO_BY_SEARCH",
    "CAPTION_AMBIGUOUS",
    "caption_keywords",
    "caption_regex",
    "FILTER_DROP",
    "FILTER_EXTRA",
    "TERM_AMBIGUOUS",
    "filter_keywords",
    "term_keywords",
    "term_regex",
    "in_business_rubro",
    "reels_name_rubro",
    "rubro_evidence",
    "rubro_regex",
    "discover_page_in",
    "follow_account",
    "matches",
    "order_key",
]
