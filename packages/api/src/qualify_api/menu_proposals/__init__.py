"""What a screen calls for the menu AI: `propose_menu_today` here and `edit_menu_today`
(`edits.py`), each with its own daily limit (`places.py`). Its own module: it joins
`consumption` and `whatsapp`, and `consumption` already leads to `whatsapp`
(`test_module_cycles`).
"""

from __future__ import annotations

from typing import Final
from uuid import UUID

from qualify_api.claude_tools import ClientFactory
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
    claude_client,
    propose_menu,
)
from qualify_api.whatsapp.menus.starter import StarterFacts

from .edits import (
    MAX_EDITS_PER_DAY,
    MENU_MAP_AI_SWITCH,
    EditLimitReached,
    MenuAiOff,
    edit_menu_today,
    log_map_ai_edit,
    menu_map_ai_enabled,
)
from .places import Places

#: Proposals per business and day. Decided by Raul on 2026-12-25.
MAX_PROPOSALS_PER_DAY: Final = 5
LIMIT_TEXT: Final = (
    f"Hoy ya usaste tus {MAX_PROPOSALS_PER_DAY} intentos de armar el menú; los cancelados también "
    "cuentan. Mañana puedes pedir otro. Mientras tanto, completa tus respuestas a mano."
)


class ProposalLimitReached(Exception):
    """`str(exc)` is what the owner reads. Nothing was sent nor paid."""

    def __init__(self) -> None:
        super().__init__(LIMIT_TEXT)


_PLACES: Final = Places(
    feature=FEATURE,
    per_day=MAX_PROPOSALS_PER_DAY,
    lock="wa_propose_daily",
    model_id=IMPORT_MODEL.model_id,
    prompt_version=PROMPT_VERSION,
    full=ProposalLimitReached,
)


def propose_menu_today(
    description: str,
    *,
    facts: StarterFacts,
    tenant_id: UUID,
    brand_id: UUID | None,
    source: ImportSource | None = None,
    client_factory: ClientFactory = claude_client,
    fetch: Fetch = default_fetch,
) -> MenuProposal:
    """`propose_menu` within the business's daily limit; its errors, plus
    `ProposalLimitReached`."""
    attribution = _PLACES.attribution(tenant_id, brand_id)
    return propose_menu(
        description,
        facts=facts,
        attribution=attribution,
        source=source,
        client_factory=_PLACES.client(client_factory, attribution),
        fetch=fetch,
    )


__all__ = [
    "LIMIT_TEXT",
    "MAX_EDITS_PER_DAY",
    "MAX_PROPOSALS_PER_DAY",
    "MENU_MAP_AI_SWITCH",
    "EditLimitReached",
    "MenuAiOff",
    "ProposalLimitReached",
    "edit_menu_today",
    "log_map_ai_edit",
    "menu_map_ai_enabled",
    "propose_menu_today",
]
