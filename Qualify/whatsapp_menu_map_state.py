"""The map view of the menu editor (m-25434829). Part of `WhatsAppMenuState`, which owns the
draft and the one way to change it (`_apply`): nothing here saves or publishes. What it does
store is where each step was put (m-25434838), which is not part of the menu: no draft, no
version, no «Deshacer» of the draft.

With `QUALIFY_MENU_MAP=edit`, on a computer, it also connects steps (m-25434835), adds them and
removes them (m-25434836): the browser sends ids, `_edit_draft` hands them to the action of
`qualify_api` with the current draft.

The map is a view of «Más opciones» with its own address (`flujo=mapa`): `paso=1` the map,
`paso=2` with its panel open (`map_panel`): the editor, or the preview. `map_selected` is the step
marked on the map; `map_editing`, the one in the editor, changes only with «Editar». Both are step
ids, looked up in the draft every time. `map_entry_kind` is the way in being edited instead of a
step. While the map is closed nothing is computed or sent.

Under `lg` (m-25434831) the map takes the whole view, in one column, and the panel replaces it:
`map_phone` says so, and only the browser knows it."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import replace
from typing import Any, Final
from uuid import UUID

import reflex as rx
from sqlalchemy.exc import SQLAlchemyError

from .menu_map_vm import (
    ENTRY_TITLES,
    beside,
    changed_texts,
    entry_key,
    entry_row,
    entry_rows,
    first_to_fix,
    follow_row,
    held_picture,
    live_line,
    map_draft,
    map_picture,
    menu_map_mode,
    save_line,
    taller_steps,
)
from .nav_url import close_flow_script, uuid_param
from .whatsapp_menu_edit_vm import (
    REFUSED,
    Action,
    AddStep,
    Connect,
    Disconnect,
    Refusal,
    RemoveStep,
    SetStart,
    edit_form,
    edit_said,
    edit_warned,
    near_step,
)
from .whatsapp_menu_provider import (
    InvalidStepPositions,
    MenuNotFound,
    clear_step_positions,
    restore_step_positions,
    save_step_positions,
    step_was_published,
)
from .whatsapp_menu_route import LOOSE_PUBLISHED, MenuRoute
from .whatsapp_menu_vm import (
    GUIDED_STEPS,
    KIND_LABELS,
    SAVE_NEEDS_FIX,
    UNDO_LABEL,
    UNDONE,
    UNDONE_HINT,
    NodeForm,
    form_to_payload,
    node_labels,
)

logger = logging.getLogger(__name__)

MAP_FLOW: Final = "mapa"
ORIGIN_GUIDED: Final = "guided"  # opened from step 4
ORIGIN_LIST: Final = "list"  # opened from «Pasos»
PANEL_EDIT: Final = "edit"
PANEL_PREVIEW: Final = "preview"

STEPS_CARD_ID: Final = "whatsapp-menu-steps"
ENTRY_CARD_ID: Final = "whatsapp-menu-entry"
STEP_PANEL_ID: Final = "whatsapp-menu-step-panel"
STEP_TITLE_ID: Final = "whatsapp-menu-step-title"
#: The buttons that open the panel without a step: the focus comes back to them.
OPEN_PREVIEW_ID: Final = "whatsapp-menu-open-preview"
OPEN_ASK_ID: Final = "whatsapp-menu-open-ask"
#: «Tu menú de bienvenida» (m-25142807): «Listo, ir a publicar» scrolls there.
TOOLBAR_ELEMENT_ID: Final = "whatsapp-menu-toolbar"

MAP_FAILED: Final = (
    "No pudimos mostrar el mapa. Tus cambios siguen aquí: puedes continuar en la lista."
)

#: The switch went off with the map open (m-25434833).
MAP_OFF: Final = (
    "El mapa no está disponible por ahora. Tus cambios siguen aquí: puedes continuar en la lista."
)

ORDER_FAILED: Final = (
    "No pudimos guardar el orden del mapa. Tu menú no cambió. Vuelve a intentarlo en un momento."
)
TIDIED: Final = "Ordenamos tu mapa. Tu menú no cambió."
UNTIDIED: Final = "Los pasos volvieron a donde los tenías. Tu menú no cambió."
UNTIDIED_MOVED: Final = "Los pasos que moviste a mano volvieron a su lugar."
UNTIDY_GONE: Final = "No pudimos devolver los pasos a su lugar. Tu menú no cambió."
UNTIDY_FAILED: Final = UNTIDY_GONE + " Toca «Deshacer» para intentarlo de nuevo."
_TIDY_UNDO_MS: Final = 15000
_STORE_ERRORS: Final = (SQLAlchemyError, MenuNotFound, InvalidStepPositions)


def _after_paint(script: str) -> rx.event.EventSpec:
    return rx.call_script(
        "window.requestAnimationFrame(() => window.requestAnimationFrame(() => {" + script + "}));"
    )


def _go_to(element_id: str, block: str) -> rx.event.EventSpec:
    return _after_paint(
        f"const el=document.getElementById('{element_id}');"
        f"if(el){{el.scrollIntoView({{block:'{block}'}});el.focus({{preventScroll:true}});}}"
    )


#: With «¿Qué quieres cambiar?» over the step, the panel scrolls: the title goes under its buttons,
#: so that the text under it is seen.
_STEP_TO_TOP: Final = (
    f"const title=document.getElementById('{STEP_TITLE_ID}'),"
    f"column=title?.closest('#{STEP_PANEL_ID}'),head=column?.querySelector('.q-map-step-head');"
    "if(column&&!head.contains(title))column.scrollTop+="
    "title.getBoundingClientRect().top-head.getBoundingClientRect().bottom-8;"
)
SHOW_STEP: Final = _after_paint(
    _STEP_TO_TOP
    + "if(title){title.scrollIntoView({block:'nearest'});title.focus({preventScroll:true});}"
)

WAY_ROW_ID: Final = "whatsapp-menu-way-"  # and its number, in the panel


def _show_way(row: int) -> rx.event.EventSpec:
    """The panel of a way in, with the row of the one tapped in view."""
    return _after_paint(
        _STEP_TO_TOP
        + "if(title){title.scrollIntoView({block:'nearest'});title.focus({preventScroll:true});}"
        f"document.getElementById('{WAY_ROW_ID}{row}')?.scrollIntoView({{block:'nearest'}});"
    )


#: The text of a step just added, once the menu it was chosen in is gone: that menu gives the focus
#: back to its button when it closes.
FOCUS_STEP_TEXT: Final = _after_paint(
    "let turns=0;const go=()=>{"
    "if(turns++<90&&document.querySelector('[role=\"menu\"]')){"
    "window.requestAnimationFrame(go);return;}"
    "window.requestAnimationFrame(()=>window.requestAnimationFrame(()=>{"
    + _STEP_TO_TOP
    + f"const el=document.querySelector('#{STEP_PANEL_ID} textarea');"
    # The map first: a notice that appears above it pushes the new step out of the window.
    "for(const e of [document.querySelector('.q-map-box'),el])"
    "e?.scrollIntoView({block:'nearest',behavior:'instant'});"
    "el?.focus({preventScroll:true});}));};go();"
)

#: After removing a step, for the same reason.
SHOW_MAP: Final = _after_paint(
    "document.querySelector('.q-map-box')?.scrollIntoView({block:'nearest',behavior:'instant'});"
)

#: Back to its one tab stop. `data-back` tells the drawing not to move the view to it, and
#: `preventScroll` keeps the browser from scrolling its clipped boxes.
_FOCUS_TAB_STOP: Final = (
    "const el=document.querySelector('.qm .react-flow__node[tabindex=\"0\"]');"
    "if(el){el.dataset.back='';el.focus({preventScroll:true});delete el.dataset.back;}"
)
FOCUS_MAP: Final = _after_paint(_FOCUS_TAB_STOP)


class MenuMapView(rx.State, mixin=True):
    map_on: bool = False  # whether the screen offers it; every handler reads the switch again
    map_open: bool = False
    map_origin: str = ORIGIN_LIST
    map_phone: bool = False  # under `lg`, as the browser last said
    map_selected: str = ""
    map_panel: str = ""  # what the panel shows; "" = closed
    #: What the editor holds: a step, a way in (`ENTRY_*`) or neither. It stays under the preview.
    map_editing: str = ""
    map_entry_kind: str = ""
    #: The one tapped of that kind, as the map names it now, or "": reached another way, or its
    #: row leads nowhere yet.
    map_entry_key: str = ""
    _entry_at: tuple[int, tuple[Any, ...]] = (-1, ())  # (its row, what the table had)
    _panel_from: str = ""  # the button that opened it, or "": the map
    _panel_last: tuple[str, str] = ("", "")  # (panel, way in) when it closed, for «adelante»
    map_broken: bool = False  # the browser could not draw it: the list shows under the notice
    map_picture: dict[str, Any] = {}
    map_texts: dict[str, dict[str, Any]] = {}
    map_patch: dict[str, dict[str, Any]] = {}
    #: {"at": {step id: [x, y]}, "answered": n, "menu": id}: the places as stored and the last
    #: move answered, in one var so that the browser gets both at once.
    map_moves: dict[str, Any] = {}
    _map_places: dict[str, tuple[int, int]] = {}  # of the open menu; it may name lost steps
    _map_written: float = 0.0  # when this session last stored some, as `MenuDetail.read_at`
    _map_tidied: tuple[Any, ...] = ()  # (serial, menu id, places) of the last «Ordenar»
    _map_tidied_from: tuple[Any, ...] = ()  # the `_map_auto` it replaced, when one was held
    _map_tidy_serial: int = 0  # no reset clears it: an old toast never matches a newer «Ordenar»
    map_key: int = 0  # new when the editor holds another menu or version
    _map_shape: Any = None
    #: (shape, picture, {step id: `beside`}): the last automatic order and the steps added since.
    #: Editing on the map draws over their places.
    _map_auto: tuple[Any, ...] = ()
    map_edits: bool = False  # whether the drawing can change the menu
    #: {"text", "serial", "undo"} beside the map: what the last change did, or why it could
    #: not be. It goes with the next change of the menu. `serial` is the newest change of
    #: «Deshacer» when it was said; `undo`, that this connection is that change. With its `step`
    #: and `exit`, where the focus returns, and `undone`: the `serial` it answers, after undoing.
    #: `removed`: that step is gone, and `near` takes its focus. `ask`: it is a question, before
    #: doing it: "add" (a step of that `kind`) or "remove".
    map_said: dict[str, Any] = {}
    _map_from: dict[str, Any] = {}  # the address it was opened from, as `_form_from`
    #: Which move by a button (the map, a step, «Más opciones») is on screen; no reset clears it.
    flow_move: int = 0
    #: No visit is known to have left that move: a restore of `_moved_from` is then a late pass
    #: of the «atrás» before it, not one that undoes it.
    _just_moved: bool = False
    _moved_from: dict[str, Any] = {}
    #: «‹ Mapa» was tapped and no address of the map has arrived since: a late restore of the
    #: editor's does not reopen it.
    _step_closed: bool = False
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
        form = replace(self._form(), entry_errors=self.entry_errors, menu_errors=self.menu_errors)
        fix = save_line(form, on_map=not self.map_broken)
        return list(
            live_line(
                fix=fix or (SAVE_NEEDS_FIX if self.error_count > 0 else ""),
                paused=self.menu.is_paused,
                live_number=live if self.menu.is_published else "",
                seen=seen and not self.dirty,
            )
        )

    @rx.var
    def map_step_name(self) -> str:
        """The title of the editor opened from the map."""
        if self.map_entry_kind:
            return ENTRY_TITLES[self.map_entry_kind]
        index = self._step_index(self.map_editing)
        return node_labels(self.nodes)[index] if index >= 0 else ""

    @rx.var
    def map_fix(self) -> list[str]:
        """[step id, kind of way in, name of the button] of the first thing the fixed line asks to
        complete, or three ""."""
        return list(first_to_fix(replace(self._form(), entry_errors=self.entry_errors)))

    # -- inside -------------------------------------------------------------------------

    def _map_mode(self) -> str:
        """`menu_map_mode` of the business whose number is loaded; `off` before one is."""
        return menu_map_mode(self._scope.get("tenant_id"))

    def _visit_began(self, opening: str, reloaded: bool) -> None:
        """An «atrás» with this move on screen, or a reload, does leave it."""
        if reloaded or opening == str(self.flow_move):
            self._just_moved = False

    def _moved(self, left: dict[str, Any] | None = None) -> None:
        """A button changed the view. Of several in a row, a late pass brings the first address:
        `left`, or the one on screen; the map's own is one that an «atrás» still on its way is
        leaving."""
        if not self._just_moved:
            if left is None:
                params = self._flow_params()
                left = self._map_from if params.get("flujo") == MAP_FLOW else params
            self._moved_from = dict(left)
        self._just_moved = True
        self.flow_move += 1

    def _log_map(self, event: str, detail: str = "") -> None:
        """The internal business id only: never a text, a phone or a name."""
        logger.info("whatsapp_menu_%s tenant=%s%s", event, self._scope.get("tenant_id"), detail)

    def _step_index(self, step_id: object) -> int:
        """The step in the current draft (the first one, when an id repeats), or -1."""
        ids = [n.node_id.strip() for n in self.nodes]
        return ids.index(step_id) if step_id and step_id in ids else -1

    def _show_map(self, origin: str) -> bool:
        if self._map_mode() == "off" or not self.has_menu or not self.nodes:
            return False
        self.map_open = self.advanced_open = self._map_used = True
        self.map_origin = origin
        self._map_leaving_to = ""
        self.map_broken = self._step_closed = False
        self._shut_panel()
        self._panel_last = ("", "")
        self.map_landing = 0
        self.preview_said = ""  # its voice comes with the map: what it said is not news
        self._refresh_map(self._route(self._form()))
        return self.map_open

    def _close_map(self) -> None:
        index = self._step_index(self.map_selected)
        if index >= 0:
            self.selected_node = index  # the list opens on the step chosen in the map
        self.map_open = self._just_moved = self._step_closed = False
        self._shut_panel()
        self._drop_map_data()
        self._leave_ask()

    def _turned_off(self) -> rx.event.EventSpec | None:
        """An event of the map with its switch off: an open map closes, and says so."""
        if not self.map_open:
            return None
        self._refresh_map(self._route(self._form()))  # which closes it
        return rx.toast.info(MAP_OFF)

    def _leave_advanced(self) -> None:
        """To the four steps by another way than «‹ Paso 4»: the map does not wait behind."""
        self.advanced_open = False
        if self.map_open:
            self._close_map()

    def _leave_page(self) -> None:
        if self.map_open:
            self.advanced_open = self.map_origin != ORIGIN_GUIDED
            self._close_map()
        self._just_moved = False

    def _drop_map_data(self) -> None:
        self._map_shape, self._map_auto = None, ()
        self.map_picture, self.map_texts, self.map_patch = {}, {}, {}
        self.map_said = {}
        self.map_moves = {}

    def _places_stored(self, places: dict[str, tuple[int, int]]) -> None:
        self._map_places = places
        self._map_written = time.time()

    def _send_places(self, answered: int = 0) -> None:
        answered = max(answered, self.map_moves.get("answered", 0))
        at = {step: list(place) for step, place in self._map_places.items()}
        moves = {"at": at, "answered": answered, "menu": self.menu.menu_id}
        if moves != self.map_moves:
            self.map_moves = moves

    async def _map_store(self) -> tuple[Any, Any, UUID] | None:
        """Where the places of the open menu are written, or None when they cannot be."""
        _tenant, tenant_id, _email = await self._session()
        scope = self._scope_value()
        if menu_map_mode(tenant_id) == "off" or scope is None or not self.has_menu:
            return None
        return tenant_id, scope, UUID(self.menu.menu_id)

    def _refresh_map(self, route: MenuRoute) -> None:
        """Called by `_apply` with the draft already on screen. Typing sends that step's text;
        the picture is computed and sent only when the shape changes.

        shortcut: `map_picture` runs here, on the event loop, because `_apply` is synchronous and
        a late picture would not match its texts. Its cost follows the lines more than the steps:
        some 0.1 s with 60 lists of 10 options, 0.2 s at worst just under `_DENSE`, where the
        layout still searches for the fewest crossings; move it to a background event if menus
        of more than 100 steps appear."""
        mode = self._map_mode()
        on, edits = mode != "off", mode == "edit" and not self.map_phone
        self._offer_ask(mode)
        if on != self.map_on:
            self.map_on = on
        if edits != self.map_edits:
            self.map_edits = edits
        if not on and self.map_open:  # turned off while it was open
            self._close_map()
        if not self.map_shown:
            if self.map_picture:
                self._drop_map_data()
            return
        if self.map_selected and self._step_index(self.map_selected) < 0:
            self.map_selected = ""
        if self.map_editing and self._step_index(self.map_editing) < 0:
            self.map_editing = ""
            if self.map_panel == PANEL_EDIT:
                self._shut_panel()
        self._follow_entry(route)
        try:

            def drawn(plain: frozenset[str] = frozenset()) -> Any:
                return map_draft(
                    self._form(),
                    route,
                    self.step_lines,
                    payments_offered=bool(self._payment_options),
                    orders=self.order_notes,
                    form_status=self.order_form_status,
                    edits=edits,
                    plain=plain,
                    marks=self._ai_marks,
                )

            draft = drawn()
            self._send_places()
            direction = "TB" if self.map_phone else "LR"
            held = None
            if edits and self._map_auto and direction == self._map_auto[1]["direction"]:
                before, automatic, added = self._map_auto
                if draft.shape == before:
                    held = automatic
                else:
                    taller = taller_steps(before, draft.shape)
                    same = drawn(taller) if taller else draft
                    held = held_picture(before, automatic, same.shape, added)
                    draft = same if held else draft
            if (draft.shape, direction) != (
                self._map_shape,
                self.map_picture.get("direction"),
            ):
                if held is None:
                    held = map_picture(draft.shape, direction)
                    self._map_auto = (draft.shape, held, {})
                self.map_picture = held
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

    def _order_again(self, automatic: tuple[Any, ...] = ()) -> None:
        """The automatic order of the draft on screen, or an older one still on it."""
        self._map_shape, self._map_auto = None, automatic
        self._refresh_map(self._route(self._form()))

    def _newest_change(self) -> int:
        return self._undo_stack[-1][0] if self._undo_stack else 0

    def _edit_draft(self, action: Action) -> Refusal | None:
        """One action over the current draft, as one change of «Deshacer», with its message.
        «Lleva a» and the start step come through here too while the map connects steps."""
        form = self._form()
        taken = self._ids_used() if isinstance(action, AddStep) else ()
        changed, refusal = edit_form(form, action, taken=taken)
        told: dict[str, Any] = {}
        if isinstance(action, AddStep):
            source = self.map_selected or self.start_node.strip()
            told["step"], told["exit"] = action.after or (source, "")
        else:
            told["step"], told["exit"] = action.step_id, getattr(action, "exit_id", "")
        if changed is not form:  # with its own group: two in a row are two changes
            if isinstance(action, AddStep):
                self._place_beside(changed.nodes[-1], told["step"], loose=action.after is None)
            if isinstance(action, RemoveStep):
                told |= {"removed": action.step_id, "near": near_step(form, action.step_id)}
            in_panel = self.nodes[self.selected_node].node_id.strip() if self.has_selected else ""
            self._apply(changed, group=f"edit:{self._undo_serial + 1}")
            if (index := self._step_index(in_panel)) >= 0:
                self.selected_node = index
        # What only the form tells apart (`edit_form`) leaves nothing to see undone.
        undo = changed is not form and form_to_payload(changed) != form_to_payload(form)
        self._say(REFUSED[refusal] if refusal else edit_said(form, action), undo=undo, **told)
        return refusal

    def _say(self, text: str, *, undo: bool = False, **told: Any) -> None:
        # `turn`: a question asked again after a no is another one.
        turn = self.map_said.get("turn", 0) + 1
        told = {"text": text, "serial": self._newest_change(), "undo": undo, "turn": turn, **told}
        self.map_said = {**told, "left": self._take_left() if undo else ""}

    def _said_yes(self, asked: dict[str, str]) -> bool:
        """Whether a yes answers the question on screen, which it uses up. A second click, or one
        that arrives when the menu is no longer the one of the question, changes nothing: any edit
        and any other version take the question away."""
        if any(self.map_said.get(key) != value for key, value in asked.items()):
            return False
        self.map_said = {}
        return True

    def _ids_used(self) -> set[str]:
        """The ids a new step may not have: of every version read, whose messages are still in
        the chats, of the steps with a place on the map and of those just removed."""
        used = {i for p in self._payloads.values() for i in p.get("nodes") or {}}
        before = {s.id for s in self._map_auto[0].steps} if self._map_auto else set()
        return used | before | self._map_places.keys()

    def _place_beside(self, node: NodeForm, source: str, *, loose: bool) -> None:
        if self._map_auto and self.map_picture:
            shape, picture, added = self._map_auto
            place = beside(self.map_picture, self._map_places, source, node.kind, loose=loose)
            self._map_auto = (shape, picture, {**added, node.node_id: place})

    def _takes_edits(self) -> bool:
        """Whether the browser may change the menu on the map: it can ask by hand, or late. The
        switch is read again."""
        if not self.map_shown or self.map_phone:
            return False
        if self._map_mode() == "edit":
            return True
        if self.map_edits:  # turned off meanwhile: its points go
            self._refresh_map(self._route(self._form()))
        return False

    def _edit_from_map(self, kind: str, action: Action) -> bool:
        """What the browser asked for. With a step or an exit that is gone, the drawing is sent
        again."""
        if not self._takes_edits():
            return False
        if self._edit_draft(action):
            self._map_shape = None
            self._refresh_map(self._route(self._form()))
            return False
        self._log_map("map_edit", f" kind={kind}")
        return True

    def _add_on_map(self, kind: str, after: tuple[str, str] | None) -> rx.event.EventSpec | None:
        """A new step, open in the editor. `after`: the exit that leads to it."""
        action = AddStep(kind, KIND_LABELS.get(kind, ""), after)
        if not self._edit_from_map("add", action):
            return None
        self._open_step(self.nodes[-1].node_id)
        return FOCUS_STEP_TEXT

    async def _was_published(self, step_id: str) -> bool:
        """In any version of this menu, not only those read when it was opened. When it cannot
        be known it was: a warning too many costs less than a missing one."""
        if step_id in self.published_step_ids:
            return True
        store = await self._map_store()
        if store is None:
            return True
        try:
            return await asyncio.to_thread(step_was_published, *store, step_id)
        except (*_STORE_ERRORS, ValueError) as exc:  # or a version that cannot be read
            logger.error("whatsapp menu versions failed: %s", type(exc).__name__)
            return True

    def _open_step(self, step_id: str) -> None:
        """In the editor, with its own address when it was closed."""
        opening = not self.map_panel
        self._edit_on_map(step_id)
        self._panel_from = ""
        self._panel_opened(opening)

    def _panel_opened(self, opening: bool) -> None:
        if opening:
            # The late pass of the last «atrás» brings the map's address; the one known here
            # may still be the editor's, when that «atrás» has not landed.
            at_map = {"flujo": MAP_FLOW, "paso": "1", "objeto": self.menu.menu_id}
            self._moved({**self._flow_params(), **at_map})
            self.flow_ready = True

    def _edit_on_map(self, step_id: str) -> None:
        self.selected_node = self._step_index(step_id)
        self.map_selected = self.map_editing = step_id
        self.map_panel, self.map_entry_kind = PANEL_EDIT, ""
        self.map_entry_key, self._entry_at = "", (-1, ())
        self._step_closed = False

    def _entry_on_map(self, kind: str, row: int = -1) -> None:
        self.map_selected = self.map_editing = ""
        self.map_panel, self.map_entry_kind = PANEL_EDIT, kind
        self._entry_at = (row, entry_rows(self._form(), kind))
        self._follow_entry(self._route(self._form()))
        self._step_closed = False

    def _follow_entry(self, route: MenuRoute) -> None:
        """The row tapped is another one after a change above it, and its key another one when it
        leads to another step."""
        if not self.map_entry_kind:
            return
        row, before = self._entry_at
        now = entry_rows(self._form(), self.map_entry_kind)
        row = follow_row(before, row, now)
        self._entry_at = (row, now)
        key = entry_key(route, self.map_entry_kind, row)
        if key != self.map_entry_key:
            self.map_entry_key = key

    def _shut_panel(self) -> None:
        if self.map_panel:
            self._panel_last = (self.map_panel, self.map_entry_kind)
        self.map_panel = self.map_editing = self.map_entry_kind = self.map_entry_key = ""
        self._entry_at = (-1, ())

    def _focus_opener(self) -> rx.event.EventSpec:
        """After closing the panel: the step or the way in, or the button it was opened with."""
        if not self._panel_from:
            return FOCUS_MAP
        return _after_paint(
            f"const button=document.getElementById('{self._panel_from}');"
            f"if(button)button.focus({{preventScroll:true}});else{{{_FOCUS_TAB_STOP}}}"
        )

    def _restore_map(self, step: int) -> None:
        """The address of the map, on a reload or with the browser's arrows."""
        self._just_moved = False
        if not self.map_shown and not self._show_map(self.map_origin):
            return
        if step == 1:
            self._shut_panel()
            self._step_closed = False
        elif self._step_closed or self.map_panel:
            return
        elif self._panel_last[0] == PANEL_PREVIEW:
            self.map_panel, self.preview_said = PANEL_PREVIEW, ""
        elif self._panel_last[1]:
            self._entry_on_map(self._panel_last[1])
        elif self._step_index(self.map_selected) >= 0:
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
    def open_map(
        self, origin: str = ORIGIN_LIST, phone: bool | None = None
    ) -> rx.event.EventSpec | None:
        """«Mapa» in «Pasos», and «Ver mi menú como mapa». The button says the width."""
        if origin not in (ORIGIN_LIST, ORIGIN_GUIDED) or self.map_shown:
            return None
        if isinstance(phone, bool):
            self.map_phone = phone
        params = self._flow_params()
        if params.get("flujo") != MAP_FLOW:
            self._map_from = dict(params)
        if origin == ORIGIN_LIST and 0 <= self.selected_node < len(self.nodes):
            self.map_selected = self.nodes[self.selected_node].node_id.strip()
        # Or from the map's own address, when the «atrás» of «Lista» has not landed yet.
        moved = params.get("flujo") != MAP_FLOW or self._map_leaving_to != "" or self._just_moved
        if not self._show_map(origin):
            return None
        if origin == ORIGIN_LIST:
            self._map_remembered = not self.map_phone  # a phone always starts in the list
        if moved:
            self._moved()
        self.flow_ready = True
        device = "phone" if self.map_phone else "computer"
        self._log_map("map_open", f" origin={origin} device={device}")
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
    def show_steps_as(
        self, view: str | list[str], phone: bool | None = None
    ) -> rx.event.EventSpec | None:
        """«Lista | Mapa»."""
        return self.open_map(ORIGIN_LIST, phone) if view == "map" else self.leave_map(True)

    @rx.event
    def publish_from_map(self) -> list[Any]:
        """«Listo, ir a publicar» on a phone, where the page is not behind the map: step 4, or
        «Publicar» over the list."""
        if self.map_origin == ORIGIN_GUIDED:
            return [self.leave_map(False)]
        return [self.leave_map(True), _go_to(TOOLBAR_ELEMENT_ID, "start")]

    @rx.event
    def map_width(self, phone: bool) -> None:
        """The width is not the one of the picture: a reload, or the phone was turned. The
        draft, the chosen step and the address stay."""
        if not isinstance(phone, bool) or self._map_mode() == "off" or not self.map_shown:
            return
        self.map_phone = phone
        if phone:
            self._map_remembered = False
            if self.map_panel == PANEL_EDIT and not (self.map_editing or self.map_entry_kind):
                self._shut_panel()  # only «¿Qué quieres cambiar?», which there is under the map
        self._refresh_map(self._route(self._form()))

    @rx.event
    def map_select(self, step_id: str) -> None:
        """A step was touched, or the background of a phone's map («»: none)."""
        if self._map_mode() == "off" or not self.map_shown:
            return
        if step_id == "" or self._step_index(step_id) >= 0:
            self.map_selected = step_id
            if step_id and not self.map_panel:
                self._panel_last = ("", "")  # «adelante» opens the step chosen since

    @rx.event
    def map_close_step(self) -> rx.event.EventSpec | None:
        """«Cerrar panel», or «‹ Mapa» on a phone. The page goes back in the history by itself."""
        if not self.map_panel:
            return None
        self._shut_panel()
        self._step_closed = True
        return self._focus_opener()

    @rx.event
    def map_connect(self, step_id: str, exit_id: str, to: str) -> None:
        """An exit was dropped on a step, or chosen and then the step."""
        self._edit_from_map("connect", Connect(str(step_id), str(exit_id), str(to)))

    @rx.event
    def map_disconnect(self, step_id: str, exit_id: str) -> None:
        self._edit_from_map("disconnect", Disconnect(str(step_id), str(exit_id)))

    @rx.event
    def map_start(self, step_id: str) -> None:
        """«Empezar por este paso»."""
        self._edit_from_map("start", SetStart(str(step_id)))

    @rx.event
    def map_add(
        self, kind: str, step_id: str, exit_id: str, warned: bool = False
    ) -> rx.event.EventSpec | None:
        """«Agregar un paso aquí», from an exit. `warned`: a yes to what it cuts."""
        after = (str(step_id), str(exit_id))
        action = AddStep(str(kind), "", after)
        asked = {"ask": "add", "kind": action.kind, "step": after[0], "exit": after[1]}
        if warned is True:
            if not self._said_yes(asked):
                return None
        elif self._takes_edits() and (warning := edit_warned(self._form(), action)):
            self._say(warning, **asked)
            return None
        return self._add_on_map(action.kind, after)

    @rx.event
    async def map_remove(self, step_id: str, warned: bool = False) -> rx.event.EventSpec | None:
        """«Quitar este paso», or Delete on it. `warned`: a yes to what stops working."""
        step_id = str(step_id)
        exists = self._step_index(step_id) >= 0
        if not self._takes_edits() or (not exists and self.map_said.get("removed") == step_id):
            return None  # the second one is a key pressed twice
        asked = {"ask": "remove", "step": step_id, "exit": ""}
        if warned is True:
            if not self._said_yes(asked):
                return None
        elif exists and len(self.nodes) > 1 and await self._was_published(step_id):
            self._say(LOOSE_PUBLISHED, **asked)
            return None
        return SHOW_MAP if self._edit_from_map("remove", RemoveStep(step_id)) else None

    @rx.event
    def map_undo(self, serial: int) -> None:
        """«Deshacer» of the message beside the map, which then says it was done. The browser
        gives the focus back to the exit."""
        said = self.map_said
        if self.map_shown and said.get("undo") and said["serial"] == serial and self.can_undo:
            self.undo_change(serial)
            text = f"{UNDONE} {UNDONE_HINT}"
            self.map_said = {
                **{key: told for key, told in said.items() if key != "removed"},
                "text": text,
                "serial": self._newest_change(),
                "undo": False,
                "left": "",
                "undone": serial,
            }

    # The three below hold the state while they write, unlike the slow events of this screen: two
    # moves of one step are then stored in the order they were made.

    @rx.event
    async def map_move(self, moves: dict[str, Any], turn: int, menu_id: str) -> Any:
        """Steps dropped on the map: one message with all of them. Refused or failed, the
        places on screen go back to the stored ones. Answered always, also when this session was
        lost and holds no map: the browser would go on showing a move nobody stored."""
        store = await self._map_store()
        ids = {n.node_id.strip() for n in self.nodes}
        stored: dict[str, tuple[int, int]] | None = None
        if store and isinstance(moves, dict) and menu_id == self.menu.menu_id:
            try:
                stored = await asyncio.to_thread(save_step_positions, *store, moves, ids)
            except _STORE_ERRORS as exc:
                logger.error("whatsapp menu step positions failed: %s", type(exc).__name__)
        if stored:
            self._places_stored({**self._map_places, **stored})
            self._log_map("map_step_moved")
        self._send_places(turn if type(turn) is int else 0)
        # A step removed meanwhile is not a failure; one of the draft that was not stored is.
        if stored is None or any(step in ids and step not in stored for step in moves):
            return rx.toast.error(ORDER_FAILED)
        return None

    @rx.event
    async def map_tidy(self, turn: int, menu_id: str) -> Any:
        """«Ordenar automáticamente». `turn` is numbered with the moves, and always answered."""
        turn = turn if type(turn) is int else 0
        store = await self._map_store() if self.map_shown else None
        before: dict[str, tuple[int, int]] | None = None
        if store and menu_id == self.menu.menu_id:
            try:
                before = await asyncio.to_thread(clear_step_positions, *store)
            except _STORE_ERRORS as exc:
                logger.error("whatsapp menu step positions failed: %s", type(exc).__name__)
        if before is None:
            self._send_places(turn)
            return rx.toast.error(ORDER_FAILED)
        serial = self._map_tidy_serial = self._map_tidy_serial + 1
        held = self._map_auto if self.map_picture.get("held") else ()
        self._map_tidied, self._map_tidied_from = (serial, self.menu.menu_id, before), held
        self._places_stored({})
        self._send_places(turn)
        if held:  # connections were drawn over the places of an older order
            self._order_again()
        self._log_map("map_tidied")
        undo = {"label": UNDO_LABEL, "on_click": type(self).map_untidy(serial)}
        action = {"action": undo} if before or held else {}
        return rx.toast.info(TIDIED, duration=_TIDY_UNDO_MS, **action)

    @rx.event
    async def map_untidy(self, serial: int) -> Any:
        """Its «Deshacer»: what was forgotten, except the steps placed since, here or in another
        tab. A step the draft lost gets its place back too: undoing the draft may return it."""
        if not self._map_tidied or self._map_tidied[0] != serial:
            return None
        _serial, menu_id, before = self._map_tidied
        held = self._map_tidied_from
        store = await self._map_store()
        if store is None:
            return rx.toast.error(UNTIDY_GONE)
        try:
            stored = await asyncio.to_thread(
                restore_step_positions, *store[:2], UUID(menu_id), before
            )
        except _STORE_ERRORS as exc:
            logger.error("whatsapp menu step positions failed: %s", type(exc).__name__)
            if isinstance(exc, MenuNotFound):
                return rx.toast.error(UNTIDY_GONE)
            undo = {"label": UNDO_LABEL, "on_click": type(self).map_untidy(serial)}
            return rx.toast.error(UNTIDY_FAILED, duration=_TIDY_UNDO_MS, action=undo)
        returned, lost = not held, False
        if menu_id == self.menu.menu_id:  # or another menu was opened since
            self._places_stored(stored)
            if self.map_shown:
                self._send_places()
                if held:
                    self._order_again(held)
                    returned = self._map_auto == held  # not with other steps: that order is lost
                    lost = not returned and not self.map_phone
        if not returned and not before:
            return rx.toast.info(UNTIDY_GONE)
        # A step placed since keeps its newer place: then not all of them went back.
        if all(stored.get(step) == place for step, place in before.items()):
            return rx.toast.info(UNTIDIED_MOVED if lost else UNTIDIED)
        return None

    def _open_entry(self, kind: str, row: int = -1) -> rx.event.EventSpec | None:
        if kind not in ENTRY_TITLES:
            return None
        opening = not self.map_panel
        self._entry_on_map(kind, row)
        self._panel_from = ""
        self._panel_opened(opening)
        self._log_map("map_entry_open", f" kind={kind}")
        return SHOW_STEP if row < 0 else _show_way(row)

    @rx.event
    def map_edit(self, step_id: str) -> rx.event.EventSpec | None:
        """«Editar», or Enter on a step: the only way to change the step being edited."""
        if self._map_mode() == "off":
            return self._turned_off()
        if not self.map_shown or self._step_index(step_id) < 0:
            return None
        self._open_step(step_id)
        self._log_map("map_step_open")
        return SHOW_STEP

    @rx.event
    def map_entry(self, key: str) -> Any:
        """A way in was tapped: the panel edits all those of its kind, with its row in view."""
        if self._map_mode() == "off":
            return self._turned_off()
        if not self.map_shown:
            return None
        if not isinstance(key, str) or not key.startswith("entry:") or key not in self.map_texts:
            return None
        return self._open_entry(key.split(":")[1], entry_row(self._route(self._form()), key))

    @rx.event
    def map_to_fix(self) -> Any:
        """The button beside the fixed line: the first thing it names."""
        if self._map_mode() == "off":
            return self._turned_off()
        if not self.map_shown:
            return None
        step, kind, _name = self.map_fix
        return self.map_edit(step) if step else self._open_entry(kind)

    @rx.event
    def map_failed(self) -> None:
        """The browser could not download or draw it: its notice, and the list below."""
        if self.map_shown and not self.map_broken:
            self.map_broken = True
            self._shut_panel()
            self._leave_ask()  # its card goes with the map: no change is made unseen
            self._log_map("map_failed", " where=browser")

    @rx.event
    def map_ready(self) -> None:
        """«Intentar de nuevo» worked."""
        if self.map_broken:
            self.map_broken = False
            # The list was used meanwhile: no step stays open that is not the one in the panel.
            self._shut_panel()
            if self.map_shown and 0 <= self.selected_node < len(self.nodes):
                self.map_selected = self.nodes[self.selected_node].node_id.strip()


__all__ = [
    "FOCUS_MAP",
    "ENTRY_CARD_ID",
    "MAP_FLOW",
    "ORIGIN_GUIDED",
    "ORIGIN_LIST",
    "OPEN_ASK_ID",
    "OPEN_PREVIEW_ID",
    "PANEL_EDIT",
    "PANEL_PREVIEW",
    "STEPS_CARD_ID",
    "STEP_PANEL_ID",
    "STEP_TITLE_ID",
    "TOOLBAR_ELEMENT_ID",
    "WAY_ROW_ID",
    "MenuMapView",
]
