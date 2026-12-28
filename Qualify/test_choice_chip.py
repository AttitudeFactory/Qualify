"""CONS-8 (m-25418618): one «chosen option» button and one filter row (§12.3)."""

from __future__ import annotations

import inspect

import reflex as rx

from . import (
    approved_page,
    creative_pages,
    inbox_list_page,
    planner_drawer,
    planner_page,
    seasonal_ui,
    settings_page,
)
from .ui import choice_chip, filter_row, filter_select, filters_button


class _ChipState(rx.State):
    on: bool = False
    n: int = 0


def _render(component: rx.Component) -> str:
    return str(component)


def _chip(selected: bool, count: int | None = None) -> str:
    return _render(choice_chip("Videos", selected=selected, count=count, on_click=rx.noop()))


def test_one_button_whose_props_change() -> None:
    rendered = _render(choice_chip("Videos", selected=_ChipState.on, on_click=rx.noop()))
    assert rendered.count("RadixThemesButton") == 1
    assert '"aria-pressed":(' in rendered and '? "true" : "false")' in rendered
    assert '? "" : "gray")' in rendered  # chosen is the accent
    assert 'variant:"soft"' in rendered and "solid" not in rendered
    assert "LucideCheck" in rendered and rendered.index("LucideCheck") < rendered.index('"Videos"')


def test_python_bools_read_both_ways() -> None:
    assert '(true ? "true" : "false")' in _chip(True)
    assert '(false ? "true" : "false")' in _chip(False)
    assert "(false?(jsx(Fragment,{},jsx(LucideCheck" in _chip(False)


def test_the_count_shows_only_above_zero() -> None:
    assert "RadixThemesBadge" not in _chip(False)
    rendered = _render(
        choice_chip("Videos", selected=False, count=_ChipState.n, on_click=rx.noop())
    )
    assert "> 0)" in rendered and "RadixThemesBadge" in rendered
    assert 'className:"q-nums"' in rendered


def test_the_row_is_a_named_group_and_the_select_has_its_label() -> None:
    row = _render(filter_row(rx.text("a"), label="Estado"))
    assert 'role:"group"' in row and '"aria-label":"Estado"' in row
    select = _render(
        filter_select(
            "Tipo",
            rx.select.item("Todos", value="all"),
            select_id="kind",
            value="all",
            on_change=rx.noop(),
        )
    )
    assert 'htmlFor:"kind"' in select and 'id:"kind"' in select and '"Tipo"' in select


def test_the_filters_button_says_how_many_are_on() -> None:
    rendered = _render(filters_button(_ChipState.n, rx.noop()))
    assert rendered.count("RadixThemesButton") == 1
    assert "Filtros: 1 activo" in rendered and "Filtros: " in rendered and " activos" in rendered
    assert "aria-pressed" not in rendered and "solid" not in rendered


def test_the_named_screens_use_the_shared_chip() -> None:
    for function in (
        creative_pages._state_chip,
        approved_page._kind_filter,
        planner_drawer._kind_filter,
        inbox_list_page._chip,
        settings_page._website_question,
    ):
        source = inspect.getsource(function)
        assert "choice_chip(" in source, function.__name__
        assert "rx.button(" not in source and "rx.el.button(" not in source, function.__name__
    for function in (
        creative_pages._gallery_toolbar,
        approved_page._kind_filter,
        seasonal_ui._kind_filter,
    ):
        assert "filter_select(" in inspect.getsource(function), function.__name__
    assert "filters_button(" in inspect.getsource(planner_page._toolbar)


def test_the_way_out_shows_only_with_a_filter_on() -> None:
    for component, filtered, clear in (
        (creative_pages._gallery_toolbar(), "is_filtered", "clear_filters"),
        (approved_page._kind_filter(), "approved_is_filtered", "clear_approved_filters"),
        (seasonal_ui._kind_filter(), '=== "all"', "set_kind_filter"),
    ):
        rendered = _render(component)
        assert filtered in rendered and clear in rendered and "Quitar filtros" in rendered
