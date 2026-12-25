"""The daily limit of `propose_ai.propose_menu`, the one way a screen may call it.

What counts is each proposal that is about to be sent to Claude, on the consumption ledger
itself: `consumption.reserve` writes its row (US$0) under a per-business lock BEFORE the paid
call, and the answer completes that same row. So an unreadable photo or a missing key costs
nothing, one proposal of two turns counts once, two taps at once cannot both take the last
place, and a call that failed or was cancelled still counts: it may have been billed. The
day is the business's own (`tenants.timezone`, empty → UTC), as `creative.local_cap`. If the
ledger cannot be read or written, nothing is paid.
"""

from __future__ import annotations

from typing import Any, Final
from uuid import UUID, uuid4

from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api import consumption
from qualify_api.claude_tools import Attribution, ClientFactory
from qualify_api.whatsapp.menus.import_ai import (
    IMPORT_MODEL,
    Fetch,
    ImportSource,
    default_fetch,
)
from qualify_api.whatsapp.menus.propose_ai import (
    FEATURE,
    PROMPT_VERSION,
    MenuProposal,
    _client,
    propose_menu,
)
from qualify_api.whatsapp.menus.starter import StarterFacts

#: Proposals per business and day. Awaiting the founder's approval of the number.
MAX_PROPOSALS_PER_DAY: Final = 5
LIMIT_TEXT: Final = (
    f"Hoy ya armamos {MAX_PROPOSALS_PER_DAY} propuestas de menú, el máximo por día. Mañana "
    "puedes pedir otra. Mientras tanto, completa tus respuestas a mano."
)


class ProposalLimitReached(Exception):
    """`str(exc)` is what the owner reads. Nothing was sent nor paid."""

    def __init__(self) -> None:
        super().__init__(LIMIT_TEXT)


def _reserve(attribution: Attribution, tenant_id: UUID, key: str) -> None:
    """One of today's places, taken in the ledger; `ProposalLimitReached` when none is left."""
    with tenant_session(tenant_id) as session:
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('wa_propose_daily'), hashtext(:t))"),
            {"t": str(tenant_id)},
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
              AND c.created_at
                  >= (date_trunc('day', now() AT TIME ZONE z.zone) AT TIME ZONE z.zone)
            """),
            # A proposal's second turn has its own row, with Claude's key: not another one.
            {"tenant": tenant_id, "feature": FEATURE, "keys": f"{FEATURE}:%"},
        )
        if int(used or 0) >= MAX_PROPOSALS_PER_DAY:
            raise ProposalLimitReached
        consumption.reserve(
            session,
            tenant_id=tenant_id,
            brand_id=attribution.brand_id,
            operation=FEATURE,
            provider=consumption.ANTHROPIC,
            model_id=IMPORT_MODEL.model_id,
            idempotency_key=key,
            metadata={"prompt_version": PROMPT_VERSION},
        )


def propose_menu_today(
    description: str,
    *,
    facts: StarterFacts,
    tenant_id: UUID,
    brand_id: UUID | None,
    source: ImportSource | None = None,
    client_factory: ClientFactory = _client,
    fetch: Fetch = default_fetch,
) -> MenuProposal:
    """`propose_menu` within the business's daily limit; its errors, plus
    `ProposalLimitReached`."""
    key = f"{FEATURE}:{uuid4()}"
    attribution = Attribution(
        tenant_id=tenant_id, brand_id=brand_id, feature=FEATURE, reserved_key=key
    )

    def client(api_key: str) -> Any:
        # `run_tool` asks for the client once, with the source read and right before it pays.
        made = client_factory(api_key)
        _reserve(attribution, tenant_id, key)
        return made

    return propose_menu(
        description,
        facts=facts,
        attribution=attribution,
        source=source,
        client_factory=client,
        fetch=fetch,
    )


__all__ = [
    "LIMIT_TEXT",
    "MAX_PROPOSALS_PER_DAY",
    "ProposalLimitReached",
    "propose_menu_today",
]
