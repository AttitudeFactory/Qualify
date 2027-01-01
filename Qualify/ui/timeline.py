"""`timeline` — the «Arma tu video» timeline (ED-00b m-25029104; built for ED-10 to take).

Anatomy (the proposal `.claude/epica-efectos-propuesta-linea-de-tiempo.md` §1, §3):

- a group «Línea de tiempo de tu video» with a ruler, three tracks («Fotos y videos»
  56 px, «Textos» and «Efectos» 44 px) and the playhead;
- every block is a button with its full name (`aria-pressed` when chosen); the chosen
  one shows its two handles OUTSIDE the block (44 × 56 px / 44 × 44 px), each a
  `role="slider"` with `aria-valuetext`;
- the playhead is a native range input («Momento del video», value text «0:05 de 0:12»);
- a `role="status"` line under it.

**Phone** (the component narrower than 52rem — the step's 900 px of §1.4 minus its padding,
measured on the component's own container, never the window): 1 s = 44 px, the tracks slide
horizontally INSIDE their box (the page never scrolls sideways) and the playhead stays
fixed 1.5 rem from the left edge (the first block starts there); sliding the tracks moves
the playhead. **Desktop**: the tracks fill
the width, the track names show on the left, a click on the ruler moves the playhead.

The playhead lives in the browser (`assets/timeline.js`): it is the same clock as the
preview (ED-01b), so the server never hears every half second. Blocks, the chosen block
and the edits are the screen's state: rows from `ui.timeline_vm` (strings only).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import reflex as rx

from . import timeline_vm as vm
from . import tokens as T
from .expandable_text import LESS_LABEL, MORE_LABEL
from .primitives import OrbitItem, asset_script, media_thumb, orbit_menu, slider

#: The script's name under `assets/`.
SCRIPT = "timeline.js"
#: ED-10 m-25026648: drag and drop — the pure math (tested with node) and the DOM half.
DRAG_CORE_SCRIPT = "timeline-drag-core.js"
DRAG_SCRIPT = "timeline-drag.js"
#: ED-12 m-25029107: photos and videos of the computer dropped on the timeline, with
#: the line that marks where they land.
INSERT_SCRIPT = "timeline-insert.js"
#: ED-12 UX review S4: the id of «Agregar»'s why (above the «+»), which the «+» names in
#: `aria-describedby` while it says something.
ADD_NOTE_ID = "q-tl-add-note"

Rows = rx.Var[list[dict[str, str]]]
Row = rx.Var[dict[str, str]]
#: ED-11b: each video block's strip cells, by the block's id.
Frames = rx.Var[dict[str, list[dict[str, str]]]]


def timeline_script() -> rx.Component:
    """Mount `assets/timeline.js` and the drag and drop (ED-10). Their guards keep one set
    of document listeners; a second mount only attaches the timelines now on the page,
    and the unmount lets go of the observers of a timeline that left (ED-10 review)."""
    names = (DRAG_CORE_SCRIPT, DRAG_SCRIPT, INSERT_SCRIPT, SCRIPT)
    script = ";".join(asset_script(name) for name in names)
    return rx.box(
        display="none",
        on_mount=rx.call_script(script),
        on_unmount=rx.call_script("window.__qTimeline && window.__qTimeline.sweep();"),
    )


#: The global the script fills before pressing the hidden key button.
KEY_GLOBAL = "window.__qTimelineKey"


def _key_trigger(on_key: Callable[[str, str, str], Any]) -> rx.Component:
    """The hidden button the script presses on ←/→/Escape over a block or a handle (an
    `rx.el.button`/`div` takes no `on_key_down` here); the handler receives
    `(id, edge, key)` read from `KEY_GLOBAL` — ``edge`` is "" for the block itself."""

    def read(field: str) -> rx.Var:
        return rx.Var(f"String(({KEY_GLOBAL} || {{}}).{field} || '')", _var_type=str)

    return rx.el.button(
        type="button",
        on_click=on_key(read("id"), read("edge"), read("key")),
        tab_index=-1,
        aria_hidden="true",
        display="none",
        custom_attrs={"data-tl-key-trigger": ""},
    )


#: The global the drag script fills before pressing the hidden drop button.
DROP_GLOBAL = "window.__qTimelineDrop"


def _drag_trigger(on_drag: Callable[[str, str, float], Any]) -> rx.Component:
    """The hidden button `assets/timeline-drag.js` presses when a block is dropped: the
    handler receives `(id, what, value)` — «move» and the new index of a video or photo,
    «time» and the new start (seconds) of a text or effect, or (ED-03) «start»/«end» and
    where a handle was released."""
    block_id = rx.Var(f"String(({DROP_GLOBAL} || {{}}).id || '')", _var_type=str)
    what = rx.Var(f"String(({DROP_GLOBAL} || {{}}).what || '')", _var_type=str)
    value = rx.Var(f"Number(({DROP_GLOBAL} || {{}}).value || 0)", _var_type=float)
    return rx.el.button(
        type="button",
        on_click=on_drag(block_id, what, value),
        tab_index=-1,
        aria_hidden="true",
        display="none",
        custom_attrs={"data-tl-drag-trigger": ""},
    )


def _handle(row: Any, edge: str) -> rx.Component:
    """One handle of the chosen block: a slider the keyboard moves ½ s with ←/→, and —
    ED-03 m-25026623 — a finger or a mouse drags at once (`assets/timeline-drag.js`; no
    long press: it is not the block's move). Its value is in the handle's own unit —
    seconds of the video for a video's piece, of the final video for a text or effect —
    within `aria-valuemin`/`-max`; ``data-tl-at`` (where the block starts on the track),
    ``data-tl-from`` (the value its start handle has) and ``data-tl-speed`` place it on
    the track."""
    return rx.el.div(
        rx.el.span(class_name="q-tl__grip", aria_hidden="true"),
        # D9 P1 = B: a bar that is off says why to the screen reader too — the reason is a
        # hidden word the bar's `aria-describedby` points at (`{edge}_why` is its id then)
        rx.cond(
            row[f"{edge}_off"] != "",
            rx.el.span(row[f"{edge}_off_why"], id=row[f"{edge}_why"], hidden=True),
        ),
        tab_index=0,
        class_name=f"q-tl__handle q-tl__handle--{edge}",
        custom_attrs={
            "role": "slider",
            "aria-label": row[f"{edge}_handle"],
            # «Desde 0:04» / «Hasta 0:09» (ED-03 UX review)
            "aria-valuetext": row[f"{edge}_value"],
            "aria-valuenow": row[f"{edge}_now"],
            "aria-valuemin": row[f"{edge}_min"],
            "aria-valuemax": row[f"{edge}_max"],
            "aria-orientation": "horizontal",
            # ED-14: why it stops at an edge, when the row says it (``*_why``, an id; ""
            # points at nothing)
            "aria-describedby": row[f"{edge}_why"],
            "data-tl-handle": edge,
            "data-tl-id": row["id"],
            "data-tl-at": row["start"],
            "data-tl-from": row["start_now"],
            "data-tl-speed": row["speed"],
            # the bubble's word while it is dragged («Desde», «Hasta», «Empieza»…)
            "data-tl-word": row[f"{edge}_label"],
            # m-25205615 (D9): a part with AI not created yet — the handle moves whole
            # seconds (the script reads the joins' frames here; "" on any other handle)
            "data-tl-secs": row["secs_data"],
            # D9 P1 = B: the start bar the block before does not let move is off, and its
            # reason is its tooltip («La parte de antes ya está creada»)
            "aria-disabled": row[f"{edge}_off"],
            "data-tl-off": row[f"{edge}_off_why"],
            "title": row[f"{edge}_off_why"],
        },
    )


def _picture(src: rx.Var[str]) -> rx.Component:
    """ED-11 (m-25026650): a block's picture — one `<img alt="">` at its start (the
    block's name already says what it is) and the same picture repeated along the rest
    (`background-repeat: repeat-x`, `.q-tl__pic`), so a wide block reads as a strip
    and a narrow one shows only the picture. Never a new frame: ``src`` is a picture the
    screen already holds."""
    return rx.el.span(
        rx.el.img(
            src=src,
            alt="",
            class_name="q-tl__pic-img",
            loading="lazy",
            decoding="async",
            draggable=False,
        ),
        class_name="q-tl__pic",
        aria_hidden="true",
        style={"backgroundImage": rx.Var.create('url("') + src + '")'},
    )


def _strip(row: Any, cells: Any, thumb_base: rx.Var[str] | str) -> rx.Component:
    """ED-11b (m-25029110): a video block's frame strip — the server's ONE JPEG of a tile
    per second, cut into cells by CSS (`.q-tl__strip`), each placed in SECONDS from the
    block's start (``--c-at`` / ``--c-len`` over the block's ``--b-len``, as the blocks
    themselves are placed), so it holds on a phone and a desktop and at any scale. Each
    cell crops its tile out of the image with ``background-position`` (percentages:
    ``strip_size`` makes one tile the cell's picture) and centres it. Decorative: the
    block's name says what it is. Drawn under the whole block — also under the veil of a
    transition in, so every frame stays on its second of the ruler."""
    image = rx.Var.create('url("') + thumb_base + row["strip"] + '")'
    return rx.el.span(
        rx.foreach(
            cells,
            lambda cell: rx.el.span(
                rx.el.span(
                    class_name="q-tl__frame-pic",
                    style={"backgroundPosition": cell["pos"]},
                ),
                class_name="q-tl__frame-cell",
                style={"--c-at": cell["at"], "--c-len": cell["len"]},
            ),
        ),
        class_name="q-tl__strip",
        aria_hidden="true",
        style={
            "--s-img": image,
            "--s-size": row["strip_size"],
            "--s-ratio": row["strip_ratio"],
            "--s-w": row["strip_w"],
        },
    )


def _icon_of(name: Any, icons: Sequence[str], *, size: int = 11) -> rx.Component:
    """One of `icons` by its name (an `rx.icon` needs its tag when compiled)."""
    return rx.match(
        name,
        *((icon, rx.icon(icon, size=size, aria_hidden="true")) for icon in icons[1:]),
        rx.icon(icons[0], size=size, aria_hidden="true"),
    )


#: ED-07: the modes' icons (docs/design-system.md §5.10.1), «Nueva»'s first (the default).
_AI_MODE_ICONS = ("wand-sparkles", "copy", "corner-down-right")
#: …and the states' marks with a shape (the rest show the dot).
_AI_STATE_ICONS = ("clock", "check", "circle-x", "triangle-alert")


def _ai_lines(row: Any) -> rx.Component:
    """ED-07 (m-25026638): a «parte con IA»'s two lines on «Fotos y videos» — line 1 ✦,
    the mode's icon and its short word (`.q-tl__mode`, a category); line 2 its name and
    seconds before «Crear» (`.q-tl__ai-name`), its state after (`.q-tl__state`, a mark
    and its word in its tone). Never colour alone; its whole name is the button's
    `aria-label`."""
    mode = rx.el.span(
        rx.el.span(
            rx.icon(T.AI_ICON, size=11, aria_hidden="true"),
            _icon_of(row["ai_mode_icon"], _AI_MODE_ICONS),
            rx.el.span(row["ai_badge"], class_name="q-tl__mode-word"),
            class_name="q-tl__mode",
        ),
        class_name="q-tl__ai-line",
        aria_hidden="true",
    )
    state = rx.el.span(
        rx.cond(
            row["ai_state_icon"] != "",
            _icon_of(row["ai_state_icon"], _AI_STATE_ICONS),
            rx.el.span(class_name="q-tl__state-dot", aria_hidden="true"),
        ),
        rx.el.span(row["ai_state_word"], class_name="q-tl__state-word"),
        class_name="q-tl__state",
        custom_attrs={"data-tone": row["ai_tone"]},
    )
    name = rx.el.span(
        rx.el.span(row["label"], class_name="q-tl__label"),
        rx.el.span(" · " + row["ai_secs"], class_name="q-tl__secs"),
        class_name="q-tl__ai-name",
    )
    return rx.fragment(
        mode,
        rx.el.span(
            rx.cond(row["ai_state"] == "plan", name, state),
            class_name="q-tl__ai-line",
            aria_hidden="true",
        ),
    )


def _block(
    row: Any,
    *,
    selected: rx.Var[str],
    on_select: Callable[[str], Any],
    thumb_base: rx.Var[str] | str = "",
    overlap: bool = False,
    frames: Frames | None = None,
    ai_on: rx.Var[bool] | bool = False,
    ref: bool = False,
) -> rx.Component:
    chosen = row["id"] == selected
    # ED-11: a video or a photo with a picture shows it under its name and seconds
    # (`_picture`); without one, the frame with the film / photo icon and its name — never
    # an empty box. A text «Aa», an effect ✦. ED-11b: a video whose file has the server's
    # frame strip shows it instead (`_strip`, only on «Fotos y videos»).
    strip = (row["strip"] != "") if frames is not None else None
    pic = row["thumb"] != ""
    if strip is not None:
        pic = pic | strip
    thumb = {"size": "40px", "icon_size": T.ICON_MD}
    icon = rx.match(
        row["kind"],
        ("video", media_thumb("", icon="film", **thumb)),
        ("photo", media_thumb("", icon="image", **thumb)),
        ("text", rx.el.span("Aa", class_name="q-tl__aa")),
        # m-25112921: an avatar — a person's icon, its name and seconds beside it
        ("avatar", rx.icon("user-round", size=T.ICON_MD)),
        rx.icon("sparkles", size=T.ICON_SM),
    )
    if ref:
        # m-25142725: a reference — its kind's icon (never colour alone)
        icon = rx.match(
            row["kind"],
            ("refvideo", media_thumb("", icon="film", **thumb)),
            ("refaudio", rx.icon("audio-lines", size=T.ICON_MD)),
            media_thumb("", icon="image", **thumb),
        )
    # ED-11 review: under the picture, its film / photo icon centred on the block — it
    # shows through when the picture does not load (a `/r2media` token past its hour) or
    # is hidden (high contrast), so the block is never a bare grey box. No script.
    # ED-07 (m-25026638): a «parte con IA» only while the screen's state says so (`ai_on`,
    # a state var: the switch is read on the server, never when the page is compiled); a
    # screen without AI parts passes nothing and renders as before
    plain = rx.cond(
        row["kind"] == "photo",
        rx.icon("image", size=T.ICON_MD),
        rx.icon("film", size=T.ICON_MD),
    )
    is_ai = (row["kind"] == vm.AI_KIND) & ai_on if isinstance(ai_on, rx.Var) else None
    fallback = (
        rx.cond(is_ai, rx.icon(T.AI_ICON, size=T.ICON_MD), plain) if is_ai is not None else plain
    )
    under = rx.el.span(
        fallback,
        class_name="q-tl__pic-fallback",
        aria_hidden="true",
    )
    picture: rx.Component = _picture(thumb_base + row["thumb"])
    if strip is not None and frames is not None:
        # UX review: the strip goes OVER the picture of before (transparent), which shows
        # until its frames load and whenever they do not
        picture = rx.fragment(
            rx.cond(row["thumb"] != "", picture),
            rx.cond(strip, _strip(row, frames[row["id"]], thumb_base)),  # type: ignore[index]
        )
    own = rx.fragment(
        rx.el.span(row["label"], class_name="q-tl__label", aria_hidden="true"),
        rx.cond(
            (pic | (row["kind"] == "avatar")) & (row["secs"] != ""),
            rx.el.span(row["secs"], class_name="q-tl__secs", aria_hidden="true"),
        ),
        rx.cond(
            row["speed_tag"] != "",
            rx.el.span(row["speed_tag"], class_name="q-tl__speed", aria_hidden="true"),
        ),
        # m-25142725: «De tu producto», «No se usa», «No se usa aquí» (its name says it)
        *(
            [
                rx.cond(
                    row["ref_tag"] != "",
                    rx.el.span(row["ref_tag"], class_name="q-tl__ref-tag", aria_hidden="true"),
                )
            ]
            if ref
            else []
        ),
    )
    button = rx.el.button(
        rx.cond(
            pic,
            rx.fragment(under, picture),
            rx.el.span(icon, class_name="q-tl__icon", aria_hidden="true"),
        ),
        # ED-07: a «parte con IA» draws its two lines (docs/design-system.md §5.10.1)
        rx.cond(is_ai, _ai_lines(row), own) if is_ai is not None else own,
        type="button",
        class_name="q-tl__block",
        on_click=on_select(row["id"]),
        aria_label=row["name"],
        aria_pressed=rx.cond(chosen, "true", "false"),
        custom_attrs={
            # its help is read once, from the timeline's hidden span (`vm.HELP_IDS`)
            "aria-describedby": row["help_id"],
            "data-tl-block": row["kind"],
            "data-tl-id": row["id"],
            # where it sits and how long, in seconds (the drag reads them)
            "data-tl-start": row["start"],
            "data-tl-len": row["length"],
            # ED-11: it shows its picture (the name and seconds go over it)
            "data-tl-pic": rx.cond(pic, "1", "0"),
            # ED-11b: its picture is the server's frame strip
            **({"data-tl-strip": rx.cond(strip, "1", "0")} if strip is not None else {}),
            # ED-13: in a clash (two texts in one place at once) — the warning tone
            "data-tl-warn": rx.cond(row["warn"] == "1", "1", "0"),
            # ED-07: a «parte con IA»'s state (`plan` before «Crear»; "" on other blocks)
            **({"data-ai-state": rx.cond(is_ai, row["ai_state"], "")} if is_ai is not None else {}),
            # m-25205615 (PR 2): a created part's stretch — dragging its centre slides it
            **({"data-tl-slide": row["slide_data"]} if is_ai is not None else {}),
            # m-25142725: a reference under no AI part that uses it
            **({"data-ref-off": row["ref_off"]} if ref else {}),
        },
    )
    # m-25114465 («bloques enteros, encimados»): the start of a «Fotos y videos» block
    # laid over the block before it — its transition in — marked with the transition's
    # stripes (Deivid, option A: its icon goes on the join's point). Only a picture: the
    # join's point says it in words (`_join`'s name), nothing here takes the focus or is
    # read twice. The block's name and picture start after it (`data-tl-in`).
    overlay = (
        [
            rx.cond(
                row["join_kind"] != "",
                rx.el.span(
                    class_name="q-tl__overlap",
                    aria_hidden="true",
                    style={"--b-in": row["join_in"]},
                ),
            )
        ]
        if overlap
        else []
    )
    return rx.el.div(
        button,
        *overlay,
        # a row may say it has no handles the screen moves yet (``handles`` "")
        rx.cond(
            chosen & (row["handles"] != ""),
            rx.fragment(
                rx.cond(row["has_start"] != "", _handle(row, "start")),
                _handle(row, "end"),
            ),
        ),
        role="listitem",
        class_name="q-tl__item",
        style={
            "--b-start": row["start"],
            "--b-len": row["length"],
            **({"--b-in": row["join_in"]} if overlap else {}),
        },
        custom_attrs={
            "data-tl-chosen": rx.cond(chosen, "true", "false"),
            **({"data-tl-in": rx.cond(row["join_kind"] != "", "1", "")} if overlap else {}),
            # ED-14: it starts / ends the track — that handle sits inside the block
            "data-tl-at-start": row["at_start"],
            "data-tl-at-end": row["at_end"],
            # m-25142725: a reference whole under one AI part slides with it while that
            # part is dragged (`assets/timeline-drag.js`; "" = it stays)
            **({"data-tl-follow": row["follow"]} if ref else {}),
        },
    )


def _lane(
    track: str,
    rows: Rows,
    **block_props: Any,
) -> rx.Component:
    """One track. An empty one stays a blank row of the same height (no hint text); its
    accessible name says it is empty."""
    label = vm.TRACK_LABELS[track]
    media = track == vm.TRACK_MEDIA
    return rx.el.div(
        rx.foreach(rows, lambda row: _block(row, overlap=media, **block_props)),
        role="list",
        aria_label=rx.cond(
            rows.length() > 0,  # type: ignore[attr-defined]
            label,
            vm.EMPTY_TRACK_NAMES[track],
        ),
        class_name=f"q-tl__lane q-tl__lane--{track}",
    )


def _effect_lane(rows: Any, names: Any, **block_props: Any) -> rx.Component:
    """ED-04 (m-25026627): one row of «Efectos»: its blocks, named «Efectos
    2» (``names["name"]``) or, empty, «Pista de efectos 2 vacía» (``names["empty"]``)."""
    return rx.el.div(
        rx.foreach(rows, lambda row: _block(row, **block_props)),
        role="list",
        aria_label=rx.cond(rows.length() > 0, names["name"], names["empty"]),
        class_name=f"q-tl__lane q-tl__lane--{vm.TRACK_EFFECT}",
        # the row a block dragged up or down lands on (`assets/timeline-drag.js`)
        custom_attrs={"data-tl-lane": names["index"]},
    )


def _ref_lane(rows: Any, names: Any, **block_props: Any) -> rx.Component:
    """m-25142725: one row of a reference track («Fotos de referencia 2»): its blocks are
    moved and trimmed in time, as a text's or an effect's; dragged up or down they change
    row inside their kind (`data-tl-lane`, `.q-tl__lane--refphoto`…)."""
    return rx.el.div(
        rx.foreach(rows, lambda row: _block(row, ref=True, **block_props)),
        role="list",
        aria_label=rx.cond(rows.length() > 0, names["name"], names["empty"]),
        class_name=names["cls"],
        custom_attrs={"data-tl-lane": names["index"], "data-tl-ref-kind": names["kind"]},
    )


def _ref_column(column: Any) -> rx.Component:
    """One AI part's column across the reference tracks (a picture: the blocks' names
    and the panel say which part uses what): iris, amber over a cap with its capsule
    «⚠ 10 fotos · máx. 9» on top."""
    return rx.el.span(
        rx.cond(
            column["cap"] != "",
            rx.el.span(column["cap"], class_name="q-tl__ref-cap"),
        ),
        class_name="q-tl__ref-col",
        style={"--b-start": column["start"], "--b-len": column["length"]},
        custom_attrs={
            "data-tone": column["tone"],
            "data-mode": column["mode"],
            # m-25142725: it slides with its AI part while that part is dragged
            "data-tl-follow": column["id"],
        },
    )


def _ref_bubble(bubble: Any, thumb_base: rx.Var[str] | str) -> rx.Component:
    """m-25142725 (plegar): one reference as the product row's bubble (`.q-avatar-stack`,
    design-system §5.6) — a photo's picture, a video's (its «▶» without one), an audio's
    «♪»; what the AI does not use is dashed in amber (`data-off`, never colour alone: it
    goes first and the row's words say it). Pictures only: the toggle's name says it all."""
    props: dict[str, Any] = {
        "size": "2",
        "radius": "full",
        "aria_hidden": "true",
        "class_name": "q-avatar-thumb",
        # m-25143472: an Inspiración or Pinterest reference wears the AI's ring
        # (`data-origin`; the row's name says it in words)
        "custom_attrs": {"data-off": bubble["off"], "data-origin": bubble["origin"]},
    }

    def mark(glyph: str) -> rx.Component:
        return rx.avatar(fallback=glyph, **props)

    pic = rx.avatar(src=thumb_base + bubble["thumb"], fallback="", **props)
    return rx.match(
        bubble["kind"],
        ("photo", rx.cond(bubble["thumb"] != "", pic, mark(""))),
        (
            "video",
            rx.cond(
                bubble["thumb"] != "",
                rx.avatar(src=thumb_base + bubble["thumb"], fallback="▶", **props),
                mark("▶"),
            ),
        ),
        mark("♪"),
    )


def _ref_stack(bubbles: Any, row: Any, thumb_base: rx.Var[str] | str) -> rx.Component:
    """Up to 4 bubbles, or 3 and «+N» (`.q-avatar-more--wide`) — the server already cut
    them; a narrow row (`q-tl-fold` container under `NARROW_REM`) shows only the first
    and «+N» of all the rest (`.q-avatar-more--narrow`, ``row["more_narrow"]``)."""

    def more(count: Any, cls: str) -> rx.Component:
        return rx.cond(
            count != "",
            rx.avatar(
                fallback="+" + count,
                size="2",
                radius="full",
                aria_hidden="true",
                class_name=f"q-avatar-more {cls}",
            ),
        )

    return rx.el.span(
        rx.foreach(bubbles, lambda b: _ref_bubble(b, thumb_base)),
        more(row["more"], "q-avatar-more--wide"),
        more(row["more_narrow"], "q-avatar-more--narrow"),
        class_name="q-avatar-stack q-tl__ref-stack",
        aria_hidden="true",
    )


def _ref_toggle(refs: Mapping[str, Any]) -> rx.Component:
    """m-25142725 (plegar, question 2 = A): the group's header — ONE `<button>` of 44 px,
    the whole row its target, fixed id: «✦ Para la IA · no sale en tu video» and, with
    every part unfolded, «Ver menos», which folds them all (`aria-expanded="true"`); with
    some part folded (despliegue por parte, Deivid 2026-11-30), «Ver más», which unfolds
    them all (`aria-expanded="false"`). Its content changes, never the button: the focus
    stays on it."""
    collapsed = refs.get("collapsed", False)
    more = rx.el.span(
        rx.el.span(
            rx.cond(collapsed, MORE_LABEL, LESS_LABEL), class_name="q-tl__ref-toggle-more-word"
        ),
        rx.cond(
            collapsed,
            rx.icon("chevron-down", size=T.ICON_SM, aria_hidden="true"),
            rx.icon("chevron-up", size=T.ICON_SM, aria_hidden="true"),
        ),
        class_name="q-tl__ref-toggle-more",
    )
    return rx.el.button(
        rx.el.span(
            rx.el.span(
                rx.el.span(vm.REF_SEPARATOR, class_name="q-tl__ref-toggle-word"),
                class_name="q-tl__ref-toggle-sep",
            ),
            more,
            class_name="q-tl__ref-toggle-in",
        ),
        type="button",
        id=vm.REF_TOGGLE_ID,
        class_name="q-tl__ref-toggle",
        on_click=refs["on_toggle"],
        aria_label=rx.cond(collapsed, vm.REF_TOGGLE_MORE_NAME, vm.REF_TOGGLE_OPEN_NAME),
        custom_attrs={
            "aria-expanded": rx.cond(collapsed, "false", "true"),
            "aria-controls": vm.REF_LANES_ID,
        },
    )


def _ref_fold_row(
    row: Any, bubbles: Any, on_part: Any, thumb_base: rx.Var[str] | str
) -> rx.Component:
    """Folded (Deivid after the live test, 2026-11-30): ONE short row under an AI part, as
    long as the part (`--b-start`/`--b-len`, as the blocks: px on a phone, % on a desktop;
    never past `--b-room`), a button for THAT part (despliegue por parte, Deivid
    2026-11-30, `aria-controls`): folded, its bubbles, «Para la IA» over the total (or the
    warning) and «Ver más» — it unfolds only that part (`aria-expanded="false"`); unfolded,
    «Ver menos», which folds it again (`aria-expanded="true"`). Its name is the server's
    («Para la IA en la parte con IA 2: 3 fotos y 1 video. Ver más» / «Ver menos de la
    parte con IA 2»), so a narrow row still says it all. It slides with its part while
    that part is dragged (`data-tl-follow`, `data-tl-balloon`). A row over the references
    under no AI part (``off``) is dashed amber."""
    warn = row["warn_short"].to(str) != ""
    is_open = row["open"].to(str) == "1"
    folded_face = rx.el.span(
        _ref_stack(bubbles, row, thumb_base),
        rx.el.span(
            rx.el.span(
                rx.icon(T.AI_ICON, size=T.ICON_SM, aria_hidden="true"),
                vm.REF_FOLD_KEY,
                class_name="q-tl__ref-toggle-key",
            ),
            rx.el.span(row["summary"], class_name="q-tl__ref-toggle-value"),
            rx.cond(
                warn,
                rx.el.span(
                    rx.icon("triangle-alert", size=T.ICON_SM, aria_hidden="true"),
                    rx.el.span(row["warn_short"], class_name="q-tl__ref-toggle-warn-short"),
                    rx.el.span(row["warn_long"], class_name="q-tl__ref-toggle-warn-long"),
                    class_name="q-tl__ref-toggle-warn",
                ),
            ),
            class_name="q-tl__ref-toggle-txt",
        ),
        rx.el.span(
            rx.el.span(MORE_LABEL, class_name="q-tl__ref-toggle-more-word"),
            rx.icon("chevron-down", size=T.ICON_SM, aria_hidden="true"),
            class_name="q-tl__ref-toggle-more",
        ),
        class_name="q-tl__ref-toggle-in",
    )
    open_face = rx.el.span(
        rx.el.span(
            rx.el.span(LESS_LABEL, class_name="q-tl__ref-toggle-less-word"),
            rx.icon("chevron-up", size=T.ICON_SM, aria_hidden="true"),
            class_name="q-tl__ref-toggle-less",
        ),
        class_name="q-tl__ref-toggle-in",
    )
    return rx.el.button(
        rx.cond(is_open, open_face, folded_face),
        type="button",
        id=row["id"],
        class_name="q-tl__ref-toggle q-tl__ref-fold-row",
        on_click=on_part(row["key"]),
        aria_label=rx.cond(is_open, row["less_name"], row["name"]),
        # its room (seconds to the next row or the end): never drawn over the next row
        style={"--b-start": row["start"], "--b-len": row["length"], "--b-room": row["room"]},
        custom_attrs={
            "aria-expanded": rx.cond(is_open, "true", "false"),
            "aria-controls": vm.REF_LANES_ID,
            "data-folded": "1",
            "data-open": row["open"],
            "data-warn": rx.cond(warn & ~is_open, "1", ""),
            "data-off": row["off"],
            "data-tl-follow": row["part"],
            "data-tl-balloon": row["balloon"],
        },
    )


def _ref_group(
    lanes: rx.Var[list[list[dict[str, str]]]],
    names: rx.Var[list[dict[str, str]]],
    folded: rx.Var[str],
    columns: Rows,
    on_add: Any,
    block_props: Mapping[str, Any],
    refs: Mapping[str, Any] | None = None,
) -> rx.Component:
    """m-25142725 (Deivid 2026-11-27, decision 1): under «Fotos y videos», the thin line
    «✦ Para la IA · no sale en tu video», one column per AI part, the rows of
    «Fotos / Videos / Audios de referencia» that hold something and ONE folded row for
    the kinds that hold nothing («Sin videos ni audios de referencia · Agregar»), 44 px.
    Outside the AI parts' columns the tracks are striped: nothing there is used.

    Plegar (Deivid 2026-11-30, `docs/mockups/plegar-referencias/`): with at least one
    reference (``refs["has_refs"]``) the thin line is the 44 px header «Ver menos»
    (`_ref_toggle`) and the rows live in `#q-tl-refs` (`role="group"`, `hidden` while
    folded: neither Tab nor a screen reader enters what is not shown). Folded, one lane of
    44 px holds a short row under each AI part, as long as the part (`_ref_fold_row`),
    over the columns. Without any reference it stays the thin line and «Sin referencias
    todavía · Agregar» — nothing to fold."""
    fold = rx.cond(
        folded != "",
        rx.el.div(
            # UX review: the words and «Agregar» in ONE sticky span, so on a phone both
            # stay in view while the tracks slide
            rx.el.span(
                rx.el.span(folded, class_name="q-tl__ref-fold-text"),
                rx.el.button(
                    rx.icon("plus", size=T.ICON_SM, aria_hidden="true"),
                    vm.REF_FOLDED_ADD,
                    type="button",
                    class_name="q-tl__ref-fold-add",
                    on_click=on_add,
                    aria_label=folded + " · " + vm.REF_FOLDED_ADD,
                ),
                class_name="q-tl__ref-fold-in",
            ),
            class_name="q-tl__lane q-tl__ref-fold",
        ),
    )
    sep = rx.el.div(
        rx.el.span(vm.REF_SEPARATOR, class_name="q-tl__ref-sep-text"),
        class_name="q-tl__ref-sep",
        aria_hidden="true",
    )
    cols = rx.el.div(
        rx.foreach(columns, _ref_column), class_name="q-tl__ref-cols", aria_hidden="true"
    )
    rows = rx.foreach(
        lanes,
        lambda rows, i: _ref_lane(rows, names[i], **block_props),  # type: ignore[index]
    )
    help_span = rx.el.span(vm.REF_HELP, id=vm.REF_HELP_ID, class_name="q-edit-sr")
    if refs is None or "has_refs" not in refs:
        return rx.el.div(
            sep,
            cols,
            rows,
            fold,
            help_span,
            role="group",
            aria_label=vm.REF_GROUP_LABEL,
            class_name="q-tl__refs",
        )
    has_refs = refs["has_refs"]
    collapsed = refs["collapsed"]
    thumb_base = block_props.get("thumb_base", "")
    fold_lane = rx.el.div(
        rx.foreach(
            refs["fold_rows"],
            lambda row, i: _ref_fold_row(
                row,
                refs["fold_bubbles"][i],
                refs["on_part"],
                thumb_base,
            ),
        ),
        class_name="q-tl__ref-fold-lane",
    )
    return rx.el.div(
        # the header (it folds or unfolds every part) and, while some part is folded, the
        # lane of short rows (despliegue por parte, Deivid 2026-11-30)
        rx.cond(has_refs, rx.fragment(_ref_toggle(refs), rx.cond(collapsed, fold_lane)), sep),
        cols,
        rx.el.div(
            rows,
            fold,
            id=vm.REF_LANES_ID,
            role="group",
            aria_label=vm.REF_GROUP_LABEL,
            class_name="q-tl__ref-lanes",
            # only the unfolded parts' references show; none unfolded: hidden
            hidden=refs.get("lanes_hidden", collapsed),
        ),
        help_span,
        class_name="q-tl__refs",
        custom_attrs={
            "data-has-refs": rx.cond(has_refs, "1", ""),
            "data-folded": rx.cond(collapsed, "1", ""),
        },
    )


def _join(row: Any, on_join: Callable[[str], Any], selected: rx.Var[str]) -> rx.Component:
    """m-25114465 «la unión»: the point between two blocks of «Fotos y videos», a button
    named with its choice («Unión entre Video 1 y Foto 2: Corte»), centred on the overlap
    of the two blocks (``row["at"]``, seconds) and riding the track's TOP edge, as
    CapCut's transition button (`.q-tl__join`: absolute, it takes no room). While a block
    touching it is chosen (the one after, the one before it in the recipe or on the track)
    its trim handles sit right there and win: the point hides and leaves the tab order
    (``data-join-off``); one a handle only reaches is dimmed by `assets/timeline.js`
    (``data-join-near``). ``aria-expanded`` while its panel shows."""
    off = (selected != "") & (
        (row["id"] == selected) | (row["before"] == selected) | (row["beside"] == selected)
    )
    # Deivid (option A): a «Fundido» / «Barrido» point carries its icon, white on the
    # accent, CapCut-like; a «Corte» point is empty. A picture only: the name says it
    icon = rx.match(
        row["kind"],
        ("fundido", rx.icon("blend", size=12, class_name="q-tl__join-icon")),
        ("barrido", rx.icon("arrow-left-right", size=12, class_name="q-tl__join-icon")),
        rx.fragment(),
    )
    return rx.el.button(
        rx.el.span(icon, class_name="q-tl__join-dot", aria_hidden="true"),
        type="button",
        class_name="q-tl__join",
        on_click=on_join(row["id"]),
        aria_label=row["name"],
        title=row["name"],
        aria_expanded=rx.cond(row["open"] == "1", "true", "false"),
        style={"--j-at": row["at"]},
        custom_attrs={
            "data-join-kind": row["kind"],
            "data-join-warn": row["warn"],
            "data-join-id": row["id"],
            "data-join-off": rx.cond(off, "1", ""),
        },
        tab_index=rx.cond(off, -1, 0),
    )


def _joins(joins: Rows, on_join: Callable[[str], Any], selected: rx.Var[str]) -> rx.Component:
    """Every join, as a layer laid OVER «Fotos y videos» (Deivid 2026-11-26: «las pistas
    se mueven hacia abajo, no me gusta» — no row of its own): absolute, no height, no
    margin, so every track stays exactly where it was. Each point rides the track's top
    edge (half of it in the gap above), its target 24 px wide (WCAG 2.5.8's minimum, ~12
    px over each block at 375 px) and 44 px tall; the layer itself lets every other tap
    through to the blocks."""
    return rx.el.div(
        rx.foreach(joins, lambda row: _join(row, on_join, selected)),
        class_name="q-tl__joins",
    )


def _direction_item(way: Any) -> rx.Component:
    """One of «← Izquierda · → Derecha · ↑ Arriba · ↓ Abajo»: its arrow (the way the
    block moves in, `clip_joins_vm.DIRECTION_ICONS`) before its word."""
    arrow = rx.match(
        way["value"],
        ("right", rx.icon("arrow-right", size=T.ICON_SM, aria_hidden="true")),
        ("up", rx.icon("arrow-up", size=T.ICON_SM, aria_hidden="true")),
        ("down", rx.icon("arrow-down", size=T.ICON_SM, aria_hidden="true")),
        rx.icon("arrow-left", size=T.ICON_SM, aria_hidden="true"),
    )
    return rx.segmented_control.item(
        rx.el.span(arrow, way["label"], class_name="q-tl-join-way"),
        value=way["value"],
        min_height="44px",
        aria_label=way["label"],
        title=way["label"],
    )


def timeline_join_panel(
    row: Row,
    choices: rx.Var[list[dict[str, str]]],
    *,
    on_change: Callable[[Any], Any],
    on_done: Any,
    help_text: str,
    seconds: rx.Var[float] | float = 0.0,
    seconds_min: rx.Var[float] | float = 0.0,
    seconds_max: rx.Var[float] | float = 1.0,
    seconds_step: float = 0.1,
    on_seconds: Callable[[Any], Any] | None = None,
    directions: rx.Var[list[dict[str, str]]] | None = None,
    on_direction: Callable[[Any], Any] | None = None,
) -> rx.Component:
    """m-25114465: the open join's panel — its title («Unión entre el bloque 1 y el 2»),
    ``help_text``, its choices on the kit's segmented menu («Corte · Fundido ·
    Barrido», only those that fit: ``choices`` rows ``{value, label}``), why only
    «Corte» when that is all (``row["why"]``), the server's warning when a block is too
    short for its transitions (``row["problem"]``), how much longer the video takes to
    be ready with the choice (``row["slower"]``) and «Listo»."""
    return rx.el.div(
        rx.text(row["title"], size="2", weight="bold"),
        rx.text(help_text, size="1", color=T.TEXT_MUTED),
        rx.box(
            rx.segmented_control.root(
                rx.foreach(
                    choices,
                    lambda choice: rx.segmented_control.item(
                        choice["label"],
                        value=choice["value"],
                        min_height="44px",
                        aria_label=choice["label"],
                        title=choice["label"],
                    ),
                ),
                value=row["kind"],
                on_change=on_change,
                size="2",
                aria_label=row["title"],
                class_name="q-source-seg q-tl-seg q-seg-fill",
            ),
            width="100%",
            min_width="0",
        ),
        rx.cond(row["why"] != "", rx.text(row["why"], size="1", color=T.TEXT_MUTED)),
        *(
            [
                # Deivid 2026-11-26: the duration on the same bar as a text's fade
                # (`ui.text_panel._fade_row`): «Dura 0,5 s» over a `ui.slider`, 0,1 s a
                # step, the arrows move it, named by its own words; never past what fits
                rx.cond(
                    row["has_seconds"] == "1",
                    rx.el.div(
                        rx.text(
                            row["seconds_line"],
                            size="2",
                            weight="medium",
                            class_name="q-nums",
                            id="clip-join-seconds-line",
                        ),
                        rx.text(row["overlap_line"], size="1", color=T.TEXT_MUTED),
                        slider(
                            default_value=[seconds],
                            value=[seconds],
                            min=seconds_min,
                            max=seconds_max,
                            step=seconds_step,
                            on_change=on_seconds,
                            size="2",
                            width="100%",
                            aria_label=row["seconds_label"],
                            # «0,5 segundos»: `assets/timeline.js` puts it on the thumb
                            # (Radix Themes passes no props to it)
                            custom_attrs={"data-join-seconds": ""},
                        ),
                        class_name="q-tl-panel__field",
                    ),
                )
            ]
            if on_seconds is not None
            else []
        ),
        *(
            [
                # a wipe's way: «Izquierda · Derecha · Arriba · Abajo», a named group on
                # the kit's segmented menu (Radix radios: 44 px, the arrows move)
                rx.cond(
                    row["has_direction"] == "1",
                    rx.el.div(
                        rx.text(row["direction_title"], size="2", weight="medium"),
                        rx.box(
                            rx.segmented_control.root(
                                rx.foreach(directions, _direction_item),
                                value=row["direction"],
                                on_change=on_direction,
                                size="2",
                                aria_label=row["direction_title"],
                                class_name="q-source-seg q-tl-seg q-seg-fill",
                            ),
                            width="100%",
                            min_width="0",
                        ),
                        class_name="q-tl-panel__field",
                    ),
                )
            ]
            if directions is not None and on_direction is not None
            else []
        ),
        rx.cond(
            row["problem"] != "",
            rx.text(
                row["problem"],
                size="2",
                weight="medium",
                role="status",
                class_name="q-tl-panel__warn",
            ),
        ),
        rx.cond(
            row["slower"] != "",
            rx.hstack(
                rx.icon("clock", size=T.ICON_SM, aria_hidden="true"),
                rx.text(row["slower"], size="1"),
                spacing="1",
                align="center",
                color=T.TEXT_MUTED,
            ),
        ),
        rx.el.div(
            rx.button(
                vm.DONE_LABEL, type="button", on_click=on_done, class_name="q-tl-actions__btn"
            ),
            class_name="q-tl-panel__done",
        ),
        class_name="q-tl-panel",
        tab_index=-1,
        role="group",
        aria_label=row["title"],
        custom_attrs={"data-tl-join-panel": row["id"]},
    )


def timeline(
    *,
    media: Rows,
    texts: Rows,
    effects: Rows,
    ticks: Rows,
    total: rx.Var[str] | str,
    selected: rx.Var[str],
    on_select: Callable[[str], Any],
    status: rx.Var[str] | str = "",
    on_key: Callable[[str, str, str], Any] | None = None,
    on_drag: Callable[[str, str, float], Any] | None = None,
    status_action: rx.Component | None = None,
    effect_lanes: rx.Var[list[list[dict[str, str]]]] | None = None,
    effect_lane_names: rx.Var[list[dict[str, str]]] | None = None,
    thumb_base: rx.Var[str] | str = "",
    joins: Rows | None = None,
    on_join: Callable[[str], Any] | None = None,
    frames: Frames | None = None,
    ai_on: rx.Var[bool] | bool = False,
    refs: Mapping[str, Any] | None = None,
) -> rx.Component:
    """The timeline of one video.

    m-25142725: ``refs`` — ``shown`` (a state var: the Clip has AI parts), ``lanes`` and
    ``names`` (each reference row's blocks and names), ``folded`` (the one row for the
    kinds with nothing, "" when none), ``columns`` (one per AI part) and ``on_add`` (the
    folded row's «Agregar») — draws the reference tracks under «Fotos y videos»
    (`_ref_group`). Without it, nothing of them is drawn.

    ED-07 (m-25026638): ``ai_on`` — a screen's state var (`CreativeState.clip_ai_on`,
    `QUALIFY_CLIP_AI_PARTS` read on the server) — draws a «parte con IA» block (`ai`)
    with its two lines, ✦ and `data-ai-state`; never read from the environment here.

    m-25114465: with ``joins`` (rows `{id, at, kind, name, open, warn}`) and ``on_join(id)``
    a point sits on the line between every two blocks of «Fotos y videos» — «la unión»
    (`_join`); tapped, the screen shows its panel (`timeline_join_panel`).

    ``media`` / ``texts`` / ``effects``: rows of `timeline_vm.media_blocks` /
    `overlay_blocks`; ``ticks``: `timeline_vm.ticks`; ``total``: the length in seconds
    as a string (`timeline_vm.total_seconds`, for the CSS and the playhead's max).
    ``selected``: the chosen block's id ("" = none). ``on_select(id)``: a block was
    clicked (or Enter). ``on_key(id, edge, key)``: ←/→/Escape on a block (``edge`` "":
    ←/→ move it, Escape lets it go — §3.7) or on a handle (``edge`` "start"/"end": ←/→ =
    ½ s).
    ``status``: the live line («Moviste el video 2.»), a polite `role="status"`;
    ``status_action`` sits beside it (the editor's hint). ``on_drag(id, what,
    value)``: a block dropped (ED-10, `assets/timeline-drag.js`) — «move» with the new
    index of a video or photo, «time» with the new start of a text or effect, and
    (ED-03) «start»/«end» with a handle's new value in its own unit; without it nothing
    drags. The playhead is the browser's (`timeline_script`, mounted by the screen).

    ED-04 (m-25026627): with ``effect_lanes`` (its rows' blocks, row by row) and
    ``effect_lane_names`` (``{"name", "empty"}`` each) «Efectos» is several rows — the
    owner's effects never overlapping on a row; an effect dragged up or down changes
    row (`assets/timeline-drag.js`).

    ED-11 (m-25026650): ``thumb_base`` goes before each media row's ``thumb`` path (the
    browser's backend origin; "" when the rows carry whole addresses).

    ED-11b (m-25029110): ``frames`` — each video block's strip cells by the block's id
    (`timeline_vm.strip_cells`) — draws the server's frame strip under a video block whose
    row has a ``strip`` path (also after ``thumb_base``); a block without one keeps its
    picture."""
    block_props = {
        "selected": selected,
        "on_select": on_select,
        "thumb_base": thumb_base,
        "ai_on": ai_on,
    }
    lanes = effect_lanes is not None and effect_lane_names is not None
    effect_names: list[rx.Component] = [
        rx.foreach(
            effect_lane_names,  # type: ignore[arg-type]
            lambda names: rx.el.span(
                names["name"], class_name=f"q-tl__name q-tl__name--{vm.TRACK_EFFECT}"
            ),
        )
        if lanes
        else rx.el.span(
            vm.TRACK_LABELS[vm.TRACK_EFFECT], class_name=f"q-tl__name q-tl__name--{vm.TRACK_EFFECT}"
        )
    ]
    ref_names: list[rx.Component] = []
    if refs is not None:
        # m-25142725: the reference rows' names, under «Fotos y videos» (desktop)
        row_names = rx.fragment(
            rx.foreach(
                refs["names"],
                lambda names: rx.el.span(names["name"], class_name="q-tl__name"),
            ),
            rx.cond(
                refs["folded"] != "",
                rx.el.span(class_name="q-tl__name"),
            ),
        )
        sep_name = rx.el.span(class_name="q-tl__name q-tl__name--ref-sep")
        if "has_refs" in refs:
            # plegar: «Para la IA» level with the toggle; folded, nothing else
            head_name: rx.Component = rx.cond(
                refs["has_refs"],
                rx.el.span(vm.REF_FOLD_KEY, class_name="q-tl__name q-tl__name--ref-toggle"),
                sep_name,
            )
            # despliegue por parte: the lane of short rows, then the rows shown
            row_names = rx.fragment(
                rx.cond(refs["collapsed"], rx.el.span(class_name="q-tl__name")), row_names
            )
        else:
            head_name = sep_name
        ref_names.append(
            rx.cond(
                refs["shown"],
                rx.el.div(head_name, row_names, class_name="q-tl__names-refs"),
            )
        )
    names = rx.el.div(
        rx.el.span(class_name="q-tl__name q-tl__name--ruler"),
        rx.el.span(
            vm.TRACK_LABELS[vm.TRACK_MEDIA], class_name=f"q-tl__name q-tl__name--{vm.TRACK_MEDIA}"
        ),
        *ref_names,
        rx.el.span(
            vm.TRACK_LABELS[vm.TRACK_TEXT], class_name=f"q-tl__name q-tl__name--{vm.TRACK_TEXT}"
        ),
        *effect_names,
        class_name="q-tl__names",
        aria_hidden="true",
    )
    effect_rows = (
        rx.foreach(
            effect_lanes,  # type: ignore[arg-type]
            lambda rows, i: _effect_lane(rows, effect_lane_names[i], **block_props),  # type: ignore[index]
        )
        if lanes
        else _lane(vm.TRACK_EFFECT, effects, **block_props)
    )
    ruler = rx.el.div(
        rx.foreach(
            ticks,
            lambda tick: rx.el.span(
                tick["text"],
                class_name="q-tl__tick",
                style={"--b-start": tick["at"]},
                custom_attrs={"data-steps": tick["steps"]},
            ),
        ),
        class_name="q-tl__ruler",
        aria_hidden="true",
    )
    scrub = rx.el.input(
        type="range",
        min="0",
        max=total,
        step=str(vm.STEP_S),
        default_value="0",
        class_name="q-tl__scrub",
        aria_label=vm.PLAYHEAD_LABEL,
    )
    media_lane = _lane(vm.TRACK_MEDIA, media, frames=frames, **block_props)
    if joins is not None and on_join is not None:
        # m-25114465: the joins lie over the media track — its box is the track's own
        # height (`.q-tl__media`), so nothing below it moves
        media_lane = rx.el.div(
            media_lane, _joins(joins, on_join, selected), class_name="q-tl__media"
        )
    ref_group: list[rx.Component] = []
    if refs is not None:
        ref_group.append(
            rx.cond(
                refs["shown"],
                _ref_group(
                    refs["lanes"],
                    refs["names"],
                    refs["folded"],
                    refs["columns"],
                    refs["on_add"],
                    block_props,
                    refs,
                ),
            )
        )
    canvas = rx.el.div(
        ruler,
        scrub,
        media_lane,
        # m-25142725: right under «Fotos y videos», before «Textos» and «Efectos»
        *ref_group,
        _lane(vm.TRACK_TEXT, texts, **block_props),
        effect_rows,
        rx.el.div(class_name="q-tl__head q-tl__head--move", aria_hidden="true"),
        class_name="q-tl__canvas",
    )
    return rx.el.div(
        rx.el.div(
            rx.el.span(class_name="q-tl__clock", aria_hidden="true"),
            class_name="q-tl__top",
        ),
        rx.el.div(
            names,
            rx.el.div(canvas, class_name="q-tl__scroller"),
            rx.el.div(class_name="q-tl__head q-tl__head--fixed", aria_hidden="true"),
            class_name="q-tl__frame",
        ),
        rx.el.div(
            rx.el.p(status, role="status", class_name="q-tl__status"),
            *([status_action] if status_action is not None else []),
            class_name="q-tl__live",
        ),
        # the blocks' help, read through `aria-describedby` (never shown)
        rx.el.div(
            *(rx.el.span(text, id=help_id) for text, help_id in vm.HELP_IDS.items()),
            # m-25205615: the seconds bars of an AI part, only where AI parts are on
            *(
                [rx.cond(ai_on, rx.el.span(vm.AI_SECONDS_HELP, id=vm.AI_SECONDS_HELP_ID))]
                if isinstance(ai_on, rx.Var)
                else []
            ),
            class_name="q-edit-sr",
        ),
        *([_key_trigger(on_key)] if on_key is not None else []),
        *([_drag_trigger(on_drag)] if on_drag is not None else []),
        role="group",
        aria_label=vm.GROUP_LABEL,
        class_name="q-tl",
        style={"--tl-total": total, "--tl-px": f"{vm.PX_PER_SECOND}px"},
        custom_attrs={
            "data-q-timeline": "",
            "data-tl-lift-text": vm.LIFT_HINT,
            # m-25205615: the words of the seconds bars' bubble (the script fills numbers in)
            **(
                {"data-tl-secs-words": rx.cond(ai_on, vm.AI_SECONDS_WORDS, "")}
                if isinstance(ai_on, rx.Var)
                else {}
            ),
            **({} if on_drag is not None else {"data-tl-no-drag": ""}),
        },
    )


def _action_button(label: str, icon: str, on_action: Callable[[str], Any] | None) -> rx.Component:
    props: dict[str, Any] = {}
    if on_action is not None:
        props["on_click"] = on_action(label)
    return rx.button(
        rx.icon(icon, size=T.ICON_SM, aria_hidden="true"),
        label,
        variant="surface",
        type="button",
        class_name="q-tl-actions__btn",
        **props,
    )


def timeline_add(
    on_add: Callable[[str], Any],
    *,
    off: Mapping[str, Any] | None = None,
    note: rx.Var[str] | str = "",
    options: Sequence[tuple[str, str, str]] | None = None,
    shown: Mapping[str, Any] | None = None,
    soon: Mapping[str, Any] | None = None,
) -> rx.Component:
    """«Agregar» with nothing chosen: the kit's `orbit_menu` — «+» turns into «×» and
    opens «Foto o video · Texto · Efecto · Idea» to its right. ``on_add(key)`` OPENS the
    flow of that option (the drawer, the text field, the effects list), never adds by
    itself. ``off``: an option's key → a `Var[bool]` that turns it off; ``note``: why,
    said on its own line ABOVE the «+» while it is not "" — never beside it, where the
    options open over it (ED-12: «Tu video ya tiene 8 fotos o videos. Quita una para
    agregar otra.») —, with an id the «+» names in `aria-describedby` (`ADD_NOTE_ID`)."""
    shut = dict(off or {})
    drawn = dict(shown or {})  # ED-07: an option drawn only while its var is true
    words = dict(soon or {})  # m-25112921: «Avatar» + «Pronto» while its switches are off
    saying = rx.Var.create(note) != ""
    return rx.el.div(
        rx.cond(
            saying,
            rx.text(
                note, size="2", color=T.TEXT_MUTED, class_name="q-tl-add__note", id=ADD_NOTE_ID
            ),
        ),
        rx.el.div(
            orbit_menu(
                vm.ADD_LABEL,
                [
                    OrbitItem(
                        key,
                        icon,
                        text,
                        on_add(key),
                        disabled=shut.get(key, False),
                        shown=drawn.get(key, True),
                        note=words.get(key, ""),
                    )
                    for key, icon, text in (vm.ADD_OPTIONS if options is None else options)
                ],
                # Deivid, 2026-11-16: the options open to the right of the «+», not above it
                direction="right",
                # the «+» is described by its why while there is one (UX review S4)
                described_by=rx.cond(saying, ADD_NOTE_ID, ""),
            ),
            class_name="q-tl-add__row",
        ),
        class_name="q-tl-add",
    )


def timeline_actions(
    kind: rx.Var[str],
    *,
    on_add: Callable[[str], Any],
    on_action: Callable[[str], Any] | None = None,
    label: rx.Var[str] | str = "",
    actions: dict[str, tuple[tuple[str, str], ...]] | None = None,
    add_off: Mapping[str, Any] | None = None,
    add_note: rx.Var[str] | str = "",
    add_options: Sequence[tuple[str, str, str]] | None = None,
    add_shown: Mapping[str, Any] | None = None,
    add_soon: Mapping[str, Any] | None = None,
) -> rx.Component:
    """What the owner can do now (§2): with nothing chosen (``kind`` ""), «Agregar»
    (`timeline_add`); with a video, a photo, a text or an effect chosen, its up-to-4
    `surface` buttons floating in a glass island (`.q-island`). ``on_action(label)``.
    ``label``: the chosen block's short name — the bar is «Acciones de Video 1»
    (`aria-label`). ``actions``: a screen's own buttons by kind (default `vm.ACTIONS`;
    a kind with none shows no island). ``add_off`` / ``add_note``: «Agregar»'s options
    turned off and why (`timeline_add`); ``add_options`` its options (default
    `vm.ADD_OPTIONS`; ED-07 adds «Parte con IA» behind its switch)."""
    by_kind = vm.ACTIONS if actions is None else actions
    name: rx.Var[str] | str = (
        vm.actions_label(label)
        if isinstance(label, str)
        else rx.cond(label != "", vm.ACTIONS_PREFIX + label, "Acciones")
    )

    def bar(key: str) -> rx.Component:
        items = by_kind.get(key, ())
        if not items:
            return rx.fragment()
        return rx.el.div(
            *(_action_button(text, icon, on_action) for text, icon in items),
            class_name="q-island q-tl-island q-tl-actions",
            role="toolbar",
            aria_label=name,
        )

    # ED-07: a screen's own kinds too (a «parte con IA», `ai`), after today's four
    kinds = dict.fromkeys(("video", "photo", "text", "effect", *by_kind))
    return rx.match(
        kind,
        *((key, bar(key)) for key in kinds),
        timeline_add(
            on_add,
            off=add_off,
            note=add_note,
            options=add_options,
            shown=add_shown,
            soon=add_soon,
        ),
    )


def _segmented(
    options: Sequence[tuple[str, str, str]],
    *,
    value: Any,
    on_change: Callable[[Any], Any],
    label: str,
) -> rx.Component:
    """The kit's segmented menu (`.q-source-seg`): Radix radios, 44 px, arrows move."""
    return rx.box(
        rx.segmented_control.root(
            *(
                # plain text: `.q-source-seg__text` hides the label of an unchosen item
                # (the icon-and-name tools pattern); these options have no icon
                rx.segmented_control.item(
                    text,
                    value=key,
                    min_height="44px",
                    aria_label=name,
                    title=name,
                )
                for key, text, name in options
            ),
            value=value,
            on_change=on_change,
            size="2",
            aria_label=label,
            class_name="q-source-seg q-tl-seg q-seg-fill",
        ),
        width="100%",
        min_width="0",
    )


def _nudge_row(
    label: rx.Var[str], row: Row, edge: str, on_nudge: Callable[[str, str, float], Any]
) -> rx.Component:
    """«Desde 0:04 [− ½ s] [+ ½ s]»: the value beside its buttons (ED-10 UX note), so the
    owner sees what each tap did; the group is named by the plain label («Desde»)."""
    return rx.el.div(
        rx.text(
            row[f"{edge}_value"],
            size="2",
            weight="medium",
            class_name="q-tl-panel__label q-nums",
        ),
        rx.button(
            vm.MINUS_HALF,
            variant="soft",
            color_scheme="gray",
            type="button",
            class_name="q-tl-actions__btn",
            on_click=on_nudge(row["id"], edge, -vm.STEP_S),
        ),
        rx.button(
            vm.PLUS_HALF,
            variant="soft",
            color_scheme="gray",
            type="button",
            class_name="q-tl-actions__btn",
            on_click=on_nudge(row["id"], edge, vm.STEP_S),
        ),
        class_name="q-tl-panel__row",
        role="group",
        aria_label=label,
    )


def timeline_panel(
    row: Row,
    *,
    on_nudge: Callable[[str, str, float], Any],
    on_done: Any,
    on_speed: Callable[[str, str], Any] | None = None,
    on_place: Callable[[str, str], Any] | None = None,
    extra: rx.Component | None = None,
    nudges: rx.Var[bool] | bool = True,
    pin_done: bool = False,
) -> rx.Component:
    """The chosen block's panel (§1.2/§1.3): its title, «Desde/Hasta» (a video),
    «Duración» (a photo) or «Empieza/Termina» (a text or effect) with «− ½ s / + ½ s»,
    «Velocidad» Normal · ×5 · ×10 · ×20 for a video (``on_speed(id, value)``), the
    text's place «Arriba · En el medio · Abajo» (``on_place(id, value)``), and «Listo»,
    which lets the block go. ``on_nudge(id, edge, delta)``; ``nudges`` False hides the
    «− ½ s / + ½ s» rows (a block whose times the screen cannot change yet). ``extra``:
    the screen's own fields, before «Listo». Escape inside the panel lets the block go
    too (`assets/timeline.js`, `data-tl-panel`). ``pin_done``: «Listo» stays at hand on a
    phone while the panel scrolls, as in the text's panel."""
    extras: list[rx.Component] = []
    if on_speed is not None:
        extras.append(
            rx.cond(
                row["kind"] == "video",
                rx.el.div(
                    rx.text(vm.SPEED_LABEL, size="2", weight="medium"),
                    _segmented(
                        vm.SPEEDS,
                        value=row["speed"],
                        on_change=lambda value: on_speed(row["id"], value),
                        label=vm.SPEED_LABEL,
                    ),
                    class_name="q-tl-panel__field",
                ),
            )
        )
    if on_place is not None:
        extras.append(
            rx.cond(
                row["kind"] == "text",
                rx.el.div(
                    rx.text(vm.PLACE_LABEL, size="2", weight="medium"),
                    _segmented(
                        [(key, text, text) for key, text in vm.PLACES],
                        value=row["place"],
                        on_change=lambda value: on_place(row["id"], value),
                        label=vm.PLACE_LABEL,
                    ),
                    class_name="q-tl-panel__field",
                ),
            )
        )
    rows = rx.fragment(
        rx.cond(
            row["start_label"] != "",
            _nudge_row(row["start_label"], row, "start", on_nudge),
        ),
        _nudge_row(row["end_label"], row, "end", on_nudge),
    )
    return rx.el.div(
        rx.text(row["panel"], size="2", weight="bold"),
        rows if isinstance(nudges, bool) and nudges else rx.cond(nudges, rows),
        *extras,
        *([extra] if extra is not None else []),
        rx.el.div(
            rx.button(
                vm.DONE_LABEL, type="button", on_click=on_done, class_name="q-tl-actions__btn"
            ),
            class_name="q-tl-panel__done q-text-panel__done" if pin_done else "q-tl-panel__done",
        ),
        class_name="q-tl-panel",
        tab_index=-1,
        role="group",
        aria_label=row["panel"],
        custom_attrs={"data-tl-panel": row["id"]},
    )


def timeline_layout(
    timeline_view: rx.Component,
    actions: rx.Component,
    panel: rx.Component | None = None,
    *,
    bar_below: bool = False,
) -> rx.Component:
    """The timeline with its action bar and its panel, in their places: on a phone the
    bar sits ABOVE the tracks (in the flow: it never covers the tracks nor the
    playhead), on a desktop under them; the panel always last (`.q-tl-stack`).
    ``bar_below``: the bar under the tracks at every size."""
    return rx.el.div(
        rx.el.div(actions, class_name="q-tl-stack__actions"),
        rx.el.div(timeline_view, class_name="q-tl-stack__track"),
        *([rx.el.div(panel, class_name="q-tl-stack__panel")] if panel is not None else []),
        class_name="q-tl-stack q-tl-stack--bar-below" if bar_below else "q-tl-stack",
    )
