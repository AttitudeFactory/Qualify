"""Deterministic WhatsApp menus (WA-14, pure half).

- `schema`: the `MenuDefinition` the editor authors and `whatsapp_menu_versions`
  stores — every Meta limit validated at definition time.
- `engine`: `step()` / `render_node()`, synchronous and pure; the webhook handler
  (WA-07) persists the returned state and sends the returned actions.
- `automation`: the exact `conversational_automation` body Meta expects, derived
  from the same definition so what WhatsApp shows and what Qualify runs is one datum.
- `examples`: `BIANKI_DEMO_MENU`, the realistic Spanish fast-food menu tests run.
- `order_form_upgrade`: an existing definition → one that takes orders through the
  WhatsApp Flow form. Pure: it neither saves nor publishes.
- `repository` (persistence half, migration 0058): `MenuRepository` for the WA-16
  editor (`qualify_app`, `tenant_session`) and `load_published_menu_for_phone`, the
  `menu_loader` the WA-07 handler takes (`qualify_webhook_worker`, tenant-blind).
"""

from qualify_api.whatsapp.menus.repository import (
    MAX_MENU_DRAFT_BYTES,
    MAX_MENU_DRAFT_DEPTH,
    MAX_STEP_COORDINATE,
    MAX_STEP_POSITIONS,
    InvalidMenuDraft,
    InvalidStepPositions,
    MemoryMenuRepository,
    MenuDraftConflict,
    MenuDraftNotSaved,
    MenuDraftRecord,
    MenuIsAnswering,
    MenuLoader,
    MenuNeedsOrderFlow,
    MenuNotFound,
    MenuRecord,
    MenuRepository,
    MenuVersionConflict,
    MenuVersionNotFound,
    MenuVersionRecord,
    PostgresMenuRepository,
    StepPositions,
    coerce_definition,
    load_menu_version,
    load_published_menu_for_phone,
)

__all__ = [
    "MAX_MENU_DRAFT_BYTES",
    "MAX_MENU_DRAFT_DEPTH",
    "MAX_STEP_COORDINATE",
    "MAX_STEP_POSITIONS",
    "InvalidMenuDraft",
    "InvalidStepPositions",
    "MemoryMenuRepository",
    "MenuDraftConflict",
    "MenuDraftNotSaved",
    "MenuDraftRecord",
    "MenuIsAnswering",
    "MenuLoader",
    "MenuNeedsOrderFlow",
    "MenuNotFound",
    "MenuVersionConflict",
    "MenuRecord",
    "MenuRepository",
    "MenuVersionNotFound",
    "MenuVersionRecord",
    "PostgresMenuRepository",
    "StepPositions",
    "coerce_definition",
    "load_menu_version",
    "load_published_menu_for_phone",
]
