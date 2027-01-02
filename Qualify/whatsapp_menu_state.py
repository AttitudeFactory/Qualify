"""Reflex state for `/whatsapp` → Menú (WA-16): the number's menus, the structured
editor, the version history, publishing, and the phone preview.

Holds only the frozen VMs/forms of `whatsapp_menu_vm.py` — never an ORM row, never a
Graph client, never a token. The number on screen is `WhatsAppState.selected_connection_id`
(the shell's), the tenant `AuthState.session_tenant_id`.

**Loading.** The tab's root `on_mount` calls `ensure_loaded`; the shell keys the tab by
the selected number, so it fires on tab entry and on every number switch. Guarded by
`loaded_for`/`loading_for` (React may mount twice in dev): a revisit of the same number
costs nothing, a different number drops everything number-scoped first.

**Editing is local and synchronous.** Every edit is a foreground handler that replaces a
frozen form item and re-runs `validate_form` (the schema, in-process, microseconds), so
the Spanish messages follow the keystrokes. No version is written until «Publicar en mi
WhatsApp» (saves the changes as a new version, then publishes it) or «Guardar sin
publicar»; until then they are kept as the menu's draft (`whatsapp_menu_autosave_state.py`,
behind a switch). `editing_version_id` is the saved version the editor shows while it has no
changes — what «Publicar en mi WhatsApp» publishes when there is nothing to save.
Indices arrive over the wire and are range-checked; a `field` name is whitelisted.

**Everything that touches Postgres or Graph is a background event** (SQLAlchemy is
synchronous; a Graph round trip can take seconds) — same rule as `WhatsAppState`.

**The menu in four steps** (m-24848536) is the default view: `guided` reads the four
steps' fields off the same form, and every guided handler is a pure `guided_*` function
of `whatsapp_menu_vm.py` passed through `_apply` — «Atrás», «Siguiente» and «Más opciones
(avanzado)» only move `guided_step` / `advanced_open`, so nothing typed is lost. Step ids
are generated on creation and never edited; a step is renamed through its `title`. The
time from opening a menu to publishing it from the four steps is logged
(`whatsapp_menu_guided_publish`) — the ≤ 5 min goal is measured, not enforced.

**Step 2 is one ordered list of answers** (m-24936836): `answers` (an `AnswersVM`) is
re-read on every `_apply`, every edit goes through a pure `answers_*` function, and the
panel of one answer is `answer_open` (an index, range-checked). A new menu is born from
`starter_facts` (the brand's name, «Tu marca»'s city, and the WhatsApp profile's address
only when the Perfil tab already read it — no Graph call). A gap («[hora de abrir]»)
blocks publishing (`gap_count`), and the provider refuses it again (`MenuHasGaps`).

**The preview runs the real engine** (`engine.step`) over the brand's real catalog, on a
snapshot of the definition taken at «Reiniciar»: editing while a conversation is open
cannot pull a node out from under it; the panel says when the snapshot is stale.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import tempfile
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import reflex as rx
from pydantic import ValidationError
from qualify_api.auth import NotAMember
from qualify_api.catalog.order import category_key
from qualify_api.whatsapp.flow_alerts import live_form_notice
from qualify_api.whatsapp.flows import has_order_flow
from qualify_api.whatsapp.menus import (
    MenuDraftNotSaved,
    MenuIsAnswering,
    MenuNeedsOrderFlow,
    MenuNotFound,
    MenuVersionConflict,
    MenuVersionNotFound,
)
from qualify_api.whatsapp.menus.edit import AiSource
from qualify_api.whatsapp.menus.engine import CatalogItem, Inbound, ThreadMenuState
from qualify_api.whatsapp.menus.order_form_upgrade import find_doors
from qualify_api.whatsapp.menus.schema import MAX_COMMANDS, MAX_ICE_BREAKERS, MenuDefinition
from qualify_api.whatsapp.menus.starter import (
    MenuHasGaps,
    StarterFacts,
    definition_gaps,
    payment_answer,
)
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from . import inbox_provider
from .acting import acting_session
from .auth_state import AuthState
from .catalog_group_vm import (
    NAME_MAX,
    NAME_TOO_LONG,
    existing_spelling,
    group_href,
    is_uncategorized,
    name_counter,
    notice_count,
    notice_text,
)
from .catalog_order_vm import order_href
from .catalog_provider import business_currency, uncategorized_notice
from .catalog_state import CatalogState
from .fresh_mark import fresh_mark, mark_field
from .nav_url import flow_param, uuid_param, with_query
from .server_event import start_event
from .tenant import tenant_uuid
from .ui.steps import step_settle_script
from .ui.steps_vm import DIR_NEXT, guard_step, step_direction
from .upload_names import safe_upload_name
from .whatsapp_form_provider import order_form_facts
from .whatsapp_menu_ask_state import MenuMapAsking
from .whatsapp_menu_autosave_state import MenuAutosave, OpenDraft
from .whatsapp_menu_draft_vm import (
    FAILED_LEAVING,
    FAILED_STAY,
    NEWER_SHOWN,
    OVER_OWN_DRAFT,
    UNREADABLE,
    read_form,
)
from .whatsapp_menu_edit_vm import EXIT_FIELDS, Connect, Disconnect, SetStart
from .whatsapp_menu_map_state import MAP_FLOW, PANEL_EDIT, MenuMapView
from .whatsapp_menu_place_state import SHOW_ANSWER, SHOW_PREVIEW, MenuMapPlace
from .whatsapp_menu_propose_state import HEADING_ID as PROPOSE_HEADING_ID
from .whatsapp_menu_propose_state import MenuProposing
from .whatsapp_menu_propose_vm import CHECKED, LIST, PRODUCTS
from .whatsapp_menu_provider import (
    AddedProducts,
    FoundProduct,
    ImportProposal,
    ImportSource,
    MenuDetail,
    NothingFound,
    NumberScope,
    SourceUnsupported,
    SuggestInput,
    SuggestProposal,
    add_catalog_products,
    archive_menu,
    create_menu,
    drop_draft,
    import_menu_facts,
    menu_detail,
    menu_overview,
    number_scope,
    payment_options,
    preview_catalog,
    publish_version,
    save_version,
    set_paused,
    starter_facts,
    suggest_text,
    user_id_for,
)
from .whatsapp_menu_route import (
    START_MISSING,
    MenuRoute,
    StepLines,
    menu_route,
    step_lines,
    unused_notice,
)
from .whatsapp_menu_undo import pack, unpack
from .whatsapp_menu_undo import record as record_change
from .whatsapp_menu_upgrade_state import OrderFormUpgrade, _focus
from .whatsapp_menu_vm import (
    ANSWER_NAME_NEEDS_FIX,
    CATALOG_FIX_FIRST,
    DELETE_BLOCKED,
    DELETE_FAILED,
    DELETED_TOAST,
    EMPTY_ANSWERS,
    EMPTY_GUIDED,
    EMPTY_IMPORT,
    EMPTY_MENU,
    EMPTY_PICKER,
    FACT_PENDING,
    FACT_SENTENCE,
    FACT_SKIPPED,
    FACT_USED,
    FLOW_CTA_MAX_LEN,
    GUIDED_HELP,
    GUIDED_STEPS,
    GUIDED_TITLES,
    IMPORT_ADD_FAILED,
    IMPORT_ADD_NEEDS_BRAND,
    IMPORT_CHOOSE,
    IMPORT_EMPTY_PHASE,
    IMPORT_FAILED,
    IMPORT_FAILED_PHASE,
    IMPORT_MAX_BYTES,
    IMPORT_PAGE,
    IMPORT_PAGE_NEEDS_LINK,
    IMPORT_PHOTO,
    IMPORT_READING,
    IMPORT_REJECTED,
    IMPORT_REVIEW,
    IMPORT_TOO_BIG,
    IMPORT_UPLOAD_FAILED,
    KIND_BUTTONS,
    KIND_FLOW,
    KIND_KEYS,
    KIND_LIST,
    NO_PUBLISH_GAPS,
    NO_SUGGESTION,
    NONE_VALUE,
    PAUSE_BUTTON,
    PUBLISH_CHOOSE_FIRST,
    PUBLISH_NEEDS_ANSWERS,
    PUBLISH_NEEDS_FIX,
    PUBLISH_NEEDS_NEW_STEP,
    REPLY_LIST,
    RESUMED_TOAST,
    SAVE_NEEDS_FIX,
    SAVE_NEEDS_NEW_STEP,
    SUGGEST_ANSWER,
    SUGGEST_FAILED,
    SUGGEST_GREETING,
    SUGGEST_NO_DATA,
    SUGGEST_STALE,
    SWITCH_DISCARD,
    SWITCH_DISCARD_VERSION,
    SWITCH_GONE,
    SWITCH_TEXT,
    SWITCH_TITLE,
    SWITCH_TITLE_VERSION,
    SWITCH_YES,
    SWITCH_YES_VERSION,
    TEMPLATE_EMPTY,
    TEMPLATE_FAST_FOOD,
    TEMPLATE_TELL,
    UNDO_LABEL,
    UNDO_STALE,
    UNDO_STEP_STALE,
    UNDONE,
    UNDONE_HINT,
    UNDONE_ON_MAP,
    UNPUBLISHED_OPTION,
    UNSAVED_OPTION,
    AnswersVM,
    AnswerVM,
    CatalogRowVM,
    CatalogSectionVM,
    CommandForm,
    GuidedVM,
    IceBreakerForm,
    ImportVM,
    KeywordForm,
    MenuCardVM,
    MenuForm,
    MenuPickerVM,
    MenuSummaryVM,
    MenuVersionVM,
    NodeChoiceVM,
    NodeForm,
    PreviewMessageVM,
    PublishGapsVM,
    SuggestVM,
    added_lines,
    answer_place_text,
    answer_set_label,
    answer_set_text,
    answers_add,
    answers_lifted_text,
    answers_move_to,
    answers_remove,
    answers_view,
    answers_without_gaps,
    apply_fact,
    apply_sentences,
    build_menu_cards,
    build_menu_picker,
    button_swap,
    button_swap_text,
    can_publish,
    catalog_mode_line,
    catalog_more_line,
    catalog_note,
    catalog_order_line,
    catalog_rows,
    catalog_sections,
    change_kind,
    definition_to_form,
    drag_help,
    edited_kind,
    empty_form,
    fact_plan,
    fact_rows,
    first_gap_literal,
    first_menu_id,
    group_plan,
    guided_add_button,
    guided_remove_button,
    guided_review,
    guided_set_address,
    guided_set_address_prompt,
    guided_set_button_action,
    guided_set_button_label,
    guided_set_button_text,
    guided_set_greeting,
    guided_set_products_intro,
    guided_set_question,
    guided_step_label,
    guided_use_buttons,
    guided_view,
    hush_new_step,
    import_empty_text,
    import_view,
    issues_summary,
    menu_status,
    merge_card_input,
    new_node,
    new_option,
    newest_number,
    node_choices,
    option_field,
    order_lines,
    order_menu_cards,
    picker_target,
    preview_turn,
    product_rows,
    publish_confirm_lines,
    publish_gaps,
    read_answers,
    remove_confirm_text,
    row_kind,
    sentence_group,
    suggest_context,
    suggest_has_input,
    suggest_label,
    suggest_proposal_vm,
    suggest_writing_line,
    validate_form,
    validate_menu_name,
    with_review_notes,
)
from .whatsapp_order_form_vm import OrderFormStatus, OrderNotes, order_form_status, order_notes
from .whatsapp_provider import UnknownWhatsAppNumber
from .whatsapp_state import WhatsAppState
from .whatsapp_templates_provider import list_order_forms
from .whatsapp_templates_vm import order_form_notice
from .whatsapp_vm import (
    CHAT_SETTINGS_ROUTE,
    SETTINGS_PAYMENTS_ROUTE,
    SETTINGS_WHATSAPP_ROUTE,
)

logger = logging.getLogger(__name__)

#: How long «Listo: «X» ahora es botón…» and its «Deshacer» stay.
_ANSWERS_UNDO_MS = 6000

#: «Ajustes de chats › Formas de pago» (m-24955648; its own page since m-25027373).
PAYMENTS_HREF = SETTINGS_PAYMENTS_ROUTE


#: `card_busy_action` while the card's version is being published (m-24955645): the only
#: card action whose button shows its own spinner.
CARD_PUBLISH = "publish"

#: «Menú y versión» (m-24986800, m-25142807): focus comes back to it after «Eliminar»
#: (the «⋯» that opened the dialog belongs to the deleted menu).
MENU_PICK_ID = "whatsapp-menu-pick"
#: The card's heading, focused instead when no menu is left.
MENUS_HEADING_ID = "whatsapp-menus-heading"
BANNER_ID = "whatsapp-menu-banner"
CONFLICT_ID = "whatsapp-menu-save-conflict"


def _focus_after_delete() -> rx.event.EventSpec:
    return rx.call_script(
        "window.requestAnimationFrame(() => window.requestAnimationFrame(() => {"
        f"const el=document.getElementById('{MENU_PICK_ID}')"
        f"||document.getElementById('{MENUS_HEADING_ID}');"
        "if(el)el.focus();}));"
    )


#: The review's heading: focus lands there when «Leyendo» turns into the review (the
#: focused «Cancelar» is gone), so a screen reader hears where it is.
IMPORT_REVIEW_HEADING_ID = "whatsapp-menu-import-review"
#: How long a proposal's photo or PDF can wait for its retry.
STAGED_TTL_S = 15 * 60


def _focus_review() -> rx.event.EventSpec:
    return rx.call_script(
        "window.requestAnimationFrame(() => window.requestAnimationFrame(() => {"
        f"const h=document.getElementById('{IMPORT_REVIEW_HEADING_ID}');"
        "if(h)h.focus();}));"
    )


#: Step 2's answer text: «Completarlas» focuses it on its first gap (m-24945866).
ANSWER_TEXT_ID = "whatsapp-menu-answer-text"


def _focus_first_gap(literal: str) -> rx.event.EventSpec:
    """Focus the open answer's text with its first gap (`literal`, «[minutos]») selected and
    in view: a gap at the end of a long text is what the owner could not find (m-24945866).
    The dialog mounts a moment after the panel opens and Radix focuses its first button, so
    this retries for a short while and runs after that."""
    return rx.call_script(
        "(function(){let n=0;const t=()=>{"
        f"const el=document.getElementById('{ANSWER_TEXT_ID}');"
        "if(!el){if(n++<20)setTimeout(t,50);return;}"
        "el.focus({preventScroll:true});"
        f"const g={json.dumps(literal)};const a=g?el.value.indexOf(g):-1;"
        "if(a>=0){el.setSelectionRange(a,a+g.length);"
        "el.scrollTop=el.scrollHeight*(a/Math.max(1,el.value.length))-el.clientHeight/2;}"
        "el.scrollIntoView({block:'center'});};setTimeout(t,80);})();"
    )


#: The one-at-a-time slot (`suggest_busy`) while a menu import reads: no suggestion and no
#: second import while one paid call is in flight (m-24936840).
SUGGEST_IMPORT = "import"
#: Where new products are ticked and added.
_PRODUCT_PHASES = (IMPORT_REVIEW, PRODUCTS)
#: Seconds before the waiting screen says «Está tardando más de lo normal…» (spec §4 b).
IMPORT_SLOW_AFTER = 60.0

_NO_SESSION = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."
_LOAD_FAILED = "No pudimos cargar los menús de este número. Toca «Reintentar» en un momento."
_SAVE_FAILED = "No se pudo guardar la versión. Vuelve a intentarlo en un momento."
_PUBLISH_FAILED = "No se pudo publicar la versión. Vuelve a intentarlo en un momento."
#: The version exists by then, and the draft is in it: trying again makes no other.
_PUBLISH_FAILED_KEPT = (
    "No pudimos confirmar que tu menú quedó publicado. Tus cambios están guardados. Toca otra vez "
    "«Publicar en mi WhatsApp» en un momento."
)
_PUBLISH_GAPS = (
    "Esta versión tiene datos por completar. Complétalos o quita esas respuestas y vuelve a "
    "publicar. Si los corchetes son a propósito, cámbialos por paréntesis ( )."
)
# Said when the owner left before a confirmed publish ended. Up to 10 minutes, or until closed.
_LEFT_UNPUBLISHED = (
    "Guardamos tus cambios en «{menu}», pero no los publicamos porque saliste antes. Vuelve a "
    "ese menú, en el número donde estabas, elige la versión más nueva y publícala."
)
_LEFT_NOT_SENT = (
    "No publicamos «{menu}» porque saliste antes de terminar. Tus clientes siguen viendo lo de "
    "antes. Vuelve a ese menú, en el número donde estabas, y publícalo."
)
_LEFT_UNSAVED = (
    "No pudimos confirmar que tus cambios en «{menu}» se guardaron, y no los publicamos. Vuelve "
    "a ese menú, en el número donde estabas, y revísalo."
)
_LEFT_UNCONFIRMED = (
    "No pudimos confirmar que «{menu}» quedó publicado. Vuelve a ese menú, en el número donde "
    "estabas, y revísalo."
)
_LEFT_PARTIAL = (
    "Publicamos «{menu}», pero WhatsApp no tomó las preguntas iniciales. Vuelve a ese menú, en "
    "el número donde estabas, y publícalo otra vez: ahí te decimos si hay algo que cambiar."
)
_LEFT_NOT_CREATED = (
    "No creamos «{menu}» porque saliste antes. Vuelve al número donde estabas y créalo de nuevo."
)
_LEFT_TOAST_MS = 600_000
_PAUSE_FAILED = "No se pudo cambiar la pausa del menú. Vuelve a intentarlo en un momento."
_MENU_GONE = "Ese menú ya no está en este número. Actualizamos la lista."
_MENU_GONE_UNSAVED = (  # the list is not re-read there: it would replace the draft
    "Ese menú ya no está en este número y no se pudo guardar. Lo que escribiste sigue aquí: "
    "cópialo antes de salir."
)
_CANT_OPEN = "No pudimos abrir lo que se guardó. Lo que escribiste sigue aquí. Inténtalo de nuevo."
_NOW_SEEING = "Listo. Ahora ves la versión {n}, la que se guardó."
_NAME_TAKEN = "Ya hay un menú con ese nombre en este número."
_SAVED = (
    "Versión {n} guardada sin publicar. Tu WhatsApp aún no responde con ella: toca "
    "«Publicar en mi WhatsApp» cuando quieras."
)
_PAUSED = "Tu menú está en pausa. Para que vuelva a responder, enciende «Responder en tu WhatsApp»."
_RESUMED = "Menú reactivado: tu WhatsApp vuelve a responder con el menú que escribiste."
_CARD_TOAST_MS = 8000
_CARD_LIST_CHANGED = "La lista cambió. Elige la versión otra vez."
_CARD_PUBLISHED = "Listo: tus clientes ya ven la versión {n} de «{name}»."
_CARD_PUBLISHED_PAUSED = (
    "Publicamos la versión {n} de «{name}». Sigue en pausa: tus clientes la verán cuando "
    "lo reanudes."
)
_SUGGEST_NEEDS_NAME = "Ponle primero un nombre a esta respuesta y lo escribimos con tu estilo."

_ENTRY_TABLES: dict[str, frozenset[str]] = {
    "keywords": frozenset({"word", "node"}),
    "ice_breakers": frozenset({"text", "node"}),
    "commands": frozenset({"name", "hint", "node"}),
}
# No "node_id": a step's id is generated when it is created and never edited
# (m-24848536); renaming a step edits its "title".
_NODE_FIELDS = frozenset(
    {
        "title",
        "body",
        "header",
        "footer",
        "next",
        "button_label",
        "more_label",
        "page_size",
        "next_after_pick",
        "empty_body",
        "confirm_next",
        "add_more_next",
        "cancel_next",
        "confirm_label",
        "add_more_label",
        "cancel_label",
        "empty_line",
        "field_name",
        "validation",
        "error_message",
        "yes_label",
        "no_label",
        "reason",
    }
)
_OPTION_FIELDS = frozenset({"option_id", "label", "description", "next", "section"})


def _payment_options(tenant_id: UUID, brand_id: UUID | None) -> tuple[Any, ...] | None:
    """Blocking: the methods the business offers (m-24955648), ONE read per load —
    the live «Formas de pago», the gap rule, the preview and step 3's invitation.
    None = could not read them (the old rule stays: the stored gap blocks)."""
    return payment_options(tenant_id, brand_id)


def _focus_handle_script(option_id: str) -> str:
    """The row re-renders in its new place (by key) and the browser drops the focus: give
    it back to that answer's handle (`ui.sort_handle`, `data-sort-key`)."""
    return (
        "window.setTimeout(function () { var k = " + json.dumps(option_id) + ";"
        " var b = Array.prototype.find.call(document.querySelectorAll('[data-sort-key]'),"
        " function (el) { return el.getAttribute('data-sort-key') === k; });"
        " if (b) b.focus(); }, 80)"
    )


def _notice_show_for(tenant_id: UUID, brand_id: UUID | None) -> bool:
    """Blocking: whether step 3 shows «N productos sin categoría» (m-24955838). A read
    that fails hides the notice: it is a suggestion, never worth breaking the menu."""
    try:
        return uncategorized_notice(tenant_id, brand_id)[1]
    except Exception as exc:  # noqa: BLE001
        logger.warning("uncategorized notice read failed: %s", type(exc).__name__)
        return False


def _read_order_form(tenant_id: UUID, phone_row_id: UUID) -> tuple[bool, bool, str, dict[str, Any]]:
    """Blocking: (a menu with the form can be published, it is the form with today's prices,
    WhatsApp's notice, `order_form_facts`). What customers get: the live form's own notice wins
    over the fixed one's."""
    ready = has_order_flow(tenant_id, phone_row_id)
    forms = list_order_forms(tenant_id, phone_row_id)
    live = live_form_notice(tenant_id, phone_row_id)
    notice = order_form_notice(forms) if live is None else live
    return ready, live is not None, notice, order_form_facts(tenant_id, phone_row_id)


def _catalog_rows(items: tuple[CatalogItem, ...]) -> list[dict[str, Any]]:
    """Backend-var form of the preview catalog: plain JSON, Decimals as strings."""
    return [
        {
            "product_id": i.product_id,
            "name": i.name,
            "price_amount": str(i.price_amount) if i.price_amount is not None else None,
            "price_currency": i.price_currency,
            "category": i.category,
        }
        for i in items
    ]


def _catalog_items(rows: list[dict[str, Any]]) -> tuple[CatalogItem, ...]:
    return tuple(
        CatalogItem(
            product_id=r["product_id"],
            name=r["name"],
            price_amount=Decimal(r["price_amount"]) if r["price_amount"] is not None else None,
            price_currency=r["price_currency"],
            category=r["category"],
        )
        for r in rows
    )


def _focus_outcome() -> rx.event.EventSpec:
    """Focus the banner with the outcome, else the menus heading. `focus()` does not scroll
    what is on screen but under the sticky header, so `scrollIntoView` does."""
    return rx.call_script(
        "window.requestAnimationFrame(() => window.requestAnimationFrame(() => {"
        f"const el=document.getElementById('{BANNER_ID}')"
        f"||document.getElementById('{MENUS_HEADING_ID}');"
        "if(el){el.focus();el.scrollIntoView({block:'nearest'});}}));"
    )


def _focus_conflict() -> rx.event.EventSpec:
    """Focus the save conflict notice, and once more when whatever covered it (a dialog,
    «⋯») has left the page, because Radix then gives the focus back to its trigger; never
    if it is already inside."""
    return rx.call_script(
        "(function(){let n=0;const go=()=>{"
        f"const el=document.getElementById('{CONFLICT_ID}');"
        "if(el)el.style.display='';"  # it may wait for a field to be left
        "if(el&&!el.contains(document.activeElement)){"
        "el.focus();el.scrollIntoView({block:'nearest'});}};"
        "const wait=()=>{if(n++<40&&document.querySelector("
        "'[role=dialog],[role=alertdialog],[role=menu]'))setTimeout(wait,50);"
        "else setTimeout(go,50);};"
        "window.requestAnimationFrame(() => window.requestAnimationFrame(go));"
        "setTimeout(wait,50);})();"
    )


class WhatsAppMenuState(
    OrderFormUpgrade,
    MenuProposing,
    MenuMapAsking,
    MenuMapPlace,
    MenuMapView,
    MenuAutosave,
    rx.State,
):
    """State for the Menú tab of `/whatsapp`."""

    # -- menus of the number -------------------------------------------------------------
    menus: list[MenuSummaryVM] = []
    loaded_for: str = ""
    loading_for: str = ""
    banner: str = ""
    banner_tone: str = "info"
    #: The menus READ failed (its own message; `banner` keeps the results of actions).
    load_error: str = ""

    # -- «Menús de este número»: one card per menu (m-24955645) ------------------------
    menu_cards: list[MenuCardVM] = []
    card_busy: str = ""  # the menu whose card is publishing or pausing ("" = none)
    card_busy_action: str = ""  # CARD_PUBLISH while the card publishes, else ""
    #: m-25142807: «Tu menú de bienvenida» — one select over every menu's versions; what
    #: is picked is what the editor holds (`build_menu_picker`).
    picker: MenuPickerVM = EMPTY_PICKER
    #: The option picked in «Menú y versión» while its menu opens ("" = none pending).
    pick_pending: str = ""
    #: The option the owner wants to open while the editor has unsaved changes: the
    #: «¿Cambiar de menú?» / «¿Abrir otra versión?» dialog is open while this is set.
    switch_to: str = ""
    #: «Pausar «…»» — the switch asks first; resuming is one tap.
    pause_confirm_open: bool = False
    #: «¿Eliminar este menú?», opened from «⋯».
    delete_confirm_open: bool = False
    #: «No pudimos eliminar el menú…», in the card.
    delete_error: str = ""

    # -- «Nuevo menú» dialog --------------------------------------------------------------
    new_open: bool = False
    new_name: str = ""
    new_template: str = TEMPLATE_FAST_FOOD
    new_error: str = ""
    creating: bool = False

    # -- the open menu ------------------------------------------------------------------
    menu: MenuSummaryVM = EMPTY_MENU
    versions: list[MenuVersionVM] = []
    opening: bool = False
    saving: bool = False
    publishing: bool = False
    editing_version_id: str = ""  # the saved version on screen while `dirty` is False
    #: m-25434820: the newest version number when the editor's content was opened or saved.
    seen_version: int = 0
    #: The newer version a save found; > 0 shows the choice and nothing is written meanwhile.
    conflict_latest: int = 0
    just_published: bool = False  # «listo» + the next step (the QR), until the next edit
    pausing: bool = False
    dirty: bool = False

    # -- the form (see `MenuForm`) --------------------------------------------------------
    welcome: str = ""
    on_first_message: bool = True
    start_node: str = ""
    fallback_node: str = NONE_VALUE
    keywords: list[KeywordForm] = []
    ice_breakers: list[IceBreakerForm] = []
    commands: list[CommandForm] = []
    nodes: list[NodeForm] = []
    step_lines: list[StepLines] = []  # parallel to `nodes`; set by `_apply`
    entry_errors: dict[str, str] = {}
    menu_errors: list[str] = []
    error_count: int = 0
    selected_node: int = 0

    # -- the menu in four steps (m-24848536) --------------------------------------------
    guided_step: int = 1
    guided_direction: str = DIR_NEXT
    resume_pending: bool = False
    publish_confirm_open: bool = False
    flow_ready: bool = False
    advanced_open: bool = False  # «Más opciones (avanzado)»: the full editor
    catalog: list[CatalogRowVM] = []  # the brand's products, for step 3 (names + prices)
    #: m-24955838 — step 3's «N productos sin categoría» (0 = no line).
    group_notice_count: int = 0
    #: The backend's verdict (`CatalogService.uncategorized_notice`), read with the catalog.
    _notice_show: bool = False
    #: m-24955648 — payment methods the business offers (-1 = could not read them), and
    #: the methods themselves as the engine reads them (`as_option`).
    payments_offered: int = -1
    # m-25362556/57: can a «Formulario de pedido» step be published (`has_order_flow`), and
    # WhatsApp's warning about that form (`flow_status_notice`), for the number on screen.
    order_form_ready: bool = False
    order_form_notice: str = ""
    #: m-25434832: `order_form_facts` ({} = could not read them) and the newest read of the
    #: form: an older one that ends later is dropped.
    _order_form_facts: dict[str, Any] = {}
    _order_form_read: int = mark_field()
    order_form_reading: bool = False  # «Intentar de nuevo» is at work
    order_notes: list[OrderNotes] = []  # parallel to `nodes`; set by `_apply`
    _payment_options: list[Any] = []
    #: m-24955838 — the import review's category being edited (index in the proposal).
    import_category_editing: int = -1
    import_category_text: str = ""
    import_category_error: str = ""

    # -- step 2: the answers (m-24936836) -----------------------------------------------
    answers: AnswersVM = EMPTY_ANSWERS
    answer_open: int = -1  # the answer whose panel is open; -1 = the list
    answer_from_gaps: bool = False  # opened by step 4 «Completarlas»: say how to fill it
    answer_confirm_remove: bool = False  # «¿Quitar «Reservas»?» inside the panel
    _lift_order: list[tuple[str, str]] = []
    _moving_answer: bool = False
    #: Said by the `aria-live` line after every move (the words of «Ordenar tu menú»).
    answers_announce: str = ""
    #: The answer lifted from the keyboard (`sort_handle`), and the draft before it.
    answer_lifted: str = ""
    _lift_form: Any = None
    _lift_dirty: bool = False
    _answer_dragging: str = ""
    add_open: bool = False  # «Agregar otra respuesta» shows its suggestions
    gap_count: int = 0  # places a customer could read a «[…]» gap in
    _gap_places: dict[str, list[str]] = {}  # those places ("" = the welcome) and their gaps
    publish_gaps: PublishGapsVM = NO_PUBLISH_GAPS
    strip_confirm_open: bool = False  # «Se quitan Horario y Reservas. ¿Publicar sin ellas?»

    # -- «Mejorar mi texto» / «Escribirlo por mí» (m-24936838) ---------------------------
    suggest_busy: str = ""  # SUGGEST_GREETING / SUGGEST_ANSWER while Claude writes; one at a time
    greeting_suggest: SuggestVM = NO_SUGGESTION
    answer_suggest: SuggestVM = NO_SUGGESTION  # for the answer whose panel is open
    suggest_writing: str = ""  # «Escribiendo tu texto…»
    suggest_notice: str = ""  # «Ir a Tu marca» refused: shown next to that button

    # -- «Cargar desde una foto o mi página» (m-24936840) --------------------------------
    import_phase: str = ""  # "" = closed; IMPORT_CHOOSE / _PHOTO / _PAGE / _READING / …
    import_offer: bool = False  # opened right after creating the menu: «Ahora no»
    import_kind: str = ""  # what was read: "image" | "pdf" | "url"
    import_url: str = ""
    import_url_error: str = ""
    import_error: str = ""  # the failed state's message (a SourceUnsupported reason)
    import_slow: bool = False  # «Está tardando más de lo normal…»
    import_review: ImportVM = EMPTY_IMPORT
    import_editing: int = -1  # the fact whose value is being edited
    import_adding: bool = False  # «Agregar los marcados a la Galería» in flight
    import_add_error: str = ""

    # -- preview ------------------------------------------------------------------------
    preview_messages: list[PreviewMessageVM] = []
    preview_text: str = ""
    preview_paused: bool = False
    preview_order: list[str] = []
    preview_stale: bool = False
    preview_available: bool = False
    catalog_text: str = ""

    # Backend-only (underscore): never serialized to the browser.
    _scope: dict[str, str] = {}
    _cards: list[Any] = []  # `MenuCardInput` per menu, in the list's order
    _zone: str = "UTC"  # the business's own zone (`inbox_provider.tenant_zone`)
    _catalog: list[dict[str, Any]] = []
    _payloads: dict[str, dict[str, Any]] = {}
    _valid_payload: dict[str, Any] = {}
    _preview_payload: dict[str, Any] = {}
    _preview_thread: dict[str, Any] = {}
    _guided_started_at: float = 0.0  # wall clock when the menu was opened (measurement)
    _guided_used_advanced: bool = False
    # Per field ("greeting" / "answer:<option id>"): the owner's text before the first
    # proposal (what «Deshacer» brings back, exactly) and the last proposal (what «Otra
    # versión» asks to differ from). Dropped as soon as the owner types in that field.
    _suggest_undo: dict[str, str] = {}
    _suggest_last: dict[str, str] = {}
    # Bumped whenever the editor loads another menu/version or number: a call in flight
    # that started under an older epoch settles without touching the new editor.
    _suggest_epoch: int = mark_field()
    # The proposal under review, as plain JSON (see `fact_rows` / `product_rows`).
    _import_facts: list[dict[str, str]] = []
    _import_products: list[dict[str, str]] = []
    _import_warnings: list[str] = []
    _import_label: str = ""
    _import_added: list[str] = []
    _import_currency: str = ""  # the business's own, for a price without one
    _import_staged: str = ""  # the uploaded file, in a private temp file until read
    # Bumped by «Cancelar» / closing: a read in flight settles without reaching the screen.
    _import_epoch: int = mark_field()
    # m-25434821 «Deshacer»: the form before each of the last changes, packed
    # (`whatsapp_menu_undo`), the form on screen, and the field the newest change typed in.
    _undo_stack: list[tuple[int, tuple[bytes, ...]]] = []
    _undo_last: tuple[bytes, ...] = ()
    _undo_key: str = ""
    _undo_serial: int = 0
    _undo_floor: int = 0  # the serial when the history was last cleared: older toasts are mute
    _undone: set[int] = set()  # changes already undone: their toast has nothing to say
    _change_notice: str = ""  # id of the last notice of `_replace_notice`
    # The stored form on screen, with its version id: a later save under an edit moves the
    # id, so an older copy never passes for what is saved.
    _stored: tuple[str, tuple[bytes, ...]] = ("", ())
    # New each time the editor's content is replaced: a write that waited compares it.
    _editor_mark: int = mark_field()

    # ==================================================================================
    # Computed vars
    # ==================================================================================

    @rx.var
    def can_undo(self) -> bool:
        """The button and `undo_change` alike: something to undo, nothing being written."""
        busy = self.saving or self.publishing or self.opening
        return bool(self._undo_stack and not (busy or self.suggest_busy or self.card_busy))

    @rx.var
    def has_menu(self) -> bool:
        return self.menu.menu_id != ""

    @rx.var
    def node_ids(self) -> list[str]:
        return [n.node_id for n in self.nodes if n.node_id.strip()]

    @rx.var
    def node_choices(self) -> list[NodeChoiceVM]:
        """«Lleva a» entries: the value is the step id, the owner reads its name."""
        return node_choices(self.nodes)

    @rx.var
    def handoff_choices(self) -> list[NodeChoiceVM]:
        return node_choices(self.nodes, handoffs_only=True)

    @rx.var
    def guided(self) -> GuidedVM:
        if not self.nodes:
            return EMPTY_GUIDED
        # Every field read through `self.` here (not via `_form()`), so the computed var's
        # dependency tracking sees each one.
        form = MenuForm(
            welcome=self.welcome,
            on_first_message=self.on_first_message,
            start_node=self.start_node,
            fallback_node=self.fallback_node,
            keywords=list(self.keywords),
            ice_breakers=list(self.ice_breakers),
            commands=list(self.commands),
            nodes=list(self.nodes),
            entry_errors=dict(self.entry_errors),
            menu_errors=list(self.menu_errors),
        )
        return guided_view(form, self.error_count)

    @rx.var
    def guided_step_text(self) -> str:
        return guided_step_label(self.guided_step)

    @rx.var
    def guided_title(self) -> str:
        return GUIDED_TITLES[min(max(self.guided_step, 1), GUIDED_STEPS) - 1]

    @rx.var
    def guided_help(self) -> str:
        return GUIDED_HELP[min(max(self.guided_step, 1), GUIDED_STEPS) - 1]

    @rx.var
    def guided_review(self) -> list[str]:
        return guided_review(
            self.guided,
            len(self.catalog),
            self.answers,
            has_fallback=self.fallback_node not in ("", NONE_VALUE),
        )

    @rx.var
    def greeting_suggest_label(self) -> str:
        return suggest_label(self.welcome)

    @rx.var
    def answer_suggest_label(self) -> str:
        return suggest_label(self.open_answer.text)

    @rx.var
    def open_answer(self) -> AnswerVM:
        """The answer whose panel is open (an empty one while the list shows)."""
        for answer in [*self.answers.buttons, *self.answers.rows]:
            if answer.index == self.answer_open:
                return answer
        return AnswerVM(
            index=-1,
            label="",
            does="",
            preview="",
            text="",
            text_editable=False,
            is_products=False,
            status_label="",
            status_tone="neutral",
            gaps_line="",
            has_gaps=False,
            label_count="",
            label_error="",
            text_error="",
            is_button=False,
            can_up=False,
            can_down=False,
        )

    @rx.var
    def publish_block_reason(self) -> str:
        """Why «Publicar en mi WhatsApp» is off, in the owner's words ("" when it is on):
        what to fix, data to complete, or an answer's name — never mixed up."""
        if self.conflict_latest:
            return PUBLISH_CHOOSE_FIRST
        if self.error_count > 0:
            marked = self.error_count > self._hushed
            if self._saves_alone():
                return PUBLISH_NEEDS_FIX if marked else PUBLISH_NEEDS_NEW_STEP
            return SAVE_NEEDS_FIX if marked else SAVE_NEEDS_NEW_STEP
        if self.needs_order_form:
            return MenuNeedsOrderFlow.message
        if self.gap_count > 0:
            return self.publish_gaps.block_reason or PUBLISH_NEEDS_ANSWERS
        # An empty answer text is already a schema error (SAVE_NEEDS_FIX above).
        if self.answers.name_issue:
            return ANSWER_NAME_NEEDS_FIX
        return ""

    @rx.var
    def published_step_ids(self) -> list[str]:
        """The steps of every version that was ever published: old messages still have
        their buttons."""
        return sorted(
            {
                node_id
                for v in self.versions
                if v.published_at
                for node_id in self._payloads.get(v.version_id, {}).get("nodes", {})
            }
        )

    @rx.var
    def unused_steps_notice(self) -> str:
        if self.nodes and self.start_node not in self.node_ids:
            return START_MISSING
        unused = [n.node_id for n, line in zip(self.nodes, self.step_lines) if line.is_unused]
        published = set(self.published_step_ids)
        return unused_notice(len(unused), published=not published.isdisjoint(unused))

    @rx.var
    def step_connects_form(self) -> bool:
        """The form step is open in the panel, which already has the way to connect it."""
        index = self._step_index(self.map_editing) if self.map_panel == PANEL_EDIT else -1
        lines = self.step_lines
        return self.map_shown and 0 <= index < len(lines) and lines[index].is_loose_form

    @rx.var
    def uses_order_form(self) -> bool:
        return any(n.kind == KIND_FLOW for n in self.nodes)

    @rx.var
    def needs_order_form(self) -> bool:
        """A «Formulario de pedido» step while the business has no published form: the
        menu is not published (the repository refuses it too, `MenuNeedsOrderFlow`)."""
        return self.uses_order_form and not self.order_form_ready

    @rx.var
    def selected_cta_count(self) -> str:
        return f"{len(self.selected.button_label)}/{FLOW_CTA_MAX_LEN}"

    @rx.var
    def publish_block_detail(self) -> str:
        """Under `publish_block_reason`: which data, where («Domicilio: minutos · Reservas:
        cuánto tardas en responder»), "" when no gap is what blocks (m-24945866)."""
        if self.conflict_latest or self.error_count > 0 or self.gap_count == 0:
            return ""
        return self.publish_gaps.detail

    @rx.var
    def has_open_answer(self) -> bool:
        return self.answer_open >= 0

    @rx.var
    def remove_confirm_text(self) -> str:
        label = self.open_answer.label.strip() or "esta respuesta"
        return remove_confirm_text(label)

    @rx.var
    def drag_help(self) -> str:
        """Step 2's help (m-24955644): with 2 or 3 answers there is no «Más preguntas»."""
        return drag_help(self.answers.count)

    @rx.var
    def catalog_count(self) -> int:
        return len(self.catalog)

    @rx.var
    def catalog_first_screen(self) -> list[CatalogSectionVM]:
        """Step 3, read-only (m-24955643): what the customer sees before «Ver más»,
        by category, in the order chosen in Catálogo."""
        return catalog_sections(self.catalog)

    @rx.var
    def catalog_order_text(self) -> str:
        return catalog_order_line(self.catalog)

    @rx.var
    def catalog_more_text(self) -> str:
        return catalog_more_line(self.catalog)

    @rx.var
    def catalog_mode_text(self) -> str:
        """Categories first (m-24955838): the customer picks a category, then products."""
        return catalog_mode_line(self.catalog)

    @rx.var
    def group_notice_text(self) -> str:
        """Step 3 (m-24955838): «Tienes N productos sin categoría…» — "" hides it."""
        return notice_text(self.group_notice_count) if self.group_notice_count else ""

    async def _count_uncategorized(self) -> None:
        """Inside `async with self`: the products of the preview catalog without a
        category, minus the ones the owner chose to leave in «Otros» (Catálogo's
        «Dejar el resto en «Otros»», kept for the session in `CatalogState`)."""
        try:
            dismissed = list((await self.get_state(CatalogState)).dismissed_uncategorized)
        except Exception:  # noqa: BLE001 — no event context (tests): nothing dismissed
            dismissed = []
        self.group_notice_count = notice_count(
            [str(r["product_id"]) for r in self._catalog if is_uncategorized(r.get("category"))],
            dismissed,
            show=self._notice_show,
        )

    @rx.var
    def selected(self) -> NodeForm:
        if 0 <= self.selected_node < len(self.nodes):
            return self.nodes[self.selected_node]
        return new_node("text", "")

    @rx.var
    def has_selected(self) -> bool:
        return 0 <= self.selected_node < len(self.nodes)

    @rx.var
    def selected_takes_options(self) -> bool:
        node = self.selected
        return node.kind in (KIND_BUTTONS, KIND_LIST)

    @rx.var
    def options_full(self) -> bool:
        node = self.selected
        limit = 3 if node.kind == KIND_BUTTONS else 10
        return len(node.options) >= limit

    @rx.var
    def issues_text(self) -> str:
        return issues_summary(self.error_count - self._hushed)

    @rx.var
    def can_save(self) -> bool:
        # Not while a card publishes or pauses: one write to the number at a time.
        return (
            self.error_count == 0
            and self.dirty
            and not self.saving
            and not self.conflict_latest
            and self.has_menu
            and not self.card_busy
            # m-25142807: not while another menu opens (what is typed is being replaced).
            and not self.opening
        )

    @rx.var
    def publish_held(self) -> bool:
        """What stops publishing besides an error or a gap (`publish_block_reason` says it)."""
        return bool(self.conflict_latest) or self.answers.blocking or self.needs_order_form

    @rx.var
    def can_publish(self) -> bool:
        # A gap («[hora de abrir]») or an answer named twice never reaches a customer.
        return (
            can_publish(
                has_menu=self.has_menu,
                error_count=self.error_count,
                dirty=self.dirty,
                editing_version_id=self.editing_version_id,
                # m-25142807: not while another menu opens — the editor would still hold
                # this menu's form under the other menu's name.
                busy=self.saving or self.publishing or bool(self.card_busy) or self.opening,
            )
            and self.gap_count == 0
            and not self.publish_held
        )

    @rx.var
    def publish_confirm_lines(self) -> list[str]:
        """The confirmation's case lines: save first / back to version n / re-send the
        live one, and the other menu it replaces (only when one is answering)."""
        same = self._same_as_back()
        shown = self._back[0] if same else self.editing_version_id
        version = next((v for v in self.versions if v.version_id == shown), None)
        other = next(
            (m.name for m in self.menus if m.is_published and m.menu_id != self.menu.menu_id),
            "",
        )
        return publish_confirm_lines(
            dirty=self.dirty and not same,
            version=version,
            other_published_menu=other,
            paused=self.menu.is_paused,
            autosave=self._saves_alone(),
        )

    @rx.var
    def ice_breakers_full(self) -> bool:
        return len(self.ice_breakers) >= MAX_ICE_BREAKERS

    @rx.var
    def commands_full(self) -> bool:
        return len(self.commands) >= MAX_COMMANDS

    @rx.var
    def ice_breaker_count(self) -> str:
        return f"{len(self.ice_breakers)}/{MAX_ICE_BREAKERS}"

    @rx.var
    def command_count(self) -> str:
        return f"{len(self.commands)}/{MAX_COMMANDS}"

    @rx.var
    def preview_started(self) -> bool:
        return len(self.preview_messages) > 0

    @rx.var
    def ice_breaker_texts(self) -> list[str]:
        return [ib.text for ib in self.ice_breakers if ib.text.strip()]

    # ==================================================================================
    # Helpers
    # ==================================================================================

    async def _session(self) -> tuple[str, UUID | None, str]:
        auth = await self.get_state(AuthState)
        tenant = auth.session_tenant_id
        return tenant, tenant_uuid(tenant) if tenant else None, auth.user_email

    async def _login(self) -> str:
        """The session's login for `acting_session`; call under `async with self`."""
        return (await self.get_state(AuthState))._auth_user_id

    async def _connection_id(self) -> str:
        shell = await self.get_state(WhatsAppState)
        return shell.selected_connection_id

    async def _profile_address(self) -> str:
        """The WhatsApp profile's address, only if the Perfil tab already read it for this
        number (m-24936836: no Graph call to create a menu or to suggest a text)."""
        shell = await self.get_state(WhatsAppState)
        if shell.profile_loaded_for and shell.profile_loaded_for == shell.selected_connection_id:
            return shell.form_address
        return ""

    def _scope_value(self) -> NumberScope | None:
        if not self._scope:
            return None
        brand = self._scope.get("brand_id") or ""
        return NumberScope(
            phone_row_id=UUID(self._scope["phone_row_id"]),
            brand_id=UUID(brand) if brand else None,
            brand_name=self._scope.get("brand_name", ""),
            business_name=self._scope.get("business_name", ""),
        )

    def _form(self) -> MenuForm:
        return MenuForm(
            welcome=self.welcome,
            on_first_message=self.on_first_message,
            start_node=self.start_node,
            fallback_node=self.fallback_node,
            keywords=list(self.keywords),
            ice_breakers=list(self.ice_breakers),
            commands=list(self.commands),
            nodes=list(self.nodes),
        )

    def _route(self, form: MenuForm) -> MenuRoute:
        return menu_route(
            form,
            catalog=_catalog_items(self._catalog),
            payments_offered=bool(self._payment_options),
        )

    def _apply(
        self, form: MenuForm, *, edited: bool = True, record: bool = True, group: str = ""
    ) -> None:
        """Validate `form` and put it, annotated, on screen. Any change that is not the
        lifted answer's own move ends a keyboard lift (m-24955644: Escape must never
        undo an edit made meanwhile)."""
        if not self._moving_answer:
            self.answer_lifted = ""
            self._lift_form = None
            self._lift_order = []
        result = validate_form(form)
        annotated, self._hushed = hush_new_step(result.form, self._new_step, self._new_left)
        # A session stored before «Deshacer» has its menu on screen and no packed copy.
        if edited and record and not self._undo_last and self.nodes:
            self._undo_last = pack(self._form())
        packed = pack(annotated, self._undo_last)
        if edited and record:
            self._record(packed, group)
        if packed != self._undo_last:
            self._undo_last = packed
        self.welcome = annotated.welcome
        self.on_first_message = annotated.on_first_message
        self.start_node = annotated.start_node
        self.fallback_node = annotated.fallback_node
        self.keywords = annotated.keywords
        self.ice_breakers = annotated.ice_breakers
        self.commands = annotated.commands
        self.nodes = annotated.nodes
        self.entry_errors = annotated.entry_errors
        self.menu_errors = annotated.menu_errors
        self.error_count = result.error_count
        route = self._route(annotated)
        lines = step_lines(annotated, route)
        if lines != self.step_lines:  # an assigned field is resent, equal or not
            self.step_lines = lines
        self._note_orders(annotated, route)
        self._refresh_map(route)
        self._valid_payload = (
            result.definition.model_dump(mode="json") if result.definition is not None else {}
        )
        self.takes_order_form = (
            result.definition is not None and not find_doors(result.definition).uses_form
        )
        self._refresh_answers(annotated, result.definition)
        self.preview_available = bool(self._valid_payload)
        # Stale = a snapshot exists and differs from the editor. While the form is invalid
        # and no conversation is open, «Corrige lo marcado» already says it all.
        self.preview_stale = (
            bool(self._preview_payload)
            and self._preview_payload != self._valid_payload
            and (bool(self._valid_payload) or bool(self.preview_messages))
        )
        if self.preview_stale and self.preview_said:
            self.preview_said = ""  # it named a step of the menu before this change
        if not 0 <= self.selected_node < len(self.nodes):
            self.selected_node = max(0, len(self.nodes) - 1)
        if edited:
            self.dirty = True
            self.just_published = False
            if self.map_said:
                self.map_said = {}  # it spoke of the menu before this change
            self._ask_draft_edited()
            self._draft_edited()

    def _note_orders(self, form: MenuForm, route: MenuRoute) -> None:
        notes = order_notes(
            form,
            route,
            live_form=self.order_form_live,
            payments=self.payments_offered,
            blocked=bool(self.order_form_notice) and not self.order_form_ready,
        )
        if notes != self.order_notes:
            self.order_notes = notes

    @rx.var
    def order_form_status(self) -> OrderFormStatus:
        """What the «Formulario de pedido» step says of the number's form, and its button."""
        return order_form_status(
            ready=self.order_form_ready,
            notice=self.order_form_notice,
            facts=self._order_form_facts,
            loose=self.has_loose_form,
        )

    @rx.var
    def selected_orders(self) -> OrderNotes:
        """The ordering notes of the open step."""
        if 0 <= self.selected_node < len(self.order_notes):
            return self.order_notes[self.selected_node]
        return OrderNotes()

    @rx.var
    def has_loose_form(self) -> bool:
        return any(line.is_loose_form for line in self.step_lines)

    def _record(self, packed: tuple[bytes, ...], group: str) -> None:
        """Remember the form on screen before it becomes `packed` (m-25434821)."""
        lifted = self.answer_lifted if self._moving_answer else ""
        stack, key = record_change(
            list(self._undo_stack),
            self._undo_key,
            self._undo_last,
            packed,
            self._undo_serial + 1,
            f"lift:{lifted}" if lifted else group,
        )
        if stack != self._undo_stack:
            self._undo_stack = stack
            self._undo_serial += 1
        self._undo_key = key

    def _clear_undo(self) -> None:
        self._undo_stack = []
        self._undo_key = ""
        self._undo_floor = self._undo_serial
        self._undone = set()

    def _undo_toast(
        self, text: str, *, removed_step: bool = False, **props: Any
    ) -> rx.event.EventSpec:
        """`text` with a «Deshacer» of the newest change only, when one was recorded."""
        undo: dict[str, Any] = {}
        if self._undo_stack:
            serial = self._undo_stack[-1][0]
            undo["action"] = {
                "label": UNDO_LABEL,
                "on_click": WhatsAppMenuState.undo_change(serial, removed_step),
            }
        return rx.toast.info(text, duration=_ANSWERS_UNDO_MS, **undo, **props)

    def _replace_notice(
        self, text: str, *, undo: bool = False, removed_step: bool = False, **props: Any
    ) -> list[rx.event.EventSpec]:
        """What a change from the map did, in place of the notice of the one before; any other
        notice, as an error, stays. Each has its own id: Sonner closes one a frame later, and with
        the same id it would close the new one."""
        gone = [rx.toast.dismiss(self._change_notice)] if self._change_notice else []
        self._change_notice = f"menu-change-{fresh_mark()}"
        props["id"] = self._change_notice
        if undo:
            return [*gone, self._undo_toast(text, removed_step=removed_step, **props)]
        return [*gone, rx.toast.info(text, **props)]

    @rx.event
    def undo_change(self, serial: int = 0, removed_step: bool = False) -> Any:
        """«Deshacer» and Ctrl/Cmd+Z: the form from before the newest change, as unsaved
        edits — never a saved version nor what is published. `serial` (a toast's) undoes
        only while that change is still the newest one, and says so when it is not, in the
        words of a removed step (`removed_step`) or of a moved answer."""
        if not self.can_undo or (serial and serial <= self._undo_floor):
            return None
        if serial and self._undo_stack[-1][0] != serial:
            if serial in self._undone or self._undo_stack[-1][0] < serial:
                return None
            return rx.toast.info(UNDO_STEP_STALE if removed_step is True else UNDO_STALE)
        *rest, (undone, before) = self._undo_stack
        self._undone = {*self._undone, undone}
        selected = self.nodes[self.selected_node].node_id if self.has_selected else ""
        ids = [oid for oid, _label in self._answer_ids()]
        open_id = ids[self.answer_open] if 0 <= self.answer_open < len(ids) else ""
        self._undo_stack = rest
        self._undo_key = ""
        self.answer_open = -1
        self.answer_confirm_remove = self.strip_confirm_open = False
        self.answers_announce = ""
        self._ask_change_undone(undone)
        self._discard_undone(undone)
        self._apply(unpack(before), record=False)
        self._take_left()  # the toast tells this change
        nodes = [n.node_id for n in self.nodes]
        if selected in nodes:
            self.selected_node = nodes.index(selected)
        ids = [oid for oid, _label in self._answer_ids()]
        if open_id in ids:
            self.answer_open = ids.index(open_id)
        self._prune_suggestions()
        if self._stored == (self.editing_version_id, self._undo_last):
            self.dirty = False  # back to exactly what is saved
            self._draft_undone()
        moved = (
            self.map_shown
            and not self.map_plain
            and any(n.node_id.strip() in self._map_places for n in self.nodes)
        )
        text = UNDONE_ON_MAP if moved else UNDONE
        if self.map_shown and self._told_by_toast():
            return self._replace_notice(text, description=UNDONE_HINT)
        return rx.toast.info(text, description=UNDONE_HINT)

    def _prune_suggestions(self) -> None:
        """A field that no longer holds its proposal loses the proposal's own «Deshacer»."""
        texts = {a.option_id: a.text for a in [*self.answers.buttons, *self.answers.rows]}
        for key, proposal in list(self._suggest_last.items()):
            greeting = key == SUGGEST_GREETING
            now = self.welcome if greeting else texts.get(key.partition(":")[2])
            if now != proposal:
                self._drop_suggestion(key)

    def _live_payment_nodes(self) -> set[str]:
        """The answer composed live from the payment methods ({} when none is)."""
        definition = validate_form(self._form()).definition
        live = payment_answer(definition, self._payment_options) if definition else None
        return {live.node_id} if live is not None and live.auto_composed else set()

    def _refresh_answers(self, annotated: MenuForm, definition: MenuDefinition | None) -> None:
        """Step 2's list and step 4's gaps, from the annotated form (m-24936836)."""
        # m-24955648 §6: the starter's «Formas de pago» is composed live while the
        # business offers methods — its text is theirs, and its stored gap is never read
        # (the same rule as the server's `publish_menu`).
        offered = bool(self._payment_options)
        live = payment_answer(definition, self._payment_options) if definition else None
        composed = {live.node_id: live.text} if live is not None and live.auto_composed else {}
        self.answers = with_review_notes(
            answers_view(annotated, len(self.catalog), composed=composed), self.review_answers
        )
        if self.answer_open >= self.answers.count:
            self.answer_open = -1
            self.answer_confirm_remove = False
        gaps = (
            definition_gaps(definition, payments_offered=offered) if definition is not None else []
        )
        self.gap_count = len(gaps)
        self._gap_places = {gap.node_id or "": list(gap.names) for gap in gaps}
        leaves = True
        if gaps:
            stripped = validate_form(answers_without_gaps(annotated, keep=composed)).definition
            leaves = stripped is None or bool(definition_gaps(stripped, payments_offered=offered))
        self.publish_gaps = publish_gaps(annotated, gaps, strip_leaves_gaps=leaves)
        self._refresh_import()

    def _load_definition(
        self,
        definition: MenuDefinition | None,
        version_id: str = "",
        opened: OpenDraft | None = None,
    ) -> None:
        """Put a version on screen, with the draft made from it on top (`opened`)."""
        self._editor_mark = fresh_mark()
        self._new_step, self._hushed = "", 0
        self.review_answers = {}
        form = definition_to_form(definition) if definition is not None else empty_form()
        self.selected_node = 0
        self.map_selected = ""
        self.map_undrawn = False
        self._shut_panel()
        self._panel_last = ("", "")  # «adelante» does not open a panel of the menu before
        self.map_key += 1
        # Another menu, or version: its own order, even with the same shape, and no old message.
        self._map_shape, self._map_auto = None, ()
        self.map_said = {}
        self._ask_menu_replaced()
        self._ai_source = self._version_ai.get(version_id)  # what is saved from it keeps its author
        self._apply(form, edited=False)
        self._clear_undo()
        self.dirty = False
        self.editing_version_id = version_id
        self._stored = (version_id, self._undo_last if definition is not None else ())
        self.seen_version = newest_number(self.versions)
        self.conflict_latest = 0
        self._draft_loaded(opened)
        self._rebuild_cards()  # the select always shows what the editor holds
        self.just_published = False
        self._restart_preview()
        self.guided_step = 1
        self.answer_open = -1
        self.answer_lifted = ""
        self.answer_confirm_remove = self.add_open = False
        self._guided_started_at = time.time()
        self._guided_used_advanced = self.advanced_open
        self._drop_all_suggestions()
        self._drop_import()
        self._proposal_waiting = {}
        self._drop_upgrade()
        self._restore_flow_step()

    def _zone_info(self) -> ZoneInfo:
        try:
            return ZoneInfo(self._zone or "UTC")
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo("UTC")

    def _rebuild_cards(self) -> None:
        """The number's menus and «Menú y versión» from the cards' input, what the editor
        holds and the business's own clock (m-24955645, m-25142807)."""
        zone = self._zone_info()
        ordered = order_menu_cards(self._cards)
        self.menu_cards = build_menu_cards(ordered)
        self.picker = build_menu_picker(
            ordered,
            open_menu_id=self.menu.menu_id,
            editing_version_id=self.editing_version_id,
            zone=zone,
            today=datetime.now(zone).date(),
            unsaved=UNPUBLISHED_OPTION if self._saves_alone() else UNSAVED_OPTION,
            numbered=self._saves_alone(),
        )

    def _absorb_detail(self, detail: MenuDetail, *, redraw: bool = True) -> None:
        """A fresh read of one menu, into the list, its card and — only when it is the
        menu open in the editor — the editor's summary and history (never its form).
        Publishing a menu demotes the number's other menus in the same transaction, so
        their summaries say «Sin publicar» from here on. `redraw`: the map still shows this
        draft, and what customers see of it may have changed."""
        summary = detail.summary
        if summary.is_published:
            label, tone = menu_status(published=False, paused=False)

            def demoted(m: MenuSummaryVM) -> MenuSummaryVM:
                if m.menu_id == summary.menu_id or not m.is_published:
                    return m
                return replace(
                    m,
                    is_published=False,
                    published_label=label,
                    status_label=label,
                    status_tone=tone,
                )

            self.menus = [demoted(m) for m in self.menus]
            self.menu = demoted(self.menu)
        self.menus = [summary if m.menu_id == summary.menu_id else m for m in self.menus]
        if summary.menu_id not in {m.menu_id for m in self.menus}:
            self.menus = [*self.menus, summary]
        if summary.menu_id == self.menu.menu_id:
            self.menu = summary
            self.versions = detail.versions
            self._payloads, self._version_ai = detail.payloads, detail.ai
        self._find_back()
        if detail.card is not None:
            self._cards = merge_card_input(self._cards, detail.card)
            self._rebuild_cards()
        if redraw:
            self._published_changed()

    def _absorb_if_listed(self, detail: MenuDetail) -> None:
        """For a write the editor no longer waits for: `_absorb_detail` appends a menu it
        does not know, which could be another number's."""
        if any(m.menu_id == detail.summary.menu_id for m in self.menus):
            self._absorb_detail(detail)

    def _left_editor(self, mark: int) -> bool:
        """For a confirmed publish: the editor's content was replaced, or is about to be
        (another menu is loading and would clear the banner)."""
        return mark != self._editor_mark or self.opening

    def _show_detail(self, detail: MenuDetail, *, load_form: bool) -> None:
        if load_form:
            self.pick_pending = ""  # the editor now holds the menu the select shows
            # Read before the last move of this menu was stored: what is in memory is newer.
            if detail.summary.menu_id != self.menu.menu_id or detail.read_at >= self._map_written:
                self._map_places = dict(detail.positions)
        self.menu = detail.summary
        self.versions = detail.versions
        self._payloads, self._version_ai = detail.payloads, detail.ai
        self._absorb_detail(detail, redraw=not load_form)
        if load_form:
            source = detail.versions[0].version_id if detail.versions else ""
            definition = detail.latest
            opened = self._take_stored_draft(detail)
            made_from = str(opened[1].from_version_id) if opened else source
            if made_from != source and made_from in detail.payloads:
                try:
                    definition = MenuDefinition.model_validate(detail.payloads[made_from])
                    source = made_from
                except ValidationError:
                    logger.error("whatsapp menu version unreadable: %s", made_from)
            self._load_definition(definition, source, opened)
            if self._draft_held and self._draft_locked:
                self.banner, self.banner_tone = UNREADABLE, "warn"

    def _reset_number_scoped(self) -> None:
        self._editor_mark = fresh_mark()
        self._forget_draft()
        self.review_answers = {}
        self._forget_ask()
        self.propose_text = ""
        self._form_proposal = {}
        self._proposal_waiting = {}
        self.flow_ready = False
        self.resume_pending = False
        self.publish_confirm_open = False
        self.advanced_open = self._just_moved = self._map_leaving = False
        self.map_on = self.map_edits = self.map_ai_on = False  # another business may not have it
        self.map_undrawn = False
        self.map_from_step = 0
        self.map_selected = ""
        self._shut_panel()
        self._map_places, self._map_tidied = {}, ()
        self._map_diff, self._map_live = None, ("", {})
        self._drop_map_data()
        self.menus = []
        self.menu = EMPTY_MENU
        self.versions = []
        self.banner = ""
        self.load_error = ""
        self.editing_version_id = ""
        self.conflict_latest = self.seen_version = 0
        self.just_published = False
        self.dirty = False
        self._scope = {}
        self.menu_cards = []
        self.picker = EMPTY_PICKER
        self.card_busy = ""
        self.card_busy_action = ""
        self.pick_pending = ""
        self.switch_to = ""
        self.pause_confirm_open = False
        self.delete_confirm_open = False
        self.delete_error = ""
        self._cards = []
        self._zone = "UTC"
        self._catalog = []
        self.catalog = []
        self.order_form_ready = self.order_form_live = self.takes_order_form = False
        self.order_form_notice = ""
        self._order_form_facts = {}
        self._order_form_read = fresh_mark()
        self.order_form_reading = False
        self._payloads, self._version_ai = {}, {}
        self.catalog_text = ""
        self.nodes = []
        self.step_lines = []
        self.order_notes = []
        self.keywords = []
        self.ice_breakers = []
        self.commands = []
        self.entry_errors = {}
        self.menu_errors = []
        self.error_count = self._hushed = 0
        self._valid_payload = {}
        self.answers = EMPTY_ANSWERS
        self.gap_count = 0
        self._gap_places = {}
        self.publish_gaps = NO_PUBLISH_GAPS
        self.answer_open = -1
        self.answer_lifted = ""
        self._clear_undo()
        self._undo_last = ()
        self.answer_confirm_remove = self.add_open = False
        self.strip_confirm_open = False
        self._drop_all_suggestions()
        self._drop_import()
        self._drop_upgrade()
        self._restart_preview()

    # ==================================================================================
    # Loading
    # ==================================================================================

    @rx.event(background=True)
    async def ensure_loaded(self) -> AsyncIterator[rx.event.EventSpec]:
        async for event in self._load(force=False):
            yield event

    @rx.event(background=True)
    async def reload(self) -> AsyncIterator[rx.event.EventSpec]:
        async for event in self._load(force=True):
            yield event

    async def _load(self, *, force: bool) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            other = bool(self.loaded_for) and self.loaded_for != await self._connection_id()
            leaving = self.menu.name if other and self.unstored else ""
        if leaving and not await self._store_draft():
            yield rx.toast.warning(FAILED_LEAVING.format(name=leaving), duration=_LEFT_TOAST_MS)
        async with self:
            connection_id = await self._connection_id()
            if not connection_id or self.loading_for == connection_id:
                return
            revisit = not force and self.loaded_for == connection_id
            if revisit:
                self._read_autosave()
            compare = revisit and self.autosave_on
            if not revisit:  # claimed under the same lock as the check: React may mount twice
                if self.loaded_for != connection_id:
                    # A new number (or a retry after a failed read): drop the old number's
                    # data and its banner. A forced re-read of the number on screen keeps the
                    # banner — it may be the outcome of the action that asked for the re-read.
                    self._reset_number_scoped()
                self.load_error = ""
                self.loading_for = connection_id
                form_read = self._order_form_read = fresh_mark()
                self.order_form_reading = False
                _tenant, tenant_id, _email = await self._session()
        if revisit:  # the form or the payment methods may have changed in another tab
            yield WhatsAppMenuState.refresh_order_form()
            if compare:
                yield WhatsAppMenuState.check_draft()
            return
        if tenant_id is None:
            async with self:
                self.loading_for = ""
                self.load_error = _NO_SESSION
            return
        try:
            scope = await asyncio.to_thread(number_scope, tenant_id, UUID(connection_id))
            menus, cards = await asyncio.to_thread(menu_overview, tenant_id, scope)
            zone = await asyncio.to_thread(inbox_provider.tenant_zone, tenant_id)
            catalog = await asyncio.to_thread(preview_catalog, tenant_id, scope.brand_id)
            notice_show = await asyncio.to_thread(_notice_show_for, tenant_id, scope.brand_id)
            options = await asyncio.to_thread(_payment_options, tenant_id, scope.brand_id)
            order_form = await asyncio.to_thread(_read_order_form, tenant_id, scope.phone_row_id)
        except (SQLAlchemyError, UnknownWhatsAppNumber) as exc:
            logger.error("whatsapp menus load failed: %s", type(exc).__name__)
            async with self:
                if self.loading_for == connection_id:
                    self.loading_for = ""
                if await self._connection_id() == connection_id:
                    self.load_error = _LOAD_FAILED
            return
        async with self:
            if await self._connection_id() != connection_id:
                if self.loading_for == connection_id:
                    self.loading_for = ""
                return  # the operator switched numbers while Postgres answered
            self._scope = {
                "phone_row_id": str(scope.phone_row_id),
                "brand_id": str(scope.brand_id) if scope.brand_id else "",
                "brand_name": scope.brand_name,
                "business_name": scope.business_name,
                "tenant_id": str(tenant_id),
            }
            self._read_autosave()
            self._catalog = _catalog_rows(catalog)
            self.catalog = catalog_rows(catalog)
            self.catalog_text = catalog_note(len(catalog), scope.brand_name)
            self._notice_show = notice_show
            self._payment_options = list(options) if options is not None else []
            self.payments_offered = len(options) if options is not None else -1
            if form_read == self._order_form_read:  # else `refresh_order_form` read it later
                self._show_order_form(order_form)
            await self._count_uncategorized()
            if self.nodes:  # «Ver menú y pedir» says whether the catalog is empty
                self._apply(self._form(), edited=False)
            self.menus = menus
            self._cards = list(cards)
            self._zone = getattr(zone, "key", "UTC") or "UTC"
            self._rebuild_cards()
            self.loaded_for = connection_id
            self.loading_for = ""
            keep = self.menu.menu_id in {m.menu_id for m in menus}
            # m-24986800: the picker's first menu — the one that answers, else the paused
            # one, else the most recently changed.
            target = "" if keep else first_menu_id(cards)
            params = self._flow_params()
            requested_menu = uuid_param(params, "objeto")
            if self._menu_address(params) and requested_menu in {m.menu_id for m in menus}:
                target = requested_menu if requested_menu != self.menu.menu_id else ""
            if not keep:
                self._editor_mark = fresh_mark()
                self._ask_menu_replaced()
                self._forget_draft()
                self.menu = EMPTY_MENU
                self.conflict_latest = self.seen_version = 0
        if target:
            yield WhatsAppMenuState.open_menu(target)

    def _show_order_form(self, read: tuple[bool, bool, str, dict[str, Any]]) -> None:
        self.order_form_ready, self.order_form_live, self.order_form_notice, facts = read
        self._order_form_facts = facts

    @rx.event(background=True)
    async def refresh_order_form(self) -> None:
        """Read the number's form (its status and which one customers get) and the payment
        methods again: on coming back to the tab, after the form's editor closes, after a menu
        that may use it changes, and on «Intentar de nuevo». Only the database is read, and the
        menu being edited is not touched."""
        async with self:
            connection_id = await self._connection_id()
            scope = self._scope_value()
            if scope is None or self.loaded_for != connection_id:
                return  # `_load` reads it
            _tenant, tenant_id, _email = await self._session()
            if tenant_id is None:
                return
            read = self._order_form_read = fresh_mark()
            self.order_form_reading = True
        try:
            options = await asyncio.to_thread(_payment_options, tenant_id, scope.brand_id)
            order_form = await asyncio.to_thread(_read_order_form, tenant_id, scope.phone_row_id)
        except SQLAlchemyError as exc:
            logger.error("whatsapp order form refresh failed: %s", type(exc).__name__)
            options = order_form = None
        async with self:
            if read != self._order_form_read or await self._connection_id() != connection_id:
                return
            self.order_form_reading = False
            if order_form is None:
                # What WhatsApp said may be over; `order_form_ready` stays, so that a failed
                # read never stops a publish.
                self._order_form_facts, self.order_form_notice = {}, ""
            else:
                self._show_order_form(order_form)
            # Unread methods are told as such, and the gaps keep the last ones known.
            self.payments_offered = len(options) if options is not None else -1
            if options is not None and list(options) != self._payment_options:
                self._payment_options = list(options)
                if self.nodes:
                    self._apply(self._form(), edited=False)
                    self._list_again()
                    return
            form = self._form()
            route = self._route(form)
            self._note_orders(form, route)
            self._refresh_map(route)
            self._list_again()

    def _after_menu_change(self) -> list[rx.event.EventSpec]:
        """Whether the menu that answers has the form may have changed; without a form that
        works, its status does not say so."""
        return [WhatsAppMenuState.refresh_order_form()] if self.order_form_ready else []

    @rx.event(background=True)
    async def open_menu(self, menu_id: str, version_id: str = "", discard: bool = False) -> None:
        """Open a menu in the editor: its draft, else its newest saved version, or `version_id`
        when it is one of that menu's versions (m-25142807: picked in «Menú y versión»). What is
        typed is stored first, whoever asks (the browser's «atrás» too), and when it cannot be
        the owner is asked, unless they already said to drop it (`discard`)."""
        async with self:
            if menu_id not in {m.menu_id for m in self.menus} or self.opening:
                return  # arrived over the wire; only menus on screen can be opened
            scope = self._scope_value()
            if scope is None:
                return
            self.opening = True
            mark = self._editor_mark
            _tenant, tenant_id, _email = await self._session()
        if tenant_id is None:
            async with self:
                self.opening = False
                self.pick_pending = ""
            return
        drop = discard is True
        shown = False
        while not shown:
            if not drop and not await self._store_draft():
                async with self:
                    self.opening = False
                    self.pick_pending = ""
                    self.switch_to = self._picked(menu_id, version_id)
                return
            try:
                detail = await asyncio.to_thread(menu_detail, tenant_id, scope, UUID(menu_id))
            except (SQLAlchemyError, MenuNotFound, ValidationError) as exc:
                logger.error("whatsapp menu open failed: %s", type(exc).__name__)
                detail = None
            async with self:
                if mark != self._editor_mark:  # another number: its first menu, not this one
                    self.opening = False
                    self.pick_pending = ""
                    if not self.menu.menu_id and (first := first_menu_id(self._cards)):
                        start_event(WhatsAppMenuState.open_menu(first))
                    return
                if detail is None:
                    self.opening = False
                    self.pick_pending = ""
                    self.banner, self.banner_tone = _MENU_GONE, "warn"
                    return
                if not self.unstored or drop:  # else something was typed during the read
                    shown = True
                    self.opening = False
                    self.banner = ""
                    self._open_detail(detail, version_id if isinstance(version_id, str) else "")

    def _open_detail(self, detail: MenuDetail, version_id: str) -> None:
        """`version_id` over the draft only when it is another than the draft's, and, for a menu
        that was not open, than the newest: picking a menu is picking what is pending in it."""
        same = detail.summary.menu_id == self.menu.menu_id
        if same and (self.autosave_on or self._draft_held):
            self._keep_place(lambda: self._show_detail(detail, load_form=True))
        else:
            self._show_detail(detail, load_form=True)
        newest = self.versions[0].version_id if self.versions else ""
        pending = self._draft_held and not self._draft_locked and not same
        if version_id not in ("", self.editing_version_id, newest if pending else ""):
            self._open_version(version_id)

    def _picked(self, menu_id: str, version_id: str) -> str:
        """The option of «Menú y versión» that opens this."""
        return next(
            (
                option.value
                for group in self.picker.groups
                if group.menu_id == menu_id
                for option in group.options
                if version_id in ("", option.value)
            ),
            "",
        )

    def _open_version(self, version_id: str) -> bool:
        """Load one saved version of the open menu into the editor and the preview
        (option A: what is picked is what is seen). Editing it and saving makes the next
        version; the old one is never changed. The owner stays on the step they were on.
        False when `version_id` is not one of the open menu's versions."""
        payload = self._payloads.get(version_id)
        version = next((v for v in self.versions if v.version_id == version_id), None)
        if payload is None or version is None:
            return False
        try:
            definition = MenuDefinition.model_validate(payload)
        except ValidationError:
            logger.error("whatsapp menu version unreadable: %s", version_id)
            self.banner, self.banner_tone = _MENU_GONE, "warn"
            return False
        # The owner stays where they are: same step, same view («Más opciones» or not).
        kept = (self.guided_step, self.guided_direction, self.flow_ready)
        on_map = self.map_shown
        self._load_definition(definition, version_id)
        self.guided_step, self.guided_direction, self.flow_ready = kept
        if on_map and not self.map_shown:
            self._show_map()
        return True

    # ==================================================================================
    # «Nuevo menú»
    # ==================================================================================

    @rx.event
    def set_new_open(self, value: bool) -> None:
        self.new_open = value
        if value:
            self.new_name = "" if self.menus else "Menú principal"
            self.new_template = TEMPLATE_FAST_FOOD
            self.new_error = ""

    @rx.event
    def set_new_name(self, value: str) -> None:
        self.new_name = value
        self.new_error = ""

    @rx.event
    def set_new_template(self, value: str | list[str]) -> None:
        if value in (TEMPLATE_EMPTY, TEMPLATE_FAST_FOOD, TEMPLATE_TELL):
            self.new_template = str(value)

    @rx.event(background=True)
    async def create_new_menu(self) -> AsyncIterator[rx.event.EventSpec]:
        focus = None
        async with self:
            if self.conflict_latest:  # opening another menu would drop the draft unasked
                focus = self._show_conflict()
        if focus:
            yield focus
            return
        async with self:
            if self.creating:
                return
            problem = validate_menu_name(self.new_name, [m.name for m in self.menus])
            if problem:
                self.new_error = problem
                return
            scope = self._scope_value()
            if scope is None:
                return
            self.creating = True
            name, template, mark = self.new_name, self.new_template, self._editor_mark
        stored = await self._store_draft()  # the new menu takes the editor
        async with self:
            left = mark != self._editor_mark
            if left or not stored:
                self.creating = False
            if left:
                self.new_open = False
            elif not stored and self.conflict_latest:
                focus = self._show_conflict()
            elif not stored:
                self.new_error = FAILED_STAY
        if left:
            yield rx.toast.warning(_LEFT_NOT_CREATED.format(menu=name), duration=_LEFT_TOAST_MS)
        if focus:
            yield focus
        if left or not stored:
            return
        async with self:
            tell = template == TEMPLATE_TELL
            if tell:  # cancelling the proposal leaves the usual starter menu
                template = TEMPLATE_FAST_FOOD
            _tenant, tenant_id, email = await self._session()
            address = await self._profile_address()
        if tenant_id is None:
            async with self:
                self.creating = False
                self.new_error = _NO_SESSION
            return
        try:
            user_id = await asyncio.to_thread(user_id_for, tenant_id, email)
            facts = StarterFacts(business_name=scope.business_name, address=address)
            if template == TEMPLATE_FAST_FOOD:
                try:
                    facts = await asyncio.to_thread(
                        starter_facts, tenant_id, scope, address=address
                    )
                except SQLAlchemyError as exc:  # «Tu marca» unreadable: start with less
                    logger.warning("whatsapp menu starter facts failed: %s", type(exc).__name__)
            detail = await asyncio.to_thread(
                create_menu, tenant_id, scope, name, template, facts=facts, user_id=user_id
            )
        except (IntegrityError, ValueError):
            async with self:
                self.creating = False
                self.new_error = _NAME_TAKEN
            return
        except SQLAlchemyError as exc:
            logger.error("whatsapp menu create failed: %s", type(exc).__name__)
            async with self:
                self.creating = False
                self.new_error = _SAVE_FAILED
            return
        async with self:
            self.creating = False
            self.new_open = False
            self._show_detail(detail, load_form=True)
            if tell:
                self._start_proposal(new=True)
            elif template == TEMPLATE_FAST_FOOD:
                # The optional step at creation: «¿Tienes tu menú en una foto o en tu
                # página?», with «Ahora no» as the way past it — never a blocker.
                self.import_phase = IMPORT_CHOOSE
                self.import_offer = True

    # ==================================================================================
    # Entry section
    # ==================================================================================

    @rx.event
    def set_welcome(self, value: str) -> None:
        self._apply(replace(self._form(), welcome=value))
        self._drop_suggestion(SUGGEST_GREETING)

    @rx.event
    def set_on_first_message(self, value: bool) -> None:
        self._apply(replace(self._form(), on_first_message=bool(value)))

    @rx.event
    def set_start_node(self, value: str) -> None:
        on_map = self.map_shown and self.map_edits and not self.map_plain
        if not on_map or self._edit_draft(SetStart(value)):
            self._apply(replace(self._form(), start_node=value))

    @rx.event
    def set_fallback_node(self, value: str) -> None:
        self._apply(replace(self._form(), fallback_node=value))

    @rx.event
    def add_entry_row(self, table: str) -> None:
        form = self._form()
        target = self.start_node if self.start_node in self.node_ids else ""
        if table == "keywords":
            form = replace(form, keywords=[*form.keywords, KeywordForm(word="", node=target)])
        elif table == "ice_breakers" and len(form.ice_breakers) < MAX_ICE_BREAKERS:
            form = replace(
                form, ice_breakers=[*form.ice_breakers, IceBreakerForm(text="", node=target)]
            )
        elif table == "commands" and len(form.commands) < MAX_COMMANDS:
            form = replace(form, commands=[*form.commands, CommandForm("", "", target)])
        else:
            return
        self._apply(form)

    @rx.event
    def remove_entry_row(self, table: str, index: int) -> None:
        if table not in _ENTRY_TABLES:
            return
        rows = list(getattr(self, table))
        if not 0 <= index < len(rows):
            return
        rows.pop(index)
        if self.map_entry_kind + "s" == table and self._entry_at[0] == index:
            self._entry_at = (-1, ())  # not another row that says the same
        self._apply(replace(self._form(), **{table: rows}))

    @rx.event
    def set_entry_row(self, table: str, index: int, field: str, value: str) -> None:
        if field not in _ENTRY_TABLES.get(table, frozenset()) or not isinstance(value, str):
            return
        rows = list(getattr(self, table))
        if not 0 <= index < len(rows):
            return
        rows[index] = replace(rows[index], **{field: value})
        self._apply(replace(self._form(), **{table: rows}))

    # ==================================================================================
    # Steps
    # ==================================================================================

    @rx.event
    def add_node(self, kind: str) -> Any:
        """«Agregar paso»: loose, and open in the editor."""
        if kind not in KIND_KEYS or not self.map_shown:
            return None
        self._read_switch()
        return self._add_step(kind, None)

    def _lead(self, node_id: str, exit_id: str, value: str) -> bool:
        """«Lleva a» and «Después» beside a map that connects steps: the same action, with its
        message. False without that map, or when the ids do not name them (a step or an
        option with a repeated id): the caller, which knows the row, writes the field."""
        if not (self.map_shown and self.map_edits) or self.map_plain:
            return False
        step_id = node_id.strip()
        if [n.node_id.strip() for n in self.nodes].count(step_id) != 1:
            return False
        done = value in ("", NONE_VALUE)
        action = Disconnect(step_id, exit_id) if done else Connect(step_id, exit_id, value.strip())
        return self._edit_draft(action) is None

    @rx.event
    def set_node_field(self, field: str, value: str) -> None:
        index = self.selected_node
        if field not in _NODE_FIELDS or not isinstance(value, str):
            return
        if not 0 <= index < len(self.nodes):
            return
        if field in EXIT_FIELDS and self._lead(self.nodes[index].node_id, field, value):
            return
        form = self._form()
        nodes = list(form.nodes)
        nodes[index] = replace(nodes[index], **{field: value})
        self._apply(replace(form, nodes=nodes))

    @rx.event
    def step_field_left(self, field: str) -> None:
        """The cursor left a field of the step just added."""
        if self.map_editing != self._new_step or not self._new_step or field in self._new_left:
            return
        self._new_left = (*self._new_left, str(field))
        if self._hushed:
            self._apply(self._form(), edited=False)

    @rx.event
    def step_option_left(self, option: int, field: str) -> None:
        self.step_field_left(option_field(int(option), field))

    @rx.event
    def set_node_kind(self, kind: str) -> None:
        index = self.selected_node
        if kind not in KIND_KEYS or not 0 <= index < len(self.nodes):
            return
        nodes = list(self.nodes)
        nodes[index] = change_kind(nodes[index], kind)
        self._apply(replace(self._form(), nodes=nodes))

    def _replace_options(self, options: list) -> None:
        index = self.selected_node
        nodes = list(self.nodes)
        nodes[index] = replace(nodes[index], options=options)
        self._apply(replace(self._form(), nodes=nodes))

    @rx.event
    def add_option(self) -> None:
        index = self.selected_node
        if not 0 <= index < len(self.nodes) or self.options_full:
            return
        node = self.nodes[index]
        self._replace_options([*node.options, new_option(node)])

    @rx.event
    def remove_option(self, option: int) -> None:
        index = self.selected_node
        if not 0 <= index < len(self.nodes):
            return
        options = list(self.nodes[index].options)
        if not 0 <= option < len(options):
            return
        options.pop(option)
        self._replace_options(options)

    @rx.event
    def move_option(self, option: int, delta: int) -> None:
        index = self.selected_node
        if not 0 <= index < len(self.nodes):
            return
        options = list(self.nodes[index].options)
        target = option + delta
        if not (0 <= option < len(options) and 0 <= target < len(options)):
            return
        options[option], options[target] = options[target], options[option]
        self._replace_options(options)

    @rx.event
    def set_option_field(self, option: int, field: str, value: str) -> None:
        index = self.selected_node
        if field not in _OPTION_FIELDS or not isinstance(value, str):
            return
        if not 0 <= index < len(self.nodes):
            return
        options = list(self.nodes[index].options)
        if not 0 <= option < len(options):
            return
        if field == "next" and self._lead(
            self.nodes[index].node_id, options[option].option_id.strip(), value
        ):
            return
        options[option] = replace(options[option], **{field: value})
        self._replace_options(options)

    # ==================================================================================
    # The menu in four steps (m-24848536)
    # ==================================================================================

    def _flow_params(self) -> dict:
        try:
            return self.router.url.query_parameters
        except Exception:  # noqa: BLE001 — no router in offline tests
            return {}

    @staticmethod
    def _menu_address(params: dict) -> bool:
        return bool(flow_param(params, "menu", GUIDED_STEPS) or flow_param(params, MAP_FLOW, 2))

    def _restore_flow_step(self) -> None:
        old = self.guided_step
        self._just_moved = self._just_moved and self.map_shown  # the map clears its own
        params = self._flow_params()
        wanted = uuid_param(params, "objeto")
        if wanted and wanted != self.menu.menu_id:
            self._just_moved = False  # another menu was opened: that address is not a late one
            return
        requested = flow_param(params, "menu", GUIDED_STEPS)
        if map_step := flow_param(params, MAP_FLOW, 2):
            self._restore_map(map_step)
            self.flow_ready = self.map_shown
            return
        if params.get("flujo") == "formulario":  # over the map, which stays behind it
            self.flow_ready = False
            return
        back = self._map_left_to(params)
        if requested:
            g = self.guided
            self.guided_step = (
                requested
                if self.resume_pending or back
                else guard_step(
                    requested,
                    [
                        bool(g.greeting.strip()) and not g.greeting_issue,
                        not g.buttons_issue,
                        not g.products_issue,
                        True,
                    ],
                )
            )
            self.resume_pending = False
        elif not params.get("flujo"):
            self.guided_step = 1
        self.guided_direction = step_direction(old, self.guided_step, self.guided_direction)
        self.flow_ready = bool(requested) and self.has_menu

    @rx.event
    def restore_flow(self) -> rx.event.EventSpec | None:
        """Restore only a loaded number's menu; never save or publish from history."""
        params = self._flow_params()
        late = self._just_moved and dict(params) == dict(self._moved_from)
        on_map = self.map_shown and params.get("flujo") != MAP_FLOW
        if late or (on_map and self.flow_ready):
            # One «atrás» restores twice, each after its own read, and lowers `flow_ready`
            # first (`prepare_flow_address`). A button moved in between, before or after the
            # second lowering: this late one must not undo it, and its address is due.
            self.flow_ready = True
            return None
        if self._map_leaving and not self.map_shown and params.get("flujo") == MAP_FLOW:
            # Two «atrás» in a row, the panel's and then the map's: this is the address between
            # them. The one that lands next is where the button led.
            return None
        wanted = uuid_param(params, "objeto")
        if self._menu_address(params) and wanted:
            if wanted not in {menu.menu_id for menu in self.menus}:
                self.flow_ready = False
                return None
            if wanted != self.menu.menu_id:
                return WhatsAppMenuState.open_menu(wanted)
        old, panel, map_was = self.guided_step, self.map_panel, self.map_shown
        from_preview = map_was and self.back_is_preview
        self._restore_flow_step()
        if from_preview and not self.map_shown:
            return SHOW_PREVIEW
        if panel and self.map_shown and not self.map_panel:
            return self._focus_opener()  # the panel that had the focus is gone
        left = map_was and not self.map_shown
        return self._guided_settle() if left or self.guided_step != old else None

    @rx.var
    def resume_href(self) -> str:
        # m-25017861: the menu lives in «Ajustes de chats › WhatsApp».
        return with_query(
            SETTINGS_WHATSAPP_ROUTE,
            cuenta=self.loaded_for,
            flujo="menu",
            paso=str(self.guided_step),
            objeto=self.menu.menu_id,
        )

    @rx.event
    def guided_go(self, step: int) -> rx.event.EventSpec | None:
        if self.saving or self.publishing:
            return None
        if isinstance(step, int) and 1 <= step <= GUIDED_STEPS:
            self.guided_direction = step_direction(self.guided_step, step, self.guided_direction)
            self.guided_step = step
            self._moved()
            self.flow_ready = True
            self._map_leaving = False
            self._store_soon()
            return self._guided_settle()
        return None

    def _guided_settle(self) -> rx.event.EventSpec:
        # Animate the existing panel, never key/remount the native editor or preview.
        return rx.call_script(
            step_settle_script()
            + "window.requestAnimationFrame(() => window.requestAnimationFrame(() => {"
            "if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;"
            "const panel=document.querySelector('.q-menu-guided-panel');if(!panel)return;"
            "const style=getComputedStyle(panel);"
            "const raw=style.getPropertyValue('--q-dur-slow').trim();"
            "const duration=(parseFloat(raw)||380)*(raw.endsWith('ms')?1:raw.endsWith('s')?1000:1);"
            "const x=panel.dataset.dir==='back'?-18:18;"
            "panel.getAnimations().forEach(a=>a.cancel());"
            "panel.animate([{transform:'translateX('+x+'px)'},{transform:'none'}],"
            "{duration,"
            "easing:style.getPropertyValue('--q-ease').trim()||'ease',fill:'both'});"
            "}));"
        )

    @rx.event
    def guided_next(self) -> rx.event.EventSpec | None:
        return self.guided_go(min(GUIDED_STEPS, self.guided_step + 1))

    @rx.event
    def guided_back(self) -> rx.event.EventSpec | None:
        return self.guided_go(max(1, self.guided_step - 1))

    @rx.event
    def set_publish_confirm_open(self, value: bool) -> None:
        self.publish_confirm_open = bool(value) and self.can_publish

    @rx.event
    def guided_primary(self) -> rx.event.EventSpec | None:
        if self.guided_step < GUIDED_STEPS:
            return self.guided_next()
        self.set_publish_confirm_open(True)
        return None

    @rx.event
    def save_for_later(self) -> rx.event.EventSpec | None:
        """Keep the session draft, including incomplete answers, without publishing."""
        if self.saving or self.publishing:
            return None
        self.resume_pending = True
        self.flow_ready = False
        self.publish_confirm_open = False
        self._store_soon()
        return rx.redirect("/")

    @rx.event
    def leave_guided(self) -> rx.event.EventSpec | None:
        if self.saving or self.publishing:
            return None
        self.flow_ready = False
        self.publish_confirm_open = False
        self._store_soon()
        # m-25017861: the guided steps hang from «Ajustes de chats» now.
        return rx.redirect(CHAT_SETTINGS_ROUTE)

    @rx.event
    def set_guided_greeting(self, value: str) -> None:
        if isinstance(value, str):
            self._apply(guided_set_greeting(self._form(), value))
            self._drop_suggestion(SUGGEST_GREETING)  # §5: «Deshacer» lasts until they type

    @rx.event
    def set_guided_question(self, value: str) -> None:
        if isinstance(value, str):
            self._apply(guided_set_question(self._form(), value))

    @rx.event
    def set_guided_button_label(self, button: int, value: str) -> None:
        if isinstance(button, int) and isinstance(value, str):
            self._apply(guided_set_button_label(self._form(), button, value))

    @rx.event
    def set_guided_button_action(self, button: int, action: str) -> None:
        if isinstance(button, int) and isinstance(action, str):
            self._apply(guided_set_button_action(self._form(), button, action))

    @rx.event
    def set_guided_button_text(self, button: int, value: str) -> None:
        if isinstance(button, int) and isinstance(value, str):
            self._apply(guided_set_button_text(self._form(), button, value))

    @rx.event
    def add_guided_button(self) -> None:
        self._apply(guided_add_button(self._form()))

    @rx.event
    def remove_guided_button(self, button: int) -> None:
        if isinstance(button, int):
            self._apply(guided_remove_button(self._form(), button))

    @rx.event
    def use_guided_buttons(self) -> None:
        self._apply(guided_use_buttons(self._form()))

    @rx.event
    def set_guided_products_intro(self, value: str) -> None:
        if isinstance(value, str):
            self._apply(guided_set_products_intro(self._form(), value))

    @rx.event
    def set_guided_address(self, choice: str) -> None:
        if isinstance(choice, str):
            self._apply(guided_set_address(self._form(), choice))

    @rx.event
    def set_guided_address_prompt(self, value: str) -> None:
        if isinstance(value, str):
            self._apply(guided_set_address_prompt(self._form(), value))

    # -- step 2: the answers (m-24936836) -------------------------------------------------

    def _answer_index(self, index: int) -> bool:
        return isinstance(index, int) and 0 <= index < self.answers.count

    @rx.event
    def open_answer_panel(self, index: int) -> None:
        if self._answer_index(index):
            self.answer_open = index
            self.answer_from_gaps = False
            self.answer_confirm_remove = False
            self.answer_suggest = NO_SUGGESTION

    @rx.event
    def close_answer_panel(self) -> None:
        """«Listo» / «Volver a tus respuestas»: what was typed is already in the menu."""
        self._store_soon()
        self._drop_answer_suggestions()
        self.answer_open = -1
        self.answer_from_gaps = False
        self.answer_confirm_remove = False

    @rx.event
    def finish_answer(self) -> None:
        """«Listo»: also the owner's check of a proposed answer (m-25414545)."""
        done = self.open_answer.option_id
        if done in self.review_answers:
            self.review_answers = {k: v for k, v in self.review_answers.items() if k != done}
            self.answers = with_review_notes(self.answers, self.review_answers)
        self.close_answer_panel()

    @rx.event
    def set_answer_panel_open(self, value: bool) -> None:
        if not value:
            self.close_answer_panel()

    @rx.event
    def set_answer_label(self, value: str) -> None:
        if isinstance(value, str) and self._answer_index(self.answer_open):
            # It may rename the answer's step too: two fields, still one run of typing.
            group = f"label:{self._answer_ids()[self.answer_open][0]}"
            self._apply(answer_set_label(self._form(), self.answer_open, value), group=group)

    @rx.event
    def set_answer_text(self, value: str) -> None:
        if isinstance(value, str) and self._answer_index(self.answer_open):
            key = self._answer_key(self.answer_open)
            self._apply(answer_set_text(self._form(), self.answer_open, value))
            self._drop_suggestion(key)

    # -- «Mejorar mi texto» / «Escribirlo por mí» (m-24936838) -----------------------------
    # Assisted, never autonomous: the proposal only replaces the field on screen; it is
    # saved or published by the owner's own «Guardar» / «Publicar», like anything typed.

    def _answer_key(self, index: int) -> str:
        answers = read_answers(self._form())
        return f"{SUGGEST_ANSWER}:{answers[index].option_id}" if 0 <= index < len(answers) else ""

    def _drop_suggestion(self, key: str) -> None:
        if not key:
            return
        self._suggest_undo = {k: v for k, v in self._suggest_undo.items() if k != key}
        self._suggest_last = {k: v for k, v in self._suggest_last.items() if k != key}
        if key == SUGGEST_GREETING:
            self.greeting_suggest = NO_SUGGESTION
        else:
            self.answer_suggest = NO_SUGGESTION

    def _drop_answer_suggestions(self) -> None:
        prefix = SUGGEST_ANSWER + ":"
        self._suggest_undo = {
            k: v for k, v in self._suggest_undo.items() if not k.startswith(prefix)
        }
        self._suggest_last = {
            k: v for k, v in self._suggest_last.items() if not k.startswith(prefix)
        }
        self.answer_suggest = NO_SUGGESTION

    def _drop_all_suggestions(self) -> None:
        self._suggest_undo = {}
        self._suggest_last = {}
        self.greeting_suggest = self.answer_suggest = NO_SUGGESTION
        self.suggest_notice = ""
        # `suggest_busy` stays: a call in flight still holds it until it settles (one
        # paid call at a time); its result is discarded by the epoch.
        self._suggest_epoch = fresh_mark()

    def _settle(self, epoch: int) -> bool:
        """Free the one-at-a-time slot; True when the result still belongs on screen."""
        self.suggest_busy = ""
        self.suggest_writing = ""
        return epoch == self._suggest_epoch

    def _set_suggest_view(self, kind: str, view: SuggestVM) -> None:
        if kind == SUGGEST_GREETING:
            self.greeting_suggest = view
        else:
            self.answer_suggest = view

    def _field_now(self, kind: str, key: str) -> str | None:
        """The field's text now, or None when it is no longer on screen (another answer's
        panel, or the answer is gone)."""
        if kind == SUGGEST_GREETING:
            return self.welcome
        if not self._answer_index(self.answer_open) or self._answer_key(self.answer_open) != key:
            return None
        return self.open_answer.text

    def _put_field(self, kind: str, text: str) -> None:
        self._undo_key = ""  # its own change, never merged with the owner's typing
        if kind == SUGGEST_GREETING:
            self._apply(guided_set_greeting(self._form(), text))
        else:
            self._apply(answer_set_text(self._form(), self.answer_open, text))
        self._undo_key = ""

    async def _suggest(self, kind: str, *, again: bool) -> None:
        """Ask Claude for the field's text (`suggest_text`, seconds: off-thread) with only
        the facts on screen, and put the proposal in the field. The field is read-only
        while it writes; if it changed anyway (the advanced editor), the newer words win."""
        async with self:
            if self.suggest_busy:
                return
            scope = self._scope_value()
            if scope is None:
                return
            if kind == SUGGEST_GREETING:
                key, index, name, current = SUGGEST_GREETING, -1, "", self.welcome
            else:
                index = self.answer_open
                if not self._answer_index(index) or not self.open_answer.text_editable:
                    return
                key, name, current = (
                    self._answer_key(index),
                    self.open_answer.label.strip(),
                    self.open_answer.text,
                )
                if not name:
                    self.answer_suggest = replace(NO_SUGGESTION, error=_SUGGEST_NEEDS_NAME)
                    return
            previous = self._suggest_last.get(key, "") if again else ""
            if previous and previous != current:
                previous = ""
            answers = [*self.answers.buttons, *self.answers.rows]
            label = suggest_label(current)
            self._set_suggest_view(kind, NO_SUGGESTION)
            self.suggest_notice = ""
            self.suggest_busy = kind
            self.suggest_writing = suggest_writing_line()
            epoch = self._suggest_epoch
            _tenant, tenant_id, _email = await self._session()
            address = await self._profile_address()
        if tenant_id is None:
            async with self:
                if self._settle(epoch):
                    self._set_suggest_view(kind, replace(NO_SUGGESTION, error=_NO_SESSION))
            return
        try:
            known = await asyncio.to_thread(starter_facts, tenant_id, scope, address=address)
        except Exception as exc:  # noqa: BLE001 — «Tu marca» unreadable: write with less
            logger.warning("whatsapp suggestion facts failed: %s", type(exc).__name__)
            known = StarterFacts(business_name=scope.business_name, address=address)
        facts, others = suggest_context(known, answers, exclude_index=index)
        if not suggest_has_input(current, facts):
            async with self:
                if self._settle(epoch):
                    self._set_suggest_view(kind, replace(NO_SUGGESTION, error=SUGGEST_NO_DATA))
            return
        data = SuggestInput(
            kind=kind,
            answer_name=name,
            current_text=current,
            facts=facts,
            other_answers=others,
            previous_text=previous,
        )
        try:
            proposal: SuggestProposal = await asyncio.to_thread(
                suggest_text, tenant_id, scope.brand_id, data
            )
        except Exception as exc:  # noqa: BLE001 — no key, a refusal, the network: say so
            # Only the type: never the model's output nor the owner's text.
            logger.warning("whatsapp suggestion failed: %s", type(exc).__name__)
            async with self:
                if self._settle(epoch) and self._field_now(kind, key) is not None:
                    self._set_suggest_view(kind, replace(NO_SUGGESTION, error=SUGGEST_FAILED))
            return
        async with self:
            if not self._settle(epoch):
                return  # another menu, version or number is on screen now
            now = self._field_now(kind, key)
            if now is None:
                return  # the owner moved to another answer: nothing to put anywhere
            if now != current:
                stale = SUGGEST_STALE.format(label=label)
                self._set_suggest_view(kind, replace(NO_SUGGESTION, error=stale))
                return
            undo = dict(self._suggest_undo)
            undo.setdefault(key, current)  # «Otra versión» keeps the owner's own text
            self._suggest_undo = undo
            self._suggest_last = {**self._suggest_last, key: proposal.text}
            self._put_field(kind, proposal.text)
            self._set_suggest_view(
                kind,
                suggest_proposal_vm(proposal.missing, proposal.warnings, proposal.neutral_voice),
            )

    def _undo(self, kind: str) -> None:
        key = SUGGEST_GREETING if kind == SUGGEST_GREETING else self._answer_key(self.answer_open)
        if self.suggest_busy or not key or key not in self._suggest_undo:
            return
        before = self._suggest_undo[key]
        self._put_field(kind, before)
        self._drop_suggestion(key)

    @rx.event(background=True)
    async def suggest_greeting(self) -> None:
        """«Mejorar mi texto» / «Escribirlo por mí» on step 1's greeting."""
        await self._suggest(SUGGEST_GREETING, again=False)

    @rx.event(background=True)
    async def suggest_greeting_again(self) -> None:
        """«Otra versión»: a different proposal, with the same facts."""
        await self._suggest(SUGGEST_GREETING, again=True)

    @rx.event
    def undo_greeting_suggestion(self) -> None:
        self._undo(SUGGEST_GREETING)

    @rx.event(background=True)
    async def suggest_answer(self) -> None:
        """The same on the text of the answer whose panel is open (step 2)."""
        await self._suggest(SUGGEST_ANSWER, again=False)

    @rx.event(background=True)
    async def suggest_answer_again(self) -> None:
        await self._suggest(SUGGEST_ANSWER, again=True)

    @rx.event
    def undo_answer_suggestion(self) -> None:
        self._undo(SUGGEST_ANSWER)

    @rx.event
    def ask_remove_answer(self) -> None:
        self.answer_confirm_remove = self._answer_index(self.answer_open)

    @rx.event
    def keep_answer(self) -> None:
        self.answer_confirm_remove = False

    @rx.event
    def remove_answer(self) -> None:
        if self.answer_confirm_remove and self._answer_index(self.answer_open):
            index = self.answer_open
            self.answer_open = -1
            self.answer_confirm_remove = False
            self._apply(answers_remove(self._form(), index))

    # -- ordering the answers (m-24955644): ONE way of moving, three ways in --------------

    def _answer_ids(self) -> list[tuple[str, str]]:
        """(option id, label) in the one ordered list, as on screen."""
        rows = sorted([*self.answers.buttons, *self.answers.rows], key=lambda a: a.index)
        return [(a.option_id, a.label) for a in rows]

    def _move_answer(self, option_id: str, to: int) -> bool:
        """Drag, keyboard and «⋯» all end here: `option_id` to 0-based `to` in the
        DRAFT's own order (never what the browser shows mid-drag). A stale id or an index
        out of range (the list changed meanwhile) is refused, never a crash. The draft is
        marked dirty as «Subir/Bajar» did, and the open answer follows its answer."""
        ids = [oid for oid, _label in self._answer_ids()]
        if not isinstance(option_id, str) or option_id not in ids:
            return False
        if not isinstance(to, int) or not 0 <= to < len(ids):
            return False
        index = ids.index(option_id)
        if index == to or self.saving or self.publishing:
            return False
        open_id = ids[self.answer_open] if 0 <= self.answer_open < len(ids) else ""
        self._moving_answer = True
        try:
            self._apply(answers_move_to(self._form(), index, to))
        finally:
            self._moving_answer = False
        after_ids = [oid for oid, _label in self._answer_ids()]
        if open_id in after_ids:
            self.answer_open = after_ids.index(open_id)
        return True

    def _settle_move(
        self, option_id: str, before: list[tuple[str, str]]
    ) -> rx.event.EventSpec | None:
        """After a finished move (a drop, «⋯», the keyboard's drop): the screen reader
        hears the place; ONLY when the two buttons changed, a toast says who is a button
        now and who went to «Más preguntas», with «Deshacer» of that move."""
        self._undo_key = ""  # the move is closed: nothing merges into it
        after = self._answer_ids()
        index = next((i for i, (oid, _l) in enumerate(after) if oid == option_id), -1)
        label = dict(after).get(option_id, "")
        place = answer_place_text(label, index, len(after)) if index >= 0 else ""
        swap = button_swap(before, after)
        if swap is None:
            self.answers_announce = place
            return None
        note = button_swap_text(*swap)
        self.answers_announce = f"{place}. {note}"
        if self.map_shown and self._told_by_toast():
            return self._replace_notice(note, undo=True)
        return self._undo_toast(note)

    @rx.event
    def move_answer_to(self, option_id: str, to: int) -> Any:
        """«⋯» → «Subir» / «Bajar» / «Mover al principio»."""
        self.answer_lifted = ""
        before = self._answer_ids()
        target = int(to) if isinstance(to, int | float) else -1
        self._undo_key = ""
        if not self._move_answer(option_id, target):
            return None
        return self._settle_move(option_id, before)

    @rx.event
    def pick_answer(self, option_id: str) -> None:
        """`assets/rank-drag.js` lifted this row (`dragstart`)."""
        self._answer_dragging = option_id

    @rx.event
    def drop_answer(self, target_id: str) -> Any:
        """…and released it over `target_id`'s place (`drop`). The drag script only
        animates: the move is computed here on the draft's order."""
        source, self._answer_dragging = self._answer_dragging, ""
        ids = [oid for oid, _label in self._answer_ids()]
        if not source or target_id not in ids or source == target_id:
            return None
        self.answer_lifted = ""
        before = self._answer_ids()
        self._undo_key = ""
        if not self._move_answer(source, ids.index(target_id)):
            return None
        return self._settle_move(source, before)

    @rx.event
    def answer_key(self, option_id: str, key: str) -> list[rx.event.EventSpec] | None:
        """The handle's keyboard, as in «Ordenar tu menú»: Espacio or Enter lifts and
        drops, ↑/↓ move while lifted, Escape puts the draft back as it was."""
        ids = [oid for oid, _label in self._answer_ids()]
        if option_id not in ids:
            return None
        index = ids.index(option_id)
        label = dict(self._answer_ids()).get(option_id, "")
        focus = rx.call_script(_focus_handle_script(option_id))
        if key in (" ", "Spacebar", "Enter"):
            if self.answer_lifted != option_id:
                self.answer_lifted = option_id
                self._lift_form = self._form()
                self._lift_dirty = self.dirty
                self._lift_order = self._answer_ids()
                self._undo_key = ""
                self.answers_announce = answers_lifted_text(label, index, len(ids))
                return None
            # dropped: one toast at most, against the order before the lift
            self.answer_lifted = ""
            toast = self._settle_move(option_id, list(self._lift_order))
            self._lift_form = None
            self._lift_order = []
            return [focus, toast] if toast is not None else [focus]
        if self.answer_lifted != option_id:
            return None
        if key == "Escape":
            if self.saving or self.publishing:
                return None
            # only the ORDER goes back (the same move handler), never a whole-draft
            # snapshot: any other edit since the lift already ended the lift
            start = [oid for oid, _l in self._lift_order]
            if option_id in start:
                self._move_answer(option_id, start.index(option_id))
            if self._lift_form is not None and self._form() == self._lift_form:
                self.dirty = self._lift_dirty
                if not self.dirty:
                    self._draft_undone()
            self.answer_lifted = ""
            self._lift_form = None
            self._lift_order = []
            self.answers_announce = f"Listo, no cambiamos nada: «{label}» volvió a su lugar."
            return [focus]
        step = {"ArrowUp": -1, "ArrowDown": 1}.get(key)
        if step is None or not self._move_answer(option_id, index + step):
            return None
        after = self._answer_ids()
        self.answers_announce = answer_place_text(label, index + step, len(after))
        return [focus]

    def _forget_answer_moves(self) -> None:
        """A save or a publish stored the order on screen: a keyboard lift ends — its
        Escape would otherwise bring back an order the database no longer has while the
        screen says «guardado». Typing after it is a new change."""
        self._undo_key = ""
        self.answer_lifted = ""
        self._lift_form = None
        self._lift_order = []

    @rx.event
    def toggle_add_answer(self) -> None:
        self.add_open = not self.add_open and not self.answers.full

    @rx.event
    def add_answer(self, key: str) -> None:
        """A suggestion, «Ver menú y pedir» back, or «Escribir la mía»: then its panel."""
        if not isinstance(key, str) or self.answers.full:
            return
        form, index = answers_add(self._form(), key)
        if index < 0:
            return
        self.add_open = False
        self._apply(form)
        self.answer_open = index
        self.answer_confirm_remove = False

    # -- «Cargar desde una foto o mi página» (m-24936840) --------------------------------
    # Assisted, never autonomous: the read only PROPOSES; «Usar» puts one fact into the
    # form on screen (saved by the owner's own «Guardar» / «Publicar»). The only write is
    # «Agregar los marcados a la Galería», and only on that button.

    def _discard_staged(self) -> None:
        path, self._import_staged = self._import_staged, ""
        if path:
            with contextlib.suppress(OSError):
                os.unlink(path)

    def _drop_import(self) -> None:
        """Close the import and forget its proposal. A read in flight keeps the slot
        (`suggest_busy`) until it settles; its result is discarded by the epoch."""
        self.import_phase = ""
        self.import_offer = False
        self.import_kind = ""
        self.import_url_error = self.import_error = self.import_add_error = ""
        self.import_slow = False
        self.import_review = EMPTY_IMPORT
        self.import_editing = -1
        self.import_category_editing = -1
        self._import_facts = []
        self._import_products = []
        self._import_warnings = []
        self._import_label = ""
        self._import_added = []
        self._import_currency = ""
        self._import_epoch = fresh_mark()
        self._drop_proposal()
        if not self.import_adding:
            self._discard_staged()

    def _refresh_import(self) -> None:
        """The review re-read off the form: each preview is the answer's text after «Usar»."""
        if self.import_phase not in _PRODUCT_PHASES:
            return
        self.import_review = import_view(
            self._form(),
            kind=self.import_kind,
            label=self._import_label,
            warnings=self._import_warnings,
            facts=self._import_facts,
            products=self._import_products,
            catalog=self._catalog,
            editing=self.import_editing,
            added=self._import_added,
            own_currency=self._import_currency,
            category_editing=self.import_category_editing,
        )
        if self.import_phase == PRODUCTS and self.import_review.checked_line:
            r = self.import_review  # nothing came ticked here
            line = CHECKED.format(n=r.checked_count, total=len(r.new_products))
            self.import_review = replace(r, checked_line=line)

    @rx.event
    def open_import(self) -> None:
        """«Cargar desde una foto o mi página» (step 2): the same chooser, any time."""
        if not self.has_menu:
            return
        self._drop_import()
        self.import_phase = IMPORT_CHOOSE

    @rx.event
    def close_import(self) -> None:
        """«Ahora no», «Cancelar», «Seguir sin la foto», «Volver a tus respuestas»: the menu
        keeps only what was already used."""
        self._drop_import()

    @rx.event
    def finish_import(self) -> rx.event.EventSpec | None:
        """«Volver a tus respuestas» from the review: step 2, where the used facts now
        read in their answers."""
        self._drop_import()
        if not self.map_shown and self.guided_step != 2:
            return self.guided_go(2)
        return None

    @rx.event
    def import_file_rejected(self, rejected: list[dict[str, Any]]) -> None:
        """The picker refused the file (its type or its size) before it was sent."""
        if self.import_phase == IMPORT_PHOTO:
            self.import_kind, self.import_error = "image", IMPORT_REJECTED
            self.import_phase = IMPORT_FAILED_PHASE

    @rx.event
    def set_import_open(self, value: bool) -> None:
        """A tap outside or Escape. While reading or reviewing it is ignored — that work
        is lost only through the explicit «Cancelar» / «Volver a tus respuestas»."""
        if self.proposing:
            return
        if not value and self.import_phase not in (IMPORT_READING, IMPORT_REVIEW):
            self._drop_import()

    @rx.event
    def choose_import_source(self, source: str) -> rx.event.EventSpec | None:
        chooser = LIST if self.proposing else IMPORT_CHOOSE
        # «Subir una foto», when the page could not be read.
        page_failed = self.proposing and not self.propose_failure
        page_failed = page_failed and self.import_phase == IMPORT_FAILED_PHASE
        if source not in (IMPORT_PHOTO, IMPORT_PAGE):
            return None
        if self.import_phase != chooser and not page_failed:
            return None
        self.import_phase = source
        self.import_url_error = self.import_error = ""
        return _focus(PROPOSE_HEADING_ID)

    @rx.event
    def import_back(self) -> rx.event.EventSpec | None:
        """«Atrás» from a source → the chooser; «Probar otra foto» from a failure → the
        same source again."""
        if self.import_phase in (IMPORT_PHOTO, IMPORT_PAGE):
            self.import_phase = LIST if self.proposing else IMPORT_CHOOSE
            if self.proposing:
                self._forget_source()
        elif self.import_phase in (IMPORT_FAILED_PHASE, IMPORT_EMPTY_PHASE):
            self.import_phase = IMPORT_PAGE if self.import_kind == "url" else IMPORT_PHOTO
            self.import_error = self.propose_failure = ""
        else:
            return None
        return _focus(PROPOSE_HEADING_ID)

    @rx.event
    def set_import_url(self, value: str) -> None:
        if isinstance(value, str):
            self.import_url = value[:2048]
            self.import_url_error = ""

    @rx.event
    async def handle_import_upload(self, files: list[rx.UploadFile]) -> rx.event.EventSpec | None:
        """FOREGROUND (uploads cannot be background handlers): park the bytes in a private
        temp file — never in the state, never in the served upload folder — then hand the
        reading to the background `read_import_file`."""
        if not files or self.suggest_busy or self.import_phase != IMPORT_PHOTO:
            return None
        upload = files[0]
        size = getattr(upload, "size", None)
        too_big = isinstance(size, int) and size > IMPORT_MAX_BYTES
        data = b""
        if not too_big:
            try:
                # The picker's 10 MB cap is the browser's; a crafted POST is cut here,
                # never read whole into memory.
                data = await upload.read(IMPORT_MAX_BYTES + 1)
            except Exception:  # noqa: BLE001 — any read failure is the same message
                self.import_kind, self.import_error = "image", IMPORT_UPLOAD_FAILED
                self.import_phase = IMPORT_FAILED_PHASE
                return None
        if too_big or len(data) > IMPORT_MAX_BYTES:
            self.import_kind, self.import_error = "image", IMPORT_TOO_BIG
            self.import_phase = IMPORT_FAILED_PHASE
            return None
        name = safe_upload_name(upload.name or "menu")
        self._discard_staged()
        handle, path = tempfile.mkstemp(prefix="qualify-menu-import-")
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        self._import_staged = path
        self._import_label = name
        self.import_kind = "pdf" if name.lower().endswith(".pdf") else "image"
        if self.proposing:
            self._propose_source = {"id": hashlib.sha256(data).hexdigest(), "name": name}
            self._propose_asked = True
            # The file waits for «Intentar otra vez»; a closed tab never says it will not come.
            # shortcut: a server restarted before this leaves it in its temp folder.
            forget = partial(Path(path).unlink, missing_ok=True)
            asyncio.get_running_loop().call_later(STAGED_TTL_S, forget)
            return WhatsAppMenuState.build_proposal()
        return WhatsAppMenuState.read_import_file()

    @rx.event(background=True)
    async def read_import_file(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            path, name = self._import_staged, self._import_label
            self._import_staged = ""
        if not path:
            return

        def load() -> ImportSource:
            try:
                with open(path, "rb") as staged:
                    return ImportSource(filename=name, data=staged.read())
            finally:
                with contextlib.suppress(OSError):
                    os.unlink(path)

        try:
            shown = await self._run_import(load, IMPORT_PHOTO)
        finally:
            # `load` unlinks the file; when the read never started (cancelled, or the
            # slot was taken) nobody did.
            with contextlib.suppress(OSError):
                os.unlink(path)
        if shown:
            yield _focus_review()

    @rx.event(background=True)
    async def submit_import_url(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Leer mi página»."""
        async with self:
            url = self.import_url.strip()
            if self.import_phase == IMPORT_PAGE and not url:
                self.import_url_error = IMPORT_PAGE_NEEDS_LINK
                return
            proposing = self.proposing and self.import_phase == IMPORT_PAGE
            if proposing and not self.suggest_busy:
                self._discard_staged()
                self.import_kind, self._import_label = "url", url
                self._propose_source = {"id": url, "url": url}
                self._propose_asked = True
        if proposing:
            if await self._run_proposal():
                yield _focus(PROPOSE_HEADING_ID)
            return
        if await self._run_import(lambda: ImportSource(url=url), IMPORT_PAGE):
            yield _focus_review()

    async def _run_import(self, load: Any, phase: str) -> bool:
        """Read the source off-thread (`import_menu_facts`, seconds and paid) under the
        one-at-a-time slot, then show the review — or the reason it could not. True when
        the review is on screen."""
        async with self:
            if self.suggest_busy or self.import_phase != phase:
                return False
            self.suggest_busy = SUGGEST_IMPORT
            self.import_phase = IMPORT_READING
            self.import_slow = False
            self.import_error = ""
            if phase == IMPORT_PAGE:
                self.import_kind = "url"
            elif self.import_kind not in ("image", "pdf"):
                self.import_kind = "image"
            epoch, ticket = self._suggest_epoch, self._import_epoch
            _tenant, tenant_id, _email = await self._session()
            scope = self._scope_value()
        brand_id = scope.brand_id if scope is not None else None

        def read() -> tuple[ImportProposal, str]:
            # m-24955649: the read is booked to this business in the consumption ledger.
            proposal = import_menu_facts(load(), tenant_id=tenant_id, brand_id=brand_id)
            # A price without its currency (a bare «$») is saved in the business's own:
            # the review says so before anything is added (tenant door, under RLS).
            own = ""
            bare = any(
                p.price_amount is not None and not p.price_currency for p in proposal.products
            )
            if bare and tenant_id is not None:
                try:
                    own = business_currency(tenant_id)
                except Exception as exc:  # noqa: BLE001 — show the amount alone
                    logger.warning("whatsapp menu import currency: %s", type(exc).__name__)
            return proposal, own

        def current() -> bool:
            return epoch == self._suggest_epoch and ticket == self._import_epoch

        task = asyncio.ensure_future(asyncio.to_thread(read))
        done, _pending = await asyncio.wait({task}, timeout=IMPORT_SLOW_AFTER)
        if not done:
            async with self:
                if current():
                    self.import_slow = True
        error, empty = "", False
        proposal: ImportProposal | None = None
        own_currency = ""
        try:
            proposal, own_currency = await task
        except SourceUnsupported as exc:
            error = str(exc) or IMPORT_FAILED  # a Spanish reason for the owner
        except NothingFound:
            empty = True
        except Exception as exc:  # noqa: BLE001 — no key, a refusal, the network, the budget
            # Only the type: never the model's output nor the owner's file.
            logger.warning("whatsapp menu import failed: %s", type(exc).__name__)
            error = IMPORT_FAILED
        async with self:
            still = self._settle(epoch) and ticket == self._import_epoch
            if not still:
                return False  # cancelled, or another menu / version / number is on screen
            self.import_slow = False
            if proposal is None:
                self.import_phase = IMPORT_EMPTY_PHASE if empty else IMPORT_FAILED_PHASE
                self.import_error = import_empty_text(self.import_kind) if empty else error
                return False
            self._import_currency = own_currency
            self.import_kind = proposal.source_kind
            self._import_label = proposal.source_label
            self._import_warnings = list(proposal.warnings)
            self._import_facts = fact_rows(proposal.facts)
            self._import_products = product_rows(proposal.products)
            self._import_added = []
            self.import_editing = -1
            self.import_category_editing = -1
            self.import_phase = IMPORT_REVIEW
            self._refresh_import()
        return True

    def _import_fact(self, index: int) -> dict[str, str] | None:
        if self.import_phase != IMPORT_REVIEW or not isinstance(index, int):
            return None
        return self._import_facts[index] if 0 <= index < len(self._import_facts) else None

    def _set_fact(self, index: int, **changes: str) -> None:
        facts = [dict(f) for f in self._import_facts]
        facts[index].update(changes)
        self._import_facts = facts

    @rx.event
    def use_import_fact(self, index: int) -> None:
        """«Usar»: the fact fills its answer's gap(s) on screen (a removed answer comes
        back with it). Nothing is saved until «Guardar» / «Publicar»."""
        fact = self._import_fact(index)
        if fact is None or fact["status"] != FACT_PENDING:
            return
        form = self._form()
        if row_kind(fact) == FACT_SENTENCE:
            # «Usar como texto de la respuesta»: the sentences (zone and cost together)
            # become the answer's whole text; never pasted into a gap (m-24945867).
            rows = self._import_facts
            group = sentence_group(rows, index, self.import_editing)
            if group_plan(form, rows, group).mode == "none":
                return
            updated = apply_sentences(form, rows, group)
        else:
            if fact_plan(form, fact["key"], fact["value"]).mode == "none":
                return
            group = [index]
            updated = apply_fact(form, fact["key"], fact["value"])
        for i in group:
            self._set_fact(i, status=FACT_USED)
        self.import_editing = -1
        self._drop_answer_suggestions()
        self._undo_key = ""
        self._apply(updated)
        self._undo_key = ""

    @rx.event
    def skip_import_fact(self, index: int) -> None:
        """«No usar»: the answer stays as it was."""
        fact = self._import_fact(index)
        if fact is not None and fact["status"] == FACT_PENDING:
            group = sentence_group(self._import_facts, index, self.import_editing) or [index]
            for i in group:
                self._set_fact(i, status=FACT_SKIPPED)
            self.import_editing = -1
            self._refresh_import()

    @rx.event
    def edit_import_fact(self, index: int) -> None:
        fact = self._import_fact(index)
        if fact is not None and fact["status"] == FACT_PENDING:
            self.import_editing = -1 if self.import_editing == index else index
            self._refresh_import()

    @rx.event
    def set_import_fact_value(self, value: str) -> None:
        fact = self._import_fact(self.import_editing)
        if fact is not None and isinstance(value, str) and fact["status"] == FACT_PENDING:
            value = value[:200]
            # The owner's own text: a sentence shortened into a value fills its gap.
            kind = edited_kind(fact["key"], value)
            self._set_fact(self.import_editing, value=value, kind=kind)
            self._refresh_import()

    @rx.event
    def toggle_import_product(self, index: int, checked: bool) -> None:
        if self.import_phase not in _PRODUCT_PHASES or not isinstance(index, int):
            return
        if 0 <= index < len(self._import_products):
            rows = [dict(p) for p in self._import_products]
            rows[index]["checked"] = "1" if checked else ""
            self._import_products = rows
            self._refresh_import()

    # m-24955838: the category each new product will get, editable before adding

    @rx.event
    def edit_import_category(self, index: int) -> None:
        if self.import_phase not in _PRODUCT_PHASES or not isinstance(index, int):
            return
        if 0 <= index < len(self._import_products):
            self.import_category_editing = index
            self.import_category_text = self._import_products[index].get("category", "")
            self.import_category_error = ""
            self._refresh_import()

    @rx.event
    def set_import_category_text(self, value: str) -> None:
        self.import_category_text = value
        self.import_category_error = ""

    @rx.var
    def import_category_choices(self) -> list[str]:
        """The brand's categories and the ones already proposed in this review, one
        spelling each: tapping one avoids a typo twin («Bebida» next to «Bebidas»)."""
        seen: dict[str, str] = {}
        for raw in [
            *(str(r.get("category") or "") for r in self._catalog),
            *(str(p.get("category") or "") for p in self._import_products),
        ]:
            name = " ".join(raw.split())
            if name and not is_uncategorized(name):
                seen.setdefault(category_key(name), name)
        return list(seen.values())

    @rx.var
    def import_category_count(self) -> str:
        return name_counter(self.import_category_text)

    @rx.event
    def pick_import_category(self, name: str) -> None:
        self.import_category_text = name
        self.import_category_error = ""

    @rx.event
    def import_category_key(self, key: str) -> None:
        """Enter saves the field."""
        if key == "Enter":
            self.save_import_category()

    @rx.event
    def cancel_import_category(self) -> None:
        self.import_category_editing = -1
        self.import_category_error = ""
        self._refresh_import()

    @rx.event
    def save_import_category(self) -> None:
        """Nothing is written here: the category travels with the product and is
        created only by «Agregar los marcados a Tus productos». Empty = «Otros»."""
        index = self.import_category_editing
        if self.import_phase not in _PRODUCT_PHASES or not 0 <= index < len(self._import_products):
            return
        text = " ".join(self.import_category_text.split())
        if len(text) > NAME_MAX:
            self.import_category_error = NAME_TOO_LONG
            return
        known = [str(r.get("category") or "") for r in self._catalog if r.get("category")]
        known += [str(p.get("category") or "") for p in self._import_products]
        rows = [dict(p) for p in self._import_products]
        rows[index]["category"] = existing_spelling(text, known) if text else ""
        self._import_products = rows
        self.import_category_editing = -1
        self._refresh_import()

    @rx.event
    def set_all_import_products(self, checked: bool) -> None:
        """«Marcar todos» / «Desmarcar todos» over the new products."""
        if self.import_phase not in _PRODUCT_PHASES:
            return
        new = {p.index for p in self.import_review.new_products}
        self._import_products = [
            {**p, "checked": ("1" if checked else "")} if i in new else dict(p)
            for i, p in enumerate(self._import_products)
        ]
        self._refresh_import()

    @rx.event(background=True)
    async def add_import_products(self) -> None:
        """«Agregar los marcados a la Galería» — the flow's only write, and only here.
        Through the catalog service (`tenant_session`); a name already in the catalog is
        not created and no price there is changed."""
        async with self:
            if self.import_adding or self.import_phase not in _PRODUCT_PHASES:
                return
            scope = self._scope_value()
            if scope is None:
                return
            if scope.brand_id is None:
                self.import_add_error = IMPORT_ADD_NEEDS_BRAND
                return
            new = {p.index for p in self.import_review.new_products if p.checked}
            picked = [
                FoundProduct(
                    name=p["name"],
                    price_amount=Decimal(p["amount"]) if p["amount"] else None,
                    price_currency=p["currency"],
                    description=p["description"],
                    evidence=p["evidence"],
                    category=p.get("category", ""),
                )
                for i, p in enumerate(self._import_products)
                if i in new
            ]
            if not picked:
                return
            self.import_adding = True
            self.import_add_error = ""
            currency = self._import_currency
            ticket = self._import_epoch
            connection_id = await self._connection_id()
            _tenant, tenant_id, email = await self._session()
        if tenant_id is None:
            async with self:
                self.import_adding = False
                self.import_add_error = _NO_SESSION
            return
        try:
            user_id = await asyncio.to_thread(user_id_for, tenant_id, email)
            result: AddedProducts = await asyncio.to_thread(
                partial(
                    add_catalog_products,
                    tenant_id,
                    scope.brand_id,
                    picked,
                    user_id,
                    currency=currency,  # "" = no fallback: saved as shown
                )
            )
            catalog = await asyncio.to_thread(preview_catalog, tenant_id, scope.brand_id)
            notice_show = await asyncio.to_thread(_notice_show_for, tenant_id, scope.brand_id)
            options = await asyncio.to_thread(_payment_options, tenant_id, scope.brand_id)
        except Exception as exc:  # noqa: BLE001 — the database: say so, keep the ticks
            logger.error("whatsapp menu import products failed: %s", type(exc).__name__)
            async with self:
                self.import_adding = False
                if ticket == self._import_epoch:
                    self.import_add_error = IMPORT_ADD_FAILED
            return
        async with self:
            self.import_adding = False
            if await self._connection_id() != connection_id:
                return
            self._catalog = _catalog_rows(catalog)
            self.catalog = catalog_rows(catalog)
            self.catalog_text = catalog_note(len(catalog), scope.brand_name)
            self._notice_show = notice_show
            self._payment_options = list(options) if options is not None else []
            self.payments_offered = len(options) if options is not None else -1
            await self._count_uncategorized()
            if ticket == self._import_epoch:
                self._import_added = added_lines(result.added, result.existing, result.failed)
            self._apply(self._form(), edited=False)  # «Ver menú y pedir» sees the products

    @rx.event
    def complete_gaps(self) -> list[rx.event.EventSpec] | None:
        """Step 4 «Completarlas»: back to step 2 with the first answer that has a gap open,
        its text focused on that gap (m-24945866) — not just the list."""
        settle = self.guided_go(2)
        if settle is None:
            return None
        index = self.publish_gaps.first_index
        if not self._answer_index(index):
            return [settle]
        self.open_answer_panel(index)
        if not self.open_answer.text_editable:
            return [settle]
        self.answer_from_gaps = True
        return [settle, _focus_first_gap(first_gap_literal(self.open_answer.text))]

    @rx.event
    def strip_gaps_and_publish(self) -> None:
        """«Quitar las que faltan y publicar»: first a confirmation that names what goes;
        nothing is removed until the owner says yes."""
        if self.saving or self.publishing or self.conflict_latest:
            return
        self.strip_confirm_open = self.publish_gaps.can_strip

    @rx.event
    def set_strip_confirm_open(self, value: bool) -> None:
        self.strip_confirm_open = (
            bool(value) and not self.conflict_latest and self.publish_gaps.can_strip
        )

    @rx.event
    def confirm_strip_and_publish(self) -> rx.event.EventSpec | None:
        """«Sí, publicar sin ellas»: the answers with a gap go, then the publish."""
        if not self.strip_confirm_open or self.saving or self.publishing:
            return None
        self.strip_confirm_open = False
        if self.conflict_latest or not self.publish_gaps.can_strip:
            return None
        self._apply(answers_without_gaps(self._form(), keep=self._live_payment_nodes()))
        return WhatsAppMenuState.publish_current if self.can_publish else None

    # ==================================================================================
    # Versions
    # ==================================================================================

    @rx.event
    def dismiss_next_step(self) -> None:
        self.just_published = False

    async def _save_outside_lock(
        self,
        tenant_id: UUID,
        scope: NumberScope,
        mark: int,
        menu_id: str,
        payload: dict[str, Any],
        *,
        expected: int,
        editor: dict[str, Any] | None = None,
        ai: AiSource | None = None,
    ) -> MenuDetail | MenuVersionConflict | None:
        """Write `payload` as the menu's next version (outside the state lock). On success
        the new version is on screen; on failure the banner says so and None comes back.
        `saving` is cleared either way. The editor is clean only if it still holds `editor`
        (default `payload`): an edit made meanwhile is not in the version. With the editor's
        content replaced since `mark`, only the menu's card and history learn of it.
        A version newer than `expected` comes back as the conflict, with nothing written.
        `ai`: who wrote the AI change `payload` holds, `_ai_source` when it was taken. The
        draft it was made from is emptied with it."""
        draft = await self._draft_of_version(mark)
        async with self:
            sent = self._draft_sent if draft is not None else ()
        try:
            detail = await asyncio.to_thread(
                save_version,
                tenant_id,
                scope,
                UUID(menu_id),
                payload,
                expected_latest=expected,
                ai=ai,
                draft_revision=draft,
                draft_sent=sent,
            )
        except MenuVersionConflict as exc:
            async with self:
                self.saving = False
            return exc
        except ValidationError:
            # The repository re-validates; reaching here means the editor's check and the
            # schema disagree — never Meta's text, never the payload.
            async with self:
                self.saving = False
                if mark == self._editor_mark:
                    self.banner, self.banner_tone = _SAVE_FAILED, "warn"
            return None
        except (SQLAlchemyError, MenuNotFound) as exc:
            logger.error("whatsapp menu save failed: %s", type(exc).__name__)
            async with self:
                self.saving = False
                if mark == self._editor_mark:
                    gone = isinstance(exc, MenuNotFound)  # «try again» could never work
                    self.banner = _MENU_GONE_UNSAVED if gone else _SAVE_FAILED
                    self.banner_tone = "warn" if gone else "error"
            return None
        async with self:
            self.saving = False
            if mark != self._editor_mark:
                self._absorb_if_listed(detail)
                return detail
            self._stored = ("", ())
            if self._valid_payload == (payload if editor is None else editor):
                self.dirty = False
                if editor is None:  # else the screen still shows the form before `payload`
                    self._stored = (detail.saved_id, self._undo_last)
            self._forget_answer_moves()  # the database has this order now
            if not self.dirty:
                self._ask_change_saved()
            self._show_detail(detail, load_form=False)
            self.editing_version_id = detail.saved_id
            self.seen_version = detail.saved_version
            self.conflict_latest = 0
            self._draft_in_version(draft, detail.draft_left)
            self._rebuild_cards()  # the select moves to the version just saved
        return detail

    @rx.event(background=True)
    async def save_current_version(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Guardar sin publicar» — the secondary action."""
        saved = await self._save_now()
        if not isinstance(saved, bool):
            yield saved
        elif told := self._told_over_map():
            yield told

    @rx.event(background=True)
    async def keep_mine(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Quedarme con lo mío»: save over what the notice was about (compared again), never
        publish. With the autosave it stays a draft, so it may have something to fix."""
        async with self:
            if not self.conflict_latest or self.saving or self.publishing or self.opening:
                return
            if self.card_busy:
                return
            alone = self._saves_alone()
            # Over the menu's own draft the choice is between two drafts: no version is made.
            pending = alone or self.conflict_over == OVER_OWN_DRAFT
            invalid = not pending and self.error_count > 0
            if invalid:
                self._tell_missing()
                self.banner, self.banner_tone = SAVE_NEEDS_FIX, "warn"
            else:
                self._write_over()
                self._list_again()
        if alone:
            await self._store_draft()
            async with self:
                if self.conflict_latest:
                    focus = self._show_conflict()
                else:
                    focus = self._proposal_back(self._proposal_waiting) or _focus_outcome()
            yield focus
            return
        if invalid or pending:
            yield _focus_outcome()
            return
        saved = await self._save_now()
        # The notice is gone (or is back, with an even newer version): never lose the focus.
        yield _focus_outcome() if isinstance(saved, bool) else saved

    @rx.event(background=True)
    async def use_theirs(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Usar lo que se guardó» / «Volver a esos cambios»: drop what is typed and open what
        is stored, the newest version or a draft made over it. A draft older than that version
        was the typed one: it is emptied."""
        async with self:
            if not self.conflict_latest or self.saving or self.publishing or self.opening:
                return
            scope = self._scope_value()
            if scope is None:
                return
            menu_id, mark = self.menu.menu_id, self._editor_mark
            own = self.conflict_over == OVER_OWN_DRAFT
            self.opening = True
            self.banner = ""
            _tenant, tenant_id, _email = await self._session()
        if tenant_id is None:
            async with self:
                self.opening = False
                self.banner, self.banner_tone = _NO_SESSION, "error"
            yield _focus_outcome()
            return
        detail, gone, drafted = None, False, False
        try:
            read = await asyncio.to_thread(menu_detail, tenant_id, scope, UUID(menu_id))
            stored, newest = read.draft, newest_number(read.versions)
            if stored is not None and stored.form is not None:
                readable = read_form(stored.form, stored.form_version) is not None
                drafted = readable and (own or stored.base_version >= newest)
                if readable and not drafted:
                    stored = await asyncio.to_thread(
                        drop_draft, tenant_id, scope, UUID(menu_id), stored.revision
                    )
            detail = replace(read, draft=stored)
        except (
            SQLAlchemyError,
            MenuNotFound,
            ValidationError,
            MenuDraftNotSaved,
            MenuVersionConflict,
        ) as exc:
            logger.error("whatsapp menu reopen failed: %s", type(exc).__name__)
            gone = isinstance(exc, MenuNotFound)
        opened, focus = False, None
        async with self:
            self.opening = False
            if mark != self._editor_mark:
                return
            waiting = self._proposal_waiting
            if detail is not None and (detail.versions or drafted):
                self._keep_place(lambda: self._show_detail(detail, load_form=True))  # same step
                opened = True
            if drafted and opened:
                if not own:
                    self.banner, self.banner_tone = NEWER_SHOWN, "info"
            elif opened and not self._draft_locked:
                number = newest_number(detail.versions)
                self.banner, self.banner_tone = _NOW_SEEING.format(n=number), "ok"
            elif not gone and not opened:  # what is typed and the notice stay
                self.banner, self.banner_tone = _CANT_OPEN, "warn"
            if opened:
                focus = self._proposal_back(waiting)
        if gone:
            # A toast: the re-read opens another menu, which clears the banner.
            yield rx.toast.warning(_MENU_GONE, duration=_CARD_TOAST_MS)
            yield WhatsAppMenuState.reload
        else:
            yield focus or _focus_outcome()

    @rx.event(background=True)
    async def save_and_open_catalog(self) -> AsyncIterator[rx.event.EventSpec]:
        """Step 3's way to Catálogo: save what was typed first (guide N6), then go. With
        something to fix nothing is saved and the owner stays — the screen says why."""
        if (saved := await self._save_to_leave()) is not True:
            if saved:  # a pending choice: take the owner to it
                yield saved
            return
        yield rx.redirect("/catalog")

    @rx.event(background=True)
    async def save_and_open_payments(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Agregar formas de pago» (m-24955648, spec §6a): save first, then go to
        «Ajustes de chats › Formas de pago»."""
        if (saved := await self._save_to_leave()) is not True:
            if saved:  # a pending choice: take the owner to it
                yield saved
            return
        yield rx.redirect(PAYMENTS_HREF)

    @rx.event(background=True)
    async def save_and_open_group(self) -> AsyncIterator[rx.event.EventSpec]:
        """Step 3's «Agruparlos» (m-24955838): save first, then Catálogo opens
        «Agrupa tus productos» with the way back here."""
        async with self:
            back = self.resume_href
        if (saved := await self._save_to_leave()) is not True:
            if saved:  # a pending choice: take the owner to it
                yield saved
            return
        yield rx.redirect(group_href(back))

    @rx.event(background=True)
    async def save_and_open_order(self) -> AsyncIterator[rx.event.EventSpec]:
        """Step 3's «Cambiar el orden» (m-24955643): like `save_and_open_catalog`, but
        Catálogo opens in «Ordenar tu menú» with «‹ Tu menú de WhatsApp» (N7)."""
        async with self:
            back = self.resume_href
        if (saved := await self._save_to_leave()) is not True:
            if saved:  # a pending choice: take the owner to it
                yield saved
            return
        yield rx.redirect(order_href(back))

    @rx.event(background=True)
    async def save_and_open_brand(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Ir a Tu marca» (m-24936838, a proposal in the neutral voice): like the way to
        Catálogo, what is on screen — the proposal included — is saved first so nothing is
        lost on the way; the neutral-voice hint says so (UX review U1: save and say so)."""
        async with self:
            self.suggest_notice = ""
        if (saved := await self._save_to_leave(by_button=True)) is not True:
            if saved:  # a pending choice: take the owner to it
                yield saved
            return
        yield rx.redirect("/brand")

    async def _save_to_leave(self, *, by_button: bool = False) -> bool | rx.event.EventSpec:
        """Before going to another page, as `_save_now`. The autosave stores the draft, also with
        something to fix; without it the changes become a version. `by_button`: say why not next
        to the button (it may sit inside the answer's panel, which covers the page banner)."""
        problem = ""
        async with self:
            alone, mark = self._saves_alone(), self._editor_mark
            needs_save = self.dirty
            if not alone and needs_save and self.error_count > 0:
                problem, tone = CATALOG_FIX_FIRST, "warn"
        if alone and not await self._store_draft():
            async with self:
                if self.conflict_latest:
                    return self._show_conflict()
            problem, tone = FAILED_STAY, "error"
        if mark != self._editor_mark:
            return False  # something else was opened during the wait: that is where they stay
        if problem:
            async with self:
                if by_button:
                    self.suggest_notice = problem
                else:
                    self.banner, self.banner_tone = problem, tone
            return False
        return alone or not needs_save or await self._save_now()

    def _show_conflict(self) -> rx.event.EventSpec:
        """The choice is on the page: close what covers it and take the focus there (the
        notice's own `on_mount` only runs the first time)."""
        self.close_answer_panel()
        self._proposal_waiting = self._proposal_to_keep()
        self._drop_import()
        self._drop_upgrade()
        self.publish_confirm_open = self.strip_confirm_open = self.new_open = False
        self.discard_confirm_open = False
        if self._page_covered():
            self._close_map()
            self.guided_go(GUIDED_STEPS)  # where a menu is saved on a phone
        return _focus_conflict()

    async def _save_now(self) -> bool | rx.event.EventSpec:
        """Save the editor as the menu's next version; True when it is on disk. When the
        owner has to choose first (or now), the event the caller must yield."""
        async with self:
            if self.conflict_latest:
                return self._show_conflict()
            if not self.can_save or self.publishing or self.opening:
                return False
            scope = self._scope_value()
            if scope is None:
                return False
            self.saving = True
            self.banner = ""
            self.just_published = False
            payload, ai = dict(self._valid_payload), self._ai_source
            menu_id = self.menu.menu_id
            mark = self._editor_mark
            expected = self.seen_version
            _tenant, tenant_id, _email = await self._session()
        if tenant_id is None:
            async with self:
                self.saving = False
                self.banner, self.banner_tone = _NO_SESSION, "error"
            return False
        detail = await self._save_outside_lock(
            tenant_id, scope, mark, menu_id, payload, expected=expected, ai=ai
        )
        if isinstance(detail, MenuVersionConflict):
            async with self:
                if mark != self._editor_mark:
                    return False
                self._meet_conflict(detail)
                self._list_again()
                return self._show_conflict()
        if detail is None:
            return False
        async with self:
            if mark != self._editor_mark:
                return False
            self.banner, self.banner_tone = _SAVED.format(n=detail.saved_version), "ok"
        return True

    @rx.event(background=True)
    async def publish_current(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Publicar en mi WhatsApp», after its confirmation: save the editor's changes as
        a new version (when there are any), then publish the version on screen. One tap,
        one outcome — the owner never has to find a second button to make it answer."""
        async with self:
            if not self.can_publish:
                return
            scope = self._scope_value()
            if scope is None:
                return
            # What was confirmed is what is on screen now: all of it is read before any wait.
            same = self._same_as_back()
            must_save, unstored = self.dirty and not same, self.unstored
            self.saving = must_save and not unstored
            self.publishing = True
            self.banner = ""
            self.just_published = False
            payload, ai = dict(self._valid_payload), self._ai_source
            menu_id, name = self.menu.menu_id, self.menu.name
            mark = self._editor_mark
            version_id = self._back[0] if same else self.editing_version_id
            expected = self.seen_version
            connection_id = await self._connection_id()
            _tenant, tenant_id, email = await self._session()
            login = await self._login()
        if tenant_id is None:
            async with self:
                self.saving = self.publishing = False
                self.banner, self.banner_tone = _NO_SESSION, "error"
            return
        if unstored:
            # First the draft, in case the version or the publish fails; its failure stops nothing.
            await self._store_draft()
            focus = None
            async with self:
                left = self._left_editor(mark)
                if not left and self.conflict_latest:
                    focus = self._show_conflict()
                if left or focus:
                    self.publishing = False
                else:
                    self.saving = must_save
            if left:
                # Whoever opened something else stored it first, or said that it could not.
                yield rx.toast.warning(_LEFT_NOT_SENT.format(menu=name), duration=_LEFT_TOAST_MS)
                return
            if focus:
                yield focus
                return
        if must_save:
            detail = await self._save_outside_lock(
                tenant_id, scope, mark, menu_id, payload, expected=expected, ai=ai
            )
            if not isinstance(detail, MenuDetail):
                focus = None
                async with self:
                    self.publishing = False
                    if isinstance(detail, MenuVersionConflict) and mark == self._editor_mark:
                        self._meet_conflict(detail)
                        self._list_again()
                        focus = self._show_conflict()
                    left = self._left_editor(mark)
                if focus:
                    yield focus
                if left:
                    yield rx.toast.warning(_LEFT_UNSAVED.format(menu=name), duration=_LEFT_TOAST_MS)
                return
            version_id = detail.saved_id
        async with self:
            # The editor must still hold what was confirmed (no other menu opened meanwhile).
            left = self._left_editor(mark)
            if left:
                self.publishing = False
        if left:
            unsent = _LEFT_UNPUBLISHED if must_save else _LEFT_NOT_SENT
            yield rx.toast.warning(unsent.format(menu=name), duration=_LEFT_TOAST_MS)
            return
        unconfirmed = rx.toast.warning(_LEFT_UNCONFIRMED.format(menu=name), duration=_LEFT_TOAST_MS)
        try:
            user_id = await asyncio.to_thread(user_id_for, tenant_id, email)
            with acting_session(login):
                outcome = await publish_version(
                    tenant_id,
                    UUID(connection_id),
                    scope,
                    UUID(menu_id),
                    UUID(version_id),
                    user_id=user_id,
                )
        except NotAMember as gone:
            async with self:
                self.publishing = False
                left = self._left_editor(mark)
                if not left:
                    self.banner, self.banner_tone = gone.message, "error"
            if left:
                yield rx.toast.error(gone.message, duration=_LEFT_TOAST_MS)
            return
        except MenuHasGaps:
            async with self:
                self.publishing = False
                if not self._left_editor(mark):
                    self.banner, self.banner_tone = _PUBLISH_GAPS, "warn"
                    return
            yield unconfirmed
            return
        except MenuNeedsOrderFlow:
            # The form went away since the tab loaded: `publish_block_reason` now says so
            # by the button, and the button stays off until there is one again.
            async with self:
                self.publishing = False
                if self._scope_value() == scope:  # a fact about the number, not the menu
                    self.order_form_ready = False
                left = self._left_editor(mark)
            if left:
                yield unconfirmed
            yield WhatsAppMenuState.refresh_order_form()
            return
        except (SQLAlchemyError, MenuNotFound, MenuVersionNotFound) as exc:
            logger.error("whatsapp menu publish failed: %s", type(exc).__name__)
            async with self:
                self.publishing = False
                if not self._left_editor(mark):
                    alone = self._saves_alone()
                    self.banner = _PUBLISH_FAILED_KEPT if alone else _PUBLISH_FAILED
                    self.banner_tone = "error"
                    return
            yield unconfirmed
            return
        # One lock block: nothing can open another menu between the check and the screen.
        async with self:
            self.publishing = False
            left = self._left_editor(mark)
            if left:
                self._absorb_if_listed(outcome.detail)
            else:
                # Also demotes the number's other menus (`_absorb_detail`).
                self._show_detail(outcome.detail, load_form=False)
                self._proposal_waiting = {}
                if self._as_live():  # a draft that is a copy of it: nothing waits any more
                    self._note("")
                # A clean publish says «listo» right where the owner tapped (the toolbar)
                # with the next step (the QR); a partial failure shows only its banner —
                # what to fix comes before what to do next.
                self.just_published = outcome.graph_ok
                self._forget_answer_moves()
                if not outcome.graph_ok:
                    self.banner, self.banner_tone = outcome.notice, outcome.tone
                if self._guided_started_at:
                    # m-24848536: how long an owner takes from opening the menu to
                    # publishing it (goal ≤ 5 min from the template; measured, never
                    # enforced).
                    logger.info(
                        "whatsapp_menu_guided_publish seconds=%d advanced=%s",
                        int(time.time() - self._guided_started_at),
                        self._guided_used_advanced,
                    )
                    self._guided_started_at = 0.0
        if left:
            live = next(
                (v.label for v in outcome.detail.versions if v.version_id == version_id), ""
            )
            number = live.removeprefix("Versión ").strip()
            if not outcome.graph_ok:
                yield rx.toast.warning(_LEFT_PARTIAL.format(menu=name), duration=_LEFT_TOAST_MS)
            elif outcome.detail.summary.is_paused:
                yield rx.toast.warning(
                    _CARD_PUBLISHED_PAUSED.format(n=number, name=name), duration=_CARD_TOAST_MS
                )
            else:
                yield rx.toast.success(
                    _CARD_PUBLISHED.format(n=number, name=name), duration=_CARD_TOAST_MS
                )
        if outcome.auth_error:
            yield WhatsAppState.load_numbers
        for event in self._after_menu_change():
            yield event

    @rx.event(background=True)
    async def toggle_pause(self, paused: bool) -> list[rx.event.EventSpec] | None:
        async with self:
            if self.pausing or self.card_busy or not self.has_menu:
                return
            scope = self._scope_value()
            if scope is None:
                return
            self.pausing = True
            self.banner = ""
            menu_id = self.menu.menu_id
            _tenant, tenant_id, _email = await self._session()
        if tenant_id is None:
            async with self:
                self.pausing = False
                self.banner, self.banner_tone = _NO_SESSION, "error"
            return
        try:
            detail = await asyncio.to_thread(
                set_paused, tenant_id, scope, UUID(menu_id), bool(paused)
            )
        except (SQLAlchemyError, MenuNotFound) as exc:
            logger.error("whatsapp menu pause failed: %s", type(exc).__name__)
            async with self:
                self.pausing = False
                self.banner, self.banner_tone = _PAUSE_FAILED, "error"
            return
        async with self:
            self.pausing = False
            self._show_detail(detail, load_form=False)
            self.banner, self.banner_tone = (_PAUSED, "warn") if paused else (_RESUMED, "ok")
            return self._after_menu_change()

    # ==================================================================================
    # «Menús de este número»: the cards (m-24955645)
    # ==================================================================================

    def _card(self, menu_id: str) -> MenuCardVM | None:
        return next((c for c in self.menu_cards if c.menu_id == menu_id), None)

    def _card_blocked(self) -> bool:
        return bool(self.card_busy) or self.publishing or self.pausing or self.saving

    async def _card_settles(self, connection_id: str) -> bool:
        """Inside the lock, after an awaited write: True when the screen still shows the
        number the action started on. Otherwise the result is dropped (the new number's
        screen was already reset) and only the busy flags are cleared."""
        if await self._connection_id() == connection_id and self.loaded_for == connection_id:
            return True
        self.card_busy = self.card_busy_action = ""
        return False

    @rx.event(background=True)
    async def publish_card_version(
        self, menu_id: str, version_id: str
    ) -> AsyncIterator[rx.event.EventSpec]:
        """«Publicar esta versión» / «Volver a la versión n», after its confirmation: the
        saved version the editor holds goes live through the provider's `publish_version`
        (the same path as the editor: the database first, then WhatsApp's shortcuts). The
        confirmation carries that version; if the editor no longer holds it, nothing is
        published and the owner picks again. Never with unsaved changes (what would go
        out is not what is on screen — the editor's «Publicar en mi WhatsApp» saves
        first), and the version customers already get is never re-published from here."""
        async with self:
            picked = self.picker
            if not version_id or menu_id != picked.menu_id or self._card_blocked():
                return
            if self.dirty or self.opening or self.conflict_latest:
                return
            if version_id != picked.version_id:
                self.banner, self.banner_tone = _CARD_LIST_CHANGED, "warn"
                return
            if not picked.can_publish_version:
                return
            scope = self._scope_value()
            if scope is None:
                return
            number = picked.number
            name = picked.name
            self.card_busy, self.card_busy_action = menu_id, CARD_PUBLISH
            self.banner = ""
            connection_id = await self._connection_id()
            _tenant, tenant_id, email = await self._session()
            login = await self._login()
        if tenant_id is None:
            async with self:
                self.card_busy = self.card_busy_action = ""
                self.banner, self.banner_tone = _NO_SESSION, "error"
            return
        try:
            user_id = await asyncio.to_thread(user_id_for, tenant_id, email)
            with acting_session(login):
                outcome = await publish_version(
                    tenant_id,
                    UUID(connection_id),
                    scope,
                    UUID(menu_id),
                    UUID(version_id),
                    user_id=user_id,
                )
        except NotAMember as gone:
            async with self:
                if await self._card_settles(connection_id):
                    self.card_busy = self.card_busy_action = ""
                    self.banner, self.banner_tone = gone.message, "error"
            return
        except MenuHasGaps:
            async with self:
                if await self._card_settles(connection_id):
                    self.card_busy = self.card_busy_action = ""
                    self.banner, self.banner_tone = _PUBLISH_GAPS, "warn"
            return
        except MenuNeedsOrderFlow:
            async with self:
                if await self._card_settles(connection_id):
                    self.card_busy = self.card_busy_action = ""
                    self.order_form_ready = False
                    self.banner, self.banner_tone = MenuNeedsOrderFlow.message, "warn"
            yield WhatsAppMenuState.refresh_order_form()
            return
        except (SQLAlchemyError, MenuNotFound, MenuVersionNotFound) as exc:
            logger.error("whatsapp menu card publish failed: %s", type(exc).__name__)
            async with self:
                if await self._card_settles(connection_id):
                    self.card_busy = self.card_busy_action = ""
                    self.banner, self.banner_tone = _PUBLISH_FAILED, "error"
            return
        async with self:
            settled = await self._card_settles(connection_id)
            if settled:
                self.card_busy = self.card_busy_action = ""
                self._absorb_detail(outcome.detail)
                if not outcome.graph_ok:
                    self.banner, self.banner_tone = outcome.notice, outcome.tone
                elif outcome.detail.summary.is_paused:
                    self.banner = _CARD_PUBLISHED_PAUSED.format(n=number, name=name)
                    self.banner_tone = "warn"
                else:
                    self.banner = _CARD_PUBLISHED.format(n=number, name=name)
                    self.banner_tone = "ok"
        if outcome.auth_error:
            yield WhatsAppState.load_numbers
        for event in self._after_menu_change():
            yield event

    @rx.event(background=True)
    async def pause_card(self, menu_id: str, paused: bool) -> AsyncIterator[rx.event.EventSpec]:
        """The switch «Responde en tu WhatsApp»: pausing (after its confirmation) /
        resuming (one tap; the toast offers «Pausar» back), through the provider's
        `set_paused`. Only the menu that is published on its number can be paused."""
        async with self:
            card = self._card(menu_id)
            if card is None or not card.is_live or self._card_blocked():
                return
            if bool(paused) == card.is_paused:
                return  # already so (a second tap, or a stale screen)
            scope = self._scope_value()
            if scope is None:
                return
            self.card_busy, self.card_busy_action = menu_id, ""
            self.banner = ""
            connection_id = await self._connection_id()
            _tenant, tenant_id, _email = await self._session()
        if tenant_id is None:
            async with self:
                self.card_busy = self.card_busy_action = ""
                self.banner, self.banner_tone = _NO_SESSION, "error"
            return
        try:
            detail = await asyncio.to_thread(
                set_paused, tenant_id, scope, UUID(menu_id), bool(paused)
            )
        except (SQLAlchemyError, MenuNotFound) as exc:
            logger.error("whatsapp menu card pause failed: %s", type(exc).__name__)
            async with self:
                if await self._card_settles(connection_id):
                    self.card_busy = self.card_busy_action = ""
                    self.banner, self.banner_tone = _PAUSE_FAILED, "error"
            return
        async with self:
            if not await self._card_settles(connection_id):
                return
            self.card_busy = self.card_busy_action = ""
            self._absorb_detail(detail)
            if paused:
                self.banner, self.banner_tone = _PAUSED, "warn"
        if not paused:
            yield rx.toast.success(
                RESUMED_TOAST,
                duration=_CARD_TOAST_MS,
                action={
                    "label": PAUSE_BUTTON,
                    "on_click": WhatsAppMenuState.pause_card(menu_id, True),
                },
            )
        for event in self._after_menu_change():
            yield event

    # ==================================================================================
    # «Menú y versión», the pause switch and «Eliminar» (m-24986800, m-25142807)
    # ==================================================================================

    @rx.event
    def set_answering(self, value: bool) -> rx.event.EventSpec | None:
        """The switch on the menu that is live on the number: off asks first
        («Pausar «…»»), on resumes at once."""
        live = self.picker
        if not live.has_live or self._card_blocked() or self.opening:
            return None
        answering = bool(value)
        if answering == (not live.live_paused):
            return None  # already so (a stale screen)
        if answering:
            return WhatsAppMenuState.pause_card(live.live_menu_id, False)
        self.pause_confirm_open = True
        return None

    @rx.event
    def set_pause_confirm_open(self, value: bool) -> None:
        self.pause_confirm_open = bool(value) and self.picker.has_live

    @rx.event
    def confirm_pause(self) -> rx.event.EventSpec | None:
        """«Sí, pausar»."""
        self.pause_confirm_open = False
        if not self.picker.has_live or self.picker.live_paused:
            return None
        return WhatsAppMenuState.pause_card(self.picker.live_menu_id, True)

    @rx.event
    def set_delete_confirm_open(self, value: bool) -> None:
        self.delete_confirm_open = bool(value) and self.picker.can_delete

    @rx.var
    def picker_value(self) -> str:
        """What the select shows: the owner's pick while its menu opens, else what the
        editor holds."""
        return self.pick_pending or self.picker.value

    @rx.var
    def switch_open(self) -> bool:
        return self.switch_to != ""

    @rx.var
    def switch_title(self) -> str:
        """«¿Abrir otra versión?» inside the open menu, «¿Cambiar de menú?» otherwise."""
        target = picker_target(self.picker, self.switch_to) if self.switch_to else None
        same = target is not None and target[0] == self.menu.menu_id
        return SWITCH_TITLE_VERSION if same else SWITCH_TITLE

    @rx.var
    def switch_text(self) -> str:
        return SWITCH_TEXT.format(name=self.menu.name)

    @rx.var
    def switch_yes(self) -> str:
        return SWITCH_YES_VERSION if self.switch_title == SWITCH_TITLE_VERSION else SWITCH_YES

    @rx.var
    def switch_discard(self) -> str:
        same = self.switch_title == SWITCH_TITLE_VERSION
        return SWITCH_DISCARD_VERSION if same else SWITCH_DISCARD

    @rx.event
    def choose_version(self, value: str | list[str]) -> list[rx.event.EventSpec] | None:
        """«Menú y versión»: choosing is opening (option A) — another menu opens on the
        picked version, the open menu loads it. Only an option on screen is accepted
        (the value arrives over the wire). With unsaved changes in the editor it asks
        first: what is typed would be replaced."""
        if not isinstance(value, str) or picker_target(self.picker, value) is None:
            return None
        if value == self.picker.value:
            self.pick_pending = ""
            return None
        if self.opening or self._card_blocked():
            return None
        if self.dirty and not self._saves_alone():
            self.switch_to = value
            return None
        return self._switch(value) or None

    def _switch(self, value: str, *, discard: bool = False) -> list[rx.event.EventSpec] | None:
        """Open the option `value`: [] when it was loaded in place, the events that open
        it otherwise, None when it is no longer in the select. The form and
        `editing_version_id` always change together: when the open menu's saved copy of
        that version is missing (the list was re-read), the menu is read again and opened
        on it, and what is typed stays on screen (and `dirty`) until then."""
        target = picker_target(self.picker, value)
        if target is None:
            return None
        menu_id, version_id = target
        self.delete_error = ""
        drafts = self.autosave_on or self._draft_held  # `open_menu` stores, and reads the draft
        same = menu_id == self.menu.menu_id and bool(version_id)
        if same and not drafts and self._open_version(version_id):
            self.pick_pending = ""
            return []
        self.pick_pending = value
        if discard and drafts:
            return [WhatsAppMenuState.open_menu(menu_id, version_id, True)]
        return [WhatsAppMenuState.open_menu(menu_id, version_id)]

    @rx.event
    def set_switch_open(self, value: bool) -> None:
        """«Cancelar» (or Esc) on the dialog: the select stays where it was."""
        if not value:
            self.switch_to = ""

    @rx.event
    def discard_and_switch(self) -> list[rx.event.EventSpec] | None:
        """«Cambiar sin guardar»: what is typed is dropped (the saved versions stay) and
        the picked option opens."""
        target = self.switch_to
        self.switch_to = ""
        if not target:
            return None
        if picker_target(self.picker, target) is None:
            self.banner, self.banner_tone = SWITCH_GONE, "warn"
            return None
        if self.opening or self._card_blocked():
            return None
        # `dirty` is cleared by the load itself (`_load_definition`), never before it.
        return self._switch(target, discard=True) or None

    @rx.event(background=True)
    async def save_and_switch(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Guardar y cambiar»: the editor's changes become the open menu's next version,
        then the picked option opens. With something to fix nothing is saved and the owner
        stays on the open menu — the banner says what to do."""
        async with self:
            target = self.switch_to
            self.switch_to = ""
            if not target:
                return
            if picker_target(self.picker, target) is None:
                self.banner, self.banner_tone = SWITCH_GONE, "warn"
                return
            if self.dirty and self.error_count > 0:
                self._tell_missing()
                self.banner, self.banner_tone = SAVE_NEEDS_FIX, "warn"
                return
            needs_save = self.dirty
        if needs_save and (saved := await self._save_now()) is not True:
            if saved:  # a pending choice: take the owner to it
                yield saved
            return
        async with self:
            events = self._switch(target)
            if events is None:
                # Saved; the picked option left the select meanwhile: say so.
                self.banner, self.banner_tone = SWITCH_GONE, "warn"
                events = []
        for event in events:
            yield event

    @rx.event(background=True)
    async def delete_card(self, menu_id: str) -> AsyncIterator[rx.event.EventSpec]:
        """«Eliminar», after its confirmation: the menu is archived (decision D1) through
        the provider's `archive_menu`. Never the menu that answers — the card does not
        offer it, and the repository refuses it under a row lock anyway."""
        async with self:
            card = self._card(menu_id)
            if card is None or not card.can_delete or self._card_blocked() or self.opening:
                return
            scope = self._scope_value()
            if scope is None:
                return
            self.card_busy, self.card_busy_action = menu_id, ""
            self.banner = ""
            self.delete_error = ""
            self.delete_confirm_open = False
            connection_id = await self._connection_id()
            _tenant, tenant_id, _email = await self._session()
            login = await self._login()
        if tenant_id is None:
            async with self:
                self.card_busy = self.card_busy_action = ""
                self.banner, self.banner_tone = _NO_SESSION, "error"
            return
        try:
            with acting_session(login):
                outcome = await asyncio.to_thread(archive_menu, tenant_id, scope, UUID(menu_id))
        except NotAMember as gone:
            async with self:
                if await self._card_settles(connection_id):
                    self.card_busy = self.card_busy_action = ""
                    self.delete_error = gone.message
            return
        except MenuIsAnswering:
            async with self:
                if await self._card_settles(connection_id):
                    self.card_busy = self.card_busy_action = ""
                    self.delete_error = DELETE_BLOCKED
            yield WhatsAppMenuState.reload
            return
        except MenuNotFound:
            async with self:
                if await self._card_settles(connection_id):
                    self.card_busy = self.card_busy_action = ""
                    self.banner, self.banner_tone = _MENU_GONE, "warn"
            yield WhatsAppMenuState.reload
            return
        except SQLAlchemyError as exc:
            logger.error("whatsapp menu archive failed: %s", type(exc).__name__)
            async with self:
                if await self._card_settles(connection_id):
                    self.card_busy = self.card_busy_action = ""
                    self.delete_error = DELETE_FAILED
            return
        async with self:
            if not await self._card_settles(connection_id):
                return
            self.card_busy = self.card_busy_action = ""
            self.menus = list(outcome.summaries)
            self._cards = list(outcome.cards)
            if (picker_target(self.picker, self.pick_pending) or ("",))[0] == menu_id:
                self.pick_pending = ""
            self._rebuild_cards()
            target = ""
            if self.menu.menu_id == outcome.menu_id or not self.menu.menu_id:
                # The editor held the deleted menu: what is typed there goes with it.
                self._clear_open_menu()
                target = first_menu_id(self._cards)
        yield rx.toast.success(DELETED_TOAST, duration=_CARD_TOAST_MS)
        if target:
            yield WhatsAppMenuState.open_menu(target)
        yield _focus_after_delete()
        for event in self._after_menu_change():
            yield event

    def _clear_open_menu(self) -> None:
        """The editor without a menu (`has_menu` False): what the tab shows after the open
        menu is deleted, until the next one opens (or for good, with none left)."""
        self._editor_mark = fresh_mark()
        self._ask_menu_replaced()
        self._forget_draft()
        self.menu = EMPTY_MENU
        self.versions = []
        self._payloads, self._version_ai = {}, {}
        self.dirty = False
        self.editing_version_id = ""
        self.conflict_latest = self.seen_version = 0
        self.just_published = False
        self.publish_confirm_open = False
        self.strip_confirm_open = False
        self.answer_open = -1
        self.answer_confirm_remove = self.add_open = False
        self._clear_undo()
        self._undo_last = ()
        self._drop_all_suggestions()
        self._restart_preview()
        self._rebuild_cards()

    # ==================================================================================
    # Preview
    # ==================================================================================

    def _restart_preview(self) -> None:
        self._preview_payload = dict(self._valid_payload)
        self._preview_thread = {"node_id": None, "context": {}, "paused": False, "attempts": 0}
        self.preview_messages = []
        self.preview_order = []
        self.preview_paused = False
        self.preview_stale = False
        self.preview_text = ""
        self._forget_place()

    @rx.event
    def restart_preview(self) -> None:
        self._restart_preview()

    @rx.event
    def set_preview_text(self, value: str) -> None:
        self.preview_text = value

    def _turn(self, inbound: Inbound, shown: str) -> Any:
        if not self._preview_payload or self.preview_paused or not shown.strip():
            return None
        definition = MenuDefinition.model_validate(self._preview_payload)
        thread = self._preview_thread or {}
        state = ThreadMenuState(
            node_id=thread.get("node_id"),
            context=dict(thread.get("context") or {}),
            paused=bool(thread.get("paused", False)),
            attempts=int(thread.get("attempts", 0)),
        )
        result = preview_turn(
            definition,
            state,
            inbound,
            _catalog_items(self._catalog),
            shown_text=shown,
            start_index=len(self.preview_messages),
            payment_methods=tuple(self._payment_options),
            previous=self._place_before(),
        )
        self._preview_thread = {
            "node_id": result.state.node_id,
            "context": result.state.context,
            "paused": result.state.paused,
            "attempts": result.state.attempts,
        }
        self.preview_messages = [*self.preview_messages, *result.messages]
        self.preview_order = order_lines(result.state)
        self.preview_paused = result.state.paused
        self._placed(result.place, answered=len(result.messages) > 1)
        return SHOW_ANSWER

    def _send_typed(self) -> Any:
        text = self.preview_text.strip()
        first = len(self.preview_messages) == 0
        self.preview_text = ""
        return self._turn(Inbound.text(text, first_message=first), text)

    @rx.event
    def preview_send(self) -> Any:
        return self._send_typed()

    @rx.event
    def preview_key(self, key: str) -> Any:
        return self._send_typed() if key == "Enter" else None

    @rx.event
    def preview_shortcut(self, text: str) -> Any:
        """An ice breaker tapped: WhatsApp delivers it as a plain text message."""
        return self._turn(Inbound.text(text, first_message=len(self.preview_messages) == 0), text)

    @rx.event
    def preview_open_chat(self) -> Any:
        """Meta's `request_welcome`: the customer opened the chat without typing."""
        if self.preview_messages:
            return None
        return self._turn(Inbound.welcome(), "(abre el chat)")

    @rx.event
    def preview_choose(self, reply_kind: str, reply_id: str, title: str) -> Any:
        inbound = (
            Inbound.list_reply(reply_id)
            if reply_kind == REPLY_LIST
            else Inbound.button_reply(reply_id)
        )
        return self._turn(inbound, title)
