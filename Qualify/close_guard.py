"""The browser's own «leave the site?» warning before closing or reloading the tab.

The browser words it. It never shows on in-app navigation: that does not unload the page.
"""

from __future__ import annotations

import reflex as rx

#: Every guard of the app, one listener each (`window.<name>`).
PUBLISH_GUARD = "__qPubGuard"
MENU_GUARD = "__qWaGuard"
CLIP_GUARD = "__qClipGuard"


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
    return " ".join(guard_scripts(name)[1] for name in (PUBLISH_GUARD, MENU_GUARD, CLIP_GUARD))


def close_guard(unsaved: rx.Var[bool], name: str) -> rx.Component:
    """Armed while `unsaved` holds and this is on screen: it disarms when the value turns
    false and when the owner leaves the page, with no handler having to remember it."""
    arm, disarm = guard_scripts(name)
    return rx.cond(
        unsaved,
        rx.box(display="none", on_mount=rx.call_script(arm), on_unmount=rx.call_script(disarm)),
        rx.fragment(),
    )
