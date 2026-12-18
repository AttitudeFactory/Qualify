"""The backend doors of «Descubrir cuentas nuevas» (RF-07a m-25119467, RF-07b m-25119482).

Every read and write goes through `qualify_api.creators.discover_accounts` /
`discover_paid`, which open `tenant_session` (RLS on `brand_account_labels`, `brands`,
`vendor_usage_events`; the shared pool tables are global and name no business):

- `page` — the free list (Postgres only, never the vendor, never a usage row);
- `follow` — «Seguir como inspiración / competidor» on a card: the owner's click, the
  only write (`follow_account`, idempotent);
- `kept_reels` — the reels Qualify already keeps of the accounts on screen (free);
- `bring_reels` — for an account with none, its latest page, paid ONCE per account
  inside the business's cap (`creators.account_reels`), kept for every business;
- `search_context` / `budget_cap_text` — the business's country, city and rubro («Tu
  país», «Locales», what the paid search names) and whether its budget is spent (reads);
- `search_more` — «Buscar más cuentas en TikTok»: with `bring_reels`, the only doors that
  may pay, through the metered gate, inside the business's 150/600 (the search also
  inside its own 50/200).

The factories (`discover_store`, `labels_repository`, `paid_pool`, `http_client`,
`load_connect`, `load_country`, `reel_store`, `payload_pool`) are module attributes so the
offline tests swap them for the in-memory twins and an `httpx.MockTransport` — no real
vendor call is ever made by a test.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from qualify_api.creators import account_reels
from qualify_api.creators import discover_paid as paid
from qualify_api.creators.discover_accounts import (
    DEFAULT_PAGE_SIZE,
    DiscoverFilters,
    DiscoverPage,
    DiscoverStore,
    FollowResult,
    PostgresDiscoverStore,
    follow_account,
)
from qualify_api.creators.repository import PostgresCreatorPoolRepository
from qualify_api.referentes import competitors, reel_runs
from qualify_api.referentes.reel_store import ACCOUNT_OK, PublicReel
from qualify_api.tenancy.locale import read_business_locale
from qualify_api.vendors import usage

from . import referentes_provider
from .discover_accounts_vm import AccountsChoice, SearchContext, search_plan

logger = logging.getLogger(__name__)

PAGE_SIZE = DEFAULT_PAGE_SIZE
#: How far back an account's stored videos are shown.
VIDEOS_DAYS = 365


def discover_store() -> DiscoverStore:
    return PostgresDiscoverStore()


def labels_repository() -> Any:
    """The brand's labels (`ReferentesRepository`): the one the Referentes wizard writes."""
    return referentes_provider.REPOSITORY


def paid_pool(tenant_id: UUID) -> paid.PaidSearchPool:
    return paid.PostgresPaidSearchPool(tenant_id)


def http_client() -> httpx.Client | None:
    """None: `search_more_accounts` opens (and closes) its own client."""
    return None


def load_connect(tenant_id: UUID, brand_id: UUID) -> Mapping[str, Any]:
    """The brand's Brand Kit `connect` document through the store's `tenant_session`."""
    from qualify_api.creative.brand_kit_store import BrandKitStore  # heavy: lazy

    connect = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id).connect
    return connect if isinstance(connect, Mapping) else {}


def page(
    tenant_id: UUID, brand_id: UUID, filters: DiscoverFilters, *, page_no: int = 0
) -> DiscoverPage:
    """The free list, filtered — Postgres only. Never the pool unfiltered: without the
    business's rubro there is no list (Deivid, 2026-11-27: a business with no rubro never
    sees, nor pays to bring, accounts of every rubro)."""
    if not filters.business_rubro:
        return DiscoverPage(
            accounts=(), page=page_no, page_size=PAGE_SIZE, total=0, few_results=True
        )
    return discover_store().page(
        tenant_id=tenant_id, brand_id=brand_id, filters=filters, page=page_no, page_size=PAGE_SIZE
    )


def follow(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    network: str,
    handle: str,
    label: str,
) -> FollowResult:
    """«Seguir como…»: the owner's click (`user_id`), written to this brand's labels."""
    return follow_account(
        labels_repository(),
        tenant_id=tenant_id,
        brand_id=brand_id,
        labeled_by=user_id,
        network=network,
        handle=handle,
        label=label,  # type: ignore[arg-type] — checked by follow_account
    )


def load_country(tenant_id: UUID) -> str:
    """The business's country (`tenants.country`, ISO-2) through `tenant_session`."""
    locale = read_business_locale(tenant_id)
    return locale.country if locale is not None else ""


def search_context(tenant_id: UUID, brand_id: UUID) -> SearchContext:
    """What «Tu país», «Locales» and the paid search name: the business's country
    (`tenants.country`), and its rubro and city from the identity (`connect.sector`,
    `connect.city`). Whatever cannot be read is left empty: «Tu país» / «Locales» are not
    offered and the search asks for the rubro."""
    try:
        country = load_country(tenant_id)
    except Exception as exc:  # noqa: BLE001 — only «Tu país» is lost
        logger.warning("business country unreadable: %s", type(exc).__name__)
        country = ""
    try:
        data = load_connect(tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001 — only «Locales» and the search are lost
        logger.warning("brand kit unreadable for the accounts search: %s", type(exc).__name__)
        data = {}
    sector = str(data.get("sector") or "").strip().lower()
    return SearchContext(
        rubro=sector if sector in paid.RUBRO_QUERIES else "",
        city=" ".join(str(data.get("city") or "").split()),
        country_code=(country or str(data.get("country_code") or "")).strip().upper()[:2],
    )


def reel_store() -> Any:
    """The stored reels (`public_reels`, global; read through `tenant_session`)."""
    return reel_runs.default_store()


def payload_pool(tenant_id: UUID) -> account_reels.PayloadPool:
    """The shared `vendor_payloads` (through `tenant_session`; the table is global)."""
    return PostgresCreatorPoolRepository(tenant_id)


@dataclass(frozen=True)
class FollowedRead:
    """The review of an account just followed: `competitors.ReadNow.state`, its sentence,
    and — once it ended — how many of its reels became ideas."""

    state: str
    message: str
    ideas: int = 0
    #: Why an `ok` read left no idea: `NONE_FIT` (its reels were checked), `NO_REELS`
    #: (nothing recent to check) or `READ_FAILED` (the account could not be read).
    empty_reason: str = ""


NONE_FIT = "none_fit"
NO_REELS = "no_reels"
READ_FAILED = "read_failed"


def read_followed(tenant_id: UUID, brand_id: UUID, network: str, handle: str) -> FollowedRead:
    """Queue the review of the account just followed (`competitors.read_now`, the RF-05
    read of one account, now for inspiring accounts too): once a day, inside the
    business's cap; the reels-worker pays. Never pays here."""
    answer = competitors.read_now(
        tenant_id, brand_id, network, handle, repository=labels_repository()
    )
    return FollowedRead(answer.state, answer.message)


def followed_read_state(
    tenant_id: UUID, brand_id: UUID, network: str, handle: str
) -> FollowedRead | None:
    """Where today's review of that account stands (free reads); None when there is none.
    When it ended `ok`, how many of its reels fit the products (its ideas)."""
    answer = competitors.read_states(tenant_id, brand_id).get((network, handle))
    if answer is None:
        return None
    ideas, reason = 0, ""
    if answer.state == competitors.STATE_DONE and answer.run is not None:
        store = reel_store()
        ideas = len(store.ideas(tenant_id, brand_id, answer.run.id))
        if not ideas:
            reason = _why_no_idea(store, tenant_id, answer.run, network, handle)
    return FollowedRead(answer.state, answer.message, ideas, reason)


def _why_no_idea(store: Any, tenant_id: UUID, run: Any, network: str, handle: str) -> str:
    """Why a finished read of the account left no idea: it could not be read, it had no
    recent reel to check, or its reels were checked and none fits the products."""
    state = store.account(tenant_id, network, handle)
    if state is not None and state.status != ACCOUNT_OK:
        return READ_FAILED
    since = (run.finished_at or datetime.now(UTC)) - timedelta(days=run.days)
    if not store.reels_of(tenant_id, [(network, handle)], since=since):
        return NO_REELS
    return NONE_FIT


def with_stored_videos(tenant_id: UUID, cards: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    """m-25205412: the cards whose reel has a copy of its video in R2 play it (one read,
    `reels_discovery.stored_videos`, which never raises); the rest keep their player."""
    from . import reels_discovery, reels_ideas_vm  # noqa: PLC0415 — the screen's own modules

    return reels_ideas_vm.with_stored_videos(cards, reels_discovery.stored_videos(tenant_id, cards))


def kept_reels(
    tenant_id: UUID, accounts: Sequence[tuple[str, str]], *, now: datetime | None = None
) -> dict[tuple[str, str], list[PublicReel]]:
    """The reels Qualify already keeps of these accounts (`public_reels`, global — any
    business's read stored them), by account — one Postgres read, free."""
    moment = now or datetime.now(UTC)
    if not accounts:
        return {}
    stored = reel_store().reels_of(
        tenant_id, list(accounts), since=moment - timedelta(days=account_reels.SHOWN_DAYS)
    )
    out: dict[tuple[str, str], list[PublicReel]] = {}
    for reel in stored:
        out.setdefault((reel.network, reel.handle), []).append(reel)
    return out


def bring_reels(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    network: str,
    handle: str,
    *,
    now: datetime | None = None,
) -> tuple[account_reels.AccountReels, str]:
    """An account with no reel kept: its latest page — once per account, for every
    business — inside the business's cap, kept (`creators.account_reels`). Returns the
    outcome and, for a monthly cap, when it renews (for its sentence)."""
    moment = now or datetime.now(UTC)
    outcome = account_reels.bring_account_reels(
        tenant_id=tenant_id,
        brand_id=brand_id,
        requested_by=user_id,
        network=network,
        handle=handle,
        store=reel_store(),
        pool=payload_pool(tenant_id),
        client=http_client(),
        clock=lambda: moment,
    )
    renewal = ""
    if outcome.status == "monthly_cap":
        try:
            renewal = account_reels.cap_renewal(tenant_id)
        except Exception as exc:  # noqa: BLE001 — the sentence keeps a generic date
            logger.warning("renewal day unreadable: %s", type(exc).__name__)
    return outcome, renewal


def budget_cap_text(tenant_id: UUID, *, now: datetime | None = None) -> str:
    """The cap's sentence when the search's own budget is spent, else "". An unreadable
    budget is "" too: the button shows, and the search itself refuses to pay what it
    cannot count (`discover_paid`)."""
    try:
        reached = paid.budget(tenant_id, now=now).reached
    except Exception as exc:  # noqa: BLE001 — the search re-checks before any call
        logger.warning("accounts search budget unreadable: %s", type(exc).__name__)
        return ""
    if reached is None:
        return ""
    zone = None if reached == "daily_cap" else usage.tenant_zone(tenant_id)
    return paid.cap_text(reached, zone=zone, now=now)


def search_more(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    choice: AccountsChoice,
    context: SearchContext,
) -> paid.PaidSearchOutcome:
    """«Buscar más cuentas en TikTok» — the owner's click. Raises `ValueError` when there is
    no rubro to search for (the drawer never offers the button then)."""
    plan = search_plan(choice, context)
    network = "instagram" if choice.network == "instagram" else paid.NETWORK
    if not plan.rubro:
        raise ValueError("no rubro to search for")
    return paid.search_more_accounts(
        tenant_id=tenant_id,
        brand_id=brand_id,
        requested_by=user_id,
        network=network,
        rubro=plan.rubro,
        filters=choice.to_filters(context),
        store=discover_store(),
        pool=paid_pool(tenant_id),
        city=plan.city,
        region_code=plan.region_code,
        client=http_client(),
    )


__all__ = [
    "PAGE_SIZE",
    "FollowedRead",
    "bring_reels",
    "followed_read_state",
    "read_followed",
    "kept_reels",
    "payload_pool",
    "load_country",
    "reel_store",
    "budget_cap_text",
    "discover_store",
    "follow",
    "http_client",
    "labels_repository",
    "load_connect",
    "page",
    "paid_pool",
    "search_context",
    "search_more",
]
