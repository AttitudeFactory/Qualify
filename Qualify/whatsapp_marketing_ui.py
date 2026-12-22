"""Small view helpers shared by the WA-18 tabs of `/whatsapp` (Plantillas, Contactos,
Campañas) and the Conexión metrics block.

They mirror `whatsapp_page.tone_pill`/`banner`/`_field`, which cannot be
imported from here: `whatsapp_page` imports these tabs, so the reverse import would be
circular. Same rules: a state is a TONE through `signal_pill`/`callout`, never a raw
Radix colour (docs/design-system.md §5.2).
"""

from __future__ import annotations

from typing import Any

import reflex as rx

from .ui import callout, tone_badge
from .ui import tokens as T

_TONES = ("ok", "warn", "error", "info", "neutral")


def order_form_help(label: str | rx.Var, message: str | rx.Var) -> rx.Component:
    """m-25362556: «Escríbenos y te lo dejamos listo» — the order form is set up by us.
    Opens the app's «Pedir ayuda 1:1» drawer right here (like `reconnect_panel`), with
    `message` written for the owner, so a menu or message being edited is never left."""
    # Imported here: `connections_page` is a page module; keep this helper import-light.
    from .connections_page import support_drawer  # noqa: PLC0415
    from .connections_state import (  # noqa: PLC0415
        SUPPORT_SCREEN_ORDER_FORM,
        ConnectionsState,
    )

    return rx.fragment(
        rx.button(
            rx.icon("life-buoy", size=T.ICON_SM),
            label,
            on_click=ConnectionsState.open_support_for(SUPPORT_SCREEN_ORDER_FORM, message),
            variant="soft",
            min_height="44px",
            **T.tone_scheme("neutral"),
        ),
        rx.cond(
            ConnectionsState.order_form_support_notice != "",
            callout(ConnectionsState.order_form_support_notice, "ok", icon="life-buoy"),
            rx.fragment(),
        ),
        support_drawer(),
    )


def tone_tag(label: rx.Var[str], tone: rx.Var[str], icon: str | None = None) -> rx.Component:
    """`tone_badge` for a Var tone — a cell that must be scanned."""
    return rx.match(
        tone,
        *[(t, tone_badge(label, t, icon=icon)) for t in _TONES[:-1]],
        tone_badge(label, "neutral", icon=icon),
    )


def tone_banner(message: rx.Var[str], tone: rx.Var[str]) -> rx.Component:
    """A `callout` in a Var tone, shown only when there is a message."""
    return rx.cond(
        message != "",
        rx.match(
            tone,
            *[(t, callout(message, t)) for t in _TONES[:-1]],
            callout(message, "neutral"),
        ),
        rx.fragment(),
    )


def ghost_refresh(label: str, on_click: Any, loading: rx.Var[bool] | bool = False) -> rx.Component:
    return rx.button(
        rx.icon("refresh-cw", size=T.ICON_SM),
        label,
        on_click=on_click,
        loading=loading,
        variant="ghost",
        size="1",
        min_height="44px",  # N12: a thumb target, also in the section heads
        **T.tone_scheme("neutral"),
    )


def confirm_action(
    trigger: rx.Component,
    *,
    title: str,
    description: str | rx.Var | rx.Component,
    verb: str,
    on_confirm: Any,
    tone: str = "error",
    dismiss: str | rx.Var = "Cancelar",
) -> rx.Component:
    """Destructive or irreversible action: alert dialog with the same verb on the title,
    the button and the toast (docs/design-system.md §6.2)."""
    return rx.alert_dialog.root(
        rx.alert_dialog.trigger(trigger),
        rx.alert_dialog.content(
            rx.alert_dialog.title(title),
            rx.alert_dialog.description(description, size="2"),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        dismiss, variant="soft", min_height="44px", **T.tone_scheme("neutral")
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(verb, on_click=on_confirm, min_height="44px", **T.tone_scheme(tone)),
                ),
                spacing="3",
                margin_top="1rem",
                justify="end",
            ),
        ),
    )


def section_head(title: str, *actions: rx.Component) -> rx.Component:
    return rx.hstack(
        rx.heading(title, size="3", as_="h2"),
        rx.spacer(),
        *actions,
        width="100%",
        align="center",
        wrap="wrap",
        spacing="2",
    )


# m-24842998 (N12): on a phone no table slides sideways. The same rows render twice —
# a `rx.table` from `md` up and one `card` per row below it — and CSS shows one.
_DESKTOP_ONLY = rx.breakpoints(initial="none", md="block")
_PHONE_ONLY = rx.breakpoints(initial="flex", md="none")


def table_or_cards(table: rx.Component, cards: rx.Component) -> rx.Component:
    """`table` on a wide screen, `cards` (a `vstack` of `card`s) on a phone."""
    return rx.fragment(
        rx.box(table, display=_DESKTOP_ONLY, width="100%"),
        rx.flex(cards, display=_PHONE_ONLY, direction="column", width="100%"),
    )


def card_line(*parts: rx.Component) -> rx.Component:
    """One wrapped line of a phone card: «Enviada · 120 la leyeron de 128 · ≈ USD 3,00»."""
    return rx.hstack(*parts, spacing="2", align="center", wrap="wrap", width="100%")
