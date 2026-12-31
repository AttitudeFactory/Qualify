"""PASOS-2 (m-24852241, docs/design-system.md §4.5, rule N6b): the step frame.

Offline: «Paso N de M» counts the visible steps only, «Atrás» never shows on step 1, the
head and the foot sit outside the scrolling body, the step scripts scroll the panel
(never `window`) and focus the title, `?paso=` round-trips, and the CSS hides the bottom
bar while a frame is mounted (≤ 640 px), lets the foot step aside for the keyboard and
adds no backdrop-filter.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import reflex as rx

from Qualify.ui import steps
from Qualify.ui import steps_vm as vm

_CSS = (Path(__file__).parent.parent / "assets" / "qualify.css").read_text(encoding="utf-8")


def _has(rendered: str, text: str) -> bool:
    escaped = json.dumps(text)[1:-1]
    return any(form in rendered for form in (text, escaped, escaped.replace("\\", "\\\\")))


class _Demo(rx.State):
    n: int = 1
    m: int = 3


# ---------------------------------------------------------------------------------------
# The counter: real M
# ---------------------------------------------------------------------------------------


def test_counter_counts_only_visible_steps() -> None:
    flow = ["negocio", "horario", "mensaje", "revisar"]
    visible = vm.visible_steps(flow, skipped={"horario"})
    assert visible == ["negocio", "mensaje", "revisar"]
    assert vm.step_position("mensaje", visible) == (2, 3)
    assert vm.step_label(*vm.step_position("revisar", visible)) == "Paso 3 de 3"
    # Without the skip the same step is further along a longer flow.
    assert vm.step_position("mensaje", vm.visible_steps(flow)) == (3, 4)


def test_counter_never_reads_a_step_nobody_reaches() -> None:
    visible = ["a", "b", "c"]
    assert vm.step_position("skipped", visible) == (1, 3)
    assert vm.step_position("a", []) == (1, 1)
    assert vm.step_label(0, 3) == "Paso 1 de 3"
    assert vm.step_label(5, 3) == "Paso 3 de 3"
    assert vm.step_percent(1, 3) == 33
    assert vm.step_percent(3, 3) == 100
    assert vm.step_percent(1, 0) == 100


def test_counter_renders_label_and_bar() -> None:
    rendered = str(steps.step_progress(2, 4).render())
    assert _has(rendered, "Paso 2 de 4")
    assert "50%" in rendered
    assert "progressbar" in rendered
    # A Var counter is a template over the state, never a frozen number.
    dynamic = str(steps.step_progress(_Demo.n, _Demo.m).render())
    assert "Paso " in dynamic and "n" in dynamic and "q-step-bar-fill" in dynamic


# ---------------------------------------------------------------------------------------
# The foot: no «Atrás» on step 1
# ---------------------------------------------------------------------------------------


def _foot(step: int | rx.Var[int]) -> str:
    return str(
        steps.step_foot(
            "Siguiente",
            step=step,
            on_primary=rx.console_log("next"),
            on_back=rx.console_log("back"),
            on_later=rx.console_log("later"),
        ).render()
    )


def test_foot_has_no_back_on_step_one() -> None:
    assert not vm.shows_back(1)
    assert vm.shows_back(2)
    first = _foot(1)
    assert not _has(first, "Atrás")
    assert _has(first, "Siguiente") and _has(first, "Seguir después")
    assert _has(_foot(2), "Atrás")


def test_foot_hides_back_on_step_one_when_dynamic() -> None:
    rendered = _foot(_Demo.n)
    # Rendered under a condition on the step, so it cannot show on step 1.
    assert _has(rendered, "Atrás")
    assert re.search(r"n\S*\s*>\s*1", rendered) or "> 1" in rendered


def test_foot_is_the_bottom_island_on_a_page_and_plain_in_a_drawer() -> None:
    assert "q-step-slot" in _foot(2)
    drawer_foot = str(
        steps.step_foot(
            "Siguiente", step=2, on_primary=rx.console_log("x"), in_drawer=True
        ).render()
    )
    assert "q-step-foot--drawer" in drawer_foot and "q-step-slot" not in drawer_foot


# ---------------------------------------------------------------------------------------
# The frame: head and foot outside the scrolling body, one h1
# ---------------------------------------------------------------------------------------


def _frame() -> rx.Component:
    return steps.step_frame(
        rx.text("cuerpo-del-paso"),
        head=steps.step_head(
            "¿Qué quieres decir?",
            step=2,
            total=3,
            back_label="Tus publicaciones",
            back_href="/publicaciones",
        ),
        foot=steps.step_foot("Siguiente", step=2, on_primary=rx.console_log("next")),
        step=2,
    )


def test_frame_puts_head_and_foot_outside_the_body() -> None:
    frame = _frame()
    head, body, foot = frame.children
    assert "q-step-head" in str(head.render()) and "q-page-header" in str(head.render())
    assert "q-step-body" in str(body.render())
    assert "cuerpo-del-paso" in str(body.render())
    assert "q-step-slot" in str(foot.render())
    # Neither the head nor the foot lives inside the body that scrolls and re-mounts.
    assert "q-step-head" not in str(body.render())
    assert "q-step-slot" not in str(body.render())


def test_head_shows_the_way_out_and_one_h1() -> None:
    rendered = str(_frame().render())
    assert _has(rendered, "Tus publicaciones") and "/publicaciones" in rendered
    assert _has(rendered, "Volver a Tus publicaciones")
    assert _has(rendered, "Paso 2 de 3")
    assert rendered.count('"h1"') == 1


def test_head_needs_exactly_one_exit() -> None:
    with pytest.raises(ValueError):
        steps.step_head("T", step=1, total=2, back_label="Inicio")


# ---------------------------------------------------------------------------------------
# Step change: the panel back to the top, focus on the title, `?paso=`
# ---------------------------------------------------------------------------------------


def test_settle_scrolls_the_panel_not_the_window_and_focuses_the_title() -> None:
    page = steps.step_settle_script("page")
    assert "main.q-panel" in page and "scrollTo" in page
    assert "window.scrollTo" not in page
    assert ".q-step-title" in page and "focus" in page
    assert ".q-drawer-body" in steps.step_settle_script("drawer")


def test_step_address_round_trips() -> None:
    url = vm.step_url("/crear", 2, volver="/semana")
    assert url == "/crear?volver=%2Fsemana&paso=2"
    assert vm.parse_step_param("2", 3) == 2
    assert vm.parse_step_param(["3"], 3) == 3
    assert vm.parse_step_param("9", 3) == 3
    assert vm.parse_step_param("", 3) == 1
    assert vm.parse_step_param("abc", 3) == 1
    assert vm.parse_step_param(None, 3) == 1
    assert vm.step_direction(2, 1) == vm.DIR_BACK
    assert vm.step_direction(1, 2) == vm.DIR_NEXT
    assert vm.step_direction(2, 2, vm.DIR_BACK) == vm.DIR_BACK


def test_frame_answers_popstate_itself() -> None:
    frame = steps.step_frame(
        rx.text("x"),
        head=steps.step_head("T", step=1, total=2, back_label="Inicio", back_href="/"),
        foot=steps.step_foot("Siguiente", step=1, on_primary=rx.console_log("n")),
        step=1,
        on_pop=rx.console_log("pop"),
    )
    assert "q-step-pop" in str(frame.render())
    assert "popstate" in steps.step_settle_script() and ".q-step-pop" in steps.step_settle_script()


def test_go_to_step_pushes_the_address_then_settles() -> None:
    spec = steps.go_to_step("/crear", 2)
    rendered = str(spec)
    assert "pushState" in rendered and "paso=2" in rendered and "main.q-panel" in rendered


# ---------------------------------------------------------------------------------------
# CSS: one island at the bottom, keyboard, no new glass, reduced motion
# ---------------------------------------------------------------------------------------


def _phone_css() -> str:
    return "\n".join(re.findall(r"@media \(max-width: 640px\) \{(.*?)\n\}", _CSS, re.S))


def test_bottom_bar_hides_while_a_frame_is_mounted_on_a_phone() -> None:
    phone = _phone_css()
    # m-24973636: a frame kept mounted but hidden under another face does not count
    off = r":not\(:has\(\.q-step-frame-off\)\)"
    assert re.search(
        r"\.q-ground:has\(\.q-step-frame\)" + off + r" \.q-bottom-bar \{ display: none; \}", phone
    )
    assert re.search(r"\.q-ground:has\(\.q-step-frame\)" + off + r" \{ --q-bottom-bar-h:", phone)
    assert "position: fixed" in phone and ".q-step-slot" in phone


def test_create_publicacion_panel_uses_the_visible_viewport_height_on_a_phone() -> None:
    """Chrome's address bar hides while scrolling: `100vh` would leave the step bar and
    the foot behind it, so Crear publicación's panel measures `100dvh` instead. The rule
    is confined to its own marker class, with the inline `100vh` as the fallback."""
    phone = _phone_css()
    assert ".q-ground:has(.q-create-frame) { height: 100dvh !important; }" in phone
    assert (
        # `>`: the shell's own page panel only; inside `.q-work` (a suggestions panel,
        # m-25249766) the work box owns the height.
        ".q-ground:has(.q-create-frame) > main.q-panel {\n"
        "    height: calc(100dvh - 2 * var(--q-gap)) !important;"
    ) in phone
    assert _CSS.count(".q-create-frame") == phone.count(".q-create-frame") == 2


def test_foot_steps_aside_for_the_keyboard() -> None:
    assert ":is(.q-bottom-bar, .q-step-slot)" in _phone_css()


def test_foot_shares_the_bottom_bar_material_and_adds_no_glass() -> None:
    assert ".q-step-foot:not(.q-step-foot--drawer) {\n  align-items: stretch;" in _CSS
    block = _CSS[_CSS.index("── Step frame") : _CSS.index("`viewport-fit=cover`")]
    block = re.sub(r"/\*.*?\*/", "", block.split("*/", 1)[1], flags=re.S)
    assert "backdrop-filter" not in block
    assert "#" not in block
    assert "position: sticky" in block


def test_entrance_follows_direction_and_respects_reduced_motion() -> None:
    assert '.q-step-body[data-dir="back"]' in _CSS
    assert "--q-from-x: 18px" in _CSS and "--q-from-x: -18px" in _CSS  # landing sc-from-*
    assert re.search(
        r"prefers-reduced-motion: reduce\) \{\s*\.q-step-body > \* \{ animation: none; \}", _CSS
    )


def test_design_sample_renders_three_steps() -> None:
    from Qualify import styleguide_page as page

    rendered = str(page.styleguide_steps().render())
    assert "q-step-frame" in rendered and "q-step-slot" in rendered
    assert len(vm.visible_steps(page._FRAME_STEPS, ("horario",))) == 3
    assert _has(str(page._step_frame_sample().render()), "Abrir la muestra de 3 pasos")


def test_drawer_variant_puts_the_counter_in_the_fixed_header() -> None:
    from Qualify.ui import drawer

    rendered = str(
        drawer(
            rx.text("x"),
            open=True,
            on_open_change=rx.console_log("o"),
            title="Programar",
            step=steps.step_progress(2, 3),
            footer=steps.step_foot(
                "Siguiente", step=2, on_primary=rx.console_log("n"), in_drawer=True
            ),
        ).render()
    )
    head = rendered[rendered.index("q-drawer-head") : rendered.index("q-drawer-body")]
    assert _has(head, "Paso 2 de 3") and "q-step-bar" in head
    # The title takes the focus on a step change.
    assert "q-step-title" in head and "tabIndex:-1" in head


# ---------------------------------------------------------------------------------------
# UX review of PR #359 (ux-designer, 2026-10-26)
# ---------------------------------------------------------------------------------------


def test_bar_has_its_own_line_under_the_exit_row() -> None:
    head = steps.step_head(
        "T", step=1, total=3, back_label="Tus publicaciones", back_href="/publicaciones"
    )
    row, bar, *_ = head.children
    assert "q-back" in str(row.render()) and "q-step-count" in str(row.render())
    assert "q-step-bar" not in str(row.render())
    assert "q-step-bar" in str(bar.render())


def test_title_is_described_by_the_counter_without_a_live_region() -> None:
    rendered = str(_frame().render())
    assert f'"aria-describedby":"{steps.COUNT_ID_PAGE}"' in rendered.replace(" ", "") or (
        "aria-describedby" in rendered and steps.COUNT_ID_PAGE in rendered
    )
    assert "aria-live" not in rendered and "ariaLive" not in rendered


def test_disabled_primary_reads_as_disabled() -> None:
    rendered = str(
        steps.step_foot(
            "Siguiente", step=1, on_primary=rx.console_log("n"), primary_disabled=True
        ).render()
    )
    assert "aria-disabled" in rendered or "ariaDisabled" in rendered
    rule = re.search(
        r"\.q-step-primary:is\(:disabled, \[data-disabled\]\)(?::not\([^)]*\))? \{(.*?)\}",
        _CSS,
        re.S,
    )
    assert rule and "gray-a3" in rule.group(1) and "transform: none" in rule.group(1)


def test_back_is_a_thumb_target() -> None:
    assert ".q-step-foot .rt-Button.q-step-back { min-height: 44px; }" in _CSS


def test_sample_fields_have_visible_labels() -> None:
    from Qualify import styleguide_page as page

    for key, label, field_id in (
        ("negocio", "Nombre del negocio", "q-demo-business"),
        ("horario", "Tu horario", "q-demo-hours"),
        ("mensaje", "Tu mensaje", "q-demo-message"),
    ):
        rendered = str(page._frame_step(key).render())
        assert _has(rendered, label) and field_id in rendered and "htmlFor" in rendered


def test_loading_head_keeps_the_exit_but_never_invents_a_progress_number() -> None:
    head = str(
        steps.step_head(
            "Tu marca",
            step=5,
            total=5,
            back_label="Inicio",
            back_href="/",
            show_progress=False,
        )
    )
    assert "Inicio" in head and "Tu marca" in head
    assert "progressbar" not in head
    assert "Paso 5 de 5" not in head


# ---------------------------------------------------------------------------------------
# m-24993023: the reason never spills over «Atrás»
# ---------------------------------------------------------------------------------------


def _rule(selector: str, css: str = _CSS) -> str:
    found = re.search(re.escape(selector) + r"\s*\{(.*?)\}", css, re.S)
    assert found, selector
    return found.group(1)


def test_a_reason_gets_its_own_row_on_a_desktop() -> None:
    """The one-row foot squeezed the reason's column to nothing in a narrow panel and
    its text spilled over «Atrás»: with a reason, the buttons go on their own row."""
    desktop = _CSS.split("@media (min-width: 641px) {", 1)[1].split("\n}", 1)[0]
    areas = _rule(".q-step-foot:has(> .q-step-reason:not(:empty))", desktop)
    assert '"reason reason reason reason"' in areas and '"back . later primary"' in areas
    reason = _rule(".q-step-reason")
    assert "min-width: 0" in reason and "overflow-wrap: anywhere" in reason


def test_a_narrow_panel_stacks_the_foot_like_a_phone() -> None:
    assert ".q-step-slot { container: q-step-slot / inline-size; }" in _CSS
    narrow = _CSS.split("@container q-step-slot (max-width: 480px) {", 1)[1].split("\n}", 1)[0]
    foot = ".q-step-foot:where(:not(.q-decision-foot))"
    areas = _rule(f"{foot},\n  {foot}:has(> .q-step-reason:not(:empty))", narrow)
    assert '"reason reason"' in areas and '"back primary"' in areas and '"later later"' in areas
    assert "min-width: 0; width: 100%" in _rule(".q-step-primary", narrow)
    assert "min-height: 44px" in _rule(".q-step-later")


def test_the_narrow_panel_rules_come_after_the_foots_base_rules() -> None:
    """Same specificity, so the later rule wins: the container query must follow the
    base `.q-step-primary` (its 9rem minimum) and `.q-step-later` rules."""
    query = _CSS.index("@container q-step-slot (max-width: 480px) {")
    base_primary = _CSS.index(".q-step-primary { grid-area: primary;")
    base_later = _CSS.index(".q-step-later { grid-area: later;")
    assert base_primary < query and base_later < query


def test_the_phone_foot_keeps_the_reason_on_its_own_row() -> None:
    phone = _phone_css()
    order = [phone.find(area) for area in ('"reason reason"', '"back primary"', '"later later"')]
    assert -1 not in order and order == sorted(order)


def test_an_aria_disabled_button_wears_the_disabled_greys() -> None:
    """«Probar solo la parte 1» unavailable looks as off as the disabled primary."""
    rule = _rule(
        ".radix-themes :is(.rt-Button, .rt-IconButton).q-button-off,\n"
        ".radix-themes :is(.rt-Button, .rt-IconButton).q-button-off:hover"
    )
    primary = _rule(
        ".radix-themes .q-step-foot .rt-Button.q-step-primary:is(:disabled, [data-disabled])"
    )
    for token in ("background: var(--gray-a3)", "color: var(--gray-a8)", "transform: none"):
        assert token in rule and token in primary
    assert "cursor: not-allowed" in rule


# ---------------------------------------------------------------------------------------
# m-25078650: the light/dark toggle is in the step head, as in `page_header`
# ---------------------------------------------------------------------------------------


def test_step_head_carries_the_theme_toggle_at_the_end_of_the_exit_row() -> None:
    from Qualify.ui.primitives import THEME_TOGGLE_LABEL

    head = steps.step_head(
        "T", step=1, total=3, back_label="Tus publicaciones", back_href="/publicaciones"
    )
    row, bar, *_ = head.children
    rendered_row = str(row.render())
    assert "q-theme-toggle" in rendered_row and _has(rendered_row, THEME_TOGGLE_LABEL)
    # After «‹ destino» and after «Paso N de M», in the group that never shrinks.
    assert rendered_row.index("q-back") < rendered_row.index("q-step-count")
    assert rendered_row.index("q-step-count") < rendered_row.index("q-theme-toggle")
    end = row.children[-1]
    assert "q-step-head-end" in str(end.render()) and "q-theme-toggle" in str(end.render())
    # Ghost and gray, never a solid action competing with the step's primary.
    toggle = str(end.children[-1].render())
    assert "q-theme-toggle" in toggle and '"ghost"' in toggle and '"gray"' in toggle
    assert "q-theme-toggle" not in str(bar.render())
    assert str(head.render()).count("q-theme-toggle") == 1


def test_step_head_keeps_the_toggle_while_loading_without_progress() -> None:
    head = str(
        steps.step_head(
            "Tu marca", step=5, total=5, back_label="Inicio", back_href="/", show_progress=False
        ).render()
    )
    assert "q-theme-toggle" in head and "Paso 5 de 5" not in head


def test_page_header_and_step_head_share_the_same_named_toggle() -> None:
    from Qualify.ui.layout import page_header
    from Qualify.ui.primitives import THEME_TOGGLE_LABEL

    rendered = str(page_header("Inicio").render())
    assert "q-theme-toggle" in rendered and _has(rendered, THEME_TOGGLE_LABEL)


def test_theme_toggle_is_a_thumb_target_and_never_squeezed_on_a_phone() -> None:
    assert ".rt-IconButton.q-theme-toggle { min-width: 44px; min-height: 44px; margin: 0; }" in _CSS
    assert ".q-step-head-end { flex-shrink: 0; margin-left: auto; }" in _CSS
    assert ".q-back > span { overflow: hidden; text-overflow: ellipsis; }" in _CSS


# ---------------------------------------------------------------------------------------
# m-25418619: a disabled primary always says why, announced
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("in_drawer", "reason_id"),
    [(False, steps.REASON_ID_PAGE), (True, steps.REASON_ID_DRAWER)],
)
def test_the_reason_is_a_live_region_the_button_points_at(in_drawer: bool, reason_id: str) -> None:
    class _Why(rx.State):
        why: str = ""

    for primary_busy in (None, _Demo.n == 2):
        rendered = str(
            steps.step_foot(
                "Siguiente",
                step=1,
                on_primary=rx.console_log("n"),
                primary_disabled=_Why.why != "",
                primary_busy=primary_busy,
                reason=_Why.why,
                in_drawer=in_drawer,
            ).render()
        )
        assert f'id:"{reason_id}"' in rendered
        assert 'role:"status"' in rendered and '"aria-live":"polite"' in rendered
        assert f'"aria-describedby":"{reason_id}"' in rendered
        # Always mounted, so the text that arrives later is announced.
        assert "q-step-reason" in rendered and "?(jsx(RadixThemesText" not in rendered
    assert steps.REASON_ID_PAGE != steps.REASON_ID_DRAWER


def test_a_foot_without_a_reason_renders_no_region() -> None:
    for reason in (None, ""):
        rendered = str(
            steps.step_foot(
                "Siguiente", step=1, on_primary=rx.console_log("n"), reason=reason
            ).render()
        )
        assert "q-step-reason" not in rendered and "aria-describedby" not in rendered


def test_an_empty_reason_takes_no_room_and_stays_mounted() -> None:
    empty = _rule(".q-step-reason:empty")
    assert "position: absolute" in empty and "display: none" not in empty
    # Every rule that makes room for a reason asks for one with text.
    css = re.sub(r"/\*.*?\*/", "", _CSS, flags=re.S)
    selectors = re.findall(r":has\([^{},]*\.q-step-reason(?::not\(:empty\))?\)", css)
    assert len(selectors) == 10  # step foot (3 of them for `secondary`) and decision foot
    assert all(".q-step-reason:not(:empty)" in selector for selector in selectors)


#: Disabled primaries with no `reason`, as (module, label): each is busy-only, or the screen
#: itself says why next to the foot.
_NO_REASON: set[tuple[str, str]] = {
    # busy only: `primary_busy` shows it
    ("ad_forms_page.py", "'Guardar borrador'"),
    # busy, or a save conflict / nothing new to publish, each told by a callout in the body
    ("whatsapp_form_ui.py", "vm.NEXT_TEST"),
    ("whatsapp_form_ui.py", "vm.NEXT_PUBLISH"),
    ("whatsapp_form_ui.py", "vm.PUBLISH_BUTTON"),
    # the unticked confirmation and the failed checks sit in the body, above the button
    ("promotion_page.py", "S.charge_button"),
    # busy (sending, loading the payment), or what is missing is told in the body (the
    # caption's error, the video too large, the empty menu or directions)
    (
        "conversations_pick_ui.py",
        "rx.cond((P.pick_send_error != '') & ~P.pick_sending, RETRY_LABEL, P.pick_send_label)",
    ),
    (
        "whatsapp_tab_chats.py",
        "rx.cond((S.pick_send_error != '') & ~S.pick_sending, RETRY_LABEL, S.pick_send_label)",
    ),
}


def _passes_props_on(node: ast.FunctionDef) -> bool:
    """A local wrapper: its `**props` go on to `step_foot`."""
    return any(
        keyword.arg is None and ast.unparse(keyword.value) == node.args.kwarg.arg
        for call in ast.walk(node)
        if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "step_foot"
        for keyword in call.keywords
    )


def _disabled_without_reason(source: str) -> list[str]:
    """Labels of the `step_foot` calls (and of a local wrapper passing `**props` on to it)
    that pass ``primary_disabled`` without ``reason``."""
    tree = ast.parse(source)
    names = {"step_foot"} | {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.args.kwarg and _passes_props_on(node)
    }
    found = []
    for call in ast.walk(tree):
        if isinstance(call, ast.Call) and getattr(call.func, "id", "") in names:
            passed = {kw.arg for kw in call.keywords}
            if "primary_disabled" in passed and "reason" not in passed:
                found.append(ast.unparse(call.args[0]))
    return found


def test_every_disabled_primary_says_why() -> None:
    missing = {
        (path.name, label)
        for path in Path(__file__).parent.glob("*.py")
        if not path.name.startswith("test_")
        for label in _disabled_without_reason(path.read_text(encoding="utf-8"))
    }
    assert missing == _NO_REASON


def test_the_reason_guard_sees_a_removed_reason_also_through_a_wrapper() -> None:
    assert _disabled_without_reason("step_foot('A', primary_disabled=x, reason=r)") == []
    assert _disabled_without_reason("step_foot('A', primary_disabled=x)") == ["'A'"]
    wrapper = "def foot(label, **props):\n    return step_foot(label, **props)\n"
    assert _disabled_without_reason(wrapper + "foot('B', primary_disabled=x)") == ["'B'"]


def _match_steps(function: str) -> list[str]:
    """The step constants a wizard's `rx.match` names, in order."""
    source = (Path(__file__).parent / "creative_wizard_pages.py").read_text(encoding="utf-8")
    body = next(
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == function
    )
    match = next(
        node
        for node in ast.walk(body)
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "rx.match"
    )
    return [case.elts[0].id for case in match.args if isinstance(case, ast.Tuple)]


@pytest.mark.parametrize("flow", ["manual", "connect"])
def test_each_wizard_gate_has_a_reason_on_the_same_steps(flow: str) -> None:
    gated = _match_steps(f"_{flow}_requirement")
    assert gated and _match_steps(f"_{flow}_reason") == gated


def test_the_campaign_wizard_uses_the_shared_foot() -> None:
    from Qualify import whatsapp_tab_campaigns as campaigns

    rendered = str(campaigns._wizard_footer().render())
    assert "q-step-foot--drawer" in rendered and "Enviar ahora" in rendered
    assert f'id:"{steps.REASON_ID_DRAWER}"' in rendered
    assert f'"aria-describedby":"{steps.REASON_ID_DRAWER}"' in rendered


def _primary_props(**kwargs: Any) -> dict[str, str]:
    foot = steps.step_foot("Programar", step=1, on_primary=rx.console_log("n"), **kwargs)
    button = next(
        part for part in _walk(foot) if "q-step-primary" in str(getattr(part, "class_name", ""))
    )
    return {"disabled": str(button.disabled), "loading": str(button.loading)}


def _walk(component: rx.Component) -> Iterator[rx.Component]:
    yield component
    for child in component.children:
        yield from _walk(child)


def test_a_primary_that_is_saving_cannot_be_pressed_again() -> None:
    """Radix lets an explicit `disabled` win over `loading`: the foot has to say both."""
    saving, blocked = _Demo.n == 2, _Demo.n == 1
    assert _primary_props(primary_loading=saving)["disabled"] == str(saving)
    both = _primary_props(primary_loading=saving, primary_disabled=blocked)["disabled"]
    assert str(saving) in both and str(blocked) in both
    busy = _primary_props(primary_busy=blocked, primary_loading=saving)["disabled"]
    assert str(saving) in busy and str(blocked) in busy


def test_a_photo_that_does_not_open_asks_for_another_one() -> None:
    from Qualify import brand_style_choice_page as page
    from Qualify import brand_style_choice_vm as choice_vm

    reason = str(page._photo_reason())
    assert _has(reason, choice_vm.PHOTO_UNREADABLE)
    assert _has(reason, "Elige otra foto para seguir.")
    assert _has(reason, "Espera a que cargue la foto.")


def test_back_is_disabled_while_the_primary_saves() -> None:
    foot = steps.step_foot(
        step=2,
        on_primary=rx.noop(),
        on_back=rx.noop(),
        primary_label="Siguiente",
        primary_loading=True,
    )
    back = next(
        part for part in _walk(foot) if "q-step-back" in str(getattr(part, "class_name", ""))
    )
    assert str(back.disabled) == "true"
