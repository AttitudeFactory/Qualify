"""Connections screen components + page (C-06).

Status colors follow the design-system tones (docs/design-system.md §3.2): reserved
ok/warn/error hues, each shipped with an icon AND a text label (never color-alone).
Built on the `ui` shell (`app_shell` / `page_header` / `page_body`).
"""

from __future__ import annotations

import reflex as rx

from .ad_accounts_ui import ad_accounts_panel
from .connection_copy import (
    ACCESS_HELP,
    DISCONNECTED_NOTICE,
    NO_ACCESS,
    PERMISSION_MISSING_NOTICE,
    RECONNECT_ACTION,
    WHATSAPP_SUPPORT_ACTION,
)
from .connections_state import (
    _NO_TENANTS,
    GUIDE_ELEMENT_ID,
    GUIDE_STEPS_ELEMENT_ID,
    ConnectionsState,
)
from .connections_vm import (
    CONNECT_REQUIREMENTS,
    CONNECTED_BODY,
    CONNECTED_TITLE,
    GUIDE_INTRO,
    INSTAGRAM_GUIDE_TOGGLE,
    INSTAGRAM_INVITE_BODY,
    INSTAGRAM_INVITE_TITLE,
    STATUS_LABELS,
    WHATSAPP_RECONNECT_HINT,
    CapabilityVM,
    ConnectionHintVM,
    ConnectionVM,
    ConnectRequirementVM,
)
from .tiktok_state import TikTokConnectionsState
from .ui import (
    app_shell,
    callout,
    card,
    drawer,
    page_body,
    page_header,
    platform_badge,
    retry_callout,
    skeleton_card,
    tag,
    tone_badge,
)
from .ui import tokens as T


def status_badge(status: rx.Var[str]) -> rx.Component:
    """Conectada | Desconectada — icon + words, never colour
    alone, and never the FSM's own words (m-24842969)."""
    return rx.match(
        status,
        *[
            (key, tone_badge(label, tone, icon=icon, size="2"))
            for key, (label, tone, icon) in STATUS_LABELS.items()
        ],
        tone_badge("Sin verificar", "neutral", size="2"),
    )


def _data_access_badge(state: rx.Var[str], message: rx.Var[str]) -> rx.Component:
    """QUA-91: the data-access-window warning — deliberately independent of
    `status_badge` above. Never implies the connection itself is broken (that is
    `status == "degraded"`, a real evidence-based `is_valid=false`, rendered
    separately); distinct icons on purpose (`hourglass`/`calendar-x`, never
    `triangle-alert`) so the two signals are never visually conflated."""
    return rx.match(
        state,
        ("warning_soon", tone_badge(message, "warn", icon="hourglass", size="1")),
        ("warning_overdue", tone_badge(message, "warn", icon="calendar-x", size="1")),
        rx.fragment(),
    )


def verify_now_button(conn: ConnectionVM) -> rx.Component:
    """QUA-91: one on-demand `/debug_token` check («Comprobar ahora»). Shown only for an
    `active` connection, inside «Más detalles» — the whole point is to catch a problem
    BEFORE it degrades. Manual only: nothing renders or fires this on a timer.

    `loading=` is keyed to THIS card's id (`checking_connection_ids.contains(conn.id)`),
    so a click on one card never shows every other card's button as busy too."""
    return rx.button(
        rx.icon("refresh-cw", size=15),
        "Comprobar ahora",
        on_click=ConnectionsState.check_health_now(conn.id),
        loading=ConnectionsState.checking_connection_ids.contains(conn.id),
        variant="soft",
        **T.tone_scheme("neutral"),
        size="3",
        min_height=T.TAP,
    )


def _scope_chip(label: rx.Var[str]) -> rx.Component:
    return tag(label)


def _enabled_capability(cap: CapabilityVM) -> rx.Component:
    return rx.hstack(
        rx.icon("circle-check", size=15, color=T.tone_color("ok", 9)),
        rx.text(cap.label, size="2"),
        spacing="2",
        align="center",
        width="100%",
    )


def _disabled_capability(cap: CapabilityVM) -> rx.Component:
    return rx.hstack(
        rx.icon("circle-x", size=15, color=T.TEXT_FAINT),
        rx.vstack(
            rx.text(cap.label, size="2", color=T.TEXT_MUTED),
            rx.text(cap.reason, size="1", color=T.TEXT_MUTED),
            spacing="0",
            align_items="start",
        ),
        spacing="2",
        align="start",
        width="100%",
    )


def _whatsapp_reconnect_hint() -> rx.Component:
    """WA-05: ask the team through support; never start Facebook OAuth for WhatsApp."""
    return callout(
        rx.vstack(
            rx.text(f"Tu WhatsApp se desconectó. {WHATSAPP_RECONNECT_HINT}.", size="2"),
            rx.button(
                WHATSAPP_SUPPORT_ACTION,
                on_click=ConnectionsState.open_support,
                variant="soft",
                size="3",
                min_height=T.TAP,
                height="auto",
                padding_y="0.5rem",
                **T.tone_scheme("warn"),
            ),
            spacing="3",
            align_items="start",
        ),
        "warn",
    )


def degraded_banner(conn: ConnectionVM) -> rx.Component:
    """Actionable degraded state — a Reconnect BUTTON, not a decorative icon.

    The button carries no connection id: reconnecting re-runs the C-04 authorization
    flow for the tenant, and the grant that comes back is matched to the existing row
    by account. `conn` is read only for its platform (WA-05): a WhatsApp card gets the
    administrative hint instead of the button.
    """
    return rx.cond(
        conn.platform == "whatsapp",
        _whatsapp_reconnect_hint(),
        _reconnect_banner("refresh-cw"),
    )


def revoked_banner(conn: ConnectionVM) -> rx.Component:
    return rx.cond(
        conn.platform == "whatsapp",
        _whatsapp_reconnect_hint(),
        _reconnect_banner("plug", icon="circle-x"),
    )


def _access_help_button() -> rx.Component:
    """«¿No tienes acceso a ese Facebook? Pide ayuda»: its text wraps instead of running past
    the card on a phone."""
    return rx.button(
        ACCESS_HELP,
        on_click=ConnectionsState.open_support,
        variant="ghost",
        size="2",
        min_height=T.TAP,
        height="auto",
        white_space="normal",
        text_align="left",
        margin="0",
        padding_x="0",
        class_name="q-underline-light",
    )


def _reconnect_banner(button_icon: str, icon: str | None = None) -> rx.Component:
    """The `warn` callout of a degraded or revoked Instagram/Facebook account: what happened,
    «Volver a conectar» (`soft`, a card's own action — never the page's one solid, P3) and
    the way to ask for help, stacked so nothing runs past a 375 px card."""
    return callout(
        rx.vstack(
            rx.text(DISCONNECTED_NOTICE, size="2"),
            rx.button(
                rx.icon(button_icon, size=15),
                RECONNECT_ACTION,
                on_click=ConnectionsState.start_connect_flow,
                variant="soft",
                size="3",
                min_height=T.TAP,
                **T.tone_scheme("warn"),
            ),
            _access_help_button(),
            spacing="3",
            align="start",
            width="100%",
        ),
        "warn",
        icon=icon,
    )


def _hint_row(hint: ConnectionHintVM) -> rx.Component:
    """One missing thing: what, why, and «Ver el paso N» — which opens the guide on
    exactly that step (`show_guide_step`), so the card and the guide share numbers."""
    return rx.vstack(
        rx.text(hint.title, size="2", weight="medium", color=T.TEXT_STRONG),
        rx.text(hint.detail, size="2"),
        rx.button(
            rx.icon("list-checks", size=T.ICON_SM),
            "Ver el paso ",
            hint.step_number,
            on_click=ConnectionsState.show_guide_step(hint.step_key),
            variant="ghost",
            size="2",
            min_height=T.TAP,
            color_scheme="gray",
        ),
        spacing="1",
        align_items="start",
        width="100%",
    )


def _hints_callout(conn: ConnectionVM) -> rx.Component:
    """«A esta cuenta le falta algo» (m-24840590): only on an active Instagram card,
    only for what the stored permissions show (`connection_hints`). One reconnect
    button for all of them — the fix is the same Meta window, asked again with
    `rerequest` so what was unticked comes back. `soft`, never the page's solid."""
    return callout(
        rx.vstack(
            rx.text(PERMISSION_MISSING_NOTICE, size="2"),
            rx.foreach(conn.hints, _hint_row),
            rx.button(
                rx.icon("refresh-cw", size=15),
                "Volver a conectar",
                on_click=ConnectionsState.reconnect_for_permissions,
                variant="soft",
                size="3",
                min_height=T.TAP,
                **T.tone_scheme("warn"),
            ),
            _access_help_button(),
            spacing="3",
            align_items="start",
            width="100%",
        ),
        "warn",
        icon="list-checks",
    )


def disconnect_action(conn: ConnectionVM) -> rx.Component:
    """Disconnect with confirmation — fires the C-03 `-> revoked` transition."""
    return rx.alert_dialog.root(
        rx.alert_dialog.trigger(
            rx.button(
                rx.icon("unplug", size=15),
                "Desconectar",
                variant="soft",
                **T.tone_scheme("neutral"),
                size="3",
                min_height=T.TAP,
            ),
        ),
        rx.alert_dialog.content(
            rx.alert_dialog.title("¿Desconectar esta cuenta?"),
            rx.alert_dialog.description(_disconnect_description(conn)),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        "Cancelar",
                        variant="soft",
                        size="3",
                        min_height=T.TAP,
                        **T.tone_scheme("neutral"),
                    ),
                ),
                rx.alert_dialog.action(
                    # The confirmation of a destructive action: solid in the error
                    # tone (docs/design-system.md §5.5) — the dialog's own one solid.
                    rx.button(
                        "Desconectar",
                        on_click=ConnectionsState.disconnect_connection(conn.id),
                        size="3",
                        min_height=T.TAP,
                        **T.tone_scheme("error"),
                    ),
                ),
                spacing="3",
                margin_top="1rem",
                justify="end",
                wrap="wrap",
            ),
        ),
    )


def _disconnect_description(conn: ConnectionVM) -> rx.Component:
    """Explain the scheduled deletion only for platforms that support this purge."""
    return rx.cond(
        conn.platform == "whatsapp",
        rx.text(
            "Ya no podrás publicar ni ver los comentarios de ",
            rx.text.strong(conn.external_username),
            " desde Qualify. Puedes conectarla de nuevo cuando quieras.",
            as_="span",
        ),
        rx.text(
            "Al desconectar, ya no podrás publicar ni ver comentarios o mensajes nuevos de ",
            rx.text.strong(conn.external_username),
            " desde Qualify. En un máximo de 30 días desde que desconectes la cuenta, "
            "eliminaremos los comentarios y mensajes guardados de esta cuenta. Si la vuelves "
            "a conectar antes de que empiece "
            "la eliminación, se cancela este borrado programado. Se conservarán las "
            "publicaciones que creaste en Qualify y los archivos de tu marca.",
            as_="span",
        ),
    )


def _ability_line(label: str, value: rx.Var[str], icon: str, tone: str) -> rx.Component:
    """«Puedes: publicar · ver comentarios» — the label carries the meaning, the icon
    only repeats it (never colour alone)."""
    return rx.hstack(
        rx.icon(icon, size=16, color=T.tone_color(tone, 9), flex_shrink="0", margin_top="2px"),
        rx.text(rx.text.strong(label), " ", value, size="2"),
        spacing="2",
        align="start",
        width="100%",
    )


def _how_to_enable(conn: ConnectionVM) -> rx.Component:
    """«Cómo activarlo»: the guide step that turns the missing things on — or, for a
    WhatsApp number (connected by the Qualify team), «Pedir ayuda 1:1»."""
    return rx.cond(
        conn.cannot_step_key != "",
        rx.button(
            rx.icon("list-checks", size=15),
            "Cómo activarlo",
            on_click=ConnectionsState.show_guide_step(conn.cannot_step_key),
            variant="ghost",
            size="2",
            min_height=T.TAP,
            color_scheme="gray",
        ),
        help_button("3"),
    )


def _ability_lines(conn: ConnectionVM) -> rx.Component:
    """The two lines the owner reads first (m-24842969): what works today, and what does
    not yet with the step that turns it on."""
    return rx.vstack(
        rx.cond(
            conn.can_do != "",
            _ability_line("Puedes:", conn.can_do, "circle-check", "ok"),
            rx.fragment(),
        ),
        rx.cond(
            conn.cannot_do != "",
            rx.vstack(
                _ability_line("Todavía no puedes:", conn.cannot_do, "circle-minus", "warn"),
                # One way out per problem: when the hints callout below already offers
                # the fix, «Cómo activarlo» would be a second button for the same thing.
                rx.cond(conn.hints.length() > 0, rx.fragment(), _how_to_enable(conn)),
                spacing="1",
                align_items="start",
                width="100%",
            ),
            rx.fragment(),
        ),
        spacing="2",
        align_items="start",
        width="100%",
    )


def _detail_row(icon: str, label: str, value: rx.Var[str]) -> rx.Component:
    return rx.hstack(
        rx.icon(icon, size=14, color=T.TEXT_FAINT, flex_shrink="0", margin_top="3px"),
        rx.text(label, value, size="2", color=T.TEXT_MUTED),
        spacing="2",
        align="start",
    )


def _details(conn: ConnectionVM) -> rx.Component:
    """«Más detalles»: dates, permissions and the full list — for whoever wants them,
    out of the owner's first read (m-24842969)."""
    from .whatsapp_page import number_card_details  # noqa: PLC0415 — see `connection_card`
    from .whatsapp_state import WhatsAppState  # noqa: PLC0415

    return rx.vstack(
        _detail_row("building-2", "Negocio: ", conn.brand),
        _detail_row("clock", "Conectada: ", conn.last_verified_at),
        _detail_row("refresh-cw", "Última comprobación: ", conn.last_health_checked_at),
        # m-25027373: a WhatsApp number's facts and its «Verificar ahora» (which also
        # covers «Comprobar ahora»), from what was «Tu número › Estado».
        # Review C5: a card whose number could not be read keeps its own check.
        rx.cond(
            (conn.platform == "whatsapp") & WhatsAppState.number_ids.contains(conn.id),
            number_card_details(conn.id),
            rx.cond(conn.status == "active", verify_now_button(conn), rx.fragment()),
        ),
        rx.cond(
            conn.granted_scopes.length() > 0,
            rx.vstack(
                rx.text("Permisos que diste", size="1", color=T.TEXT_MUTED),
                rx.hstack(
                    rx.foreach(conn.granted_scopes, _scope_chip),
                    spacing="2",
                    wrap="wrap",
                ),
                spacing="1",
                align_items="start",
                width="100%",
            ),
            rx.fragment(),
        ),
        rx.cond(
            conn.enabled_capabilities.length() > 0,
            rx.vstack(
                rx.text("Funciona", size="1", color=T.TEXT_MUTED),
                rx.foreach(conn.enabled_capabilities, _enabled_capability),
                spacing="2",
                align_items="start",
                width="100%",
            ),
            rx.fragment(),
        ),
        rx.cond(
            conn.disabled_capabilities.length() > 0,
            rx.vstack(
                rx.text("Todavía no funciona", size="1", color=T.TEXT_MUTED),
                rx.foreach(conn.disabled_capabilities, _disabled_capability),
                spacing="2",
                align_items="start",
                width="100%",
            ),
            rx.fragment(),
        ),
        spacing="3",
        align_items="start",
        width="100%",
    )


def _details_toggle(conn: ConnectionVM) -> rx.Component:
    is_open = ConnectionsState.open_detail_ids.contains(conn.id)
    return rx.button(
        rx.icon(rx.cond(is_open, "chevron-up", "chevron-down"), size=15),
        rx.cond(is_open, "Menos detalles", "Más detalles"),
        on_click=ConnectionsState.toggle_details(conn.id),
        variant="ghost",
        size="2",
        min_height=T.TAP,
        color_scheme="gray",
        aria_expanded=is_open,
    )


def connection_card(conn: ConnectionVM) -> rx.Component:
    """One account, read in this order (m-24842969): which account and whether it works
    (in words), what it can and cannot do yet, the fix when something is off, and only
    then — behind «Más detalles» — dates and permissions.

    m-25027373 (BU-A10): a WhatsApp number's card also carries what was «Tu número ›
    Estado» (its line, «Avisar al equipo de Qualify», «Verificar ahora» and its facts)
    and the way to its «Actividad». Imported here: `whatsapp_page` pulls in modules that
    import this one."""
    from .whatsapp_page import number_card_activity_link, number_card_status  # noqa: PLC0415

    return card(
        rx.vstack(
            # One column on a phone (N12): the name and the state wrap instead of
            # squeezing each other.
            rx.flex(
                rx.hstack(
                    platform_badge(conn.platform),
                    rx.heading(
                        conn.external_username, size="4", as_="h2", overflow_wrap="anywhere"
                    ),
                    spacing="2",
                    align="center",
                    min_width="0",
                ),
                rx.cond(
                    (conn.status == "active") & (conn.hints.length() > 0),
                    tone_badge(NO_ACCESS, "warn", icon="lock-keyhole", size="2"),
                    status_badge(conn.status),
                ),
                justify="between",
                align="center",
                wrap="wrap",
                spacing="2",
                width="100%",
            ),
            _ability_lines(conn),
            # QUA-91: independent of the FSM-driven banners below.
            # «vence en N días» on an account that is already disconnected contradicts it.
            rx.cond(
                conn.status == "active",
                _data_access_badge(conn.data_access_state, conn.data_access_message),
                rx.fragment(),
            ),
            # m-24840590: what this account is missing, each with its guide step.
            rx.cond(conn.hints.length() > 0, _hints_callout(conn), rx.fragment()),
            # Actionable banners per state.
            rx.cond(conn.status == "degraded", degraded_banner(conn), rx.fragment()),
            rx.cond(conn.status == "revoked", revoked_banner(conn), rx.fragment()),
            rx.cond(conn.platform == "whatsapp", number_card_status(conn.id), rx.fragment()),
            rx.cond(conn.platform == "instagram", ad_accounts_panel(conn), rx.fragment()),
            rx.divider(),
            rx.flex(
                rx.flex(
                    _details_toggle(conn),
                    rx.cond(
                        conn.platform == "whatsapp",
                        number_card_activity_link(conn.id),
                        rx.fragment(),
                    ),
                    align="center",
                    wrap="wrap",
                    spacing="4",
                ),
                rx.cond(
                    conn.status != "revoked",
                    rx.box(disconnect_action(conn), margin_left="auto"),
                    rx.fragment(),
                ),
                justify="between",
                align="center",
                wrap="wrap",
                spacing="2",
                width="100%",
            ),
            rx.cond(
                ConnectionsState.open_detail_ids.contains(conn.id),
                _details(conn),
                rx.fragment(),
            ),
            spacing="3",
            align_items="start",
            width="100%",
        ),
        padding="1.25rem",
    )


def _instagram_invite_card() -> rx.Component:
    """No Instagram yet (m-24945912): one more card in the list, read like WhatsApp's and
    TikTok's — the network, the benefit, the one way to get it — with the four steps folded
    behind «¿Cómo preparo mi Instagram?». «Conectar cuenta» is solid: the page's one solid
    (P3), Instagram being the network everything else on Qualify runs on."""
    is_open = ConnectionsState.checklist_open
    return card(
        rx.vstack(
            rx.hstack(
                platform_badge("instagram"),
                platform_badge("facebook"),
                spacing="2",
                align="center",
                wrap="wrap",
            ),
            rx.heading(INSTAGRAM_INVITE_TITLE, size="4", as_="h2"),
            rx.text(INSTAGRAM_INVITE_BODY, size="2"),
            rx.button(
                rx.icon("plus", size=16),
                "Conectar cuenta",
                on_click=ConnectionsState.start_connect_flow,
                size="3",
                min_height=T.TAP,
            ),
            rx.divider(),
            rx.button(
                rx.icon(rx.cond(is_open, "chevron-up", "chevron-down"), size=15),
                rx.cond(is_open, "Ocultar los pasos", INSTAGRAM_GUIDE_TOGGLE),
                on_click=ConnectionsState.toggle_checklist,
                variant="ghost",
                size="2",
                min_height=T.TAP,
                color_scheme="gray",
                aria_expanded=is_open,
                aria_controls=GUIDE_STEPS_ELEMENT_ID,
            ),
            rx.cond(
                is_open,
                rx.vstack(
                    rx.text(GUIDE_INTRO, size="2", color=T.TEXT_MUTED),
                    *_guide_rows(),
                    _guide_help_line(),
                    spacing="3",
                    align_items="start",
                    width="100%",
                    id=GUIDE_STEPS_ELEMENT_ID,
                ),
                rx.fragment(),
            ),
            spacing="3",
            align_items="start",
            width="100%",
        ),
        padding="1.25rem",
        id=GUIDE_ELEMENT_ID,
        scroll_margin_top=T.SCROLL_MARGIN_TOP,
    )


def help_button(size: str = "2") -> rx.Component:
    """«Pedir ayuda 1:1» (QUA-202) — the same button wherever it appears (header,
    checklist, guided panel), always `soft`/neutral: it is never the page's one solid."""
    return rx.button(
        rx.icon("life-buoy", size=T.ICON_SM if size == "1" else 15),
        "Pedir ayuda 1:1",
        on_click=ConnectionsState.open_support,
        variant="soft",
        size=size,
        min_height=T.TAP,
        **T.tone_scheme("neutral"),
    )


def connections_topbar() -> rx.Component:
    # m-24842969: the ticket proposes «Tu Instagram y Facebook» as the title; N1 keeps
    # the h1 equal to the menu entry («Tus redes», `ui/layout.py`), so the networks are
    # named in the subtitle instead.
    # m-24921091: TikTok is named only where it can be connected (its app configured).
    return page_header(
        "Tus redes",
        rx.cond(
            TikTokConnectionsState.available,
            "Publica en Instagram y Facebook, revisa tu número de WhatsApp y envía tus "
            "videos a TikTok para terminarlos allá.",
            "Conecta tu Instagram y Facebook para publicar desde aquí, y revisa tu número "
            "de WhatsApp.",
        ),
        help_button(),
    )


def _action_error() -> rx.Component:
    """Error from a connect/disconnect action, shown ABOVE the list rather than
    replacing it: the connections on screen are still valid, one action failed."""
    return callout(ConnectionsState.action_error, "warn")


def connected_panel() -> rx.Component:
    """«Instagram conectado» (m-24842969, N3): the result in plain words, ONE solid
    button to the next job — back to where the owner came from (`?volver=`, N4) or on to
    «Crear una publicación» — and a soft one to stay and look at the account."""
    return callout(
        rx.vstack(
            rx.heading(CONNECTED_TITLE, size="4", as_="h2"),
            rx.text(CONNECTED_BODY, size="2"),
            rx.flex(
                rx.button(
                    rx.icon("sparkles", size=16),
                    ConnectionsState.continue_label,
                    on_click=ConnectionsState.continue_after_connect,
                    size="3",
                    min_height=T.TAP,
                ),
                rx.button(
                    "Ver mis redes",
                    on_click=ConnectionsState.dismiss_connected,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    **T.tone_scheme("neutral"),
                ),
                spacing="3",
                wrap="wrap",
                margin_top="0.25rem",
            ),
            spacing="2",
            align_items="start",
            width="100%",
        ),
        "ok",
        icon="circle-check",
    )


def _connect_notice() -> rx.Component:
    """The result of the OAuth round trip (QUA-123). `callout` takes its tone at compile
    time, so the runtime tone picks between three pre-built callouts."""
    message = ConnectionsState.connect_notice
    return rx.match(
        ConnectionsState.connect_notice_tone,
        ("ok", callout(message, "ok")),
        ("info", callout(message, "info")),
        callout(message, "warn"),
    )


# -- QUA-202: guided connection ----------------------------------------------------------


def _step_number(number: rx.Var | str, tone: str) -> rx.Component:
    """A small numbered disc. The number is the ordering cue, the text is the content —
    never a number alone (§8), never a colour alone."""
    return rx.badge(
        number,
        radius="full",
        variant="solid",
        size="1",
        min_width="1.5rem",
        justify_content="center",
        flex_shrink="0",
        class_name="q-nums",
        **T.tone_scheme(tone),
    )


def _step_row(step: rx.Var[str], index: rx.Var[int]) -> rx.Component:
    return rx.hstack(
        _step_number(index + 1, "warn"),
        rx.text(step, size="2"),
        spacing="3",
        align="start",
        width="100%",
    )


def connect_guidance_panel() -> rx.Component:
    """The dead-end result as a path, not a sentence (§6.3: the fix lives inside the
    callout). What happened, the steps for exactly this case, and the two actions —
    «Volver a conectar» (with `rerequest` when the Page picker must come back) and
    «Pedir ayuda 1:1»."""
    return callout(
        rx.vstack(
            rx.heading(ConnectionsState.guidance_title, size="4", as_="h2"),
            rx.text(ConnectionsState.guidance_summary, size="2"),
            rx.vstack(
                rx.foreach(ConnectionsState.guidance_steps, _step_row),
                spacing="2",
                width="100%",
                margin_top="0.25rem",
            ),
            rx.hstack(
                rx.button(
                    rx.icon("refresh-cw", size=15),
                    "Volver a conectar",
                    on_click=ConnectionsState.retry_connect,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    **T.tone_scheme("warn"),
                ),
                help_button(),
                spacing="3",
                wrap="wrap",
                margin_top="0.25rem",
            ),
            spacing="3",
            align_items="start",
            width="100%",
        ),
        "warn",
        icon="triangle-alert",
    )


def _requirement_row(requirement: ConnectRequirementVM, number: int) -> rx.Component:
    """One of the three pre-flight requirements, with its steps behind «¿Cómo lo hago?».
    Static content, dynamic open/closed: `CONNECT_REQUIREMENTS` is a Python list, so the
    rows are built at compile time and only the toggle lives in state."""
    is_open = ConnectionsState.expanded_requirement == requirement.key
    steps = rx.vstack(
        *[
            rx.hstack(
                _step_number(str(i + 1), "accent"),
                rx.text(step, size="2"),
                spacing="3",
                align="start",
                width="100%",
            )
            for i, step in enumerate(requirement.steps)
        ],
        spacing="2",
        width="100%",
        padding_top="0.5rem",
    )
    return rx.vstack(
        rx.hstack(
            _step_number(str(number), "accent"),
            rx.vstack(
                rx.text(requirement.title, size="3", weight="medium", color=T.TEXT_STRONG),
                rx.text(requirement.summary, size="2", color=T.TEXT_MUTED),
                # Under the text, not beside it (m-24840590): on a phone a side button
                # squeezed the title into a one-word column.
                rx.button(
                    rx.icon(rx.cond(is_open, "chevron-up", "chevron-down"), size=T.ICON_SM),
                    rx.cond(is_open, "Ocultar", "¿Cómo lo hago?"),
                    on_click=ConnectionsState.toggle_requirement(requirement.key),
                    variant="ghost",
                    size="2",
                    min_height=T.TAP,
                    color_scheme="gray",
                    aria_expanded=is_open,
                    margin_top="0.375rem",
                ),
                spacing="0",
                align_items="start",
                flex="1",
                min_width="0",
            ),
            spacing="3",
            align="start",
            width="100%",
        ),
        rx.cond(is_open, steps, rx.fragment()),
        spacing="0",
        align_items="start",
        width="100%",
    )


def _guide_rows() -> list[rx.Component]:
    """The four requirements, numbered, with a divider between them."""
    rows: list[rx.Component] = []
    for number, requirement in enumerate(CONNECT_REQUIREMENTS, start=1):
        if number > 1:
            rows.append(rx.divider())
        rows.append(_requirement_row(requirement, number))
    return rows


def _guide_help_line() -> rx.Component:
    return rx.hstack(
        rx.text(
            "¿Tienes dudas? Una persona del equipo lo revisa contigo.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        rx.spacer(),
        help_button(),
        width="100%",
        align="center",
        wrap="wrap",
        spacing="3",
    )


def connect_requirements_card() -> rx.Component:
    """«Prepara tu Instagram»: the four things only the client can do (m-24840590),
    each with its steps in the Instagram app or Meta's window. A pre-flight hint (R4a),
    not a check — the screen cannot verify the Instagram side, and the copy never
    pretends to; the card hints cover what the stored permissions do show.

    m-24945912: shown on its own only for a business whose Instagram is already
    connected, when a card hint («Ver el paso N», «Cómo activarlo») asks for a step.
    Without Instagram the same steps live folded inside the Instagram card."""
    return card(
        rx.vstack(
            rx.hstack(
                rx.icon("list-checks", size=T.ICON_MD, color=T.tone_color("accent", 9)),
                rx.vstack(
                    rx.heading("Prepara tu Instagram", size="4", as_="h2"),
                    rx.text(GUIDE_INTRO, size="2", color=T.TEXT_MUTED),
                    spacing="0",
                    align_items="start",
                    flex="1",
                ),
                rx.button(
                    "Ocultar",
                    on_click=ConnectionsState.toggle_checklist,
                    variant="ghost",
                    size="2",
                    min_height=T.TAP,
                    color_scheme="gray",
                ),
                spacing="3",
                align="start",
                width="100%",
            ),
            *_guide_rows(),
            # Step 4 ends in «vuelve a conectarla»: the way to do it, right here. Soft —
            # the account card's own fix is the same button.
            rx.button(
                rx.icon("refresh-cw", size=15),
                RECONNECT_ACTION,
                on_click=ConnectionsState.reconnect_for_permissions,
                variant="soft",
                size="3",
                min_height=T.TAP,
            ),
            _guide_help_line(),
            spacing="3",
            align_items="start",
            width="100%",
        ),
        padding="1.25rem 1.5rem",
        id=GUIDE_ELEMENT_ID,
        # Scrolled into view by «Ver el paso N»: keep its top clear of the app bar.
        scroll_margin_top=T.SCROLL_MARGIN_TOP,
    )


def _support_field(label: str, control: rx.Component, hint: str | None = None) -> rx.Component:
    """Label above, help below (§5.6)."""
    return rx.vstack(
        rx.text(label, size="2", weight="medium"),
        control,
        *([rx.text(hint, size="1", color=T.TEXT_MUTED)] if hint else []),
        spacing="1",
        align_items="start",
        width="100%",
    )


def support_drawer() -> rx.Component:
    """«Pedir ayuda 1:1» (QUA-202): a short form, prefilled with the session's email,
    that files a ticket for the global support channel. The drawer's one solid button
    is its own (§5.8) — the page's solid stays «Conectar cuenta»."""
    return drawer(
        rx.vstack(
            rx.cond(
                ConnectionsState.support_error != "",
                callout(ConnectionsState.support_error, "error"),
                rx.fragment(),
            ),
            rx.cond(
                ConnectionsState.support_has_guidance,
                callout(
                    "Adjuntamos el resultado de tu último intento para que la persona que "
                    "te atienda llegue con el contexto.",
                    "info",
                ),
                rx.fragment(),
            ),
            _support_field(
                "Correo",
                rx.input(
                    value=ConnectionsState.support_email,
                    on_change=ConnectionsState.set_support_email,
                    type="email",
                    name="email",
                    required=True,
                    placeholder="tu@negocio.com",
                    width="100%",
                ),
                "Te escribimos aquí.",
            ),
            _support_field(
                "WhatsApp (opcional)",
                rx.input(
                    value=ConnectionsState.support_whatsapp,
                    on_change=ConnectionsState.set_support_whatsapp,
                    type="tel",
                    name="whatsapp",
                    placeholder="+58 412 000 0000",
                    width="100%",
                ),
                "Si prefieres que te llamemos o te escribamos por ahí.",
            ),
            _support_field(
                "Cuéntanos qué pasó (opcional)",
                rx.text_area(
                    value=ConnectionsState.support_message,
                    on_change=ConnectionsState.set_support_message,
                    placeholder="Ej.: no encuentro la opción de Página en mi Instagram.",
                    rows="4",
                    width="100%",
                ),
            ),
            spacing="4",
            width="100%",
            align_items="start",
        ),
        open=ConnectionsState.support_open,
        on_open_change=ConnectionsState.set_support_open,
        title="Pedir ayuda 1:1",
        icon="life-buoy",
        description=rx.cond(
            ConnectionsState.support_about_style,
            "Una persona del equipo de Qualify te contacta y revisa contigo el estilo de tu "
            "marca. Sin costo.",
            "Una persona del equipo de Qualify te contacta y deja la conexión lista "
            "contigo. Sin costo.",
        ),
        footer=rx.hstack(
            rx.button(
                "Cancelar",
                on_click=ConnectionsState.set_support_open(False),
                variant="soft",
                size="3",
                min_height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
            rx.spacer(),
            rx.button(
                rx.icon("send", size=15),
                "Enviar solicitud",
                on_click=ConnectionsState.submit_support,
                loading=ConnectionsState.support_sending,
                size="3",
                min_height=T.TAP,
            ),
            width="100%",
            align="center",
        ),
    )


def _connections_body() -> rx.Component:
    # m-24921091: imported here, not at module level — `tiktok_ui` reuses this module's
    # `status_badge`, so a top-level import would be circular.
    from .pinterest_ui import pinterest_connection_card
    from .tiktok_ui import tiktok_notices, tiktok_section  # noqa: PLC0415

    return page_body(
        rx.cond(
            ConnectionsState.connections_support_notice != "",
            callout(ConnectionsState.connections_support_notice, "ok", icon="life-buoy"),
            rx.fragment(),
        ),
        rx.cond(ConnectionsState.has_guidance, connect_guidance_panel(), rx.fragment()),
        rx.cond(
            ConnectionsState.connected_ok,
            connected_panel(),
            rx.cond(ConnectionsState.connect_notice != "", _connect_notice(), rx.fragment()),
        ),
        rx.cond(ConnectionsState.action_error != "", _action_error(), rx.fragment()),
        # m-24921091: the TikTok round trip's result and TikTok's own action errors.
        tiktok_notices(),
        rx.cond(ConnectionsState.show_guide_card, connect_requirements_card(), rx.fragment()),
        rx.cond(
            ConnectionsState.load_error != "",
            retry_callout(
                ConnectionsState.load_error,
                ConnectionsState.load_connections,
                session_lost=ConnectionsState.load_error == _NO_TENANTS,
            ),
            _loaded_body(),
        ),
        tiktok_section(),
        pinterest_connection_card(),
        support_drawer(),
    )


def _loaded_body() -> rx.Component:
    from .whatsapp_page import whatsapp_invite_card  # noqa: PLC0415 — see `connection_card`
    from .whatsapp_state import WhatsAppState  # noqa: PLC0415

    return rx.cond(
        ConnectionsState.is_loading,
        rx.vstack(skeleton_card(), skeleton_card(), spacing="4", width="100%"),
        # m-24945912: one list of network cards — Instagram (its card, or the invite to
        # connect it), WhatsApp, then TikTok — each with its badge, none under a heading.
        rx.vstack(
            rx.cond(ConnectionsState.show_instagram_invite, _instagram_invite_card()),
            rx.foreach(ConnectionsState.connections, connection_card),
            # m-25027373 (UX review U1): without a WhatsApp number, the way to ask for one.
            rx.cond(
                WhatsAppState.show_connect_invite
                & ~ConnectionsState.is_loading
                & ~ConnectionsState.has_whatsapp,
                whatsapp_invite_card(),
            ),
            spacing="4",
            width="100%",
        ),
    )


def connections_index() -> rx.Component:
    return app_shell(connections_topbar(), _connections_body())
