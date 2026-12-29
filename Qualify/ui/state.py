"""Shell state: the zen (collapsed) sidebar, and the mobile drawer.

Deliberately server-side session state, not client storage: the logout-hygiene ruling
forbids persisting business data in the browser outside tenant-namespaced keys, and a
Reflex state var already survives navigation within the session — which is the memory
the mode actually needs. Nothing here is tenant data, so logout does not have to reset
it (a fresh login simply starts expanded).

``mobile_open`` is separate from ``zen``: zen is a desktop density preference (icons
only, sidebar still always visible, still pushes the page panel); the mobile drawer is
an on/off overlay that never pushes the panel (there is no room to push on a phone
width) — see the ``@media`` rules in ``assets/qualify.css`` under ``.q-sidebar``.
Reported 2026-09-23: on a phone viewport the sidebar and the page panel were rendering
side by side with no way to collapse either, so a narrow phone showed a sliver of each
and the "Stories" upload dropzone was too cramped to use.
"""

from __future__ import annotations

import reflex as rx

#: Where focus goes when the phone's «Más» drawer opens: its own «Cerrar el menú». The
#: closed drawer is `visibility: hidden` and a hidden button takes no focus, so on a slow
#: phone it tries again (up to 20 times, 1.2 s) until the open class has landed.
FOCUS_DRAWER_CLOSE = (
    "(function go(n){setTimeout(function(){"
    "var b=document.querySelector('#q-sidebar .q-rail-close');if(!b)return;b.focus();"
    "if(document.activeElement!==b&&n>1)go(n-1);},60)})(20)"
)
#: Where focus goes back when the drawer closes from its ×: the «Más» that opened it.
MORE_ID = "q-more"
FOCUS_MORE = f"var b=document.getElementById('{MORE_ID}');if(b)b.focus();"
#: Where focus goes back when the suggestions column closes (its ×, or Alt+S).
FOCUS_ASSIST_TOGGLE = "var b=document.getElementById('q-assist-toggle');if(b)b.focus();"


class NavState(rx.State):
    """Whether the sidebar is collapsed to icons (``zen``) or, on a phone-width
    viewport, open as an overlay drawer (``mobile_open``); and the «Qualify te sugiere»
    panel (m-25249766): ``assist_closed`` is the desktop column (open unless the owner
    closed it — founder, 2026-12-06, decision 4), ``assist_sheet`` the docked sheet of a
    narrower window, which always starts folded. ``assist_opened``: the owner opened it
    on purpose, so a page whose panel starts closed while it has nothing to suggest
    (``assistant_panel(idle=…)``, m-25249767) keeps it open. Session memory, like ``zen``:
    the logout-hygiene guard keeps the browser's storage empty (test_auth_state)."""

    zen: bool = False
    mobile_open: bool = False
    #: The page load the drawer was opened on: after a reload it is closed
    #: (`layout.drawer_open`), whatever ``mobile_open`` still says.
    mobile_page_load: str = ""
    assist_closed: bool = False
    assist_sheet: bool = False
    assist_opened: bool = False

    @rx.event
    def toggle_zen(self) -> None:
        self.zen = not self.zen

    @rx.event
    def toggle_mobile_nav(self, page_load: str = "") -> rx.event.EventSpec | None:
        self.mobile_open = not (self.mobile_open and self.mobile_page_load == page_load)
        self.mobile_page_load = page_load
        # The drawer is a dialog in all but name: opening it moves the focus inside.
        return rx.call_script(FOCUS_DRAWER_CLOSE) if self.mobile_open else None

    @rx.event
    def toggle_assist(self) -> rx.event.EventSpec | None:
        if self.assist_closed:
            self.assist_closed = False
            return None
        # Closing from «Sugerencias» or Alt+S: same as the ×, focus back on the toggle.
        self.assist_closed = True
        self.assist_opened = False
        self.assist_sheet = False
        return rx.call_script(FOCUS_ASSIST_TOGGLE)

    @rx.event
    def toggle_assist_shown(self, shown_closed: bool) -> rx.event.EventSpec | None:
        """«Sugerencias» on a page whose column may start closed while idle: it flips
        what the owner SEES (``shown_closed``), not just ``assist_closed``."""
        if shown_closed:
            self.assist_closed = False
            self.assist_opened = True
            return None
        self.assist_closed = True
        self.assist_opened = False
        self.assist_sheet = False
        return rx.call_script(FOCUS_ASSIST_TOGGLE)

    @rx.event
    def close_assist(self) -> rx.event.EventSpec:
        # A column closed on a desktop stays folded if the window narrows to the sheet.
        self.assist_closed = True
        self.assist_opened = False
        self.assist_sheet = False
        return rx.call_script(FOCUS_ASSIST_TOGGLE)

    @rx.event
    def toggle_assist_sheet(self) -> None:
        self.assist_sheet = not self.assist_sheet

    @rx.event
    def fold_assist_sheet(self) -> None:
        """Every page opens with the sheet folded (§11.4): the panel calls it on mount."""
        self.assist_sheet = False

    @rx.event
    def close_mobile_nav(self) -> None:
        self.mobile_open = False
