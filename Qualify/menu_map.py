"""The menu map, our only wrapper of React Flow (m-25434828, m-25434829, m-25434838,
m-25434835, m-25434836).

The small `menu_map.jsx` travels with the page; `menu_map_canvas.jsx` (React Flow and the
styles) is downloaded when the component is first mounted. The npm pin is in `rxconfig.py`,
so the lock keeps it. Mount it only with `menu_map_vm` data, inside a box with a height and
with a `key` that changes with the menu or its version.
"""

from __future__ import annotations

from typing import Any

import reflex as rx
from reflex_base.event import passthrough_event_spec

_LOADER = rx.asset("menu_map.jsx", shared=True)
rx.asset("menu_map_canvas.jsx", shared=True)
rx.asset("menu_map_canvas.css", shared=True)
rx.asset("menu_map_moves.mjs", shared=True)


class MenuMap(rx.Component):
    library = _LOADER.importable_path
    tag = "MenuMap"

    picture: rx.Var[dict[str, Any]]  # `map_picture`: send it again only with a new shape
    texts: rx.Var[dict[str, dict[str, Any]]]  # `MapDraft.texts`, as of that picture
    patch: rx.Var[dict[str, dict[str, Any]]]  # `changed_texts` over `texts`, while typing
    selected: rx.Var[str]  # a step id, or ""; a change made elsewhere brings it into view

    editing: rx.Var[str]  # the step open in the editor, or ""
    entry: rx.Var[str]  # the kind of way in open in the editor, or ""
    entry_key: rx.Var[str]  # the one of that kind that was tapped, or ""
    testing: rx.Var[bool]  # whether the test conversation is beside the map
    moves: rx.Var[dict[str, Any]]  # `map_moves`: where the steps were left, and the last answer

    #: `map_place`: where the test conversation is (m-25434837), or {}. A new `turn` brings it into
    #: view when it is out of sight; a new `landing` opens the map there, with the focus.
    place: rx.Var[dict[str, Any]]

    edits: rx.Var[bool]  # whether steps are connected here: `texts` made with `edits`
    said: rx.Var[dict[str, Any]]  # `map_said`: what the last change did, or a question
    kinds: rx.Var[list[list[str]]]  # [kind, name] of the steps that can be added

    # One message per finished action. Moving around, zooming and hovering send none.
    on_select: rx.EventHandler[passthrough_event_spec(str)]  # a step id
    on_edit: rx.EventHandler[passthrough_event_spec(str)]  # a step id, which is selected too
    on_entry: rx.EventHandler[passthrough_event_spec(str, int)]  # an entry key, its row or -1
    #: On release: {step id: [x, y]} of all that moved, the number of the message and `moves.menu`.
    on_move: rx.EventHandler[passthrough_event_spec(dict[str, Any], int, str)]
    #: «Ordenar automáticamente»: its number, counted with those of `on_move`, and `moves.menu`.
    on_tidy: rx.EventHandler[passthrough_event_spec(int, str)]
    #: With `edits` (m-25434835), all ids: step, exit and the step it leads to; step and exit.
    on_connect: rx.EventHandler[passthrough_event_spec(str, str, str)]
    on_disconnect: rx.EventHandler[passthrough_event_spec(str, str)]
    on_start: rx.EventHandler[passthrough_event_spec(str)]
    #: The kind of the new step, and the step and the exit that lead to it. The last one: whether
    #: the owner said yes to the question of `said`.
    on_add: rx.EventHandler[passthrough_event_spec(str, str, str, bool)]
    #: On a computer, with or without `edits`: a step, and that same yes.
    on_remove: rx.EventHandler[passthrough_event_spec(str, bool)]
    on_undo: rx.EventHandler[passthrough_event_spec(int)]  # `said.serial`
    on_fail: rx.EventHandler[rx.event.no_args_event_spec]  # its notice is on screen
    on_ready: rx.EventHandler[rx.event.no_args_event_spec]  # drawn after a failure
    #: Whether it is under `lg`, when `picture` is not the one of that width: it waits for it.
    on_width: rx.EventHandler[passthrough_event_spec(bool)]
