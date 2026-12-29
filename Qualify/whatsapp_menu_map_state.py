"""The map view of the menu editor (m-25434829). Part of `WhatsAppMenuState`, which owns the
draft and the one way to change it (`_apply`): nothing here edits, saves or publishes.

The map is a view of «Más opciones» with its own address (`flujo=mapa`): `paso=1` the map,
`paso=2` with a step open in the editor. `map_selected` is the step marked on the map;
`map_editing`, the one in the editor, changes only with «Editar». Both are step ids, looked up
in the draft every time. While the map is closed nothing is computed or sent."""

from __future__ import annotations

import logging
from typing import Any, Final

import reflex as rx

from .menu_map_vm import changed_texts, live_line, map_draft, map_picture, menu_map_mode
from .nav_url import close_flow_script, uuid_param
from .whatsapp_menu_route import MenuRoute
from .whatsapp_menu_vm import GUIDED_STEPS

logger = logging.getLogger(__name__)

MAP_FLOW: Final = "mapa"
ORIGIN_GUIDED: Final = "guided"  # opened from step 4
ORIGIN_LIST: Final = "list"  # opened from «Pasos»
PANEL_STEP: Final = "step"
PANEL_PREVIEW: Final = "preview"

STEPS_CARD_ID: Final = "whatsapp-menu-steps"
ENTRY_CARD_ID: Final = "whatsapp-menu-entry"
STEP_PANEL_ID: Final = "whatsapp-menu-step-panel"

MAP_FAILED: Final = (
    "No pudimos mostrar el mapa. Tus cambios siguen aquí: puedes continuar en la lista."
)


def _after_paint(script: str) -> rx.event.EventSpec:
    return rx.call_script(
        "window.requestAnimationFrame(() => window.requestAnimationFrame(() => {" + script + "}));"
    )


def _go_to(element_id: str, block: str) -> rx.event.EventSpec:
    return _after_paint(
        f"const el=document.getElementById('{element_id}');"
        f"if(el){{el.scrollIntoView({{block:'{block}'}});el.focus({{preventScroll:true}});}}"
    )


#: Its one tab stop.
FOCUS_MAP = _after_paint(
    "document.querySelector('.qm .react-flow__node[tabindex=\"0\"]')?.focus();"
)


class MenuMapView(rx.State, mixin=True):
    map_on: bool = False  # whether the screen offers it; every handler reads the switch again
    map_open: bool = False
    map_origin: str = ORIGIN_LIST
    map_selected: str = ""
    map_editing: str = ""  # "" = the editor is closed
    map_panel: str = PANEL_PREVIEW
    map_broken: bool = False  # the browser could not draw it: the list shows under the notice
    map_picture: dict[str, Any] = {}
    map_texts: dict[str, dict[str, Any]] = {}
    map_patch: dict[str, dict[str, Any]] = {}
    map_key: int = 0  # new when the editor holds another menu or version
    _map_shape: Any = None
    _map_from: dict[str, Any] = {}  # the address it was opened from, as `_form_from`
    _map_leaving_to: str = ""  # an origin, from «‹ Pasos» to the «atrás» it causes
    _map_remembered: bool = False  # the last view of «Pasos» in this session
    _map_used: bool = False

    @rx.var
    def map_shown(self) -> bool:
        return self.map_open and self.advanced_open and self.menu.menu_id != ""

    @rx.var
    def map_line(self) -> list[str]:
        """[text, tone] of the fixed line above the map."""
        live = next((v.label.split()[-1] for v in self.versions if v.is_live), "")
        seen = any(v.is_live and v.version_id == self.editing_version_id for v in self.versions)
        return list(
            live_line(
                errors=self.error_count > 0,
                paused=self.menu.is_paused,
                live_number=live if self.menu.is_published else "",
                seen=seen and not self.dirty,
            )
        )

    # -- inside -------------------------------------------------------------------------

    def _log_map(self, event: str, detail: str = "") -> None:
        """The internal business id only: never a text, a phone or a name."""
        logger.info("whatsapp_menu_%s tenant=%s%s", event, self._scope.get("tenant_id"), detail)

    def _step_index(self, step_id: object) -> int:
        """The step in the current draft (the first one, when an id repeats), or -1."""
        ids = [n.node_id.strip() for n in self.nodes]
        return ids.index(step_id) if step_id and step_id in ids else -1

    def _show_map(self, origin: str) -> bool:
        if menu_map_mode() == "off" or not self.has_menu or not self.nodes:
            return False
        self.map_open = self.advanced_open = self._map_used = True
        self.map_origin = origin
        self._map_leaving_to = ""
        self.map_broken = False
        self.map_editing, self.map_panel = "", PANEL_PREVIEW
        self._refresh_map(self._route(self._form()))
        return self.map_open

    def _close_map(self) -> None:
        index = self._step_index(self.map_selected)
        if index >= 0:
            self.selected_node = index  # the list opens on the step chosen in the map
        self.map_open = False
        self.map_editing = ""
        self._drop_map_data()

    def _leave_advanced(self) -> None:
        """To the four steps by another way than «‹ Paso 4»: the map does not wait behind."""
        self.advanced_open = False
        if self.map_open:
            self._close_map()

    def _leave_page(self) -> None:
        if self.map_open:
            self.advanced_open = self.map_origin != ORIGIN_GUIDED
            self._close_map()

    def _drop_map_data(self) -> None:
        self._map_shape = None
        self.map_picture, self.map_texts, self.map_patch = {}, {}, {}

    def _refresh_map(self, route: MenuRoute) -> None:
        """Called by `_apply` with the draft already on screen. Typing sends that step's text;
        the picture is computed and sent only when the shape changes.

        shortcut: `map_picture` runs here, on the event loop, because `_apply` is synchronous and
        a late picture would not match its texts. Its cost follows the lines more than the steps:
        some 0.1 s with 60 lists of 10 options, 0.2 s at worst just under `_DENSE`, where the
        layout still searches for the fewest crossings; move it to a background event if menus
        of more than 100 steps appear."""
        on = menu_map_mode() != "off"
        if on != self.map_on:
            self.map_on = on
        if not self.map_shown:
            if self.map_picture:
                self._drop_map_data()
            return
        if self.map_selected and self._step_index(self.map_selected) < 0:
            self.map_selected = ""
        if self.map_editing and self._step_index(self.map_editing) < 0:
            self.map_editing, self.map_panel = "", PANEL_PREVIEW
        try:
            draft = map_draft(
                self._form(),
                route,
                self.step_lines,
                payments_offered=bool(self._payment_options),
                orders=self.order_notes,
                form_status=self.order_form_status,
            )
            if draft is None:  # turned off while it was open
                self._close_map()
                return
            if draft.shape != self._map_shape:
                self.map_picture = map_picture(draft.shape)
                self.map_texts, self.map_patch = draft.texts, {}
                self._map_shape = draft.shape
                return
            patch = changed_texts(self.map_texts, draft.texts)
            if patch != self.map_patch:
                self.map_patch = patch
        except Exception as exc:  # noqa: BLE001 — the map never stops an edit
            logger.error("whatsapp menu map failed: %s", type(exc).__name__)
            self._log_map("map_failed", " where=server")
            self._map_remembered = False
            self._close_map()
            self.banner, self.banner_tone = MAP_FAILED, "warn"

    def _edit_on_map(self, step_id: str) -> None:
        self.selected_node = self._step_index(step_id)
        self.map_selected = self.map_editing = step_id
        self.map_panel = PANEL_STEP

    def _restore_map(self, step: int) -> None:
        """The address of the map, on a reload or with the browser's arrows."""
        if not self.map_shown and not self._show_map(self.map_origin):
            return
        if step == 1:
            self.map_editing, self.map_panel = "", PANEL_PREVIEW
        elif not self.map_editing and self._step_index(self.map_selected) >= 0:
            self._edit_on_map(self.map_selected)

    def _map_left_to(self, params: dict[str, Any]) -> str:
        """Closes the map when the address is no longer its own; where it was opened from,
        when `params` is that address."""
        if self._map_leaving_to:
            # The address is where the button led, even when a lost session forgot which one it
            # was; the second restore of the same «atrás» finds it in `_map_from`.
            self.map_origin, self._map_leaving_to = self._map_leaving_to, ""
            self._map_from = dict(params)
        back = self.map_origin if dict(params) == dict(self._map_from) else ""
        if self.map_open:
            if back == ORIGIN_LIST:
                self._map_remembered = False
            self._close_map()
        return back

    # -- events -------------------------------------------------------------------------

    @rx.event
    def open_map(self, origin: str = ORIGIN_LIST) -> rx.event.EventSpec | None:
        """«Mapa» in «Pasos», and «Ver mi menú como mapa»."""
        if origin not in (ORIGIN_LIST, ORIGIN_GUIDED) or self.map_shown:
            return None
        params = self._flow_params()
        if params.get("flujo") != MAP_FLOW:
            self._map_from = dict(params)
        if origin == ORIGIN_LIST and 0 <= self.selected_node < len(self.nodes):
            self.map_selected = self.nodes[self.selected_node].node_id.strip()
        if not self._show_map(origin):
            return None
        if origin == ORIGIN_LIST:
            self._map_remembered = True
        self.flow_ready = True
        # Under `lg` the map is not offered, so today it is always a computer.
        self._log_map("map_open", f" origin={origin} device=computer")
        return _go_to(STEPS_CARD_ID, "start")

    @rx.event
    def leave_map(self, to_list: bool = False) -> rx.event.EventSpec | None:
        """«‹ Paso 4» / «‹ Pasos», and «Lista» (`to_list`), which stays in «Pasos»."""
        if not self.map_shown:
            return None
        if to_list is True:
            self.map_origin = ORIGIN_LIST
        guided = self.map_origin == ORIGIN_GUIDED
        if not guided:
            self._map_remembered = False
        self._close_map()
        if guided:
            self.advanced_open = False
            self.guided_step = GUIDED_STEPS
        if uuid_param(self._map_from, "objeto") not in ("", self.menu.menu_id):
            # Another menu was opened meanwhile: going back in the history would reopen the old
            # one over this draft, so the address moves forward instead.
            self.flow_ready = True
            return None
        self.flow_ready = False  # its marker waits for the «atrás» of the close
        self._map_leaving_to = self.map_origin
        return rx.call_script(close_flow_script(MAP_FLOW))

    @rx.event
    def show_steps_as(self, view: str | list[str]) -> rx.event.EventSpec | None:
        """«Lista | Mapa»."""
        return self.open_map(ORIGIN_LIST) if view == "map" else self.leave_map(True)

    @rx.event
    def map_select(self, step_id: str) -> None:
        if menu_map_mode() != "off" and self.map_shown and self._step_index(step_id) >= 0:
            self.map_selected = step_id

    @rx.event
    def map_edit(self, step_id: str) -> rx.event.EventSpec | None:
        """«Editar», or Enter on a step: the only way to change the step being edited."""
        if menu_map_mode() == "off" or not self.map_shown or self._step_index(step_id) < 0:
            return None
        self._edit_on_map(step_id)
        self._log_map("map_step_open")
        return _go_to(STEP_PANEL_ID, "nearest")

    @rx.event
    def map_entry(self, key: str) -> rx.event.EventSpec | None:
        """A way in was tapped: they are edited in the «Entrada» card."""
        if menu_map_mode() == "off" or not self.map_shown:
            return None
        if not isinstance(key, str) or not key.startswith("entry:") or key not in self.map_texts:
            return None
        return _go_to(ENTRY_CARD_ID, "start")

    @rx.event
    def set_map_panel(self, value: str | list[str]) -> rx.event.EventSpec | None:
        if menu_map_mode() == "off" or not self.map_shown:
            return None
        if value == PANEL_PREVIEW or (value == PANEL_STEP and self.map_editing):
            self.map_panel = str(value)
        elif value == PANEL_STEP:  # nothing open yet: the chosen step, or the first
            wanted = (self.map_selected, self.start_node, self.nodes[0].node_id.strip())
            return self.map_edit(next((i for i in wanted if self._step_index(i) >= 0), ""))
        return None

    @rx.event
    def map_failed(self) -> None:
        """The browser could not download or draw it: its notice, and the list below."""
        if self.map_shown and not self.map_broken:
            self.map_broken = True
            self.map_editing = ""
            self._log_map("map_failed", " where=browser")

    @rx.event
    def map_ready(self) -> None:
        """«Intentar de nuevo» worked."""
        if self.map_broken:
            self.map_broken = False
            # The list was used meanwhile: no step stays open that is not the one in the panel.
            self.map_editing, self.map_panel = "", PANEL_PREVIEW
            if self.map_shown and 0 <= self.selected_node < len(self.nodes):
                self.map_selected = self.nodes[self.selected_node].node_id.strip()

    @rx.event
    def map_too_narrow(self) -> rx.event.EventSpec | None:
        """Its address opened, or the window shrunk, under `lg`, where it is not offered."""
        return self.leave_map()


__all__ = [
    "FOCUS_MAP",
    "ENTRY_CARD_ID",
    "MAP_FLOW",
    "ORIGIN_GUIDED",
    "ORIGIN_LIST",
    "PANEL_PREVIEW",
    "PANEL_STEP",
    "STEPS_CARD_ID",
    "STEP_PANEL_ID",
    "MenuMapView",
]
