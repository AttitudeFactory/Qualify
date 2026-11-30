"""The videos of one suggested account in «Descubrir cuentas nuevas» (RF-07a/b, m-25119467;
Deivid approved paying for them on 2026-11-27).

When the owner touches an account of the list, its videos show in the same panel. Those
Qualify already keeps (`public_reels`, global — any business's run may have stored them)
are read for free. When none is kept, and the account was never read, its latest reels are
brought ONCE, paying, through the same client, parser and table as the reels runs
(`scrapecreators.fetch_reel_pages`, `reel_runs._public_reel`, `ReelRunStore`).

## What this module guarantees

- **Only on the owner's click** (`requested_by`); no worker or schedule calls it, and it
  never labels the account nor reviews a reel (no Claude): following it is still the
  owner's press, and its reels enter the normal review only once it is followed.
- **Paid once per account, for every business.** Nothing is paid when the account has
  reels stored, or when it was ever read (`reel_accounts.page1_at`: an account with no
  public video is read once too). Two taps, two tabs or two businesses at once pay once:
  a lock per account inside the process (`_account_lock`), then the account's refresh
  lock in Postgres (`try_lock_account`, the reels runs' own), and the stored state read
  again under both before any call.
- **Inside the business's cap.** One page (`MAX_PAGES`), 1 credit — the cost of
  `/v3/tiktok/profile/videos` and `/v1/instagram/user/reels` per the vendor's CLI catalog
  (v1.0.87, 2026-11-27). Booked by the metered gate BEFORE the request leaves, charged to
  the business and brand under `reels_list` (the reels-list feature of the runs; no new
  feature, so no migration), inside its 150/600 (ADR 42 R5): a cap reached reads
  `daily_cap` / `monthly_cap` and nothing is called.
- **Provenance.** The raw page is kept in the shared `vendor_payloads` and every stored
  reel cites it (`source_payload_id`, `source_payload_fetched_at`, `parser_version`); the
  read is booked on `reel_accounts` (status, credits) and logged with who clicked and
  `ACCOUNT_REELS_VERSION`.
- **Reused by the reels runs** (Deivid, 2026-11-27). The read is booked on `reel_accounts`
  as a walk of the days its page covers (`covered_days`: back to its oldest reel, or
  `SHOWN_DAYS` when the page is the whole account), so a weekly run or «Ver sus reels
  ahora» of an account followed meanwhile reuses it under the runs' own freshness rule
  (`reel_runs._refresh_need`: a walk under `FULL_WALK_TTL`, 72 h, that covers the run's
  days) instead of paying page 1 again; past that rule they read it as they always do.
- **Tenant isolation.** The tables written are global (`public_reels`, `reel_accounts`,
  `vendor_payloads`); the per-tenant one, `vendor_usage_events`, is written by the gate
  through `tenant_session` with the RLS policy. Nothing stored names the business.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx

from qualify_api.creators.repository import CachedPayload
from qualify_api.referentes.reel_runs import _public_reel
from qualify_api.referentes.reel_store import (
    ACCOUNT_ERROR,
    ACCOUNT_MISSING,
    ACCOUNT_OK,
    PublicReel,
    ReelRunStore,
)
from qualify_api.referentes.repository import normalize_handle
from qualify_api.vendors import scrapecreators, usage

logger = logging.getLogger(__name__)

#: Version of this read (what is fetched and kept). Bump when it changes.
ACCOUNT_REELS_VERSION = "discover-account-reels-2"
NETWORKS = ("instagram", "tiktok")
#: One page: 1 credit (the CLI catalog's price for both reels-list endpoints).
MAX_PAGES = 1
#: Every reel of the page is kept (a page holds ~10-35): none is trimmed, so the page's
#: coverage (`covered_days`) is true for the reels runs that reuse it.
MAX_REELS = 100
FEATURE = scrapecreators.FEATURE_REELS_LIST
#: How far back the stored reels are shown.
SHOWN_DAYS = 365
#: How long the account's refresh lock is held while its page is read.
LOCK_SECONDS = 90

Status = Literal[
    "stored",  # reels were already kept: 0 credits
    "fetched",  # read now (paid) and kept
    "empty",  # the account has no public video (read now, or read before): nothing to show
    "busy",  # another tab or business is reading it right now: nothing paid
    "daily_cap",  # the business's daily cap: nothing called
    "monthly_cap",  # the business's monthly cap: nothing called
    "unavailable",  # the gate did not call (switch, credit floor, 402, unreadable usage)
    "error",  # the network or the vendor failed
]


@dataclass(frozen=True)
class AccountReels:
    status: Status
    reels: tuple[PublicReel, ...] = ()
    #: Credits booked by this call — for the log and the tests; the screen never shows it.
    credits: int = 0
    #: Provenance: the `vendor_payloads` rows the reels came from.
    payload_ids: tuple[UUID, ...] = ()
    version: str = ACCOUNT_REELS_VERSION


class PayloadPool(Protocol):
    def put_payload(
        self,
        path: str,
        params: Mapping[str, Any],
        payload: Mapping[str, Any],
        *,
        status: int = 200,
        credits_charged: int = 0,
        now: datetime | float | None = None,
    ) -> CachedPayload: ...


_locks_guard = threading.Lock()
_locks: dict[tuple[str, str], threading.Lock] = {}


def _account_lock(network: str, handle: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault((network, handle), threading.Lock())


def stored(
    store: ReelRunStore, tenant_id: UUID, network: str, handle: str, *, now: datetime
) -> list[PublicReel]:
    """What Qualify already keeps of the account (free)."""
    return store.reels_of(tenant_id, [(network, handle)], since=now - timedelta(days=SHOWN_DAYS))


def _credits(payload: Mapping[str, Any]) -> int:
    value = payload.get("credits_charged")
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 1


def covered_days(pages: Sequence[scrapecreators.ReelPage], now: datetime) -> int:
    """The days the read page covers, as a reels run's walk counts them: the whole account
    (`SHOWN_DAYS`) when there is no next page, else back to the page's LAST item — the
    runs' own cut (`scrapecreators.fetch_reels`): a pinned post can lead a page whatever its
    date, so the oldest stamp would claim too much. No stamp and a next page: none."""
    if not pages:
        return 0
    last = pages[-1]
    if not last.next_cursor:
        return SHOWN_DAYS
    if not last.stamps:
        return 0
    return max(0, int((now.timestamp() - last.stamps[-1]) // 86_400))


def _settled(
    store: ReelRunStore, tenant_id: UUID, network: str, handle: str, now: datetime
) -> AccountReels | None:
    """The answer that needs no call: its reels kept, or an account read before."""
    kept = stored(store, tenant_id, network, handle, now=now)
    if kept:
        return AccountReels("stored", tuple(kept))
    state = store.account(tenant_id, network, handle)
    if state is not None and state.page1_at is not None:
        return AccountReels("empty")
    return None


def bring_account_reels(
    *,
    tenant_id: UUID,
    brand_id: UUID,
    requested_by: UUID,
    network: str,
    handle: str,
    store: ReelRunStore,
    pool: PayloadPool,
    client: httpx.Client | None = None,
    clock: Callable[[], datetime] | None = None,
) -> AccountReels:
    """The account's reels: the stored ones (free), else — once — its latest page, paid
    inside the business's cap and kept. Raises `ValueError` for a missing owner or an
    unknown network or handle."""
    if requested_by is None:
        raise ValueError("bringing an account's reels needs the owner who clicked")
    net = (network or "").strip().lower()
    if net not in NETWORKS:
        raise ValueError(f"network must be one of {NETWORKS}, got {network!r}")
    hand = normalize_handle(handle)
    if not hand:
        raise ValueError("handle must not be empty")
    now_of = clock or (lambda: datetime.now(UTC))

    settled = _settled(store, tenant_id, net, hand, now_of())
    if settled is not None:
        return settled
    with _account_lock(net, hand):
        # another tap of this process may have read it while this one waited
        settled = _settled(store, tenant_id, net, hand, now_of())
        if settled is not None:
            return settled
        now = now_of()
        until = now + timedelta(seconds=LOCK_SECONDS)
        if not store.try_lock_account(tenant_id, net, hand, now=now, until=until):
            return AccountReels("busy")  # another process (tab, business) is reading it
        # and under the Postgres lock, once more: a read may have finished just before
        try:
            settled = _settled(store, tenant_id, net, hand, now)
        except BaseException:
            store.release_account(tenant_id, net, hand, lock_until=until)
            raise
        if settled is not None:
            store.release_account(tenant_id, net, hand, lock_until=until)
            return settled
        outcome = _read(
            tenant_id=tenant_id,
            brand_id=brand_id,
            network=net,
            handle=hand,
            store=store,
            pool=pool,
            client=client,
            now=now,
            until=until,
        )
    logger.info(
        "discover account reels: tenant=%s brand=%s requested_by=%s account=%s:%s "
        "status=%s credits=%s reels=%s version=%s",
        tenant_id,
        brand_id,
        requested_by,
        net,
        hand,
        outcome.status,
        outcome.credits,
        len(outcome.reels),
        ACCOUNT_REELS_VERSION,
    )
    return outcome


def _read(
    *,
    tenant_id: UUID,
    brand_id: UUID,
    network: str,
    handle: str,
    store: ReelRunStore,
    pool: PayloadPool,
    client: httpx.Client | None,
    now: datetime,
    until: datetime,
) -> AccountReels:
    """One paid page, holding the account's lock (always released or finished)."""
    owns_client = client is None
    http = client or httpx.Client(timeout=scrapecreators._TIMEOUT_SECONDS)  # noqa: SLF001
    usage.bind(http, usage.UsageCharge(tenant_id, brand_id))
    finished = False
    try:
        try:
            pages = scrapecreators.fetch_reel_pages(
                network,
                handle,
                max_reels=MAX_REELS,
                max_pages=MAX_PAGES,
                feature=FEATURE,
                client=http,
            )
        except scrapecreators.ScrapeCreatorsBlocked as exc:
            # nothing left the process: the account's state stays as it was
            if exc.reason == usage.REASON_DAILY_CAP:
                return AccountReels("daily_cap")
            if exc.reason == usage.REASON_MONTHLY_CAP:
                return AccountReels("monthly_cap")
            logger.warning("account reels of %s:%s refused: %s", network, handle, exc.reason)
            return AccountReels("unavailable")
        except scrapecreators.ScrapeCreatorsError as exc:
            # the gate booked it before the request left
            missing = exc.status_code == 404
            store.finish_account(
                tenant_id,
                network,
                handle,
                now=now,
                status=ACCOUNT_MISSING if missing else ACCOUNT_ERROR,
                http_status=exc.status_code,
                # a missing account is an answer (never paid again); a failure is not
                page1=missing,
                credits=1,
                lock_until=until,
            )
            finished = True
            if missing:
                return AccountReels("empty", credits=1)
            logger.warning("account reels of %s:%s failed: %s", network, handle, exc)
            return AccountReels("error", credits=1)
        credits = 0
        rows: list[PublicReel] = []
        ids: list[UUID] = []
        for page in pages:
            charged = _credits(page.payload)
            credits += charged
            try:
                kept = pool.put_payload(
                    page.path,
                    page.params,
                    page.payload,
                    status=200,
                    credits_charged=charged,
                    now=now,
                )
            except Exception:  # noqa: BLE001 - the page is paid for: use it, cite nothing
                logger.exception("account reels of %s:%s: page not kept", network, handle)
                kept = None
            for reel in page.reels:
                row = _public_reel(reel, now)
                if kept is not None:
                    row = replace(
                        row,
                        source_payload_id=kept.id,
                        source_payload_fetched_at=kept.fetched_at,
                    )
                rows.append(row)
            if kept is not None:
                ids.append(kept.id)
        try:
            if rows:
                store.upsert_reels(tenant_id, rows)
            store.finish_account(
                tenant_id,
                network,
                handle,
                now=now,
                status=ACCOUNT_OK,
                page1=True,
                full_walk_days=covered_days(pages, now) or None,
                newest_taken_at=max((r.taken_at for r in rows), default=None),
                credits=credits,
                lock_until=until,
            )
        except Exception:
            # the page is paid for: mark the account read anyway (best effort), so a
            # retry never pays it again — even if its reels could not be kept
            logger.exception("account reels of %s:%s: not kept", network, handle)
            try:
                store.finish_account(
                    tenant_id,
                    network,
                    handle,
                    now=now,
                    status=ACCOUNT_ERROR,
                    page1=True,
                    credits=credits,
                    lock_until=until,
                )
                finished = True
            except Exception:  # noqa: BLE001 - the store is down: the lock is released below
                logger.exception("account reels of %s:%s: read not recorded", network, handle)
            return AccountReels("error", credits=credits, payload_ids=tuple(ids))
        finished = True
        return AccountReels(
            "fetched" if rows else "empty", tuple(rows), credits=credits, payload_ids=tuple(ids)
        )
    finally:
        if not finished:
            store.release_account(tenant_id, network, handle, lock_until=until)
        if owns_client:
            http.close()


def cap_renewal(tenant_id: UUID, *, zone_of: Callable[[UUID], ZoneInfo] = usage.tenant_zone) -> str:
    """«1 de diciembre»: when a business's monthly cap renews (for the monthly sentence)."""
    return usage.renewal_label(zone_of(tenant_id))


__all__ = [
    "ACCOUNT_REELS_VERSION",
    "FEATURE",
    "MAX_PAGES",
    "MAX_REELS",
    "AccountReels",
    "PayloadPool",
    "bring_account_reels",
    "covered_days",
    "cap_renewal",
    "stored",
]
