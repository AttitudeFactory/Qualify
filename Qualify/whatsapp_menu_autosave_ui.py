"""What the owner sees of the autosave of the menu editor: one line, always in the same place."""

from __future__ import annotations

import reflex as rx

from .ui import tokens as T
from .whatsapp_menu_draft_vm import (
    CHOOSE_BUTTON,
    NOTE_BACK,
    NOTE_CHOOSE,
    NOTE_FAILED,
    NOTE_SAVED,
    RETRY,
)
from .whatsapp_menu_state import WhatsAppMenuState as S

#: «No pudimos guardar…» beside its button on a 360 px phone.
_THREE_LINES = "calc(3 * var(--line-height-2))"

_TOLD = (S.save_note == NOTE_FAILED) | (S.save_note == NOTE_CHOOSE)

# A field sends its text a moment after the last key, or on leaving it: when the page goes to the
# background or closes, this tells it that it was left, without taking the focus away.
_LAST_LETTERS_ARM = """
(() => {
  if (window.qMenuLastLetters) return;
  const send = () => {
    const field = document.activeElement;
    if (field && field.matches('input, textarea'))
      field.dispatchEvent(new FocusEvent('focusout', {bubbles: true}));
  };
  const hidden = () => { if (document.visibilityState === 'hidden') send(); };
  document.addEventListener('visibilitychange', hidden);
  send.stop = () => document.removeEventListener('visibilitychange', hidden);
  window.qMenuLastLetters = send;
})()
"""
_LAST_LETTERS_DISARM = """
(() => {
  if (!window.qMenuLastLetters) return;
  window.qMenuLastLetters.stop();
  delete window.qMenuLastLetters;
})()
"""
#: In the head (`Qualify.py`): on closing, `window` calls its listeners in the order they came, and
#: Reflex's hang up its connection. These come first, and do nothing outside the menu editor.
LAST_LETTERS_HEAD = """
(() => {
  const leave = () => { if (window.qMenuLastLetters) window.qMenuLastLetters(); };
  window.addEventListener('beforeunload', leave);
  window.addEventListener('pagehide', leave);
})()
"""


def last_letters() -> rx.Component:
    return rx.box(
        display="none",
        on_mount=rx.call_script(_LAST_LETTERS_ARM),
        on_unmount=rx.call_script(_LAST_LETTERS_DISARM),
    )


def _button(label: str, on_click: rx.event.EventType) -> rx.Component:
    return rx.button(label, on_click=on_click, variant="soft", size="2", min_height=T.TAP)


def save_line() -> rx.Component:
    """Its height is there from the start. Only what needs the owner is read aloud: a «Guardado»
    after every pause would talk over them."""
    return rx.cond(
        S.autosave_on | (S.save_note != ""),
        rx.hstack(
            rx.box(
                rx.cond(
                    _TOLD,
                    rx.text(S.save_text, size="2", color=T.tone_color("error", 11)),
                    rx.fragment(),
                ),
                custom_attrs={"role": "alert"},
                margin_right=rx.cond(_TOLD, "0", "calc(-1 * var(--space-3))"),
            ),
            rx.cond(
                _TOLD | (S.save_text == ""),
                rx.fragment(),
                rx.hstack(
                    rx.cond(
                        (S.save_note == NOTE_SAVED) | (S.save_note == NOTE_BACK),
                        rx.icon("check", size=T.ICON_SM, aria_hidden="true", flex_shrink="0"),
                        rx.fragment(),
                    ),
                    rx.text(S.save_text, size="2"),
                    color=T.TEXT_MUTED,
                    spacing="2",
                    align="center",
                ),
            ),
            rx.match(
                S.save_note,
                (NOTE_FAILED, _button(RETRY, S.retry_draft)),
                (NOTE_CHOOSE, _button(CHOOSE_BUTTON, S.go_choose)),
                rx.fragment(),
            ),
            class_name="q-menu-save-line",
            custom_attrs={"data-note": S.save_note},
            align="center",
            spacing="3",
            width="100%",
            min_height=rx.breakpoints(initial=_THREE_LINES, sm=T.TAP),
        ),
        rx.fragment(),
    )
