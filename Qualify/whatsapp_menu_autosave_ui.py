"""What the owner sees of the autosave of the menu editor: one line, always in the same place."""

from __future__ import annotations

from typing import Any

import reflex as rx

from .ui import loading_spinner
from .ui import tokens as T
from .whatsapp_menu_draft_vm import (
    CHOOSE_BUTTON,
    MANUAL_BUTTON,
    NOTE_BACK,
    NOTE_CHOOSE,
    NOTE_FAILED,
    NOTE_MANUAL,
    NOTE_SAVED,
    RETRY,
    RETRY_DONE,
    RETRY_GOING,
)
from .whatsapp_menu_state import WhatsAppMenuState as S

#: «No pudimos guardar…» beside its button on a 360 px phone.
_THREE_LINES = "calc(3 * var(--line-height-2))"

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
# What needs the owner stays in sight under the page's header (`.q-menu-save-line` in
# `assets/qualify.css`) once its place is scrolled past, except over the field being typed in.
_PIN_ARM = """
(() => {
  if (window.qMenuLinePin) return;
  let asked = 0;
  const place = () => {
    asked = 0;
    const field = document.activeElement?.closest('input, textarea')?.getBoundingClientRect();
    document.querySelectorAll('.q-menu-save-line').forEach((line) => {
      const before = line.previousElementSibling;
      let box = line.parentElement;
      while (box && !/auto|scroll/.test(getComputedStyle(box).overflowY)) box = box.parentElement;
      const stuck = before && getComputedStyle(before).position === 'sticky';
      const head = stuck ? before.offsetHeight
        : parseFloat(getComputedStyle(line).getPropertyValue('--q-sticky-header-height')) || 0;
      const top = Math.max(0, box ? box.getBoundingClientRect().top : 0) + head;
      const home = before ? before.getBoundingClientRect().bottom
        : line.parentElement.getBoundingClientRect().top;
      const over = field && field.top < top + line.offsetHeight && field.bottom > top;
      line.style.top = head + 'px';
      line.toggleAttribute('data-pinned', !over && home < top + (stuck ? 1 : 0));
    });
  };
  const ask = () => { asked = asked || requestAnimationFrame(place); };
  const on = ['scroll', 'focusin', 'focusout', 'input'];
  on.forEach((type) => document.addEventListener(type, ask, {capture: true, passive: true}));
  window.addEventListener('resize', ask);
  ask.stop = () => {
    on.forEach((type) => document.removeEventListener(type, ask, {capture: true}));
    window.removeEventListener('resize', ask);
  };
  window.qMenuLinePin = ask;
  ask();
})()
"""
_PIN_DISARM = """
(() => {
  if (!window.qMenuLinePin) return;
  window.qMenuLinePin.stop();
  delete window.qMenuLinePin;
})()
"""
_PIN_NOW = "window.qMenuLinePin && window.qMenuLinePin()"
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
        on_mount=[rx.call_script(_LAST_LETTERS_ARM), rx.call_script(_PIN_ARM)],
        on_unmount=[rx.call_script(_LAST_LETTERS_DISARM), rx.call_script(_PIN_DISARM)],
    )


def _button(*label: str | rx.Component, on_click: rx.event.EventType, **props: Any) -> rx.Component:
    look = {"variant": "soft", "size": "2", "min_height": T.TAP}
    return rx.button(*label, on_click=on_click, **look, **props)


def _quiet() -> rx.Component:
    return rx.hstack(
        rx.cond(
            (S.save_note == NOTE_SAVED) | (S.save_note == NOTE_BACK),
            rx.icon("check", size=T.ICON_SM, aria_hidden="true", flex_shrink="0"),
            rx.fragment(),
        ),
        rx.text(S.save_text, size="2"),
        color=T.TEXT_MUTED,
        spacing="2",
        align="center",
    )


def save_line() -> rx.Component:
    """Its height is there from the start. Read aloud: a failure, and the «Guardado» that
    «Reintentar» got; after every pause it would talk over the owner. What to choose is read
    from its card. «Reintentar» stays while it works, so it is never `disabled`: the focus
    would be lost."""
    failed, choose = S.save_note == NOTE_FAILED, S.save_note == NOTE_CHOOSE
    going, done = S.retry_step == RETRY_GOING, S.retry_step == RETRY_DONE
    warning = rx.text(S.save_text, size="2", color=T.tone_color("error", 11))
    return rx.cond(
        S.autosave_on | (S.save_note != ""),
        rx.hstack(
            rx.box(
                rx.box(rx.cond(failed, warning, rx.fragment()), custom_attrs={"role": "alert"}),
                rx.box(rx.cond(done, _quiet(), rx.fragment()), custom_attrs={"role": "status"}),
                margin_right=rx.cond(failed | done, "0", "calc(-1 * var(--space-3))"),
            ),
            rx.cond(
                choose,
                warning,
                rx.cond(failed | done | (S.save_text == ""), rx.fragment(), _quiet()),
            ),
            rx.cond(
                failed | going,
                _button(
                    rx.cond(going, loading_spinner("sm", decorative=True), rx.fragment()),
                    RETRY,
                    on_click=S.retry_draft,
                ),
                rx.fragment(),
            ),
            rx.cond(choose, _button(CHOOSE_BUTTON, on_click=S.go_choose), rx.fragment()),
            # A version: the draft that could not be read is never written over.
            rx.cond(
                S.save_note == NOTE_MANUAL,
                _button(
                    MANUAL_BUTTON,
                    on_click=S.save_current_version,
                    disabled=~S.can_save | S.publishing,
                    loading=S.saving & ~S.publishing,
                ),
                rx.fragment(),
            ),
            rx.cond(
                failed | choose,
                rx.box(display="none", on_mount=rx.call_script(_PIN_NOW)),
                rx.fragment(),
            ),
            class_name="q-menu-save-line",
            # while it is being retried its button stays in sight
            custom_attrs={"data-note": rx.cond(going, NOTE_FAILED, S.save_note)},
            align="center",
            spacing="3",
            width="100%",
            min_height=rx.breakpoints(initial=_THREE_LINES, sm=T.TAP),
        ),
        rx.fragment(),
    )
