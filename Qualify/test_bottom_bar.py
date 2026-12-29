"""m-24842964 (NAV-7, docs/design-system.md §4.4): the phone's bottom bar.

Offline: the bar is the sidebar's own four entries + «Más» (same icon and route, N1;
«Crear» the one short form), its counts come from `NAV_COUNTERS`, it is rendered by
the shell only with the rail, after <main>, and the CSS keeps it to ≤ 640 px with
44 px targets and no hover-only rule (N12).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from Qualify.ui import layout

_CSS = (Path(__file__).parent.parent / "assets" / "qualify.css").read_text(encoding="utf-8")


def _has(rendered: str, text: str) -> bool:
    """Whether ``text`` is in a rendered tree, plain or with its accents escaped."""
    escaped = json.dumps(text)[1:-1]
    return any(form in rendered for form in (text, escaped, escaped.replace("\\", "\\\\")))


def _sidebar_entry(label: str) -> layout.Item:
    return next(item for item in layout.NAV_ITEMS if item[0] == label)


def test_four_accesses_then_more() -> None:
    assert [label for label, *_ in layout.NAV_BOTTOM] == [
        "Inicio",
        "Por responder",
        "Crear",
        "Tu semana",
    ]
    rendered = str(layout._bottom_bar().render())
    for label, *_ in [*layout.NAV_BOTTOM, (layout.MORE_LABEL,)]:
        assert _has(rendered, label)
    # Four links and one button — five cells, nothing more.
    assert rendered.count("q-bottom-cell") == 5


def test_same_icon_and_route_as_the_sidebar() -> None:
    for label, source, icon, route in layout.NAV_BOTTOM:
        _label, side_icon, side_route, enabled = _sidebar_entry(source)
        assert (icon, route) == (side_icon, side_route)
        assert enabled
        # Only one short form is allowed on the bar.
        assert label == layout.BOTTOM_BAR_SHORT_FORM.get(source, source)
    assert layout.BOTTOM_BAR_SHORT_FORM == {"Crear publicación": "Crear"}


def test_counts_come_from_the_menu() -> None:
    for _label, source, _icon, _route in layout.NAV_BOTTOM:
        if source in ("Por responder", "Tu semana"):
            assert source in layout.NAV_COUNTERS
    assert set(layout.MORE_COUNTED) <= set(layout.NAV_COUNTERS)
    # What «Más» counts is never on the bar itself (no pending counted twice).
    on_bar = {source for _l, source, _i, _r in layout.NAV_BOTTOM}
    assert not on_bar & set(layout.MORE_COUNTED)
    # WhatsApp chats are already inside «Por responder»: «Más» never repeats them.
    assert layout.MORE_COUNTED == ("Por aprobar",)
    rendered = str(layout._bottom_bar().render())
    assert "respond_badge" in rendered and "schedule_badge" in rendered
    assert "respond_aria" in rendered and "schedule_aria" in rendered


def test_more_opens_the_drawer_as_a_button() -> None:
    rendered = str(layout._bottom_bar().render())
    assert "toggle_mobile_nav" in rendered
    assert "aria-expanded" in rendered or "ariaExpanded" in rendered
    assert layout.SIDEBAR_ID in rendered
    assert layout.SIDEBAR_ID in str(layout.sidebar().render())


def test_nav_is_labelled_and_marks_the_current_page() -> None:
    rendered = str(layout._bottom_bar().render())
    assert _has(rendered, "Accesos rápidos")
    assert "page" in rendered  # aria-current
    # «Tu semana» stays active on its own views (/planner/…).
    assert '"/planner/"' in rendered


def test_shell_renders_the_bar_after_main_only_with_the_rail() -> None:
    import reflex as rx

    with_rail = str(layout.app_shell(rx.text("x")).render())
    assert "q-bottom-bar" in with_rail
    assert with_rail.index('"main"') < with_rail.index("q-bottom-bar")
    without = str(layout.app_shell(rx.text("x"), rail=False).render())
    assert "q-bottom-bar" not in without
    # The ☰ button it replaced is gone.
    assert "q-mobile-nav-toggle" not in with_rail
    assert not hasattr(layout, "_mobile_nav_toggle")


def _block(media: str) -> str:
    """Every CSS rule inside `@media (<media>)` blocks, concatenated."""
    out = []
    for match in re.finditer(re.escape(f"@media ({media})") + r"\s*\{", _CSS):
        depth, i = 1, match.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(_CSS[i], 0)
            i += 1
        out.append(_CSS[match.end() : i])
    return "\n@@\n".join(out)


def test_css_only_on_phones_with_thumb_targets() -> None:
    # Hidden by default (desktop), shown and fixed only at ≤ 640 px.
    assert re.search(r"\.q-bottom-bar \{\s*display: none;", _CSS)
    phone = _block("max-width: 640px")
    assert ".q-bottom-bar:not(.q-bottom-bar--demo)" in phone
    assert "position: fixed" in phone
    assert "env(safe-area-inset-bottom" in phone
    # The panel reserves the bar's height so it never covers content.
    assert ".q-page-body" in phone and "--q-bottom-bar-h" in phone
    # N12: the whole cell is at least 44 px tall (56 px).
    cell = re.search(r"\.q-bottom-link \{([^}]*)\}", _CSS)
    assert cell is not None
    height = re.search(r"min-height: (\d+)px", cell.group(1))
    assert height is not None and int(height.group(1)) >= 44
    # No hover-only rule outside `@media (hover: hover)`.
    outside_hover = _CSS
    for block in _block("hover: hover").split("\n@@\n"):
        outside_hover = outside_hover.replace(block, "")
    assert ".q-bottom-link:hover" not in outside_hover
    # Opaque, never glass.
    bar_rules = re.findall(r"\.q-bottom-[a-z-]+[^{]*\{([^}]*)\}", _CSS)
    assert not any("backdrop-filter" in rule for rule in bar_rules)


def test_viewport_declares_the_safe_area() -> None:
    source = (Path(__file__).parent / "Qualify.py").read_text(encoding="utf-8")
    assert "viewport-fit=cover" in source


def test_the_short_form_speaks_the_menu_name() -> None:
    # «Crear» is shown, «Crear publicación» is spoken: one name per place (N1).
    rendered = str(layout._bottom_bar().render())
    assert _has(rendered, "Crear publicación")
    assert "more_urgent" not in rendered


def test_labels_never_cut_a_word_in_half() -> None:
    rule = _CSS[_CSS.index(".q-bottom-label {") :]
    rule = rule[: rule.index("}")]
    assert "word-break: keep-all" in rule
    assert "break-word" not in rule


def test_the_closed_menu_casts_no_shadow() -> None:
    """m-25385504: off screen, the drawer's 120 px shadow still tinted the left of every
    screen. Only the open drawer has it, and it fades with the slide."""
    phone = _block("max-width: 640px")
    closed = re.search(r"\n  \.q-sidebar \{(.*?)\n  \}", phone, re.DOTALL)
    opened = re.search(r"\n  \.q-sidebar\.q-mobile-open \{(.*?)\n  \}", phone, re.DOTALL)
    assert closed is not None and opened is not None
    assert "box-shadow:" not in closed.group(1)
    assert "box-shadow var(--q-dur)" in closed.group(1)
    assert "box-shadow: var(--q-elev-overlay);" in opened.group(1)


# ── «Más» is one press of «atrás» (m-25434921) ───────────────────────────────────────

_DRAWER_HARNESS = r"""
// [Inicio, Tu semana]; the browser's own `go` lands later, on `land()`, as a real one.
const stack = [{href: 'http://q/', state: {idx: 0}}, {href: 'http://q/planner', state: {idx: 1}}];
let at = 1, open = false, observer = null, router = 0, closes = 0;
const pops = [], pending = [], keys = [];
const sync = () => {
  window.location = {href: stack[at].href}; window.history.state = stack[at].state;
};
const write = (state, url) => ({href: new URL(url || stack[at].href, stack[at].href).href, state});
const window = {
  addEventListener(type, fn) { if (type === 'popstate') pops.push(fn); },
  matchMedia: () => ({matches: true, addEventListener() {}}),
  history: {
    state: null,
    pushState(st, _t, url) {
      const e = write(st, url); stack.length = at + 1; stack.push(e); at++; sync();
    },
    replaceState(st, _t, url) { stack[at] = write(st, url); sync(); },
    go(n) { pending.push(n); },
  },
};
const land = () => {
  while (pending.length) {
    const to = at + pending.shift();
    if (to < 0 || to >= stack.length) continue;
    at = to; sync();
    const ev = {stopped: false, stopImmediatePropagation() { this.stopped = true; }};
    for (const fn of [...pops]) if (!ev.stopped) fn(ev);
  }
};
const nav = {getAttribute: () => String(open)};
const set = (v) => { open = v; observer(); };            // the server's answer
const document = {
  documentElement: {}, addEventListener() {}, getElementById: () => nav,
  querySelector: () => (open ? {click() { closes++; set(false); }} : null),
};
class MutationObserver { constructor(cb) { observer = cb; } observe() {} }
const timers = [];
const setTimeout = (fn) => timers.push(fn);
const clearTimeout = (id) => { if (id) timers[id - 1] = () => {}; };
const late = () => { for (const fn of [...timers]) fn(); };
const phoneBack = () => { pending.push(-1); land(); };  // the browser's own, not a script's
const tap = (url) => window.history.pushState({idx: (window.history.state.idx || 0) + 1}, '', url);
sync();
%SCRIPT%
window.addEventListener('popstate', () => { router++; });
"""


def _drawer(steps: str, runs: int = 1) -> dict:
    from Qualify.test_route_history import _node
    from Qualify.ui.drawer_history import DRAWER_HISTORY
    from Qualify.ui.layout import ASSIST_POP_HOOK

    script = _DRAWER_HARNESS.replace("%SCRIPT%", ASSIST_POP_HOOK + DRAWER_HISTORY * runs)
    out = _node(
        script + steps + "\nconsole.log(JSON.stringify({router, open, at,"
        " here: stack[at].href.slice(8), before: stack.slice(0, at).map(e => e.href.slice(8)),"
        " idx: stack[at].state.idx, mark: !!stack[at].state.qMenu}));"
    )
    assert isinstance(out, dict)
    return out


_ON_PLANNER = {
    "router": 0,
    "open": False,
    "at": 1,
    "here": "/planner",
    "before": ["/"],
    "idx": 1,
    "mark": False,
}
_ON_DRAFTS = {
    "router": 0,
    "open": False,
    "at": 2,
    "here": "/drafts",
    "before": ["/", "/planner"],
    "idx": 2,
    "mark": False,
}


def test_back_and_every_other_close_land_on_the_same_screen_unseen() -> None:
    opened = _drawer("set(true);")
    assert opened["at"] == 2 and opened["mark"] and opened["here"] == "/planner"
    assert _drawer("set(true); phoneBack();") == _ON_PLANNER
    assert _drawer("set(true); set(false); land();") == _ON_PLANNER
    # opened again before our «back» landed: open, with its entry
    again = _drawer("set(true); set(false); set(true); land();")
    assert again["open"] and again["mark"] and again["at"] == 2
    assert _drawer("set(true); set(false); set(true); set(false); land();") == _ON_PLANNER
    # «adelante» onto the closed menu's entry steps off it
    assert _drawer("set(true); phoneBack(); pending.push(1); land();") == _ON_PLANNER


def test_a_link_leaves_no_entry_whichever_answer_is_first() -> None:
    for order in (
        "tap('/drafts'); set(false); land();",  # the router first
        "set(false); tap('/drafts'); land();",  # «closed» first, our «back» still flying
        "set(false); land(); tap('/drafts');",  # our «back» already landed
    ):
        assert _drawer("set(true);" + order) == _ON_DRAFTS, order
        back = _drawer("set(true);" + order + "phoneBack();")
        assert back == {**_ON_PLANNER, "router": 1}, order
    # a server's redirect with the menu open closes it: it never stays over the new page
    assert _drawer("set(true); tap('/drafts');") == _ON_DRAFTS


def test_the_link_of_the_same_page_leaves_no_entry() -> None:
    # the router replaces instead of pushing when the address does not change
    same = "window.history.replaceState({idx: 1, key: 'n'}, '', '/planner');"
    for order in (same + "set(false); land();", "set(false);" + same + "land();"):
        assert _drawer("set(true);" + order) == _ON_PLANNER, order


def test_a_write_under_the_open_menu_reaches_its_screen() -> None:
    # a flow writes `?paso=1` late, copying the state it finds
    late = "window.history.replaceState({...window.history.state}, '', '/planner?paso=1');"
    for close in ("phoneBack();", "set(false); land();"):
        out = _drawer("set(true);" + late + close)
        assert out == {**_ON_PLANNER, "here": "/planner?paso=1"}, close


def test_a_screen_going_back_skips_the_menus_entry() -> None:
    out = _drawer("set(true); window.history.back(); land();")
    assert out["here"] == "/" and out["router"] == 1 and out["open"] is False


def test_a_link_after_an_address_written_under_the_open_menu_keeps_both() -> None:
    # `data_post_state`: drops `?falta=1` from the address, then redirects
    written = "set(true); window.history.replaceState({idx: 1}, '', '/planner?a=1');"
    out = _drawer(written + "tap('/drafts'); land();")
    assert out == {**_ON_DRAFTS, "before": ["/", "/planner?a=1"]}


def test_a_back_that_never_lands_is_not_waited_for() -> None:
    # nothing three entries below: the browser stays, and the next close still goes back
    assert _drawer("set(true); window.history.go(-3); land(); late(); set(false); land();") == (
        _ON_PLANNER
    )
    # closed before we stopped waiting
    assert _drawer("set(true); window.history.go(-3); land(); set(false); late(); land();") == (
        _ON_PLANNER
    )


def test_a_screens_own_back_over_the_sheet_is_heard() -> None:
    """[…, Tu semana, its «Sugerencias», the menu]: two below is the same address and
    `idx` as one below, and the sheet folds on that pop."""
    sheet = "window.history.pushState({idx: 1, qAssistSheet: 'http://q/planner'}, '');"
    heard = "window.__qAssistPop = () => { router = 100; };"
    out = _drawer(sheet + heard + "set(true); window.history.back(); land();")
    assert out["at"] == 1 and out["router"] == 101 and out["open"] is False


def test_a_full_navigation_waits_for_the_menus_entry() -> None:
    # what `switch_script` does: `location.replace` takes the place of the entry it is on
    leave = (
        "let runs = 0; const leave = () => window.__qAfterMenu(() => {"
        " runs++; stack[at] = {href: 'http://q/cambiar', state: {idx: 1}}; sync(); });"
    )
    gone = {**_ON_PLANNER, "here": "/cambiar"}
    assert _drawer(leave + "leave();") == gone  # no menu: at once
    assert _drawer(leave + "set(true); leave(); if (runs) throw 1; land(); late();") == {
        **gone,
        "open": True,  # nothing was pressed: no event leaves the page
    }
    # our «back» already flying, landed, or a foreign pop first: never the router's
    assert _drawer(leave + "set(true); set(false); leave(); land(); late();") == gone
    assert _drawer(leave + "set(true); set(false); land(); leave(); late();") == gone
    out = _drawer(leave + "set(true); window.history.back(); leave(); land(); late();")
    assert out["here"] == "/cambiar" and out["router"] == 0
    # the pop never lands: it runs all the same, and once
    out = _drawer(
        leave + "set(true); leave(); pending.length = 0; late(); if (runs !== 1) throw 1;"
        " phoneBack(); late(); if (runs !== 1) throw 1;"
    )
    assert out["router"] == 0


def test_with_the_menu_never_used_history_is_the_browsers() -> None:
    out = _drawer(
        "window.history.replaceState({idx: 1, key: 'r'}, '', '/planner?a=1'); tap('/drafts');"
        " window.history.pushState(null, '', '/x'); window.history.back(); land();"
        " window.history.go(-1); land(); window.history.go(1); land();"
    )
    assert out == {**_ON_DRAFTS, "router": 3, "before": ["/", "/planner?a=1"]}


def test_the_script_running_twice_changes_nothing() -> None:
    once = _drawer("set(true); set(false); land(); tap('/drafts');")
    twice = _drawer("set(true); set(false); land(); tap('/drafts');", runs=2)
    assert once == twice == _ON_DRAFTS
    assert _drawer("set(true); phoneBack();", runs=2) == _ON_PLANNER


def test_the_drawer_is_open_only_on_the_page_load_that_opened_it() -> None:
    from Qualify.ui.state import NavState

    state = NavState()
    toggle = NavState.toggle_mobile_nav.fn
    assert toggle(state, "one") is not None and state.mobile_open
    # reloaded: the browser shows it closed, so the first tap opens it
    assert toggle(state, "two") is not None and state.mobile_open
    assert toggle(state, "two") is None and not state.mobile_open
    shown = str(layout.drawer_open())
    assert "mobile_open" in shown and "mobile_page_load" in shown and "__qRouteDocument" in shown
    assert "data-mobile-open" in str(layout.sidebar().render())


def test_the_drawer_script_is_in_the_head_after_the_hook() -> None:
    from Qualify.Qualify import app

    first = str(app.head_components[0])
    assert first.index("__qAssistPop") < first.index("qMenu:")
