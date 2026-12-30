"""The brand's OWN publications, for the tone proposal (`tone_proposal`, m-25446178).

Three places Qualify already has, all read in the business's own session (RLS) and all
narrowed to this brand's accounts:

1. the last snapshot of the account the brand registered (`creator_profile_cache`), only
   its own posts (`isOwner`), never a collaboration: two sign it, so it does not say how
   this business writes;
2. the publications Interacciones follows (`monitored_media`: `GET /{ig-user-id}/media`,
   the account's own);
3. what was published through Qualify (`publish_attempts`). Last: Qualify may have drafted
   those texts, so they tell less about how the owner writes.

Only when those do not give `MIN_TEXTS` usable texts are the latest publications read live
from the connected Instagram account: one `GET /media` of Meta, free, inside the hourly
call budget the inbox uses. The paid ScrapeCreators read is NEVER made here.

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
from qualify_api.creative.tone_proposal import MAX_TEXTS, MIN_TEXTS, usable_texts
from qualify_api.inbox.models import MonitoredMedia
from qualify_api.publishing.models import PublishAttempt
from qualify_api.referentes.models import CreatorProfileCache

logger = logging.getLogger("qualify_api.creative.tone_texts")

SNAPSHOT_MAX_AGE: Final = timedelta(days=180)
#: How far back the live read looks, and how long it may take.
LIVE_WINDOW: Final = timedelta(days=90)
LIVE_TIMEOUT_SECONDS: Final = 20.0
#: Of the connection's 200 hourly calls, the ones left to Interacciones.
LIVE_RESERVE: Final = 100
#: Rows read per source: repeats and texts of only hashtags are dropped afterwards.
_ROWS: Final = MAX_TEXTS * 3

#: (tenant, connection, ig user id, now) → captions, newest first.
LiveReader = Callable[[UUID, UUID, str, datetime], Sequence[str]]


@dataclass(frozen=True)
class _Account:
    connection_id: UUID
    external_id: str
    active: bool


def read_live(
    tenant_id: UUID, connection_id: UUID, ig_user_id: str, now: datetime
) -> Sequence[str]:
    """The captions of one connected Instagram account, read from Meta. Raises on failure.
    Blocking, and with an event loop of its own: for a worker thread."""
    from qualify_api.inbox.simulator import fixture_clients, simulator_enabled  # noqa: PLC0415
    from qualify_api.planner.permalinks import LedgerBudget, production_reader  # noqa: PLC0415

    async def read() -> list[Any]:
        if simulator_enabled():  # local development only, refused in production
            client: Any = fixture_clients()[0]
        else:
            budget = LedgerBudget(reserve=LIVE_RESERVE)
            ids = {"tenant_id": tenant_id, "connection_id": connection_id, "now": now}
            if budget.remaining(**ids) <= 0:
                return []
            client = await production_reader(tenant_id, connection_id)
            budget.spend(**ids)
        return list(await client.list_recent_media(ig_user_id=ig_user_id, since=now - LIVE_WINDOW))

    async def bounded() -> list[Any]:
        return await asyncio.wait_for(read(), LIVE_TIMEOUT_SECONDS)

    media = sorted(asyncio.run(bounded()), key=lambda m: str(m.timestamp), reverse=True)
    return [m.caption for m in media if m.caption]


@dataclass
class PostgresToneTexts:
    """`tone_proposal.ToneTexts` over the business's own rows."""

    live: LiveReader = field(default=read_live)

    def accounts(self, tenant_id: UUID, brand_id: UUID) -> tuple[str, ...]:
        """What identifies the brand's accounts now: a change while the model reads makes
        its answer stale."""
        with tenant_session(tenant_id) as session:
            claims = [f"{n}:{h}" for n, h in self._claims(session, tenant_id, brand_id)]
            linked = [str(a.connection_id) for a in self._linked(session, tenant_id, brand_id)]
        return tuple(sorted([*claims, *linked]))

    def captions(self, tenant_id: UUID, brand_id: UUID, *, now: datetime) -> Sequence[str]:
        with tenant_session(tenant_id) as session:
            linked = self._linked(session, tenant_id, brand_id)
            found = [
                *self._snapshots(session, tenant_id, brand_id, now),
                *self._stored(session, tenant_id, [a.connection_id for a in linked]),
            ]
        if len(usable_texts(found)) >= MIN_TEXTS:
            return found
        for account in linked:
            if not account.active:
                continue
            try:
                found += self.live(tenant_id, account.connection_id, account.external_id, now)
            except Exception as exc:  # noqa: BLE001 — a source that fails is an empty one
                logger.warning(
                    "tone texts: live read failed tenant=%s connection=%s: %s",
                    tenant_id,
                    account.connection_id,
                    type(exc).__name__,
                )
        return found

    @staticmethod
    def _claims(session: Any, tenant_id: UUID, brand_id: UUID) -> list[tuple[str, str]]:
        rows = session.execute(
            select(SocialAccountClaim.network, SocialAccountClaim.handle_key)
            .where(
                SocialAccountClaim.tenant_id == tenant_id, SocialAccountClaim.brand_id == brand_id
            )
            .order_by(SocialAccountClaim.network, SocialAccountClaim.handle_key)
        )
        return [(network, handle) for network, handle in rows]

    @staticmethod
    def _linked(session: Any, tenant_id: UUID, brand_id: UUID) -> list[_Account]:
        """The brand's Instagram connections that were neither revoked nor purged."""
        rows = session.execute(
            select(
                SocialConnection.id, SocialConnection.external_account_id, SocialConnection.status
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
        return [_Account(i, ext, status == ConnectionStatus.ACTIVE) for i, ext, status in rows]

    def _snapshots(self, session: Any, tenant_id: UUID, brand_id: UUID, now: datetime) -> list[str]:
        out: list[str] = []
        for network, handle in self._claims(session, tenant_id, brand_id):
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
    def _stored(session: Any, tenant_id: UUID, connections: Sequence[UUID]) -> list[str]:
        if not connections:
            return []
        followed = session.scalars(
            select(MonitoredMedia.caption)
            .where(
                MonitoredMedia.tenant_id == tenant_id,
                MonitoredMedia.connection_id.in_(connections),
                MonitoredMedia.caption.is_not(None),
            )
            .order_by(MonitoredMedia.media_posted_at.desc().nulls_last())
            .limit(_ROWS)
        ).all()
        published = session.scalars(
            select(PublishAttempt.caption)
            .where(
                PublishAttempt.tenant_id == tenant_id,
                PublishAttempt.connection_id.in_(connections),
                PublishAttempt.status == "published",
                PublishAttempt.caption.is_not(None),
            )
            .order_by(PublishAttempt.settled_at.desc())
            .limit(_ROWS)
        ).all()
        return [*followed, *published]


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
