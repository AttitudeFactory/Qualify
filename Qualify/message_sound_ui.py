"""The «new message» sound on screen (m-25192045, épica m-25192035 nivel 1).

Two pieces, both built from the design system (`card`, `signal_pill`, `section`, Radix
buttons) and both driven by the browser alone — no state var, no round trip:

- `message_sound_notice()` — in every page of the app shell. A small card, fixed at the
  bottom right (above a wizard's or decision's foot, so it never covers its buttons; on a
  phone at the top, so it never covers a chat's reply box), shown
  only while the sound is on and the browser has not yet allowed audio («Para oír cuando
  un cliente te escribe, activa el sonido.» + «Activar sonido» / «Ahora no», which only
  hides the card for this tab — muting lives in «Ajustes de chats»). Any tap on the page
  unlocks audio, so it usually disappears with the first touch. Not a live region: it is
  an invitation, not news, and it would be read on every page load.
  It also loads `assets/message-sound.js` once per document.
- `message_sound_settings()` — the section of «Ajustes de chats»: what the sound does,
  its state («Activado», «Silenciado», «Falta tu permiso»), «Probar sonido»,
  «Silenciar» / «Activar sonido».

What is visible is decided by CSS on the attributes the script keeps on `<html>`
(`data-chime-pref` on|off, `data-chime-audio` ready|locked|none, `data-chime-later`);
before the script runs
neither attribute exists and nothing here shows, so the prerendered page never flashes.
"""

from __future__ import annotations

import reflex as rx

from .message_sound_vm import (
    ENABLE_LABEL,
    ENABLE_SCRIPT,
    HINT_DEVICE,
    HINT_LOCKED,
    HINT_NONE,
    HINT_OFF,
    LATER_LABEL,
    LATER_SCRIPT,
    MUTE_LABEL,
    MUTE_SCRIPT,
    NOTICE_TEXT,
    SETTINGS_DESCRIPTION,
    SETTINGS_TITLE,
    STATUS_LOCKED,
    STATUS_NONE,
    STATUS_OFF,
    STATUS_READY,
    TEST_LABEL,
    TEST_SCRIPT,
)
from .ui import card, section, signal_pill
from .ui import tokens as T

SCRIPT_SRC = "/message-sound.js"
#: The phone's touch target (N12).
TARGET_MIN = "44px"

_ON = '[data-chime-pref="on"]'
_OFF = '[data-chime-pref="off"]'
_READY = '[data-chime-audio="ready"]'
_LOCKED = '[data-chime-audio="locked"]'
_NONE = '[data-chime-audio="none"]'
_SUPPORTED = ':not([data-chime-audio="none"])'
# A foot on screen: a wizard frame kept mounted but hidden (`.q-step-frame-off`) is not one.
_FOOT = ".q-step-slot:not(.q-step-frame-off *)"

CHIME_CSS = f"""
.q-chime-notice, .q-chime-if-ready, .q-chime-if-locked, .q-chime-if-off, .q-chime-if-none,
.q-chime-if-mute, .q-chime-if-enable, .q-chime-if-test {{ display: none; }}
html{_ON}{_LOCKED}:not([data-chime-later]) .q-chime-notice {{ display: flex; }}
html{_ON}{_READY} .q-chime-if-ready,
html{_ON}{_LOCKED} .q-chime-if-locked,
html{_OFF}{_SUPPORTED} .q-chime-if-off,
html{_NONE} .q-chime-if-none {{ display: flex; }}
html{_ON}{_SUPPORTED} .q-chime-if-mute,
html{_OFF}{_SUPPORTED} .q-chime-if-enable,
html{_ON}{_LOCKED} .q-chime-if-enable,
html{_READY} .q-chime-if-test,
html{_OFF}{_SUPPORTED} .q-chime-if-test {{ display: inline-flex; }}
.q-chime-notice {{
  position: fixed;
  right: 1.25rem;
  bottom: 1.25rem; /* a browser without dvh */
  /* Never above a short window's top: the card is about 7.4rem tall. Under some 330px of
     height a stacked foot and the card do not both fit, and the card stays reachable. */
  bottom: min(var(--q-chime-lift, 1.25rem), calc(100dvh - 8rem));
  max-width: 360px;
  z-index: 50;
}}
/* Floats over the page: the solid panel ground and the overlay elevation. */
.q-chime-notice .q-card {{
  background: var(--color-panel-solid);
  box-shadow: var(--q-elev-overlay);
}}
/* m-25463538: a step's or decision's foot owns the panel's bottom edge and the card covered
   its main button, so the card goes above it. 12.5rem clears the tallest stacked foot (narrow
   panel, long reason). Windows over 640px only, a phone lying on its side among them; narrower
   ones keep the card at the top. */
@media (min-width: 641px) {{
  body:has({_FOOT}) .q-chime-notice {{ --q-chime-lift: 12.5rem; }}
}}
/* A wide screen keeps the foot's buttons in one row; 8rem clears a two-line reason. */
@media (min-width: 1200px) {{
  body:has({_FOOT}) .q-chime-notice {{ --q-chime-lift: 8rem; }}
}}
/* Where the suggestions are a sheet (assets/qualify.css), its strip sits under the panel and
   pushes the foot higher. */
@media (min-width: 641px) and (max-width: 899.98px),
  (min-width: 900px) and (max-width: 1279.98px) and (hover: none) {{
  body:has(.q-work {_FOOT}) .q-chime-notice {{ --q-chime-lift: 16rem; }}
  /* Open, the sheet holds the foot well up: the corner is clear of it, and raised the card
     could land on it. */
  body:has(.q-work > .q-assist[data-sheet="true"]):has({_FOOT}) .q-chime-notice {{
    --q-chime-lift: 1.25rem;
  }}
}}
@media (max-width: 640px) {{
  .q-chime-notice {{
    left: var(--q-gap);
    right: var(--q-gap);
    max-width: none;
    /* At the top: the bottom belongs to the bar and to a chat's reply box. */
    bottom: auto;
    top: calc(var(--q-gap) + env(safe-area-inset-top, 0px));
  }}
}}
"""


def _after_hydration() -> rx.Var:
    # The rail's own guard (`ui.layout._after_hydration`): the script edits <html>
    # attributes, so it must not run before React has hydrated the prerendered page.
    from .ui.layout import _after_hydration as after_hydration

    return after_hydration()


def _when(css_class: str, *children: rx.Component) -> rx.Component:
    """A wrapper the CSS above shows or hides (no `display` prop of its own)."""
    return rx.el.span(*children, class_name=css_class, align_items="center", gap="0.5rem")


def _button(label: str, script: str, *, solid: bool = False) -> rx.Component:
    return rx.button(
        label,
        on_click=rx.call_script(script),
        variant="solid" if solid else "soft",
        size="2",
        min_height=TARGET_MIN,
        type="button",
    )


def message_sound_notice() -> rx.Component:
    """For `app_shell`: the script, its CSS and the «activa el sonido» card."""
    return rx.fragment(
        rx.el.style(CHIME_CSS),
        rx.cond(_after_hydration(), rx.el.script(src=SCRIPT_SRC, async_=True)),
        rx.el.div(
            card(
                rx.hstack(
                    rx.icon("bell-ring", size=T.ICON_MD, color=T.TEXT_MUTED, flex_shrink="0"),
                    rx.text(NOTICE_TEXT, size="2", color=T.TEXT_STRONG),
                    spacing="2",
                    align="center",
                    width="100%",
                ),
                rx.hstack(
                    _button(ENABLE_LABEL, ENABLE_SCRIPT, solid=True),
                    rx.button(
                        LATER_LABEL,
                        on_click=rx.call_script(LATER_SCRIPT),
                        variant="ghost",
                        color_scheme="gray",
                        size="2",
                        min_height=TARGET_MIN,
                        type="button",
                    ),
                    spacing="3",
                    align="center",
                    justify="end",
                    width="100%",
                    margin_top="0.5rem",
                ),
                padding="0.75rem 1rem",
            ),
            class_name="q-chime-notice",
        ),
    )


def message_sound_settings() -> rx.Component:
    """The «Sonido de mensajes nuevos» section of «Ajustes de chats»."""
    return section(
        SETTINGS_TITLE,
        card(
            rx.vstack(
                _when("q-chime-if-ready", signal_pill(STATUS_READY, "ok", size="2")),
                _when(
                    "q-chime-if-locked",
                    signal_pill(STATUS_LOCKED, "warn", size="2"),
                ),
                _when("q-chime-if-off", signal_pill(STATUS_OFF, "neutral", size="2")),
                _when("q-chime-if-none", signal_pill(STATUS_NONE, "neutral", size="2")),
                _when("q-chime-if-locked", rx.text(HINT_LOCKED, size="2", color=T.TEXT_MUTED)),
                _when("q-chime-if-off", rx.text(HINT_OFF, size="2", color=T.TEXT_MUTED)),
                _when("q-chime-if-none", rx.text(HINT_NONE, size="2", color=T.TEXT_MUTED)),
                rx.hstack(
                    _when("q-chime-if-enable", _button(ENABLE_LABEL, ENABLE_SCRIPT, solid=True)),
                    _when("q-chime-if-test", _button(TEST_LABEL, TEST_SCRIPT)),
                    _when("q-chime-if-mute", _button(MUTE_LABEL, MUTE_SCRIPT)),
                    spacing="3",
                    align="center",
                    wrap="wrap",
                ),
                rx.text(HINT_DEVICE, size="1", color=T.TEXT_MUTED),
                spacing="3",
                align_items="start",
                width="100%",
            ),
            padding="1rem",
        ),
        description=SETTINGS_DESCRIPTION,
    )


__all__ = ["CHIME_CSS", "SCRIPT_SRC", "message_sound_notice", "message_sound_settings"]
