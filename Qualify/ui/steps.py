"""The step frame (PASOS-2, m-24852241; docs/design-system.md §4.5, §10.19; rule N6b).

Every flow of more than one step shows, without scrolling, **where the owner is, how
much is left, how to go back and how to go on**. It is the anatomy of `drawer()` (fixed
head, scrolling body, fixed foot) taken to full-page wizards:

    app_shell(
        step_frame(
            ...the step's blocks...,
            head=step_head("¿Qué quieres decir?", step=S.n, total=S.m,
                           back_label="Tus publicaciones", back_href="/publicaciones"),
            foot=step_foot("Siguiente", step=S.n, on_primary=S.next,
                           on_back=S.back, on_later=S.later),
            step=S.n,
            direction=S.direction,
        )
    )

* **The head replaces `page_header`** while the wizard lasts (it is the same
  `.q-page-header` sheet, so no new glass): «‹ destino» (a link, or an event), «Paso N
  de M» with M counted over the visible steps (`steps_vm.step_position`), a 4 px
  accent bar, and the step's name as the page's one ``h1``.
* **The foot** is the bottom bar's opaque island (§4.4): «Atrás» (soft gray, never on
  step 1), the primary solid button (≥ 44 px, the caller's verb), «Seguir después»
  (ghost, the caller's handler: save and go to Inicio). On a phone (≤ 640 px) the
  bottom bar hides while a frame is mounted and the foot takes its slot — pure CSS
  (`.q-ground:has(.q-step-frame)` in assets/qualify.css), no Python state — and steps
  aside while a text field has the focus, like the bar. On a desktop it sticks to the
  panel's bottom edge.
* **Inside a `drawer`** only the counter and the bar move into the drawer's fixed
  header (``drawer(..., step=step_progress(n, m))``); ``step_foot(..., in_drawer=True)``
  goes in its ``footer``. The exit is the drawer's ✕ «Cerrar».
* **On a step change** the state returns ``go_to_step(path, n)`` (address + top +
  focus) or ``settle_step()`` (top + focus only, e.g. from ``on_load``). The body slides
  8 px in from the side the owner moves to (``direction``, `data-dir`), not at all under
  `prefers-reduced-motion`. The address recipe (`?paso=N`, «atrás» of the browser) is in
  `ui/steps_vm.py`.
"""

from __future__ import annotations

import json
from typing import Any, Literal

import reflex as rx

from . import tokens as T
from .primitives import (
    BodyWidth,
    _either,
    back_link,
    body_class,
    loading_spinner,
    theme_toggle,
)
from .steps_vm import (
    BACK_LABEL,
    DIR_BACK,
    DIR_NEXT,
    LATER_LABEL,
    shows_back,
    step_label,
    step_percent,
    step_url,
)

Scope = Literal["page", "drawer"]

# What scrolls and what takes the focus, per scope. The panel is the scroll container of
# every page (`app_shell`), never `window`; inside a drawer it is the drawer's body.
_SCROLLER: dict[str, str] = {"page": "main.q-panel", "drawer": ".q-drawer .q-drawer-body"}
_TITLE: dict[str, str] = {"page": "main.q-panel .q-step-title", "drawer": ".q-drawer .q-step-title"}


def _is_static(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------------------
# Head
# ---------------------------------------------------------------------------------------


COUNT_ID_PAGE = "q-step-count-page"
COUNT_ID_DRAWER = "q-step-count-drawer"
"""Ids of the «Paso N de M» text: the step's title points at it with `aria-describedby`,
so the screen reader reads name and position ONCE, when the focus lands on the title.
No live region on purpose — it would announce the step a second time."""


def _progress_parts(
    step: rx.Var[int] | int, total: rx.Var[int] | int, count_id: str
) -> tuple[rx.Component, rx.Component]:
    """(the «Paso N de M» text, the 4 px accent bar) — text and shape at once, never
    colour alone (P1). ``total`` is the count of VISIBLE steps (`steps_vm`)."""
    if _is_static(step) and _is_static(total):
        label: rx.Var | str = step_label(step, total)
        width: rx.Var | str = f"{step_percent(step, total)}%"
    else:
        label = f"Paso {step} de {total}"
        width = f"{(rx.Var.create(step) * 100 / rx.Var.create(total))}%"
    count = rx.text(
        label, size="2", weight="medium", color=T.TEXT_MUTED, class_name="q-step-count", id=count_id
    )
    bar = rx.box(
        rx.box(class_name="q-step-bar-fill", width=width),
        class_name="q-step-bar",
        role="progressbar",
        aria_label="Avance",
        aria_valuemin=1,
        aria_valuemax=total,
        aria_valuenow=step,
        aria_valuetext=label,
        width="100%",
    )
    return count, bar


def step_progress(
    step: rx.Var[int] | int,
    total: rx.Var[int] | int,
    *,
    count_id: str | rx.Var[str] = COUNT_ID_DRAWER,
) -> rx.Component:
    """«Paso N de M» over its full-width bar, for a drawer's fixed header
    (``drawer(..., step=step_progress(n, m))``), whose title it describes."""
    count, bar = _progress_parts(step, total, count_id)
    return rx.vstack(
        count, bar, spacing="1", align_items="end", width="100%", class_name="q-step-progress"
    )


def step_head(
    title: str | rx.Var,
    *,
    step: rx.Var[int] | int,
    total: rx.Var[int] | int,
    back_label: str | rx.Var,
    back_href: str | rx.Var | None = None,
    on_exit: Any | None = None,
    below: rx.Component | None = None,
    show_progress: bool | rx.Var[bool] = True,
    tools: rx.Component | None = None,
) -> rx.Component:
    """The frame's fixed head, in place of `page_header`: «‹ ``back_label``» (to
    ``back_href``, or the ``on_exit`` event when leaving needs a handler — on every
    step, it is the way out), «Paso ``step`` de ``total``» with its bar, the light/dark
    toggle `page_header` carries too (`theme_toggle`, closing the first row), and ``title``
    — the step's name in the owner's words — as the page's one ``h1``. ``below`` is an
    optional desktop-only extra under the title (a `stepper()` when the steps can be
    walked out of order); on a phone the bar replaces it. ``tools`` sits before the
    counter: `assistant_toggle()` when the screen has an `assistant_panel` (§11.4)."""
    if (back_href is None) == (on_exit is None):
        raise ValueError("step_head needs exactly one of back_href or on_exit")
    count, bar = _progress_parts(step, total, COUNT_ID_PAGE)
    if show_progress is False:
        count, bar = rx.fragment(), rx.fragment()
    elif show_progress is not True:
        count, bar = rx.cond(show_progress, count), rx.cond(show_progress, bar)
    return rx.vstack(
        # «‹ destino» and «Paso N de M» share a row; the bar gets a line of its own, so
        # a long destination never squeezes it (§4.5 mockup).
        # The light/dark toggle closes the row, after the counter (m-25078650): the same
        # ghost control `page_header` carries, so a step-by-step screen never loses it.
        rx.hstack(
            back_link(back_label, href=back_href, on_click=on_exit),
            rx.hstack(
                *([tools] if tools is not None else []),
                count,
                theme_toggle(),
                align="center",
                spacing="2",
                class_name="q-step-head-end",
            ),
            align="center",
            justify="between",
            spacing="3",
            width="100%",
        ),
        bar,
        rx.heading(
            title,
            as_="h1",
            size="6",
            # Focusable by script only: a step change moves the focus here, so a screen
            # reader announces the new step with its position (§8).
            tab_index=-1,
            custom_attrs={"aria-describedby": COUNT_ID_PAGE},
            class_name="q-step-title",
        ),
        *([rx.box(below, class_name="q-step-head-below", width="100%")] if below else []),
        spacing="2",
        width="100%",
        padding=T.PAD_HEADER,
        align_items="start",
        # Same sticky sheet as the page header it replaces (`.q-page-header`).
        class_name="q-page-header q-step-head",
    )


# ---------------------------------------------------------------------------------------
# Foot
# ---------------------------------------------------------------------------------------


REASON_ID_PAGE = "q-step-reason-page"
REASON_ID_DRAWER = "q-step-reason-drawer"
"""Ids of the reason why the primary is off; the button points at it with
`aria-describedby`. Two, because a drawer's foot can sit over a page's."""


def reason_region(
    reason: str | rx.Var, *, reason_id: str, class_name: str = "q-step-reason"
) -> rx.Component:
    """Why the primary is off, as a polite live region. It only announces when it is
    already there before its text changes: render it always, with "" when there is
    nothing to say (`:empty` in assets/qualify.css takes it out of the layout)."""
    return rx.text(
        reason,
        size="1",
        color=T.TEXT_MUTED,
        class_name=class_name,
        id=reason_id,
        role="status",
        aria_live="polite",
    )


def _back_button(label: str | rx.Var, on_click: Any, **props: Any) -> rx.Component:
    return rx.button(
        label,
        variant="soft",
        color_scheme="gray",
        size="3",
        on_click=on_click,
        **props,
    )


def step_back_button(on_click: Any, label: str | rx.Var = BACK_LABEL, **props: Any) -> rx.Component:
    """The foot's «Atrás», for a step that draws its own row of buttons."""
    props.setdefault("min_height", T.TAP)
    props.setdefault("type", "button")
    props["class_name"] = f"q-step-back {props.get('class_name', '')}".strip()
    return _back_button(label, on_click, **props)


def _step_slot(island: rx.Component) -> rx.Component:
    """Where a page's foot is pinned, with `assets/step-focus.js`, which keeps the focused
    control clear of the foot and the head (m-25463539). React moves an async script to
    <head>, once; it goes after the island, which stays the slot's first child."""
    script = rx.el.script(src="/step-focus.js", async_=True)
    return rx.box(island, script, class_name="q-step-slot", width="100%")


def step_foot(
    primary_label: str | rx.Var | None,
    *,
    step: rx.Var[int] | int,
    on_primary: Any,
    on_back: Any | None = None,
    on_later: Any | None = None,
    primary_disabled: rx.Var[bool] | bool = False,
    primary_loading: rx.Var[bool] | bool = False,
    primary_busy: rx.Var[bool] | None = None,
    primary_variant: str | rx.Var[str] | None = None,
    reason: str | rx.Var | None = None,
    in_drawer: bool = False,
    class_name: str = "",
    phone_later: tuple[str, Any] | None = None,
    primary_icon: str | None = None,
    back_label: str | rx.Var = BACK_LABEL,
    back_disabled: rx.Var[bool] | bool = False,
    above: rx.Component | None = None,
    secondary: tuple[str | rx.Var, Any] | None = None,
    primary_props: dict[str, Any] | None = None,
) -> rx.Component:
    """The frame's fixed foot. «Atrás» (``on_back``: back one step, keeping what was
    written) is never rendered on step 1. The primary button carries the caller's verb
    («Siguiente»; on the last step who acts and what happens, N13). ``reason`` is why
    the step is not valid yet, read next to the button (§5.8) and announced
    (`reason_region`, the button's `aria-describedby`) — pass "" when it is, and always
    pass it with ``primary_disabled``. A Var keeps the region mounted while its text is
    empty; None or a static "" renders none. «Seguir después» (``on_later``: save and go
    to Inicio, N2) is a ghost button. ``in_drawer`` renders it for a drawer's ``footer``
    (the drawer's foot is already fixed) instead of the page's island.

    ``primary_label=None`` leaves the primary out, for a step whose way forward is in
    its body (Tu marca's «Tus redes»: the network buttons read the profile and move
    on); a step that can go on but is not valid yet keeps it, disabled, with
    ``reason``.

    ``primary_busy`` is work in progress the primary started (creating a piece, §5.4):
    while it is true the button keeps its text — the caller's label says what is
    happening («Creando tu publicación…») — shows the kit's ring
    (`loading_spinner("sm")`) before it and cannot be pressed again; «Atrás» hides
    meanwhile, and the button keeps its accent (it is working, not invalid). Radix's own
    ``loading`` (``primary_loading``) hides the text, so it is for short waits only;
    «Atrás» stays in place, disabled.

    ``primary_variant`` turns the primary quiet (``"soft"``) while the next thing to do
    is a filled button in the step's body; None leaves it filled.

    On a phone, a foot without «Atrás» keeps the same margin on both sides of the main
    button.

    ``phone_later`` (label, event): on a phone, the step's second action takes the place of
    «Seguir después», which stays on a desktop. The caller's copy of that action in the body
    carries ``q-step-wide`` (hidden on a phone); leaving is the head's «‹ destino».

    ``primary_icon`` is a lucide name before the primary's text. ``back_label`` and
    ``back_disabled`` (on top of ``primary_loading``) are «Atrás»'s. ``above`` goes over
    the row of buttons, as wide as the foot (a callout). ``secondary`` (label, event) is
    the step's other action, a soft button before the primary. ``primary_props`` are extra
    attributes of the primary (``aria_busy``); what the foot decides is not one of them."""
    extra = dict(primary_props or {})
    owned = {"disabled", "aria_disabled", "loading", "aria_describedby"}
    if primary_busy is not None:
        owned.add("aria_busy")
    if owned & extra.keys():
        raise ValueError(f"step_foot: primary_props cannot set {sorted(owned & extra.keys())}")
    reason_id = REASON_ID_DRAWER if in_drawer else REASON_ID_PAGE
    has_reason = isinstance(reason, rx.Var) or bool(reason)
    described = {"aria_describedby": reason_id} if has_reason else {}
    look = {} if primary_variant is None else {"variant": primary_variant}
    back_button = _back_button(
        back_label,
        on_back,
        disabled=_either(primary_loading, back_disabled),
        class_name="q-step-back",
    )
    if on_back is None:
        back: rx.Component | None = None
    elif _is_static(step):
        back = back_button if shows_back(step) else None
    else:
        back = rx.cond(step > 1, back_button)
    if back is not None and primary_busy is not None:
        # while the work runs there is no step to go back to: the result shows on its own
        # (UX review m-24971284), and the primary takes the whole row on a phone
        back = rx.cond(primary_busy, rx.fragment(), back)
    # Radix: an explicit `disabled` wins over `loading`, so what is saving must also be
    # disabled here or it could be pressed again
    if primary_loading is False:
        off = primary_disabled
    elif primary_disabled is False:
        off = primary_loading
    else:
        off = primary_disabled | primary_loading
    glyph = [] if primary_icon is None else [rx.icon(primary_icon, size=T.ICON_SM)]
    primary = (
        None
        if primary_label is None
        else rx.button(
            *glyph,
            primary_label,
            size="3",
            on_click=on_primary,
            disabled=off,
            aria_disabled=off,
            loading=primary_loading,
            class_name="q-step-primary",
            **described,
            **look,
            **extra,
        )
        if primary_busy is None
        else rx.button(
            rx.cond(primary_busy, loading_spinner("sm")),
            *([rx.cond(~primary_busy, glyph[0])] if glyph else []),
            primary_label,
            size="3",
            on_click=on_primary,
            disabled=primary_busy | off,
            aria_disabled=primary_busy | off,
            aria_busy=primary_busy,
            loading=~primary_busy & primary_loading,
            class_name="q-step-primary",
            **described,
            **look,
            **extra,
        )
    )

    def quiet(label: str, on_click: Any, only: str, **props: Any) -> rx.Component:
        return rx.button(
            label,
            variant="ghost",
            color_scheme="gray",
            size="2",
            on_click=on_click,
            class_name=f"q-step-later {only}".strip(),
            **props,
        )

    later = []
    if on_later is not None:
        later.append(quiet(LATER_LABEL, on_later, "q-step-wide" if phone_later else ""))
    if phone_later is not None:
        later.append(quiet(*phone_later, "q-step-phone", disabled=primary_loading))
    cells: list[rx.Component] = []
    if above is not None:
        cells.append(rx.box(above, class_name="q-step-above", width="100%"))
    if back is not None:
        cells.append(back)
    if has_reason:
        cells.append(reason_region(reason, reason_id=reason_id))
    cells.extend(later)
    if secondary is not None:
        label, on_secondary = secondary
        busy = primary_loading if primary_busy is None else _either(primary_busy, primary_loading)
        cells.append(
            rx.button(
                label,
                variant="soft",
                color_scheme="gray",
                size="3",
                min_height=T.TAP,
                type="button",
                on_click=on_secondary,
                disabled=busy,
                class_name="q-step-secondary",
            )
        )
    if primary is not None:
        cells.append(primary)
    island = rx.box(
        *cells,
        class_name=" ".join(
            ["q-step-foot", *(["q-step-foot--drawer"] if in_drawer else []), *class_name.split()]
        ),
        width="100%",
    )
    if in_drawer:
        return island
    # The slot carries the position (sticky on a desktop, fixed on a phone); the island
    # inside carries the bottom bar's material.
    return _step_slot(island)


def decision_foot(
    primary: rx.Component,
    *actions: rx.Component,
    reason: str | rx.Var = "",
    in_flow: bool = False,
) -> rx.Component:
    """The foot of a screen that asks for one decision (§4.5, §11.12-h): the step foot's
    island and reason region, with ``primary`` (give it ``q-step-primary``, and
    ``aria_describedby=REASON_ID_PAGE``) at full width over the quiet ``actions`` on a
    phone, and on a desktop one row with the ``actions`` first and ``primary`` at the right
    end. DOM and tab order are always ``primary``, then ``actions``. On a phone it takes the
    bottom bar's place (assets/qualify.css). ``reason`` is one line over the buttons: why
    ``primary`` is off, or what approving will use; "" when there is nothing to say.
    ``in_flow`` leaves it where it is written (the `/design` sample). Mount it after
    `page_body`, so it sticks to the panel's bottom edge."""
    island = rx.box(
        reason_region(reason, reason_id=REASON_ID_PAGE),
        primary,
        rx.box(*actions, class_name="q-decision-actions"),
        class_name="q-step-foot q-decision-foot",
        width="100%",
    )
    if in_flow:
        return island
    return _step_slot(island)


# ---------------------------------------------------------------------------------------
# Frame
# ---------------------------------------------------------------------------------------


def step_frame(
    *children: rx.Component,
    head: rx.Component,
    foot: rx.Component,
    step: rx.Var[int] | int,
    direction: rx.Var[str] | str = DIR_NEXT,
    on_pop: Any | None = None,
    on_enter: Any | None = None,
    on_leave: Any | None = None,
    spacing: str = "4",
    width: BodyWidth = "full",
) -> rx.Component:
    """A full-page wizard: ``head`` (`step_head`) fixed on top, the step's ``children``
    in the body that scrolls, ``foot`` (`step_foot`) fixed at the bottom. Goes straight
    into `app_shell`, in place of `page_header` + `page_body`. The body is keyed by
    ``step``, so each step mounts fresh and plays its entrance in ``direction``.

    ``on_pop`` is the handler that reads ``?paso=`` back (usually the same one the
    route's ``on_load`` runs). It is needed because `history.pushState` is invisible to
    React Router: «atrás» onto the entry the router last saw changes nothing it can
    detect, so ``on_load`` does not run (measured 2026-10-25 on `/design/pasos`). The
    frame renders a hidden trigger for it and `step_settle_script` installs, once per
    tab, a `popstate` listener that presses it. The handler must be idempotent: when the
    router does notice the change, ``on_load`` runs too.

    ``on_enter`` runs when the frame mounts. Pair it with ``on_leave`` when clearing
    readiness on unmount: route ``on_load`` alone cannot restore readiness after an
    effect replay or a remount within the same route. Both handlers must be idempotent.
    ``on_leave`` runs when the frame unmounts: the place to clear readiness.

    ``width="read"`` puts the body in the reading column (§12.8) and ends the desktop
    foot at its right edge; it also takes a Var holding "full" or "read"."""
    body = rx.vstack(
        *children,
        width="100%",
        max_width=T.CONTENT_MAX,
        spacing=spacing,
        align_items="start",
        padding=T.PAD_BODY,
        flex="1 0 auto",
        key=step,
        custom_attrs={"data-dir": direction},
        # `q-page-body`: the shell's phone rule reserves the foot's height at its end.
        class_name=body_class("q-step-body q-page-body", width),
    )
    pop = (
        [
            rx.el.button(
                on_click=on_pop,
                type="button",
                class_name="q-step-pop",
                hidden=True,
                tab_index=-1,
                aria_hidden="true",
            )
        ]
        if on_pop is not None
        else []
    )
    return rx.box(
        head,
        body,
        foot,
        *pop,
        class_name="q-step-frame",
        width="100%",
        flex="1 0 auto",
        display="flex",
        flex_direction="column",
        **({"on_mount": on_enter} if on_enter is not None else {}),
        **({"on_unmount": on_leave} if on_leave is not None else {}),
    )


# ---------------------------------------------------------------------------------------
# Step change
# ---------------------------------------------------------------------------------------


def step_settle_script(scope: Scope = "page") -> str:
    """JS run after a step change: the scroll container back to the top (the panel,
    never `window` — H3) and the focus on the new step's title. Two animation frames
    let React paint the new step first."""
    scroller = json.dumps(_SCROLLER[scope])
    title = json.dumps(_TITLE[scope])
    return (
        # Once per tab: on «atrás»/«adelante», press the frame's hidden `on_pop` trigger
        # (see `step_frame`); a page without a frame has no trigger, so nothing happens.
        "if (!window.__qStepPop) { window.__qStepPop = true;"
        " window.addEventListener('popstate', () => window.setTimeout(() =>"
        " document.querySelector('.q-step-frame > .q-step-pop')?.click(), 0)); }"
        "window.requestAnimationFrame(() => window.requestAnimationFrame(() => {"
        f"const box = document.querySelector({scroller}); if (box) box.scrollTo({{top: 0}});"
        f"const h = document.querySelector({title}); if (h) h.focus({{preventScroll: true}});"
        "}));"
    )


#: Installed once per tab: how a step change writes the address (PASOS-4 UX review).
#: Forward → ``pushState``, remembering in ``history.state.qPrevPaso`` the step it
#: came from. «Atrás» → ``history.back()`` when the entry below IS that step, else
#: ``replaceState``: so «Atrás» never stacks entries, and after «Atrás» to step 1 the
#: browser's «atrás» leaves for where the owner came from — never to a later step. No
#: ``paso`` yet (the route's first write) → ``replaceState``; the same step (the
#: browser's «atrás» put it there) → nothing.
_STEP_GO_JS = (
    "if (!window.__qStepGo) window.__qStepGo = (target, back) => {"
    " const cur = new URL(window.location.href).searchParams.get('paso');"
    " const to = new URL(target, window.location.href);"
    " const n = to.searchParams.get('paso');"
    " const st = window.history.state || {}; const url = to.pathname + to.search + to.hash;"
    " const here = new URL(window.location.href);"
    " if (here.pathname.replace(/\\/$/, '') === to.pathname.replace(/\\/$/, '')"
    " && here.search === to.search && here.hash === to.hash) return;"
    " if (cur === null) { window.history.replaceState(st, '', url); return; }"
    " if (back) { if (st.qPrevPaso === n) {"
    " const pendingTarget = to.pathname.replace(/\\/$/, '') + to.search + to.hash;"
    " if (window.__qStepBackTarget === pendingTarget) return;"
    " window.__qStepBackTarget = pendingTarget;"
    " window.addEventListener('popstate', () => { window.__qStepBackTarget = null; }, {once:true});"
    " window.history.back(); } else window.history.replaceState(st, '', url); return; }"
    " window.history.pushState({ ...st, qPrevPaso: cur }, '', url); };"
)


def step_address_script(target: str, back: bool | str = False) -> str:
    """JS that moves the address to ``target`` (a JS expression for a URL with
    ``?paso=``) by the rule of `_STEP_GO_JS`. ``back`` is a bool, or a JS expression."""
    flag = ("true" if back else "false") if isinstance(back, bool) else back
    return _STEP_GO_JS + f"window.__qStepGo({target}, {flag});"


def step_sync_script(step: rx.Var[int] | int, direction: rx.Var[str] | str = DIR_NEXT) -> str:
    """JS that writes ``?paso=<step>`` for the step on screen (`step_address_script`;
    ``direction`` "back" is «Atrás»), then `step_settle_script`. Other parameters stay."""
    n = str(step) if _is_static(step) else f"{step}"
    if isinstance(direction, str):
        back: bool | str = direction == DIR_BACK
    else:
        # the Var's VALUE lands in the JS source, so it is quoted here ("next"/"back")
        back = f"('{direction}' === {json.dumps(DIR_BACK)})"
    target = (
        "(() => { const u = new URL(window.location.href);"
        f" u.searchParams.set('paso', String({n})); return u.href; }})()"
    )
    return step_address_script(target, back) + step_settle_script("page")


_STEP_SYNC_DOM_JS = (
    _STEP_GO_JS
    + r"""
(() => {
 if (!window.__qStepSync) {
  let pending = false;
  window.__qStepSync = () => {
   if (pending) return;
   pending = true;
   window.requestAnimationFrame(() => {
    pending = false;
    const mark = document.querySelector('main.q-panel .q-step-sync');
    if (!mark) return;
    const u = new URL(window.location.href);
    const n = String(Math.max(1, Number(mark.dataset.step) || 1));
    const entry = window.__qStepEntry;
    if (entry && u.pathname.replace(/\/$/, '') === entry.path) {
     if (String(mark.dataset.entry) !== String(entry.epoch)) return;
     u.searchParams.set('paso', String(entry.step));
     window.history.replaceState(window.history.state, '', u.pathname + u.search + u.hash);
     window.__qStepBoot = true; delete window.__qStepBootTarget; delete window.__qStepEntry;
    }

    if (!window.__qStepBoot) {
     window.__qStepBoot = true;
     // A cold document may briefly render the previous visit's server state.
     // Entry clears readiness, restores the requested step and remounts this marker.
     const requested = u.searchParams.get('paso');
     if (requested && requested !== n) { window.__qStepBootTarget = requested; return; }
    }
    u.searchParams.set('paso', n);
    if (window.__qStepBootTarget) {
     delete window.__qStepBootTarget;
     window.history.replaceState(window.history.state, '', u.pathname + u.search + u.hash);
    } else window.__qStepGo(u.href, mark.dataset.direction === 'back');
"""
    + step_settle_script("page")
    + r"""
   });
  };
  const carries = node => node?.nodeType === 1 &&
   (node.matches('.q-step-sync') || node.querySelector('.q-step-sync'));
  new MutationObserver(records => {
   if (records.some(record => record.type === 'attributes'
      ? record.target.matches('.q-step-sync')
      : [...record.addedNodes, ...record.removedNodes].some(carries))) window.__qStepSync();
  }).observe(document.body, {subtree: true, childList: true, attributes: true,
    attributeFilter: ['data-step', 'data-direction', 'data-entry']});
 }
 window.__qStepSync();
})();
"""
)


def step_entry_script(path: str, step: int, epoch: int, requested: str | None) -> str:
    """ACK a guarded entry only when its corresponding DOM epoch has painted."""
    payload = json.dumps({"path": path.rstrip("/"), "step": step, "epoch": epoch})
    return (
        "(() => { const u=new URL(window.location.href);"
        f" if (u.pathname.replace(/\\/$/, '') !== {json.dumps(path.rstrip('/'))}"
        f" || u.searchParams.get('paso') !== {json.dumps(requested)}) return;"
        f" window.__qStepEntry={payload}; window.__qStepSync?.(); }})();"
    )


def step_sync(
    step: rx.Var[int], direction: rx.Var[str] | str = DIR_NEXT, *, epoch: int | rx.Var[int] = 0
) -> rx.Component:
    """Observe marker data changes: Reflex can memoize the effect outside the DOM key."""
    return rx.box(
        key=step,
        custom_attrs={"data-step": step, "data-direction": direction, "data-entry": epoch},
        on_mount=rx.call_script(_STEP_SYNC_DOM_JS),
        display="none",
        class_name="q-step-sync",
    )


def settle_step(scope: Scope = "page") -> rx.event.EventSpec:
    """Event a handler returns after showing another step without a new address (from
    ``on_load`` when «atrás» brought the owner back, or inside a drawer)."""
    return rx.call_script(step_settle_script(scope))


def focus_drawer_title() -> rx.event.EventSpec:
    """`drawer(on_open_auto_focus=…)`: the focus opens on the panel's title, not on «Cerrar».
    What had it is kept for `focus_drawer_opener`."""
    return rx.call_script(
        "window.qDrawerOpener = document.activeElement;"
        "document.querySelector('.q-drawer[data-state=open] .q-drawer-head h2')"
        "?.focus({preventScroll:true});"
    ).prevent_default


def focus_drawer_opener() -> rx.event.EventSpec:
    """`drawer(on_close_auto_focus=…)`: the focus goes back to what opened the panel. Radix
    only does it for its own trigger, which a controlled drawer does not have. Never while
    another panel is open, nor when the focus is already somewhere."""
    return rx.call_script(
        "var o = window.qDrawerOpener, a = document.activeElement;"
        "if (o && o.isConnected && o !== document.body && (!a || a === document.body)"
        " && !document.querySelector('.q-drawer[data-state=open]')) { o.focus(); }"
    ).prevent_default


def go_to_step(
    path: str, n: int, scope: Scope = "page", *, back: bool = False, **params: str
) -> rx.event.EventSpec:
    """Event a handler returns after moving to step ``n``: writes ``path?…&paso=n``
    (forward: a new history entry, so the browser's «atrás» goes back one step;
    ``back=True`` for «Atrás»: back through that entry instead of stacking one —
    `step_address_script`), then `settle_step`. ``params`` are kept before ``paso``
    (`volver=…`)."""
    target = json.dumps(step_url(path, n, **params))
    script = step_address_script(target, back) + step_settle_script(scope)
    return rx.call_script(script)
