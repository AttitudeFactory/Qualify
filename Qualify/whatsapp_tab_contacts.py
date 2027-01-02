"""`/whatsapp` → Contactos tab (WA-19, QUA-218): the opt-ins (who agreed to receive this
business's WhatsApp messages), the import from the lead form, manual add and revoke.

Same hook as the other tabs: rendered only while active, inside the shell's box keyed by
the number; the root's `on_mount` loads (opt-ins are tenant-wide, so a number switch
costs no second read). The page never talks to the provider — only to the state.
"""

from __future__ import annotations

import reflex as rx

from .ui import (
    callout,
    card,
    choice_chip,
    drawer,
    empty_state,
    filter_row,
    form_field,
    mono,
    refresh_button,
    retry_callout,
    signal_pill,
    skeleton_rows,
    tag,
)
from .ui import tokens as T
from .ui.overview import card_line, table_or_cards
from .whatsapp_contacts_state import _NO_SESSION
from .whatsapp_contacts_state import WhatsAppContactsState as S
from .whatsapp_contacts_vm import FILTERS, IMPORT_CONDITION, OptInVM
from .whatsapp_marketing_ui import (
    confirm_action,
    section_head,
)


def _revoke_action(o: OptInVM, *, tap: bool = False) -> rx.Component:
    """`tap=True` on a phone card: a full-width, 44 px target (N12)."""
    sizing = (
        {"size": "2", "width": "100%", "min_height": "44px", "variant": "ghost", "margin": "0"}
        if tap
        else {"size": "1", "white_space": "nowrap", "min_height": "44px", "variant": "soft"}
    )
    return confirm_action(
        rx.button(
            rx.icon("user-x", size=T.ICON_SM),
            "Quitar de la lista",
            loading=S.revoking_phone == o.phone,
            **sizing,
            **T.tone_scheme("neutral"),
        ),
        title="Quitar de la lista",
        description=rx.text(
            rx.text.strong(o.phone),
            " deja de recibir tus promociones. Solo vuelve a estar activo si da un "
            "consentimiento nuevo.",
        ),
        verb="Quitar de la lista",
        on_confirm=S.revoke_phone(o.phone),
    )


def _row(o: OptInVM) -> rx.Component:
    return rx.table.row(
        rx.table.cell(
            rx.vstack(
                mono(o.phone, weight="medium"),
                rx.cond(
                    o.brand != "", rx.text(o.brand, size="1", color=T.TEXT_MUTED), rx.fragment()
                ),
                spacing="0",
                align_items="start",
            )
        ),
        rx.table.cell(tag(o.source_label)),
        rx.table.cell(rx.text(o.captured_at, size="1", color=T.TEXT_MUTED, class_name="q-nums")),
        rx.table.cell(
            rx.vstack(
                signal_pill(o.status_label, o.status_tone),
                rx.cond(
                    o.revoked_detail != "",
                    rx.text(o.revoked_detail, size="1", color=T.TEXT_MUTED),
                    rx.fragment(),
                ),
                spacing="1",
                align_items="start",
            )
        ),
        rx.table.cell(
            # In full, wrapped: nothing only on hover (qualify-ux §5), tablets included.
            rx.text(
                "Aceptó: «" + o.consent_text + "»",
                size="1",
                color=T.TEXT_MUTED,
                white_space="normal",
                max_width="28rem",
            )
        ),
        rx.table.cell(rx.cond(o.is_active, _revoke_action(o), rx.fragment())),
        align="center",
    )


def _contact_card(o: OptInVM) -> rx.Component:
    """Phone (m-24842998): the number, where it came from, its state and the text the
    person accepted, in full (no tooltip: nothing only on hover, N12)."""
    return card(
        rx.vstack(
            card_line(mono(o.phone, weight="medium"), signal_pill(o.status_label, o.status_tone)),
            rx.cond(o.brand != "", rx.text(o.brand, size="1", color=T.TEXT_MUTED), rx.fragment()),
            card_line(
                tag(o.source_label),
                rx.text(o.captured_at, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
            ),
            rx.cond(
                o.revoked_detail != "",
                rx.text(o.revoked_detail, size="1", color=T.TEXT_MUTED),
                rx.fragment(),
            ),
            rx.cond(
                o.consent_text != "",
                rx.text("Aceptó: «" + o.consent_text + "»", size="1", color=T.TEXT_MUTED),
                rx.fragment(),
            ),
            rx.cond(o.is_active, _revoke_action(o, tap=True), rx.fragment()),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        padding="1rem",
    )


def _contacts_list() -> rx.Component:
    return table_or_cards(
        _table(),
        rx.vstack(rx.foreach(S.opt_ins, _contact_card), spacing="3", width="100%"),
    )


def _table() -> rx.Component:
    return rx.box(
        rx.table.root(
            rx.table.header(
                rx.table.row(
                    rx.table.column_header_cell("Número"),
                    rx.table.column_header_cell("Origen"),
                    rx.table.column_header_cell("Capturado"),
                    rx.table.column_header_cell("Estado"),
                    rx.table.column_header_cell("Texto aceptado"),
                    rx.table.column_header_cell(""),
                )
            ),
            rx.table.body(rx.foreach(S.opt_ins, _row)),
            variant="surface",
            width="100%",
        ),
        overflow_x="auto",
        width="100%",
    )


def _list() -> rx.Component:
    return rx.fragment(
        rx.cond(
            S.load_error != "",
            retry_callout(S.load_error, S.reload, session_lost=S.load_error == _NO_SESSION),
            rx.fragment(),
        ),
        rx.cond(
            S.ready,
            rx.cond(
                S.has_opt_ins,
                _contacts_list(),
                rx.cond(
                    S.load_error != "",
                    rx.fragment(),
                    empty_state(
                        "users",
                        "Aún no tienes clientes que aceptaron recibir tus promociones",
                        "Solo puedes enviar promociones a quien aceptó recibir mensajes de "
                        "WhatsApp de tu negocio. Impórtalos del formulario de clientes "
                        "interesados o agrégalos a mano.",
                        # N8 (m-24842961).
                        action=rx.button(
                            rx.icon("user-plus", size=16),
                            "Agregar cliente",
                            on_click=S.open_add,
                            variant="soft",
                            size="3",
                            min_height="44px",
                        ),
                        card=True,
                    ),
                ),
            ),
            rx.cond(
                S.failed,
                rx.fragment(),
                skeleton_rows(4, height="3rem"),
            ),
        ),
    )


def _import_action() -> rx.Component:
    return confirm_action(
        rx.button(
            rx.icon("download", size=16),
            "Importar del formulario de clientes interesados",
            loading=S.importing,
            on_click=S.prepare_import,
            variant="soft",
            size="2",
            min_height="44px",
            height="auto",
            padding_y="0.5rem",
            max_width="100%",
            flex_shrink="1",
            white_space="normal",
            **T.tone_scheme("neutral"),
        ),
        title="Importar del formulario de clientes interesados",
        description=rx.vstack(
            rx.text(IMPORT_CONDITION, weight="medium"),
            rx.text(
                "Cada cliente interesado que aceptó se agrega con el texto del formulario y la "
                "fecha en que lo aceptó. Quien escribió STOP después no se reactiva.",
                size="2",
                color=T.TEXT_MUTED,
            ),
            rx.cond(
                S.lead_consent != "",
                rx.vstack(
                    rx.text("Texto actual del formulario", size="1", color=T.TEXT_MUTED),
                    rx.blockquote(S.lead_consent, size="2"),
                    spacing="1",
                    width="100%",
                ),
                rx.text(
                    "Tu negocio aún no tiene formulario de clientes interesados.",
                    size="2",
                    color=T.TEXT_MUTED,
                ),
            ),
            spacing="3",
            align_items="start",
        ),
        verb="Importar",
        on_confirm=S.run_import,
        tone="accent",
    )


def _add_drawer() -> rx.Component:
    return drawer(
        rx.vstack(
            callout(
                "Meta exige que la persona haya aceptado recibir mensajes de WhatsApp de tu "
                "negocio, nombrándolo. Guarda aquí el texto exacto que aceptó.",
                "info",
            ),
            form_field(
                "Número de WhatsApp",
                rx.input(
                    value=S.add_phone,
                    on_change=S.set_add_phone,
                    placeholder="+57 300 1234567",
                    type="tel",
                    width="100%",
                ),
                "Con el indicativo del país.",
            ),
            form_field(
                "Texto que aceptó",
                rx.text_area(
                    value=S.add_consent,
                    on_change=S.set_add_consent,
                    rows="4",
                    width="100%",
                ),
                "Debe nombrar a tu negocio y decir que recibirá mensajes de WhatsApp.",
            ),
            rx.cond(S.add_error != "", callout(S.add_error, "warn"), rx.fragment()),
            spacing="4",
            width="100%",
            align_items="start",
        ),
        open=S.add_open,
        on_open_change=S.set_add_open,
        title="Agregar cliente",
        description="Un número que te dio su consentimiento fuera de Qualify.",
        footer=rx.hstack(
            rx.spacer(),
            rx.button(
                rx.icon("user-plus", size=16),
                "Agregar cliente",
                on_click=S.submit_add,
                loading=S.adding,
                size="3",
                min_height="44px",
            ),
            width="100%",
        ),
        icon="user-plus",
    )


def add_contact_button() -> rx.Component:
    """The header's solid action on the tab «Clientes que aceptaron» (§12.1)."""
    return rx.button(
        rx.icon("user-plus", size=T.ICON_MD),
        "Agregar cliente",
        on_click=S.open_add,
        size="3",
        min_height=T.TAP,
    )


def contacts_tab() -> rx.Component:
    return rx.vstack(
        callout(S.banner, S.banner_tone, hide_empty=True),
        section_head(
            "Clientes que aceptaron",
            refresh_button(S.reload, loading=S.loading),
            _import_action(),
        ),
        rx.text(
            "Solo estos números pueden recibir tus promociones. Si alguien responde BAJA, "
            "deja de recibir tus promociones.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        filter_row(
            *[
                choice_chip(label, selected=S.view_filter == key, on_click=S.set_filter(key))
                for key, label in FILTERS
            ],
            label="Qué clientes ver",
        ),
        _list(),
        _add_drawer(),
        spacing="4",
        width="100%",
        align_items="start",
        on_mount=S.ensure_loaded,
    )
