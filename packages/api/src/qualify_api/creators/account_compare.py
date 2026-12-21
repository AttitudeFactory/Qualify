"""«Comparar cuentas» — RF-10 of the reels-filter epic (m-25119468, under m-24872324;
design in `docs/epica-filtrado-reels.md`).

Two or three of the accounts a business follows (`brand_account_labels`, the side on
screen: all `referente` or all `competencia`), side by side, **with what Qualify already
keeps** — never a paid read:

- each account's reels come from `public_reels` (global public data any business's read
  stored): its own latest `metrics.COMPARE_REELS` (12) measurable ones — cm-1's rule,
  judged at the time each reel's counters were read (`reel_badges.is_measurable`: views
  > 0, counts not hidden, at least `metrics.MATURITY_DAYS` old). Each account is measured
  on ITS OWN reels (Deivid, 2026-11-30): one that keeps fewer is not squeezed to the
  others' count, and the screen says «con N reels»;
- its followers come from `creators.followers` (the global pool, `SnapshotFacts`).

The figures are cm-1's, from the pure `metrics.compare()` — called once per account, so
its N is the account's own — plus four that are this view's own:

- «Reels que encajan con tus productos»: of its compared reels the business's product
  check judged (`brand_reel_verdicts`, the newest verdict per reel, read with
  `tenant_session` — RLS), how many fit (`fits` and `affinity` in `reels_ai.FITS`);
- «Qué tan seguido publica»: the reels it published inside the days its stored page
  covers (`reel_accounts.covered_days`, up to its last full read) per week — only there
  do we know every reel it posted;
- «Duración que mejor le funciona»: the four bands of the «Duración» filter
  (`reviewed_reels.DURATION_BUCKETS`), the one with the highest median views among those
  with `metrics.MIN_SAMPLE` reels;
- «Top 10 % de tu rubro»: how many of its compared reels earn RF-09's badge
  (`reel_badges.top_rubro_badge`, the rubro pool's p90).

The best `ok` value of the five rows where more is better is marked (ties: all; fewer than
two comparable values: none). No summed score, no ranking; «unknown» is never zero.

Free and read-only: Postgres only, never ScrapeCreators nor the model, no write, no
`vendor_usage_events` row. Every statement runs inside `tenant_session`.
"""

from __future__ import annotations

import statistics
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creators import metrics
from qualify_api.referentes import reel_badges, reels_ai
from qualify_api.referentes.reel_store import AccountState, PublicReel
from qualify_api.referentes.reviewed_reels import (
    ACCOUNT_KINDS,
    DURATION_BUCKETS,
    NETWORKS,
    duration_bucket,
)

Key = tuple[str, str]

MIN_ACCOUNTS = 2
#: Deivid, 2026-11-30: three at most (the creators' comparison allows four).
MAX_ACCOUNTS = 3
#: Each account's own latest measurable reels.
COMPARE_REELS = metrics.COMPARE_REELS
#: How far back the stored reels are looked at (the screen's own window, RF-07a).
WINDOW_DAYS = 365

ROW_VIEWS = "median_views"
ROW_FITS = "fits"
ROW_RISING = "standout_share"
ROW_REACH = "views_per_follower"
ROW_ENGAGEMENT = "engagement_rate"
ROW_PACE = "reels_per_week"
ROW_DURATION = "best_duration"
ROW_FOLLOWERS = "followers"
ROW_TOP_RUBRO = "top_rubro"
#: The rows, in the screen's order (the best reel sits between followers and top 10 %).
ROWS = (
    ROW_VIEWS,
    ROW_FITS,
    ROW_RISING,
    ROW_REACH,
    ROW_ENGAGEMENT,
    ROW_PACE,
    ROW_DURATION,
    ROW_FOLLOWERS,
    ROW_TOP_RUBRO,
)
#: The rows whose best value is marked «Mejor» (more is better).
BEST_ROWS = (ROW_VIEWS, ROW_FITS, ROW_RISING, ROW_REACH, ROW_ENGAGEMENT)

#: Why a comparison was refused (`CompareRefused.reason`).
REFUSED_COUNT = "count"
REFUSED_UNKNOWN = "unknown_account"
REFUSED_MIXED = "mixed_sides"


class CompareRefused(ValueError):
    """The accounts asked for cannot be compared: not 2-3 of them, one the business does
    not follow (or follows as «No va contigo»), or inspirations mixed with competitors."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ComparedAccount:
    network: str
    handle: str
    kind: str
    #: The measurable reels its figures stand on (≤ `COMPARE_REELS`).
    reels_used: int
    #: When the newest counters of those reels were read (None: no reel).
    read_at: datetime | None
    #: row key → its value (every key of `ROWS` except `ROW_DURATION`, which is a band).
    values: Mapping[str, metrics.MetricValue] = field(default_factory=dict)
    #: The band of `reviewed_reels.DURATION_BUCKETS` with the best median views, "" none.
    best_duration: str = ""
    #: Its most viewed compared reel (the screen plays it in place), None without reels.
    best_reel: PublicReel | None = None

    @property
    def few_reels(self) -> bool:
        """Under `metrics.MIN_SAMPLE` measurable reels: its figures are «Sin dato»."""
        return self.reels_used < metrics.MIN_SAMPLE


@dataclass(frozen=True)
class AccountComparison:
    accounts: tuple[ComparedAccount, ...]
    #: row key → the indexes of `accounts` marked «Mejor» (() when none).
    best: Mapping[str, tuple[int, ...]]
    #: «Top 10 % de tu rubro» has a value for some account (hidden otherwise).
    shows_top_rubro: bool
    metrics_version: str = metrics.CREATOR_METRICS_VERSION
    badges_version: str = reel_badges.REEL_BADGES_VERSION


class CompareStore(Protocol):
    def labels(self, tenant_id: UUID, brand_id: UUID) -> dict[Key, str]:
        """The brand's account labels (`brand_account_labels`, RLS)."""
        ...

    def reels(
        self, tenant_id: UUID, accounts: Sequence[Key], *, since: datetime
    ) -> list[PublicReel]:
        """Every stored reel of `accounts` taken since `since` (`public_reels`)."""
        ...

    def followers(self, tenant_id: UUID, accounts: Sequence[Key]) -> dict[Key, int | None]:
        """`creators.followers` per account (absent: the pool does not know it)."""
        ...

    def account_states(self, tenant_id: UUID, accounts: Sequence[Key]) -> dict[Key, AccountState]:
        """`reel_accounts` per account (how many days its stored page covers)."""
        ...

    def verdicts(self, tenant_id: UUID, brand_id: UUID, reels: Sequence[Key]) -> dict[Key, bool]:
        """`(network, reel_id)` → whether its NEWEST verdict for the brand fits (`fits` and
        `affinity` in `reels_ai.FITS`); a reel never judged is absent."""
        ...

    def rubros(self, tenant_id: UUID, accounts: Sequence[Key]) -> dict[Key, str]:
        """`creators.rubro` per account."""
        ...

    def rubro_pools(
        self, tenant_id: UUID, rubros: Sequence[str], *, since: datetime, until: datetime
    ) -> dict[str, reel_badges.RubroPool]:
        """RF-09's p90 views per rubro (`reel_badges.ReelBadgeStore.rubro_pools`)."""
        ...


# --------------------------------------------------------------------------------------
# pure pieces
# --------------------------------------------------------------------------------------


def checked_accounts(asked: Sequence[Key], labels: Mapping[Key, str]) -> tuple[list[Key], str]:
    """The accounts to compare (asked order, duplicates dropped) and their side; raises
    `CompareRefused` unless they are 2-3 accounts the brand follows on ONE side."""
    keys = list(dict.fromkeys((n, h) for n, h in asked))
    if not MIN_ACCOUNTS <= len(keys) <= MAX_ACCOUNTS:
        raise CompareRefused(REFUSED_COUNT)
    kinds = set()
    for key in keys:
        kind = labels.get(key)
        if key[0] not in NETWORKS or kind not in ACCOUNT_KINDS:
            raise CompareRefused(REFUSED_UNKNOWN)
        kinds.add(kind)
    if len(kinds) != 1:
        raise CompareRefused(REFUSED_MIXED)
    return keys, kinds.pop()


def compared_reels(reels: Sequence[PublicReel]) -> list[PublicReel]:
    """One account's own latest `COMPARE_REELS` measurable reels, newest first — each
    judged at the time its own counters were read (cm-1)."""
    sample = [r for r in reels if reel_badges.is_measurable(r)]
    sample.sort(key=lambda r: (r.taken_at, r.reel_id), reverse=True)
    return sample[:COMPARE_REELS]


def _read(reel: PublicReel) -> metrics.ReelRead:
    return metrics.ReelRead(
        reel_id=reel.reel_id,
        url="",
        taken_at=reel.taken_at,
        duration_s=reel.duration_s,
        views=reel.views,
        likes=reel.likes,
        comments=reel.comments,
        counts_hidden=reel.counts_hidden,
        is_paid_partnership=reel.is_paid_partnership,
        coauthors=reel.coauthors,
        sound_id=reel.sound_id,
        sound_title=reel.sound,
        sound_is_original=reel.sound_is_original,
    )


def cm1_values(
    key: Key, used: Sequence[PublicReel], followers: int | None, *, now: datetime
) -> dict[str, metrics.MetricValue]:
    """cm-1's figures of one account over its own compared reels: `metrics.compare()`
    with that account alone, so its N is its own (≤ `COMPARE_REELS`). The reels are
    already measurable at their own read; the snapshot's read time is the newest of them,
    so none is judged younger than it was."""
    read_at = max((r.metrics_at for r in used), default=now)
    ident = uuid5(NAMESPACE_URL, f"qualify-compare:{key[0]}:{key[1]}")
    entry = metrics.CompareEntry(
        tracked_id=ident,
        snapshot=metrics.SnapshotFacts(
            snapshot_id=ident,
            network=key[0],
            handle=key[1],
            read_at=read_at,
            status="ok",
            followers=followers,
        ),
        reels=[_read(r) for r in used],
    )
    rows = metrics.compare([entry], now=now).rows
    return {row.key: row.values[0] for row in rows}


def fits_value(used: Sequence[PublicReel], verdicts: Mapping[Key, bool]) -> metrics.MetricValue:
    """How many of the compared reels the product check judged fit — over the ones it
    judged (`value` the share, `sample` the judged count); `insufficient` under
    `metrics.MIN_SAMPLE` judged reels (a reel never judged is not a «no»)."""
    judged = [verdicts[(r.network, r.reel_id)] for r in used if (r.network, r.reel_id) in verdicts]
    if len(judged) < metrics.MIN_SAMPLE:
        return metrics.MetricValue(ROW_FITS, None, "insufficient", len(judged))
    return metrics.MetricValue(ROW_FITS, sum(judged) / len(judged), "ok", len(judged))


def pace_value(
    state: AccountState | None, reels: Sequence[PublicReel], *, now: datetime
) -> metrics.MetricValue:
    """Reels per week inside the days the account's stored page covers (`covered_days`,
    back from its last full read): only there is every reel it published known. Unknown
    without a full read or a covered day."""
    if state is None or state.covered_days <= 0:
        return metrics.MetricValue(ROW_PACE, None, "unknown", 0)
    end = state.full_walk_at or state.page1_at
    if end is None:
        return metrics.MetricValue(ROW_PACE, None, "unknown", 0)
    start = end - timedelta(days=state.covered_days)
    posted = [r for r in reels if start <= r.taken_at <= end]
    if not posted:
        return metrics.MetricValue(ROW_PACE, None, "unknown", 0)
    return metrics.MetricValue(ROW_PACE, len(posted) * 7.0 / state.covered_days, "ok", len(posted))


def best_band(used: Sequence[PublicReel]) -> str:
    """The «Duración» filter's band (`DURATION_BUCKETS` key) with the highest median views
    among the bands with `metrics.MIN_SAMPLE` compared reels; "" when none has enough."""
    grouped: dict[str, list[int]] = {}
    for reel in used:
        band = duration_bucket(reel.duration_s)
        if band is not None:
            grouped.setdefault(band, []).append(reel.views or 0)
    usable = [
        (statistics.median(views), band)
        for band, views in grouped.items()
        if len(views) >= metrics.MIN_SAMPLE
    ]
    if not usable:
        return ""
    order = list(DURATION_BUCKETS)
    # the highest median; on a tie, the shorter band
    return max(usable, key=lambda item: (item[0], -order.index(item[1])))[1]


def top_rubro_value(
    used: Sequence[PublicReel], rubro: str, pool: reel_badges.RubroPool | None, *, now: datetime
) -> metrics.MetricValue:
    """How many compared reels earn «Top 10 % de tu rubro» (RF-09) — over the ones taken in
    its window; unknown without a usable rubro pool or with too few of those reels."""
    if not rubro or pool is None:
        return metrics.MetricValue(ROW_TOP_RUBRO, None, "unknown", 0)
    if pool.sample < reel_badges.TOP_MIN_SAMPLE or pool.accounts < reel_badges.TOP_MIN_ACCOUNTS:
        return metrics.MetricValue(ROW_TOP_RUBRO, None, "unknown", 0)
    since = now - timedelta(days=reel_badges.TOP_WINDOW_DAYS)
    windowed = [r for r in used if since <= r.taken_at <= now]
    if len(windowed) < metrics.MIN_SAMPLE:
        return metrics.MetricValue(ROW_TOP_RUBRO, None, "insufficient", len(windowed))
    earned = sum(
        1 for r in windowed if reel_badges.top_rubro_badge(r, rubro, pool, now=now) is not None
    )
    return metrics.MetricValue(ROW_TOP_RUBRO, float(earned), "ok", len(windowed))


def best_of(values: Sequence[metrics.MetricValue]) -> tuple[int, ...]:
    """The indexes of the highest `ok` value (all of them on a tie); () when fewer than two
    values are comparable — an unknown never wins (cm-1's rule)."""
    ok = [(i, v.value) for i, v in enumerate(values) if v.status == "ok" and v.value is not None]
    if len(ok) < 2:
        return ()
    top = max(value for _, value in ok)
    return tuple(i for i, value in ok if value == top)


def best_reel(used: Sequence[PublicReel]) -> PublicReel | None:
    if not used:
        return None
    return min(used, key=lambda r: (-(r.views or 0), r.reel_id))


# --------------------------------------------------------------------------------------
# the entry point
# --------------------------------------------------------------------------------------


def compare_accounts(
    tenant_id: UUID,
    brand_id: UUID,
    accounts: Sequence[Key],
    *,
    brand_rubros: Collection[str] = (),
    store: CompareStore | None = None,
    now: datetime | None = None,
) -> AccountComparison:
    """2-3 accounts the brand follows, side by side, from what is stored. `brand_rubros`:
    the brand's rubro keys — «Top 10 % de tu rubro» only within one of them (empty: no
    rubro, the row stays hidden). Raises `CompareRefused`."""
    db = store or default_store()
    moment = now or datetime.now(UTC)
    keys, kind = checked_accounts(accounts, db.labels(tenant_id, brand_id))
    stored = db.reels(tenant_id, keys, since=moment - timedelta(days=WINDOW_DAYS))
    by_account: dict[Key, list[PublicReel]] = {key: [] for key in keys}
    for reel in stored:
        if (reel.network, reel.handle) in by_account:
            by_account[(reel.network, reel.handle)].append(reel)
    used = {key: compared_reels(by_account[key]) for key in keys}
    followers = db.followers(tenant_id, keys)
    states = db.account_states(tenant_id, keys)
    verdicts = db.verdicts(
        tenant_id, brand_id, [(r.network, r.reel_id) for key in keys for r in used[key]]
    )
    rubro_of = {
        key: reel_badges.usable_rubro(rubro, brand_rubros)
        for key, rubro in db.rubros(tenant_id, keys).items()
    }
    wanted = sorted({rubro for rubro in rubro_of.values() if rubro})
    pools = (
        db.rubro_pools(
            tenant_id,
            wanted,
            since=moment - timedelta(days=reel_badges.TOP_WINDOW_DAYS),
            until=moment,
        )
        if wanted
        else {}
    )
    compared: list[ComparedAccount] = []
    for key in keys:
        own = used[key]
        cm1 = cm1_values(key, own, followers.get(key), now=moment)
        rubro = rubro_of.get(key, "")
        values = {
            ROW_VIEWS: cm1["median_views"],
            ROW_FITS: fits_value(own, verdicts),
            ROW_RISING: cm1["standout_share"],
            ROW_REACH: cm1["views_per_follower"],
            ROW_ENGAGEMENT: cm1["engagement_rate"],
            ROW_PACE: pace_value(states.get(key), by_account[key], now=moment),
            ROW_FOLLOWERS: cm1["followers"],
            ROW_TOP_RUBRO: top_rubro_value(own, rubro, pools.get(rubro), now=moment),
        }
        compared.append(
            ComparedAccount(
                network=key[0],
                handle=key[1],
                kind=kind,
                reels_used=len(own),
                read_at=max((r.metrics_at for r in own), default=None),
                values=values,
                best_duration=best_band(own),
                best_reel=best_reel(own),
            )
        )
    best = {row: best_of([a.values[row] for a in compared]) for row in BEST_ROWS}
    shows_top = any(a.values[ROW_TOP_RUBRO].status == "ok" for a in compared)
    return AccountComparison(accounts=tuple(compared), best=best, shows_top_rubro=shows_top)


# --------------------------------------------------------------------------------------
# stores
# --------------------------------------------------------------------------------------


class MemoryCompareStore:
    """The offline twin: `labels` per tenant and brand (RLS-like), the global public reels,
    followers, account states and rubros, and verdicts per tenant and brand."""

    def __init__(
        self,
        *,
        labels: Mapping[tuple[UUID, UUID], Mapping[Key, str]] | None = None,
        reels: Sequence[PublicReel] = (),
        followers: Mapping[Key, int | None] | None = None,
        states: Mapping[Key, AccountState] | None = None,
        verdicts: Mapping[tuple[UUID, UUID], Mapping[Key, bool]] | None = None,
        rubros: Mapping[Key, str] | None = None,
        pools: Mapping[str, reel_badges.RubroPool] | None = None,
    ) -> None:
        self._labels = {k: dict(v) for k, v in (labels or {}).items()}
        self._reels = list(reels)
        self._followers = dict(followers or {})
        self._states = dict(states or {})
        self._verdicts = {k: dict(v) for k, v in (verdicts or {}).items()}
        self._rubros = dict(rubros or {})
        self._pools = dict(pools or {})
        self.calls: list[str] = []

    def labels(self, tenant_id: UUID, brand_id: UUID) -> dict[Key, str]:
        self.calls.append("labels")
        return dict(self._labels.get((tenant_id, brand_id), {}))

    def reels(
        self, tenant_id: UUID, accounts: Sequence[Key], *, since: datetime
    ) -> list[PublicReel]:
        self.calls.append("reels")
        wanted = set(accounts)
        return [r for r in self._reels if (r.network, r.handle) in wanted and r.taken_at >= since]

    def followers(self, tenant_id: UUID, accounts: Sequence[Key]) -> dict[Key, int | None]:
        self.calls.append("followers")
        return {k: self._followers[k] for k in accounts if k in self._followers}

    def account_states(self, tenant_id: UUID, accounts: Sequence[Key]) -> dict[Key, AccountState]:
        self.calls.append("account_states")
        return {k: self._states[k] for k in accounts if k in self._states}

    def verdicts(self, tenant_id: UUID, brand_id: UUID, reels: Sequence[Key]) -> dict[Key, bool]:
        self.calls.append("verdicts")
        mine = self._verdicts.get((tenant_id, brand_id), {})
        return {k: mine[k] for k in reels if k in mine}

    def rubros(self, tenant_id: UUID, accounts: Sequence[Key]) -> dict[Key, str]:
        self.calls.append("rubros")
        return {k: self._rubros[k] for k in accounts if k in self._rubros}

    def rubro_pools(
        self, tenant_id: UUID, rubros: Sequence[str], *, since: datetime, until: datetime
    ) -> dict[str, reel_badges.RubroPool]:
        self.calls.append("rubro_pools")
        return {r: self._pools[r] for r in rubros if r in self._pools}


_PAIRS = "unnest(CAST(:nets AS text[]), CAST(:hands AS text[])) AS k(network, handle)"


def _pairs(accounts: Sequence[Key]) -> dict[str, list[str]]:
    return {"nets": [n for n, _ in accounts], "hands": [h for _, h in accounts]}


class PostgresCompareStore:
    """`CompareStore` over 0020 (`brand_account_labels`, `brand_reel_verdicts`: RLS), 0036
    / 0182 (`creators`) and 0117 (`public_reels`, `reel_accounts`) — the last three global
    public data. Every statement inside `tenant_session`."""

    def __init__(self) -> None:
        self._badges = reel_badges.PostgresReelBadgeStore()

    def labels(self, tenant_id: UUID, brand_id: UUID) -> dict[Key, str]:
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text(
                    "SELECT network, handle, label FROM brand_account_labels "
                    "WHERE brand_id = :brand"
                ),
                {"brand": brand_id},
            ).all()
        return {(row.network, row.handle): row.label for row in rows}

    def reels(
        self, tenant_id: UUID, accounts: Sequence[Key], *, since: datetime
    ) -> list[PublicReel]:
        return self._badges.account_reels(
            tenant_id, accounts, since=since, until=datetime.now(UTC) + timedelta(days=1)
        )

    def followers(self, tenant_id: UUID, accounts: Sequence[Key]) -> dict[Key, int | None]:
        if not accounts:
            return {}
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text(
                    "SELECT c.network, c.handle, c.followers FROM creators c "
                    f"JOIN {_PAIRS} ON k.network = c.network AND k.handle = c.handle"
                ),
                _pairs(accounts),
            ).all()
        return {(row.network, row.handle): row.followers for row in rows}

    def account_states(self, tenant_id: UUID, accounts: Sequence[Key]) -> dict[Key, AccountState]:
        if not accounts:
            return {}
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text(
                    "SELECT a.network, a.handle, a.page1_at, a.full_walk_at, a.covered_days, "
                    "a.newest_taken_at, a.status, a.last_http_status, a.credits_total, "
                    "a.refresh_lock_until FROM reel_accounts a "
                    f"JOIN {_PAIRS} ON k.network = a.network AND k.handle = a.handle"
                ),
                _pairs(accounts),
            ).all()
        return {(row.network, row.handle): AccountState(**dict(row._mapping)) for row in rows}

    def verdicts(self, tenant_id: UUID, brand_id: UUID, reels: Sequence[Key]) -> dict[Key, bool]:
        if not reels:
            return {}
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text(
                    # the newest verdict of each reel for the brand decides (RF-01's rule)
                    "SELECT DISTINCT ON (v.network, v.reel_id) v.network, v.reel_id, "
                    "v.fits, v.affinity FROM brand_reel_verdicts v "
                    "JOIN unnest(CAST(:nets AS text[]), CAST(:ids AS text[])) "
                    "AS k(network, reel_id) ON k.network = v.network AND k.reel_id = v.reel_id "
                    "WHERE v.brand_id = :brand "
                    "ORDER BY v.network, v.reel_id, v.created_at DESC, v.id DESC"
                ),
                {
                    "brand": brand_id,
                    "nets": [n for n, _ in reels],
                    "ids": [r for _, r in reels],
                },
            ).all()
        return {
            (row.network, row.reel_id): bool(row.fits) and row.affinity in reels_ai.FITS
            for row in rows
        }

    def rubros(self, tenant_id: UUID, accounts: Sequence[Key]) -> dict[Key, str]:
        return self._badges.account_rubros(tenant_id, accounts)

    def rubro_pools(
        self, tenant_id: UUID, rubros: Sequence[str], *, since: datetime, until: datetime
    ) -> dict[str, reel_badges.RubroPool]:
        return self._badges.rubro_pools(tenant_id, rubros, since=since, until=until)


_store: CompareStore | None = None


def default_store() -> CompareStore:
    global _store
    if _store is None:
        _store = PostgresCompareStore()
    return _store


__all__ = [
    "BEST_ROWS",
    "COMPARE_REELS",
    "MAX_ACCOUNTS",
    "MIN_ACCOUNTS",
    "REFUSED_COUNT",
    "REFUSED_MIXED",
    "REFUSED_UNKNOWN",
    "ROWS",
    "ROW_DURATION",
    "ROW_ENGAGEMENT",
    "ROW_FITS",
    "ROW_FOLLOWERS",
    "ROW_PACE",
    "ROW_REACH",
    "ROW_RISING",
    "ROW_TOP_RUBRO",
    "ROW_VIEWS",
    "WINDOW_DAYS",
    "AccountComparison",
    "CompareRefused",
    "CompareStore",
    "ComparedAccount",
    "MemoryCompareStore",
    "PostgresCompareStore",
    "best_band",
    "best_of",
    "checked_accounts",
    "cm1_values",
    "compare_accounts",
    "compared_reels",
    "default_store",
    "fits_value",
    "pace_value",
    "top_rubro_value",
]
