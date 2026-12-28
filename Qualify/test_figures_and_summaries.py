"""`stat_card` and `summary_row` (design-system §12.6 and §12.7, m-25418616): one figure
card and one summary row, and the screens that use them."""

from __future__ import annotations

import json

import pytest
import reflex as rx

from . import (
    brand_kit_editor,
    business_info_page,
    clarity_page,
    content_generator,
    creative_wizard_pages,
    home_page,
    investment_profile_page,
    results_page,
)
from .ui import change_button, stat_card, summary_row
from .ui import tokens as T


class FiguresState(rx.State):
    text: str = "12,5 %"
    count: int = 3
    missing: bool = True
    rows: list[str] = ["a"]


def _js(component: rx.Component) -> str:
    return str(component)


def _quoted(words: str) -> str:
    return json.dumps(words)[1:-1]  # the render escapes non-ASCII


def test_a_text_var_is_not_json_quoted() -> None:
    assert "JSON.stringify" not in _js(stat_card("Visitas", FiguresState.text))
    assert "JSON.stringify" in _js(stat_card("Visitas", FiguresState.count))


def test_a_figure_fills_its_cell_in_every_form() -> None:
    plain = stat_card("Total", "1")
    linked = stat_card("Total", "1", href="/x")
    pressed = stat_card("Total", "1", on_click=rx.toast.info("x"), pressed=FiguresState.missing)
    for component in (plain, linked, pressed):
        assert '["height"] : "100%"' in _js(component)


def test_a_linked_figure_is_one_link_with_a_chevron() -> None:
    page = _js(stat_card("Total", "1", href="/x"))
    assert "ChevronRight" in page and "aria-label" not in page and 'type:"button"' not in page


def test_a_toggle_figure_is_one_pressed_button_with_its_line() -> None:
    page = _js(
        stat_card(
            "Total",
            "1",
            on_click=rx.toast.info("x"),
            pressed=FiguresState.missing,
            action="Ver solo estas",
        )
    )
    assert page.count('type:"button"') == 1
    assert "aria-pressed" in page and "Ver solo estas" in page


def test_a_nested_figure_is_a_tile_not_a_card() -> None:
    page = _js(stat_card("Total", "1", nested=True))
    assert "q-metric-tile" in page and "q-card" not in page


@pytest.mark.parametrize(
    "kwargs",
    [
        {"on_click": rx.toast.info("x")},
        {"action": "Ver"},
        {"nested": True, "href": "/x"},
    ],
)
def test_impossible_figures_are_refused(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        stat_card("Total", "1", **kwargs)


def test_change_button_words_and_names() -> None:
    tap = rx.toast.info("x")
    change = _js(change_button("el horario", on_click=tap))
    assert "Cambiar el horario" in change and "Pencil" in change
    assert "Agregar el horario" in _js(change_button("el horario", on_click=tap, missing=True))
    by_var = _js(change_button("el horario", on_click=tap, missing=FiguresState.missing))
    assert "Agregar" in by_var and "Cambiar" in by_var


def test_change_button_is_one_element() -> None:
    link = _js(change_button("tu marca", href="/x"))
    assert "asChild:true" in link and 'type:"button"' not in link
    with pytest.raises(ValueError):
        change_button("tu marca")


def test_summary_row_forms_and_divider() -> None:
    plain = _js(summary_row("Producto", "Café"))
    assert "q-summary-row is-divided" in plain and "q-summary-row--title" not in plain
    title = _js(summary_row("Logo", "x", icon="image", divider=False))
    assert "q-summary-row--title" in title and "is-divided" not in title
    assert "q-brand-glyph" in title


def test_both_pieces_take_a_foreach_row() -> None:
    page = _js(
        rx.box(
            rx.foreach(
                FiguresState.rows,
                lambda row: rx.fragment(
                    stat_card(row, row),
                    summary_row(row, row, change_button(row, on_click=rx.toast.info("x"))),
                ),
            )
        )
    )
    assert "q-summary-row" in page and "JSON.stringify" not in page


def test_the_screens_use_the_pieces() -> None:
    assert "ChevronRight" in _js(rx.box(rx.foreach(home_page.HomeState.week, home_page._week_stat)))
    assert "ChevronRight" in _js(results_page._stats_grid(results_page.R.social, "4"))
    assert "q-metric-tile" in _js(creative_wizard_pages._metric_grid())
    assert "q-summary-row" in _js(
        rx.box(
            rx.foreach(content_generator.CreativeState.gen_summary, content_generator._summary_row)
        )
    )
    answers = investment_profile_page.S.answer_rows
    assert "q-summary-row" in _js(rx.box(rx.foreach(answers, investment_profile_page._answer_row)))
    assert "q-summary-row--title" in _js(business_info_page.business_info_card())
    assert "q-card" in _js(
        rx.box(rx.foreach(clarity_page.ClarityState.snapshot.friction, clarity_page._friction_card))
    )


def test_the_hours_review_keeps_its_button_and_its_warning() -> None:
    page = _js(
        rx.box(
            rx.foreach(business_info_page.S.week_rows, business_info_page._week_row),
        )
    )
    assert _quoted("Revisa este día") in page
    assert "button_id" in page and "button_name" in page and "open_day" in page


def test_the_profile_answers_wait_while_it_is_busy() -> None:
    page = _js(
        rx.box(
            rx.foreach(investment_profile_page.S.answer_rows, investment_profile_page._answer_row)
        )
    )
    assert f"disabled:{investment_profile_page.S.busy!s}" in page


def test_the_address_card_adds_only_with_no_address_at_all() -> None:
    state = business_info_page.S
    missing = ~state.has_address & (state.whatsapp_address == "")
    label = rx.cond(missing, "Agregar", "Cambiar")
    assert str(label) in _js(business_info_page._address_card())


def test_a_brand_section_says_add_while_it_is_empty() -> None:
    specs = {spec[0]: spec for spec in brand_kit_editor.SECTIONS}
    empty = ("marca", "tipografia", "paleta", "voz", "ofrece", "anuncios", "rubro")
    assert set(empty) <= set(specs)
    for key, spec in specs.items():
        page = _js(brand_kit_editor._section(*spec))
        missing = brand_kit_editor._missing(key)
        if key == "voz":  # a saved tone without a clone is something to change
            missing = missing & ~brand_kit_editor.CreativeState.tone_saved_custom
        if key in empty:
            assert str(rx.cond(missing, "Agregar", "Cambiar")) in page, key
        else:
            assert missing is False and "Agregar" not in str(
                change_button(spec[1].lower(), on_click=rx.toast.info("x"), missing=missing)
            ), key


def test_a_neutral_figure_is_darker_than_its_label() -> None:
    assert str(T.figure_color("neutral")) == str(rx.color("gray", 12))


def test_the_change_button_is_exactly_one_tap_target_tall() -> None:
    """Ghost padding on top of 44 px made it 52 px, over the next row's button."""
    style = str(change_button("el horario", on_click=rx.console_log("x")).style)
    assert "border-box" in style
