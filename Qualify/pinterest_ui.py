"""One Pinterest board browser, with account management only in Tus redes."""

from __future__ import annotations

import reflex as rx

from .auth_state import AuthState
from .business_switch import open_connections_tab_script
from .pinterest_state import PinterestState as P
from .pinterest_vm import BoardVM, PinVM
from .ui import (
    callout,
    card,
    choice_card_number,
    loading_spinner,
    retry_callout,
    section,
    skeleton_card,
    tone_badge,
)
from .ui import tokens as T

CONNECT_HINT = (
    "Se abrirá Tus redes en otra pestaña. Al terminar, vuelve aquí y pulsa Actualizar conexión."
)


def _connect_hint(*, quiet: bool) -> rx.Component:
    """`quiet`: in Galería, whose header already shows the page's filled button (§10.20-3)."""
    return rx.vstack(
        rx.text("Conecta Pinterest para ver las ideas de tus tableros.", size="2"),
        rx.button(
            rx.cond(P.status == "reconnect", "Volver a conectar Pinterest", "Conectar Pinterest"),
            on_click=rx.call_script(
                open_connections_tab_script(), callback=AuthState.open_pinterest_connections
            ),
            min_height="44px",
            display="inline-flex",
            align_items="center",
            **({"variant": "soft"} if quiet else {}),
        ),
        rx.text(CONNECT_HINT, size="1", color=T.TEXT_MUTED),
        rx.text(
            "Se abrirá el mismo negocio en Tus redes: ",
            AuthState.business_name,
            ".",
            size="1",
            color=T.TEXT_MUTED,
        ),
        rx.button(
            "Actualizar conexión",
            on_click=P.refresh_picker,
            disabled=P.loading | P.importing,
            variant="soft",
            min_height="44px",
        ),
        align_items="start",
        spacing="2",
        width="100%",
    )


#: m-25143472: «Mostrar a la IA»'s photos (`creative_state.REF_PICK_TARGETS`).
_REF_PHOTO = "ref_photo"


def _pin_tile(pin: rx.Var[PinVM], target: str) -> rx.Component:
    gallery = target == "gallery"
    picture = rx.cond(
        pin.thumbnail != "",
        rx.image(
            src=pin.thumbnail,
            alt=pin.title,
            width="100%",
            height="8rem",
            object_fit="contain",
            loading="lazy",
            referrer_policy="no-referrer",
        ),
        rx.text("Este Pin no tiene una imagen disponible.", size="2"),
    )
    extra: dict[str, object] = {}
    if target == _REF_PHOTO:
        # m-25143472: a chosen Pin wears its number in the order it goes on the track,
        # and its button says it is pressed
        from .creative_state import CreativeState  # noqa: PLC0415

        numbers = CreativeState.clip_ref_pin_numbers
        chosen = numbers.contains(pin.id)
        picture = rx.box(
            picture,
            rx.cond(
                chosen,
                rx.box(
                    choice_card_number(numbers[pin.id].to(str)),
                    position="absolute",
                    top="4px",
                    right="4px",
                ),
            ),
            position="relative",
            width="100%",
        )
        extra = {"aria_pressed": rx.cond(chosen, "true", "false")}
    return card(
        rx.vstack(
            picture,
            rx.text(pin.title, size="2", weight="medium", overflow_wrap="anywhere"),
            rx.button(
                "Continuar en Crear publicación" if gallery else "Usar esta imagen",
                on_click=(
                    P.continue_in_create(pin.id) if gallery else P.use_reference(target, pin.id)
                ),
                disabled=~pin.usable | P.loading | P.importing,
                variant="soft",
                min_height="44px",
                width="100%",
                **extra,
            ),
            width="100%",
            spacing="2",
            align_items="start",
        ),
        padding="0.75rem",
        width="100%",
    )


def _pin_list(target: str) -> rx.Component:
    return rx.vstack(
        rx.cond(P.loading, skeleton_card(2)),
        rx.cond(
            P.selected_id != "",
            rx.vstack(
                rx.foreach(
                    P.pin_items,
                    lambda pin: rx.cond(pin.id == P.selected_id, _pin_tile(pin, target)),
                ),
                rx.button(
                    "Elegir otra",
                    variant="soft",
                    on_click=P.cancel_selection,
                    disabled=P.importing,
                    min_height="44px",
                ),
                align_items="start",
                width="100%",
            ),
            rx.fragment(
                rx.grid(
                    rx.foreach(P.pin_items, lambda pin: _pin_tile(pin, target)),
                    columns=rx.breakpoints(initial="1", sm="2", md="3"),
                    spacing="3",
                    width="100%",
                ),
                rx.cond(
                    ~P.loading & (P.pin_items.length() == 0),
                    rx.text(
                        "Este tablero no tiene imágenes disponibles. Elige otro tablero.", size="2"
                    ),
                ),
                rx.cond(
                    P.has_more_pins,
                    rx.button(
                        "Ver más ideas",
                        variant="soft",
                        on_click=P.more_pins,
                        disabled=P.loading | P.importing,
                        min_height="44px",
                    ),
                ),
            ),
        ),
        width="100%",
        spacing="3",
        align_items="start",
    )


def _boards(target: str) -> rx.Component:
    def board_item(board: rx.Var[BoardVM]) -> rx.Component:
        return rx.accordion.item(
            header=rx.text(board.name, min_height="44px", display="flex", align_items="center"),
            content=rx.cond(P.board_id == board.id, _pin_list(target), rx.fragment()),
            value=board.id,
            key=board.id,
        )

    return rx.vstack(
        rx.text("Abre un tablero para ver sus imágenes.", size="2", color=T.TEXT_MUTED),
        rx.accordion.root(
            rx.foreach(P.board_items, board_item),
            type="single",
            collapsible=True,
            value=P.board_id,
            on_value_change=P.choose_board,
            disabled=P.importing,
            variant="surface",
            width="100%",
            id=f"pinterest-{target}-boards",
        ),
        rx.cond(P.loading & (P.board_items.length() == 0), skeleton_card(2)),
        rx.cond(
            ~P.loading & (P.board_items.length() == 0),
            rx.vstack(
                rx.text(
                    "Aún no hay tableros públicos. Crea uno en Pinterest y guarda algunas ideas."
                ),
                rx.link("Abrir Pinterest ↗", href="https://www.pinterest.com/", is_external=True),
                align_items="start",
                spacing="2",
            ),
        ),
        rx.flex(
            rx.cond(
                P.has_more_boards,
                rx.button(
                    "Más tableros",
                    on_click=P.load_boards(True),
                    variant="outline",
                    disabled=P.loading | P.importing,
                    min_height="44px",
                ),
            ),
            rx.button(
                "Actualizar tableros",
                on_click=P.load_boards(False),
                disabled=P.loading | P.importing,
                variant="ghost",
                min_height="44px",
            ),
            spacing="2",
            wrap="wrap",
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def pinterest_picker(target: str) -> rx.Component:
    """Only the active host renders choices: two open photo slots cannot cross-confirm."""
    return rx.vstack(
        rx.cond(
            P.host == target,
            rx.fragment(
                rx.cond(
                    P.importing,
                    rx.hstack(loading_spinner("sm"), rx.text("Preparando imagen…"), role="status"),
                ),
                rx.cond(P.notice != "", callout(P.notice, "info")),
                rx.cond(
                    P.error != "",
                    rx.vstack(
                        callout(P.error, "error"),
                        rx.button(
                            "Volver a elegir esta foto",
                            on_click=P.open_picker(target),
                            disabled=P.loading | P.importing,
                            variant="soft",
                            min_height="44px",
                        )
                        if target != "gallery"
                        else rx.fragment(),
                        width="100%",
                        align_items="start",
                    ),
                ),
                rx.cond(
                    P.loading & ~P.connected,
                    skeleton_card(2),
                    rx.cond(
                        P.connected,
                        rx.vstack(
                            rx.text(P.destination_label, size="2", weight="medium"),
                            rx.text(
                                "Usa imágenes que tengas permiso de utilizar.",
                                size="2",
                                color=T.TEXT_MUTED,
                            )
                            if target != "gallery"
                            else rx.fragment(),
                            _boards(target),
                            align_items="start",
                            width="100%",
                        ),
                        rx.cond(
                            P.available,
                            _connect_hint(quiet=target == "gallery"),
                            callout(
                                "La conexión con Pinterest no está disponible en este momento. "
                                "Inténtalo más tarde.",
                                "info",
                            ),
                        ),
                    ),
                ),
            ),
            rx.button(
                "Mostrar tableros aquí",
                on_click=P.open_picker(target),
                disabled=P.importing,
                variant="soft",
                min_height="44px",
            ),
        ),
        width="100%",
        spacing="3",
        align_items="start",
    )


def pinterest_section(*, from_clip: bool = False) -> rx.Component:
    """Galería's browser; never manages credentials or chooses a publication format. In
    Galería it shows only when Pinterest can be used or its read failed (m-25418627); its
    mount box stays either way: it is what finds out."""
    target = "clip_images" if from_clip else "gallery"
    mount = rx.box(on_mount=P.open_picker(target), display="none")
    block = section(
        "Ideas de Pinterest",
        *([mount] if from_clip else []),
        pinterest_picker(target),
        description="Abre tus tableros y elige una idea para tu publicación.",
    )
    if from_clip:
        return block
    return rx.fragment(mount, rx.cond(P.available | P.connected | P.load_failed, block))


def _disconnect() -> rx.Component:
    """Disconnect with confirmation, like TikTok's."""
    return rx.alert_dialog.root(
        rx.alert_dialog.trigger(
            rx.button(
                rx.icon("unplug", size=15),
                "Desconectar",
                disabled=P.loading | P.importing,
                variant="soft",
                size="3",
                min_height=T.TAP,
                **T.tone_scheme("neutral"),
            ),
        ),
        rx.alert_dialog.content(
            rx.alert_dialog.title("¿Desconectar Pinterest?"),
            rx.alert_dialog.description(
                rx.text(
                    "Ya no verás tus tableros al crear una publicación. "
                    "Puedes conectarlo de nuevo cuando quieras.",
                    as_="span",
                ),
            ),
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
                    rx.button(
                        "Desconectar",
                        on_click=P.disconnect,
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


def pinterest_connection_card() -> rx.Component:
    """The only rendered disconnect action; lives in Tus redes."""
    return card(
        rx.vstack(
            rx.hstack(
                rx.icon("pin", size=20),
                rx.heading("Pinterest", size="4", as_="h2"),
                rx.spacer(),
                # Loading or failed is not «Sin conectar»: nothing was read yet.
                rx.cond(
                    P.load_failed | P.loading,
                    rx.fragment(),
                    rx.match(
                        P.status,
                        ("active", tone_badge("Conectado", "ok")),
                        ("reconnect", tone_badge("Desconectado", "warn")),
                        tone_badge("Sin conectar", "neutral"),
                    ),
                ),
                width="100%",
                align="center",
            ),
            rx.text(
                rx.cond(
                    (P.status == "reconnect") & ~P.load_failed & ~P.loading,
                    "Tu Pinterest se desconectó. Vuelve a conectarlo para elegir ideas de tus "
                    "tableros.",
                    rx.cond(
                        P.connected | P.load_failed | P.loading,
                        "Elige ideas de tus tableros al crear una publicación.",
                        "Conecta tu cuenta para elegir ideas de tus tableros al crear una "
                        "publicación.",
                    ),
                ),
                size="2",
            ),
            rx.cond(P.notice != "", callout(P.notice, "info")),
            rx.cond(P.load_failed, retry_callout(P.error, P.load)),
            rx.cond(~P.load_failed & (P.error != ""), callout(P.error, "error")),
            rx.cond(
                ~P.load_failed,
                rx.cond(
                    P.loading,
                    skeleton_card(2),
                    rx.cond(
                        P.connected,
                        rx.vstack(
                            rx.text(P.username, size="2"),
                            rx.box(_disconnect(), align_self="end"),
                            spacing="2",
                            align_items="start",
                            width="100%",
                        ),
                        rx.cond(
                            P.available,
                            rx.button(
                                rx.cond(
                                    P.connecting, loading_spinner("sm"), rx.icon("link", size=16)
                                ),
                                rx.cond(
                                    P.status == "reconnect",
                                    "Volver a conectar Pinterest",
                                    "Conectar Pinterest",
                                ),
                                on_click=P.start_connect,
                                disabled=P.connecting,
                                variant="soft",
                                size="3",
                                min_height="44px",
                            ),
                            callout(
                                "Estamos preparando la conexión con Pinterest. "
                                "Inténtalo más tarde.",
                                "info",
                            ),
                        ),
                    ),
                ),
            ),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        padding="1.25rem",
        id="pinterest",
        width="100%",
    )
