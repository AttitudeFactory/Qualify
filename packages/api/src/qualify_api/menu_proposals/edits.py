"""«Pídele un cambio a la IA» as a screen may call it (m-25434965): `edit_ai.edit_menu` behind
its own switch, only for a menu of that business, and so many times a day (`places.py`).

It saves nothing. The screen keeps `MenuEdit.source` next to the draft it came with, also in its
undo history, and passes the one of the draft being saved to `save_version(ai=...)`: a change that
was undone went back to a draft without it, and leaves no trace in the version.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Collection
from typing import Final
from uuid import UUID

from qualify_api.claude_tools import ClientFactory
from qualify_api.whatsapp.menus.edit import Draft
from qualify_api.whatsapp.menus.edit_ai import (
    FEATURE,
    PROMPT_VERSION,
    MenuEdit,
    edit_client,
    edit_menu,
)
from qualify_api.whatsapp.menus.import_ai import IMPORT_MODEL
from qualify_api.whatsapp.menus.repository import (
    MenuNotFound,
    MenuRepository,
    PostgresMenuRepository,
)

from .places import Places

logger = logging.getLogger(__name__)

#: `on` turns it on for every business; anything else, and unset, is off. Apart from
#: `QUALIFY_MENU_MAP`, which shows the map.
MENU_MAP_AI_SWITCH: Final = "QUALIFY_MENU_MAP_AI"
#: Requests per business and day. PROVISIONAL and on the low side: Raul decides it with the
#: measured cost (docs/modelos-generativos/cambios-menu-whatsapp-con-ia.md).
MAX_EDITS_PER_DAY: Final = 5
EDIT_LIMIT_TEXT: Final = (
    f"Hoy ya le pediste {MAX_EDITS_PER_DAY} cambios a la IA; los que no salieron también pueden "
    "contar. Mañana puedes pedirle más. Mientras tanto, cambia tu menú a mano."
)
_OFF_TEXT: Final = "Por ahora no puedes pedirle cambios a la IA. Cambia tu menú a mano."


class EditLimitReached(Exception):
    """`str(exc)` is what the owner reads. Nothing was sent nor paid."""

    def __init__(self) -> None:
        super().__init__(EDIT_LIMIT_TEXT)


class MenuAiOff(Exception):
    """The switch is off. `str(exc)` is what the owner reads."""

    def __init__(self) -> None:
        super().__init__(_OFF_TEXT)


_PLACES: Final = Places(
    feature=FEATURE,
    per_day=MAX_EDITS_PER_DAY,
    lock="wa_edit_daily",
    model_id=IMPORT_MODEL.model_id,
    prompt_version=PROMPT_VERSION,
    full=EditLimitReached,
)


def menu_map_ai_enabled() -> bool:
    """Read on each call: turning it off does not wait for a deploy."""
    return os.environ.get(MENU_MAP_AI_SWITCH, "").strip().lower() == "on"


def edit_menu_today(
    request: str,
    *,
    draft: Draft,
    tenant_id: UUID,
    menu_id: UUID,
    taken: Collection[str] = (),
    client_factory: ClientFactory = edit_client,
    repo: MenuRepository | None = None,
) -> MenuEdit:
    """`draft`, the one of `menu_id` as it is on the screen, with what the owner asks for in
    `request`; or as it was, and `MenuEdit.why`. `taken`: the step ids of older versions. The brand
    the cost goes to is the one of the stored menu, not something a caller says.

    Raises `MenuAiOff`, `MenuNotFound` (no menu of this business has that id), `EditLimitReached`
    and `import_ai.ImportUnavailable` (Claude did not answer). Only the last may have been
    paid. An empty or too long request, or a menu too large, is a `why` and takes no place."""
    if not menu_map_ai_enabled():
        raise MenuAiOff
    menu = (repo or PostgresMenuRepository()).get_menu(tenant_id=tenant_id, menu_id=menu_id)
    if menu is None:
        raise MenuNotFound(menu_id)
    attribution = _PLACES.attribution(tenant_id, menu.brand_id)
    return edit_menu(
        request,
        draft,
        attribution=attribution,
        taken=taken,
        client_factory=_PLACES.client(client_factory, attribution),
    )


def log_map_ai_edit(tenant_id: UUID | str, *, actions: int, undone: bool) -> None:
    """One line per AI change the owner got (`undone=False`) and per one they undid; how many
    changes it had and nothing of what it said."""
    logger.info(
        "whatsapp_menu_map_ai_edit tenant=%s actions=%s undone=%s",
        tenant_id,
        actions,
        str(undone).lower(),
    )


__all__ = [
    "EDIT_LIMIT_TEXT",
    "MAX_EDITS_PER_DAY",
    "MENU_MAP_AI_SWITCH",
    "EditLimitReached",
    "MenuAiOff",
    "edit_menu_today",
    "log_map_ai_edit",
    "menu_map_ai_enabled",
]
