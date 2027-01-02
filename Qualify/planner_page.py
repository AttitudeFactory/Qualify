"""`/planner` — Planificador (QUA-108): the editorial calendar.

Two views of the same week, switched from the header (see `planner_vm.py` for the
reasoning): **Calendario** — seven day columns on a real hour axis — and **Lista** —
events grouped by day. A «Por programar» panel (toggled from the toolbar) holds the
approved publications waiting for a date: on a wide screen it opens by itself when
something is waiting; on a phone it stays closed and the empty week itself says how many
are waiting, with the button that plans them all (m-24842982).
Planning, rescheduling and an event's detail open as side panels (`planner_drawer`) —
never a modal. On a phone the list is always
used: a seven-column hour grid does not fit a phone width.

What the screen deliberately does not have: a publish button. Planning is not
publishing — `/publish` publishes now, QUA-111 will execute planned events.

Built only from the design system (`ui/`): `app_shell` + `page_header` + `page_body`,
states by tone through `signal_pill`, identity through `platform_badge`, colours through
`T.*`, so light and dark mode need no rules of their own. The calendar's skin — the week
as one card, hairlines, today, the chips and their state edge — is the `q-cal-*` family in
`assets/qualify-planner.css` (plan D13: the weekly hour grid is kept, only its material
moved to the Liquid Glass card).
"""

from __future__ import annotations

import reflex as rx

from .final_review_panel import final_review_panel
from .final_review_state import FinalReviewState
from .monthly_post_ui import monthly_post_card
from .planner_back import planner_back_link
from .planner_drawer import (
    assign_drawer,
    channel_mark,
    event_panel,
    leave_form_dialog,
    tag_badge_plain,
    tag_dot,
)
from .planner_state import _NO_TENANT, REFRESH_SECONDS, SCROLL_ID, PlannerState
from .planner_vm import (
    CREATE_ACTION,
    EMPTY_WEEK_TITLE,
    FILTERED_WEEK_BODY,
    FILTERED_WEEK_TITLE,
    KIND_ICONS,
    MENU_ID_PREFIX,
    MORE_DETAILS,
    RESCHEDULE_AGAIN,
    VIEW_CALENDAR,
    VIEW_LIST,
    VIEW_ON_INSTAGRAM,
)
from .post_card import (
    DropBox,
    campaign_badge,
    campaign_mark,
    card_media,
    destination_badge,
    destination_icon,
    grid_src,
    post_card,
    readiness_note,
    temperature_badge,
    thumbnail,
)
from .stale_notice import week_notice
from .ui import (
    NavState,
    app_shell,
    assistant_panel,
    assistant_toggle,
    button_link,
    callout,
    card,
    clear_filters_button,
    drawer,
    empty_state,
    filter_select,
    filters_button,
    page_body,
    page_header,
    platform_badge,
    retry_callout,
    signal_pill,
    skeleton_rows,
    suggestion_card,
    tag,
)
from .ui import tokens as T
from .ui.primitives import assist_shown_closed
from .ui.route_history import route_history

_TONES = ("ok", "warn", "error", "info", "neutral", "accent")
_GRID_COLUMNS = "4.5rem repeat(7, minmax(0, 1fr))"
# Lucide ships no brand logos, so each platform gets a generic glyph in its identity
# colour (T.PLATFORM_SCALE); the list view and the detail spell the name out.
_PLATFORM_ICON = {"instagram": "camera", "facebook": "users", "tiktok": "music-2"}


# ---------------------------------------------------------------------------
# Event actions (⋯ menu) — shared by both views


def _card_menu(event) -> rx.Component:
    return rx.dropdown_menu.root(
        rx.dropdown_menu.trigger(
            rx.icon_button(
                rx.icon("ellipsis", size=T.ICON_MD),
                size="3",
                variant="ghost",
                color_scheme="gray",
                aria_label="Acciones de la publicación",
                min_width=T.TAP,
                min_height=T.TAP,
                id=MENU_ID_PREFIX + event.event_id,
            ),
        ),
        rx.dropdown_menu.content(
            rx.cond(
                event.status_label == "Publicado",
                # m-25019224: one that went out — look at it, plan it again, or the rest
                rx.fragment(
                    rx.cond(
                        event.permalink != "",
                        rx.dropdown_menu.item(
                            VIEW_ON_INSTAGRAM,
                            on_click=rx.redirect(event.permalink, is_external=True),
                        ),
                    ),
                    rx.cond(
                        PlannerState.schedulable_ids.contains(event.post_id),
                        rx.dropdown_menu.item(
                            RESCHEDULE_AGAIN,
                            on_click=PlannerState.schedule_again(event.post_id),
                        ),
                    ),
                    rx.dropdown_menu.item(
                        MORE_DETAILS, on_click=PlannerState.open_detail(event.event_id)
                    ),
                ),
                rx.fragment(
                    rx.dropdown_menu.item(
                        MORE_DETAILS, on_click=PlannerState.open_detail(event.event_id)
                    ),
                    rx.cond(
                        event.detail_href != "",
                        # m-24842987: the ficha says «‹ Tu semana» and comes back here.
                        rx.dropdown_menu.item(
                            "Ver publicación",
                            on_click=rx.redirect(
                                event.detail_href + PlannerState.week_return_query
                            ),
                        ),
                    ),
                ),
            ),
            rx.cond(
                event.can_modify,
                rx.fragment(
                    rx.dropdown_menu.item(
                        "Reprogramar", on_click=PlannerState.open_reschedule(event.event_id)
                    ),
                    rx.dropdown_menu.separator(),
                    rx.dropdown_menu.item(
                        "Cancelar publicación",
                        color_scheme="red",
                        on_click=PlannerState.ask_cancel(event.event_id),
                    ),
                ),
            ),
            size="2",
        ),
    )


# ---------------------------------------------------------------------------
# Calendario — hour axis × seven days, compact


def _chip_edge(event) -> rx.Var:
    """The chip's left edge carries the state at a glance: grass published, tomato
    failed; for what is still planned, accent approved, amber pending or overdue,
    tomato rejected, gray cancelled/unknown. Computed from the state alone, as one
    `.q-cal-chip--*` class per state (`assets/qualify-planner.css`), so the colour is
    the sheet's, not the page's."""
    return rx.match(
        event.status_label,
        ("Publicado", "q-cal-chip--published"),
        ("Fallido", "q-cal-chip--failed"),
        rx.cond(
            event.muted,
            "q-cal-chip--idle",
            rx.cond(
                event.overdue,
                "q-cal-chip--overdue",
                rx.match(
                    event.approval_tone,
                    ("ok", "q-cal-chip--approved"),
                    ("warn", "q-cal-chip--pending"),
                    ("error", "q-cal-chip--rejected"),
                    "q-cal-chip--idle",
                ),
            ),
        ),
    )


def _chip_detail(event) -> rx.Component:
    """Everything about the event, as a preview on hover — the chip stays one line so
    every hour of the grid keeps the same height. Nothing depends on the hover (N12): a
    tap on the chip opens the event's panel, which shows all of this and more."""
    return rx.vstack(
        rx.hstack(
            card_media(grid_src(event.grid_url, event.thumbnail_url), event.video_url, "3.25rem"),
            rx.vstack(
                rx.text(event.title, size="2", weight="bold", style=T.CLAMP_2),
                rx.text(
                    event.date_label + " · " + event.time_label,
                    size="1",
                    color=T.TEXT_MUTED,
                    class_name="q-nums",
                ),
                spacing="1",
                min_width="0",
            ),
            spacing="3",
            align="start",
            width="100%",
        ),
        rx.cond(
            event.caption_excerpt != "",
            rx.text(event.caption_excerpt, size="1", color=T.TEXT_MUTED, style=T.CLAMP_2),
        ),
        rx.flex(
            rx.hstack(
                channel_mark(event.platform),
                rx.text(event.account_label, size="1", weight="medium"),
                align="center",
                spacing="1",
            ),
            destination_badge(event.destination, event.destination_label),
            temperature_badge(event.temperature, event.temperature_label, event.temperature_hint),
            wrap="wrap",
            gap="0.4rem",
            align="center",
        ),
        rx.flex(
            signal_pill(event.approval_label, event.approval_tone),
            signal_pill(event.status_label, event.status_tone),
            wrap="wrap",
            gap="0.3rem",
        ),
        campaign_badge(event.campaign_name, event.campaign_color),
        rx.cond(
            event.tags.length() > 0,
            rx.flex(rx.foreach(event.tags, tag_badge_plain), wrap="wrap", gap="0.25rem"),
        ),
        readiness_note(event.readiness_note),
        rx.text("Ábrela para ver y cambiar", size="1", color=T.TEXT_MUTED),
        spacing="2",
        width="17rem",
    )


_PREVIEW_ON_KEYBOARD_FOCUS = rx.Var(
    "((e) => { if (!e.target.matches(':focus-visible')) e.preventDefault(); })"
).to(rx.EventChain)


def _calendar_chip(event) -> rx.Component:
    """A one-line event chip: picture, time, channel, destination and Cold/Hot by glyph
    and colour. One line, so five fit in an hour of the grid; the full
    detail opens on hover (`_chip_detail`) and the event's panel on click. A Hot POST
    glows like embers, a Cold one is frosted (`q-chip-temp--*`)."""
    # m-25463540: a real button, so Tab reaches it and Enter and Space open it.
    chip = rx.el.button(
        # The picture lives in the hover card: a seventh of the screen fits the time
        # and three glyphs, not a thumbnail too. The time gives way first (ellipsis);
        # the glyphs never shrink.
        rx.box(
            # m-25026486: the time whole or not at all — «9:33», then « a. m.» only where
            # it fits (`.q-cal-chip` container query); never cut mid-token.
            rx.text(
                rx.el.span(event.time_hm, class_name="q-chip-hm"),
                rx.el.span(" " + event.time_suffix, class_name="q-chip-suffix"),
                size="1",
                weight="bold",
                class_name="q-nums q-chip-time",
            ),
            # The event's state by glyph (the word is in the hover card and the name):
            # ✓ published, ✕ failed, ⚠ pending / expired / not ready.
            rx.match(
                event.status_label,
                (
                    "Publicado",
                    rx.icon("circle-check", size=12, color=T.tone_color("ok", 10), flex_shrink="0"),
                ),
                (
                    "Fallido",
                    rx.icon("circle-x", size=12, color=T.tone_color("error", 10), flex_shrink="0"),
                ),
                rx.cond(
                    event.overdue | (event.readiness_note != ""),
                    rx.icon(
                        "triangle-alert", size=11, color=T.tone_color("warn", 10), flex_shrink="0"
                    ),
                ),
            ),
            rx.box(class_name="q-chip-gap"),
            # QUA-143: the campaign's flag, before the channel — identity, not state.
            campaign_mark(event.campaign_name, event.campaign_color),
            channel_mark(event.platform),
            rx.cond(
                event.destination != "",
                rx.center(
                    destination_icon(event.destination, 10),
                    class_name="q-dest-dot q-dest-dot--sm q-dest-" + event.destination,
                    title=event.destination_label,
                ),
            ),
            temperature_badge(
                event.temperature, event.temperature_label, event.temperature_hint, compact=True
            ),
            class_name="q-chip-line",
        ),
        type="button",
        # stop_propagation: the cell behind the chip opens "Programar publicación" on click.
        on_click=PlannerState.open_detail(event.event_id).stop_propagation,
        # The preview opens on focus only with the keyboard: the focus that comes back after
        # closing the panel with the mouse would leave it open with no pointer on it (Radix
        # skips opening when the focus event is default-prevented).
        on_focus=_PREVIEW_ON_KEYBOARD_FOCUS,
        # The accessible name says the day, which only the column shows, and everything
        # the glyphs say: title, channel,
        # destination, temperature and the event's state word (QUA-118).
        aria_label=event.date_label
        + " · "
        + event.time_label
        + " · "
        + event.title
        + " · "
        + event.account_label
        + rx.cond(event.campaign_name != "", " · Campaña " + event.campaign_name, "")
        + rx.cond(event.destination_label != "", " · " + event.destination_label, "")
        + rx.cond(event.temperature_label != "", " · " + event.temperature_label, "")
        + rx.cond(event.output_label != "", " · " + event.output_label, "")
        + " · "
        + event.status_label
        + rx.cond(event.approval_label != event.status_label, " · " + event.approval_label, ""),
        # The chip is a control on the calendar card (`.q-cal-chip`): its material, its
        # state edge and its muted look all come from the sheet.
        class_name="q-cal-chip "
        + _chip_edge(event).to(str)
        + rx.cond(event.muted, " q-cal-chip--muted", "")
        + " q-lift q-chip-temp q-chip-temp--"
        + event.temperature,
    )
    return rx.hover_card.root(
        rx.hover_card.trigger(rx.box(chip, class_name="q-chip-trigger")),
        rx.hover_card.content(_chip_detail(event), side="right", align="start", size="1"),
        open_delay=250,
        close_delay=80,
    )


def _status_glyph(event) -> rx.Component:
    """The event's state as a small icon: ✓ published, ✕ failed, ⏱ otherwise."""
    return rx.match(
        event.status_label,
        ("Publicado", rx.icon("circle-check", size=13, color=T.tone_color("ok", 10))),
        ("Fallido", rx.icon("circle-x", size=13, color=T.tone_color("error", 10))),
        rx.icon("clock", size=13, color=T.TEXT_MUTED),
    )


def _hour_list_row(event) -> rx.Component:
    """One compact row of the hour's full list: time, then the POST's title over
    account · destination, then status/channel/destination glyphs. A click opens the
    event's side panel."""
    return rx.el.button(
        rx.text(event.time_label, size="1", weight="bold", class_name="q-nums q-hour-list-time"),
        rx.box(
            rx.text(event.title, size="1", weight="medium", class_name="q-hour-list-title"),
            rx.text(
                event.account_label + " · " + event.destination_label,
                size="1",
                color=T.TEXT_MUTED,
                class_name="q-hour-list-title q-hour-list-sub",
            ),
            min_width="0",
        ),
        rx.hstack(
            campaign_mark(event.campaign_name, event.campaign_color),
            channel_mark(event.platform),
            rx.cond(
                event.destination != "",
                rx.center(
                    destination_icon(event.destination, 10),
                    class_name="q-dest-dot q-dest-dot--sm q-dest-" + event.destination,
                ),
            ),
            rx.box(_status_glyph(event), title=event.status_label, display="flex"),
            align="center",
            spacing="1",
        ),
        type="button",
        title=event.status_label,
        class_name="q-hour-list-row",
        on_click=PlannerState.open_detail(event.event_id).stop_propagation,
    )


def _more_pill(cell) -> rx.Component:
    """«+N más»: from the sixth event of an hour on. Opens, right beside it, exactly
    the N events that did not fit — title, account, destination and state — and each
    row opens the event's panel."""
    # Reflex wraps the trigger's child in a Flex that IS the trigger, so a stop on the
    # button itself kept the list from ever opening. The stop lives out here instead:
    # the trigger handles the click first, then the slot under it never sees it (it
    # would open «Programar publicación»).
    return rx.box(
        rx.popover.root(
            rx.popover.trigger(
                rx.button(
                    rx.icon("layers", size=12),
                    "+" + cell.more_count.to_string() + " más",
                    type="button",
                    variant="soft",
                    size="1",
                    class_name="q-cell-more",
                    title="Ver las publicaciones que no caben en la celda",
                ),
            ),
            rx.popover.content(
                rx.vstack(
                    rx.hstack(
                        rx.text(
                            "+" + cell.more_count.to_string() + " más",
                            size="2",
                            weight="bold",
                            color=T.tone_color("accent", 11),
                        ),
                        rx.spacer(),
                        rx.text(cell.heading, size="1", color=T.TEXT_MUTED),
                        align="center",
                        width="100%",
                    ),
                    rx.box(
                        rx.foreach(cell.more, _hour_list_row),
                        class_name="q-hour-list",
                    ),
                    spacing="2",
                    width="19rem",
                    max_width="calc(100vw - 2rem)",
                ),
                # Right beside the pill, pointing at it: «these are the +N». Radix flips it
                # to the left on the last days of the week, where the right has no room.
                side="right",
                align="center",
                side_offset=6,
                size="1",
            ),
        ),
        on_click=rx.event.stop_propagation,
        width="100%",
    )


def _group_chip(entry) -> rx.Component:
    """m-25026241 (calendar): the published events of one account in one batch (m-25026486) as ONE
    chip — «2:12 a. m. · 9 publicaciones» — that opens, right beside it, their rows
    (the same list «+N más» opens); each row opens the event's panel. Radix gives the
    trigger its keyboard and `aria-expanded`."""
    return rx.box(
        rx.popover.root(
            rx.popover.trigger(
                rx.button(
                    # m-25026486: never a clipped word — the stack glyph and the NUMBER
                    # always fit; «publicaciones» shows only where the chip is wide
                    # enough for it whole (`.q-cell-group` container query). Then the
                    # same ✓ and network glyphs a single chip carries (never colour alone).
                    rx.box(
                        rx.icon("layers", size=12, flex_shrink="0", class_name="q-chip-stack"),
                        # «7:00 · 9» — the start time first, like the single chips, so the
                        # number never reads as an hour; «publicaciones» only when whole.
                        rx.el.span(
                            rx.el.span(entry.cards[0].time_hm, class_name="q-nums"),
                            " · ",
                            rx.el.span(entry.count.to_string(), class_name="q-nums"),
                            rx.el.span(" publicaciones", class_name="q-chip-word"),
                            class_name="q-chip-count",
                        ),
                        rx.icon(
                            "circle-check",
                            size=12,
                            color=T.tone_color("ok", 10),
                            flex_shrink="0",
                            class_name="q-chip-ok",
                        ),
                        channel_mark(entry.cards[0].platform),
                        class_name="q-chip-line",
                    ),
                    type="button",
                    variant="soft",
                    size="1",
                    class_name="q-cell-more q-cell-group",
                    aria_label=entry.aria_label,
                    title=entry.label,
                ),
            ),
            rx.popover.content(
                rx.vstack(
                    rx.text(entry.label, size="2", weight="bold"),
                    rx.box(rx.foreach(entry.cards, _hour_list_row), class_name="q-hour-list"),
                    spacing="2",
                    width="19rem",
                    max_width="calc(100vw - 2rem)",
                ),
                side="right",
                align="center",
                side_offset=6,
                size="1",
            ),
        ),
        on_click=rx.event.stop_propagation,
        width="100%",
    )


def _cell_entry(entry) -> rx.Component:
    return rx.cond(entry.is_group, _group_chip(entry), _calendar_chip(entry.cards[0]))


def _day_header(day) -> rx.Component:
    """A day's head, sticky over its column: name and number, today in the accent with
    its underline, a past day muted (`.q-cal-day*`, `assets/qualify-planner.css`)."""
    return rx.center(
        rx.hstack(
            rx.text(
                day.weekday,
                size="2",
                weight=rx.cond(day.is_today, "bold", "regular"),
                class_name="q-cal-day-name",
            ),
            rx.text(day.day_number, size="2", weight="bold", class_name="q-nums q-cal-day-num"),
            spacing="2",
            align="center",
        ),
        class_name=rx.cond(
            day.is_today,
            "q-cal-head q-cal-day q-cal-day--today",
            rx.cond(day.is_past, "q-cal-head q-cal-day q-cal-day--past", "q-cal-head q-cal-day"),
        ),
    )


def _hour_cell(cell) -> rx.Component:
    """A clickable slot: a click on its empty area opens "Programar publicación" for this
    day and hour. A not-past slot shows a "+" on hover (`q-planner-slot*` in
    `assets/qualify-planner.css`) so it reads as "you can add here": in the corner when
    the slot is empty, under the chips when it has posts. Past days get neither."""
    slot = rx.vstack(
        rx.cond(
            ~cell.is_past & (cell.cards.length() == 0),
            rx.el.span(rx.icon("plus", size=T.ICON_SM), class_name="q-planner-slot-plus"),
        ),
        rx.foreach(cell.visible_entries, _cell_entry),
        rx.cond(cell.more_count > 0, _more_pill(cell)),
        # One chip leaves room under it: the "+" shows there on hover, never over a chip.
        rx.cond(
            ~cell.is_past & (cell.cards.length() == 1),
            rx.el.span(
                rx.icon("plus", size=12),
                class_name="q-planner-slot-plus q-planner-slot-plus--below",
            ),
        ),
        on_click=PlannerState.open_assign_for_slot(cell.day_iso, cell.hour),
        title=rx.cond(cell.is_past, "", "Programar una publicación a esta hora"),
        cursor=rx.cond(cell.is_past, "default", "pointer"),
        class_name=rx.cond(
            cell.is_today,
            "q-planner-slot q-cal-cell q-cal-cell--today",
            "q-planner-slot q-cal-cell",
        ),
        position="relative",
        spacing="1",
        padding="0.25rem",
        # An hour is at least this tall; one with more posts grows to show up to five
        # chips (`CELL_VISIBLE`) and, past that, «+N más». The whole row grows with its
        # fullest cell (grid rows stretch), so the seven days stay aligned.
        min_height="4.25rem",
        height="100%",  # fills its row when a neighbour cell made it taller
        width="100%",
        min_width="0",
    )
    # QUA-118 drag & drop: a «Sin programar» card dropped here opens the drawer
    # prefilled with this day and hour. `on_drag_over` must prevent the default or the
    # browser never fires the drop; a past day is not a target.
    return DropBox.create(
        slot,
        on_drag_over=rx.event.prevent_default,
        on_drop=PlannerState.drop_on_slot(cell.day_iso, cell.hour).prevent_default,
        class_name=rx.cond(
            PlannerState.dragging & ~cell.is_past,
            "q-drop-target q-drop-target--active",
            "q-drop-target",
        ),
        width="100%",
        min_width="0",
    )


def _hour_row(row) -> rx.Component:
    return rx.fragment(
        rx.box(
            rx.text(row.label, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
            id="q-hour-" + row.key.to_string(),
            padding="0.25rem 0.5rem 0 0",
            text_align="right",
            white_space="nowrap",
            class_name="q-cal-hour",
        ),
        rx.foreach(row.cells, _hour_cell),
    )


def _calendar() -> rx.Component:
    """The week as one card (`.q-cal`): the sticky day row on top, the hour axis on the
    left, seven columns of slots. Material and hairlines are the sheet's."""
    return rx.box(
        rx.grid(
            rx.box(class_name="q-cal-head"),
            rx.foreach(PlannerState.days, _day_header),
            rx.foreach(PlannerState.rows, _hour_row),
            # Radix's own `columns` prop, not a css `grid_template_columns`: Radix's base
            # `.rt-Grid { grid-template-columns: minmax(0, 1fr) }` can win the cascade over
            # an emotion class of equal specificity, collapsing the week to one column.
            columns=_GRID_COLUMNS,
            width="100%",
        ),
        class_name="q-cal",
        # The grid scrolls inside its own box (the sticky day headers stick to it), so
        # the whole week fits the screen the way a calendar does, not a tall page.
        id=SCROLL_ID,
        max_height="calc(100vh - 15.5rem)",
        min_height="22rem",
        overflow_y="auto",
        width="100%",
    )


# ---------------------------------------------------------------------------
# Lista — grouped by day


def _list_item(event) -> rx.Component:
    return rx.hstack(
        rx.text(
            event.time_label,
            size="4",
            weight="medium",
            class_name="q-nums q-plist-time",
            min_width="4.5rem",
            padding_top="0.9rem",
        ),
        rx.hstack(
            # A real button (Tab, Enter); its name replaces the text inside it.
            rx.el.button(
                card_media(
                    grid_src(event.grid_url, event.thumbnail_url), event.video_url, "3.5rem"
                ),
                rx.vstack(
                    rx.text(event.title, size="3", weight="bold", style=T.ONE_LINE, width="100%"),
                    rx.cond(
                        event.caption_excerpt != "",
                        rx.text(
                            event.caption_excerpt,
                            size="2",
                            color=T.TEXT_MUTED,
                            style=T.ONE_LINE,
                            width="100%",
                        ),
                    ),
                    rx.hstack(
                        platform_badge(event.platform),
                        rx.text(event.account_label, size="1", color=T.TEXT_MUTED),
                        # One type pill per publication (`EventCardVM.type_label`).
                        rx.cond(
                            event.destination != "",
                            destination_badge(
                                event.destination,
                                event.type_label,
                                # a carousel goes out as a post: not the post's grid
                                icon=rx.cond(
                                    event.type_label == "Carrusel",
                                    rx.icon(KIND_ICONS["carousel"], size=12),
                                    destination_icon(event.destination),
                                ),
                            ),
                            tag(event.type_label),
                        ),
                        temperature_badge(
                            event.temperature, event.temperature_label, event.temperature_hint
                        ),
                        campaign_badge(event.campaign_name, event.campaign_color),
                        rx.foreach(event.tags, tag_badge_plain),
                        align="center",
                        spacing="2",
                        wrap="wrap",
                        # Without a width the row takes its longest pill's and runs
                        # under the state pills.
                        width="100%",
                    ),
                    readiness_note(event.readiness_note),
                    spacing="1",
                    min_width="0",
                    flex="1",
                ),
                rx.flex(
                    signal_pill(event.approval_label, event.approval_tone),
                    signal_pill(event.status_label, event.status_tone),
                    direction="column",
                    align="end",
                    gap="0.3rem",
                    class_name="q-plist-pills",
                ),
                type="button",
                on_click=PlannerState.open_detail(event.event_id),
                aria_label=event.title
                + ", "
                + event.time_label
                + ", "
                + event.status_label
                + rx.cond(event.approval_label != "", ", " + event.approval_label, "")
                + rx.cond(event.readiness_note != "", ", " + event.readiness_note, ""),
                class_name="q-plist-body",
            ),
            _card_menu(event),
            opacity=rx.cond(event.muted, "0.55", "1"),
            align="center",
            spacing="2",
            flex="1",
            min_width="0",
            # The card material with the state on its left edge (amber when overdue).
            class_name=rx.cond(
                event.overdue, "q-plist-card q-plist-card--overdue q-lift", "q-plist-card q-lift"
            ),
        ),
        align="start",
        spacing="3",
        width="100%",
        class_name="q-plist-item",
    )


def _strip_thumb(card) -> rx.Component:
    """One picture of a folded row's strip: the image, or — a reel with no poster — the
    film glyph on the neutral tile (never an empty frame; no video is loaded here)."""
    return rx.cond(
        (card.thumbnail_url == "") & (card.video_url != ""),
        rx.center(
            rx.icon("film", size=T.ICON_SM),
            width="2.5rem",
            height="2.5rem",
            min_width="2.5rem",
            class_name="q-post-media q-post-media--empty",
        ),
        thumbnail(grid_src(card.grid_url, card.thumbnail_url), "2.5rem"),
    )


def _list_group(entry) -> rx.Component:
    """m-25026241 (list): what went out together from one account in one batch (m-25026486), folded
    into one row — its time, a strip of their pictures (then «+N»), how many and where;
    a real button that unfolds the usual cards, each with its own «⋯» menu."""
    is_open = PlannerState.open_groups.contains(entry.key)
    first = entry.cards[0]
    row = rx.el.button(
        rx.vstack(
            rx.hstack(
                rx.foreach(entry.preview, _strip_thumb),
                rx.cond(
                    entry.preview_more > 0,
                    rx.text(
                        "+" + entry.preview_more.to_string(),
                        size="2",
                        weight="bold",
                        color=T.TEXT_MUTED,
                    ),
                ),
                rx.spacer(),
                rx.cond(
                    is_open,
                    rx.icon("chevron-up", size=T.ICON_MD),
                    rx.icon("chevron-down", size=T.ICON_MD),
                ),
                spacing="1",
                align="center",
                width="100%",
            ),
            rx.hstack(
                rx.text(entry.count.to_string() + " publicaciones", size="3", weight="bold"),
                signal_pill(first.status_label, first.status_tone),
                align="center",
                spacing="2",
                wrap="wrap",
            ),
            rx.hstack(
                platform_badge(first.platform),
                rx.text(first.account_label, size="1", color=T.TEXT_MUTED, style=T.ONE_LINE),
                align="center",
                spacing="2",
                min_width="0",
                max_width="100%",
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        type="button",
        aria_label=entry.aria_label,
        aria_expanded=rx.cond(is_open, "true", "false"),
        on_click=PlannerState.toggle_group(entry.key),
        class_name="q-plist-card q-lift q-plist-group",
        min_height=T.TAP,
    )
    return rx.vstack(
        rx.hstack(
            rx.text(
                entry.time_label,
                size="4",
                weight="medium",
                class_name="q-nums q-plist-time",
                min_width="4.5rem",
                padding_top="0.9rem",
            ),
            row,
            align="start",
            spacing="3",
            width="100%",
            class_name="q-plist-item",
        ),
        rx.cond(
            is_open,
            rx.vstack(
                rx.foreach(entry.cards, _list_item),
                spacing="2",
                width="100%",
            ),
        ),
        spacing="2",
        width="100%",
    )


def _list_entry(entry) -> rx.Component:
    return rx.cond(entry.is_group, _list_group(entry), _list_item(entry.cards[0]))


def _list_day(day) -> rx.Component:
    return rx.cond(
        day.count > 0,
        rx.vstack(
            rx.hstack(
                rx.heading(
                    day.title,
                    size="4",
                    as_="h2",
                    color=rx.cond(day.is_today, T.tone_color("accent", 11), T.TEXT_STRONG),
                ),
                rx.spacer(),
                rx.cond(
                    ~day.is_past,
                    rx.button(
                        rx.icon("calendar-plus", size=T.ICON_SM),
                        "Elegir día y hora",
                        size="3",
                        variant="ghost",
                        min_height=T.TAP,
                        on_click=PlannerState.open_assign_for_day(day.iso),
                        disabled=~PlannerState.has_connections,
                    ),
                ),
                align="center",
                width="100%",
            ),
            rx.foreach(day.groups, _list_entry),
            spacing="2",
            width="100%",
            padding_bottom="0.75rem",
        ),
    )


def _program_waiting_button() -> rx.Component:
    """«Programar mis {n} publicaciones»: the drawer with all of them preselected."""
    return rx.button(
        rx.icon("calendar-plus", size=T.ICON_MD),
        PlannerState.waiting_action,
        size="3",
        variant="solid",
        min_height=T.TAP,
        on_click=PlannerState.open_assign_waiting,
        disabled=~PlannerState.has_connections,
    )


def _waiting_line() -> rx.Component:
    """Below 80em the panel is not beside the week, so a week that already has
    publications still says what is waiting, with the button that plans it (m-24842982
    UX review). Hidden once the owner opened the panel, which shows the same."""
    return rx.cond(
        PlannerState.has_waiting
        & (PlannerState.total_events > 0)
        & ~PlannerState.unscheduled_open_narrow,
        rx.el.div(
            card(
                rx.flex(
                    rx.text(PlannerState.waiting_body, size="2"),
                    _program_waiting_button(),
                    direction="column",
                    gap="0.75rem",
                    align="start",
                ),
                padding="0.9rem",
            ),
            class_name="q-stacked-only",
            width="100%",
        ),
    )


def _create_link() -> rx.Component:
    return button_link(CREATE_ACTION, size="3", min_height=T.TAP, href="/create")


def _filtered_week() -> rx.Component:
    """The filters left nothing: the same way out as the «Filtros» panel."""
    return empty_state(
        "filter",
        FILTERED_WEEK_TITLE,
        FILTERED_WEEK_BODY,
        rx.button(
            "Quitar filtros",
            variant="soft",
            size="2",
            min_height=T.TAP,
            on_click=PlannerState.clear_week_filters,
        ),
        card=True,
    )


def _empty_week() -> rx.Component:
    """An empty week is never a dead end (N8): with approved publications waiting it
    counts them and plans them all in one tap (m-24842982 — on a phone this is the only
    place they show); with none, it sends to create one."""
    return empty_state(
        "calendar-days",
        EMPTY_WEEK_TITLE,
        PlannerState.waiting_body,
        rx.cond(PlannerState.has_waiting, _program_waiting_button(), _create_link()),
        card=True,
    )


def _list() -> rx.Component:
    return rx.vstack(
        rx.cond(
            (PlannerState.total_events == 0) & (PlannerState.load_error == ""),
            rx.cond(PlannerState.week_filtered, _filtered_week(), _empty_week()),
        ),
        _waiting_line(),
        rx.foreach(PlannerState.days, _list_day),
        spacing="3",
        width="100%",
    )


# ---------------------------------------------------------------------------
# Sin programar


def _post_option(post) -> rx.Component:
    """A «Sin programar» card: the shared `post_card`, draggable onto a calendar cell
    (QUA-118); «Elegir día y hora» stays as the click path for keyboard and touch, and
    the photo and title open the publication."""
    return post_card(
        post,
        actions=rx.button(
            rx.icon("calendar-plus", size=T.ICON_SM),
            "Elegir día y hora",
            size="3",
            variant="soft",
            width="100%",
            min_height=T.TAP,
            on_click=PlannerState.open_assign_for_post(post.post_id),
            disabled=~PlannerState.has_connections,
        ),
        href=rx.cond(post.detail_href != "", post.detail_href + PlannerState.week_return_query, ""),
        on_drag_start=PlannerState.start_drag(post.post_id),
        on_drag_end=PlannerState.end_drag,
    )


def _unscheduled_panel() -> rx.Component:
    """The approved publications waiting for a date, as a `card` beside the week
    (sticky on a wide screen, stacked above it on a narrow one — `q-unscheduled-slot`)."""
    body = rx.vstack(
        rx.hstack(
            rx.heading("Por programar", size="3", as_="h2"),
            rx.badge(
                PlannerState.unscheduled_count,
                variant="soft",
                color_scheme="gray",
                radius="full",
                class_name="q-nums",
            ),
            rx.spacer(),
            rx.icon_button(
                rx.icon("x", size=T.ICON_MD),
                size="3",
                variant="ghost",
                color_scheme="gray",
                aria_label="Cerrar panel",
                min_width=T.TAP,
                min_height=T.TAP,
                on_click=PlannerState.close_unscheduled,
            ),
            align="center",
            spacing="2",
            width="100%",
        ),
        rx.text(
            "Publicaciones aprobadas que esperan día, hora y cuenta.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        rx.cond(
            PlannerState.unscheduled_count > 0,
            rx.vstack(
                rx.foreach(PlannerState.unscheduled, _post_option),
                spacing="2",
                width="100%",
            ),
            rx.vstack(
                rx.text(PlannerState.waiting_body, size="2", color=T.TEXT_MUTED),
                button_link(
                    CREATE_ACTION,
                    size="2",
                    variant="soft",
                    min_height=T.TAP,
                    href="/create",
                ),
                spacing="2",
                padding="1rem 0",
            ),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )
    return card(body, padding="0.9rem")


def _unscheduled_slot() -> rx.Component:
    """Where the panel sits. Left automatic, it shows only on a wide screen
    (`q-wide-only`, ≥ 80em, where it sits beside the week); once the owner opens or
    closes it, that holds everywhere."""
    return rx.cond(
        (PlannerState.unscheduled_open_wide & ~_auto_unscheduled_yields())
        | PlannerState.unscheduled_open_narrow,
        rx.el.div(
            _unscheduled_panel(),
            class_name=rx.cond(
                PlannerState.unscheduled_auto,
                "q-unscheduled-slot q-wide-only",
                "q-unscheduled-slot",
            ),
        ),
    )


# ---------------------------------------------------------------------------
# Header + toolbar


def _view_toggle() -> rx.Component:
    # Plain div for the responsive switch: Radix's base classes can outrank an emotion
    # `display` set on its own components (see `_calendar`).
    return rx.el.div(
        rx.segmented_control.root(
            rx.segmented_control.item(
                rx.hstack(rx.icon("list", size=T.ICON_SM), "Lista", spacing="1", align="center"),
                value=VIEW_LIST,
            ),
            rx.segmented_control.item(
                rx.hstack(
                    rx.icon("calendar-days", size=T.ICON_SM),
                    "Calendario",
                    spacing="1",
                    align="center",
                ),
                value=VIEW_CALENDAR,
            ),
            value=PlannerState.view_mode,
            on_change=PlannerState.set_view_mode,
        ),
        class_name="q-planner-desktop q-view-toggle",
    )


def _assign_button() -> rx.Component:
    return rx.button(
        rx.icon("plus", size=T.ICON_MD),
        "Programar publicación",
        on_click=PlannerState.open_assign_blank,
        disabled=~PlannerState.has_connections,
        size="3",
        min_height=T.TAP,
    )


def _connection_filter() -> rx.Component:
    return filter_select(
        "Cuenta",
        rx.select.item("Todas las cuentas", value="all"),
        rx.foreach(
            PlannerState.connections,
            lambda c: rx.select.item(c.label, value=c.id),
        ),
        select_id="planner-connection-filter",
        value=PlannerState.connection_filter,
        on_change=PlannerState.set_connection_filter,
        stacked=True,
        popper=True,
    )


def _unscheduled_button(is_open: rx.Var[bool]) -> rx.Component:
    """«Por programar» and its count, the toolbar's way to the panel. No glyph: on a
    360 px phone the whole bar has to fit one line (m-24842987)."""
    return rx.button(
        "Por programar",
        rx.badge(
            PlannerState.waiting_count,
            variant=rx.cond(PlannerState.waiting_count > 0, "solid", "soft"),
            radius="full",
            size="1",
            class_name="q-nums",
        ),
        size="2",
        variant=rx.cond(is_open, "soft", "ghost"),
        color_scheme="gray",
        min_height=T.TAP,
        aria_pressed=is_open,
        on_click=PlannerState.toggle_unscheduled(is_open),
    )


def _week_arrow(icon: str, label: str, on_click: rx.event.EventHandler) -> rx.Component:
    return rx.icon_button(
        rx.icon(icon, size=T.ICON_MD),
        size="3",
        variant="ghost",
        color_scheme="gray",
        aria_label=label,
        min_width=T.TAP,
        min_height=T.TAP,
        on_click=on_click,
    )


def _week_bar() -> rx.Component:
    """«‹ ›», «Hoy», «Por programar» and its count — one line at 360 px, before the week
    (m-24842987): four 44 px targets and nothing else."""
    return rx.hstack(
        # «‹ ›» closer together (spacing 1): slack for a two-digit «Por programar»
        # count at 360 px, without shrinking any target below 44 px.
        rx.hstack(
            _week_arrow("chevron-left", "Semana anterior", PlannerState.previous_week),
            _week_arrow("chevron-right", "Semana siguiente", PlannerState.next_week),
            spacing="1",
            align="center",
        ),
        rx.button(
            "Hoy",
            size="2",
            variant=rx.cond(PlannerState.is_current_week, "soft", "outline"),
            color_scheme="gray",
            min_height=T.TAP,
            on_click=PlannerState.go_to_today,
        ),
        # One button per width: the panel's automatic default differs between a
        # phone and a wide screen, so each one toggles what is on its own screen.
        rx.el.div(
            _unscheduled_button(PlannerState.unscheduled_open_wide & ~_auto_unscheduled_yields()),
            class_name="q-wide-only",
        ),
        rx.el.div(
            _unscheduled_button(PlannerState.unscheduled_open_narrow),
            class_name="q-stacked-only",
        ),
        # Lista / Calendario: desktop only (`q-planner-desktop`), so the phone's bar is untouched.
        _view_toggle(),
        align="center",
        spacing="2",
        wrap="nowrap",
        class_name="q-planner-bar",
    )


def _toolbar() -> rx.Component:
    """Which week (month and dates) with «Filtros» beside it; under it, the bar."""
    return rx.vstack(
        rx.hstack(
            rx.vstack(
                rx.heading(PlannerState.month_label, size="4", as_="h2"),
                rx.text(PlannerState.week_label, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
                # The zone moved into «Filtros»; the city whose hours these are is always
                # said here (nothing before the first load has named it).
                rx.cond(
                    PlannerState.tz_city_label,
                    rx.text("Horas de " + PlannerState.tz_city_label, size="1", color=T.TEXT_MUTED),
                ),
                spacing="0",
                min_width="0",
            ),
            rx.spacer(),
            filters_button(PlannerState.filters_active_count, PlannerState.open_filters),
            align="center",
            width="100%",
        ),
        _week_bar(),
        spacing="2",
        width="100%",
    )


# ---------------------------------------------------------------------------
# «Filtros» — a side panel (full screen on a phone): account, tags, time zone


def _search_box(value: rx.Var[str], on_change, placeholder: str) -> rx.Component:
    # No auto focus: on a phone it would open the keyboard over the panel.
    return rx.input(
        rx.input.slot(rx.icon("search", size=T.ICON_SM)),
        value=value,
        on_change=on_change,
        placeholder=placeholder,
        size="3",
        width="100%",
    )


def _filter_section(title: str | rx.Var, *children: rx.Component) -> rx.Component:
    return rx.vstack(
        rx.heading(title, size="3", as_="h3"),
        *children,
        spacing="2",
        width="100%",
    )


def _tag_filter_row(tag) -> rx.Component:
    """One tag in the filter: the row toggles it; the trash turns the row itself into
    «¿Eliminar?» — the confirmation lives where the tap was, no dialog."""
    selected = PlannerState.tag_filter.contains(tag.id)
    row = rx.hstack(
        # A real button (keyboard: Tab + Enter/Space); the trash sits beside it, not
        # inside it, so a screen reader announces each one on its own.
        rx.button(
            # An icon, not rx.checkbox: Radix's checkbox is itself a <button>.
            rx.cond(
                selected,
                rx.icon("square-check", size=T.ICON_SM),
                rx.icon("square", size=T.ICON_SM),
            ),
            tag_dot(tag),
            rx.text(tag.name, size="2", style=T.ONE_LINE),
            variant="ghost",
            color_scheme="gray",
            size="2",
            flex="1",
            min_width="0",
            justify="start",
            min_height=T.TAP,
            aria_pressed=selected,
            on_click=PlannerState.toggle_tag_filter(tag.id),
        ),
        rx.icon_button(
            rx.icon("trash-2", size=T.ICON_SM),
            size="3",
            variant="ghost",
            color_scheme="gray",
            aria_label="Eliminar etiqueta",
            min_width=T.TAP,
            min_height=T.TAP,
            on_click=PlannerState.ask_delete_tag(tag.id, tag.name),
        ),
        align="center",
        spacing="2",
        width="100%",
        min_height=T.TAP,
        padding="0 0 0 0.5rem",
        border_radius=T.RADIUS_CONTROL,
        background=rx.cond(selected, T.SURFACE_BG_RAISED, "transparent"),
    )
    confirm = rx.vstack(
        rx.text(
            "¿Eliminar «" + tag.name + "»? Se quita de todas las publicaciones.",
            size="2",
        ),
        rx.hstack(
            rx.button(
                "Cancelar",
                size="2",
                variant="soft",
                color_scheme="gray",
                min_height=T.TAP,
                on_click=PlannerState.cancel_delete_tag,
            ),
            rx.button(
                "Eliminar",
                size="2",
                color_scheme="red",
                min_height=T.TAP,
                on_click=PlannerState.confirm_delete_tag,
            ),
            spacing="2",
        ),
        spacing="2",
        width="100%",
        padding="0.5rem",
        border_radius=T.RADIUS_CONTROL,
        background=T.tone_color("error", 3),
    )
    return rx.cond(PlannerState.delete_tag_id == tag.id, confirm, row)


def _tags_filter() -> rx.Component:
    empty = rx.vstack(
        rx.text("Sin etiquetas", size="2", weight="bold"),
        rx.text(
            "Usa etiquetas para organizar tu semana: escribe un nombre arriba para "
            "crear la primera.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        spacing="1",
        padding="0.5rem 0",
    )
    return _filter_section(
        "Etiquetas",
        rx.text(
            "Muestra las publicaciones con cualquiera de las marcadas.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        _search_box(PlannerState.tag_query, PlannerState.set_tag_query, "Buscar etiquetas"),
        rx.cond(
            PlannerState.can_create_tag,
            rx.button(
                rx.icon("plus", size=T.ICON_SM),
                "Crear etiqueta «" + PlannerState.tag_query + "»",
                variant="ghost",
                size="2",
                width="100%",
                justify="start",
                min_height=T.TAP,
                on_click=PlannerState.create_tag_from_filter,
            ),
        ),
        rx.cond(
            PlannerState.tags.length() == 0,
            rx.cond(PlannerState.can_create_tag, rx.fragment(), empty),
            rx.vstack(
                rx.foreach(PlannerState.tag_results, _tag_filter_row),
                spacing="1",
                width="100%",
            ),
        ),
        rx.cond(
            PlannerState.tag_filter_count > 0,
            rx.button(
                "Quitar las etiquetas marcadas",
                variant="ghost",
                color_scheme="gray",
                size="2",
                min_height=T.TAP,
                on_click=PlannerState.clear_tag_filter,
            ),
        ),
    )


def _tz_row(option) -> rx.Component:
    selected = option.value == PlannerState.tz_name
    # A real button: Tab + Enter/Space reach it, not only a tap or a click.
    return rx.button(
        rx.box(
            rx.cond(selected, rx.icon("check", size=T.ICON_SM)),
            width="1rem",
            flex_shrink="0",
        ),
        rx.text(
            option.city + rx.cond(option.country != "", ", " + option.country, ""),
            size="2",
            weight=rx.cond(selected, "bold", "regular"),
            style=T.ONE_LINE,
        ),
        rx.spacer(),
        # a zone without a Spanish name is already named by its offset: said once
        rx.cond(
            option.city != option.offset_label,
            rx.text("(" + option.offset_label + ")", size="1", color=T.TEXT_MUTED, flex_shrink="0"),
        ),
        on_click=PlannerState.choose_tz(option.value),
        variant="ghost",
        color_scheme="gray",
        size="2",
        aria_pressed=selected,
        justify="start",
        width="100%",
        min_height=T.TAP,
        padding="0 0.5rem",
        border_radius=T.RADIUS_CONTROL,
        background=rx.cond(selected, T.SURFACE_BG_RAISED, "transparent"),
    )


def _timezone_filter() -> rx.Component:
    return _filter_section(
        "Zona horaria",
        rx.text(
            "Ves y programas la semana con la hora de " + PlannerState.tz_city_label + ". "
            "Cambiarla aquí no cambia la zona de tu negocio.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        _search_box(
            PlannerState.tz_query,
            PlannerState.set_tz_query,
            "Buscar ciudad o país",
        ),
        rx.cond(
            PlannerState.tz_suggestions_shown,
            rx.fragment(
                rx.text("Sugerencias", size="1", color=T.TEXT_MUTED, weight="medium"),
                rx.vstack(
                    rx.foreach(PlannerState.tz_suggestions, _tz_row), spacing="0", width="100%"
                ),
            ),
        ),
        rx.text("Todas las zonas horarias", size="1", color=T.TEXT_MUTED, weight="medium"),
        rx.vstack(
            rx.foreach(PlannerState.tz_results, _tz_row),
            spacing="0",
            width="100%",
            max_height="18rem",
            overflow_y="auto",
        ),
    )


def _filters_drawer() -> rx.Component:
    """«Filtros» as the module's side panel: a full screen on a phone, so every row is a
    thumb-sized target and nothing hides behind a hover (N12)."""
    return drawer(
        rx.vstack(
            _connection_filter(),
            rx.divider(),
            _tags_filter(),
            rx.divider(),
            _timezone_filter(),
            spacing="4",
            width="100%",
            class_name="q-filters",
        ),
        open=PlannerState.filters_open,
        on_open_change=PlannerState.set_filters_open,
        title="Filtros",
        icon="sliders-horizontal",
        description="Elige qué publicaciones ves y con qué hora.",
        footer=rx.hstack(
            rx.cond(
                PlannerState.filters_active_count > 0,
                clear_filters_button(PlannerState.clear_week_filters),
            ),
            rx.spacer(),
            rx.button(
                "Ver mi semana",
                size="3",
                min_height=T.TAP,
                on_click=PlannerState.set_filters_open(False),
            ),
            width="100%",
            align="center",
        ),
        width="26rem",
    )


# ---------------------------------------------------------------------------
# Page


def _views() -> rx.Component:
    """Calendario on desktop when chosen; Lista when chosen, and always on a phone. The
    responsive switch lives on plain divs (`q-planner-desktop` / `q-planner-mobile` in
    `assets/qualify-planner.css`), not on Radix boxes, whose base `display` can outrank
    it."""
    return rx.box(
        rx.cond(
            PlannerState.is_list_view,
            _list(),
            rx.fragment(
                rx.el.div(_calendar(), class_name="q-planner-desktop"),
                rx.el.div(_list(), class_name="q-planner-mobile"),
            ),
        ),
        flex="1",
        min_width="0",
        width="100%",
    )


def _loading() -> rx.Component:
    return rx.vstack(
        skeleton_rows(1, height="2.5rem"),
        skeleton_rows(1, height="24rem", radius=T.RADIUS_CARD),
        spacing="2",
        width="100%",
    )


def _season_notice() -> rx.Component:
    """m-24976896: «Navidad está cerca: crea tus stickers y videos.» → Tu marca with that
    season chosen, or «Ahora no» (it does not come back for that season). A card of
    «Qualify te sugiere» since m-25249767 (§11.12-e): a date on the calendar, not a
    proposal of the AI, so no ✦."""
    notice = PlannerState.season_notice
    return rx.cond(
        notice.season_key != "",
        suggestion_card(
            "Fecha especial",
            rx.text(notice.text),
            use_label=notice.action_label,
            on_use=[NavState.fold_assist_sheet, rx.redirect(notice.action_href)],
            on_other=PlannerState.dismiss_season_notice,
            other_label=notice.dismiss_label,
            ai=False,
        ),
    )


def _waiting_suggestion() -> rx.Component:
    """The approved publications with no date: «Programar mis {n} publicaciones» opens
    the drawer with all of them picked. Nothing is scheduled until the owner confirms
    there (assisted, never autonomous)."""
    return rx.cond(
        PlannerState.has_waiting,
        suggestion_card(
            "Por programar",
            rx.text(PlannerState.waiting_body),
            rx.cond(
                ~PlannerState.has_connections,
                rx.text(
                    "Conecta una cuenta en ",
                    rx.link("Tus redes", href="/connections"),
                    " para ",
                    rx.cond(PlannerState.waiting_count == 1, "programarla.", "programarlas."),
                    size="2",
                    color=T.TEXT_MUTED,
                ),
            ),
            use_label=PlannerState.waiting_action,
            on_use=[NavState.fold_assist_sheet, PlannerState.open_assign_waiting],
            disabled=~PlannerState.has_connections,
            ai=False,
        ),
    )


def planner_assistant() -> rx.Component:
    """«Qualify te sugiere» on Tu semana (§11.12-e): what is waiting for a date and the
    season notice — data the week already reads, no new call. Idle (column starts
    closed) when neither is there."""
    return assistant_panel(
        rx.vstack(
            _waiting_suggestion(),
            _season_notice(),
            # Nothing while the first load runs or after a failed one: «Nada pendiente»
            # would be a claim the page cannot back yet.
            rx.cond(
                PlannerState.assist_idle & (PlannerState.load_error == ""),
                empty_state(
                    "calendar-check",
                    "Nada pendiente por ahora",
                    "Aquí te avisamos cuando tengas publicaciones aprobadas sin fecha o "
                    "se acerque una fecha especial.",
                    button_link(
                        CREATE_ACTION,
                        size="2",
                        variant="soft",
                        min_height=T.TAP,
                        href="/create",
                    ),
                    compact=True,
                ),
            ),
            spacing="3",
            width="100%",
        ),
        count=PlannerState.assist_count,
        idle=PlannerState.assist_idle,
    )


def _auto_unscheduled_yields() -> rx.Var[bool]:
    """With the suggestions column open, the automatic «Por programar» card does not
    also open beside the week: the panel carries the same publications, and three
    columns beside a seven-day grid leave each day ~50 px at 1440 px. The owner's own
    choice in the toolbar still wins."""
    return PlannerState.unscheduled_auto & ~assist_shown_closed(PlannerState.assist_idle)


def planner_index() -> rx.Component:
    return app_shell(
        route_history(
            PlannerState.enter_history,
            ack=PlannerState.history_ack,
            on_leave=PlannerState.leave_flow,
        ),
        page_header(
            "Tu semana",
            "Tus publicaciones de la semana, listas para aprobar y programar.",
            _assign_button(),
            assistant_toggle(count=PlannerState.assist_count, idle=PlannerState.assist_idle),
            kicker=planner_back_link(),  # m-24986801: «‹ Aprobados» when opened from there
        ),
        page_body(
            week_notice(),  # m-25042561: scheduled posts that show old data
            rx.cond(
                PlannerState.load_error != "",
                retry_callout(
                    PlannerState.load_error,
                    # the same week; no flow left in the address is reopened
                    PlannerState.load(False),
                    session_lost=PlannerState.load_error == _NO_TENANT,
                    loading=PlannerState.loading,
                ),
            ),
            rx.cond(
                # A failed read says nothing about the accounts.
                ~PlannerState.has_connections
                & ~PlannerState.loading
                & (PlannerState.load_error == ""),
                rx.vstack(
                    callout(
                        "No hay cuentas activas. Conecta o reactiva una en Tus redes para "
                        "poder programar.",
                        "warn",
                    ),
                    button_link(
                        "Ir a Tus redes",
                        href="/connections",
                        variant="soft",
                        size="3",
                        min_height=T.TAP,
                    ),
                    spacing="3",
                    align_items="start",
                    width="100%",
                ),
            ),
            _toolbar(),
            rx.cond(
                PlannerState.loading & (PlannerState.rows.length() == 0),
                _loading(),
                rx.flex(
                    _views(),
                    _unscheduled_slot(),
                    direction=rx.breakpoints(initial="column-reverse", lg="row"),
                    gap="1rem",
                    width="100%",
                    align="start",
                ),
            ),
            # m-25120704: under the week, where the month's post will show up
            monthly_post_card(),
            spacing="3",
        ),
        assign_drawer(),
        leave_form_dialog(),
        event_panel(),
        final_review_panel(),
        _filters_drawer(),
        # The page's clock: a quiet re-read of the week every REFRESH_SECONDS, so what
        # the worker published (or failed) shows without a manual reload. Client-side,
        # so it stops when the page is left.
        rx.moment(
            interval=REFRESH_SECONDS * 1000,
            on_change=[PlannerState.refresh_week, FinalReviewState.refresh],
            display="none",
        ),
        assistant=planner_assistant(),
    )
