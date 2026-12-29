"""The menu map, our only wrapper of React Flow (m-25434828). Not on any screen yet.

The small `menu_map.jsx` travels with the page; `menu_map_canvas.jsx` (React Flow and its
styles) is downloaded when the component is first mounted. The npm pin is in `rxconfig.py`,
so the lock keeps it while no screen mounts the map. Mount it only with `menu_map(...)` data,
inside a box with a height.
"""

from __future__ import annotations

from typing import Any

import reflex as rx

_LOADER = rx.asset("menu_map.jsx", shared=True)
rx.asset("menu_map_canvas.jsx", shared=True)


class MenuMap(rx.Component):
    library = _LOADER.importable_path
    tag = "MenuMap"

    nodes: rx.Var[list[dict[str, Any]]]
    edges: rx.Var[list[dict[str, str]]]
    direction: rx.Var[str]  # "LR" or "TB", the one the positions were made for
    step_width: rx.Var[int]
    step_height: rx.Var[int]
