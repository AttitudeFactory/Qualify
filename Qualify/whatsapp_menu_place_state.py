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

from .whatsapp_menu_map_state import ORIGIN_GUIDED, ORIGIN_LIST, STEPS_CARD_ID, _after_paint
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
    #: What a reader hears of the last answer, beside the map.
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
