"""`/conversations` as a screen (QUA-226, E2): where it sits in the sidebar, how it is
registered, what it renders, and that it reaches the backend only through its state.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from pathlib import Path

from .ui.layout import NAV_ITEMS, NAV_ZONES

_HERE = Path(__file__).parent


def test_por_responder_heads_atiende_and_reaches_the_private_inbox_today() -> None:
    """NAV-1 (m-24842957): the private inbox is reached through «Por responder», the
    first entry of «Atiende», which opens its hub (ATENDER-1, m-24842990)."""
    zones = {zone: [label for label, *_ in items] for zone, _title, items in NAV_ZONES}
    assert zones["listen"][0] == "Por responder"
    assert ("Por responder", "messages-square", "/responder", True) in NAV_ITEMS
    assert "Conversaciones" not in [label for label, *_ in NAV_ITEMS]


def test_route_is_registered_behind_login() -> None:
    """m-24842990: the inbox is the «Mensajes» tab of `/responder` (behind the login);
    `/conversations` only redirects there."""
    source = (_HERE / "Qualify.py").read_text(encoding="utf-8")
    start = source.index("responder_index,")
    block = source[start : source.index(")", source.index("on_load", start)) + 1]
    assert 'route="/responder"' in block
    assert "AuthState.require_login" in block
    assert "ResponderState.enter_page" in block
    legacy = source.index('route="/conversations"')
    assert "ResponderState.redirect_legacy" in source[legacy : source.index(")", legacy)]
    state_source = (_HERE / "responder_state.py").read_text(encoding="utf-8")
    assert "ConversationsState.enter_page" in state_source


def test_the_page_talks_to_the_state_only() -> None:
    """The page imports neither the provider nor any backend module."""
    tree = ast.parse((_HERE / "conversations_page.py").read_text(encoding="utf-8"))
    imported = {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert not any("provider" in name or name.startswith("qualify_api") for name in imported)


def test_the_page_renders_list_conversation_composer_and_access_states() -> None:
    import reflex as rx

    from .conversations_page import messages_assistant, messages_tab

    # m-25249767: «Sugerir respuesta» lives in the page's «Qualify te sugiere» panel
    rendered = str(rx.fragment(messages_tab(), messages_assistant()).render())

    def present(text: str) -> bool:
        escaped = json.dumps(text)[1:-1].replace("\\", "\\\\")
        return text in rendered or escaped in rendered

    for text in (
        "Elige una conversación",
        # «Enviar» (the send button) is pinned by test_the_dm_send_button_says_enviar…
        "Volver a conectar",
        "por verificar",
        "Ir a Tus redes",
        "Se muestran los últimos 50 mensajes",
        "Escribe aquí",
        # m-25027374: photo, file and voice note are tools of the box
        "Foto o video",
        "Archivo",
        "Nota de voz",
        "Enviar un corazón",
        "Mensajes guardados",
        "Botones",
        "Eliminar para mí",
        "Sugerir respuesta",
        "Descartar",
        "Por responder",
        "Más acciones de este chat",
        "Quitar el adjunto",
        "q-chat-avatar",
        "q-conv-channel",
        "q-chat-window",  # m-25027374: the 24 h line lives in the header only
        "q-conv-day",
        "q-inbox-chips",
        "qualify-voice.js",
    ):
        assert present(text), text
    for handler in (
        "open_row",
        "close_conversation",
        "press_send",  # m-25420730: «Enviar»; it starts `send_reply` in the tab's turn
        "send_heart",
        "suggest_reply",
        "discard_suggestion",
        "start_recording",
        "stop_recording",
        "cancel_recording",
        "select_account",
        "set_filter",
        "refresh",
        "clear_attachment",
        "conversations_media",
        "conversations_file",
        "hide_message",
    ):
        assert handler in rendered, handler
    # The old 1000-character counter is gone: a long text is split, not refused.
    assert "/1000" not in rendered


def test_a_press_on_botones_keeps_the_focus_in_the_reply_field() -> None:
    """m-25434572: without it the field blurs, the button moves and the press is lost."""
    from .conversations_page import _quick_replies_panel, _quick_replies_toggle

    rendered = str(_quick_replies_toggle().render())
    assert "onMouseDown" in rendered and "preventDefault" in rendered
    # pressed with the focus still there: the panel's ✕ and the row of added buttons
    nodes = list(_elements(_quick_replies_panel().render()))
    handled = [n for n in nodes if "onMouseDown:" in str(n["props"])]
    assert any("Cerrar los botones" in str(n["props"]) for n in handled), "the panel's ✕"
    # the render escapes accents, so the pill's «Quitar este botón» is matched up to them
    pills = [n for n in handled if "Quitar este bot" in str(n) and "Nuevo bot" not in str(n)]
    assert pills, "the row of added buttons"


def _elements(node: object) -> Iterator[dict]:
    """Every element of a render tree, conditions and loops included."""
    if isinstance(node, dict):
        if "props" in node:
            yield node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from _elements(child)


def test_recovery_notice_keeps_the_direct_reconnect_action_and_help() -> None:
    from .conversations_page import _reconnect_link

    rendered = str(_reconnect_link().render())
    assert "Volver a conectar" in rendered
    assert "Pide ayuda" in rendered
    assert "start_reconnect" in rendered
    assert "open_support" in rendered
    assert 'href="/connections"' not in rendered


def test_no_except_clause_nests_the_db_error_tuple() -> None:
    """`except (A, _DB_ERRORS)` is a TypeError at catch time (a tuple inside a tuple),
    which left «Sugerir respuesta» spinning forever on 2026-10-16. The tuple must be
    unpacked (`*_DB_ERRORS`) or stand alone."""
    import re

    source = (_HERE / "conversations_state.py").read_text(encoding="utf-8")
    for match in re.finditer(r"except\s*\(([^)]*)\)", source):
        inner = match.group(1)
        if "_DB_ERRORS" in inner and "," in inner:
            assert "*_DB_ERRORS" in inner, match.group(0)


def test_the_inbox_opens_on_an_account_that_can_read_messages() -> None:
    from .conversations_state import default_account
    from .conversations_vm import AccountVM

    def account(cid: str, *, dms: bool = True, status: str = "active") -> AccountVM:
        return AccountVM(
            connection_id=cid,
            label=f"@{cid}",
            brand="",
            platform="instagram",
            channel_label="Instagram Direct",
            status=status,
            can_manage_dms=dms,
            dm_reason="",
        )

    assert default_account([]) == ""
    assert default_account([account("a", dms=False), account("b")]) == "b"
    assert default_account([account("a", status="degraded"), account("b")]) == "b"
    assert default_account([account("a", dms=False), account("b", dms=False)]) == "a"


def test_the_composer_offers_templates_and_their_manager() -> None:
    """m-24789472: «Plantillas» beside «Sugerir respuesta», the fill-in notice over the
    box, and the drawer that creates, edits, deletes (confirmed) and reorders."""
    from .conversations_page import messages_tab

    rendered = str(messages_tab().render())

    def present(text: str) -> bool:
        escaped = json.dumps(text)[1:-1].replace("\\", "\\\\")
        return text in rendered or escaped in rendered

    for text in (
        "Mensajes guardados",
        "Editar mensajes guardados",
        "Nueva plantilla",
        "Aún no tienes plantillas en esta cuenta",
        "Guardar",
        "Subir",
        "Bajar",
        "Editar",
        "Borrar",
        "No se puede deshacer",
        "plantillas en esta cuenta",
        "Nombre de la plantilla",
        "Mensaje de la plantilla",
        "{nombre}",
    ):
        assert present(text), text
    for handler in (
        "set_templates_menu_open",
        "load_templates",
        "apply_template",
        "open_templates_manager",
        "set_templates_manager_open",
        "start_new_template",
        "start_edit_template",
        "save_template",
        "ask_delete_template",
        "confirm_delete_template",
        "cancel_delete_template",
        "move_template",
        "template_fill_notice",
        "templates_counter",
    ):
        assert handler in rendered, handler


def test_the_picker_rows_fit_the_popover() -> None:
    """A Radix ghost button is `content-box`: at `width: 100%` its padding overflowed the
    popover into a horizontal scrollbar (2026-10-22). The row is `border-box` and its
    lines truncate as blocks."""
    import reflex as rx

    from .conversations_page import _template_item
    from .conversations_vm import TemplateVM

    template = TemplateVM(
        template_id="t1",
        title="Saludo",
        body="¡Hola!",
        preview="¡Hola!",
        is_default=True,
        is_first=True,
        is_last=True,
    )
    rendered = str(_template_item(rx.Var.create(template)).render())
    assert "border-box" in rendered
    assert "q-wa-ellipsis" in rendered and "block" in rendered


def test_the_composer_offers_quick_replies_and_template_buttons() -> None:
    """m-24789472 (phase 3): «Respuestas rápidas» among the tools with its panel, the
    picked template's buttons under the box, and the buttons editor in the manager."""
    from .conversations_page import messages_tab
    from .conversations_vm import (
        BUTTONS_HINT,
        BUTTONS_OFF_FORM_NOTICE,
        BUTTONS_OFF_NOTICE,
        QUICK_REPLIES_HINT,
        QUICK_REPLIES_WITH_BUTTONS,
    )

    rendered = str(messages_tab().render())

    def present(text: str) -> bool:
        escaped = json.dumps(text)[1:-1].replace("\\", "\\\\")
        return text in rendered or escaped in rendered

    for text in (
        "Botones",  # D5: Instagram's quick replies (m-25027374)
        "Nuevo botón",
        "Agregar",
        "Cerrar los botones",  # D5 (m-25027374)
        "Quitar este botón",
        "Botones que van con este mensaje",
        "Enviar sin botones",
        "Botones (opcional)",
        "Agregar botón",
        "Texto del botón",
        "Qué hace el botón",
        "Responder con un toque",
        "Abrir una página",
        "Quitar el botón",
        "Enlace que abre el botón",
        QUICK_REPLIES_HINT,
        QUICK_REPLIES_WITH_BUTTONS,
        BUTTONS_HINT,
        BUTTONS_OFF_NOTICE,
        BUTTONS_OFF_FORM_NOTICE,
    ):
        assert present(text), text
    for handler in (
        "toggle_quick_replies",
        "set_quick_reply_input",  # «Agregar» submits a form: its handler lives in a hook
        "remove_quick_reply",
        "drop_applied_buttons",
        "add_template_button",
        "remove_template_button",
        "set_template_button_kind",
        "set_template_button_title",
        "set_template_button_url",
        "template_form_body_error",
        "buttons_will_send",
        "kind_note",
    ):
        assert handler in rendered, handler


def test_no_session_is_never_confused_with_a_closed_window() -> None:
    """`WindowClosed` and `CapabilityUnavailable` subclass `PermissionError`: the send
    handlers signal a missing session with their own exception, so a closed window or
    a feature switched off is never worded as «vuelve a iniciar sesión»."""
    source = (_HERE / "conversations_state.py").read_text(encoding="utf-8")
    assert "raise PermissionError" not in source
    assert "except PermissionError" not in source


def test_picking_a_template_cannot_send() -> None:
    """B5 by construction: the picker's handler calls no send path of the gateway."""
    tree = ast.parse((_HERE / "conversations_state.py").read_text(encoding="utf-8"))
    handler = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "apply_template"
    )
    called = {
        node.attr
        for node in ast.walk(handler)
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load)
    }
    assert "render_template" in called
    sends = {"reply", "reply_media", "reply_sticker", "send_reply", "press_send", "send_heart"}
    assert not called & sends


def test_the_dm_send_button_says_enviar_like_whatsapp() -> None:
    """m-25017173: the Instagram DM composer's send button reads «Enviar», the same word
    as WhatsApp's; «Sugerir respuesta» stays."""
    import inspect

    from . import conversations_page
    from .conversations_vm import SEND_LABEL
    from .whatsapp_chats_vm import SEND_LABEL as WHATSAPP_SEND_LABEL

    assert SEND_LABEL == "Enviar" == WHATSAPP_SEND_LABEL
    source = inspect.getsource(conversations_page._live_composer)
    # m-25027374: «Enviar» is the shared reply box's `send_button` (`reply_box_vm`).
    from .reply_box_vm import SEND_LABEL as BOX_SEND_LABEL

    assert BOX_SEND_LABEL == "Enviar"
    assert "send_button(" in source and '"Responder"' not in source
    # m-25249767: «Sugerir respuesta» moved from the box's tools to the panel
    assert "SUGGEST_LABEL" not in source
    assert "SUGGEST_LABEL" in inspect.getsource(conversations_page._suggest_ask)


def test_the_suggestions_panel_branches_m25249767() -> None:
    """UX review of m-25249767: the locked reason in the card and the empty state, the
    opening state, the unnamed-claims review line, one count for strip and toggle, and
    the column closed while no chat is open."""
    import inspect

    from . import conversations_page as page
    from . import responder_page

    rendered = str(page.messages_assistant())
    for text in (page.SUGGEST_OPENING, page.SUGGEST_REVIEW_UNNAMED, page.SUGGEST_LOCKED_TEXT):
        assert json.dumps(text)[1:-1] in rendered or text in rendered, text
    assert "account_blocked_notice" in rendered and "window_closed_notice" in rendered
    assert "conv_loading_for" in rendered and "assist_opened" in rendered
    header = inspect.getsource(responder_page.responder_header)
    assert "messages_assist_count()" in header and "messages_assist_idle()" in header
    css = (Path(__file__).parent.parent / "assets" / "qualify-inbox.css").read_text("utf-8")
    assert '.q-assist[data-open="true"]) .q-wa-chats--open .q-wa-chats__list' in css
