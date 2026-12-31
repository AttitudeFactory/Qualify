"""The final is confirmed here, with its exact object visible, never on a card."""

from __future__ import annotations

import reflex as rx

from .clip_refs_vm import focus_script
from .discard_dialog import (
    DISCARD_FAILED_FINAL_TEXT,
    DISCARD_PARTS_SECONDS_TEXT,
    discard_dialog,
)
from .final_review_state import FinalReviewState as S
from .final_review_vm import (
    PANEL_DISCARD_ID,
    PANEL_NOTICE_ID,
    PANEL_RETRY_ID,
    PANEL_SUCCESS_ID,
)
from .r2_media import BACKEND_BASE
from .ui import (
    back_link,
    button_link,
    callout,
    drawer,
    skeleton_card,
    tone_badge,
)
from .ui import tokens as T


def choose_time_shown(p: rx.Var) -> rx.Var[bool]:
    """«Elegir día y hora» / «Elegir otra hora»: not for a video that will never come, which
    offers «Crear otra publicación» instead (m-25434896)."""
    return (p.piece_id != "") & (p.state != "other_version") & ~p.create_another


def _next_button(label: rx.Var) -> rx.Component:
    return rx.button(
        label,
        variant="soft",
        on_click=S.next_review,
        disabled=S.busy,
        size="3",
        width="100%",
        min_height="44px",
    )


def final_review_panel() -> rx.Component:
    from .creative_pages import create_another_button  # noqa: PLC0415

    p = S.panel
    body = rx.vstack(
        back_link("Tu semana", on_click=S.close, id="q-final-review-close"),
        rx.cond(S.error != "", callout(S.error, "error")),
        rx.cond(
            S.success != "",
            rx.box(callout(S.success, "ok"), id=PANEL_SUCCESS_ID, tab_index=-1, width="100%"),
        ),
        rx.cond(
            S.loading,
            skeleton_card(5),
            rx.vstack(
                rx.heading(p.title, size="5", as_="h2"),
                rx.cond(
                    p.badge != "",
                    rx.match(
                        p.tone,
                        ("ok", tone_badge(p.badge, "ok")),
                        ("error", tone_badge(p.badge, "error")),
                        ("warn", tone_badge(p.badge, "warn")),
                        tone_badge(p.badge, "neutral"),
                    ),
                ),
                # one announced region: the notice and which part did not come out
                rx.box(
                    rx.cond(p.state != "other_version", rx.text(p.note, size="2")),
                    rx.cond(p.clip_note != "", rx.text(p.clip_note, size="2")),
                    rx.cond(p.failed_parts != "", rx.text(p.failed_parts, size="2")),
                    rx.cond(S.blocked_note != "", callout(S.blocked_note, "error", live=False)),
                    id=PANEL_NOTICE_ID,
                    tab_index=-1,
                    role="status",
                ),
                rx.cond(p.create_another, create_another_button()),
                rx.text(p.date_note, size="2", weight="medium"),
                rx.foreach(
                    p.videos,
                    lambda video: rx.video(
                        src=BACKEND_BASE + video.url,
                        controls=True,
                        preload="metadata",
                        aria_label=video.label,
                        width="100%",
                        max_height="55vh",
                        style={"object_fit": "contain"},
                    ),
                ),
                rx.cond(p.other_version_pending != "", callout(p.other_version_pending, "info")),
                rx.cond(
                    p.state == "other_version",
                    button_link(
                        "Revisar la nueva vista previa",
                        variant="soft",
                        min_height="44px",
                        href="/drafts/" + p.piece_id,
                    ),
                ),
                spacing="3",
                width="100%",
                align_items="start",
            ),
        ),
        spacing="3",
        width="100%",
    )
    footer = rx.vstack(
        rx.cond(
            p.can_confirm,
            rx.button(
                p.confirm_label,
                on_click=S.confirm,
                loading=S.busy & ~S.discarding,
                disabled=S.busy,
                size="3",
                width="100%",
                min_height="44px",
            ),
        ),
        rx.cond(
            p.can_retry,
            rx.button(
                "Intentar de nuevo",
                id=PANEL_RETRY_ID,
                on_click=S.retry,
                loading=S.busy & ~S.discarding,
                disabled=S.busy,
                size="3",
                width="100%",
                min_height="44px",
            ),
        ),
        rx.cond(
            choose_time_shown(p),
            rx.button(
                rx.cond(p.event_id != "", "Elegir otra hora", "Elegir día y hora"),
                variant="soft",
                on_click=S.choose_time,
                disabled=S.busy,
                size="3",
                width="100%",
                min_height="44px",
            ),
        ),
        rx.cond(p.always_next, _next_button(p.next_label)),
        rx.cond(
            p.can_discard,
            rx.button(
                rx.icon("circle-x", size=15),
                "Descartar",
                id=PANEL_DISCARD_ID,
                variant="ghost",
                on_click=S.ask_discard,
                loading=S.discarding,
                disabled=S.busy,
                size="3",
                width="100%",
                min_height=T.TAP,
                margin="0",
                margin_top="8px",  # 16 px with the column's own 8
                **T.tone_scheme("error"),
            ),
        ),
        # inside the drawer: Escape and outside clicks then reach the dialog alone
        discard_dialog(
            open_=S.discard_id != "",
            description="«"
            + S.discard_title
            + "» "
            + DISCARD_FAILED_FINAL_TEXT
            + rx.cond(S.panel.discard_gives_back, DISCARD_PARTS_SECONDS_TEXT, ""),
            on_confirm=S.confirm_discard(S.discard_id),
            on_open_change=S.set_discard_open,
            on_close_auto_focus=rx.call_script(focus_script(PANEL_DISCARD_ID)).prevent_default,
        ),
        rx.cond(
            (p.state == "final_ready") | (p.state == "final"),
            rx.vstack(
                rx.button(
                    "Pedir otra versión",
                    variant="soft",
                    on_click=S.another,
                    disabled=~p.can_another | S.busy,
                    size="3",
                    width="100%",
                    min_height="44px",
                ),
                rx.text(p.another_note, size="1", color=T.TEXT_MUTED),
                spacing="2",
                width="100%",
            ),
        ),
        rx.cond((S.success != "") & ~p.always_next, _next_button(p.next_label)),
        spacing="2",
        width="100%",
    )
    panel = drawer(
        body,
        open=S.open,
        on_open_change=S.change_open,
        title="Revisa el video final",
        icon="clapperboard",
        description="Míralo y decide si sale con el nombre de tu marca.",
        footer=footer,
        width="36rem",
    )

    return rx.fragment(panel, rx.cond(S.open, rx.box(on_mount=S.remember_history)))
