"""What asks before unsaved changes are lost: the browser's own warning on closing or
reloading the tab (`close_guard`; the browser words it, and in-app navigation never shows
it), and the page's own question when a link of the app is tapped (`link_guard`).
"""

from __future__ import annotations

from typing import Any

import reflex as rx

#: Every guard of the app, one listener each (`window.<name>`).
PUBLISH_GUARD = "__qPubGuard"
MENU_GUARD = "__qWaGuard"
CLIP_GUARD = "__qClipGuard"
CLOSED_GUARD = "__qClosedGuard"


def guard_scripts(name: str) -> tuple[str, str]:
    """`(arm, disarm)` scripts for the guard kept in `window.<name>`; both are idempotent.
    Each name is its own listener: disarming one leaves the others."""
    arm = (
        f"window.{name} = window.{name} || function (e) {{ e.preventDefault(); "
        "e.returnValue = ''; return ''; }; "
        f"window.addEventListener('beforeunload', window.{name});"
    )
    disarm = f"if (window.{name}) {{ window.removeEventListener('beforeunload', window.{name}); }}"
    return arm, disarm


def disarm_all_script() -> str:
    """For a full navigation that must not be cancelled: it already destroyed something."""
    names = (PUBLISH_GUARD, MENU_GUARD, CLIP_GUARD, CLOSED_GUARD)
    return " ".join(guard_scripts(name)[1] for name in names)


def close_guard(unsaved: rx.Var[bool], name: str) -> rx.Component:
    """Armed while `unsaved` holds and this is on screen: it disarms when the value turns
    false and when the owner leaves the page, with no handler having to remember it."""
    arm, disarm = guard_scripts(name)
    return rx.cond(
        unsaved,
        rx.box(display="none", on_mount=rx.call_script(arm), on_unmount=rx.call_script(disarm)),
        rx.fragment(),
    )


def link_guard(unsaved: rx.Var[bool], name: str, on_leave: Any) -> rx.Component:
    """While `unsaved` holds, a tap on a link of the app does not navigate: `on_leave` gets
    its address and the page decides. A link opened in another tab is left alone."""
    key, button_id = f"{name}Link", f"{name}-leave"
    arm = f"""
window.{key} = window.{key} || function (e) {{
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const a = e.target && e.target.closest ? e.target.closest('a[href^="/"]') : null;
  const ask = document.getElementById('{button_id}');
  if (!a || !ask || a.target === '_blank') return;
  e.preventDefault();
  e.stopPropagation();
  window.{key}Href = a.getAttribute('href');
  ask.click();
}};
document.addEventListener('click', window.{key}, true);
"""
    disarm = f"if (window.{key}) {{ document.removeEventListener('click', window.{key}, true); }}"
    return rx.cond(
        unsaved,
        rx.box(
            rx.el.button(
                id=button_id,
                type="button",
                tab_index=-1,
                aria_hidden="true",
                on_click=rx.call_script(f"window.{key}Href || ''", callback=on_leave),
            ),
            display="none",
            on_mount=rx.call_script(arm),
            on_unmount=rx.call_script(disarm),
        ),
        rx.fragment(),
    )
