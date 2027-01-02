"""`/design` — the living style guide.

Renders every token and primitive of ``Qualify/ui`` with the real theme, so a change to
``rxconfig.py``, ``assets/qualify.css`` or ``ui/*`` is visible here first. Static and
tenant-free (no state, no session), which is why it is not behind ``require_login`` and
not in the sidebar. The written rules live in docs/design-system.md; this page is the
proof they render.
"""

from __future__ import annotations

from typing import Any

import reflex as rx
from qualify_api.creative.part_progress import PartState

from . import clip_logo_vm, clip_texts_vm, edit_sequence
from . import part_progress_vm as pp_vm
from . import reel_parts_vm as rp_vm
from .ask_more_vm import ASK_MORE_BUTTON
from .ui import (
    NEGATIVE_LABEL,
    NEGATIVE_TOTAL_HINT,
    UNRELIABLE,
    DragCard,
    OrbitItem,
    ai_mode_tag,
    app_shell,
    asset_script,
    assistant_panel,
    assistant_toggle,
    back_link,
    brand_mark,
    button_link,
    callout,
    card,
    card_grid,
    card_line,
    change_button,
    chat_bubble,
    check_row,
    choice_card,
    choice_card_body,
    choice_card_check,
    choice_card_number,
    choice_chip,
    choice_group,
    clear_filters_button,
    confirm_dialog,
    copy_button,
    decision_foot,
    demo_notice,
    drawer,
    dropzone,
    empty_state,
    expandable_text,
    fact,
    field_error,
    filter_row,
    filter_select,
    filters_button,
    fold,
    form_field,
    go_to_step,
    help_popover,
    kv,
    loading_spinner,
    media_thumb,
    media_tile,
    menu_item,
    mono,
    more_menu,
    more_options,
    orbit_menu,
    page_body,
    page_header,
    pill_editor,
    platform_badge,
    product_tile,
    progress_panel,
    progress_step_row,
    progress_total,
    qualify_mark,
    quantity_stepper,
    refresh_button,
    removable_pill,
    retry_callout,
    section,
    sentiment_badge,
    settle_step,
    signal_pill,
    skeleton_card,
    skeleton_grid,
    skeleton_rows,
    slider,
    soon_badge,
    sort_handle,
    stat_card,
    status_dot,
    step_back_button,
    step_foot,
    step_frame,
    step_head,
    step_progress,
    stepper,
    suggestion_card,
    summary_row,
    switch_row,
    tab_strip,
    table_or_cards,
    tag,
    tone_badge,
    tone_notice,
    unsaved_dialog,
)
from .ui import timeline_vm as tl_vm
from .ui import tokens as T
from .ui.edit_preview import edit_sequence_preview, edit_sequence_script
from .ui.layout import (
    NAV_BOTTOM,
    bottom_bar_frame,
    bottom_bar_link,
    bottom_bar_more,
    nav_entry_sample,
)
from .ui.logo_panel import COVER_WORDS, preview_move
from .ui.primitives import body_class
from .ui.state import NavState
from .ui.steps import REASON_ID_PAGE
from .ui.steps_vm import (
    DIR_NEXT,
    NEXT_LABEL,
    STEP_PARAM,
    parse_step_param,
    step_direction,
    step_position,
    visible_steps,
)
from .ui.timeline import (
    timeline,
    timeline_actions,
    timeline_layout,
    timeline_panel,
    timeline_script,
)

STEPS_DEMO_ROUTE = "/design/pasos"


class DrawerDemoState(rx.State):
    """The style guide's only state: whether the sample drawer is open, and which of
    its sample steps is current, and the motion samples' round. Nothing tenant-bound."""

    open: bool = False
    step: int = 1
    #: bumped by «Repetir» in «Movimiento»: the samples are keyed by it, so they remount
    #: and play their entrances again
    motion_round: int = 0
    #: The bottom sheet's sample (`drawer(side="bottom")`, RF-02/RF-13): open or not, and
    #: the option chosen in it.
    sheet_open: bool = False
    sheet_pick: str = "Todos"
    #: `unsaved_dialog`'s sample.
    unsaved_open: bool = False
    #: `expandable_text`'s sample: open or cut.
    expanded: bool = False
    #: `quantity_stepper`'s sample.
    quantity: int = 4

    @rx.event
    def set_open(self, value: bool) -> None:
        self.open = value

    @rx.event
    def set_unsaved_open(self, value: bool) -> None:
        self.unsaved_open = value

    @rx.event
    def step_quantity(self, step: int) -> None:
        self.quantity = min(max(self.quantity + (1 if step > 0 else -1), 1), 12)

    @rx.event
    def toggle_expanded(self) -> None:
        self.expanded = not self.expanded

    @rx.event
    def set_sheet_open(self, value: bool) -> None:
        self.sheet_open = value

    @rx.event
    def pick(self, value: str) -> None:
        """A sample option: chosen, and the sheet closes (as a single-choice filter)."""
        self.sheet_pick = value
        self.sheet_open = False

    @rx.event
    def replay_motion(self) -> None:
        self.motion_round += 1

    @rx.event
    def go(self, index: int) -> None:
        self.step = index

    @rx.var
    def done(self) -> list[bool]:
        return [i < self.step for i in range(4)]

    @rx.event
    def next_step(self) -> rx.event.EventSpec | None:
        if self.step >= len(_DEMO_STEPS) - 1:
            self.open = False
            return None
        self.step += 1
        return settle_step("drawer")

    @rx.event
    def prev_step(self) -> rx.event.EventSpec:
        self.step = max(self.step - 1, 0)
        return settle_step("drawer")


# The step frame's live sample (PASOS-2, m-24852241): three steps, plus one the owner can
# add («Horario»), to show that «Paso N de M» counts only the visible ones.
_FRAME_STEPS = ["negocio", "horario", "mensaje", "revisar"]
_FRAME_TITLES = {
    "negocio": "¿Cómo se llama tu negocio?",
    "horario": "¿A qué hora abres?",
    "mensaje": "¿Qué quieres decir?",
    "revisar": "Revisa y crea",
}


class StepsDemoState(rx.State):
    """The `/design/pasos` sample flow. Nothing tenant-bound, nothing persisted."""

    current: str = "negocio"
    direction: str = DIR_NEXT
    business: str = ""
    message: str = ""
    with_hours: bool = False
    hours: str = ""

    def _visible(self) -> list[str]:
        return visible_steps(_FRAME_STEPS, () if self.with_hours else ("horario",))

    @rx.var
    def n(self) -> int:
        return step_position(self.current, self._visible())[0]

    @rx.var
    def m(self) -> int:
        return step_position(self.current, self._visible())[1]

    @rx.var
    def title(self) -> str:
        return _FRAME_TITLES[self.current]

    @rx.var
    def is_last(self) -> bool:
        return self.n == self.m

    @rx.var
    def reason(self) -> str:
        if self.current == "negocio" and not self.business.strip():
            return "Escribe el nombre para seguir."
        return ""

    def _show(self, n: int) -> None:
        visible = self._visible()
        target = visible[min(max(n, 1), len(visible)) - 1]
        self.direction = step_direction(step_position(self.current, visible)[0], n, self.direction)
        self.current = target

    @rx.event
    def enter(self) -> rx.event.EventSpec:
        """on_load — also the browser's «atrás»/«adelante»: show the step in `?paso=`."""
        raw = self.router.url.query_parameters.get(STEP_PARAM, "")
        self._show(parse_step_param(raw, len(self._visible())))
        return settle_step()

    @rx.event
    def set_business(self, value: str) -> None:
        self.business = value

    @rx.event
    def set_message(self, value: str) -> None:
        self.message = value

    @rx.event
    def set_hours(self, value: str) -> None:
        self.hours = value

    @rx.event
    def set_with_hours(self, value: bool) -> None:
        self.with_hours = value

    @rx.event
    def go_next(self) -> rx.event.EventSpec | list[rx.event.EventSpec] | None:
        visible = self._visible()
        n, m = step_position(self.current, visible)
        if self.current == "negocio" and not self.business.strip():
            return None
        if n == m:
            self.current, self.direction = "negocio", DIR_NEXT
            return [
                rx.toast.success("Listo. Así termina un flujo: con lo que pidió el dueño."),
                rx.redirect("/design"),
            ]
        self._show(n + 1)
        return go_to_step(STEPS_DEMO_ROUTE, n + 1)

    @rx.event
    def go_back(self) -> rx.event.EventSpec:
        target = max(step_position(self.current, self._visible())[0] - 1, 1)
        self._show(target)
        return go_to_step(STEPS_DEMO_ROUTE, target, back=True)

    @rx.event
    def later(self) -> rx.event.EventSpec:
        # A real flow saves and goes to Inicio (N2); the sample keeps what was written
        # in the state and returns to the style guide (Inicio needs a session).
        return rx.redirect("/design")


# The timeline's sample (ED-00b m-25029104): fixed data, no files, no network. Two
# stretches of one source cut in two («Cortar aquí»), a still photo of 2 s (D-T1 = A),
# two texts and one effect.
_TL_MEDIA: list[dict[str, Any]] = [
    {"id": "video-1", "kind": "video", "src_start": 0.0, "src_end": 4.0, "src_len": 15.0},
    {"id": "video-2", "kind": "video", "src_start": 4.0, "src_end": 9.0, "src_len": 15.0},
    {"id": "foto-3", "kind": "photo", "dur": 2.0},
]
_TL_OVERLAYS: list[dict[str, Any]] = [
    {"id": "texto-1", "kind": "text", "label": "2×1 hoy", "start": 0.0, "end": 6.0, "place": "top"},
    {
        "id": "texto-2",
        "kind": "text",
        "label": "Solo en el local",
        "start": 7.0,
        "end": 11.0,
        "place": "bottom",
    },
    {"id": "vapor-1", "kind": "effect", "label": "Vapor", "start": 2.0, "end": 9.0},
]
# ED-01b m-25029106: what the sample's preview in sequence can show. The repo has no
# sample video (nothing heavy is added), so a video block is a card with its name, timed
# on the same clock; the photo is the Q isotype, already in `assets/`.
_TL_SOURCES = {"foto-3": "/qualify-icon.svg"}
_SEQ_SAYS = {"pause": "pausa", "seek": "búsqueda"}

# What «Agregar» would open (the sample adds nothing: it says it in the live line).
_TL_ADD_SAYS = {
    "media": "Aquí se abriría el cajón de fotos y videos.",
    "text": "Aquí se abriría el campo para escribir tu texto.",
    "effect": "Aquí se abriría la lista de efectos.",
    "idea": "Aquí se abrirían las ideas para tu video.",
}


class TimelineDemoState(rx.State):
    """The `/design` timeline sample. Nothing tenant-bound, nothing persisted: the
    chosen block and the keyboard/panel edits of the sample data."""

    media: list[dict[str, Any]] = [dict(item) for item in _TL_MEDIA]
    overlays: list[dict[str, Any]] = [dict(item) for item in _TL_OVERLAYS]
    selected: str = ""
    status: str = ""
    #: ED-01b: what the screen last heard of the preview's clock (only on a pause or a
    #: seek — never per frame), to show the channel works.
    heard: str = ""
    #: m-25454614: the sample's logo, moved like the texts.
    logo: dict[str, Any] = clip_logo_vm.put({}, "logo")

    @rx.var
    def logo_row(self) -> dict[str, str]:
        return clip_logo_vm.preview_row(self.logo, "/qualify-icon-email.png")

    @rx.event
    def move(self, block: str, action: str, x: float, y: float) -> None:
        """m-25454613: what the preview sends when something on it is chosen or moved."""
        self.selected = "" if action == "release" else block
        if action != "move":
            return
        if block == clip_logo_vm.BLOCK:
            self.logo = clip_logo_vm.moved(self.logo, x, y)
            return
        self.overlays = [
            {**o, "position": {"x": x, "y": y}} if o["id"] == block else o for o in self.overlays
        ]

    @rx.var
    def total(self) -> str:
        return tl_vm.num(tl_vm.total_seconds(self.media))

    def _sequence(self) -> edit_sequence.PreviewSequence:
        return edit_sequence.from_timeline(self.media, self.overlays, _TL_SOURCES)

    @rx.var
    def sequence_json(self) -> str:
        """ED-01b: the preview in sequence of the sample (the same lists as the timeline,
        so the playhead and the preview's time are one clock)."""
        return self._sequence().to_json()

    @rx.var
    def sequence_texts(self) -> list[dict[str, str]]:
        return [
            clip_texts_vm.preview_text_row(
                i,
                text=o.text,
                place=o.place,
                layout=o.layout,
                palette=(),
                position=None if o.position is None else {"x": o.position[0], "y": o.position[1]},
                block=o.id,
            )
            for i, o in enumerate(self._sequence().texts)
        ]

    @rx.var
    def sequence_effects(self) -> list[dict[str, str]]:
        return [{"url": o.url, "index": str(i)} for i, o in enumerate(self._sequence().effects)]

    @rx.var
    def sequence_slower(self) -> bool:
        return self._sequence().slower

    @rx.event
    def heard_length(self, key: str, seconds: float, width: int, height: int) -> None:
        """A source's length (none in the sample: it has no video)."""

    @rx.event
    def heard_time(self, t: float, reason: str) -> None:
        said = _SEQ_SAYS.get(reason, reason)
        self.heard = f"La pantalla supo la hora: {tl_vm.clock(float(t))} ({said})."

    @rx.var
    def media_rows(self) -> list[dict[str, str]]:
        return tl_vm.media_blocks(self.media)

    @rx.var
    def text_rows(self) -> list[dict[str, str]]:
        return tl_vm.overlay_blocks(self.overlays, "text", tl_vm.total_seconds(self.media))

    @rx.var
    def effect_rows(self) -> list[dict[str, str]]:
        return tl_vm.overlay_blocks(self.overlays, "effect", tl_vm.total_seconds(self.media))

    @rx.var
    def tick_rows(self) -> list[dict[str, str]]:
        return tl_vm.ticks(tl_vm.total_seconds(self.media))

    @rx.var
    def chosen(self) -> dict[str, str]:
        total = tl_vm.total_seconds(self.media)
        rows = (
            tl_vm.media_blocks(self.media)
            + tl_vm.overlay_blocks(self.overlays, "text", total)
            + tl_vm.overlay_blocks(self.overlays, "effect", total)
        )
        return tl_vm.find_block(rows, self.selected)

    @rx.var
    def chosen_kind(self) -> str:
        return self.chosen.get("kind", "")

    def _is_media(self, block_id: str) -> bool:
        return any(item["id"] == block_id for item in self.media)

    @rx.event
    def select(self, block_id: str) -> None:
        self.selected = "" if self.selected == block_id else block_id

    @rx.event
    def done(self) -> None:
        self.selected = ""

    def _nudge(self, block_id: str, edge: str, delta: float) -> None:
        self.media, self.overlays = tl_vm.nudge(
            self.media, self.overlays, block_id, edge, float(delta)
        )
        self.status = "" if self._is_media(block_id) else tl_vm.timed_text(self.overlays, block_id)

    @rx.event
    def nudge(self, block_id: str, edge: str, delta: float) -> None:
        self._nudge(block_id, edge, delta)

    @rx.event
    def key(self, block_id: str, edge: str, key: str) -> None:
        """On a block (``edge`` ""): ←/→ move a video or photo one place, or a text or
        effect ½ s. On a handle: ←/→ move that edge ½ s. Escape lets the block go."""
        if key == "Escape":
            self.selected = ""
            return
        if key not in ("ArrowLeft", "ArrowRight") or not block_id:
            return
        step = -1 if key == "ArrowLeft" else 1
        if edge in ("start", "end"):
            self._nudge(block_id, edge, step * tl_vm.STEP_S)
        elif self._is_media(block_id):
            self.media = tl_vm.move(self.media, block_id, step)
            self.status = tl_vm.moved_text(self.media, block_id)
        else:
            total = tl_vm.total_seconds(self.media)
            self.overlays = tl_vm.shift(self.overlays, block_id, step * tl_vm.STEP_S, total)
            self.status = tl_vm.timed_text(self.overlays, block_id)

    @rx.event
    def drop(self, block_id: str, what: str, value: float) -> None:
        """ED-10: drag and drop — a video or photo to a new place, a text or effect to a
        new start (½ s)."""
        if what == "move" and self._is_media(block_id):
            self.media = tl_vm.move_to(self.media, block_id, int(round(float(value))))
            self.status = tl_vm.moved_text(self.media, block_id)
        elif what == "time":
            total = tl_vm.total_seconds(self.media)
            for item in self.overlays:
                if item["id"] == block_id:
                    delta = tl_vm.snap(float(value)) - float(item["start"])
                    self.overlays = tl_vm.shift(self.overlays, block_id, delta, total)
                    self.status = tl_vm.timed_text(self.overlays, block_id)
                    break

    @rx.var
    def chosen_label(self) -> str:
        return self.chosen.get("label", "")

    @rx.event
    def set_speed(self, block_id: str, value: str) -> None:
        self.media = tl_vm.set_speed(self.media, block_id, str(value))

    @rx.event
    def set_place(self, block_id: str, value: str) -> None:
        self.overlays = tl_vm.set_place(self.overlays, block_id, str(value))

    @rx.event
    def add(self, key: str) -> None:
        """«Agregar» opens a flow; the sample only says which one."""
        self.status = _TL_ADD_SAYS.get(key, "")

    @rx.event
    def restart(self) -> None:
        self.media = [dict(item) for item in _TL_MEDIA]
        self.overlays = [dict(item) for item in _TL_OVERLAYS]
        self.selected = ""
        self.status = ""
        self.heard = ""


_TONES = ["accent", "ok", "warn", "error", "info", "neutral"]
_TONE_MEANING = {
    "accent": "acción principal, marca",
    "ok": "sano, positivo, entregado",
    "warn": "atención, degradado, demo",
    "error": "fallo, revocado, negativo",
    "info": "informativo, en curso",
    "neutral": "desconocido, pendiente",
}


# ---------------------------------------------------------------------------------------
# Colour
# ---------------------------------------------------------------------------------------


def _scale_row(name: str, scale: str) -> rx.Component:
    """The 12 steps of a Radix scale, labelled by their role bands."""
    return rx.vstack(
        rx.hstack(
            rx.text(name, size="2", weight="medium", min_width="6rem"),
            rx.text(
                "1-2 fondos · 3-5 superficies interactivas · 6-8 bordes · 9-10 sólidos · "
                "11-12 texto",
                size="1",
                color=T.TEXT_MUTED,
            ),
            align="baseline",
            spacing="3",
        ),
        rx.hstack(
            *[
                rx.box(
                    rx.text(str(step), size="1", color=rx.color(scale, 12 if step < 9 else 1)),
                    # the teal ramp shows step 11 itself, not the text ink (§10.20-6)
                    background="var(--q-accent-11)"
                    if (scale, step) == ("accent", 11)
                    else rx.color(scale, step),
                    height="2.5rem",
                    flex="1",
                    display="flex",
                    align_items="end",
                    justify_content="center",
                    padding_bottom="0.2rem",
                )
                for step in range(1, 13)
            ],
            spacing="0",
            width="100%",
            border_radius=T.RADIUS_CONTROL,
            overflow="hidden",
            border=T.BORDER,
        ),
        width="100%",
        spacing="1",
        align_items="start",
    )


def _tone_row(tone: str) -> rx.Component:
    return rx.hstack(
        rx.box(
            width="1.25rem",
            height="1.25rem",
            border_radius="9999px",
            background=T.tone_color(tone, 9),
        ),
        rx.text(tone, size="2", weight="medium", min_width="4.5rem", class_name="q-mono"),
        rx.text(T.tone_scale(tone), size="2", color=T.TEXT_MUTED, min_width="4rem"),
        rx.text(_TONE_MEANING[tone], size="2"),
        rx.spacer(),
        signal_pill("estado", tone),
        tone_badge("verdicto", tone, icon="circle"),
        align="center",
        spacing="3",
        width="100%",
        # 375 px: the badges wrap to a second line instead of pushing <main> sideways
        flex_wrap="wrap",
        min_width="0",
    )


def _colour_section() -> rx.Component:
    return _gallery_section(
        "Color",
        rx.text(
            "Todo color sale de una escala Radix. El acento y el gris se fijan una vez en "
            "rxconfig.py; los tonos semánticos se piden por rol (ok/warn/error), nunca por "
            "matiz. Un estado siempre lleva punto o icono + palabra.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        card(
            rx.vstack(
                _scale_row("accent (teal)", "accent"),
                _scale_row("gray (slate)", "gray"),
                spacing="4",
                width="100%",
            )
        ),
        card(
            rx.vstack(
                rx.text("Tonos semánticos", size="2", weight="medium"),
                *[_tone_row(t) for t in _TONES],
                rx.hstack(
                    soon_badge(),
                    rx.text("Lo anunciado que todavía no funciona (soon_badge).", size="2"),
                    spacing="2",
                    align="center",
                ),
                spacing="2",
                width="100%",
            )
        ),
        card(
            rx.vstack(
                rx.text(
                    "Identidad de plataforma — siempre outline, nunca parece un estado",
                    size="2",
                    weight="medium",
                ),
                rx.hstack(
                    *[platform_badge(p) for p in T.PLATFORM_SCALE],
                    tag("etiqueta / categoría"),
                    spacing="2",
                    wrap="wrap",
                ),
                spacing="2",
                width="100%",
            )
        ),
        description="Escalas, tonos e identidad.",
    )


# ---------------------------------------------------------------------------------------
# Type
# ---------------------------------------------------------------------------------------


def _type_section() -> rx.Component:
    sample = "Qué dicen de tu negocio, y qué haces ahora"
    return _gallery_section(
        "Tipografía",
        card(
            rx.vstack(
                rx.hstack(
                    rx.text("heading 8", size="1", color=T.TEXT_MUTED, min_width="6rem"),
                    rx.text(sample, size="8", weight="bold"),
                    align="baseline",
                    spacing="3",
                ),
                rx.hstack(
                    rx.text("heading 6 · h1", size="1", color=T.TEXT_MUTED, min_width="6rem"),
                    rx.text(sample, size="6", weight="bold"),
                    align="baseline",
                    spacing="3",
                ),
                rx.hstack(
                    rx.text("heading 4 · h2", size="1", color=T.TEXT_MUTED, min_width="6rem"),
                    rx.text(sample, size="4", weight="bold"),
                    align="baseline",
                    spacing="3",
                ),
                rx.hstack(
                    rx.text("text 3", size="1", color=T.TEXT_MUTED, min_width="6rem"),
                    rx.text(sample, size="3"),
                    align="baseline",
                    spacing="3",
                ),
                rx.hstack(
                    rx.text("text 2 · cuerpo", size="1", color=T.TEXT_MUTED, min_width="6rem"),
                    rx.text(sample, size="2"),
                    align="baseline",
                    spacing="3",
                ),
                rx.hstack(
                    rx.text("text 2 · muted", size="1", color=T.TEXT_MUTED, min_width="6rem"),
                    rx.text(sample, size="2", color=T.TEXT_MUTED),
                    align="baseline",
                    spacing="3",
                ),
                rx.hstack(
                    rx.text("text 1 · meta", size="1", color=T.TEXT_MUTED, min_width="6rem"),
                    rx.text(sample, size="1", color=T.TEXT_MUTED),
                    align="baseline",
                    spacing="3",
                ),
                rx.divider(),
                rx.hstack(
                    rx.text("mono", size="1", color=T.TEXT_MUTED, min_width="6rem"),
                    mono("@lacasadelcafe · conn_7f3a · 2026-08-18 14:02"),
                    align="baseline",
                    spacing="3",
                ),
                rx.hstack(
                    rx.text("q-nums", size="1", color=T.TEXT_MUTED, min_width="6rem"),
                    rx.text("1.204  ·  38  ·  12.988  ·  0,7 %", size="2", class_name="q-nums"),
                    align="baseline",
                    spacing="3",
                ),
                spacing="3",
                width="100%",
                align_items="start",
            )
        ),
        description=(
            "IBM Plex Sans para interfaz, IBM Plex Mono para identificadores. Escala Radix "
            "1-9; una página usa h1=6, h2=4, cuerpo=2, meta=1."
        ),
    )


# ---------------------------------------------------------------------------------------
# Spacing / shape
# ---------------------------------------------------------------------------------------


def _space_section() -> rx.Component:
    steps = [("1", "4"), ("2", "8"), ("3", "12"), ("4", "16"), ("5", "24"), ("6", "32")]
    return _gallery_section(
        "Espacio y forma",
        card(
            rx.vstack(
                rx.hstack(
                    *[
                        rx.vstack(
                            rx.box(
                                width=f"{px}px",
                                height=f"{px}px",
                                background=rx.color("accent", 6),
                                border_radius="2px",
                            ),
                            rx.text(f"{n} · {px}px", size="1", color=T.TEXT_MUTED),
                            align="center",
                            spacing="1",
                        )
                        for n, px in steps
                    ],
                    spacing="5",
                    align="end",
                ),
                rx.divider(),
                rx.hstack(
                    kv("gutter de página", "var(--q-page-x) = 2rem / 1rem < 900px", mono=True),
                    width="100%",
                ),
                kv("sidebar", "232px (zen: 72px)", mono=True),
                kv("radio isla", "32px = --q-lab-radius (dial del Lab)", mono=True),
                kv("radio tarjeta", "20px = --lq-radius", mono=True),
                kv("radio control", "12px = --lq-radius-sm", mono=True),
                kv("borde", "1px gray-5 (fuerte: gray-7)", mono=True),
                kv("elevación", "reposo --lq-shadow-soft · lift --lq-shadow · overlay", mono=True),
                spacing="3",
                width="100%",
                align_items="start",
            )
        ),
        description="Escala Radix (spacing 1-9). El gutter horizontal es un token CSS.",
    )


# ---------------------------------------------------------------------------------------
# Material (Glass Lab)
# ---------------------------------------------------------------------------------------

# The Glass Lab's dials, one per token (assets/qualify.css, "Glass Lab dials"; the two
# filter dials also in ui.layout.LAB_REFRACTION / LAB_FREQUENCY). Static strings on
# purpose: this is the record a designer compares against the Lab, and the CSS is the
# source — change both when the Lab changes (docs/design-system.md §3.4).
_LAB_DIALS: list[tuple[str, str]] = [
    ("material", "Liquid (--q-glass-fill)"),
    ("backdrop scene", "Noir (.q-ground)"),
    ("backdrop blur", "0px (--q-lab-blur)"),
    ("surface opacity", "9% (--q-lab-opacity: 0.09)"),
    ("saturation", "120% (--q-lab-saturation)"),
    ("corner radius", "32px (--q-lab-radius)"),
    ("edge highlight", "34% (--q-lab-border: 0.34)"),
    ("refraction", "21 (--q-lab-refraction, #q-refraction)"),
    ("surface frequency", "9 → 0.009 (--q-lab-frequency)"),
    ("optical depth", "100% (--q-lab-depth: 1 · blur 6px)"),
    ("material tint", "el acento (--q-lab-tint: --accent-9)"),
]


def _material_sample(role: str, where: str, surface: rx.Component) -> rx.Component:
    """One of the three materials, rendered by the real theme, with its role above it."""
    return rx.vstack(
        rx.text(role, size="2", weight="medium"),
        rx.text(where, size="1", color=T.TEXT_MUTED),
        surface,
        spacing="1",
        width="100%",
        align_items="start",
    )


def _material_section() -> rx.Component:
    """§3.4: the dials the material is made of, and the three materials by role side by
    side — island (glass with blur), card (translucent relief, no blur), control
    (relief). Only existing primitives and the system's own classes."""
    island = rx.box(
        rx.vstack(
            rx.text("Isla de vidrio", size="2", weight="medium"),
            rx.text("Refracta el suelo; la luz sigue al puntero.", size="1", color=T.TEXT_MUTED),
            spacing="1",
            align_items="start",
            # Above the island's own depth layer (`.q-island::before`, z 0).
            position="relative",
            z_index="1",
        ),
        class_name="q-island",
        padding="1rem 1.25rem",
        width="100%",
        style={"--q-zone-tint": T.zone_tint("listen"), "--q-zone-line": T.zone_line("listen")},
    )
    sample_card = card(
        rx.vstack(
            rx.text("Tarjeta", size="2", weight="medium"),
            rx.text("Relieve translúcido dentro del panel opaco.", size="1", color=T.TEXT_MUTED),
            spacing="1",
            align_items="start",
        ),
        padding="1rem 1.25rem",
    )
    control = rx.hstack(
        rx.button("Control", variant="soft", size="2"),
        rx.button("Principal", size="2"),
        spacing="2",
        align="center",
        wrap="wrap",
    )
    return _gallery_section(
        "Material (Glass Lab)",
        rx.text(
            "El material lo definen los diales del Glass Lab del kit, uno por token "
            "(--q-lab-*). La paleta sigue siendo nuestra: el tinte es el acento. Para "
            "cambiarlo, mover los diales en el Lab y copiar los números al CSS.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        card(
            rx.vstack(
                *[kv(label, value, mono=True) for label, value in _LAB_DIALS],
                spacing="2",
                width="100%",
                align_items="start",
            )
        ),
        rx.grid(
            _material_sample("island", "sidebar, overlays, header sticky · con blur", island),
            _material_sample("card", "ui.card, tabla, callout · sin blur", sample_card),
            _material_sample("control", "botón, campo, badge · solo relieve", control),
            columns=rx.breakpoints(initial="1", md="3"),
            spacing="3",
            width="100%",
        ),
        description="Tres materiales por rol; nunca blur en grids, ≤ 8 por pantalla.",
        spacing="4",
    )


# ---------------------------------------------------------------------------------------
# Motion and elevation
# ---------------------------------------------------------------------------------------


def _motion_row(name: str, value: str, use: str) -> rx.Component:
    return rx.hstack(
        rx.text(name, size="2", weight="medium", min_width="7rem", class_name="q-mono"),
        rx.text(value, size="1", color=T.TEXT_MUTED, min_width="11rem", class_name="q-mono"),
        rx.text(use, size="2"),
        align="center",
        spacing="3",
        width="100%",
        flex_wrap="wrap",
        min_width="0",
    )


def _motion_demo() -> rx.Component:
    """The landing's entrances in the app's classes (docs/design-system.md §3.3.1): the
    page cascade, the chat bubbles, an empty state, a beat. «Repetir» remounts them."""
    return card(
        rx.vstack(
            rx.hstack(
                rx.text("Entradas (las mismas de la landing)", size="2", weight="medium"),
                rx.button(
                    rx.icon("rotate-ccw", size=T.ICON_SM),
                    "Repetir",
                    on_click=DrawerDemoState.replay_motion,
                    variant="soft",
                    size="2",
                ),
                justify="between",
                align="center",
                width="100%",
            ),
            rx.box(
                rx.vstack(
                    rx.text(
                        ".q-settle — sube 18 px, 70 ms entre bloques", size="1", color=T.TEXT_MUTED
                    ),
                    rx.grid(
                        *(card(rx.text(f"Bloque {i}", size="2")) for i in range(1, 5)),
                        columns=rx.breakpoints(initial="2", md="4"),
                        spacing="3",
                        width="100%",
                        class_name="q-settle",
                    ),
                    rx.text(
                        ".q-chat-msg — el cliente por la izquierda, tú por la derecha "
                        "(en un chat, sólo la burbuja más nueva)",
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                    *(
                        # each sample is the newest row of its own thread, so both play
                        rx.box(
                            rx.vstack(
                                rx.box(
                                    rx.box(
                                        chat_bubble(rx.text(text, size="2"), direction=side),
                                        class_name=f"q-wa-msg q-wa-msg--{side} q-chat-msg "
                                        f"q-chat-msg--{side}",
                                    )
                                ),
                                width="100%",
                            ),
                            class_name="q-wa-scroll q-chat-scroll",
                            width="100%",
                        )
                        for side, text in (
                            ("in", "¿Tienen envío a domicilio?"),
                            ("out", "¡Sí! Llegamos en 30 minutos."),
                        )
                    ),
                    rx.hstack(
                        rx.box(
                            rx.box(class_name="q-conv-unread"),
                            position="relative",
                            width="0.7rem",
                            height="0.7rem",
                        ),
                        rx.text(
                            "q-pulse — late unas veces y se queda quieto",
                            size="1",
                            color=T.TEXT_MUTED,
                        ),
                        align="center",
                        spacing="2",
                    ),
                    spacing="3",
                    width="100%",
                ),
                key=DrawerDemoState.motion_round,
                width="100%",
            ),
            rx.text(
                "Con «reducir movimiento» del sistema nada de esto se mueve: todo aparece en "
                "su sitio.",
                size="1",
                color=T.TEXT_MUTED,
            ),
            spacing="3",
            width="100%",
        )
    )


def _motion_section() -> rx.Component:
    return _gallery_section(
        "Movimiento y elevación",
        rx.text(
            "Dos curvas y tres duraciones, no más. El muelle es para lo que cambia de "
            "tamaño o de forma; el ease, para lo que cambia de color u opacidad. La "
            "elevación significa «esto responde»: una tarjeta se levanta al pasar el "
            "ratón sólo si al pulsarla ocurre algo.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        card(
            rx.vstack(
                _motion_row("--q-spring", "cubic-bezier(.16,1.18,.3,1)", "ancho, forma, colapso"),
                _motion_row("--q-ease", "cubic-bezier(.22,1,.36,1)", "color, opacidad, máscara"),
                _motion_row("--q-dur-fast", "140ms", "hover, foco, cambio de color"),
                _motion_row("--q-dur", "240ms", "elevación, entrada de un bloque"),
                _motion_row("--q-dur-slow", "380ms", "colapso del rail, revelado de etiqueta"),
                spacing="2",
                width="100%",
            )
        ),
        rx.grid(
            card(
                rx.vstack(
                    rx.text("Isla en reposo", size="2", weight="medium"),
                    rx.text(
                        "Toda superficie flota sobre el fondo con --q-elev-island. Es el "
                        "estado por defecto: no se mueve.",
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                    spacing="1",
                    align_items="start",
                )
            ),
            card(
                rx.vstack(
                    rx.text("Tarjeta interactiva", size="2", weight="medium"),
                    rx.text(
                        "Pasa el ratón: sube 2 px y gana sombra. Sólo para tarjetas que "
                        "hacen algo al pulsarlas — card(interactive=True).",
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                    spacing="1",
                    align_items="start",
                ),
                interactive=True,
            ),
            card(
                rx.vstack(
                    rx.text("Modo zen", size="2", weight="medium"),
                    rx.text(
                        "El menú se contrae a 72 px con muelle y las etiquetas se "
                        "revelan con máscara, no con fundido.",
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                    rx.button(
                        rx.icon(
                            rx.cond(NavState.zen, "panel-left-open", "panel-left-close"),
                            size=T.ICON_SM,
                        ),
                        rx.cond(NavState.zen, "Expandir el menú", "Contraer el menú"),
                        on_click=NavState.toggle_zen,
                        variant="soft",
                        size="2",
                        margin_top="0.25rem",
                    ),
                    rx.text("Atajo: Ctrl . (⌘ . en Mac)", size="1", color=T.TEXT_MUTED),
                    spacing="1",
                    align_items="start",
                )
            ),
            columns=rx.breakpoints(initial="1", md="3"),
            spacing="3",
            width="100%",
        ),
        _motion_demo(),
        description="Las mismas curvas en todo el producto; la elevación no decora.",
        spacing="4",
    )


# ---------------------------------------------------------------------------------------
# Components
# ---------------------------------------------------------------------------------------


def _buttons() -> rx.Component:
    return card(
        rx.vstack(
            rx.text("Botones — un solo solid por pantalla", size="2", weight="medium"),
            rx.hstack(
                rx.button(rx.icon("plus", size=T.ICON_MD), "Acción principal", size="2"),
                rx.button("Secundaria", variant="soft", size="2"),
                rx.button("Terciaria", variant="outline", size="2"),
                rx.button("Fantasma", variant="ghost", size="2"),
                rx.button(
                    rx.icon("trash-2", size=T.ICON_MD),
                    "Destructiva",
                    color_scheme=T.tone_scale("error"),
                    variant="soft",
                    size="2",
                ),
                rx.button("Cargando", loading=True, size="2"),
                rx.button("Deshabilitado", disabled=True, size="2"),
                button_link("Enlace con forma de botón", href="/design", variant="soft", size="2"),
                spacing="2",
                wrap="wrap",
            ),
            rx.hstack(
                rx.button("size 1", size="1"),
                rx.button("size 2 (por defecto)", size="2"),
                rx.button("size 3 (empty states)", size="3"),
                spacing="2",
                align="center",
                wrap="wrap",
            ),
            spacing="3",
            width="100%",
            align_items="start",
        )
    )


def _forms() -> rx.Component:
    return card(
        rx.vstack(
            rx.text("Formularios", size="2", weight="medium"),
            rx.grid(
                rx.vstack(
                    rx.text("Email", size="2", weight="medium"),
                    rx.input(placeholder="nombre@negocio.com", type="email", width="100%"),
                    rx.text("Un alias por negocio.", size="1", color=T.TEXT_MUTED),
                    spacing="1",
                    align_items="start",
                    width="100%",
                ),
                rx.vstack(
                    rx.text("Cuenta conectada", size="2", weight="medium"),
                    rx.select(
                        ["@lacasadelcafe · instagram", "@cafeteria · facebook"], width="100%"
                    ),
                    spacing="1",
                    align_items="start",
                    width="100%",
                ),
                rx.vstack(
                    rx.text("Buscar", size="2", weight="medium"),
                    rx.input(
                        rx.input.slot(rx.icon("search", size=T.ICON_SM)),
                        placeholder="Buscar por caption o creador",
                        width="100%",
                    ),
                    spacing="1",
                    align_items="start",
                    width="100%",
                ),
                rx.vstack(
                    rx.text("Monitorear", size="2", weight="medium"),
                    rx.hstack(
                        rx.switch(default_checked=True),
                        rx.text("Activo", size="2"),
                        align="center",
                        spacing="2",
                    ),
                    spacing="1",
                    align_items="start",
                    width="100%",
                ),
                columns=rx.breakpoints(initial="1", md="2"),
                spacing="4",
                width="100%",
            ),
            spacing="3",
            width="100%",
            align_items="start",
        )
    )


def _feedback() -> rx.Component:
    return rx.vstack(
        rx.text("Feedback en línea", size="2", weight="medium"),
        callout("No se pudo cargar la lista. Recarga la página o vuelve más tarde.", "error"),
        callout("La conexión dejó de responder. Reconéctala para restaurar el acceso.", "warn"),
        callout("Cada actualización gasta 1 de las 10 llamadas diarias.", "info"),
        callout("Publicado. El reel ya está en tu cuenta.", "ok"),
        callout("Quitamos el dibujo. Tus stickers hechos con él se quedan.", "neutral", "trash-2"),
        retry_callout(
            "No pudimos traer tus menciones. Toca «Reintentar» en un momento.",
            rx.toast.info("Reintentando…"),
        ),
        rx.text("Volver a leer lo que está en pantalla", size="2", weight="medium"),
        rx.hstack(
            refresh_button(rx.toast.info("Actualizando…")),
            refresh_button(rx.toast.info("Actualizando…"), loading=True),
            spacing="4",
            align="center",
        ),
        demo_notice("Datos de demostración: los números son ilustrativos."),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _stats() -> rx.Component:
    return rx.grid(
        stat_card("Total menciones", "1.204", "accent", hint="últimos 14 días"),
        stat_card("Positivas", "812", "ok"),
        stat_card("Neutras", "354", "neutral"),
        stat_card("Negativas", "38", "error", hint=NEGATIVE_TOTAL_HINT),
        columns=rx.breakpoints(initial="2", md="4"),
        spacing="3",
        width="100%",
    )


def _stat_variants() -> rx.Component:
    """`stat_card`'s other forms: a link, a toggle, a verdict, and inside a card."""
    return rx.vstack(
        rx.grid(
            stat_card("Te escribieron", "24", hint="Abre «Por responder»", href="/design"),
            stat_card(
                "Negativas",
                "38",
                "error",
                hint=NEGATIVE_TOTAL_HINT,
                on_click=rx.toast.info("Muestra: aquí se filtra."),
                pressed=rx.Var.create(True),
                action="Viendo solo estas",
            ),
            stat_card("Toques sin respuesta", "12", "neutral", badge=tone_badge("Bien", "ok")),
            columns=rx.breakpoints(initial="1", sm="3"),
            spacing="3",
            width="100%",
        ),
        card(
            rx.grid(
                stat_card("Vistas", "8.400", "neutral", "por publicación", nested=True),
                stat_card("Seguidores", "1.204", "neutral", nested=True),
                columns=rx.breakpoints(initial="1", sm="2"),
                spacing="2",
                width="100%",
            ),
        ),
        spacing="3",
        width="100%",
    )


def _summary_rows_sample() -> rx.Component:
    """`summary_row` in its two forms, with «Cambiar» and «Agregar»."""
    tap = rx.toast.info("Muestra: aquí se cambia.")
    return rx.vstack(
        card(
            summary_row("Producto", "Shawarma mixto", change_button("el producto", on_click=tap)),
            summary_row(
                "Horario",
                "Sin definir",
                change_button("el horario", on_click=tap, missing=True),
            ),
            summary_row("Formato", "Imagen cuadrada"),
        ),
        card(
            summary_row(
                "Datos de tu negocio",
                "Lunes a sábado, 11 a. m. a 11 p. m.",
                change_button("datos de tu negocio", href="/design"),
                icon="store",
                divider=False,
            ),
        ),
        spacing="3",
        width="100%",
    )


def _table() -> rx.Component:
    def row(date: str, plat: str, handle: str, caption: str, sent: str, tone: str, n: str):
        return rx.table.row(
            rx.table.cell(date, white_space="nowrap", class_name="q-nums"),
            rx.table.cell(platform_badge(plat)),
            rx.table.cell(mono(handle)),
            rx.table.cell(caption, max_width="320px", overflow="hidden", text_overflow="ellipsis"),
            rx.table.cell(signal_pill(sent, tone)),
            rx.table.cell(n, text_align="right", class_name="q-nums"),
        )

    return rx.box(
        rx.table.root(
            rx.table.header(
                rx.table.row(
                    rx.table.column_header_cell("Fecha"),
                    rx.table.column_header_cell("Plataforma"),
                    rx.table.column_header_cell("Creador"),
                    rx.table.column_header_cell("Caption"),
                    rx.table.column_header_cell("Sentimiento"),
                    rx.table.column_header_cell("Vistas", text_align="right"),
                )
            ),
            rx.table.body(
                row(
                    "2026-08-17",
                    "tiktok",
                    "@anaviaja",
                    "El mejor café de la 5ta",
                    "Positiva",
                    "ok",
                    "12.988",
                ),
                row(
                    "2026-08-16",
                    "instagram",
                    "@cucutafoodie",
                    "Fui y me atendieron regular",
                    "Neutra",
                    "neutral",
                    "1.204",
                ),
                row(
                    "2026-08-15",
                    "instagram",
                    "@juanp",
                    "Nunca más, 40 min esperando",
                    NEGATIVE_LABEL,
                    "error",
                    "388",
                ),
            ),
            variant="surface",
            width="100%",
        ),
        overflow_x="auto",
        width="100%",
        # a flex child: without min_width 0 the box grows to the table's 605 px
        min_width="0",
        max_width="100%",
    )


def _card_sample() -> rx.Component:
    return card(
        rx.vstack(
            rx.hstack(
                platform_badge("instagram"),
                rx.heading("@lacasadelcafe", size="4", as_="h3"),
                rx.spacer(),
                tone_badge("Activa", "ok", icon="circle-check", size="2"),
                width="100%",
                align="center",
            ),
            rx.hstack(
                rx.icon("building-2", size=T.ICON_SM, color=T.TEXT_FAINT),
                rx.text("La Casa del Café", size="2", color=T.TEXT_MUTED),
                rx.text("·", color=T.TEXT_FAINT),
                rx.icon("clock", size=T.ICON_SM, color=T.TEXT_FAINT),
                rx.text("Verificada: hace 2 h", size="2", color=T.TEXT_MUTED),
                spacing="2",
                align="center",
            ),
            rx.hstack(tag("instagram_basic"), tag("pages_show_list"), spacing="2", wrap="wrap"),
            rx.divider(),
            kv("Conexión", "conn_7f3a9c", mono=True),
            kv("Marca", "La Casa del Café"),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.icon("unplug", size=T.ICON_SM),
                    "Desconectar",
                    variant="soft",
                    color_scheme="gray",
                    size="2",
                ),
                width="100%",
            ),
            spacing="3",
            align_items="start",
            width="100%",
        ),
        padding="1.25rem 1.5rem",
    )


def _states() -> rx.Component:
    return rx.grid(
        card(
            rx.vstack(
                rx.text("Cargando contenido = skeleton", size="2", weight="medium"),
                rx.text(
                    "Algo se está leyendo y va a aparecer aquí: la forma de lo que viene. "
                    "Siempre skeleton, nunca spinner.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                skeleton_card(),
                skeleton_rows(2),
                rx.text("Trabajo en curso = spinner", size="2", weight="medium"),
                rx.text(
                    "Algo se está haciendo: scraping, generando, sincronizando, publicando. "
                    "El cargador de la landing: la marca se llena de color trazo a trazo. "
                    "Siempre junto a la frase que dice qué pasa.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                rx.hstack(
                    *(
                        rx.vstack(
                            loading_spinner(size),
                            rx.text(size, size="1", color=T.TEXT_MUTED),
                            spacing="2",
                            align="center",
                        )
                        for size in ("sm", "md", "lg")
                    ),
                    spacing="5",
                    align="end",
                ),
                rx.text(
                    "Espera que bloquea, con progreso real o estimado", size="1", color=T.TEXT_MUTED
                ),
                progress_panel(
                    "Leyendo tu documento",
                    "Progreso real, por etapas",
                    value=60,
                    steps=rx.Var.create(
                        [
                            {"title": "Preparamos tu documento", "status": "done"},
                            {"title": "Leemos lo que dice", "status": "running"},
                            {"title": "Completamos tu marca", "status": "pending"},
                        ]
                    ),
                ),
                progress_panel("Buscando hashtags", "Sin progreso medible: avanza con el tiempo"),
                spacing="3",
                width="100%",
                align_items="start",
            )
        ),
        card(
            rx.vstack(
                rx.text("Vacío", size="2", weight="medium"),
                empty_state(
                    "link-2-off",
                    "Aún no conectas ninguna cuenta",
                    "Conecta tu primera red social para empezar a "
                    "escuchar y responder desde Qualify.",
                    action=rx.button(rx.icon("plus", size=T.ICON_MD), "Conectar cuenta", size="3"),
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            padding="1.25rem 1.25rem 0",
        ),
        empty_state(
            "inbox",
            "Todavía no tienes clientes interesados",
            "Suelto en la página, el aviso trae su propia tarjeta (card=True).",
            action=rx.button("Ver tus redes", size="3"),
            card=True,
        ),
        columns=rx.breakpoints(initial="1", lg="2"),
        spacing="3",
        width="100%",
    )


def _sentiment_badges() -> rx.Component:
    return rx.vstack(
        _sentiment_states(),
        rx.hstack(  # a count of negatives: red only when there is one
            tone_badge(f"Negativos 3 · {UNRELIABLE}", "error"),
            tone_badge(f"Negativos 0 · {UNRELIABLE}", "neutral"),
            spacing="2",
            wrap="wrap",
        ),
        tone_notice(),
        spacing="2",
    )


def _sentiment_states() -> rx.Component:
    """QUA-92: the four states `sentiment_badge` renders for the pipeline vocabulary
    (`POS`/`NEG`/`NEU`/`""`) — `""` is «Sin analizar», never NEU. Then the two a model
    was not sure of (m-24854496)."""
    return rx.hstack(
        sentiment_badge(rx.Var.create("POS")),
        sentiment_badge(rx.Var.create("NEG")),
        sentiment_badge(rx.Var.create("NEU")),
        sentiment_badge(rx.Var.create("")),
        sentiment_badge(rx.Var.create("POS"), True),
        sentiment_badge(rx.Var.create("NEU"), True),
        spacing="2",
        wrap="wrap",
    )


def _pills() -> rx.Component:
    """`removable_pill` / `pill_editor`: values the operator curates (a Brand Kit list, the
    hashtags, an uploaded file). Static here — the ✕ and the input do nothing."""
    return card(
        rx.vstack(
            rx.hstack(
                removable_pill("barato", rx.noop()),
                removable_pill("#streetfood", rx.noop(), suggested=True),
                removable_pill("fondo-local.jpg", rx.noop(), icon="image"),
                spacing="2",
                wrap="wrap",
            ),
            rx.text(
                "surface gris = valor escrito por el operador · soft acento = sugerido por el "
                "producto (aún no confirmado). Nunca un tono: una pill no es un estado.",
                size="1",
                color=T.TEXT_MUTED,
            ),
            rx.divider(),
            rx.text("Palabras vetadas (pill_editor)", size="2", weight="medium"),
            pill_editor(
                rx.Var.create(["barato", "el mejor de la ciudad"]),
                draft=rx.Var.create(""),
                on_draft_change=lambda _value: rx.noop(),
                on_add=rx.noop(),
                on_remove=lambda _index: rx.noop(),
                placeholder="Escribe una palabra y pulsa Enter",
                add_label="Agregar palabra vetada",
            ),
            spacing="3",
            width="100%",
            align_items="start",
        )
    )


_DEMO_STEPS = ["Publicación", "Fecha y hora", "Cuentas", "Confirmar"]


def _four_cards() -> list[rx.Component]:
    """The four recipes promoted to primitives on 2026-10-09 (plan §0: repeated on ≥ 2
    screens and present in the kit): choosing, uploading, showing, conversing."""
    return [
        card(
            rx.vstack(
                rx.text("Elegir — choice_card", size="2", weight="medium"),
                rx.text(
                    "Un botón real con la tarjeta como cuerpo; anillo + check cuando está "
                    "elegido, punteado cuando no se puede.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                choice_card(
                    rx.hstack(
                        rx.vstack(
                            rx.text("Guion para creador real", size="2", weight="bold"),
                            rx.text(
                                "Una persona de tu marca lo graba.", size="1", color=T.TEXT_MUTED
                            ),
                            spacing="1",
                            align_items="start",
                        ),
                        rx.spacer(),
                        choice_card_check(),
                        width="100%",
                        align="start",
                    ),
                    selected=True,
                ),
                choice_card(
                    rx.text("Imagen publicitaria", size="2", weight="bold"),
                    rx.text("Un anuncio con tu producto.", size="1", color=T.TEXT_MUTED),
                    selected=False,
                ),
                choice_card(
                    rx.text("Con plantilla", size="2", weight="bold"),
                    rx.text("Pronto: necesita fotos en el catálogo.", size="1", color=T.TEXT_MUTED),
                    selected=False,
                    disabled=True,
                ),
                spacing="2",
                width="100%",
                align_items="start",
            )
        ),
        card(
            rx.vstack(
                rx.text("Subir — dropzone", size="2", weight="medium"),
                rx.text(
                    "zone (vacío), compact (en un formulario), tile (en una grilla), bare "
                    "(un botón que abre el selector).",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                dropzone(
                    rx.vstack(
                        rx.icon("image-up", size=T.ICON_MD, color=T.TEXT_FAINT),
                        rx.text("Arrastra tu foto o haz clic", size="1", color=T.TEXT_MUTED),
                        align="center",
                        spacing="1",
                    ),
                    upload_id="design_dz_compact",
                    on_drop=None,
                    variant="compact",
                    width="100%",
                ),
                rx.hstack(
                    dropzone(
                        rx.icon("plus", size=T.ICON_MD, color=T.TEXT_FAINT),
                        upload_id="design_dz_tile",
                        on_drop=None,
                        variant="tile",
                        tile_size="5rem",
                    ),
                    dropzone(
                        rx.button(rx.icon("upload", size=T.ICON_SM), "Subir brief", variant="soft"),
                        upload_id="design_dz_bare",
                        on_drop=None,
                        variant="bare",
                    ),
                    spacing="3",
                    align="center",
                ),
                spacing="2",
                width="100%",
                align_items="start",
            )
        ),
        card(
            rx.vstack(
                rx.text("Mostrar — media_thumb", size="2", weight="medium"),
                rx.text(
                    "La foto en el marco del sistema, o el marco con un icono cuando no hay; "
                    "round=True es el avatar.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                rx.hstack(
                    media_thumb("", size="72px", icon="film"),
                    media_thumb("", size="56px", icon="image-off", icon_size=T.ICON_MD),
                    media_thumb(
                        "", size="2.5rem", round=True, icon="user-round", icon_size=T.ICON_MD
                    ),
                    media_thumb("/favicon.ico", size="2.5rem", round=True, alt="Qualify"),
                    spacing="3",
                    align="center",
                ),
                spacing="2",
                width="100%",
                align_items="start",
            )
        ),
        card(
            rx.vstack(
                rx.text("Conversar — chat_bubble", size="2", weight="medium"),
                rx.text(
                    "out = lo que decimos (acento); in = lo que dijeron.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                chat_bubble(
                    rx.text("Hola, ¿tienen mesa para cuatro el viernes?", size="2"),
                    direction="in",
                    meta=rx.text("@laura · 19:02", size="1", color=T.TEXT_MUTED),
                ),
                chat_bubble(
                    rx.text("¡Claro! Te reservamos a las 20:00. ¿A nombre de quién?", size="2"),
                    direction="out",
                ),
                spacing="2",
                width="100%",
                align_items="start",
            )
        ),
    ]


def _flow() -> rx.Component:
    """`stepper` + `drawer` (QUA-118): a flow with steps lives in a right-edge panel, not
    a centred dialog. Completed steps are clickable (back to fix), unreached ones are
    not; the body scrolls, title and footer stay put; a phone gets the full width."""
    return card(
        rx.vstack(
            stepper(
                _DEMO_STEPS,
                current=DrawerDemoState.step,
                completed=DrawerDemoState.done,
                on_select=DrawerDemoState.go,
            ),
            rx.text(
                "check lleno = paso completado (clicable para volver) · anillo = paso actual · "
                "número = paso aún no alcanzado (nunca clicable). La etiqueta es lo que se "
                "lee; el número es el respaldo.",
                size="1",
                color=T.TEXT_MUTED,
            ),
            rx.divider(),
            rx.button(
                rx.icon("panel-right-open", size=T.ICON_SM),
                "Abrir drawer de ejemplo",
                variant="soft",
                on_click=DrawerDemoState.set_open(True),
            ),
            drawer(
                stepper(
                    _DEMO_STEPS,
                    current=DrawerDemoState.step,
                    completed=DrawerDemoState.done,
                    on_select=DrawerDemoState.go,
                ),
                rx.text(
                    "El cuerpo del drawer se desplaza; el título y el pie quedan fijos. "
                    "Esc o el fondo lo cierran. En un teléfono ocupa toda la pantalla.",
                    size="2",
                    margin_top="1rem",
                ),
                open=DrawerDemoState.open,
                on_open_change=DrawerDemoState.set_open,
                title="Drawer de ejemplo",
                description="Un flujo por pasos, al borde derecho.",
                # PASOS-2: the step frame's counter and bar in the fixed header, its
                # foot as the drawer's foot. The exit is the drawer's ✕.
                step=step_progress(DrawerDemoState.step + 1, len(_DEMO_STEPS)),
                footer=step_foot(
                    rx.cond(DrawerDemoState.step == len(_DEMO_STEPS) - 1, "Programar", NEXT_LABEL),
                    step=DrawerDemoState.step + 1,
                    on_primary=DrawerDemoState.next_step,
                    on_back=DrawerDemoState.prev_step,
                    in_drawer=True,
                ),
            ),
            spacing="3",
            width="100%",
            align_items="start",
        )
    )


_SHEET_OPTIONS = ("Todos", "Instagram", "TikTok")


def _sheet_option(label: str) -> rx.Component:
    """One option row of a sheet or a dropdown (the filters of «Ideas para tus reels»):
    a 44 px `ghost` button with its role and its mark always drawn — the ring (radio) or
    the square (checkbox) is visible empty when not chosen."""
    chosen = DrawerDemoState.sheet_pick == label
    return rx.button(
        rx.icon(
            rx.cond(chosen, "circle-dot", "circle"),
            size=T.ICON_MD,
            color=rx.cond(chosen, T.tone_color("accent", 11), T.TEXT_MUTED),
            aria_hidden="true",
        ),
        rx.text(label, size="2", weight=rx.cond(chosen, "medium", "regular"), color=T.TEXT_STRONG),
        variant="ghost",
        color_scheme="gray",
        size="2",
        role="radio",
        aria_checked=rx.cond(chosen, "true", "false"),
        on_click=DrawerDemoState.pick(label),
        width="100%",
        min_height="44px",
        height="auto",
        margin="0",
        padding="0.35rem 0.75rem",
        box_sizing="border-box",
        justify_content="flex-start",
        gap="0.6rem",
    )


def _bottom_sheet_sample() -> rx.Component:
    """`drawer(side="bottom")` (RF-02, m-25119460; RF-13, m-25120327): the phone's sheet
    of a filter chip — the same dialog rising from the bottom edge, as tall as its content
    (85 % at most) — with option rows and «Listo»; the chip is a Radix button."""
    return card(
        rx.vstack(
            rx.button(
                rx.text("Canal", size="2", weight="regular", color=T.TEXT_MUTED, as_="span"),
                rx.text(DrawerDemoState.sheet_pick, size="2", weight="medium", as_="span"),
                rx.icon("chevron-down", size=T.ICON_SM, aria_hidden="true"),
                variant="surface",
                size="3",
                min_height="44px",
                aria_haspopup="dialog",
                on_click=DrawerDemoState.set_sheet_open(True),
            ),
            drawer(
                rx.flex(
                    *(_sheet_option(label) for label in _SHEET_OPTIONS),
                    direction="column",
                    spacing="1",
                    width="100%",
                    role="radiogroup",
                    aria_label="Canal",
                ),
                open=DrawerDemoState.sheet_open,
                on_open_change=DrawerDemoState.set_sheet_open,
                title="Canal",
                footer=rx.hstack(
                    rx.spacer(),
                    rx.button(
                        "Listo",
                        size="3",
                        min_height="44px",
                        on_click=DrawerDemoState.set_sheet_open(False),
                    ),
                    width="100%",
                ),
                side="bottom",
            ),
            spacing="3",
            width="100%",
            align_items="start",
        )
    )


def _step_frame_sample() -> rx.Component:
    """The step frame (PASOS-2, §4.5) takes over the whole page — its head replaces the
    page header and, on a phone, its foot replaces the bottom bar — so its live sample
    is a page of its own, one tap away."""
    return card(
        rx.vstack(
            rx.text(
                "Cabeza fija: «‹ destino», «Paso N de M» (solo los pasos que se ven) con su "
                "barra y el nombre del paso como único título. Pie fijo: «Atrás» (nunca en el "
                "paso 1), el botón principal y «Seguir después». En el celular el pie ocupa "
                "el lugar de la barra inferior. Cada paso tiene su dirección (?paso=N): el "
                "«atrás» del navegador retrocede un paso.",
                size="2",
            ),
            button_link(
                rx.icon("list-ordered", size=T.ICON_MD),
                "Abrir la muestra de 3 pasos",
                href=f"{STEPS_DEMO_ROUTE}?{STEP_PARAM}=1",
                variant="soft",
            ),
            spacing="3",
            width="100%",
            align_items="start",
        )
    )


def _frame_tips() -> rx.Component:
    """Enough content for step 2 to be about three phone screens tall."""
    tips = [
        ("Di una sola cosa", "Una publicación que cuenta una idea se entiende en un vistazo."),
        (
            "Empieza por lo que gana el cliente",
            "«Tu almuerzo listo en 10 minutos» antes que «Tenemos servicio rápido».",
        ),
        ("Nombra el producto", "«Shawarma de pollo» se recuerda; «nuestros productos», no."),
        ("Pon el precio si es bueno", "Un precio claro ahorra la pregunta por mensaje."),
        ("Di cuándo", "«Hoy hasta las 9» mueve más que «pronto»."),
        ("Di dónde", "El barrio o la calle, para quien pasa cerca."),
        ("Invita a hacer algo", "«Escríbenos por WhatsApp» o «Pasa por el local»."),
        ("Habla como hablas", "Como le hablarías a un cliente en el mostrador."),
        ("Corto es mejor", "Dos o tres líneas se leen enteras en el celular."),
        ("Una foto real", "Tu producto, tu local, tu gente: se nota y se agradece."),
        ("Responde rápido", "Quien pregunta por mensaje suele decidir ese mismo día."),
        ("Cuenta una novedad", "Un sabor nuevo o un horario nuevo es una buena excusa."),
        ("Muestra a tu equipo", "La gente le compra a la gente."),
        ("Agradece", "Una publicación para dar las gracias también vende."),
        ("Repite lo que funciona", "Si una publicación gustó, vuelve a contarla de otra forma."),
        ("Revisa antes de publicar", "Precio, horario y dirección: lo que más se pregunta."),
    ]
    return rx.vstack(
        *[
            card(
                rx.vstack(
                    rx.text(head, size="3", weight="medium"),
                    rx.text(body, size="2", color=T.TEXT_MUTED),
                    spacing="1",
                    align_items="start",
                )
            )
            for head, body in tips
        ],
        spacing="3",
        width="100%",
    )


def _frame_field(
    label: str, help_text: str, field: rx.Component, field_id: str, max_width: str = "28rem"
) -> rx.Component:
    """A field with its visible label (qualify-ux §5: never a placeholder alone) and a
    line of help under the label; the example stays in the placeholder."""
    return rx.vstack(
        rx.el.label(rx.text(label, size="2", weight="medium"), html_for=field_id),
        rx.text(help_text, size="1", color=T.TEXT_MUTED),
        field,
        spacing="1",
        width="100%",
        max_width=max_width,
        align_items="start",
    )


def _frame_step(key: str) -> rx.Component:
    S = StepsDemoState
    if key == "negocio":
        return rx.vstack(
            _frame_field(
                "Nombre del negocio",
                "Así lo verán tus clientes en cada publicación.",
                rx.input(
                    value=S.business,
                    on_change=S.set_business,
                    placeholder="Por ejemplo: Shawarma Bianki",
                    size="3",
                    width="100%",
                    id="q-demo-business",
                ),
                "q-demo-business",
            ),
            rx.el.label(
                rx.hstack(
                    rx.switch(checked=S.with_hours, on_change=S.set_with_hours),
                    rx.text("Agregar un paso para el horario", size="2"),
                    spacing="2",
                    align="center",
                ),
            ),
            rx.text(
                "Con el horario el flujo tiene un paso más y el contador lo cuenta.",
                size="1",
                color=T.TEXT_MUTED,
            ),
            spacing="3",
            width="100%",
            align_items="start",
        )
    if key == "horario":
        return rx.vstack(
            _frame_field(
                "Tu horario",
                "Lo mostraremos cuando alguien pregunte si estás abierto.",
                rx.input(
                    value=S.hours,
                    on_change=S.set_hours,
                    placeholder="Por ejemplo: de lunes a sábado, de 11 a 9",
                    size="3",
                    width="100%",
                    id="q-demo-hours",
                ),
                "q-demo-hours",
            ),
            spacing="3",
            width="100%",
            align_items="start",
        )
    if key == "mensaje":
        return rx.vstack(
            _frame_field(
                "Tu mensaje",
                "Lo que quieres que tus clientes sepan hoy, en dos o tres líneas.",
                rx.text_area(
                    value=S.message,
                    on_change=S.set_message,
                    placeholder="Por ejemplo: hoy 2x1 en shawarma de pollo hasta las 9",
                    rows="4",
                    width="100%",
                    id="q-demo-message",
                ),
                "q-demo-message",
                max_width="36rem",
            ),
            rx.text("Ideas para escribirlo", size="2", weight="medium"),
            _frame_tips(),
            spacing="3",
            width="100%",
            align_items="start",
        )
    return rx.vstack(
        card(
            rx.vstack(
                kv("Negocio", S.business),
                rx.cond(S.with_hours, kv("Horario", S.hours)),
                kv("Mensaje", rx.cond(S.message, S.message, "Sin mensaje todavía")),
                spacing="2",
                align_items="start",
            )
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def styleguide_steps() -> rx.Component:
    """`/design/pasos`: the step frame, live, with three steps (four with «Horario»)."""
    S = StepsDemoState
    return app_shell(
        step_frame(
            rx.match(
                S.current,
                *[(key, _frame_step(key)) for key in _FRAME_STEPS],
                _frame_step("negocio"),
            ),
            head=step_head(
                S.title,
                step=S.n,
                total=S.m,
                back_label="Design system",
                back_href="/design",
            ),
            foot=step_foot(
                rx.cond(S.is_last, "Crear", NEXT_LABEL),
                step=S.n,
                on_primary=S.go_next,
                on_back=S.go_back,
                on_later=S.later,
                primary_disabled=S.reason != "",
                reason=S.reason,
            ),
            step=S.n,
            direction=S.direction,
            on_pop=S.enter,
        )
    )


def _bottom_bar_sample(*, creating: bool = False) -> rx.Component:
    """The phone's bottom bar (m-24842964, docs/design-system.md §4.4) at 360 px, with a
    count on «Por responder» and «Tu semana» as the current page. The real one only
    shows at ≤ 640 px, fixed to the bottom; this one sits in the flow. ``creating``
    shows «Crear» while a publication is being made (m-24973458)."""
    cells = []
    for label, source, icon, route in NAV_BOTTOM:
        if creating and source == "Crear publicación":
            cells.append(
                bottom_bar_link(label, icon, route, active=False, busy=True, busy_name=source)
            )
            continue
        badge = (
            rx.box(tone_badge("3", "warn"), class_name="q-menu-count")
            if label == "Por responder"
            else None
        )
        cells.append(bottom_bar_link(label, icon, route, active=label == "Tu semana", badge=badge))
    cells.append(
        bottom_bar_more(
            active=False,
            badge=rx.box(tone_badge("1", "neutral"), class_name="q-menu-count"),
            interactive=False,
        )
    )
    return rx.box(bottom_bar_frame(*cells, demo=True), width="100%")


def _gallery_section(*args: Any, **kwargs: Any) -> rx.Component:
    """A gallery section: h3, because each group title above it is the h2."""
    return section(*args, heading_as="h3", **kwargs)


def _cap(name: str, what: str) -> rx.Component:
    """A sample's caption: its code name in mono and one line of what it is for."""
    return rx.vstack(
        mono(name),
        rx.text(what, size="2", color=T.TEXT_MUTED),
        spacing="1",
        align_items="start",
    )


def _sample(name: str, what: str, *children: rx.Component) -> rx.Component:
    return card(
        rx.vstack(_cap(name, what), *children, spacing="3", width="100%", align_items="start")
    )


def _signals_sample() -> rx.Component:
    return _sample(
        "status_dot",
        "El punto de un estado, en el tono de su rol. Nunca solo: va con una palabra "
        "(signal_pill).",
        rx.hstack(
            *(
                rx.hstack(status_dot(tone), rx.text(tone, size="1"), spacing="2", align="center")
                for tone in _TONES
            ),
            spacing="4",
            wrap="wrap",
        ),
    )


def _marks_sample() -> rx.Component:
    return _sample(
        "brand_mark · qualify_mark",
        "La marca: el isotipo Q-radar solo, o con la palabra «Qualify». Igual en todas partes.",
        rx.hstack(
            brand_mark(),
            qualify_mark(32),
            qualify_mark(18),
            spacing="5",
            align="center",
            wrap="wrap",
        ),
    )


def _back_link_sample() -> rx.Component:
    return _sample(
        "back_link",
        "El camino de regreso, arriba del título (§12.2): el nombre del lugar, como enlace "
        "(href) o como botón cuando salir necesita guardar algo (on_click).",
        back_link("Anuncios", href="/design"),
        back_link("Tus grupos", on_click=rx.console_log("back_link")),
    )


def _expandable_sample() -> rx.Component:
    return _sample(
        "expandable_text",
        "Un texto largo cortado a pocas líneas, con «Ver más» y «Ver menos».",
        rx.box(
            expandable_text(
                "Hoy 2x1 en shawarma de pollo, con salsa de ajo y papas. Pasa por el local "
                "o escríbenos por WhatsApp y te lo dejamos listo en 10 minutos.",
                expanded=DrawerDemoState.expanded,
                on_toggle=DrawerDemoState.toggle_expanded,
                id="design-expandable",
            ),
            max_width="16rem",
        ),
    )


def _fact_sample() -> rx.Component:
    return _sample(
        "fact",
        "Un dato para leer: la etiqueta arriba y el valor abajo. Sin valor dice «Sin datos».",
        rx.grid(
            fact("Presupuesto aprobado al crear", "$123,45 USD", size="3"),
            fact("Clics", ""),
            fact("Mensaje de bienvenida", "Hola, gracias por escribirnos.\n¿Qué se te antoja hoy?"),
            fact("Página de destino", "https://www.ejemplo.com/menu/combos-de-la-semana"),
            columns=rx.breakpoints(initial="1", sm="2"),
            spacing="4",
            width="100%",
        ),
    )


def _orbit_sample() -> rx.Component:
    return _sample(
        "orbit_menu · OrbitItem",
        "El «+» que abre una columna de opciones con icono y texto; cada una abre un "
        "flujo, nunca envía.",
        orbit_menu(
            "Agregar",
            [
                OrbitItem("foto", "image", "Foto o video", rx.noop()),
                OrbitItem("texto", "type", "Texto", rx.noop()),
                OrbitItem("efecto", "sparkles", "Efecto", rx.noop()),
            ],
        ),
    )


def _sort_sample() -> rx.Component:
    return _sample(
        "sort_handle · DragCard",
        "Una fila que se reordena: el asa de 44 px (arrastrar, o Espacio y ↑/↓) dentro de "
        "una DragCard.",
        rx.box(display="none", on_mount=rx.call_script(asset_script("rank-drag.js"))),
        DragCard.create(
            rx.hstack(
                sort_handle("Mover «Shawarmas», posición 1 de 3", lambda _key: rx.noop(), key="a"),
                rx.text("Shawarmas", size="2"),
                align="center",
                spacing="2",
            ),
            class_name="q-rank-card",
            custom_attrs={"data-rank-group": "design", "data-rank-key": "a"},
            on_drag_start=rx.noop(),
            on_drop=rx.noop(),
            width="100%",
        ),
    )


def _choice_number_sample() -> rx.Component:
    return _sample(
        "choice_card_number",
        "El lugar (1, 2, 3…) de una tarjeta elegida en un orden, sobre su foto.",
        rx.box(
            media_thumb("", size="5rem", icon="image"),
            rx.box(choice_card_number("2"), position="absolute", top="0.25rem", left="0.25rem"),
            position="relative",
            width="5rem",
        ),
    )


def _copy_sample() -> rx.Component:
    return _sample(
        "copy_button",
        "Copiar un texto que la persona se lleva a otro lado (un enlace, un guion, un texto "
        "para publicar). Siempre avisa que quedó copiado.",
        copy_button("Hoy 2x1 en shawarma de pollo", "Copiar texto", "Texto copiado"),
    )


def _help_sample() -> rx.Component:
    return _sample(
        "help_popover",
        "El «?» junto a una cifra: una explicación corta, al tocar o con el teclado. Lo que "
        "hace falta para decidir va escrito en la pantalla.",
        rx.hstack(
            rx.text("Interacción", size="2"),
            help_popover(
                "Interacción",
                "Los me gusta y comentarios de sus últimas publicaciones, entre sus seguidores.",
            ),
            spacing="1",
            align="center",
        ),
    )


def _progress_total_sample() -> rx.Component:
    return _sample(
        "progress_total",
        "Cuánto llevas de un total, mientras la pantalla se sigue usando. Para una espera "
        "que bloquea, progress_panel.",
        progress_total("Navidad 2026", "3 de 4 listos para aprobar", 75),
        progress_total("Amor y Amistad 2026", "4 de 4 listos para aprobar", 100),
    )


_CAMPAIGNS = (
    ("Menú de la semana", "Enviada", "ok", "120 de 128"),
    ("Promo de los martes", "En pausa", "warn", "34 de 90"),
)


def _table_or_cards_sample() -> rx.Component:
    return _sample(
        "table_or_cards · card_line",
        "Las mismas filas: tabla en el computador y una tarjeta por fila en el celular, "
        "para que nada se deslice de lado. card_line es un renglón de esa tarjeta.",
        table_or_cards(
            rx.table.root(
                rx.table.header(
                    rx.table.row(
                        rx.table.column_header_cell("Campaña"),
                        rx.table.column_header_cell("Estado"),
                        rx.table.column_header_cell("La leyeron", text_align="right"),
                    )
                ),
                rx.table.body(
                    *(
                        rx.table.row(
                            rx.table.cell(name),
                            rx.table.cell(signal_pill(status, tone)),
                            rx.table.cell(read, text_align="right", class_name="q-nums"),
                        )
                        for name, status, tone, read in _CAMPAIGNS
                    )
                ),
                variant="surface",
                width="100%",
            ),
            rx.vstack(
                *(
                    card(
                        rx.vstack(
                            rx.text(name, size="3", weight="medium"),
                            card_line(
                                signal_pill(status, tone),
                                rx.text(
                                    f"La leyeron {read}",
                                    size="2",
                                    color=T.TEXT_MUTED,
                                    class_name="q-nums",
                                ),
                            ),
                            spacing="2",
                            width="100%",
                            align_items="start",
                        )
                    )
                    for name, status, tone, read in _CAMPAIGNS
                ),
                spacing="3",
                width="100%",
            ),
        ),
    )


def _progress_row_sample() -> rx.Component:
    return _sample(
        "progress_step_row",
        "La etapa que se está haciendo, como comentario sobre la barra de un progress_panel.",
        progress_step_row(rx.Var.create({"title": "Leemos tu tono", "status": "running"})),
    )


def _plain_sample(name: str, what: str, content: rx.Component) -> rx.Component:
    """An existing sample under its caption (the sample is already a card or a grid)."""
    return rx.vstack(_cap(name, what), content, spacing="2", width="100%", align_items="start")


def _form_field_sample() -> rx.Component:
    return _sample(
        "form_field",
        "Un campo (§11.5): etiqueta visible arriba, el control, la ayuda con un ejemplo y "
        "el error con icono y palabras. La etiqueta es un <label> de verdad.",
        form_field(
            "Nombre del producto",
            rx.input(placeholder="Shawarma mixto", size="3", width="100%"),
            "Por ejemplo: Shawarma mixto",
            counter="14/60",
        ),
        form_field(
            "Precio",
            rx.input(id="q-design-price", placeholder="15000", size="3", width="100%"),
            "Sin puntos ni símbolo de moneda.",
            error="Escribe solo números.",
            html_for="q-design-price",
        ),
    )


_LONG_OPTION = "Avisar a mis clientes cuando esté cerrado, con el horario de apertura de mi negocio"


def _switch_row_sample() -> rx.Component:
    return _sample(
        "switch_row",
        "Un ajuste de encendido y apagado: el texto a la izquierda, el interruptor a la "
        "derecha; toda la fila se toca.",
        switch_row("Responder al primer mensaje", checked=True, on_change=rx.noop()),
        switch_row("Repetir cada semana", checked=False, on_change=rx.noop()),
        switch_row(
            "Avisar que estoy cerrado",
            checked=True,
            on_change=rx.noop(),
            help="Tus clientes reciben tu mensaje.",
            id="q-design-switch-help",
        ),
        switch_row(
            "Es una historia",
            checked=False,
            on_change=rx.noop(),
            disabled=True,
            disabled_reason="El video dura más de 60 segundos.",
            id="q-design-switch-off",
        ),
        switch_row(_LONG_OPTION, checked=False, on_change=rx.noop()),
    )


def _choice_body_sample() -> rx.Component:
    return _sample(
        "choice_card_body",
        "El contenido de una choice_card: título, detalle y el visto de la elegida, con su "
        "lugar siempre guardado.",
        choice_card(
            choice_card_body("Día de la Madre", "Segundo domingo de mayo", selected=True),
            selected=True,
        ),
        choice_card(choice_card_body("Otra fecha", selected=False), selected=False),
        choice_card(choice_card_body(_LONG_OPTION, _LONG_OPTION, selected=True), selected=True),
        choice_card(
            choice_card_body("Animada con IA", "Necesita una foto.", selected=False),
            selected=False,
            disabled=True,
        ),
    )


def _choice_group_sample() -> rx.Component:
    return _sample(
        "choice_group",
        "Una sola parada de Tab; las flechas, Inicio y Fin mueven y eligen. Solo donde elegir "
        "no guarda ni pisa nada.",
        choice_group(
            choice_card(
                choice_card_body("Hoy", selected=True), selected=True, tab_index=0, width="100%"
            ),
            choice_card(
                choice_card_body("Mañana", selected=False),
                selected=False,
                tab_index=-1,
                width="100%",
            ),
            aria_label="Cuándo",
        ),
    )


def _check_row_sample() -> rx.Component:
    return _sample(
        "check_row",
        "Una casilla con su texto: toda la fila se toca, 44 px de alto.",
        check_row("Revisé el borrador", checked=True, on_change=rx.noop()),
        check_row("Incluir el precio", checked=False, on_change=rx.noop()),
        check_row("No disponible", checked=False, on_change=rx.noop(), disabled=True),
        check_row(_LONG_OPTION, checked=False, on_change=rx.noop()),
    )


def _slider_sample() -> rx.Component:
    return _sample(
        "slider",
        "Un valor en una escala (un tono, un punto de un video). Siempre con nombre accesible.",
        slider(default_value=[60], aria_label="Entre formal y casual"),
        slider(default_value=[30], disabled=True, aria_label="Línea de corte"),
    )


def _field_error_sample() -> rx.Component:
    return _sample(
        "field_error",
        "Solo la línea de error de form_field, para un campo cuyo título ya está en otra parte "
        "(Crear publicación). El campo la nombra con aria-describedby.",
        rx.input(
            placeholder="Promoción del viernes",
            size="3",
            width="100%",
            aria_label="Contexto",
            aria_invalid="true",
            aria_describedby="q-design-context-error",
        ),
        field_error("Escribe de qué trata la publicación.", error_id="q-design-context-error"),
    )


def _read_width_sample() -> rx.Component:
    return _sample(
        'width="read"',
        "Columna de lectura (§12.8) para formularios, ajustes y pasos: 45 rem, a la izquierda. "
        "Se pide con page_body o step_frame; la pantalla no escribe su ancho.",
        rx.box(
            form_field("Dirección", rx.input(size="3", width="100%"), "Por ejemplo: Calle 5"),
            class_name=body_class("", "read").strip(),
            width="100%",
        ),
    )


def _quantity_sample() -> rx.Component:
    def weeks(value: int | rx.Var[int], **props) -> rx.Component:
        return quantity_stepper(
            value,
            min_value=1,
            max_value=12,
            label="Cuántas semanas",
            decrement_label="Una semana menos",
            increment_label="Una semana más",
            unit=rx.cond(rx.Var.create(value).to(int) == 1, "semana", "semanas"),
            **props,
        )

    return _sample(
        "quantity_stepper",
        "Una cantidad pequeña y entera con un límite claro, aquí de 1 a 12. El dinero y las "
        "cifras exactas siguen en campos de texto. Normal, en el mínimo y apagado.",
        weeks(
            DrawerDemoState.quantity,
            on_decrement=DrawerDemoState.step_quantity(-1),
            on_increment=DrawerDemoState.step_quantity(1),
        ),
        weeks(1),
        weeks(6, disabled=True),
    )


def _fold_sample() -> rx.Component:
    return _sample(
        "fold",
        "Lo opcional, plegado hasta que el dueño lo abre. La cabecera mide 44 px.",
        fold(
            "Más opciones",
            rx.text("Aquí va lo que casi nunca se cambia.", size="2", color=T.TEXT_MUTED),
        ),
        fold(
            rx.flex(
                rx.text("Fotos", size="2"),
                rx.badge("3", variant="soft", color_scheme="gray", radius="full"),
                gap="0.5rem",
                align="center",
            ),
            rx.text("Abierto desde el principio.", size="2", color=T.TEXT_MUTED),
            value="fold-count",
            default_open=True,
        ),
    )


def _confirm_sample() -> rx.Component:
    return _plain_sample(
        "confirm_dialog",
        "Confirmar (§6.2): «Cancelar» primero, con el foco y Esc; la acción, con su verbo.",
        rx.flex(
            confirm_dialog(
                "¿Borrar este producto?",
                "Se borra con sus fotos. No se puede deshacer.",
                confirm="Sí, borrar",
                on_confirm=rx.noop(),
                tone="error",
                icon="trash-2",
                trigger=rx.button(
                    "Borrar producto",
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    **T.tone_scheme("error"),
                ),
            ),
            confirm_dialog(
                "¿Publicar ahora?",
                "Sale en tu cuenta en este momento.",
                rx.text("Instagram y Facebook.", size="2", color=T.TEXT_MUTED),
                confirm="Publicar",
                on_confirm=rx.noop(),
                loading=True,
                close_on_confirm=False,
                trigger=rx.button("Publicar", variant="soft", size="3", min_height=T.TAP),
            ),
            gap="0.75rem",
            wrap="wrap",
        ),
    )


def _unsaved_sample() -> rx.Component:
    return _plain_sample(
        "unsaved_dialog",
        "Salir con cambios sin guardar: tres respuestas, la segura primero.",
        rx.box(
            rx.button(
                "Salir sin guardar",
                on_click=DrawerDemoState.set_unsaved_open(True),
                variant="soft",
                size="3",
                min_height=T.TAP,
            ),
            unsaved_dialog(
                "¿Salir sin guardar?",
                "Tienes cambios sin guardar.",
                stay="Seguir editando",
                discard="Salir sin guardar",
                save="Guardar y salir",
                open=DrawerDemoState.unsaved_open,
                on_open_change=DrawerDemoState.set_unsaved_open,
                on_discard=DrawerDemoState.set_unsaved_open(False),
                on_save=DrawerDemoState.set_unsaved_open(False),
            ),
        ),
    )


def _drawer_foot_sample() -> rx.Component:
    return _plain_sample(
        "step_foot (above, secondary) · step_back_button",
        "El pie de un cajón con un aviso encima y una segunda acción; y «Atrás» suelto.",
        rx.vstack(
            step_foot(
                NEXT_LABEL,
                step=2,
                on_primary=rx.noop(),
                on_back=rx.noop(),
                in_drawer=True,
                above=callout("Todavía no has puesto un código QR.", "warn", live=False),
                secondary=("Seguir sin QR", rx.noop()),
            ),
            step_back_button(rx.noop()),
            spacing="3",
            width="100%",
            align_items="start",
        ),
    )


def _more_menu_sample() -> rx.Component:
    return _sample(
        "more_menu · menu_item",
        "«⋯»: lo que se usa poco, en palabras. Botón de 44 px con su nombre; con "
        "words=True el nombre se ve.",
        rx.hstack(
            more_menu(
                menu_item("Cerrar", "archive"),
                rx.menu.separator(),
                menu_item("Ajustes de este canal", "settings"),
            ),
            more_menu(
                menu_item("Ordenar tu menú", "arrow-up-down"), label="Más opciones", words=True
            ),
            spacing="4",
            align="center",
            wrap="wrap",
        ),
    )


def _tiles_sample() -> rx.Component:
    empty = rx.Var.create("")
    return _sample(
        "media_tile · product_tile",
        "La foto, si no el primer cuadro del video, si no el marco con su icono; y el "
        "producto para elegir: foto, nombre en dos líneas y precio.",
        rx.grid(
            media_tile(empty, empty, height="6.5rem"),
            media_tile(empty, empty, height="6.5rem", icon="film"),
            product_tile(
                media_thumb("", size=None, width="100%", height="5.5rem", icon="package"),
                "Shawarma mixto con papas",
                "$ 15.000",
                selected=True,
                on_select=None,
                corner=choice_card_check(),
            ),
            product_tile(
                media_thumb("", size=None, width="100%", height="5.5rem", icon="package"),
                "Ensalada de la casa",
                "$ 12.000",
                selected=False,
                on_select=None,
            ),
            grid_template_columns="repeat(auto-fill, minmax(8.5rem, 1fr))",
            gap="3",
            width="100%",
        ),
    )


def _grid_sample() -> rx.Component:
    return _plain_sample(
        "card_grid · skeleton_grid",
        "La cuadrícula de tarjetas del área de trabajo (§11.3): columnas de 18 rem o más, "
        "una sola en el celular; y la misma cuadrícula mientras carga.",
        rx.vstack(
            card_grid(
                card(rx.text("Tarjeta", size="2")),
                card(rx.text("Tarjeta", size="2")),
                card(rx.text("Tarjeta", size="2")),
            ),
            skeleton_grid(3, lines=2),
            spacing="3",
            width="100%",
        ),
    )


def _filters_sample() -> rx.Component:
    return _plain_sample(
        "filter_select · filter_row · choice_chip · clear_filters_button · filters_button",
        "La fila de filtros (§12.3): la elegida va en acento con su visto, nunca sólida.",
        rx.vstack(
            filter_select(
                "Tipo",
                rx.select.item("Todos los tipos", value="all"),
                rx.select.item("Videos", value="video"),
                select_id="design-kind-filter",
                value="all",
                on_change=rx.noop(),
            ),
            filter_select(
                "Cuenta",
                rx.select.item("Todas las cuentas", value="all"),
                rx.select.item("@tu_negocio", value="one"),
                select_id="design-account-filter",
                value="all",
                on_change=rx.noop(),
                stacked=True,
                popper=True,
            ),
            filter_row(
                choice_chip("Todas", selected=True, count=5, on_click=rx.noop()),
                choice_chip("Por revisar", selected=False, count=3, on_click=rx.noop()),
                choice_chip("Sin cuenta", selected=False, on_click=rx.noop()),
                label="Estado de ejemplo",
            ),
            clear_filters_button(rx.noop()),
            rx.flex(
                filters_button(0, rx.noop()),
                filters_button(2, rx.noop()),
                gap="0.75rem",
                align="center",
                wrap="wrap",
            ),
            spacing="3",
            width="100%",
            align_items="start",
        ),
    )


def _tabs_sample() -> rx.Component:
    return _plain_sample(
        "tab_strip",
        "Las pestañas (§12.4): segmentos si caben; si no, un selector a lo ancho. Con dos o "
        "tres nombres cortos (short=True), siempre segmentos a lo ancho.",
        rx.vstack(
            tab_strip(
                (("approved", "Aprobadas"), ("unapproved", "Sin aprobar")),
                value="approved",
                on_change=rx.noop(),
                label="Pestañas cortas de ejemplo",
                short=True,
            ),
            tab_strip(
                (
                    ("messages", "Mensajes"),
                    ("buyers", "Quieren comprar · 3"),
                    ("done", "Atendidos"),
                ),
                value="messages",
                on_change=rx.noop(),
                label="Pestañas de ejemplo",
                select_id="design-tabs",
            ),
            spacing="3",
            width="100%",
        ),
    )


def _group_fundamentos() -> list[rx.Component]:
    return [
        _colour_section(),
        _type_section(),
        _space_section(),
        _material_section(),
        _motion_section(),
    ]


def _group_botones() -> list[rx.Component]:
    return [
        _buttons(),
        _confirm_sample(),
        _unsaved_sample(),
        _filters_sample(),
        _tabs_sample(),
        _signals_sample(),
        _plain_sample(
            "sentiment_badge",
            "POS, NEG, NEU y sin analizar (QUA-92): «Sin analizar», nunca neutral.",
            _sentiment_badges(),
        ),
    ]


def _group_formularios(cards: list[rx.Component]) -> list[rx.Component]:
    return [
        _forms(),
        _form_field_sample(),
        _field_error_sample(),
        _switch_row_sample(),
        _choice_body_sample(),
        _choice_group_sample(),
        _check_row_sample(),
        _read_width_sample(),
        _quantity_sample(),
        _slider_sample(),
        _fold_sample(),
        _sample(
            "more_options",
            "Lo opcional de un paso, plegado, con lo que hay dentro dicho debajo. La pantalla "
            "guarda si está abierto (un error puede abrirlo).",
            more_options(
                rx.text("Campos opcionales"),
                is_open=rx.Var.create(False),
                on_toggle=rx.toast.info("Muestra: aquí se abre."),
                hint="El precio o una promoción. Puedes crear sin tocarlos.",
            ),
        ),
        _plain_sample(
            "removable_pill · pill_editor",
            "Valores que el operador arma: palabras vetadas, etiquetas, archivos.",
            _pills(),
        ),
        cards[0],
        cards[1],
        _choice_number_sample(),
        _sort_sample(),
    ]


def _group_tarjetas(cards: list[rx.Component]) -> list[rx.Component]:
    return [
        _plain_sample("stat_card", "Una cifra con su rol: total, positivas, negativas.", _stats()),
        _plain_sample(
            "stat_card · href · on_click · badge · nested",
            "La cifra que abre algo, la que filtra, la que trae un veredicto y la de adentro "
            "de una tarjeta.",
            _stat_variants(),
        ),
        _plain_sample(
            "summary_row · change_button",
            "Un dato para revisar y cambiar, y el encabezado de una sección.",
            _summary_rows_sample(),
        ),
        _plain_sample(
            "card · platform_badge · tone_badge · tag · kv",
            "La tarjeta de una entidad: lo que es, su estado y sus datos.",
            _card_sample(),
        ),
        _plain_sample(
            "rx.table (surface)", "Tabla de cifras tabulares e identificadores mono.", _table()
        ),
        cards[2],
        _grid_sample(),
        _tiles_sample(),
        _expandable_sample(),
        _fact_sample(),
        _table_or_cards_sample(),
        _copy_sample(),
        _help_sample(),
        _back_link_sample(),
        _timeline_section(),
        _ai_part_section(),
    ]


def _group_navegacion() -> list[rx.Component]:
    return [
        _marks_sample(),
        _plain_sample(
            "bottom_bar_frame · bottom_bar_link · bottom_bar_more",
            "Barra inferior del celular (solo ≤ 640 px — NAV-7, §4.4). «Más» cuenta solo "
            "lo que no está ya en la barra.",
            _bottom_bar_sample(),
        ),
        _plain_sample(
            "nav_entry_sample (busy)",
            "Mientras se crea una publicación (m-24973458): el cargador ocupa el lugar del "
            "icono de «Crear publicación» en el menú y de «Crear» en la barra.",
            rx.vstack(
                rx.flex(
                    nav_entry_sample("Crear publicación", "wand-sparkles", busy=False),
                    nav_entry_sample("Crear publicación", "wand-sparkles", busy=True),
                    gap="3",
                    wrap="wrap",
                ),
                _bottom_bar_sample(creating=True),
                spacing="3",
                width="100%",
            ),
        ),
        _plain_sample(
            "step_frame · step_head · step_foot",
            "Flujo por pasos a página completa (PASOS-2, §4.5).",
            _step_frame_sample(),
        ),
        _plain_sample(
            "decision_foot",
            "El pie de una pantalla que pide una decisión (§11.12-h): el botón principal "
            "arriba en el celular y a la derecha en el computador; debajo o antes, las otras "
            "dos en gris. El motivo de estar apagado va encima.",
            decision_foot(
                rx.button(
                    "Aprobar",
                    size="3",
                    class_name="q-step-primary",
                    disabled=True,
                    aria_describedby=REASON_ID_PAGE,
                ),
                rx.button("Pedir otra versión", variant="soft", color_scheme="gray"),
                rx.button("Descartar", variant="soft", color_scheme="gray"),
                reason="Este mes no te alcanzan los segundos de video.",
                in_flow=True,
            ),
        ),
        _plain_sample(
            "stepper · drawer",
            "Flujo por pasos en un cajón al borde derecho (QUA-118).",
            _flow(),
        ),
        _plain_sample(
            'drawer(side="bottom")',
            "Hoja desde abajo para un filtro en el celular (RF-02/RF-13).",
            _bottom_sheet_sample(),
        ),
        _drawer_foot_sample(),
        _orbit_sample(),
        _more_menu_sample(),
    ]


#: The /design panel's count: the same on «Sugerencias» and on the sheet's strip.
_SAMPLE_COUNT = "3"


def _sample_suggestions() -> list[rx.Component]:
    """The cards the /design panel holds: two AI ideas and the «Pedir más» card that
    shows only when the creations ran out (no ✦: it is a request to the team)."""
    return [
        rx.text(
            "Ideas de muestra, pensadas con tu marca. Tú eliges; nada se publica sin tu "
            "aprobación.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        suggestion_card(
            "Idea 1",
            rx.text(
                rx.text.strong("El almuerzo resuelto. "),
                "Hoy el combo te espera con papas y bebida, y los martes es 2x1.",
            ),
            on_use=rx.toast.info("Muestra: la idea iría al paso «Qué decir»."),
            on_other=rx.toast.info("Muestra: aquí llegaría otra idea."),
        ),
        suggestion_card(
            "Idea 2",
            rx.text(
                rx.text.strong("Trae a tu vecino. "),
                "Martes de 2x1: uno para ti y otro para quien te acompañe.",
            ),
            on_use=rx.toast.info("Muestra: la idea iría al paso «Qué decir»."),
        ),
        suggestion_card(
            "Se acabaron tus creaciones del mes",
            rx.text("Pide más al equipo de Qualify y te enviamos el enlace de pago."),
            use_label=ASK_MORE_BUTTON,
            on_use=rx.toast.info("Muestra: aquí se pide más al equipo."),
            ai=False,
        ),
    ]


def _group_sugerencias() -> list[rx.Component]:
    return [
        _sample(
            "assistant_panel · assistant_toggle",
            "«Qualify te sugiere» junto al trabajo: la ayuda con IA que la pantalla ya tiene, "
            "sin chat libre. Desde 900 px es la columna de la derecha de esta página (hasta "
            "1279 px contrae el menú a iconos) y «Sugerencias», en el encabezado, la abre y "
            "la cierra (Alt+S); más angosto, es una hoja bajo el trabajo que se abre desde "
            "su franja y nunca lo tapa.",
        ),
        _sample(
            "suggestion_card",
            "Una sugerencia: ✦ e iris de «hecho con IA», el texto, «Usar…» (soft) y «Otra "
            "sugerencia» (ghost). Usar llena el trabajo; nunca envía ni publica. Con "
            f"ai=False, sin ✦: «{ASK_MORE_BUTTON}», solo cuando se acaban las creaciones.",
            rx.vstack(*_sample_suggestions()[1:], spacing="3", width="100%", max_width="22rem"),
        ),
        _sample(
            "empty_state(compact=True)",
            "Dentro del panel nunca queda en blanco: el vacío compacto dice qué va a aparecer "
            "y, si hace falta, ofrece el botón soft que lo pide.",
            rx.box(
                empty_state(
                    "pen-line",
                    "Aquí verás versiones de tu texto",
                    "Cuando escribas de qué trata tu publicación, aquí te proponemos otras "
                    "formas de decirlo.",
                    compact=True,
                ),
                width="100%",
                max_width="22rem",
            ),
        ),
    ]


def _group_estados() -> list[rx.Component]:
    return [
        _plain_sample(
            "callout · demo_notice",
            "Aviso en línea: error, atención, información, éxito y datos de demostración.",
            card(_feedback()),
        ),
        _plain_sample(
            "skeleton_card · loading_spinner · progress_panel · empty_state",
            "Cargando contenido, trabajo en curso, espera con progreso y pantalla vacía.",
            _states(),
        ),
        _progress_row_sample(),
        _progress_total_sample(),
    ]


def _group_conversacion(cards: list[rx.Component]) -> list[rx.Component]:
    return [cards[3]]


# (anchor, title, builder) in the order of the gallery (docs/mockups/rediseno-copilot-glass/
# componentes.html); the index on the left links to these anchors.
_GROUP_TITLES: list[tuple[str, str]] = [
    ("fundamentos", "Fundamentos"),
    ("botones", "Botones y señales"),
    ("formularios", "Formularios"),
    ("tarjetas", "Tarjetas"),
    ("navegacion", "Navegación"),
    ("sugerencias", "Sugerencias"),
    ("estados", "Estados"),
    ("conversacion", "Conversación"),
]


def _group(anchor: str, title: str, children: list[rx.Component]) -> rx.Component:
    return rx.el.div(
        rx.vstack(
            rx.heading(title, size="6", as_="h2"),
            *children,
            spacing="5",
            width="100%",
            align_items="start",
        ),
        id=anchor,
        width="100%",
        min_width="0",
        scroll_margin_top="1rem",
    )


def _scroll_js(anchor: str) -> str:
    return (
        "(() => { const el = document.getElementById('" + anchor + "'); if (!el) return;"
        " const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;"
        " el.scrollIntoView({behavior: calm ? 'auto' : 'smooth', block: 'start'});"
        " history.replaceState(null, '', '#" + anchor + "'); })()"
    )


def _index_nav() -> rx.Component:
    """The in-page index: sticky on the left; on a phone it sits on top and wraps."""
    return rx.el.nav(
        rx.flex(
            rx.text("Componentes", size="2", weight="bold", width="100%"),
            *(
                rx.link(
                    title,
                    href=f"#{anchor}",
                    # The page scrolls inside the shell panel, so the hash alone does not move it.
                    on_click=rx.call_script(_scroll_js(anchor)).prevent_default,
                    underline="none",
                    size="2",
                    color=T.TEXT_MUTED,
                    min_height="44px",
                    display="flex",
                    align_items="center",
                    padding_x="0.6rem",
                )
                for anchor, title in _GROUP_TITLES
            ),
            direction=rx.breakpoints(initial="row", md="column"),
            wrap="wrap",
            gap="1",
        ),
        aria_label="Índice de componentes",
        position=rx.breakpoints(initial="static", md="sticky"),
        top="1rem",
        align_self="start",
    )


TIMELINE_ANCHOR = "linea-de-tiempo"


def _timeline_section() -> rx.Component:
    """The «Arma tu video» timeline (ED-00b m-25029104), with fixed sample data: tap a
    block to choose it (handles, action bar and panel appear), move the playhead (the
    ruler on desktop, sliding the tracks on a phone, ←/→ on its slider), ←/→ on a block
    or a handle, «− ½ s / + ½ s» in the panel. Nothing is cut or rendered for real."""
    s = TimelineDemoState
    return rx.el.div(
        _gallery_section(
            "Línea de tiempo",
            rx.text(
                "Patrón de «Arma tu video» (ED-00b; lo usa ED-10). Datos de ejemplo, sin "
                "video: dos tramos de un mismo video («Cortar aquí»), una foto quieta de "
                "2 s (D-T1), dos textos y un efecto. En el celular (menos de 832 px del "
                "componente) 1 s = 44 px, la pista se desliza bajo el cabezal fijo al "
                "centro y la página no se mueve de lado; en escritorio la pista ocupa todo "
                "el ancho y un clic en la regla mueve el cabezal. Toca un bloque: aparecen "
                "sus tiradores (44 px, por fuera del bloque), su barra y su panel. Con "
                "teclado: Tab a cada bloque, ←/→ mueve un video o una foto de lugar y corre "
                "½ s un texto o un efecto; ←/→ en un tirador o en el cabezal = ½ s; Escape "
                "suelta el bloque. Sin nada elegido, «Agregar» abre sus opciones (en la "
                "demo solo lo anuncia). La lente de vidrio del menú va debajo del bloque "
                "elegido y su barra flota en una isla: arriba de la pista en el celular, "
                "debajo en escritorio. En el panel: «Velocidad» de un video y el lugar de "
                "un texto. Arrastrar (ED-10): un video o una foto cambia de lugar (con el "
                "ratón, moviendo 5 px; con el dedo, manteniendo apretado medio segundo) y "
                "un texto o un efecto se corre en el tiempo de a ½ s. Lo que no hace la "
                "demo: cortar de verdad y los botones de la barra (sin acción). Encima, "
                "la vista previa en secuencia "
                "(ED-01b) con el mismo reloj que el cabezal: ▶ la reproduce de punta a punta "
                "y vuelve a empezar, mover el cabezal busca, y los textos y el efecto salen "
                "en su hora. El repositorio no tiene videos de ejemplo: cada video es una "
                "tarjeta con su nombre (con su tiempo y su velocidad) y la foto es el "
                "isotipo. Los textos y el logo se mueven sobre la vista previa: con el "
                "ratón, con el dedo (después de tocarlos) y con las flechas del teclado. "
                "Debajo se avisa qué tapa a qué.",
                size="2",
                color=T.TEXT_MUTED,
            ),
            card(
                rx.vstack(
                    timeline_script(),
                    # ED-01b: the preview in sequence and the timeline share one clock
                    # (same `[data-edit-sync]` box): ▶ plays end to end, the playhead
                    # follows, moving the playhead seeks
                    edit_sequence_script(movable=True),
                    rx.box(
                        edit_sequence_preview(
                            sequence=s.sequence_json,
                            texts=s.sequence_texts,
                            effects=s.sequence_effects,
                            slower=s.sequence_slower,
                            on_duration=s.heard_length,
                            on_time=s.heard_time,
                            note_text="Así va quedando",
                            broken_text=(
                                "No pudimos mostrar este video aquí. Igual lo verás "
                                "completo antes de aprobarlo."
                            ),
                            slower_text=(
                                "En la vista previa se ve más lento que en el video final."
                            ),
                            play_label="Ver cómo va quedando",
                            pause_label="Pausar la vista previa",
                            sound_label="Activar sonido",
                            mute_label="Quitar sonido",
                            region_label="Vista previa de tu video",
                            logo=s.logo_row,
                            covers=COVER_WORDS,
                            move=preview_move(s.move, s.selected),
                        ),
                        rx.cond(
                            s.heard != "",
                            rx.text(s.heard, size="1", color=T.TEXT_MUTED, text_align="center"),
                        ),
                        width="100%",
                        margin_x="auto",
                    ),
                    timeline_layout(
                        timeline(
                            media=s.media_rows,
                            texts=s.text_rows,
                            effects=s.effect_rows,
                            ticks=s.tick_rows,
                            total=s.total,
                            selected=s.selected,
                            on_select=s.select,
                            status=s.status,
                            on_key=s.key,
                            on_drag=s.drop,
                        ),
                        timeline_actions(s.chosen_kind, on_add=s.add, label=s.chosen_label),
                        rx.cond(
                            s.selected != "",
                            timeline_panel(
                                s.chosen,
                                on_nudge=s.nudge,
                                on_done=s.done,
                                on_speed=s.set_speed,
                                on_place=s.set_place,
                            ),
                        ),
                    ),
                    rx.button(
                        rx.icon("rotate-ccw", size=T.ICON_SM),
                        "Volver al ejemplo",
                        variant="ghost",
                        color_scheme="gray",
                        size="1",
                        on_click=s.restart,
                    ),
                    spacing="3",
                    width="100%",
                    align_items="stretch",
                    custom_attrs={"data-edit-sync": ""},
                ),
            ),
            description="Regla, cabezal, tres pistas, bloque elegido con tiradores, barra "
            "de acciones y panel (propuesta §1, §3 y §4; D-T1…D-T6).",
            spacing="3",
        ),
        id=TIMELINE_ANCHOR,
        width="100%",
        min_width="0",
    )


# ---------------------------------------------------------------------------------------
# m-25026602: the AI part on the timeline («parte con IA»), signed by Deivid on 2026-11-26
# (mockups `docs/mockups/editor-unico/`, docs/design-system.md §5.10.1). Static: no
# state, no calls — every block below is plain markup with the classes ED-07 will use.
# The short mode words are the new signed ones (answer 8); the states' words and tones
# are `part_progress_vm`'s and the full names `reel_parts_vm`'s, so nothing is retyped.
# ---------------------------------------------------------------------------------------

AI_PART_ANCHOR = "parte-con-ia"

#: The block's name on screen: «Parte con IA n», counted apart like «Foto n» (D1).
AI_PART_NAME = "Parte con IA {n}"

#: The short mode badge on the timeline (answer 8): mode → (lucide icon, word). The full
#: name goes in the panel (`AI_MODE_FULL`) and in the block's `aria-label`.
AI_MODE_SHORT: dict[str, tuple[str, str]] = {
    "reference": ("wand-sparkles", "Nueva"),
    "edit": ("copy", "Igual al original"),
    "extend": ("corner-down-right", "Sigue a la anterior"),
}

#: The full names of the panel badge, short word → the ones it covers (D4).
AI_MODE_FULL: tuple[tuple[str, str], ...] = (
    ("reference", rp_vm.FORM_INSPIRED),
    ("reference", rp_vm.FORM_NEW),
    ("reference", rp_vm.FORM_NEW_BRAND),
    ("edit", rp_vm.FORM_EDIT),
    ("extend", rp_vm.FORM_EXTEND),
)

#: `data-ai-state` → the part's state (`PartState`), for its word and its tone. `plan`
#: (not created yet) has no `PartState`: its line says the name and the seconds.
AI_STATES: dict[str, PartState] = {
    "queued": PartState.QUEUED,
    "creating": PartState.CREATING,
    "review": PartState.TO_REVIEW,
    "ready": PartState.READY,
    "failed": PartState.FAILED,
    "refused": PartState.ORIGINAL_REFUSED,
    "redo": PartState.REDO,
    "expired": PartState.EXPIRED,
}

#: Its word in the accessible name before «Crear».
AI_PLAN_WORD = "sin crear"

#: The mark on the preview while the playhead is on an AI part not created yet.
AI_PREVIEW_MARK = "{name} · se crea al tocar «Crear»"

# Posters drawn with theme variables (no picture files in the repo, no network).
_AI_POSTER_REEL = "linear-gradient(135deg, var(--amber-a8), var(--tomato-a7) 55%, var(--iris-a7))"
_AI_POSTER_MADE = "linear-gradient(160deg, var(--grass-a8), var(--cyan-a8) 60%, var(--blue-a7))"


def ai_part_label(name: str, mode: str, start: float, seconds: float, state: str = "plan") -> str:
    """The AI block's accessible name, everything in words (notas.md, «Accesibilidad»):
    «Parte con IA 1, Nueva, de 0:06 a 0:11, sin crear». Times to the tenth
    (`clock_tenth`, m-25129389): the track's blocks are no longer on the ½ s magnet."""
    word = AI_MODE_SHORT[mode][1]
    status = AI_PLAN_WORD if state == "plan" else pp_vm.STATE_WORDS[AI_STATES[state]].lower()
    since, until = tl_vm.clock_tenth(start), tl_vm.clock_tenth(start + seconds)
    return f"{name}, {word}, de {since} a {until}, {status}"


#: The state's mark before its word: an icon with a shape where a narrow block may hide
#: the word (errors and warnings, so a 1–2 s part never says it with colour alone); the
#: rest keep the dot of `signal_pill`. `creating` shows the system's loader.
AI_STATE_ICONS: dict[str, str] = {
    "queued": "clock",
    "ready": "check",
    "failed": "circle-x",
    "refused": "triangle-alert",
    "redo": "triangle-alert",
    "expired": "triangle-alert",
}


def _ai_state_chip(state: str) -> rx.Component:
    part_state = AI_STATES[state]
    if state == "creating":
        lead = rx.el.span(loading_spinner("sm"), class_name="q-tl__state-spin", aria_hidden="true")
    elif state in AI_STATE_ICONS:
        lead = rx.icon(AI_STATE_ICONS[state], size=11, aria_hidden="true")
    else:
        lead = rx.el.span(class_name="q-tl__state-dot", aria_hidden="true")
    return rx.el.span(
        lead,
        rx.el.span(pp_vm.STATE_WORDS[part_state], class_name="q-tl__state-word"),
        class_name="q-tl__state",
        custom_attrs={"data-tone": pp_vm.STATE_TONES[part_state]},
    )


def _ai_block(
    n: int, mode: str, seconds: int, state: str = "plan", *, chosen: bool = False
) -> rx.Component:
    """One AI block as ED-07 draws it on «Fotos y videos»: poster, line 1 ✦ + the short
    mode badge, line 2 the name and seconds (before «Crear») or the state (after)."""
    name = AI_PART_NAME.format(n=n)
    icon, word = AI_MODE_SHORT[mode]
    made = state in ("review", "ready", "redo")
    if state == "plan":
        line2: rx.Component = rx.el.span(
            rx.el.span(name, class_name="q-tl__label"),
            rx.el.span(f" · {seconds} s", class_name="q-tl__secs"),
            class_name="q-tl__ai-name",
        )
    else:
        line2 = _ai_state_chip(state)
    return rx.el.button(
        rx.el.span(
            class_name="q-tl__pic",
            aria_hidden="true",
            style={"backgroundImage": _AI_POSTER_MADE if made else _AI_POSTER_REEL},
        ),
        rx.el.span(
            rx.el.span(
                rx.icon(T.AI_ICON, size=11, aria_hidden="true"),
                rx.icon(icon, size=11, aria_hidden="true"),
                rx.el.span(word, class_name="q-tl__mode-word"),
                class_name="q-tl__mode",
            ),
            class_name="q-tl__ai-line",
            aria_hidden="true",
        ),
        rx.el.span(line2, class_name="q-tl__ai-line", aria_hidden="true"),
        type="button",
        class_name="q-tl__block",
        aria_label=ai_part_label(name, mode, 0, seconds, state),
        aria_pressed="true" if chosen else "false",
        # it has a picture (its poster or its frame), as the track marks it (ED-11)
        custom_attrs={"data-tl-block": "ai", "data-ai-state": state, "data-tl-pic": "1"},
    )


def _own_block(kind: str, name: str) -> rx.Component:
    """An own block of today (video: the accent wash; photo: gray), to compare."""
    return rx.el.button(
        rx.el.span(
            rx.icon("film" if kind == "video" else "image", size=T.ICON_SM),
            class_name="q-tl__icon",
            aria_hidden="true",
        ),
        rx.el.span(name, class_name="q-tl__label"),
        type="button",
        class_name="q-tl__block",
        aria_pressed="false",
        custom_attrs={"data-tl-block": kind},
    )


def _ai_sample(block: rx.Component, seconds: int, caption: str) -> rx.Component:
    return rx.el.div(
        rx.el.div(block, class_name="q-ai-sample__box", style={"--b-len": str(seconds)}),
        rx.el.span(caption, class_name="q-ai-sample__cap"),
        class_name="q-ai-sample",
    )


def _ai_part_section() -> rx.Component:
    """The AI block in every state and width, next to an own video and photo, plus the
    full mode badge of the panel and the preview's mark. Nothing is clickable for real."""
    states = [
        _ai_sample(_ai_block(1, "reference", 5), 5, "Sin crear · Nueva · 5 s"),
        _ai_sample(_ai_block(2, "edit", 5), 5, "Sin crear · Igual al original"),
        _ai_sample(_ai_block(1, "reference", 5, chosen=True), 5, "Elegida, sin crear"),
        *[
            _ai_sample(
                _ai_block(1, "reference", 5, state),
                5,
                pp_vm.STATE_WORDS[AI_STATES[state]],
            )
            for state in AI_STATES
        ],
    ]
    widths = [
        _ai_sample(
            _ai_block(3, "extend", 3, "ready"),
            3,
            "3 s (132 px), lista: la palabra del modo con «…»",
        ),
        _ai_sample(_ai_block(3, "extend", 3), 3, "3 s sin crear (borde de 2 px): íconos y nombre"),
        _ai_sample(_ai_block(4, "extend", 2), 2, "2 s (88 px): íconos y nombre, con «…»"),
        _ai_sample(_ai_block(4, "extend", 2, "creating"), 2, "2 s, creando: íconos y estado"),
        _ai_sample(_ai_block(5, "reference", 1), 1, "1 s (44 px): ✦ e ícono del modo"),
        _ai_sample(
            _ai_block(5, "reference", 1, "failed"), 1, "1 s, no salió: íconos y la cruz del error"
        ),
    ]
    compare = [
        _ai_sample(_ai_block(1, "reference", 5), 5, "Parte con IA (iris, ✦ e insignia)"),
        _ai_sample(_own_block("video", "Video 1"), 5, "Tu video (lavado del acento)"),
        _ai_sample(_own_block("photo", "Foto 1"), 2, "Tu foto (gris)"),
    ]
    return rx.el.div(
        _gallery_section(
            "Parte con IA en la línea de tiempo",
            rx.text(
                "Patrón firmado por Deivid el 2026-11-26 (m-25026602; §5.10.1 de "
                "docs/design-system.md). Una parte con IA es un bloque más de «Fotos y "
                "videos» con el rol «hecho con IA» (escala iris), el ícono ✦ y la insignia "
                "corta de su modo. Antes de «Crear»: borde punteado, póster atenuado, "
                "nombre y segundos. Después: borde lleno y su estado con la palabra. Los "
                "anchos son los del celular (1 s = 44 px). Ejemplo estático: sin datos ni "
                "llamadas; lo construye ED-07.",
                size="2",
                color=T.TEXT_MUTED,
            ),
            card(
                rx.vstack(
                    rx.heading("Estados", size="3", as_="h4"),
                    rx.el.div(*states, class_name="q-ai-samples"),
                    rx.heading("Anchos", size="3", as_="h4"),
                    rx.el.div(*widths, class_name="q-ai-samples"),
                    rx.heading("Junto a tus bloques", size="3", as_="h4"),
                    rx.el.div(*compare, class_name="q-ai-samples"),
                    rx.heading("Insignia completa, en el panel", size="3", as_="h4"),
                    rx.flex(
                        *[ai_mode_tag(full, AI_MODE_SHORT[mode][0]) for mode, full in AI_MODE_FULL],
                        wrap="wrap",
                        gap="2",
                    ),
                    rx.heading("Marca en la vista previa", size="3", as_="h4"),
                    rx.el.span(
                        rx.icon(T.AI_ICON, size=T.ICON_SM, aria_hidden="true"),
                        AI_PREVIEW_MARK.format(name=AI_PART_NAME.format(n=1)),
                        class_name="q-ai-mark",
                    ),
                    spacing="3",
                    width="100%",
                    align_items="start",
                ),
            ),
            description="Bloque IA: póster, insignia corta, estados y anchos angostos.",
            spacing="3",
        ),
        id=AI_PART_ANCHOR,
        width="100%",
        min_width="0",
    )


def styleguide_index() -> rx.Component:
    cards = _four_cards()
    groups = [
        _group_fundamentos(),
        _group_botones(),
        _group_formularios(cards),
        _group_tarjetas(cards),
        _group_navegacion(),
        _group_sugerencias(),
        _group_estados(),
        _group_conversacion(cards),
    ]
    return app_shell(
        page_header(
            "Design system",
            "Todos los componentes de Qualify/ui, renderizados con el tema real. "
            "Reglas escritas: docs/design-system.md.",
            assistant_toggle(count=_SAMPLE_COUNT),
            badge=rx.badge("interno", variant="soft", color_scheme="gray", size="1"),
        ),
        page_body(
            rx.grid(
                _index_nav(),
                rx.vstack(
                    *(
                        _group(anchor, title, children)
                        for (anchor, title), children in zip(_GROUP_TITLES, groups, strict=True)
                    ),
                    spacing="8",
                    width="100%",
                    min_width="0",
                ),
                columns=rx.breakpoints(initial="1", md="12rem minmax(0, 1fr)"),
                spacing="6",
                width="100%",
            ),
            spacing="6",
        ),
        assistant=assistant_panel(*_sample_suggestions(), count=_SAMPLE_COUNT),
    )
