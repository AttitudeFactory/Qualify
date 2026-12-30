"""A business's paid AI calls of one kind, so many a day (`Places`).

What counts is each request sent to Claude, on the consumption ledger itself:
`consumption.reserve` writes its row (US$0) under a per-business lock right BEFORE the first
paid call, and the answer completes that same row. So a missing key, a photo that is unreadable
or too long, or a failed count costs nothing; one request of two turns counts once; two taps
at once cannot both take the last place. A call Claude surely did not bill gives its place
back (`_not_billed`); one that timed out or was cancelled still counts: it may have been
billed. The day is the business's own (`tenants.timezone`, empty → UTC), as
`creative.local_cap`. If the ledger cannot be read or written, nothing is paid.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Final
from uuid import UUID, uuid4

from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api import consumption
from qualify_api.claude_tools import Attribution, ClientFactory

logger = logging.getLogger(__name__)

#: In the metadata of a row whose call was not billed: it holds no place.
_NOT_BILLED: Final = "not_billed"


@dataclass(frozen=True)
class Places:
    """`feature`: the `operation` of the ledger that is counted. `lock`: its own name."""

    feature: str
    per_day: int
    lock: str
    model_id: str
    prompt_version: str
    full: Callable[[], Exception]  # raised when none is left

    def attribution(self, tenant_id: UUID, brand_id: UUID | None) -> Attribution:
        """Of one request. `client` takes the place this names."""
        return Attribution(
            tenant_id=tenant_id,
            brand_id=brand_id,
            feature=self.feature,
            reserved_key=f"{self.feature}:{uuid4()}",
        )

    def client(self, factory: ClientFactory, attribution: Attribution) -> ClientFactory:
        """`factory`, whose clients take one of the day's places before their first paid call."""
        tenant_id, key = attribution.tenant_id, attribution.reserved_key
        assert tenant_id is not None and key is not None  # `attribution` always sets them

        def make(api_key: str) -> Any:
            made = factory(api_key)
            messages = _Messages(
                made.messages,
                lambda: self._reserve(attribution, tenant_id, key),
                lambda: _give_back(tenant_id, key),
            )
            return SimpleNamespace(messages=messages, beta=getattr(made, "beta", None))

        return make

    def _reserve(self, attribution: Attribution, tenant_id: UUID, key: str) -> None:
        """One of today's places, taken in the ledger; raises `full` when none is left."""
        with tenant_session(tenant_id) as session:
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:lock), hashtext(:t))"),
                {"lock": self.lock, "t": str(tenant_id)},
            )
            used = session.scalar(
                text("""
                WITH z AS (
                  SELECT COALESCE(NULLIF(
                    (SELECT timezone FROM tenants WHERE id = :tenant), ''), 'UTC') AS zone
                )
                SELECT count(*) FROM consumption_ledger c, z
                WHERE c.tenant_id = :tenant AND c.operation = :feature
                  AND c.idempotency_key LIKE :keys
                  AND c.metadata ->> :not_billed IS NULL
                  AND c.created_at
                      >= (date_trunc('day', now() AT TIME ZONE z.zone) AT TIME ZONE z.zone)
                """),
                # A request's second turn has its own row, with Claude's key: not another one.
                {
                    "tenant": tenant_id,
                    "feature": self.feature,
                    "keys": f"{self.feature}:%",
                    "not_billed": _NOT_BILLED,
                },
            )
            if int(used or 0) >= self.per_day:
                raise self.full()
            consumption.reserve(
                session,
                tenant_id=tenant_id,
                brand_id=attribution.brand_id,
                operation=self.feature,
                provider=consumption.ANTHROPIC,
                model_id=self.model_id,
                idempotency_key=key,
                metadata={"prompt_version": self.prompt_version},
            )


def _give_back(tenant_id: UUID, key: str) -> None:
    """This call's own place, while it still waits for its answer; never another's."""
    try:
        consumption.complete_reserved(
            tenant_id=tenant_id, idempotency_key=key, metadata={_NOT_BILLED: True}
        )
    except Exception as exc:  # noqa: BLE001 — the place stays taken; Claude's error is the news
        logger.warning("menu ai place not given back: %s", type(exc).__name__)


def _not_billed(exc: Exception) -> bool:
    """Claude never got the request, or refused it with an HTTP error that is no timeout."""
    import anthropic  # noqa: PLC0415 — lazy, like `claude_tools.default_client`
    import httpx2  # noqa: PLC0415 — the SDK's own HTTP stack: its errors are not `httpx`'s

    if isinstance(exc, anthropic.APIStatusError):
        return exc.status_code >= 400 and exc.status_code not in (408, 504)
    return isinstance(exc, anthropic.APIConnectionError) and isinstance(
        exc.__cause__, (httpx2.ConnectError, httpx2.ConnectTimeout)
    )


class _Messages:
    """`client.messages`, with the day's place taken right before the first paid call."""

    def __init__(
        self, messages: Any, take: Callable[[], None], give_back: Callable[[], None]
    ) -> None:
        self._messages, self._take, self._give_back = messages, take, give_back
        self._taken = False

    def count_tokens(self, **kwargs: Any) -> Any:
        return self._messages.count_tokens(**kwargs)

    def create(self, **kwargs: Any) -> Any:
        if self._taken:  # the second turn: the first one was answered
            return self._messages.create(**kwargs)
        self._take()
        self._taken = True
        try:
            return self._messages.create(**kwargs)
        except Exception as exc:
            if _not_billed(exc):
                self._give_back()
            raise


__all__ = ["Places"]
