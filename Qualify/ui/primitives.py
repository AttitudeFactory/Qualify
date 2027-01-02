"""Reusable UI primitives on top of Radix Themes.

Every helper here encodes one design-system rule so screens do not have to remember
it. The rules, in short (full text in docs/design-system.md §5):

* **A status is colour + icon/dot + word.** ``signal_pill``/``tone_badge`` always render
  the word; colour alone is never the only carrier.
* **The badge variant encodes the category.** ``soft`` = state (tone), ``outline`` =
  identity (platform, entity), ``surface`` = tag/category. Solid is reserved for the
  one primary action of a screen (buttons), never for a badge.
* **Surfaces are flat.** A card is a border on gray-2, no shadow.
* **Empty and error states direct.** They say what happened and what to do next.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import reflex as rx
from reflex_components_core.react_router.dom import ReactRouterLink
from reflex_components_radix.themes.components.checkbox import Checkbox

from . import tokens as T
from .state import NavState

_ASSETS = Path(__file__).resolve().parents[2] / "assets"


#: How wide a page or step body is (§12.8): "full", "read", or a Var holding one.
BodyWidth = str | rx.Var[str]
_READ_BODY_CLASS = "q-body-read"


def body_class(base: str, width: BodyWidth) -> str | rx.Var[str]:
    """``base`` plus the reading column's class when ``width`` is "read"."""
    read = f"{base} {_READ_BODY_CLASS}"
    if isinstance(width, rx.Var):
        return rx.cond(width == "read", read, base)
    if width not in ("full", "read"):
        raise ValueError(f"unknown body width: {width!r}")
    return read if width == "read" else base


def button_link(*children: rx.Component | str, href: Any, **button_props: Any) -> rx.Component:
    """A link that looks like a button, as ONE element: a button inside a link is two tab
    stops and invalid HTML. Uses react-router's own link (client-side navigation) rather
    than `rx.link`, so no Radix link colour, underline or hover leaks into the button."""
    return rx.button(ReactRouterLink.create(*children, to=href), as_child=True, **button_props)


def back_link(
    label: str | rx.Var,
    *,
    href: str | rx.Var | None = None,
    on_click: Any | None = None,
    **props: Any,
) -> rx.Component:
    """«‹ <place>»: the way back of every screen (docs/design-system.md §12.2). ``label``
    is the name of the place it leads to, never «Volver …»: the accessible name says that
    («Volver a <place>»; override it with ``aria_label``). Exactly one of ``href`` (a
    link) or ``on_click`` (a button, when leaving needs a handler). One element, ``T.TAP``
    tall; a long place ends in «…» (`.q-back`, assets/qualify.css)."""
    if (href is None) == (on_click is None):
        raise ValueError("back_link needs exactly one of href or on_click")
    content = (
        rx.icon("chevron-left", size=T.ICON_MD, aria_hidden="true"),
        rx.el.span(label),
    )
    props.setdefault("aria_label", f"Volver a {label}")
    class_name = f"q-back {props.pop('class_name', '')}".strip()
    style: dict = {"variant": "ghost", "size": "3", "min_height": T.TAP, **props}
    if href is not None:
        return button_link(*content, href=href, class_name=class_name, **style)
    return rx.button(*content, type="button", on_click=on_click, class_name=class_name, **style)


# ---------------------------------------------------------------------------------------
# Surfaces
# ---------------------------------------------------------------------------------------


def card(
    *children: rx.Component,
    padding: str = "1.25rem",
    interactive: bool = False,
    **props,
) -> rx.Component:
    """The surface everything sits on — the kit's *card* material (`.q-card`,
    assets/qualify.css, "Liquid Glass: Radix skin"): a translucent relief inside the
    opaque page panel, the card radius and the resting elevation of the system, no
    backdrop blur (plan D5). ``interactive=True`` adds the hover lift — only for a card
    that actually does something when clicked, so elevation keeps meaning 'this
    responds to you' rather than being decoration. Inline ``props`` still win over the
    class (`skeleton_card` passes ``background="transparent"``)."""
    style: dict = {
        "padding": padding,
        "width": "100%",
        "class_name": "q-card q-lift" if interactive else "q-card",
    }
    if interactive:
        style["cursor"] = "pointer"
    style.update(props)
    return rx.box(*children, **style)


# `empty_state`'s `card` flag shadows the helper's name inside it.
_card = card


def stat_card(
    label: str | rx.Var,
    value: rx.Var | rx.Component | str,
    tone: str = "accent",
    hint: str | rx.Var | None = None,
    *,
    href: str | rx.Var | None = None,
    badge: rx.Component | None = None,
    on_click: Any | None = None,
    pressed: rx.Var[bool] | None = None,
    action: str | rx.Var | None = None,
    nested: bool = False,
) -> rx.Component:
    """One figure with its label (§12.6). Tone colours the figure only; the label stays
    muted. It always fills its cell, so a row of them has one height.

    ``href`` makes the whole card one link (with a chevron). ``on_click`` + ``pressed``
    make it one native toggle button, with ``action`` the line under the figure saying
    what a tap does. ``badge`` sits at the right of the label. ``nested`` is the figure
    inside a card: a `.q-metric-tile`, never a card in a card.

    A numeric Var is cast to text for the figure; a Var that already holds text is
    passed as is — `to_string()` on a string Var compiles to `JSON.stringify`, which
    renders the figure in quotes (found by lote A on Clarity's stats)."""
    if (on_click is None) != (pressed is None):
        raise ValueError("stat_card needs on_click and pressed together")
    if action is not None and on_click is None:
        raise ValueError("stat_card's action line belongs to the on_click card")
    if href is not None and on_click is not None:
        raise ValueError("stat_card takes href or on_click, not both")
    if nested and (href is not None or on_click is not None):
        raise ValueError("a nested stat_card opens nothing")
    is_text_var = isinstance(value, rx.Var) and getattr(value, "_var_type", None) is str
    value_var = value.to_string() if isinstance(value, rx.Var) and not is_text_var else value
    title: rx.Component = rx.text(label, size="2", color=T.TEXT_MUTED)
    if href is not None or badge is not None:
        chevron = rx.icon("chevron-right", size=T.ICON_MD, color=T.TEXT_MUTED, aria_hidden="true")
        title = rx.hstack(
            rx.text(label, size="2", color=T.TEXT_MUTED, flex="1", min_width="0"),
            *([badge] if badge is not None else []),
            *([chevron] if href is not None else []),
            align="center",
            spacing="2",
            width="100%",
        )
    children = [
        title,
        # A text, not a heading: a figure is not a section of the document outline.
        rx.text(
            value_var,
            size="7",
            weight="bold",
            color=T.figure_color(tone),
            class_name="q-nums",
            line_height="1.2",
        ),
        *([rx.text(hint, size="1", color=T.TEXT_MUTED)] if hint is not None else []),
    ]
    if nested:
        return rx.box(
            *children, class_name="q-metric-tile", width="100%", height="100%", min_width="0"
        )
    surface: dict = {"padding": "1rem 1.25rem", "height": "100%"}
    if href is not None:
        return rx.link(
            card(*children, interactive=True, min_height=T.TAP, **surface),
            href=href,
            underline="none",
            width="100%",
            height="100%",
            display="block",
            color="inherit",
            class_name="q-link-inherit",
        )
    if on_click is None:
        return card(*children, **surface)
    if action is not None:
        children.append(
            rx.text(
                action,
                size="1",
                weight="medium",
                color=rx.cond(pressed, T.tone_color(tone, 11), T.TEXT_MUTED),
            )
        )
    return rx.el.button(
        card(
            *children,
            interactive=True,
            min_height=T.TAP,
            text_align="left",
            border=rx.cond(pressed, f"1px solid {T.tone_color(tone, 8)}", None),
            **surface,
        ),
        type="button",
        on_click=on_click,
        # No aria-label: the visible text names the button, figure included, and
        # `aria-pressed` says whether it is on.
        aria_pressed=pressed,
        # Only the reset a native button needs; the look is the card's.
        background="transparent",
        border="none",
        padding="0",
        margin="0",
        font="inherit",
        color="inherit",
        cursor="pointer",
        display="block",
        width="100%",
        height="100%",
        border_radius="var(--radius-4)",
    )


def change_button(
    name: str | rx.Var,
    *,
    on_click: Any | None = None,
    href: str | rx.Var | None = None,
    missing: bool | rx.Var[bool] = False,
    **props: Any,
) -> rx.Component:
    """«Cambiar» — or «Agregar» while the datum is ``missing`` — of a `summary_row`
    (§12.7). Its accessible name carries ``name`` («Cambiar el horario»; override it with
    ``aria_label``). Exactly one of ``href`` (a link) or ``on_click`` (a button)."""
    if (href is None) == (on_click is None):
        raise ValueError("change_button needs exactly one of href or on_click")
    if isinstance(missing, rx.Var):
        label = rx.cond(missing, "Agregar", "Cambiar")
    else:
        label = "Agregar" if missing else "Cambiar"
    content = (rx.icon("pencil", size=T.ICON_SM, aria_hidden="true"), label)
    props.setdefault("aria_label", label + " " + name)
    style: dict = {
        "variant": "ghost",
        "color_scheme": "gray",
        "size": "2",
        "min_height": T.TAP,
        # a ghost button adds its padding on top: 52 px would reach the next row's button
        "box_sizing": "border-box",
        "flex_shrink": "0",
        **props,
    }
    if href is not None:
        return button_link(*content, href=href, **style)
    return rx.button(*content, type="button", on_click=on_click, **style)


def summary_row(
    label: str | rx.Var | rx.Component,
    value: str | rx.Var | rx.Component,
    action: rx.Component | None = None,
    *,
    icon: str | None = None,
    divider: bool = True,
) -> rx.Component:
    """One datum to check and change (§12.7): label · value · action on one line, and on
    a phone label and action on top with the value the full width under them
    (`.q-summary-*`, assets/qualify.css). ``icon`` gives the title form of a section:
    brand glyph, bold label and the value under it. ``divider`` draws a line under every
    row but the last of its parent."""
    if not isinstance(label, rx.Component):
        label = (
            rx.text(label, size="3", weight="bold")
            if icon
            else rx.text(label, size="2", color=T.TEXT_MUTED)
        )
    if not isinstance(value, rx.Component):
        value = rx.text(value, size="2")
    classes = ["q-summary-row"]
    if icon:
        classes.append("q-summary-row--title")
    if divider:
        classes.append("is-divided")
    glyph = (
        [
            rx.center(
                rx.icon(icon, size=T.ICON_MD, aria_hidden="true"),
                class_name="q-brand-glyph q-summary-icon",
                width="2.25rem",
                height="2.25rem",
            )
        ]
        if icon
        else []
    )
    return rx.box(
        *glyph,
        rx.box(label, class_name="q-summary-label"),
        rx.box(value, class_name="q-summary-value"),
        *([rx.box(action, class_name="q-summary-action")] if action is not None else []),
        class_name=" ".join(classes),
    )


def kv(label: str, value: rx.Var | str, mono: bool = False, stack: bool = False) -> rx.Component:
    """A label/value pair for detail panels. ``mono`` for identifiers, handles, keys.
    ``stack`` puts the label above the value below the ``sm`` breakpoint (a long value)."""
    if stack:
        return rx.flex(
            _kv_label(label),
            _kv_value(value, mono),
            direction={"initial": "column", "sm": "row"},
            align={"initial": "start", "sm": "baseline"},
            spacing={"initial": "1", "sm": "3"},
            width="100%",
        )
    return rx.hstack(
        _kv_label(label),
        _kv_value(value, mono),
        align="baseline",
        spacing="3",
        width="100%",
    )


def _kv_label(label: str) -> rx.Component:
    return rx.text(label, size="2", color=T.TEXT_MUTED, min_width="9rem", flex_shrink="0")


def _kv_value(value: rx.Var | str, mono: bool) -> rx.Component:
    return rx.text(
        value,
        size="2",
        class_name="q-mono" if mono else "",
        min_width="0",
        overflow_wrap="anywhere",
    )


def mono(text: rx.Var | str, size: str = "2", **props) -> rx.Component:
    """Inline identifier text (``@handle``, ids, keys) in the mono face. ``props`` are
    layout only (e.g. ``overflow_wrap="anywhere"`` for a handle inside a narrow card)."""
    return rx.text(text, size=size, class_name="q-mono", **props)


# ---------------------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------------------


def status_dot(tone: str = "neutral", size: str = "8px") -> rx.Component:
    """The signal: a solid dot in the tone's step 9. Never used without a word next to
    it — pair through ``signal_pill``."""
    return rx.box(
        width=size,
        height=size,
        min_width=size,
        border_radius="9999px",
        background=T.tone_color(tone, 9),
        aria_hidden="true",
    )


def signal_pill(
    label: str | rx.Var, tone: str | rx.Var[str] = "neutral", size: str = "1"
) -> rx.Component:
    """The product's status unit: dot + word in a soft badge. Used for connection
    health, publish attempts, sentiment, sync state — anything with a lifecycle.

    ``tone`` may be a Var (a VM decides it per row): the pill is then matched over the
    known tones at build time, anything else neutral (m-25249765 — it replaced six
    private `tone_pill`/`_pill` copies)."""
    if isinstance(tone, rx.Var):
        return rx.match(
            tone,
            *[(t, signal_pill(label, t, size)) for t in T.TONE_SCALE if t != "neutral"],
            signal_pill(label, "neutral", size),
        )
    return rx.badge(
        status_dot(tone),
        label,
        variant="soft",
        size=size,
        radius="full",
        **T.tone_scheme(tone),
    )


def tone_badge(
    label: str | rx.Var, tone: str = "neutral", icon: str | None = None, size: str = "1"
) -> rx.Component:
    """A soft badge in a tone, optionally with a lucide icon. For states where a dot is
    too quiet (a card-level verdict, a table cell that must be scanned)."""
    children: list = []
    if icon:
        children.append(rx.icon(icon, size=T.ICON_SM))
    children.append(label)
    return rx.badge(*children, variant="soft", size=size, **T.tone_scheme(tone))


def soon_badge() -> rx.Component:
    """The one «Pronto»: what is announced and does not work yet (N10)."""
    return tone_badge("Pronto", "neutral")


def platform_badge(platform: rx.Var[str] | str) -> rx.Component:
    """Identity badge for a social platform — always ``outline`` so it can never be
    mistaken for a state. Static strings resolve at build time; Vars via ``rx.match``."""
    if isinstance(platform, str):
        return rx.badge(
            T.PLATFORM_LABEL.get(platform, platform),
            variant="outline",
            color_scheme=T.platform_scale(platform),
            size="1",
        )
    return rx.match(
        platform,
        *[
            (
                key,
                rx.badge(
                    T.PLATFORM_LABEL[key],
                    variant="outline",
                    color_scheme=T.PLATFORM_SCALE[key],
                    size="1",
                ),
            )
            for key in T.PLATFORM_SCALE
        ],
        rx.badge(platform, variant="outline", color_scheme="gray", size="1"),
    )


def tag(label: str | rx.Var, size: str = "1") -> rx.Component:
    """A category / free label (interest, source, topic). ``surface`` gray, so it reads
    as metadata rather than as a state or an identity."""
    return rx.badge(label, variant="surface", color_scheme="gray", size=size)


def ai_mode_tag(label: str | rx.Var, icon: str, size: str = "1") -> rx.Component:
    """The full mode badge of an AI part (m-25026602, docs/design-system.md §5.10.1):
    ✦ + the mode's icon + its full name («Nueva, inspirada en el original»). A category,
    so ``surface`` like `tag`, in the role «hecho con IA» (`T.AI_SCALE`) rather than gray.
    It goes in the part's panel; on the timeline the short word rides on the block
    (`.q-tl__mode`)."""
    return rx.badge(
        rx.icon(T.AI_ICON, size=T.ICON_SM, aria_hidden="true"),
        rx.icon(icon, size=T.ICON_SM, aria_hidden="true"),
        label,
        variant="surface",
        color_scheme=T.AI_SCALE,
        radius="full",
        size=size,
    )


def removable_pill(
    label: str | rx.Var | rx.Component,
    on_remove: Any,
    *,
    icon: str | None = None,
    leading: rx.Component | None = None,
    suggested: bool = False,
    remove_label: str = "Quitar",
    size: str = "2",
    remove_target: str | None = None,
) -> rx.Component:
    """A value the operator curates — a hashtag, a banned word, an uploaded file — with
    its ✕. ``surface`` gray like a `tag` (it is a value, not a state); ``suggested=True``
    turns it ``soft`` accent for a value the product proposed and the operator has not
    typed. Never a tone: a pill that could be removed is not a verdict. ``icon`` is a
    fixed lucide icon; ``leading`` is any component (e.g. a conditional warning).
    ``remove_target`` (e.g. ``T.TAP``) makes the ✕ a thumb-sized square on a phone."""
    children: list = []
    if icon:
        children.append(rx.icon(icon, size=T.ICON_SM))
    if leading is not None:
        children.append(leading)
    children.append(
        rx.text(label, overflow="hidden", text_overflow="ellipsis", white_space="nowrap")
    )
    children.append(
        rx.el.button(
            rx.icon("x", size=T.ICON_SM),
            on_click=on_remove,
            type="button",
            aria_label=remove_label,
            display="flex",
            align_items="center",
            background="transparent",
            border="none",
            padding="0",
            color="inherit",
            cursor="pointer",
            flex_shrink="0",
            **(
                {
                    "min_width": remove_target,
                    "min_height": remove_target,
                    "justify_content": "center",
                }
                if remove_target
                else {}
            ),
        )
    )
    look = {"variant": "soft"} if suggested else {"variant": "surface", "color_scheme": "gray"}
    return rx.badge(
        *children,
        size=size,
        radius="full",
        align_items="center",
        max_width="100%",
        **look,
    )


def pill_editor(
    items: rx.Var[list[str]],
    *,
    draft: rx.Var[str],
    on_draft_change: Any,
    on_add: Any,
    on_remove: Callable[[rx.Var[int]], Any],
    placeholder: str,
    add_label: str = "Agregar",
    empty_hint: str = "",
    show_items: bool = True,
    remove_label: str = "Quitar",
    size: str = "2",
) -> rx.Component:
    """A list the operator builds one value at a time: the values as `removable_pill`s,
    and an input that adds one on Enter, on "+" or on leaving it (so a typed value is
    never lost by clicking elsewhere). ``on_remove`` gets the pill's index.
    ``show_items=False`` leaves only the input, for a flow that lists and edits the
    values on a later screen (the Brand Kit's ¿Todo correcto?). Each ✕ is named
    ``remove_label`` + the value («Quitar cocina»), so a screen reader tells them apart.
    ``size="3"`` is the phone form's: the box, the "+" and every ✕ at 44 px."""
    tap = {"min_height": T.TAP} if size == "3" else {}
    pills = rx.flex(
        rx.foreach(
            items,
            lambda item, index: removable_pill(
                item,
                on_remove(index),
                remove_label=remove_label + " " + item,
                remove_target=T.TAP if size == "3" else None,
            ),
        ),
        wrap="wrap",
        spacing="2",
        width="100%",
    )
    listed = rx.cond(
        items.length() > 0,
        pills,
        rx.text(empty_hint, size="1", color=T.TEXT_MUTED) if empty_hint else rx.fragment(),
    )
    return rx.vstack(
        listed if show_items else rx.fragment(),
        rx.form(
            rx.hstack(
                rx.input(
                    value=draft,
                    on_change=on_draft_change,
                    on_blur=on_add,
                    placeholder=placeholder,
                    width="100%",
                    size=size,
                    **tap,
                ),
                rx.icon_button(
                    rx.icon("plus", size=T.ICON_SM),
                    type="submit",
                    variant="soft",
                    color_scheme="gray",
                    size=size,
                    aria_label=add_label,
                    **({"min_width": T.TAP} | tap if tap else {}),
                ),
                spacing="2",
                width="100%",
            ),
            on_submit=on_add,
            reset_on_submit=False,
            width="100%",
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


#: m-24854496 (SENT-HAIKU-001): the model misses 1 of 3 complaints and invents some, so a
#: negative label or count never shows without this, and no text may say there are none.
UNRELIABLE = "no fiable"
NEGATIVE_LABEL = f"Negativa · {UNRELIABLE}"
#: A positive or neutral label the model gave with little confidence.
UNCERTAIN = "sin certeza"
TONE_NOTICE = (
    "La IA pone el tono y falla con las quejas: se le escapan algunas y marca otras que no lo "
    "son. Aunque diga 0, puede haber quejas: lee los textos. Los totales incluyen las que dicen "
    f"«{UNCERTAIN}»."
)
#: Under every total of negatives.
NEGATIVE_TOTAL_HINT = "No fiable: puede haber más"


def tone_notice() -> rx.Component:
    """The line that goes with every count or list of negatives."""
    return rx.text(TONE_NOTICE, size="2", color=T.TEXT_MUTED)


def sentiment_badge(sentiment: rx.Var[str], uncertain: rx.Var[bool] | bool = False) -> rx.Component:
    """Sentiment is a state: positive=ok, negative=error, anything else neutral.

    Matches two vocabularies that coexist in the product: the Mentions dashboard's own
    ``"positive"``/``"negative"`` values, and the QUA-21/QUA-92 pipeline's ``POS``/
    ``NEG``/``NEU`` — the literal values ``comment_sentiment_results.label``'s CHECK
    constraint allows. ``""`` matches explicitly to «Sin analizar»: the QUA-92 state for
    a comment with no ``comment_sentiment_results`` row yet under the current model
    version, which must never render as NEU (docs/design-system.md §6.1/§7.2 — a comment
    pending analysis and one classified neutral are different facts).

    A negative always says «no fiable»; ``uncertain`` (a VM decides it) adds «sin certeza»
    to a positive or a neutral and takes the green away (m-24854496)."""
    return rx.match(
        sentiment,
        ("positive", signal_pill("Positiva", "ok")),
        ("negative", signal_pill(NEGATIVE_LABEL, "error")),
        ("POS", _unsure_pill("Positiva", "ok", uncertain)),
        ("NEG", signal_pill(NEGATIVE_LABEL, "error")),
        ("NEU", _unsure_pill("Neutra", "neutral", uncertain)),
        ("", signal_pill("Sin analizar", "neutral")),
        signal_pill("Neutra", "neutral"),
    )


def _unsure_pill(label: str, tone: str, uncertain: rx.Var[bool] | bool) -> rx.Component:
    return rx.cond(
        uncertain,
        signal_pill(f"{label} · {UNCERTAIN}", "neutral"),
        signal_pill(label, tone),
    )


# ---------------------------------------------------------------------------------------
# Feedback
# ---------------------------------------------------------------------------------------


def callout(
    message: str | rx.Var,
    tone: str | rx.Var[str] = "info",
    icon: str | None = None,
    *,
    live: bool = True,
    hide_empty: bool = False,
    **props,
) -> rx.Component:
    """Inline, persistent feedback tied to a place on the page (a load error above a
    list, a warning about a limit). Not for transient confirmations — use ``rx.toast``.
    ``live=False`` drops its own `role` (alert/status) for a callout that sits inside a
    live region already: a region nested in another is read twice, or not at all.

    A Var ``tone`` (the state ships it as data) draws ok, warn, error or info, and neutral
    for anything else. ``hide_empty`` draws nothing while a Var ``message`` is ""."""
    if hide_empty and isinstance(message, rx.Var):
        shown = callout(message, tone, icon, live=live, **props)
        return rx.cond(message != "", shown, rx.fragment())
    if isinstance(tone, rx.Var):
        # Icon, colour and role are chosen at build time: one callout per tone.
        return rx.match(
            tone,
            *[
                (t, callout(message, t, icon, live=live, **props))
                for t in ("ok", "warn", "error", "info")
            ],
            callout(message, "neutral", icon, live=live, **props),
        )
    default_icon = {
        "error": "triangle-alert",
        "warn": "triangle-alert",
        "ok": "check",
        "info": "info",
        "neutral": "info",
        "accent": "info",
    }[tone if tone in T.TONE_SCALE else "info"]
    if live:
        props = {"role": "alert" if tone == "error" else "status", **props}
    # The parts of `rx.callout`, for a text that is a <div>: `message` may be a stack with
    # buttons, and the <p> it draws by default admits no block (m-25434928).
    return rx.callout.root(
        rx.callout.icon(rx.icon(icon or default_icon)),
        rx.callout.text(message, custom_attrs={"as": "div"}),
        variant="surface",
        width="100%",
        **T.tone_scheme(tone),
        **props,
    )


def retry_callout(
    message: str | rx.Var,
    on_retry: Any,
    *,
    session_lost: rx.Var | None = None,
    loading: bool | rx.Var[bool] = False,
) -> rx.Component:
    """A failed load with its way out: the error and «Reintentar» (or «Iniciar sesión» when
    the session is gone), so a screen never ends in an error without a button. ``loading``
    keeps «Reintentar» busy while the read runs again."""
    retry = rx.button(
        rx.icon("refresh-cw", size=T.ICON_MD),
        "Reintentar",
        on_click=on_retry,
        loading=loading,
        variant="soft",
        size="3",
        min_height=T.TAP,
        type="button",
    )
    if session_lost is not None:
        retry = rx.cond(
            session_lost,
            button_link(
                rx.icon("log-in", size=T.ICON_MD),
                "Iniciar sesión",
                href="/login",
                variant="soft",  # content and its filled button may stay on screen
                size="3",
                min_height=T.TAP,
            ),
            retry,
        )
    return rx.vstack(
        callout(message, "error"), retry, spacing="3", align_items="start", width="100%"
    )


def refresh_button(
    on_click: Any,
    *,
    label: str = "Actualizar",
    loading: bool | rx.Var[bool] = False,
    aria_label: str | None = None,
) -> rx.Component:
    """Reads again what is already on screen (§12.5.2). Quiet on purpose (`ghost`, neutral):
    it never competes with the main action. Its word is always visible."""
    return rx.button(
        rx.icon("refresh-cw", size=T.ICON_SM),
        label,
        on_click=on_click,
        loading=loading,
        variant="ghost",
        size="2",
        min_height=T.TAP,
        type="button",
        **({"aria_label": aria_label} if aria_label else {}),
        **T.tone_scheme("neutral"),
    )


def empty_state(
    icon: str,
    title: str | rx.Var[str],
    description: str | rx.Var[str] | rx.Component | None,
    action: rx.Component | None = None,
    *,
    compact: bool = False,
    card: bool = False,
) -> rx.Component:
    """Centred invitation to act: what is missing, why, and (optionally) the one button
    that fixes it. Copy rule: title = the fact ("Aún no…"), body = the next step.
    ``compact`` (§11.7) is the suggestions panel's: smaller icon and title (an h3 under
    the panel's h2), little padding, and never a `solid` action (§11.6). ``card`` puts it
    in the system card, for one that is loose on the page body; leave it off inside a card,
    drawer, dialog or panel. ``description=None`` leaves the line out."""
    if compact and card:
        raise ValueError("empty_state: compact lives in a panel, it takes no card")
    notice = rx.center(
        rx.vstack(
            rx.icon(icon, size=T.ICON_MD if compact else T.ICON_LG, color=T.TEXT_FAINT),
            rx.heading(
                title,
                size="3" if compact else "5",
                as_="h3" if compact else "h2",
                text_align="center",
            ),
            *(
                []
                if description is None
                else [
                    rx.text(
                        description,
                        size="2",
                        color=T.TEXT_MUTED,
                        text_align="center",
                        max_width="440px",
                    )
                ]
            ),
            *([action] if action is not None else []),
            spacing="2" if compact else "3",
            align="center",
        ),
        padding="1.5rem 1rem" if compact else T.PAD_EMPTY,
        width="100%",
        class_name="q-empty",  # the icon pops in (assets/qualify.css)
    )
    return _card(notice) if card else notice


# ---------------------------------------------------------------------------------------
# Waiting. Two primitives, one rule (founder, 2026-10-08, docs/design-system.md §5.4):
#
#   * **skeleton = content loading.** Something is being READ and will appear in this
#     place: a list, a detail, a catalogue, a calendar. The placeholder has the shape of
#     what is coming. ALWAYS a skeleton — never a spinner — and always through
#     `skeleton_card`/`skeleton_rows`, never `rx.skeleton` from a page.
#   * **spinner = work in progress.** Something is being DONE: scraping, generating,
#     syncing, publishing, uploading, cloning a voice. A spinner next to the sentence
#     that says what is happening. ALWAYS `loading_spinner`, never `rx.spinner`.
#
# `Qualify/test_design_system_guard.py` fails the build on either `rx.spinner(` or
# `rx.skeleton(` outside this package.
# ---------------------------------------------------------------------------------------


def skeleton_card(lines: int = 3) -> rx.Component:
    """Content-loading placeholder shaped like ``card``: a title line and as many body
    lines as the content will have. The shimmer is the kit's (`.rt-Skeleton` skin in
    `assets/qualify.css`)."""
    widths = ["40%", "60%", "100%", "80%", "50%"]
    return card(
        rx.vstack(
            *[
                rx.skeleton(rx.box(height="1rem" if i else "1.5rem", width=widths[i % 5]))
                for i in range(lines)
            ],
            spacing="3",
            width="100%",
        ),
        background="transparent",
        aria_busy="true",
    )


def skeleton_rows(
    rows: int = 3, height: str = "2.5rem", width: str = "100%", radius: str | None = None
) -> rx.Component:
    """Content-loading placeholder for a table, a list, a grid of tiles, a media
    block: ``rows`` blocks of ``height`` × ``width``. ``radius`` defaults to the control
    radius; pass ``T.RADIUS_CARD`` for a card-sized block, ``"9999px"`` for an avatar.
    One row with a height is how a page draws a single big block (a preview, a calendar)."""
    return rx.vstack(
        *[
            rx.skeleton(
                rx.box(height=height, width=width, border_radius=radius or T.RADIUS_CONTROL)
            )
            for _ in range(rows)
        ],
        spacing="2",
        width=width,
        aria_busy="true",
    )


#: `loading_spinner`'s one real variant — size. There is no light/dark variant to
#: pick: the mark (`.q-spinner` in `assets/qualify.css`) is in Radix accent variables.
_SPINNER_SIZES: dict[str, str] = {
    "sm": "1.25rem",  # inline, next to the sentence that says what is happening
    "md": "2.25rem",  # a standalone wait (default)
    "lg": "3.5rem",  # a full-panel wait — e.g. the Brand Kit wizard's own
}

# The Lucide `radar` icon (ISC), rotated 90° so its needle is the tail of a Q, and split
# in two layers: the Q (inner ring, centre dot, needle) and the waves (outer ring, the
# stray dot). Same 24-unit paths as the icon — nothing redrawn. Used by `qualify_mark`
# (layout) and by `loading_spinner`.
MARK_Q: tuple[str, ...] = (
    "M16.24 7.76A6 6 0 1 0 8.23 16.67",
    "M17.99 11.66A6 6 0 0 1 15.77 16.67",
    "M12 18h.01",
    "m13.41 10.59 5.66-5.66",
)
MARK_WAVES: tuple[str, ...] = (
    "M19.07 4.93A10 10 0 0 0 6.99 3.34",
    "M2.29 9.62A10 10 0 1 0 21.31 8.35",
    "M4 6h.01",
)


class DragCard(rx.el.Div):
    """A card `assets/rank-drag.js` can move: the script dispatches a synthetic
    `dragstart` on the lifted card and a `drop` on the one it is released over, so the
    two triggers are declared here. Give it `class_name="q-rank-card"`, a
    `data-rank-key` and a `data-rank-group` (only cards of one group trade places)."""

    on_drag_start: rx.EventHandler[rx.event.no_args_event_spec]
    on_drop: rx.EventHandler[rx.event.no_args_event_spec]


class SortHandle(rx.el.Button):
    """The trigger class behind `sort_handle`: a `<button>` that also takes the
    keyboard (`on_key_down`, which Reflex's buttons do not declare)."""

    on_key_down: rx.EventHandler[rx.event.key_event]


def sort_handle(
    label: str | rx.Var[str],
    on_key: object,
    *,
    key: str | rx.Var[str],
    lifted: bool | rx.Var[bool] = False,
) -> rx.Component:
    """The 44 × 44 `grip-vertical` handle of a sortable row (a `DragCard` with
    `class_name="q-rank-card"`; founder 2026-11-06, m-24955643 / m-24955644).

    - **Finger and mouse:** a press on it lifts the row at once (`data-rank-handle`,
      `assets/rank-drag.js`); a long press anywhere else on the row still works.
    - **Keyboard and screen reader:** a real `<button>` named `label` («Mover
      «Shawarmas», posición 3 de 5»). `on_key(key)` receives every key: the screen's
      state lifts and drops on Espacio, moves on ↑/↓ while lifted and puts it back on
      Escape (the script keeps the page from scrolling under those keys). `lifted`
      shows as `aria-pressed`.
    - `key` (`data-sort-key`) is how the focus finds the handle again once the row
      re-renders in its new place.

    Never the only way: the row keeps a «⋯» menu with the moves in words (§8, N12)."""
    return SortHandle.create(
        rx.icon("grip-vertical", size=T.ICON_MD),
        class_name="q-sort-handle",
        type="button",
        aria_label=label,
        on_key_down=on_key,
        custom_attrs={
            "data-rank-handle": "true",
            "data-sort-key": key,
            "aria-pressed": rx.cond(lifted, "true", "false"),
        },
    )


#: `orbit_menu`'s limits (spec `docs/ux-whatsapp-menu-orbit.md` §7).
ORBIT_MIN_ITEMS = 2
#: 7 since «Avatar» joined «Agregar» (m-25112921): Foto o video, Texto, Efecto, Pedir una
#: idea, Avatar, Parte con IA and Mostrar a la IA.
ORBIT_MAX_ITEMS = 7
ORBIT_MAX_TEXT = 16
#: Where the focus goes back when a flow an option opened is closed (`focus_orbit`).
ORBIT_FOCUS_SCRIPT = (
    "window.setTimeout(function () {"
    " var b = document.querySelector('[data-orbit-trigger]'); if (b) b.focus(); }, 60)"
)


@dataclass(frozen=True)
class OrbitItem:
    """One option of `orbit_menu`: `key` (tests and `data-orbit-key`), a Lucide `icon`,
    its `text` (16 characters at most, never icon alone) and the event that OPENS a flow
    (never one that sends or publishes). ``disabled`` (a bool or a `Var[bool]`): the
    option shows but cannot be chosen — the screen says why beside the «+» (ED-12:
    «Foto o video» with 8 photos or videos). ``shown`` (a `Var[bool]`, ED-07): the
    option is drawn only while it is true — outside its conditions it is not drawn
    rather than disabled (§5.9); True = always."""

    key: str
    icon: str
    text: str
    on_select: Any
    disabled: Any = False
    shown: Any = True
    #: m-25112921: a word after the text («Pronto»), a `str` or a `Var[str]` that may
    #: be "" — drawn muted and part of the option's accessible name («Avatar · Pronto»).
    #: "" (the default) draws nothing: the pill is exactly as before.
    note: Any = ""


def orbit_menu(
    label: str,
    items: Sequence[OrbitItem],
    *,
    disabled: bool | rx.Var[bool] = False,
    icon: str = "plus",
    direction: Literal["up", "right"] = "up",
    described_by: str | rx.Var[str] = "",
) -> rx.Component:
    """The «+» that opens a column of options above it (the kit's Orbit gesture redrawn
    on our tokens; founder 2026-11-06, m-24955785). Radix DropdownMenu — the «⋯» menus'
    behaviour: Enter/Espacio/↓ open on the first option, ↑/↓ wrap, Esc closes and gives
    the focus back, `aria-haspopup`/`aria-expanded`/`aria-controls` for free — opened
    `side="top"`, `align="start"`, never flipped below (it must not cover what is under
    the button). A round 44 px button whose «+» turns 45° into «×» (`.q-orbit-*`,
    `assets/qualify.css`, with `prefers-reduced-motion`); each option a pill: a 44 px icon
    circle and its text, on the floating material.

    Rules (`docs/design-system.md` §5.9): only in WhatsApp's chat composer and in «Arma
    tu video»'s «Agregar» (`ui.timeline.timeline_add`, approved by Deivid 2026-11-14;
    another screen needs the founder); 2 to 6 options; icon AND text of 16 characters at most;
    an option opens a flow, never sends; outside its conditions it is not drawn rather
    than disabled.

    ``direction="right"`` (Deivid, 2026-11-16, «Arma tu video»): the options open in a
    ROW to the right of the «+» (`side="right"`, centred on it, never flipped to the
    left), the nearest rising first, sliding in from the button; with reduced motion
    they only fade. The default ``"up"`` is WhatsApp's column, unchanged.

    ``described_by`` (optional, ED-12 UX review S4): the id of a line that says why an
    option is off — the «+» gets `aria-describedby` with it, so a screen reader hears
    the why on the button. A `Var` may be "" while there is nothing to say."""
    if direction not in ("up", "right"):
        raise ValueError("orbit_menu direction must be 'up' or 'right'")
    if not ORBIT_MIN_ITEMS <= len(items) <= ORBIT_MAX_ITEMS:
        raise ValueError(f"orbit_menu takes {ORBIT_MIN_ITEMS} to {ORBIT_MAX_ITEMS} options")
    for item in items:
        if not item.text.strip() or len(item.text) > ORBIT_MAX_TEXT:
            raise ValueError(f"orbit_menu option text must be 1-{ORBIT_MAX_TEXT} characters")
    right = direction == "right"
    described = (
        {"aria-describedby": described_by}
        if isinstance(described_by, rx.Var) or described_by
        else {}
    )
    return rx.menu.root(
        rx.menu.trigger(
            rx.icon_button(
                rx.icon(icon, size=T.ICON_MD, class_name="q-orbit-glyph", aria_hidden="true"),
                type="button",
                variant="soft",
                radius="full",
                size="3",
                disabled=disabled,
                aria_label=label,
                class_name="q-orbit-trigger",
                custom_attrs={"data-orbit-trigger": "true", **described},
            ),
        ),
        rx.menu.content(
            *[
                _orbit_shown(item.shown, pill)
                for item, pill in zip(items, _orbit_pills(items, right), strict=True)
            ],
            side="right" if right else "top",
            align="center" if right else "start",
            side_offset=8,
            avoid_collisions=False,
            loop=True,
            class_name="q-orbit-menu q-orbit-menu--right" if right else "q-orbit-menu",
        ),
    )


def _orbit_shown(shown: Any, pill: rx.Component) -> rx.Component:
    """A pill drawn always (``shown`` True) or only while its `Var[bool]` is true."""
    return pill if shown is True else rx.cond(shown, pill)


def _orbit_note(item: OrbitItem) -> list[rx.Component]:
    """The word after an option's text (`OrbitItem.note`), muted; none for a plain pill."""
    if isinstance(item.note, str) and not item.note:
        return []
    return [rx.cond(item.note != "", rx.text(item.note, size="1", color=T.TEXT_MUTED))]


def _orbit_pills(items: Sequence[OrbitItem], right: bool) -> list[rx.Component]:
    return [
        rx.menu.item(
            rx.el.span(
                rx.icon(item.icon, size=T.ICON_MD, aria_hidden="true"),
                class_name="q-orbit-dot",
            ),
            rx.text(item.text, size="2", weight="medium"),
            *_orbit_note(item),
            on_click=item.on_select,
            disabled=item.disabled,
            class_name="q-orbit-pill",
            custom_attrs={
                "data-orbit-key": item.key,
                # «Avatar · Pronto»: the word is part of the accessible name too
                **(
                    {
                        "aria-label": rx.cond(
                            item.note != "", item.text + " · " + item.note, item.text
                        )
                    }
                    if not (isinstance(item.note, str) and not item.note)
                    else {}
                ),
            },
            # the nearest to the button rises first, then each 30 ms (§5): a real
            # style mapping (React refuses a string `style`). Up, the nearest is
            # the last option; to the right, the first.
            style={"--q-orbit-i": str(i if right else len(items) - 1 - i)},
        )
        for i, item in enumerate(items)
    ]


def asset_script(name: str) -> str:
    """The text of a script under `assets/`, to run with `rx.call_script` when a screen
    mounts (the head copy may be dropped around hydration on older Reflex)."""
    return (_ASSETS / name).read_text(encoding="utf-8")


#: Puts a slider's name on its thumb (`slider`).
_SLIDER_NAME_SCRIPT = "slider-name.js"


def slider(*, aria_label: str | rx.Var[str], **props: Any) -> rx.Component:
    """A value on a scale: `rx.slider` with a required accessible name (the kit's
    `lq-range`; its look is the skin in `assets/qualify.css`).

    Every other prop (`value`, `default_value`, `key`, `on_change`, `on_value_commit`,
    `min`, `max`, `step`, `disabled`, …) goes to Radix as given. Radix Themes does not
    hand the name to the thumb, the element with `role="slider"`, so
    `assets/slider-name.js` copies it there."""
    return rx.fragment(
        rx.box(display="none", on_mount=rx.call_script(asset_script(_SLIDER_NAME_SCRIPT))),
        rx.slider(aria_label=aria_label, **props),
    )


THEME_TOGGLE_LABEL = "Cambiar entre tema claro y oscuro"


def theme_toggle() -> rx.Component:
    """The light/dark switch every page head carries (`page_header`, and `step_head`
    in its place on a step-by-step screen, m-25078650). Ghost and gray: a page
    control, never the page's one solid action (P3). An icon alone, so it names
    itself for a screen reader; `.q-theme-toggle` makes it a 44 px thumb target."""
    return rx.color_mode.button(
        variant="ghost",
        color_scheme="gray",
        aria_label=THEME_TOGGLE_LABEL,
        title=THEME_TOGGLE_LABEL,
        class_name="q-theme-toggle",
    )


def _loader_layer(class_name: str) -> rx.Component:
    """One copy of the mark for the loader; every path has length 1 so CSS can dash it."""
    svg = rx.el.svg
    length = {"pathLength": "1"}
    return svg.g(
        svg.g(
            *(svg.path(d=d, custom_attrs=length) for d in MARK_WAVES),
            class_name="q-loader-waves",
        ),
        svg.g(
            *(svg.path(d=d, custom_attrs=length) for d in MARK_Q),
            svg.circle(cx=12, cy=12, r=2),
            class_name="q-loader-q",
        ),
        class_name=class_name,
        transform="rotate(90 12 12)",
    )


def loading_spinner(size: str = "md", *, decorative: bool = False) -> rx.Component:
    """Work in progress — scraping, generating, syncing, publishing. The landing's
    loader (LiquidLoading «trace», `.q-spinner`): the Qualify mark whose strokes fill
    with the accent one after another. Never Radix's own `rx.spinner`, and never for
    content that is merely loading (that is a skeleton, see the rule above). Inside a
    button's busy state too: `rx.cond(busy, loading_spinner("sm"), rx.icon(...))`
    keeps the icon slot. `decorative` hides it from screen readers when its container
    already says what is happening."""
    diameter = _SPINNER_SIZES.get(size, _SPINNER_SIZES["md"])
    return rx.el.svg(
        _loader_layer("q-loader-faint"),
        _loader_layer("q-loader-ink"),
        class_name="q-spinner q-spinner--sm" if size == "sm" else "q-spinner",
        view_box="0 0 24 24",
        style={"width": diameter, "height": diameter, "flex_shrink": "0"},
        **({"aria_hidden": "true"} if decorative else {"role": "status", "aria_label": "Cargando"}),
    )


def demo_notice(message: str | rx.Var) -> rx.Component:
    """The "this is a demo / not live" band. Dashed border so it cannot be confused
    with real content or with an error."""
    return rx.box(
        rx.hstack(
            rx.icon("flask-conical", size=T.ICON_MD, color=T.tone_color("warn", 11)),
            rx.text(message, size="2"),
            align="center",
            spacing="2",
        ),
        padding="0.75rem 1rem",
        border=f"1px dashed {T.tone_color('warn', 7)}",
        border_radius=T.RADIUS_CONTROL,
        background=T.tone_color("warn", 2),
        width="100%",
    )


def progress_step_row(row: rx.Var[dict[str, str]]) -> rx.Component:
    """One stage of a `progress_panel` (`{"title", "status"}`, status `done`, `running`
    or `pending`) as the comment over its bar: only the running stage shows, and it
    fades in each time the stage changes (§ request 2026-10-02: the comments go above
    the bar, with no spinning circle next to them)."""
    return rx.cond(
        row["status"] == "running",
        rx.text(
            row["title"],
            size="2",
            weight="medium",
            color=T.TEXT_STRONG,
            text_align="center",
            class_name="q-progress-comment",
        ),
    )


def progress_panel(
    title: str | rx.Var,
    detail: str | rx.Var = "",
    *,
    value: rx.Var[int] | int | None = None,
    steps: rx.Var[list[dict[str, str]]] | None = None,
    creep_seconds: int | rx.Var[int] = 30,
) -> rx.Component:
    """A blocking wait with a progress bar (§ request 2026-10-01): voice analysis,
    referentes search, hashtag suggestions. With a `value` (0-100) the bar shows real
    progress; without one — a single call that reports none — it creeps towards ~90%
    over `creep_seconds` and the screen goes away when the work ends. A light sweep
    over the bar says it is alive either way (`assets/qualify.css`, "Progress panel").
    `steps` are the stages: the running one is the comment right above the bar
    (`progress_step_row`). The panel fades in when the view switches to it, and it is
    the Brand Kit's one loader (§ request 2026-10-02)."""
    if value is None:
        fill = rx.box(
            class_name="q-progress-fill q-progress-creep",
            style={"--q-creep": f"{creep_seconds}s"},
        )
        percent = rx.fragment()
        aria: dict[str, Any] = {}
    else:
        width = (value.to_string() + "%") if isinstance(value, rx.Var) else f"{value}%"
        fill = rx.box(class_name="q-progress-fill", width=width)
        percent = rx.text(value, "%", size="1", color=T.TEXT_MUTED, class_name="q-nums")
        # a known value is read out (a creeping bar has none: indeterminate)
        aria = {"aria_valuenow": value, "aria_valuemin": 0, "aria_valuemax": 100}
    return rx.vstack(
        rx.text(title, size="3", weight="medium", text_align="center"),
        *(
            [rx.text(detail, size="2", color=T.TEXT_MUTED, text_align="center")]
            if isinstance(detail, rx.Var) or detail
            else []
        ),
        *(
            # min height = one line, so the bar does not jump between two stages
            [
                rx.box(
                    rx.foreach(steps, progress_step_row),
                    min_height="1.25rem",
                    padding_top="0.5rem",
                    # the stage changes on its own: screen readers hear it
                    aria_live="polite",
                )
            ]
            if steps is not None
            else []
        ),
        rx.box(
            fill,
            class_name="q-progress-track",
            role="progressbar",
            aria_label=title if isinstance(title, str) else "Progreso",
            **aria,
            width="100%",
            max_width="26rem",
        ),
        percent,
        spacing="3",
        align="center",
        width="100%",
        padding="2.5rem 0",
        class_name="q-progress-panel",
    )


# ---------------------------------------------------------------------------------------
# Choosing, uploading, showing, conversing (founder, 2026-10-09). Four recipes the
# Liquid Glass batches found repeated on two or more screens AND present in the kit —
# the plan's two conditions for a primitive (docs/plan-migracion-liquid-glass.md §0).
# Each one is the system's only door to its material: `.q-choice-card`, `.q-dropzone`,
# `.q-thumb`, `.q-bubble` in assets/qualify.css ("Shared primitives").
# ---------------------------------------------------------------------------------------

DropzoneVariant = Literal["zone", "compact", "tile", "bare", "section"]


def dropzone(
    *children: rx.Component,
    upload_id: str,
    on_drop: Any,
    accept: dict[str, list[str]] | None = None,
    max_files: int | rx.Var = 1,
    multiple: bool = False,
    variant: DropzoneVariant = "zone",
    tile_size: str | None = None,
    drop_hint: str | rx.Var | None = None,
    **upload_props: Any,
) -> rx.Component:
    """Where files are dropped or picked: ``rx.upload.root`` wearing the kit's sunken,
    dashed field (`.q-dropzone`), the accent when a file hovers it. The ONLY way a page
    builds an upload — the styled ``rx.upload`` paints its own inline dashed border that
    no class can override, which is the trap this hides; the guard forbids both forms
    outside here.

    ``variant``: ``"zone"`` is the big empty-state prompt; ``"compact"`` a one-line or
    small well inside a form; ``"tile"`` a square that sits in a grid of selected media
    (``tile_size`` sets its side); ``"bare"`` no material at all — a button or a whole
    tile that is itself the hit area, the look drawn by its children; ``"section"`` a
    whole block (a page section) that takes files DROPPED anywhere on it — never a
    click (its own controls stay usable; a button inside picks files) — m-24976806.
    ``drop_hint`` is what the accent veil says while files hover it («Suelta aquí…»):
    the veil covers the dropzone only then (react-dropzone's drag state). Any other
    ``rx.upload`` prop (``max_size``, ``disabled``, ``on_drop_rejected``, ``padding``…)
    passes through."""
    classes = {
        "zone": "q-dropzone",
        "compact": "q-dropzone q-dropzone--compact",
        "tile": "q-dropzone q-dropzone--tile",
        "bare": "q-dropzone--bare",
        "section": "q-dropzone--section",
    }
    style = dict(upload_props.pop("style", {}) or {})
    if tile_size is not None:
        style["--q-dropzone-tile"] = tile_size
    if variant == "section":
        upload_props.setdefault("no_click", True)
        upload_props.setdefault("no_keyboard", True)
    if drop_hint is not None:
        # the veil reads one custom property, set only while files hover (a stable
        # hook: react-dropzone's drag class is generated per component)
        upload_props.setdefault("drag_active_style", {"--q-drop-active": "1"})
        children = (
            *children,
            rx.box(
                rx.icon("upload", size=T.ICON_LG),
                rx.text(drop_hint, size="4", weight="medium"),
                class_name="q-dropzone-veil",
                aria_hidden="true",
            ),
        )
    return rx.upload.root(
        *children,
        id=upload_id,
        accept=accept,
        max_files=max_files,
        multiple=multiple,
        on_drop=on_drop,
        class_name=classes[variant],
        **({"style": style} if style else {}),
        **upload_props,
    )


def choice_card(
    *children: rx.Component,
    selected: rx.Var[bool] | bool,
    on_select: Any = None,
    role: Literal["radio", "checkbox"] = "radio",
    disabled: rx.Var[bool] | bool = False,
    padding: str = "1rem 1.25rem",
    checked: rx.Var[bool] | bool | None = None,
    soft_off: rx.Var[bool] | None = None,
    **props: Any,
) -> rx.Component:
    """A card that is a choice: a real ``<button>`` (§8 — never a box with ``on_click``)
    on the card material, a 2px accent ring plus wash when ``selected``, the kit's lift
    under the pointer. ``role="radio"`` for one-of-many (the usual), ``"checkbox"`` for
    any-of-many; either way the state is also in ``aria-checked``, so a screen reader
    hears it. ``disabled`` draws it dashed and quiet and really disables the button
    (native ``disabled``: no click, no Enter/Space, nothing for ``on_select`` to hear),
    with ``aria-disabled`` alongside for readers; a reason belongs in the children,
    next to the title. Put the check mark the kit draws
    in the corner with ``choice_card_check()`` when the ring alone would be too quiet.
    ``checked``: what ``aria-checked`` says when it differs from the ring (a tile drawn
    on while it is still loading is not chosen yet); ``None`` = ``selected``.
    ``soft_off`` (ED-13): drawn off and `aria-disabled`, yet still focusable and
    clickable — the handler refuses it and a visible line nearby says why (like «Abajo»
    with the subtitles)."""
    is_disabled = disabled
    on = rx.cond(selected, "q-choice-card q-choice-card--on", "q-choice-card")
    class_name = (
        rx.cond(is_disabled, "q-choice-card q-choice-card--off", on)
        if isinstance(is_disabled, rx.Var)
        else ("q-choice-card q-choice-card--off" if is_disabled else on)
    )
    aria_disabled = (
        rx.cond(is_disabled, "true", "false")
        if isinstance(is_disabled, rx.Var)
        else ("true" if is_disabled else "false")
    )
    if soft_off is not None:
        class_name = rx.cond(soft_off, "q-choice-card q-choice-card--off", on)
        aria_disabled = rx.cond(soft_off, "true", "false")
    return rx.el.button(
        *children,
        type="button",
        role=role,
        aria_checked=rx.cond(selected if checked is None else checked, "true", "false"),
        aria_disabled=aria_disabled,
        disabled=is_disabled,
        on_click=on_select,
        class_name=class_name,
        padding=padding,
        **props,
    )


#: One tab stop per group of `choice_card`s, the arrows move and choose (m-25463215).
_CHOICE_RADIO_SCRIPT = "choice-radio.js"


def choice_group(*children: rx.Component, **props: Any) -> rx.Component:
    """The radiogroup around radio `choice_card`s, with the keyboard of one (WAI-ARIA):
    one tab stop, arrows/Home/End move **and choose**. No look of its own: an `rx.vstack`
    (``spacing="2"``, full width) that takes the same props. Needs a name (``aria_label``
    or ``aria_labelledby``). Each card passes ``tab_index``: 0 for the chosen one (or the
    first available when none is), -1 for the rest.

    Not for a group where choosing saves, pays, sends, navigates or overwrites text: the
    arrows choose."""
    label = props.get("aria_label")
    labelled_by = props.pop("aria_labelledby", None)
    if label is None and labelled_by is None:
        raise ValueError("choice_group needs aria_label or aria_labelledby")
    attrs = {"data-q-radiogroup": "choice", **props.pop("custom_attrs", {})}
    if labelled_by is not None:
        attrs["aria-labelledby"] = labelled_by
    props.setdefault("spacing", "2")
    props.setdefault("width", "100%")
    return rx.fragment(
        # `display: none` takes no flex gap in the parent
        rx.box(display="none", on_mount=rx.call_script(asset_script(_CHOICE_RADIO_SCRIPT))),
        rx.vstack(*children, role="radiogroup", custom_attrs=attrs, **props),
    )


def choice_card_check(size: str = "1.15rem") -> rx.Component:
    """The solid accent check in a selected `choice_card`'s corner: colour + shape +
    the word in the title, never the ring alone (P1). Render it under ``rx.cond``."""
    return rx.box(
        rx.icon("check", size=12),
        class_name="q-choice-card-check",
        width=size,
        height=size,
        min_width=size,
        aria_hidden="true",
    )


def choice_card_body(
    title: str | rx.Var[str],
    detail: str | rx.Var[str] | None = None,
    *,
    selected: rx.Var[bool] | bool,
) -> rx.Component:
    """The usual content of a `choice_card`: ``title``, a muted ``detail`` under it (drawn
    only if not empty) and `choice_card_check` on the right while ``selected``. The
    check's place is always kept, so choosing never moves or rewraps the text."""
    lines: list[rx.Component] = [rx.text(title, size="3", weight="medium")]
    if detail is not None:
        muted = rx.text(detail, size="2", color=T.TEXT_MUTED)
        if isinstance(detail, rx.Var):
            lines.append(rx.cond(detail != "", muted))
        elif detail:
            lines.append(muted)
    return rx.hstack(
        rx.vstack(
            *lines,
            spacing="0",
            align_items="start",
            flex="1",
            min_width="0",
            overflow_wrap="anywhere",
        ),
        rx.box(
            rx.cond(selected, choice_card_check()),
            width="1.15rem",
            min_width="1.15rem",
            flex_shrink="0",
        ),
        spacing="2",
        width="100%",
        align="center",
    )


def choice_card_number(label: rx.Var | str) -> rx.Component:
    """A selected `choice_card`'s place in an order (1, 2, 3…), pinned over its photo:
    solid accent-12 with accent-1 text (AA in both themes) and an accent-1 halo, so it
    reads on a white photo and on a dark one. Hidden from readers: the card's
    ``aria_label`` says the place in words. Render it under ``rx.cond``."""
    return rx.box(label, class_name="q-choice-card-number q-nums", aria_hidden="true")


class LoadingImg(rx.el.Img):
    """An ``<img>`` that says when it has loaded or could not (Reflex's own declares neither
    event): `media_thumb` draws it when a screen passes ``on_load`` or ``on_error``."""

    on_load: rx.EventHandler[rx.event.no_args_event_spec]
    on_error: rx.EventHandler[rx.event.no_args_event_spec]


def media_thumb(
    src: rx.Var[str] | str,
    *,
    size: str | None = "72px",
    width: str | None = None,
    height: str | None = None,
    round: bool = False,
    icon: str = "image",
    icon_size: int = 26,
    alt: str | rx.Var[str] = "",
    fit: str = "cover",
    has: rx.Var[bool] | None = None,
    **img_props: Any,
) -> rx.Component:
    """A picture in the system's frame (`.q-thumb`: control material, hairline, control
    radius) — or, when there is none, the same frame holding ``icon``, so a list never
    shows a hole or a broken-image glyph. ``round=True`` is the avatar: a circle, the
    kit's `.lq-avatar`. ``size`` sets a square; ``width``/``height`` override it (a
    full-width ``height``-only thumb is the card-top picture). ``has`` replaces the
    default emptiness test (``src != ""``) when the VM already says so. ``alt`` defaults
    to ``""``: the thumb is decorative next to its own caption; pass a real one when it
    is the only thing that names the content. ``img_props`` reach the ``<img>``
    (``custom_attrs`` for ``referrerpolicy``/``draggable``, ``object_position``…)."""
    box_w = width or size
    box_h = height or size
    present = has if has is not None else (src != "" if isinstance(src, rx.Var) else bool(src))
    classes = "q-thumb q-thumb--round" if round else "q-thumb"
    frame = {"width": box_w, "height": box_h, "min_width": box_w}
    # Reflex's own image declares neither event
    listens = "on_load" in img_props or "on_error" in img_props
    picture = (LoadingImg.create if listens else rx.image)(
        src=src,
        alt=alt,
        object_fit=fit,
        class_name=classes,
        **frame,
        **img_props,
    )
    empty = rx.center(
        rx.icon(icon, size=icon_size),
        class_name=f"{classes} q-thumb--empty",
        aria_hidden="true",
        **frame,
    )
    return rx.cond(present, picture, empty)


def chat_bubble(
    *children: rx.Component,
    direction: Literal["out", "in"] = "out",
    meta: rx.Component | None = None,
    **props: Any,
) -> rx.Component:
    """One message in a conversation, the kit's chat bubble: ``"out"`` is what we say
    (the accent wash, tail at the bottom left — the inbox's drafted replies), ``"in"``
    what the other side said (the control material, tail at the bottom right).
    ``meta`` (a time, a status pill) sits under the text, inside the bubble."""
    return rx.box(
        *children,
        *([meta] if meta is not None else []),
        class_name=f"q-bubble q-bubble--{direction}",
        **props,
    )


# ---------------------------------------------------------------------------------------
# Recipes the screens rebuilt by hand (m-25249765, docs/design-system.md §11: «lo que
# debería ser un componente, se vuelve componente»). Each one only gathers pieces that
# already exist — tokens, materials, Radix.
# ---------------------------------------------------------------------------------------


#: Reflex classes of a single control a wrapping ``<label>`` names (`form_field`).
#: Not a select: a label click cannot open a Radix select and wrapping would rename its
#: combobox (name it with ``aria_label``).
_LABELLED_ONE = frozenset({"TextFieldRoot", "TextArea", "Input", "Textarea"})


def field_error(error: str | rx.Var, *, error_id: str | None = None) -> rx.Component:
    """A field's error line (§11.5: tomato 11, icon and words). Alone, for a field whose
    title is not `form_field`'s; the caller points the control's ``aria-describedby``
    at ``error_id``."""
    line = rx.hstack(
        rx.icon("circle-alert", size=T.ICON_SM, aria_hidden="true", flex_shrink="0"),
        rx.text(error, size="1"),
        spacing="1",
        align="center",
        color=T.tone_color("error", 11),
        **({"id": error_id} if error_id else {}),
    )
    if isinstance(error, rx.Var):
        # the live region is there before the error, or a screen reader says nothing; while
        # empty it is out of the flow, so the column keeps its spacing
        return rx.box(
            rx.cond(error != "", line),
            aria_live="polite",
            style={"&:empty": {"position": "absolute"}},
        )
    return line


def form_field(
    label: str | rx.Var,
    control: rx.Component,
    hint: str | rx.Var | None = None,
    *,
    error: str | rx.Var | None = None,
    counter: str | rx.Var | None = None,
    html_for: str | None = None,
) -> rx.Component:
    """One field (§11.5): its visible label above (size 2, 500), the control, the help
    below (size 1, muted) and the error under the help (tomato 11, icon and words — P1).
    ``counter`` («12/60») sits at the right of the label.

    The label is a real ``<label>``. With ``html_for`` (the control's own ``id``) it
    points at it, and when ``control`` is the element with that id it also gets
    ``aria-describedby`` towards the help and the error. Without ``html_for`` the label
    wraps the control when it is ONE text field, text area or select — the association
    needs no id, so it also holds inside ``rx.foreach``. A group (radios, a segmented
    control, a row of several controls) is never wrapped: a click on its label would
    pick its first option. It keeps a plain title; name the group itself
    (``aria_label`` / ``role="radiogroup"``)."""
    name = rx.text(label, as_="span", size="2", weight="medium")
    # aria-hidden: wherever a <label> contains the counter it would join the control's name
    count = (
        rx.text(counter, size="1", color=T.TEXT_MUTED, class_name="q-nums", aria_hidden="true")
        if counter is not None
        else None
    )
    head = (
        rx.hstack(name, rx.spacer(), count, width="100%", align="center")
        if count is not None
        else name
    )
    below: list[rx.Component] = []
    described: list[str] = []
    if hint is not None:
        hint_id = f"{html_for}-hint" if html_for else None
        below.append(
            rx.text(hint, size="1", color=T.TEXT_MUTED, **({"id": hint_id} if hint_id else {}))
        )
        if hint_id:
            described.append(hint_id)
    if error is not None:
        error_id = f"{html_for}-error" if html_for else None
        below.append(field_error(error, error_id=error_id))
        if error_id:
            described.append(error_id)
    column = {"spacing": "1", "width": "100%", "align_items": "start", "min_width": "0"}
    if html_for is None and type(control).__name__ not in _LABELLED_ONE:
        return rx.vstack(head, control, *below, **column)
    if html_for is None:
        return rx.vstack(
            rx.el.label(
                head,
                control,
                display="flex",
                flex_direction="column",
                align_items="start",
                gap="var(--space-1)",
                width="100%",
                min_width="0",
            ),
            *below,
            **column,
        )
    if described and getattr(control, "id", None) == html_for:
        control.custom_attrs.setdefault("aria-describedby", " ".join(described))
    label_el = rx.el.label(name, html_for=html_for)  # the counter stays outside the name
    top = (
        rx.hstack(label_el, rx.spacer(), count, width="100%", align="center")
        if count is not None
        else label_el
    )
    return rx.vstack(top, control, *below, **column)


def _pointer_unless(disabled: rx.Var[bool] | bool) -> str | rx.Var[str]:
    if isinstance(disabled, rx.Var):
        return rx.cond(disabled, "default", "pointer")
    return "default" if disabled else "pointer"


def switch_row(
    label: str | rx.Var[str],
    *,
    checked: rx.Var[bool] | bool,
    on_change: Any,
    help: str | rx.Var[str] | None = None,
    disabled: rx.Var[bool] | bool = False,
    disabled_reason: str | rx.Var[str] | None = None,
    aria_label: str | rx.Var[str] | None = None,
    **switch_props: Any,
) -> rx.Component:
    """An on/off setting as one row: ``label`` (and ``help`` under it) on the left, the
    switch on the right. The whole row is a real ``<label>``, so a tap anywhere toggles
    once (the browser skips the label's click when the switch itself was tapped).

    While ``disabled``, ``disabled_reason`` (if not empty) replaces the help. The switch's
    accessible name is ``aria_label``, else ``label``; help and reason describe it
    (``aria-describedby``). That needs an ``id`` (in ``switch_props``) whenever there is
    a help or a reason; inside ``rx.foreach`` pass a Var that differs per row."""
    text: list[rx.Component] = [rx.text(label, as_="span", size="2", weight="medium")]
    if help is not None or disabled_reason is not None:
        switch_id = switch_props.get("id")
        if switch_id is None:
            raise ValueError("switch_row: id is required with help or disabled_reason")
        note_id = f"{switch_id}-note"
        note: Any = "" if help is None else help
        if disabled_reason is not None:
            if isinstance(disabled, rx.Var):
                has_reason = (
                    disabled & (disabled_reason != "")
                    if isinstance(disabled_reason, rx.Var)
                    else disabled & bool(disabled_reason)
                )
                note = rx.cond(has_reason, disabled_reason, note)
            elif disabled:
                if isinstance(disabled_reason, rx.Var):
                    note = rx.cond(disabled_reason != "", disabled_reason, note)
                else:
                    note = disabled_reason or note
        text.append(rx.text(note, as_="span", size="1", color=T.TEXT_MUTED, id=note_id))
        switch_props["custom_attrs"] = {
            **switch_props.get("custom_attrs", {}),
            "aria-describedby": note_id,
        }
    switch_props.setdefault("size", "2")
    return rx.el.label(
        rx.el.span(
            *text,
            display="flex",
            flex_direction="column",
            flex="1",
            min_width="0",
            overflow_wrap="anywhere",
        ),
        rx.switch(
            checked=checked,
            on_change=on_change,
            disabled=disabled,
            aria_label=label if aria_label is None else aria_label,
            flex_shrink="0",
            **switch_props,
        ),
        display="flex",
        align_items="center",
        gap="var(--space-3)",
        width="100%",
        min_height=T.TAP,
        cursor=_pointer_unless(disabled),
    )


def check_row(
    label: str | rx.Var[str],
    *,
    checked: rx.Var[bool] | bool,
    on_change: Any,
    disabled: rx.Var[bool] | bool = False,
    **checkbox_props: Any,
) -> rx.Component:
    """A checkbox and its words as one full-width ``<label>`` at least 44 px tall. The row
    carries the height, not the box, so the focus ring hugs the box; on one line or two
    the box is centred on its words. Not `rx.checkbox("…")`: its own label cannot be made
    full width, Reflex hands its props to the box only."""
    checkbox_props.setdefault("size", "2")
    return rx.el.label(
        Checkbox.create(
            checked=checked,
            on_change=on_change,
            disabled=disabled,
            flex_shrink="0",
            **checkbox_props,
        ),
        rx.text(label, as_="span", size="2", min_width="0", overflow_wrap="anywhere"),
        display="flex",
        align_items="center",
        gap="var(--space-2)",
        width="100%",
        min_height=T.TAP,
        cursor=_pointer_unless(disabled),
    )


CLEAR_FILTERS_LABEL = "Quitar filtros"
FILTERS_LABEL = "Filtros"
_TAB_SELECT_LABEL = "Estás viendo"
#: The strip's own column, not the window: the menu may be open or folded. Four segments as
#: wide as «Quieren comprar · 100» take about 790 px.
_TABS_FIT = "@container (min-width: 800px)"
_TABS_TIGHT = "@container not (min-width: 800px)"


def _count_badge(count: int | rx.Var[int]) -> rx.Component:
    return rx.badge(
        count, variant="soft", color_scheme="gray", radius="full", size="1", class_name="q-nums"
    )


def choice_chip(
    label: str | rx.Var[str],
    *,
    selected: bool | rx.Var[bool],
    on_click: Any,
    count: int | rx.Var[int] | None = None,
    **props: Any,
) -> rx.Component:
    """One option of a row, chosen or not (§12.3). Chosen is soft in the accent with a
    check, never solid: a state, not the screen's action. ONE button whose props change,
    so choosing never drops the keyboard focus. ``count`` shows only above zero."""
    chosen = rx.Var.create(selected).to(bool)
    children: list[rx.Component | rx.Var | str] = [
        rx.cond(chosen, rx.icon("check", size=T.ICON_SM, aria_hidden="true")),
        label,
    ]
    if count is not None:
        children.append(rx.cond(rx.Var.create(count).to(int) > 0, _count_badge(count)))
    return rx.button(
        *children,
        on_click=on_click,
        size="2",
        variant="soft",
        # "" is not a Radix colour, so the button falls back to the accent.
        color_scheme=rx.cond(chosen, "", "gray"),
        type="button",
        min_height=T.TAP,
        flex_shrink="0",
        aria_pressed=rx.cond(chosen, "true", "false"),
        class_name="q-choice-chip",
        **props,
    )


def filter_row(*children: rx.Component, label: str, **props: Any) -> rx.Component:
    """A group of ``choice_chip`` that wraps; ``label`` names it for a screen reader."""
    style: dict[str, Any] = {
        "wrap": "wrap",
        "gap": "0.5rem",
        "align": "center",
        "width": "100%",
        "role": "group",
        "aria_label": label,
    }
    style.update(props)
    return rx.flex(*children, **style)


def filter_select(
    label: str,
    *options: rx.Component,
    select_id: str,
    value: str | rx.Var[str],
    on_change: Any,
    min_width: str = "12rem",
    stacked: bool = False,
    popper: bool = False,
    menu_class: str = "",
) -> rx.Component:
    """Six options or more: a select with its label in sight, the two on one line.
    ``stacked`` puts the label over a full-width trigger. ``popper`` opens the menu as a
    popper, for a select inside a drawer, which would clip it. ``menu_class`` is the
    menu's class."""
    content_props: dict[str, Any] = {}
    if popper:
        content_props["position"] = "popper"
    if menu_class:
        content_props["class_name"] = menu_class
    return rx.flex(
        rx.el.label(rx.text(label, size="2", weight="medium", as_="span"), html_for=select_id),
        rx.select.root(
            rx.select.trigger(
                id=select_id,
                min_height=T.TAP,
                min_width=min_width,
                **({"width": "100%"} if stacked else {}),
            ),
            rx.select.content(*options, **content_props),
            value=value,
            on_change=on_change,
            size="2",
        ),
        **(
            {"direction": "column", "gap": "0.25rem", "align": "stretch", "width": "100%"}
            if stacked
            else {"gap": "0.5rem", "align": "center", "wrap": "nowrap"}
        ),
    )


def tab_strip(
    tabs: Sequence[tuple[str, str | rx.Var[str]]] | rx.Var,
    *,
    value: str | rx.Var[str],
    on_change: Any,
    label: str,
    select_id: str | None = None,
    short: bool = False,
) -> rx.Component:
    """Sister lists of one screen (§12.4): a segmented control named ``label`` where its
    column has room (`_TABS_FIT`), else a full-width select: the segments do not shrink, so
    on a phone or a tablet beside the open menu the last ones would be cut off.
    ``tabs`` is a static sequence of (key, label), or a Var list of items with `.key` and
    `.label`, whose labels may change (a figure in the text). ``on_change`` goes to both.
    ``short`` is for two or three short names that fit a 320 px column: always the segmented
    control, as wide as its column, and no select (so no ``select_id``)."""
    if not short and select_id is None:
        raise ValueError("tab_strip: select_id is required unless short")

    def each(item: Callable[..., rx.Component]) -> list[rx.Component]:
        if isinstance(tabs, rx.Var):
            return [rx.foreach(tabs, lambda tab: item(tab.label, value=tab.key))]
        return [item(text, value=key) for key, text in tabs]

    def segments(**props: Any) -> rx.Component:
        return rx.segmented_control.root(
            *each(rx.segmented_control.item),
            value=value,
            on_change=on_change,
            size="3",
            height=T.TAP,
            aria_label=label,
            **props,
        )

    if short:
        return segments(width="100%")
    return rx.box(
        rx.box(
            segments(),
            style={_TABS_TIGHT: {"display": "none"}},
        ),
        # A visible label says it is the way to the other lists, not a form field.
        rx.vstack(
            rx.el.label(
                rx.text(_TAB_SELECT_LABEL, size="2", color=T.TEXT_MUTED, as_="span"),
                html_for=select_id,
            ),
            rx.select.root(
                rx.select.trigger(id=select_id, width="100%", min_height=T.TAP),
                rx.select.content(*each(rx.select.item)),
                value=value,
                on_change=on_change,
                size="3",
            ),
            spacing="1",
            width="100%",
            style={_TABS_FIT: {"display": "none"}},
        ),
        width="100%",
        style={"container_type": "inline-size"},
    )


def clear_filters_button(on_click: Any, label: str = CLEAR_FILTERS_LABEL) -> rx.Component:
    """The way out of a filtered list. The caller decides when it shows."""
    return rx.button(
        label,
        on_click=on_click,
        size="2",
        variant="ghost",
        color_scheme="gray",
        type="button",
        min_height=T.TAP,
    )


def filters_button(count: int | rx.Var[int], on_click: Any) -> rx.Component:
    """«Filtros», for several groups behind one panel: how many are on, in the chosen
    look, so a filtered list never looks like an empty one."""
    active = rx.Var.create(count).to(int)
    return rx.button(
        rx.icon("sliders-horizontal", size=T.ICON_SM),
        FILTERS_LABEL,
        rx.cond(active > 0, _count_badge(count)),
        on_click=on_click,
        size="2",
        variant=rx.cond(active > 0, "soft", "ghost"),
        color_scheme=rx.cond(active > 0, "", "gray"),
        type="button",
        min_height=T.TAP,
        aria_label=rx.cond(
            active > 0,
            rx.cond(
                active == 1,
                f"{FILTERS_LABEL}: 1 activo",
                f"{FILTERS_LABEL}: " + active.to_string() + " activos",
            ),
            FILTERS_LABEL,
        ),
    )


MORE_ACTIONS_LABEL = "Más acciones"


def more_menu(
    *items: rx.Component,
    label: str | rx.Var[str] = MORE_ACTIONS_LABEL,
    words: bool = False,
) -> rx.Component:
    """«⋯»: what is used seldom. A 44 px ghost icon button named ``label`` for the
    keyboard and the screen reader; Radix's dropdown brings the arrows, Esc and the
    focus return. Opens aligned to its end and does not lock the page (``modal=False``).
    Entries are `menu_item`s. Moved from `chat_thread.py` (m-25249765): the
    `.q-chat-more`/`.q-chat-menu` classes stay so the chat's own rules keep applying.
    ``words`` (m-25418627): the trigger shows ``label`` beside the icon, soft."""
    if words:
        trigger = rx.button(
            rx.icon("ellipsis", size=T.ICON_SM),
            label,
            variant="soft",
            size="2",
            type="button",
            min_height=T.TAP,
            flex_shrink="0",
            white_space="nowrap",
            **T.tone_scheme("neutral"),
        )
    else:
        trigger = rx.icon_button(
            rx.icon("ellipsis", size=T.ICON_MD),
            variant="ghost",
            size="3",
            type="button",
            aria_label=label,
            title=label,
            min_width=T.TAP,
            min_height=T.TAP,
            class_name="q-chat-more",
            **T.tone_scheme("neutral"),
        )
    return rx.menu.root(
        rx.menu.trigger(trigger),
        rx.menu.content(*items, align="end", class_name="q-chat-menu"),
        modal=False,
    )


def menu_item(label: rx.Var[str] | str, icon: str | rx.Component, **props: Any) -> rx.Component:
    """One «⋯» entry: its icon and its words, at least 44 px tall (N12)."""
    glyph = rx.icon(icon, size=T.ICON_SM) if isinstance(icon, str) else icon
    return rx.menu.item(
        rx.hstack(glyph, rx.text(label), spacing="2", align="center"),
        min_height=T.TAP,
        **props,
    )


def fold(
    title: str | rx.Var[str] | rx.Component,
    content: rx.Component,
    *,
    value: str = "fold",
    default_open: bool | rx.Var = False,
    open: rx.Var[bool] | bool | None = None,
    on_open_change: Any = None,
    **props: Any,
) -> rx.Component:
    """A section folded until the owner opens it: a Radix accordion of one item, ghost,
    closed by default, its header a full-width 44 px target (N12). Radix brings the
    button, `aria-expanded` and the keyboard. ``title`` may be a component (a name and
    its count). ``default_open`` is read once, when the fold mounts. Closed content is not
    mounted. ``open`` makes it controlled (the state says whether it is open, not
    ``default_open``); ``on_open_change`` gets the new boolean. ``props`` go to the
    accordion."""
    if open is not None and default_open is not False:
        raise ValueError("fold: open (controlled) and default_open are exclusive")
    root: dict[str, Any] = {"collapsible": True, "variant": "ghost", "width": "100%"}
    # `q-fold`: the content reads like the page, not like Radix's indented accent text
    props["class_name"] = f"q-fold {props.get('class_name', '')}".strip()
    if isinstance(default_open, rx.Var):
        root["default_value"] = rx.cond(default_open, value, "")
    elif default_open:
        root["default_value"] = value
    if open is not None:
        root["value"] = rx.cond(open, value, "")
    if on_open_change is not None:
        root["on_value_change"] = lambda chosen: on_open_change(chosen != "")
    root.update(props)
    return rx.accordion.root(
        rx.accordion.item(
            header=title,
            content=content,
            value=value,
            # the header only: `& button` would also stretch every button in the content
            style={"& .AccordionTrigger": {"min_height": T.TAP, "width": "100%"}},
        ),
        **root,
    )


def media_tile(
    src: rx.Var[str],
    video: rx.Var[str],
    *,
    height: str,
    icon: str | rx.Var[str] = "image",
    resolve: Callable[[rx.Var[str]], rx.Var[str]] | None = None,
) -> rx.Component:
    """A piece of media at the top of a tile, full width and ``height`` tall: the
    picture (``src``) if there is one, else the video's first frame standing in for a
    poster (a product video has none), else `media_thumb`'s frame with ``icon``. ``src``
    and ``video`` are the raw keys (``""`` = none); ``resolve`` turns one into a URL the
    browser loads (the screens' `post_card.viewable_src`). A `media_thumb` with a video
    branch rather than a variant of it: a `<video>` is not an `<img>`."""
    url = resolve or (lambda key: key)
    return rx.cond(
        src != "",
        media_thumb(url(src), size=None, width="100%", height=height),
        rx.cond(
            video != "",
            rx.box(
                rx.el.video(
                    src=url(video) + "#t=0.1",
                    preload="metadata",
                    muted=True,
                    plays_inline=True,
                    aria_hidden="true",
                    width="100%",
                    height="100%",
                ),
                class_name="q-catalog-video",
                height=height,
                width="100%",
            ),
            media_thumb(
                "",
                has=rx.Var.create(False),
                size=None,
                width="100%",
                height=height,
                icon=icon,
            ),
        ),
    )


def product_tile(
    picture: rx.Component,
    title: str | rx.Var[str],
    detail: str | rx.Var[str] | None = None,
    *,
    selected: rx.Var[bool] | bool,
    on_select: Any,
    corner: rx.Component | None = None,
    corner_side: Literal["left", "right"] = "right",
    **props: Any,
) -> rx.Component:
    """A product to pick: its picture on top (a `media_thumb`, full width), the name in
    two lines at most and an optional ``detail`` (price, counts) under it, on a
    `choice_card`. ``corner`` sits over the picture — `choice_card_check()` or
    `choice_card_number(...)` under an ``rx.cond``. The content is pinned to the top so a
    row's pictures line up when one name wraps. ``props`` reach the `choice_card`
    (``role``, ``disabled``, ``aria_label``, ``padding``…)."""
    props.setdefault("padding", "0.4rem")
    return choice_card(
        rx.vstack(
            rx.box(
                picture,
                *(
                    [rx.box(corner, position="absolute", top="0.35rem", **{corner_side: "0.35rem"})]
                    if corner is not None
                    else []
                ),
                position="relative",
                width="100%",
            ),
            rx.text(title, size="2", weight="medium", **T.CLAMP_2),
            *(
                [rx.text(detail, size="1", color=T.TEXT_MUTED, class_name="q-nums")]
                if detail is not None
                else []
            ),
            spacing="1",
            width="100%",
            align_items="start",
        ),
        selected=selected,
        on_select=on_select,
        min_width="0",
        text_align="left",
        display="flex",
        flex_direction="column",
        justify_content="flex-start",
        **props,
    )


MORE_OPTIONS_LABEL = "Más opciones"


def more_options(
    *children: rx.Component,
    is_open: rx.Var[bool],
    on_toggle: Any,
    hint: str | rx.Var | None = None,
    label: str | rx.Var = MORE_OPTIONS_LABEL,
) -> rx.Component:
    """«Más opciones» (§11.5, N6): a step's optional fields, folded until the owner opens
    them, with ``hint`` — what is inside — while closed. The screen owns the open state
    (``is_open`` / ``on_toggle``), so a handler can open it, e.g. to show an error."""
    return rx.vstack(
        rx.button(
            rx.icon(rx.cond(is_open, "chevron-up", "chevron-down"), size=T.ICON_SM),
            label,
            variant="ghost",
            color_scheme="gray",
            size="3",
            min_height=T.TAP,
            on_click=on_toggle,
            aria_expanded=rx.cond(is_open, "true", "false"),
        ),
        *(
            [rx.cond(~is_open, rx.text(hint, size="1", color=T.TEXT_MUTED))]
            if hint is not None
            else []
        ),
        rx.cond(is_open, rx.fragment(*children)),
        spacing="3",
        width="100%",
        align_items="start",
    )


def card_grid(*children: rx.Component, min_col: str = "18rem", **props: Any) -> rx.Component:
    """The work area's grid of cards (§11.3): as many columns of at least ``min_col``
    as fit, 16 px apart, one column when the panel is narrower than ``min_col``."""
    return rx.grid(
        *children,
        grid_template_columns=f"repeat(auto-fill, minmax(min({min_col}, 100%), 1fr))",
        spacing="4",
        width="100%",
        **props,
    )


def skeleton_grid(
    count: int = 3,
    *,
    lines: int = 3,
    columns: Any = None,
    spacing: str = "3",
) -> rx.Component:
    """A grid of cards still loading: ``count`` `skeleton_card`s of ``lines`` lines.
    ``columns`` is the real grid's own (``rx.breakpoints(...)``) so the placeholder has
    the shape of what is coming; without it, `card_grid`'s columns."""
    cards = [skeleton_card(lines) for _ in range(count)]
    if columns is None:
        return card_grid(*cards, aria_busy="true")
    return rx.grid(*cards, columns=columns, spacing=spacing, width="100%", aria_busy="true")


# ---------------------------------------------------------------------------------------
# Overlays and multi-step flows (QUA-118)
# ---------------------------------------------------------------------------------------


def drawer(
    *children: rx.Component,
    open: rx.Var[bool] | bool,
    on_open_change: Any,
    title: str | rx.Var | rx.Component,
    description: str | rx.Var | None = None,
    footer: rx.Component | None = None,
    width: str = "32rem",
    icon: str | None = None,
    step: rx.Component | None = None,
    on_open_auto_focus: Any | None = None,
    on_close_auto_focus: Any | None = None,
    side: str = "right",
    close_disabled: rx.Var[bool] | None = None,
) -> rx.Component:
    """A panel that slides in from the right edge and stays there while the operator
    works through something longer than a dialog — the Planificador's assign flow.
    Built on Radix's dialog, so Esc, the backdrop click, the focus trap and the ARIA
    wiring come for free; ``.q-drawer`` (assets/qualify.css) only moves the content to
    the edge: fixed width on a desktop, the full viewport on a phone. The body scrolls;
    ``title`` and ``footer`` stay put. One drawer at a time, never nested. ``icon`` puts
    an accent glyph before the title and sets it as a header (with ``.q-drawer-*``).

    ``step`` is the step frame's counter for a flow inside the drawer (PASOS-2,
    docs/design-system.md §4.5): pass ``ui.steps.step_progress(n, m)`` and it sits in
    the fixed header under the title, which then takes the focus on a step change
    (``ui.steps.settle_step("drawer")``); the matching foot is
    ``step_foot(..., in_drawer=True)`` as ``footer``.

    ``close_disabled`` greys out the × while a save cannot be interrupted.

    ``side="bottom"`` is the phone's sheet (RF-02, m-25119460): the same dialog rising
    from the bottom edge, full width, as tall as its content up to 85 % of the screen,
    rounded on top (``.q-drawer--bottom``) — for a short choice reached from a chip."""
    if side not in ("right", "bottom"):
        raise ValueError(f"unknown drawer side: {side}")
    body = rx.box(
        *children,
        class_name="q-drawer-body",
        flex="1",
        min_height="0",
        overflow_y="auto",
        width="100%",
    )
    head = rx.vstack(
        rx.hstack(
            rx.dialog.title(
                rx.el.span(
                    rx.el.span(rx.icon(icon, size=T.ICON_MD), class_name="q-drawer-glyph"),
                    rx.text(title, as_="span", class_name="q-drawer-title-text"),
                    class_name="q-drawer-title",
                    display="flex",
                    align_items="center",
                )
                if icon is not None
                else title,
                margin="0",
                # This Reflex DialogTitle wrapper declares no Heading props: raw
                # attributes reach Radix; size/as_child kwargs would become CSS.
                custom_attrs={
                    "as": "h2",
                    "size": "5",
                    **(
                        {"tabIndex": -1, "aria-describedby": "q-step-count-drawer"}
                        if step is not None
                        else {}
                    ),
                },
                **(
                    {
                        "class_name": "q-step-title",
                    }
                    if step is not None
                    else {}
                ),
            ),
            rx.spacer(),
            rx.dialog.close(
                rx.icon_button(
                    rx.icon("x", size=T.ICON_MD),
                    variant="ghost",
                    color_scheme="gray",
                    size="2",
                    aria_label="Cerrar",
                    **({} if close_disabled is None else {"disabled": close_disabled}),
                ),
            ),
            align="center",
            width="100%",
        ),
        *(
            # DialogDescription declares no Text props either: `size` would become CSS
            [
                rx.dialog.description(
                    description, color=T.TEXT_MUTED, margin="0", custom_attrs={"size": "2"}
                )
            ]
            if description is not None
            else []
        ),
        *([step] if step is not None else []),
        spacing="1",
        width="100%",
        class_name="q-drawer-head",
    )
    parts: list[rx.Component] = [head, body]
    if footer is not None:
        parts.append(rx.box(footer, class_name="q-drawer-foot", width="100%"))
    return rx.dialog.root(
        rx.dialog.content(
            rx.flex(*parts, direction="column", height="100%", width="100%", spacing="0"),
            class_name="q-drawer q-drawer--bottom" if side == "bottom" else "q-drawer",
            style={"--q-drawer-w": width},
            **(
                {"on_open_auto_focus": on_open_auto_focus} if on_open_auto_focus is not None else {}
            ),
            **(
                {"on_close_auto_focus": on_close_auto_focus}
                if on_close_auto_focus is not None
                else {}
            ),
        ),
        open=open,
        on_open_change=on_open_change,
    )


def quantity_stepper(
    value: int | rx.Var[int],
    *,
    min_value: int,
    max_value: int,
    label: str | rx.Var[str],
    decrement_label: str,
    increment_label: str,
    on_decrement: Any = None,
    on_increment: Any = None,
    unit: str | rx.Var[str] = "",
    disabled: bool | rx.Var[bool] = False,
) -> rx.Component:
    """A small whole quantity with a clear limit, as «− N +» (§5.6; the kit's quantity
    stepper). Money and exact figures stay text fields.

    ``label`` names the group and each button says what it changes («Una semana más»).
    ``unit`` is written beside the number and read with it on every change. The handlers
    take no value: the state adds or takes one and clamps. At a limit the button is
    ``aria-disabled``, not ``disabled``, so the keyboard focus stays on it, and looks off."""
    number = rx.Var.create(value).to(int)

    def button(icon: str, name: str, at_limit: rx.Var, on_click: Any) -> rx.Component:
        return rx.icon_button(
            rx.icon(icon, aria_hidden="true"),
            type="button",
            variant="soft",
            color_scheme="gray",
            size="3",
            aria_label=name,
            title=name,
            disabled=disabled,
            custom_attrs={"aria-disabled": rx.cond(at_limit, "true", "false")},
            class_name=rx.cond(at_limit, "q-button-off", ""),
            **({"on_click": on_click} if on_click is not None else {}),
        )

    return rx.box(
        button("minus", decrement_label, number <= min_value, on_decrement),
        rx.el.span(
            number,
            *([" ", unit] if not (isinstance(unit, str) and not unit) else []),
            aria_live="polite",
            custom_attrs={"aria-atomic": "true"},
            class_name="q-qty-value",
        ),
        button("plus", increment_label, number >= max_value, on_increment),
        role="group",
        aria_label=label,
        class_name="q-qty",
    )


def stepper(
    labels: list[str],
    *,
    current: rx.Var[int] | int,
    completed: rx.Var[list[bool]],
    on_select: Callable[[int], Any] | None = None,
    icons: list[str] | None = None,
) -> rx.Component:
    """The steps of a flow, in order: a filled check for a step already completed, the
    number for the rest — or, with ``icons``, one glyph per step instead of a number
    (the Planificador's drawer: steps read by picture and word) — the current one
    highlighted, and never checked even if already completed. When ``on_select`` is given, a
    step is clickable once completed (back to fix something) or once the step before it
    is — the last step is never "completed" (confirming is the act), yet it must be a
    click away again after going back. A step further ahead never is, so nothing can be
    confirmed with a step missing. Numbers are a fallback, not the point: the label is
    what reads. Static labels, dynamic state."""
    items: list[rx.Component] = []
    for index, label in enumerate(labels):
        is_current = current == index
        is_done = completed[index]
        reachable = is_done | is_current
        if index:
            reachable = reachable | completed[index - 1]
        base = "q-step-dot q-step-dot--icon" if icons else "q-step-dot"
        glyph = (
            rx.icon(icons[index], size=T.ICON_SM)
            if icons
            else rx.text(str(index + 1), size="1", weight="bold", line_height="1")
        )
        dot = rx.box(
            rx.cond(
                is_current,
                glyph,
                rx.cond(is_done, rx.icon("check", size=12, stroke_width=3), glyph),
            ),
            class_name=rx.cond(
                is_current,
                f"{base} q-step-dot--current",
                rx.cond(is_done, f"{base} q-step-dot--done", base),
            ),
            aria_hidden="true",
        )
        text = rx.text(
            label,
            size="1",
            weight=rx.cond(is_current, "bold", "medium"),
            color=rx.cond(is_current | is_done, T.TEXT_STRONG, T.TEXT_MUTED),
            class_name="q-step-label",
        )
        step = rx.el.button(
            dot,
            text,
            type="button",
            title=label,
            class_name=rx.cond(is_current, "q-step q-step--current", "q-step"),
            aria_current=rx.cond(is_current, "step", "false"),
            disabled=~reachable if on_select is not None else True,
            on_click=on_select(index) if on_select is not None else None,
        )
        if index:
            items.append(
                rx.box(
                    class_name=rx.cond(
                        is_done | is_current, "q-step-line q-step-line--on", "q-step-line"
                    ),
                    aria_hidden="true",
                )
            )
        items.append(step)
    return rx.box(
        *items,
        class_name="q-stepper",
        role="list",
        aria_label="Pasos",
        width="100%",
    )


# ---------------------------------------------------------------------------------------
# «Qualify te sugiere» (m-25249766, docs/design-system.md §11.4): the header's toggle and
# the card each suggestion sits on. The panel itself is `layout.assistant_panel`.
# ---------------------------------------------------------------------------------------

#: The panel's landmark id (the toggle's `aria-controls`) and the toggle's own id (where
#: the focus goes back when the panel's × closes it).
ASSIST_ID = "q-assist"
ASSIST_TOGGLE_ID = "q-assist-toggle"
ASSIST_TOGGLE_LABEL = "Sugerencias"
USE_IDEA_LABEL = "Usar esta idea"
OTHER_SUGGESTION_LABEL = "Otra sugerencia"


def focus_field_script(field_id: str) -> str:
    """JS that, once the folded sheet and the new text have painted (two frames), puts the
    owner on ``field_id``. A fine pointer (desktop): focus it, no scroll of its own (the
    screen's handler places the field). A touch screen: focusing opens the keyboard over
    the chosen text and hides the step's foot, so only light the field for a moment
    (the screen's handler already placed it, §11.4)."""
    return (
        "window.requestAnimationFrame(() => window.requestAnimationFrame(() => {"
        f" const f = document.getElementById({json.dumps(field_id)});"
        " if (!f) return;"
        " if (window.matchMedia('(pointer: coarse)').matches) {"
        " f.classList.remove('q-filled-flash'); void f.offsetWidth;"
        " f.classList.add('q-filled-flash');"
        " setTimeout(() => f.classList.remove('q-filled-flash'), 1500);"
        " } else { f.focus({preventScroll: true}); } }));"
    )


def _count_tag(count: rx.Var | str | None) -> list[rx.Component]:
    """A small neutral count, never drawn at 0 or empty."""
    if count is None:
        return []
    if isinstance(count, str):
        return [tone_badge(count, "neutral")] if count not in ("", "0") else []
    return [rx.cond((count != "") & (count != "0"), tone_badge(count, "neutral"))]


def assist_shown_closed(idle: rx.Var | None = None) -> rx.Var:
    """The column as the owner sees it: closed by the owner, or — with ``idle`` (the
    page has nothing to suggest yet, m-25249767) — never opened on purpose."""
    if idle is None:
        return NavState.assist_closed
    return NavState.assist_closed | (idle & ~NavState.assist_opened)


def assistant_toggle(count: rx.Var | str | None = None, idle: rx.Var | None = None) -> rx.Component:
    """«Sugerencias»: opens and closes the desktop column of `assistant_panel`. Goes in
    `page_header`'s actions; only a screen that passes `app_shell(assistant=…)` draws
    it. Shown on a wide desktop only (`.q-assist-toggle`): narrower, the sheet's own
    strip is the control. Never `solid` — the screen's one main action lives in the work
    area (P3, §11.6)."""
    return rx.button(
        rx.icon("sparkles", size=T.ICON_SM, color=rx.color(T.AI_SCALE, 11)),
        ASSIST_TOGGLE_LABEL,
        *_count_tag(count),
        id=ASSIST_TOGGLE_ID,
        type="button",
        variant="surface",
        color_scheme="gray",
        size="2",
        min_height=T.TAP,
        class_name="q-assist-toggle",
        aria_controls=ASSIST_ID,
        aria_expanded=rx.cond(assist_shown_closed(idle), "false", "true"),
        title=f"{ASSIST_TOGGLE_LABEL} (Alt+S)",
        aria_keyshortcuts="Alt+S",
        # On a Mac the page swaps the tooltip (layout._ZEN_SHORTCUT).
        custom_attrs={"data-mac-title": f"{ASSIST_TOGGLE_LABEL} (⌥ S)"},
        on_click=(
            NavState.toggle_assist
            if idle is None
            else NavState.toggle_assist_shown(assist_shown_closed(idle))
        ),
    )


def suggestion_card(
    label: str | rx.Var,
    *body: rx.Component,
    use_label: str | rx.Var = USE_IDEA_LABEL,
    on_use: Any = None,
    on_other: Any = None,
    other_label: str | rx.Var = OTHER_SUGGESTION_LABEL,
    ai: bool = True,
    fills: str | None = None,
    disabled: Any = False,
    loading: Any = False,
    title_id: str | None = None,
) -> rx.Component:
    """One suggestion of the panel: its label (with ✦ and the iris of «hecho con IA»
    when ``ai``), the suggested text, «Usar …» (`soft`, accent) and «Otra sugerencia»
    (`ghost`). Using never sends or publishes: it fills the work, and the owner still
    presses the screen's own button (N13). ``ai=False`` is for a card that is not a
    proposal of the AI — «Pedir más a Qualify» (founder, 2026-12-06, decision 2): no ✦,
    a neutral label. Without ``on_use``/``on_other`` the row is not drawn.

    ``fills`` is the ``id`` of the field «Usar…» fills (§11.4): after ``on_use`` the
    phone's sheet folds and the focus moves to that field, so the owner sees what
    changed and keeps editing. ``disabled`` / ``loading`` (Vars welcome) lock «Usar…», so
    the ``fills`` chain never runs while the handler would ignore the press. ``title_id``
    lets a script send the focus to the label, for a card that takes the place of the
    control that asked for it."""
    tag = (
        rx.badge(
            rx.icon("sparkles", size=T.ICON_SM),
            label,
            variant="soft",
            size="1",
            color_scheme=T.AI_SCALE,
        )
        if ai
        else tone_badge(label, "neutral")
    )
    buttons: list[rx.Component] = []
    if on_use is not None:
        if fills is not None:
            on_use = [
                *(on_use if isinstance(on_use, list) else [on_use]),
                NavState.fold_assist_sheet,
                rx.call_script(focus_field_script(fills)),
            ]
        buttons.append(
            rx.button(
                use_label,
                variant="soft",
                size="2",
                min_height=T.TAP,
                on_click=on_use,
                disabled=disabled,
                loading=loading,
            )
        )
    if on_other is not None:
        buttons.append(
            rx.button(
                other_label,
                variant="ghost",
                color_scheme="gray",
                size="2",
                min_height=T.TAP,
                # Radix trims a ghost button's padding with negative margins; beside
                # «Usar…» that glued the two labels together.
                margin="0",
                on_click=on_other,
            )
        )
    return card(
        rx.vstack(
            rx.box(tag, **({"id": title_id, "tab_index": -1} if title_id else {})),
            rx.box(*body, font_size=T.TEXT_READ, width="100%"),
            *([rx.flex(*buttons, gap="2", wrap="wrap", width="100%")] if buttons else []),
            spacing="3",
            align_items="start",
            width="100%",
        ),
        padding="1rem",
        class_name="q-card q-suggestion",
    )


#: The safe answer of a confirmation (DS §6.2).
CANCEL_LABEL = "Cancelar"


def _either(first: bool | rx.Var[bool], second: bool | rx.Var[bool]) -> bool | rx.Var[bool]:
    """``first or second`` for any mix of Python bools and Vars."""
    if first is False:
        return second
    if second is False:
        return first
    if first is True or second is True:
        return True
    return first | second


def confirm_dialog(
    title: str | rx.Var,
    body: str | rx.Var | None = None,
    *extra: rx.Component | rx.Var,
    confirm: str | rx.Var,
    on_confirm: Any,
    cancel: str | rx.Var = CANCEL_LABEL,
    on_cancel: Any | None = None,
    tone: str = "accent",
    icon: str | None = None,
    confirm_props: dict[str, Any] | None = None,
    trigger: rx.Component | None = None,
    open: bool | rx.Var[bool] | None = None,  # noqa: A002 — Radix's own prop name
    on_open_change: Any | None = None,
    loading: bool | rx.Var[bool] = False,
    confirm_disabled: bool | rx.Var[bool] = False,
    cancel_disabled: bool | rx.Var[bool] = False,
    close_on_confirm: bool = True,
    **content_props: Any,
) -> rx.Component:
    """The one confirmation (DS §6.2): a title, what happens (``body``, then ``extra``:
    more lines, a callout, an error), the safe answer and the verb. ``cancel`` comes first
    in the DOM, so it takes the focus on open and answers Esc. Stacked full width on a
    phone, one row at the right from ``sm``.

    Exactly one of ``trigger`` (the dialog opens itself) or ``open`` (a state's flag).
    ``close_on_confirm=False`` keeps it open after the verb, for an answer the state
    closes once the work ends; ``loading`` keeps the verb busy and unpressable meanwhile.
    ``confirm_props`` go to the confirm button (a conditional colour, an id) and
    ``content_props`` to the dialog's content."""
    if (trigger is None) == (open is None):
        raise ValueError("confirm_dialog needs exactly one of trigger or open")
    # Its own width: `alert_dialog.action` puts a flex box around the button, which the
    # column would stretch instead of the button.
    big: dict[str, Any] = {
        "size": "3",
        "min_height": T.TAP,
        "type": "button",
        "width": rx.breakpoints(initial="100%", sm="auto"),
    }

    cancel_extra: dict[str, Any] = {}
    if on_cancel is not None:
        cancel_extra["on_click"] = on_cancel
    if cancel_disabled is not False:
        cancel_extra["disabled"] = cancel_disabled
    safe = rx.alert_dialog.cancel(
        rx.button(cancel, variant="soft", **T.tone_scheme("neutral"), **big, **cancel_extra)
    )

    look: dict[str, Any] = {**big, **T.tone_scheme(tone), "on_click": on_confirm}
    off = _either(confirm_disabled, loading)
    if off is not False:
        look["disabled"] = off
    if loading is not False:
        look["loading"] = loading
    look.update(confirm_props or {})
    glyph = [] if icon is None else [rx.icon(icon, size=T.ICON_SM, aria_hidden="true")]
    verb: rx.Component = rx.button(*glyph, confirm, **look)
    if close_on_confirm:
        verb = rx.alert_dialog.action(verb)

    content_props.setdefault("max_width", T.DIALOG_MAX)
    if body is None:
        # Radix always points `aria-describedby` at a description: drop it when there is none
        content_props["custom_attrs"] = {
            "aria-describedby": rx.Var("undefined"),
            **content_props.get("custom_attrs", {}),
        }
    content = rx.alert_dialog.content(
        rx.alert_dialog.title(title),
        *([] if body is None else [rx.alert_dialog.description(body)]),
        *([rx.vstack(*extra, spacing="2", width="100%", margin_top="0.75rem")] if extra else []),
        rx.flex(
            safe,
            verb,
            direction=rx.breakpoints(initial="column", sm="row"),
            justify="end",
            gap="0.75rem",
            margin_top="1.25rem",
        ),
        **content_props,
    )

    root_props: dict[str, Any] = {}
    if on_open_change is not None:
        root_props["on_open_change"] = on_open_change
    if trigger is not None:
        return rx.alert_dialog.root(rx.alert_dialog.trigger(trigger), content, **root_props)
    return rx.alert_dialog.root(content, open=open, **root_props)


def unsaved_dialog(
    title: str | rx.Var,
    description: str | rx.Var,
    *,
    stay: str | rx.Var,
    discard: str | rx.Var,
    save: str | rx.Var,
    open: rx.Var | bool,  # noqa: A002 — Radix's own prop name
    on_open_change: Any,
    on_discard: Any,
    on_save: Any,
    save_disabled: Any = None,
    discard_disabled: Any = None,
) -> rx.Component:
    """«¿Salir sin guardar?» (DS §6.2, m-24842976): the safe answer first and on Esc, the
    save as the verb, leaving the changes as the destructive one. Stacked full-width on a
    phone (N12). Shared by Catálogo (leaving) and «Tu marca» (opening another section)."""
    big = {"size": "3", "min_height": T.TAP, "width": "100%"}
    save_extra = {} if save_disabled is None else {"disabled": save_disabled}
    discard_extra = {} if discard_disabled is None else {"disabled": discard_disabled}
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(title),
            rx.alert_dialog.description(description, size="2"),
            rx.box(
                rx.alert_dialog.cancel(
                    rx.button(
                        rx.icon("arrow-left", size=T.ICON_SM),
                        stay,
                        variant="soft",
                        color_scheme="gray",
                        type="button",
                        **big,
                    ),
                ),
                rx.button(
                    rx.icon("trash-2", size=T.ICON_SM),
                    discard,
                    variant="soft",
                    type="button",
                    on_click=on_discard,
                    **discard_extra,
                    class_name="q-danger-quiet",
                    **T.tone_scheme("error"),
                    **big,
                ),
                rx.button(
                    rx.icon("save", size=T.ICON_SM),
                    save,
                    type="button",
                    on_click=on_save,
                    **save_extra,
                    **big,
                ),
                display="grid",
                grid_template_columns=rx.breakpoints(
                    initial="minmax(0, 1fr)", sm="repeat(3, minmax(0, 1fr))"
                ),
                gap="0.75rem",
                margin_top="1.25rem",
                width="100%",
            ),
            max_width="42rem",
        ),
        open=open,
        on_open_change=on_open_change,
    )
