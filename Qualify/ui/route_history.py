"""Restore in-place route state on browser back/forward (PASOS-3, m-24852246).

pushState deliberately avoids navigation, so React Router may still remember the
entry before a tab/detail was opened. A POP to that same entry can then skip on_load.
The mounted route owns one explicit, idempotent handler reading the live address.
"""

from __future__ import annotations

import json
from typing import Any

import reflex as rx

from .flow_history import _FLOW_INSTALL_SCRIPT
from .steps_vm import DOCUMENT_JS

_POP_SCRIPT = (
    # `__qFlowBackOpening`: the flow on screen when a button asked for this «atrás», which lands
    # later, maybe with another one on screen. The browser's own arrow has none.
    # `__qFlowBackThen`: a close that waited for it (`nav_url.close_flow_script`). When it goes
    # back again, that second «atrás» is the one to restore.
    "if (!window.__qRoutePop) { window.__qRoutePop = true;"
    " window.addEventListener('popstate', () => { window.__qFlowRouteNode = null;"
    " const then = window.__qFlowBackThen; window.__qFlowBackThen = null; if (then?.()) return;"
    " window.__qFlowLeft = window.__qFlowBackOpening; window.__qFlowBackOpening = null;"
    " window.setTimeout(() => document.querySelector('main.q-panel .q-route-pop')?.click(), 0);"
    " }); }"
)


_LEASE_SCRIPT = """(() => {
 const node = document.querySelector('main.q-panel .q-route-pop');
 if (!node) return {};
 DOCUMENT;
 window.__qRouteSequence = (window.__qRouteSequence || 0) + 1;
 node.dataset.historyLease = window.__qRouteDocument + ':' + window.__qRouteSequence;
 window.__qFlowRouteNode = null;
 const opening = window.__qFlowLeft ??
   (document.querySelector('main.q-panel .q-flow-sync')?.dataset.opening || '');
 return {visit: node.dataset.historyLease, href: window.location.href, opening};
})()""".replace("DOCUMENT", DOCUMENT_JS)


def history_ack_value(lease: dict) -> str:
    value = lease.get("visit", "") if isinstance(lease, dict) else ""
    return value if isinstance(value, str) else ""


def visit_document(lease: dict | None) -> str:
    """The page load a visit belongs to (`DOCUMENT_JS`), "" when it does not say."""
    return history_ack_value(lease or {}).rpartition(":")[0]


def visit_opening(lease: dict | None) -> str:
    """The `opening` of the flow that an «atrás» leaves: the one on screen when a button asked
    for it, or when the visit began."""
    value = lease.get("opening", "") if isinstance(lease, dict) else ""
    return value if isinstance(value, str) else ""


def route_history_ready(path: str, lease: dict, own: tuple[str, ...] = ()) -> rx.event.EventSpec:
    """Only the backend ACK for this exact DOM visit and address can arm writes. `own` names
    the parameters the route itself writes while that ACK is on its way: the address is then
    compared without them, and whatever the order of the rest."""
    visit = history_ack_value(lease)
    href = lease.get("href", "") if isinstance(lease, dict) else ""
    moved = f"window.location.href !== {json.dumps(href)}"
    if own:
        moved = (
            "((a, b) => { const bare = (x) => { const u = new URL(x);"
            f" {json.dumps(list(own))}.forEach((k) => u.searchParams.delete(k));"
            " u.searchParams.sort(); return u.href; }; return bare(a) !== bare(b); })"
            f"(window.location.href, {json.dumps(href)})"
        )
    return rx.call_script(
        "(() => { const node = document.querySelector('main.q-panel .q-route-pop');"
        f" if (!node || node.dataset.historyLease !== {json.dumps(visit)}) return;"
        f" if ({moved}) return;"
        f" if (window.location.pathname.replace(/\\/$/, '') !== {json.dumps(path)}) return;"
        " window.__qFlowLeft = null;"  # this «atrás» is over
        " window.__qFlowRouteNode = node; window.__qFlowSync?.(); })();"
    )


def route_history(
    on_pop: Any, *, ack: str | rx.Var[str] = "", on_leave: Any | None = None
) -> rx.Component:
    return rx.el.button(
        type="button",
        hidden=True,
        tab_index=-1,
        aria_hidden="true",
        class_name="q-route-pop",
        custom_attrs={"data-history-ack": ack},
        on_click=rx.call_script(_LEASE_SCRIPT, callback=on_pop),
        on_mount=[
            rx.call_script(_POP_SCRIPT + _FLOW_INSTALL_SCRIPT),
            rx.call_script(_LEASE_SCRIPT, callback=on_pop),
        ],
        **({"on_unmount": on_leave} if on_leave is not None else {}),
    )
