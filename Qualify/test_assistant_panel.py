"""m-25249766 (docs/design-system.md §11.4): «Qualify te sugiere» — the panel, its
header toggle, the suggestion card, the shell slot and the NavState handlers behind them.
Pure component construction and plain state calls: offline."""

from __future__ import annotations

import json
from pathlib import Path

import reflex as rx

from Qualify.ui import app_shell, assistant_panel, assistant_toggle, layout, suggestion_card
from Qualify.ui.primitives import ASSIST_ID, ASSIST_TOGGLE_ID, _count_tag
from Qualify.ui.state import FOCUS_ASSIST_TOGGLE, FOCUS_MORE, MORE_ID, NavState


def _has(rendered: str, text: str) -> bool:
    escaped = json.dumps(text)[1:-1]
    return any(form in rendered for form in (text, escaped, escaped.replace("\\", "\\\\")))


def test_panel_is_a_labelled_aside_with_both_layouts() -> None:
    out = str(assistant_panel(rx.text("idea"), count="2"))
    assert '"aside"' in out and f'id:"{ASSIST_ID}"' in out
    assert _has(out, "Sugerencias de Qualify")  # the landmark's name
    assert "q-assist-peek" in out and "q-assist-head" in out and "q-assist-body" in out
    assert _has(out, "Cerrar sugerencias")
    assert "data-open" in out and "data-sheet" in out
    # Folded again on every page: the panel mounts with each page.
    assert "on_mount" in assistant_panel(rx.text("idea")).event_triggers


def test_toggle_is_a_real_button_wired_to_the_panel() -> None:
    out = str(assistant_toggle(count="3"))
    assert f'id:"{ASSIST_TOGGLE_ID}"' in out and 'type:"button"' in out
    assert f'"aria-controls":"{ASSIST_ID}"' in out and "aria-expanded" in out
    assert "toggle_assist" in out and "q-assist-toggle" in out
    assert "Alt+S" in out and '"aria-keyshortcuts":"Alt+S"' in out
    assert '"data-mac-title"' in out and _has(out, "Sugerencias (⌥ S)")  # on a Mac


def test_rail_logo_closes_the_panel_in_the_forced_rail_whatever_zen() -> None:
    # Re-review 1: no early return on `.q-zen`; the forced-rail query decides, and it is
    # the CSS block's own query (hover devices only, N1).
    keys = layout._ASSIST_KEYS
    assert "q-zen')" not in keys and "classList.contains" not in keys
    query = "(min-width: 900px) and (max-width: 1279px) and (hover: hover)"
    assert f"'{query}'" in keys
    # A closed column's × stays in the layout (visibility: hidden): it must not eat the
    # logo's click that expands the owner's zen.
    assert """#q-assist[data-open="true"] .q-assist-close""" in keys
    css = (Path(__file__).parents[1] / "assets" / "qualify.css").read_text(encoding="utf-8")
    assert f"@media {query} {{" in css


def test_count_tag_draws_nothing_for_zero_or_empty() -> None:
    assert _count_tag(None) == []
    assert _count_tag("") == []
    assert _count_tag("0") == []
    assert len(_count_tag("2")) == 1
    # A Var count is guarded in the browser, never drawn at 0 or empty.
    guarded = str(_count_tag(rx.Var.create("0"))[0])
    assert '=== ""?.valueOf' in guarded and '=== "0"?.valueOf' in guarded


def test_peek_strip_uses_the_guarded_count() -> None:
    assert "rt-Badge" not in str(assistant_panel(rx.text("x"), count="0"))


def test_suggestion_card_ai_mark_and_buttons() -> None:
    ai = str(suggestion_card("Idea 1", rx.text("x"), on_use=rx.toast("a"), on_other=rx.toast("b")))
    assert "LucideSparkles" in ai and 'color:"iris"' in ai
    assert _has(ai, "Usar esta idea") and _has(ai, "Otra sugerencia")

    plain = str(
        suggestion_card(
            "Se acabaron", rx.text("x"), use_label="Pedir más", on_use=rx.toast("a"), ai=False
        )
    )
    assert "LucideSparkles" not in plain and 'color:"iris"' not in plain  # no ✦
    assert not _has(plain, "Otra sugerencia")

    bare = str(suggestion_card("Idea", rx.text("x")))
    assert "rt-Button" not in bare  # no on_use / on_other → no button row


def test_shell_without_assistant_keeps_the_old_tree() -> None:
    without = str(app_shell(rx.text("x")).render())
    assert "q-work" not in without and "q-assist" not in without
    with_panel = str(app_shell(rx.text("x"), assistant=assistant_panel(rx.text("y"))).render())
    assert "q-work" in with_panel and with_panel.index("q-panel") < with_panel.index("q-assist")


def test_more_has_the_id_the_drawer_focus_goes_back_to() -> None:
    real = str(layout.bottom_bar_more(active=False))
    demo = str(layout.bottom_bar_more(active=False, interactive=False))
    assert f'id:"{MORE_ID}"' in real and f'id:"{MORE_ID}"' not in demo
    assert MORE_ID in FOCUS_MORE


def test_nav_state_assist_handlers() -> None:
    state = NavState()
    assert state.assist_closed is False and state.assist_sheet is False  # desktop: open

    state.assist_sheet = True
    spec = NavState.toggle_assist.fn(state)  # closing from «Sugerencias» / Alt+S
    assert state.assist_closed is True and state.assist_sheet is False
    assert spec is not None and FOCUS_ASSIST_TOGGLE in str(spec)

    assert NavState.toggle_assist.fn(state) is None  # opening keeps the focus where it is
    assert state.assist_closed is False

    state.assist_sheet = True
    spec = NavState.close_assist.fn(state)
    assert state.assist_closed is True and state.assist_sheet is False
    assert FOCUS_ASSIST_TOGGLE in str(spec)

    NavState.toggle_assist_sheet.fn(state)
    assert state.assist_sheet is True
    NavState.fold_assist_sheet.fn(state)
    assert state.assist_sheet is False
    assert state.assist_closed is True  # the desktop choice is not touched


def test_nav_state_drawer_moves_focus_in_on_open_only() -> None:
    state = NavState()
    assert NavState.toggle_mobile_nav.fn(state) is not None and state.mobile_open is True
    assert NavState.toggle_mobile_nav.fn(state) is None and state.mobile_open is False


# -- m-25249767: the first real screen (Crear) ------------------------------------------


def test_using_a_suggestion_folds_the_sheet_and_focuses_the_field() -> None:
    out = str(suggestion_card("Idea", rx.text("x"), on_use=rx.toast("a"), fills="q-field"))
    assert "fold_assist_sheet" in out and "q-field" in out and ".focus(" in out
    # touch screens: scroll and light the field, never focus it (the keyboard stays shut)
    assert "pointer: coarse" in out and "q-filled-flash" in out
    # a locked card cannot start the chain (the handler would ignore the press)
    locked = str(
        suggestion_card(
            "Idea", rx.text("x"), on_use=rx.toast("a"), fills="q-field", disabled=True, loading=True
        )
    )
    assert "disabled:true" in locked and "loading:true" in locked
    # touch: only the flash, the handler already scrolled the field
    assert "scrollIntoView" not in out
    # Without `fills` «Usar…» does only what the screen asked.
    assert "fold_assist_sheet" not in str(
        suggestion_card("Idea", rx.text("x"), on_use=rx.toast("a"))
    )


def test_back_folds_an_open_sheet_before_leaving() -> None:
    keys = layout._ASSIST_KEYS
    assert "__qAssistPop" in keys and "pushState" in keys and "leaveOurs()" in keys
    # Keyed to the address: a step's own pushState copies the state and must not count.
    assert "qAssistSheet === window.location.href" in keys
    assert "attributeFilter: ['data-sheet']" in keys


def test_compact_empty_state_and_more_options() -> None:
    from Qualify.ui import empty_state, more_options

    compact = str(empty_state("pen-line", "Vacío", "Algo", compact=True))
    assert '"h3"' in compact and "4rem" not in compact
    assert (
        str(empty_state("pen-line", "Título", "Algo")).count('["textAlign"] : "center"') == 2
    )  # title + body
    folded = str(
        more_options(
            rx.text("dentro"), is_open=rx.Var.create(False), on_toggle=rx.toast("t"), hint="pista"
        )
    )
    assert "opciones" in folded  # «Más opciones», escaped or not
    assert "aria-expanded" in folded and "pista" in folded


def test_step_head_carries_the_toggle() -> None:
    from Qualify.ui.steps import step_head

    head = str(
        step_head(
            "Qué decir",
            step=1,
            total=3,
            back_label="Inicio",
            back_href="/",
            tools=assistant_toggle(),
        )
    )
    assert ASSIST_TOGGLE_ID in head


def test_crear_hands_its_help_to_the_panel() -> None:
    from Qualify import content_generator as cg

    page = str(cg.generator_page())
    assert ASSIST_ID in page and page.count(ASSIST_TOGGLE_ID) >= 2  # step head + page header
    # §11.12-c: panel and toggle only on the wizard's steps (or with a counter at 0), never
    # in Galería, Variaciones or Descubrir ideas
    shown = str(cg._assist_shown())
    assert "gen_mode" in shown and "create_gallery_state" in shown and "gen_exhausted" in shown
    source = (Path(cg.__file__)).read_text(encoding="utf-8")
    assert "assistant=rx.cond(_assist_shown(), _create_assistant())" in source
    toggle = "rx.cond(_assist_shown(), assistant_toggle(idle=_assist_idle()))"
    assert source.count(toggle) == 2  # page header + head
    assert f"tools={toggle}" in source
    panel = str(cg._create_assistant())
    # the same handlers as before: no new model call
    assert "enhance_context" in panel and "choose_context_version" in panel
    assert "q-context-field" in panel and "fold_assist_sheet" in panel
    # the field keeps only the way back
    topic = str(cg._section_topic())
    assert "enhance_context(" not in topic.replace("undo_enhance_context", "")
    assert ".enhance_context" not in topic and "undo_enhance_context" in topic


def test_crear_starts_closed_on_a_step_with_nothing_to_suggest() -> None:
    """m-25418625: no context field and no counter at 0 = idle, for the panel and both
    toggles."""
    from Qualify import content_generator as cg

    idle = str(cg._assist_idle())
    assert "gen_step_key" in idle and "gen_exhausted" in idle and "reel_exhausted" in idle
    assert "assist_opened" in str(cg._create_assistant())
    page = str(cg.generator_page())
    assert "toggle_assist_shown" in page and "toggle_assist()" not in page


def test_phone_css_gaps_of_the_step_frame() -> None:
    css = (Path(__file__).parent.parent / "assets" / "qualify.css").read_text(encoding="utf-8")
    css = " ".join(css.split())
    # the keyboard hides the step's foot AND its reserve; the head is opaque like the foot
    assert ") .q-sidebar ~ .q-work { padding-bottom: calc(var(--q-gap)" in css
    assert ".q-step-head.q-page-header" in css and ".q-filled-flash" in css
    # m-25418625: `.q-work` already ends above the foot; the step body does not repeat it
    assert (
        ".q-sidebar ~ .q-work .q-step-frame .q-step-body { padding-bottom: var(--q-gap); }" in css
    )


def test_enhance_card_is_locked_while_versions_load() -> None:
    from .content_generator import _context_suggestion

    out = str(_context_suggestion(rx.Var.create({"label": "a", "text": "b"}), rx.Var.create(0)))
    assert "context_enhancing" in out and "disabled" in out


def test_an_idle_page_starts_closed_unless_the_owner_opened_it() -> None:
    """m-25249767 (founder, 2026-12-11): with nothing to suggest the column starts
    closed; «Sugerencias» flips what the owner sees, and that choice wins after."""
    import reflex as rx

    from .ui import assistant_panel, assistant_toggle
    from .ui.primitives import assist_shown_closed

    idle = rx.Var.create(True)
    assert "assist_opened" in str(assist_shown_closed(idle))
    assert str(assist_shown_closed()) == str(NavState.assist_closed)
    assert "assist_opened" in str(assistant_panel(idle=idle))
    assert "toggle_assist_shown" in str(assistant_toggle(idle=idle))
    assert "toggle_assist_shown" not in str(assistant_toggle())

    state = NavState()
    assert NavState.toggle_assist_shown.fn(state, True) is None  # shown closed → open
    assert state.assist_opened is True and state.assist_closed is False
    spec = NavState.toggle_assist_shown.fn(state, False)  # shown open → close
    assert state.assist_closed is True and state.assist_opened is False
    assert FOCUS_ASSIST_TOGGLE in str(spec)
    NavState.toggle_assist_shown.fn(state, True)
    NavState.close_assist.fn(state)  # the × also forgets the explicit open
    assert state.assist_opened is False


def test_revisar_publicacion_has_the_panel_only_while_editing_a_generated_piece() -> None:
    """§11.12-h: «Etiquetas para tu texto» beside the work, never elsewhere."""
    from Qualify import creative_pages as cp
    from Qualify.clip_made_editor_view import editor_open

    shown = str(cp._assist_shown())
    for needle in ("edit_mode", "detail_loading", "is_own_media", "kind"):
        assert needle in shown
    # m-25389196: never over «Editar video», which opens in this same page
    closed = f"() => ({str(~editor_open())})"
    assert shown.count(closed) == 1 and "pyOr(" not in shown.split(closed)[0]
    source = Path(cp.__file__).read_text(encoding="utf-8")
    assert "assistant=rx.cond(_assist_shown(), draft_assistant())" in source
    assert 'rx.cond(_assist_shown(), assistant_toggle(count="1"))' in source


def test_etiquetas_card_wires_each_button_to_its_handler() -> None:
    from Qualify import creative_pages as cp

    panel = str(cp.draft_assistant())
    assert _has(panel, "Etiquetas para tu texto") and _has(panel, "Sugerir etiquetas")
    assert _has(panel, "Sugerir otra vez") and _has(panel, "Buscando etiquetas para tu texto")
    # the three buttons call the same handlers as before: no new model call
    assert panel.count("suggest_hashtags_ai") >= 2  # first ask and «Sugerir otra vez»
    assert "add_all_ai_hashtags" in panel and "ai_best_button_label" in panel
    assert cp.HASHTAG_INPUT_ID in panel and "fold_assist_sheet" in panel  # only «las mejores»
    assert "ai_hashtags_note" in panel and "hashtag_count_label" in panel
    # the owner's own tag field carries the id the card focuses; the CTA row does not
    assert f'id:"{cp.HASHTAG_INPUT_ID}"' in str(cp._hashtags_field())
    assert cp.HASHTAG_INPUT_ID not in str(cp._cta_field())


def test_the_ai_block_left_the_work_but_palabras_de_tu_texto_stayed() -> None:
    from Qualify import creative_pages as cp

    work = str(cp._hashtags_field())
    assert "suggest_hashtags_ai" not in work and "add_all_ai_hashtags" not in work
    assert "Sugeridas para tu texto" not in work and "q-rv-suggest" not in work
    assert _has(work, "Palabras de tu texto") and "hashtag_suggestions" in work
    assert _has(work, "¿No sabes cuáles poner? Te las proponemos en «Qualify te sugiere».")


def test_the_review_columns_follow_the_container_not_the_window() -> None:
    from Qualify import creative_pages as cp

    panel = str(cp._review_panel())
    assert "q-rv-review-grid" in panel and "q-rv-review" in panel and "20rem" not in panel
    css = (Path(cp.__file__).parent.parent / "assets" / "qualify-creative.css").read_text(
        encoding="utf-8"
    )
    assert "container-type: inline-size" in css and "@container (min-width: 42rem)" in css
    bar = str(cp._edit_actions())
    assert "q-rv-save-actions" in bar and "q-rv-save-icon" in bar


_HISTORY_HARNESS = r"""
const log = [];
const stack = [{href: '/a', state: {key: 'a', idx: 1}}, {href: '/b', state: {key: 'b', idx: 2}}];
let at = 1, sheet = false, observer = null, router = 0;
const listeners = [];
const window = {
  addEventListener(type, fn) { if (type === 'popstate') listeners.push(fn); },
  matchMedia() { return {matches: false}; },
};
const sync = () => {
  window.location = {href: stack[at].href};
  window.history.state = stack[at].state;
};
const dispatch = () => {
  sync();
  const ev = {stopped: false, stopImmediatePropagation() { this.stopped = true; }};
  // on `window` a browser runs them in the order they were added, capture or not
  for (const fn of [...listeners]) if (!ev.stopped) fn(ev);
};
window.history = {
  state: null,
  pushState(state) {
    stack.length = at + 1; stack.push({href: stack[at].href, state}); at++; sync();
  },
  go(n) { at += n; dispatch(); },
  back() { this.go(-1); },
};
const phoneBack = () => { at--; dispatch(); };  // the browser's own, not a script's
const peek = {offsetParent: {}, click() { setSheet(!sheet); }};
const aside = {id: 'q-assist', getAttribute: () => (sheet ? 'true' : 'false')};
const setSheet = (v) => { sheet = v; observer([{target: aside}]); };
const document = {
  documentElement: {},
  addEventListener() {},
  getElementById() { return null; },
  querySelector(sel) {
    if (sel.includes('data-sheet="true"')) return sheet ? peek : null;
    return sel.includes('.q-assist-peek') ? peek : null;
  },
};
class MutationObserver { constructor(cb) { observer = cb; } observe() {} }
window.document = document;
sync();
%HOOK%
// the router listens as the app starts: after the <head>, before the panel's script
window.addEventListener('popstate', () => { router++; });
%SCRIPT%
"""


def _history(steps: str) -> object:
    from Qualify.test_route_history import _node
    from Qualify.ui.layout import _ASSIST_KEYS, ASSIST_POP_HOOK

    script = _HISTORY_HARNESS.replace("%HOOK%", ASSIST_POP_HOOK)
    script = script.replace("%SCRIPT%", _ASSIST_KEYS) + steps
    return _node(script + "\nconsole.log(JSON.stringify({router, sheet, at, len: stack.length}));")


def test_our_own_history_pops_are_never_seen_by_the_router() -> None:
    # opened then folded by the strip: the entry goes back, the router hears nothing
    out = _history("setSheet(true); setSheet(false);")
    assert out == {"router": 0, "sheet": False, "at": 1, "len": 3}
    # the phone's «atrás» with the sheet open folds it, still unseen
    out = _history("setSheet(true); phoneBack();")
    assert out == {"router": 0, "sheet": False, "at": 1, "len": 3}
    # foreign pops are seen: a jump to another address, and another idx
    out = _history("setSheet(true); at = 0; dispatch();")
    assert out["router"] == 1 and out["sheet"] is False
    out = _history("setSheet(true); stack[1].state = {idx: 9}; phoneBack();")
    assert out["router"] == 1
    # a pop with no sheet of ours is the router's, as before
    assert _history("at = 0; dispatch();")["router"] == 1


def test_unmounting_with_the_sheet_open_takes_our_entry_back_only_while_on_it() -> None:
    out = _history("setSheet(true); window.__qAssistUnmount();")
    assert out["at"] == 1 and out["router"] == 0
    # after a route change (another address on top) it does nothing
    out = _history(
        "setSheet(true); stack.push({href: '/c', state: {idx: 3}}); at = 3; sync();"
        "window.__qAssistUnmount();"
    )
    assert out["at"] == 3 and out["router"] == 0
    # …and the stale entry no longer swallows a later pop
    out = _history(
        "setSheet(true); stack.push({href: '/c', state: {idx: 3}}); at = 3; sync();"
        "window.__qAssistUnmount(); at = 0; dispatch();"
    )
    assert out["router"] == 1


def test_a_screen_going_back_with_the_sheet_open_skips_our_entry() -> None:
    # a step's «Atrás», «‹ Por responder»: the entry under ours is the one they mean
    for back in ("window.history.back();", "window.history.go(-1);"):
        out = _history("setSheet(true); " + back)
        assert out["at"] == 0 and out["router"] == 1 and out["sheet"] is False
    # sheet folded: one step, as always
    assert _history("window.history.back();")["at"] == 0


def test_a_press_on_the_edit_buttons_does_not_move_them() -> None:
    from Qualify.test_route_history import _node
    from Qualify.ui.layout import _KEEP_BAR_STILL

    def run(tag: str, button: str, coarse: bool = True) -> dict:
        """What a press and its click do with the focus in `tag`, on a button of `button`."""
        return _node(
            "const on = {}; const window = {matchMedia: () => ({matches: "
            + str(coarse).lower()
            + "})}; let hit = false, blurred = false; const document = {activeElement: "
            + "{tagName: '"
            + tag
            + "', blur() { blurred = true; }}, addEventListener: (t, f) => { on[t] = f; }};"
            + _KEEP_BAR_STILL
            + "const e = {target: {closest: (s) => s === '"
            + button
            + " button'}, preventDefault() { hit = true; }}; on.mousedown(e); "
            + "const early = blurred; on.click(e); "
            + "console.log(JSON.stringify({hit, early, blurred}));"
        )

    # review's edit bar, mouse or finger: the focus stays through the press, and a field
    # is blurred on the click, so its last letters go out before the button's own event
    for coarse in (True, False):
        assert run("TEXTAREA", ".q-rv-editbar", coarse) == {
            "hit": True,
            "early": False,
            "blurred": True,
        }
        assert run("BODY", ".q-rv-editbar", coarse) == {
            "hit": True,
            "early": False,
            "blurred": False,
        }
    # Tu marca: only a finger, and only with no field focused
    kit = ".q-kit-section--open"
    assert run("BODY", kit)["hit"] is True
    assert run("TEXTAREA", kit) == {"hit": False, "early": False, "blurred": False}
    assert run("BODY", kit, coarse=False)["hit"] is False
    assert run("BODY", ".q-elsewhere") == {"hit": False, "early": False, "blurred": False}


def test_the_hook_is_inline_in_the_head_before_any_other_script() -> None:
    from Qualify.Qualify import app
    from Qualify.ui.layout import ASSIST_POP_HOOK

    first = app.head_components[0]
    assert ASSIST_POP_HOOK.split("(")[0] in str(first) and "Helmet" not in str(first)


def test_the_panel_leaves_folded_and_without_its_extra_entry() -> None:
    panel = str(assistant_panel(rx.text("idea")))
    assert "on_unmount" in assistant_panel(rx.text("idea")).event_triggers
    assert "__qAssistUnmount" in panel


def test_review_panel_hides_while_made_and_ideas_scroll_the_field_into_view() -> None:
    from Qualify import creative_pages as cp

    shown = str(cp._assist_shown())
    assert "is_drafting" in shown and "is_failed" in shown and "versions" in shown
    panel = str(cp.draft_assistant())
    assert "q-rv-hashtags" in panel and "scrollBy" in panel  # «las mejores» shows the field
    assert _has(panel, "Las marcadas «Mejor» son las que más te sirven.")
    work = str(cp._hashtags_field())
    assert 'id:"q-rv-hashtags"' in work
    assert _has(work, "Te las proponemos en «Qualify te sugiere».")
    assert "q-rv-editbar" in str(cp._edit_actions())  # review-only: Variaciones keeps its own
    assert "q-rv-editbar" in str(cp._image_text_form())  # «Guardar texto» too (m-25394059)
