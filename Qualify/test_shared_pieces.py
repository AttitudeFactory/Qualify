"""m-25455919: the shared confirmation and the extensions of the shared pieces."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import reflex as rx

from .ui import (
    confirm_dialog,
    empty_state,
    filter_select,
    fold,
    step_back_button,
    step_foot,
    tab_strip,
    unsaved_dialog,
)
from .ui import tokens as T


class _Pieces(rx.State):
    open: bool = False
    busy: bool = False
    off: bool = False


def _js(text: str) -> str:
    """``text`` as the compiled JSX writes it (non-ASCII escaped)."""
    return json.dumps(text)[1:-1]


def _confirm(**kwargs: Any) -> str:
    kwargs.setdefault("open", _Pieces.open)
    return str(
        confirm_dialog(
            "Título", "Cuerpo", confirm="Sí, borrar", on_confirm=rx.console_log("yes"), **kwargs
        )
    )


@pytest.mark.parametrize("both", [False, True])
def test_confirm_dialog_takes_exactly_one_of_trigger_or_open(both: bool) -> None:
    extra: dict[str, Any] = {"trigger": rx.button("x"), "open": _Pieces.open} if both else {}
    with pytest.raises(ValueError):
        confirm_dialog("Título", confirm="Sí", on_confirm=rx.noop(), **extra)


def test_the_safe_button_comes_first_and_the_verb_closes() -> None:
    rendered = _confirm(tone="error", icon="trash-2")
    assert rendered.index("Cancelar") < rendered.index(_js("Sí, borrar"))
    assert "AlertDialog.Cancel" in rendered and "AlertDialog.Action" in rendered
    assert 'color:"tomato"' in rendered and "LucideTrash2" in rendered
    assert rendered.count('type:"button"') == 2 and rendered.count('size:"3"') >= 2
    assert rendered.count(f'["minHeight"] : "{T.TAP}"') == 2
    assert T.DIALOG_MAX in rendered
    assert "onOpenChange" not in rendered and "loading" not in rendered
    assert "aria-describedby" not in rendered and "AlertDialog.Description" in rendered


def test_an_answer_the_state_closes_is_a_plain_busy_button() -> None:
    rendered = _confirm(close_on_confirm=False, loading=_Pieces.busy, cancel_disabled=_Pieces.busy)
    assert "AlertDialog.Action" not in rendered and "AlertDialog.Cancel" in rendered
    assert "loading:" in rendered and rendered.count("disabled:") == 2


def test_loading_keeps_the_disabled_reason_too() -> None:
    rendered = _confirm(loading=_Pieces.busy, confirm_disabled=_Pieces.off)
    assert "disabled:pyOr(" in rendered and ".off_rx_state_" in rendered
    assert ".busy_rx_state_" in rendered


def test_a_dialog_with_a_trigger_and_no_body_has_no_description() -> None:
    rendered = str(
        confirm_dialog(
            "Título",
            None,
            rx.text("una línea de más"),
            confirm="Sí",
            on_confirm=rx.noop(),
            trigger=rx.button("Abrir"),
        )
    )
    assert "AlertDialog.Trigger" in rendered and "AlertDialog.Description" not in rendered
    assert '"aria-describedby":undefined' in rendered.replace(" ", "")
    assert rendered.index(_js("una línea de más")) < rendered.index("Cancelar")


def test_confirm_props_and_the_safe_handler_are_passed() -> None:
    rendered = _confirm(
        on_cancel=rx.console_log("stay"), confirm_props={"id": "yes", "color_scheme": "amber"}
    )
    assert 'id:"yes"' in rendered and 'color:"amber"' in rendered and "stay" in rendered


def test_the_foot_takes_its_new_parts() -> None:
    plain = str(step_foot("Siguiente", step=2, on_primary=rx.noop(), on_back=rx.noop()))
    for word in ("q-step-above", "q-step-secondary"):
        assert word not in plain
    full = str(
        step_foot(
            "Siguiente",
            step=2,
            on_primary=rx.noop(),
            on_back=rx.noop(),
            primary_icon="check",
            back_label="Chat",
            back_disabled=_Pieces.off,
            above=rx.text("ojo"),
            secondary=("Sin QR", rx.console_log("skip")),
        )
    )
    assert "LucideCheck" in full and '"Chat"' in full and "off" in full
    assert full.index("q-step-above") < full.index("q-step-back")
    assert full.index("q-step-secondary") < full.index("q-step-primary")
    css = (Path(__file__).resolve().parents[1] / "assets" / "qualify.css").read_text()
    assert css.count('"secondary secondary"') == 2  # narrow panel and phone
    assert "back reason later secondary primary" in css and ".q-step-above {" in css


def test_the_back_button_alone_is_a_44_px_button() -> None:
    rendered = str(step_back_button(rx.noop()))
    assert "q-step-back" in rendered and 'type:"button"' in rendered and T.TAP in rendered


def test_a_select_can_stack_and_open_as_a_popper() -> None:
    def draw(**kwargs: Any) -> str:
        return str(
            filter_select(
                "Cuenta",
                rx.select.item("Todas", value="all"),
                select_id="s",
                value="all",
                on_change=rx.noop(),
                **kwargs,
            )
        )

    plain = draw()
    assert "popper" not in plain and 'direction:"column"' not in plain
    stacked = draw(stacked=True, popper=True, menu_class="q-menu")
    assert 'direction:"column"' in stacked and 'position:"popper"' in stacked
    assert "q-menu" in stacked


def test_short_tabs_are_always_segments() -> None:
    tabs = (("a", "Aprobadas"), ("b", "Sin aprobar"))

    def draw(**kwargs: Any) -> str:
        return str(tab_strip(tabs, value="a", on_change=rx.noop(), label="Qué ver", **kwargs))

    short = draw(short=True)
    assert "SegmentedControl" in short and "Select" not in short
    assert '["width"] : "100%"' in short and 'size:"3"' in short and T.TAP in short
    assert "Select" in draw(select_id="s")
    with pytest.raises(ValueError):
        draw()


def test_a_fold_opens_by_default_only_when_told() -> None:
    body = rx.text("x")
    assert "defaultValue" not in str(fold("Más", body))
    assert 'defaultValue:"fold"' in str(fold("Más", body, default_open=True))
    assert "off" in str(fold(rx.text("Fotos"), body, default_open=_Pieces.off))
    assert "Fotos" in str(fold(rx.text("Fotos"), body))


def test_a_controlled_fold_follows_the_state_and_reports_the_boolean() -> None:
    body = rx.text("x")
    held = str(fold("Más", body, open=_Pieces.open, on_open_change=lambda o: rx.console_log(o)))
    assert "defaultValue" not in held and "open" in held and "onValueChange" in held
    assert '_value?.valueOf?.() === ""' in held and '? "fold" : ""' in held
    for default in (True, _Pieces.off):
        with pytest.raises(ValueError):
            fold("Más", body, open=_Pieces.open, default_open=default)


def test_the_primary_takes_extra_attributes_but_not_the_foots_own() -> None:
    def draw(**kwargs: Any) -> str:
        return str(step_foot("Enviar", step=1, on_primary=rx.noop(), **kwargs))

    assert "aria-busy" in draw(primary_props={"aria_busy": "true"})
    for name in ("disabled", "aria_disabled", "loading", "aria_describedby"):
        with pytest.raises(ValueError):
            draw(primary_props={name: True})
    with pytest.raises(ValueError):
        draw(primary_busy=_Pieces.busy, primary_props={"aria_busy": "true"})


def test_an_empty_state_can_leave_the_description_out() -> None:
    assert str(empty_state("inbox", "Título", None)).count("RadixThemesText") == 0


def test_the_template_form_shows_atras_from_its_second_step() -> None:
    from .whatsapp_tab_templates import _form_footer

    rendered = str(_form_footer())
    assert "q-step-back" in rendered
    # `step` counts from 0 there, so the foot's «Atrás» is told step + 1
    assert re.search(r"step_rx_state\w* \+ 1\) > 1", rendered), rendered


def test_the_cancel_question_never_offers_cancelar_as_the_safe_answer() -> None:
    from .planner_drawer import _detail_footer

    rendered = str(_detail_footer())
    assert _js("Dejarla programada") in rendered
    assert rendered.count('"Cancelar"') == 1  # «Sí, quitar» keeps it


def test_a_fold_and_the_discard_button_carry_their_classes() -> None:
    assert "q-fold q-plan-more" in str(fold("Título", rx.text("a"), class_name="q-plan-more"))
    assert "q-danger-quiet" in str(
        unsaved_dialog(
            "t",
            "d",
            stay="a",
            discard="b",
            save="c",
            open=_Pieces.open,
            on_open_change=rx.noop(),
            on_discard=rx.noop(),
            on_save=rx.noop(),
        )
    )


def test_the_event_panels_way_back_keeps_arrow_and_place_on_one_row() -> None:
    from .planner_drawer import event_panel

    rendered = str(event_panel())
    # hidden from 64em by a wrapper: `.q-narrow-only` on the button would make it a block
    assert re.search(r'jsx\("span",\{className:"q-narrow-only"\},jsx\(RadixThemesButton', rendered)
    assert 'className:"q-back"' in rendered
    assert '["flexDirection"] : "column"' in rendered
