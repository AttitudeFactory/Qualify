"""The brand's OWN publications, for the tone proposal (`tone_proposal`, m-25446178).

A collaboration is left out wherever the source marks it: two sign it, so it does not say how
this business writes. Two exceptions, where one can still be read: a stored TikTok snapshot
always says `isCollab: false` (its source does not tell), and Meta lists only the
collaborators who enabled tagging. All in the business's own session (RLS) and narrowed to
this brand's accounts, in this order (`usable_texts` keeps the first `MAX_TEXTS`):

1. the last snapshot (`creator_profile_cache`) of the accounts connected now, only its own
   posts (`isOwner`, not `isCollab`);
2. when that is not enough, the latest publications of each active Instagram connection,
   read live: one `GET /media` of Meta, one page, free, inside the hourly call budget the
   inbox uses, without the ones Meta says have a collaborator. If Meta refuses that field
   there is no second try without it. The paid ScrapeCreators read is NEVER made here;
3. the snapshot of the other accounts the brand registered;
4. what was published through Qualify (`publish_attempts`), which never sends Meta a
   collaborator. Last: Qualify may have drafted those texts, so they tell less.

`monitored_media` (what Interacciones follows) is NOT read: it does not store whether a
publication has a collaborator. An account that was disconnected keeps its claim and its
snapshot until the purge, 29 days later: neither is read (unless it had changed its handle).

A live read that failed, or had no calls left this hour, is not "too few posts": when the
rest does not reach `MIN_TEXTS` either, `captions` raises `ToneRefused(READ_FAILED)`.

`creator_profile_cache` serves nothing past its 7 days elsewhere because its week metrics
would describe a week that is gone; what a business wrote does not expire like that, so the
captions are read here up to `SNAPSHOT_MAX_AGE`, and nothing else of the snapshot is.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from qualify_api.connections.fsm import ConnectionStatus
from qualify_api.connections.models import SocialConnection
from qualify_api.creative.models import SocialAccountClaim
from qualify_api.creative.tone_proposal import (
    MAX_TEXTS,
    MIN_TEXTS,
    READ_FAILED,
    ToneRefused,
    usable_texts,
)
from qualify_api.publishing.models import PublishAttempt
from qualify_api.referentes.models import CreatorProfileCache

logger = logging.getLogger("qualify_api.creative.tone_texts")

SNAPSHOT_MAX_AGE: Final = timedelta(days=180)
#: How far back the live read looks, and how long it may take.
LIVE_WINDOW: Final = timedelta(days=90)
LIVE_TIMEOUT_SECONDS: Final = 20.0
#: Of the connection's 200 hourly calls, the ones left to Interacciones.
LIVE_RESERVE: Final = 100
#: Read per source: repeats and texts of only hashtags are dropped afterwards.
_ROWS: Final = MAX_TEXTS * 3

#: (tenant, connection, ig user id, now) → captions, newest first.
LiveReader = Callable[[UUID, UUID, str, datetime], Sequence[str]]


class LiveBudgetExhausted(RuntimeError):  # noqa: N818 — an expected outcome, not a fault
    """The connection has no calls left this hour for this read."""


@dataclass(frozen=True)
class _Account:
    id: UUID
    external_id: str
    handle: str
    active: bool


def read_live(
    tenant_id: UUID, connection_id: UUID, ig_user_id: str, now: datetime
) -> Sequence[str]:
    """The captions of one connected Instagram account, read from Meta. Raises on failure.
    Blocking, and with an event loop of its own: for a worker thread."""
    from qualify_api.inbox.simulator import fixture_clients, simulator_enabled  # noqa: PLC0415
    from qualify_api.planner.permalinks import LedgerBudget, production_reader  # noqa: PLC0415

    async def read() -> Sequence[str]:
        if simulator_enabled():  # local development only, refused in production
            client: Any = fixture_clients()[0]
        else:
            budget = LedgerBudget(reserve=LIVE_RESERVE)
            ids = {"tenant_id": tenant_id, "connection_id": connection_id, "now": now}
            if budget.remaining(**ids) <= 0:
                raise LiveBudgetExhausted
            client = await production_reader(tenant_id, connection_id)
            budget.spend(**ids)  # one page is one call
        return await client.latest_solo_captions(
            ig_user_id=ig_user_id, since=now - LIVE_WINDOW, limit=_ROWS
        )

    async def bounded() -> Sequence[str]:
        return await asyncio.wait_for(read(), LIVE_TIMEOUT_SECONDS)

    return asyncio.run(bounded())


@dataclass
class PostgresToneTexts:
    """`tone_proposal.ToneTexts` over the business's own rows."""

    live: LiveReader = field(default=read_live)

    def accounts(self, tenant_id: UUID, brand_id: UUID) -> tuple[str, ...]:
        """What identifies the brand's accounts now: a change while the model reads makes
        its answer stale."""
        with tenant_session(tenant_id) as session:
            linked = self._linked(session, tenant_id, brand_id)
            claims = self._claims(session, tenant_id, brand_id)
        return tuple(sorted([*(f"{n}:{h}" for n, h in claims), *(str(a.id) for a in linked)]))

    def captions(self, tenant_id: UUID, brand_id: UUID, *, now: datetime) -> Sequence[str]:
        with tenant_session(tenant_id) as session:
            linked = self._linked(session, tenant_id, brand_id)
            active = {("instagram", a.handle) for a in linked if a.active}
            claims = self._claims(session, tenant_id, brand_id)
            found = self._snapshots(session, tenant_id, [c for c in claims if c in active], now)
            others = self._snapshots(
                session, tenant_id, [c for c in claims if c not in active], now
            )
            published = self._published(session, tenant_id, linked)
        failed = False
        if len(usable_texts(found)) < MIN_TEXTS:
            for account in linked:
                if account.active:
                    read = self._live(tenant_id, account, now)
                    failed = failed or read is None
                    found += read or ()
        captions = [*found, *others, *published]
        if failed and len(usable_texts(captions)) < MIN_TEXTS:
            raise ToneRefused(READ_FAILED, "the live read failed and the rest is not enough")
        return captions

    def _live(self, tenant_id: UUID, account: _Account, now: datetime) -> Sequence[str] | None:
        """None when the read failed: the account may well have publications."""
        try:
            return self.live(tenant_id, account.id, account.external_id, now)
        except Exception as exc:  # noqa: BLE001 — the other sources may be enough
            # the status and Meta's code only: never the message, the body or the token
            logger.warning(
                "tone texts: live read failed tenant=%s connection=%s: %s http_status=%s "
                "platform_code=%s",
                tenant_id,
                account.id,
                type(exc).__name__,
                getattr(exc, "http_status", None),
                getattr(exc, "platform_code", None),
            )
            return None

    @staticmethod
    def _claims(session: Any, tenant_id: UUID, brand_id: UUID) -> list[tuple[str, str]]:
        """(network, handle) of the accounts the brand registered, without the ones it
        disconnected: their claim lives until the purge."""
        gone: set[tuple[str, str]] = set()
        kept: set[tuple[str, str]] = set()
        for network, username, status, purging in session.execute(
            select(
                SocialConnection.platform,
                SocialConnection.external_username,
                SocialConnection.status,
                SocialConnection.purge_started_at,
            ).where(SocialConnection.tenant_id == tenant_id, SocialConnection.brand_id == brand_id)
        ):
            left = status == ConnectionStatus.REVOKED.value or purging is not None
            (gone if left else kept).add((network, _handle(username)))
        rows = session.execute(
            select(SocialAccountClaim.network, SocialAccountClaim.handle_key)
            .where(
                SocialAccountClaim.tenant_id == tenant_id, SocialAccountClaim.brand_id == brand_id
            )
            .order_by(SocialAccountClaim.network, SocialAccountClaim.handle_key)
        )
        return [(n, h) for n, h in rows if (n, h) not in gone - kept]

    @staticmethod
    def _linked(session: Any, tenant_id: UUID, brand_id: UUID) -> list[_Account]:
        """The brand's Instagram connections that were neither revoked nor purged, the
        active ones first."""
        rows = session.execute(
            select(
                SocialConnection.id,
                SocialConnection.external_account_id,
                SocialConnection.external_username,
                SocialConnection.status,
            )
            .where(
                SocialConnection.tenant_id == tenant_id,
                SocialConnection.brand_id == brand_id,
                SocialConnection.platform == "instagram",
                SocialConnection.status != ConnectionStatus.REVOKED.value,
                SocialConnection.purge_started_at.is_(None),
            )
            .order_by(SocialConnection.connected_at.desc())
        )
        accounts = [
            _Account(i, ext, _handle(name), status == ConnectionStatus.ACTIVE)
            for i, ext, name, status in rows
        ]
        return sorted(accounts, key=lambda account: not account.active)

    @staticmethod
    def _snapshots(
        session: Any, tenant_id: UUID, claims: Sequence[tuple[str, str]], now: datetime
    ) -> list[str]:
        out: list[str] = []
        for network, handle in claims:
            document = session.scalar(
                select(CreatorProfileCache.document).where(
                    CreatorProfileCache.tenant_id == tenant_id,
                    CreatorProfileCache.network == network,
                    CreatorProfileCache.handle == handle,
                    CreatorProfileCache.kind == "snapshot",
                    CreatorProfileCache.missing.is_(False),
                    CreatorProfileCache.fetched_at >= now - SNAPSHOT_MAX_AGE,
                )
            )
            out += own_captions(document)
        return out

    @staticmethod
    def _published(session: Any, tenant_id: UUID, linked: Sequence[_Account]) -> list[str]:
        out: list[str] = []
        for account in linked:
            out += session.scalars(
                select(PublishAttempt.caption)
                .where(
                    PublishAttempt.tenant_id == tenant_id,
                    PublishAttempt.connection_id == account.id,
                    PublishAttempt.status == "published",
                    PublishAttempt.caption.is_not(None),
                )
                .order_by(PublishAttempt.settled_at.desc())
                .limit(_ROWS)
            )
        return out


def _handle(username: str | None) -> str:
    """As `social_account_claims.handle_key` writes it."""
    return (username or "").strip().lstrip("@").lower()


def own_captions(document: Any) -> list[str]:
    """The captions of a stored snapshot that the account itself published alone, newest
    first: a post of somebody else or signed by two is not taken for the owner's words."""
    profile = document.get("profile") if isinstance(document, dict) else None
    media = profile.get("recentMedia") if isinstance(profile, dict) else None
    own = [
        m
        for m in (media if isinstance(media, list) else [])
        if isinstance(m, dict)
        and m.get("isOwner") is True
        and m.get("isCollab") is not True
        and isinstance(m.get("caption"), str)
    ]

    def taken(post: dict[str, Any]) -> float:
        at = post.get("takenAt")
        return float(at) if isinstance(at, (int, float)) else 0.0

    return [m["caption"] for m in sorted(own, key=taken, reverse=True)]
