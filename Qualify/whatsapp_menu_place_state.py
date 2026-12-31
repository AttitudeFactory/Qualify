"""Where the test conversation is, on the map of the menu (m-25434837). Part of
`WhatsAppMenuState`. The step comes from the engine (`step_with_place`), never from the messages,
and nothing here chooses a step, moves the focus or sends anything.

It is of the menu the preview is testing: with `preview_stale` there is no place to point at. If
the change is undone the same place is true again; it comes back without being told, because it is
no new answer."""

from __future__ import annotations

from time import time
from typing import Any, Final

import reflex as rx
from qualify_api.whatsapp.menus.engine import MenuPlace

from .whatsapp_menu_map_state import (
    OPEN_PREVIEW_ID,
    ORIGIN_GUIDED,
    ORIGIN_LIST,
    PANEL_EDIT,
    PANEL_PREVIEW,
    STEP_PANEL_ID,
    STEPS_CARD_ID,
    _after_paint,
)
from .whatsapp_menu_vm import PREVIEW_PAUSED, node_labels
from .whatsapp_order_form_vm import ASKED_BEFORE_PERSON

PREVIEW_ELEMENT_ID: Final = "whatsapp-menu-preview"
PREVIEW_CHAT_ID: Final = "whatsapp-menu-preview-chat"
SEE_ON_MAP_ID: Final = "whatsapp-menu-see-on-map"

#: Back in the conversation: its last message, and the focus on the button that left it or, when the
#: menu changed on the map and there is no button, on the preview.
SHOW_PREVIEW: Final = _after_paint(
    f"const chat=document.getElementById('{PREVIEW_CHAT_ID}');"
    "if(chat)chat.scrollTop=chat.scrollHeight;"
    f"const button=document.getElementById('{SEE_ON_MAP_ID}'),"
    f"el=button??document.getElementById('{PREVIEW_ELEMENT_ID}');"
    "el?.scrollIntoView({block:button?'center':'start'});el?.focus({preventScroll:true});"
)
#: The conversation where it was left, in the panel of the map; and there, with the focus.
_CHAT_TO_END: Final = (
    f"const chat=document.getElementById('{PREVIEW_CHAT_ID}');"
    "if(chat)chat.scrollTop=chat.scrollHeight;"
)
_SHOW_IN_PANEL: Final = _after_paint(_CHAT_TO_END)
_OPEN_IN_PANEL: Final = _after_paint(
    _CHAT_TO_END + f"const el=document.getElementById('{STEP_PANEL_ID}');"
    # Who is already writing in it stays there.
    "if(el&&!el.contains(document.activeElement))el.focus({preventScroll:true});"
)
#: The answer that just came, in the box of the chat: nothing else moves, nor the focus.
SHOW_ANSWER: Final = _after_paint(
    f"const chat=document.getElementById('{PREVIEW_CHAT_ID}');"
    "chat?.scrollTo({top:chat.scrollHeight,behavior:"
    "window.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});"
)
#: The map at the top of the screen. The drawing gives the focus to the step; until then, or if it
#: fails, the card has it.
_SHOW_LANDING: Final = _after_paint(
    f"const el=document.getElementById('{STEPS_CARD_ID}');"
    "if(el){el.scrollIntoView({block:'start'});"
    "if(!document.activeElement?.closest('.react-flow__node'))el.focus({preventScroll:true});}"
)


def place_said(name: str, *, payment: bool = False) -> str:
    """Where the test conversation is, to be heard: the step, or the payment question after it."""
    if not name:
        return ""
    return f"Vas por aquí: «{name}»." + (f" {ASKED_BEFORE_PERSON}" if payment else "")


class MenuMapPlace(rx.State, mixin=True):
    #: {"step", "payment"}, as the engine last said; {} before the first answer.
    _preview_place: dict[str, Any] = {}
    #: Goes up with each answer that has a place on the map: the browser moves the view, and the
    #: reader tells it, once for each. No reset clears it.
    preview_turn: int = 0
    #: What a reader hears of the last answer, in the panel of the map.
    preview_said: str = ""
    #: When «Ver en el mapa» was tapped: the map opens there, once. 0, opened another way.
    map_landing: int = 0

    @rx.var
    def map_place(self) -> dict[str, Any]:
        """{"step", "asks", "turn", "landing"} of the test conversation, or {}. `asks`: the words of
        the payment question while it is asked, which not every step has on its card. After a
        change only the turn is left: if it is undone, the browser knows it is no new answer."""
        if not self._preview_place or not self.map_on:
            return {}
        if self.preview_stale:
            return {"turn": self.preview_turn}
        return {
            "step": self._preview_place["step"],
            "asks": ASKED_BEFORE_PERSON if self._preview_place["payment"] else "",
            "turn": self.preview_turn,
            "landing": self.map_landing,
        }

    @rx.var
    def has_map_place(self) -> bool:
        return "step" in self.map_place

    @rx.var
    def back_is_preview(self) -> bool:
        """The map was opened by «Ver en el mapa», and the preview is not beside it."""
        return self.map_landing > 0 and self.map_phone

    @rx.var
    def tells_place(self) -> bool:
        """The preview is beside the map: its one voice tells each answer, also the pause."""
        return self.map_shown and not self.map_broken

    # -- inside -------------------------------------------------------------------------

    def _place_before(self) -> MenuPlace | None:
        at = self._preview_place
        return MenuPlace(at["step"], at["payment"]) if at else None

    def _placed(self, place: MenuPlace | None, *, answered: bool) -> None:
        """Called by `_turn`, with the answer already on screen."""
        if place is not None:
            self._preview_place = {"step": place.step_id, "payment": place.asks_payment}
        if not answered:
            return
        name = ""
        if place is not None and not self.preview_stale:
            self.preview_turn += 1
            index = self._step_index(place.step_id)
            name = node_labels(self.nodes)[index] if index >= 0 else ""
        if self.tells_place:
            told = place_said(name, payment=place is not None and place.asks_payment)
            pause = PREVIEW_PAUSED if self.preview_paused else ""
            self.preview_said = " ".join(filter(None, (told, pause)))

    def _preview_in_panel(self) -> None:
        self.map_panel, self._step_closed = PANEL_PREVIEW, False
        self.preview_said = ""  # what it said is not news

    def _forget_place(self) -> None:
        self._preview_place, self.preview_said = {}, ""

    # -- events -------------------------------------------------------------------------

    @rx.event
    def see_on_map(self, phone: bool | None = None) -> Any:
        """«Ver en el mapa», in the preview of a phone, which does not fit beside the map."""
        if not self.has_map_place or self.map_shown:
            return None
        self.open_map(ORIGIN_LIST if self.advanced_open else ORIGIN_GUIDED, phone)
        if not self.map_shown:
            return None
        self.map_landing = int(time() * 1000)
        return _SHOW_LANDING

    @rx.event
    def map_open_preview(self) -> Any:
        """«Vista previa» on the map."""
        if self._map_mode() == "off":
            return self._turned_off()
        if not self.map_shown:
            return None
        opening = not self.map_panel
        self._preview_in_panel()
        self._panel_from = OPEN_PREVIEW_ID
        self._panel_opened(opening)
        return _OPEN_IN_PANEL

    @rx.event
    def set_map_panel(self, value: str | list[str]) -> Any:
        """«Editar | Vista previa», in the open panel. What was being edited waits under the
        preview; with nothing, «Editar» opens the chosen step, or the first."""
        if self._map_mode() == "off":
            return self._turned_off()
        if not self.map_shown or not self.map_panel or value == self.map_panel:
            return None
        if value == PANEL_PREVIEW:
            self._preview_in_panel()
            return _SHOW_IN_PANEL
        if value == PANEL_EDIT:
            if self.map_editing or self.map_entry_kind:
                self.map_panel = PANEL_EDIT
                return None
            opener = self._panel_from
            wanted = (self.map_selected, self.start_node, self.nodes[0].node_id.strip())
            shown = self.map_edit(next((i for i in wanted if self._step_index(i) >= 0), ""))
            self._panel_from = opener
            return shown
        return None

    @rx.event
    def back_to_preview(self) -> Any:
        """«‹ Vista previa»: the conversation is as it was left."""
        if not self.map_shown:
            return None
        return [self.leave_map(False), SHOW_PREVIEW]


__all__ = [
    "PREVIEW_CHAT_ID",
    "PREVIEW_ELEMENT_ID",
    "SEE_ON_MAP_ID",
    "SHOW_ANSWER",
    "SHOW_PREVIEW",
    "MenuMapPlace",
    "place_said",
]
