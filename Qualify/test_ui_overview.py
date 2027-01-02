"""`ui.overview` (m-25464048): the table-or-cards pair and `progress_total`, with static
values and Vars. Pure component construction, offline."""

from __future__ import annotations

from typing import Any

import reflex as rx

from Qualify.ui.overview import card_line, progress_total, table_or_cards


class _Totals(rx.State):
    name: str = "Navidad"
    count: str = "2 de 4"
    value: int = 50


def _find(component: Any, tag: str) -> list[Any]:
    """Every component drawn with the React tag ``tag``, looking inside conds."""
    found = []
    if getattr(component, "tag", None) == tag:
        found.append(component)
    for child in getattr(component, "children", []):
        found += _find(child, tag)
    return found


def _bar(component: rx.Component) -> str:
    [bar] = _find(component, "Progress")
    return str(bar)


def test_the_name_the_count_and_the_bar() -> None:
    total = progress_total("Navidad 2026", "2 de 4 listos para aprobar", 50)
    name, count = _find(total, "Text")
    assert "Navidad 2026" in str(name) and 'size:"3"' in str(name) and 'weight:"bold"' in str(name)
    assert '["overflowWrap"] : "anywhere"' in str(name) and '["minWidth"] : "0"' in str(name)
    assert "2 de 4 listos para aprobar" in str(count) and 'size:"2"' in str(count)
    assert "q-nums" in str(count) and "var(--gray-11)" in str(count)
    bar = _bar(total)
    assert 'size:"3"' in bar and "value:50" in bar and "max:100" in bar
    assert "color" not in bar


def test_the_bar_is_named_by_the_label_and_reads_the_count() -> None:
    bar = _bar(progress_total("Navidad", "2 de 4", 50))
    assert '"aria-label":"Navidad"' in bar and '"aria-valuetext":"2 de 4"' in bar
    spoken = _bar(progress_total("Navidad", "2 de 4", 50, value_text="la mitad"))
    assert '"aria-valuetext":"la mitad"' in spoken


def test_vars_reach_the_name_the_bar_and_its_attributes() -> None:
    total = progress_total(_Totals.name, _Totals.count, _Totals.value)
    bar = _bar(total)
    for name, prop in (("name", "aria-label"), ("count", "aria-valuetext"), ("value", "value")):
        var = getattr(_Totals, name)._js_expr
        assert f'"{prop}":{var}' in bar or f"{prop}:{var}" in bar
    assert f'!(({_Totals.count._js_expr}?.valueOf?.() === ""?.valueOf?.()))' in str(total)


def test_an_empty_count_is_not_drawn() -> None:
    rendered = str(progress_total("Navidad", "", 0))
    assert '!((""?.valueOf?.() === ""?.valueOf?.()))' in rendered


def test_the_label_size_and_weight_are_chosen() -> None:
    total = progress_total("Marca", "40%", 40, size="2", weight="medium")
    name = str(_find(total, "Text")[0])
    assert 'size:"2"' in name and 'weight:"medium"' in name
    assert 'size:"3"' in _bar(total)  # the bar does not follow the label


def test_the_table_from_md_up_and_the_cards_below() -> None:
    desktop, phone = table_or_cards(rx.text("t"), rx.text("c")).children
    assert str(desktop.style["display"]) == str(
        rx.box(display=rx.breakpoints(initial="none", md="block")).style["display"]
    )
    assert str(phone.style["display"]) == str(
        rx.box(display=rx.breakpoints(initial="flex", md="none")).style["display"]
    )
    assert phone.tag == "Flex" and 'direction:"column"' in str(phone)


def test_a_card_line_wraps() -> None:
    line = str(card_line(rx.text("a"), rx.text("b")))
    assert 'wrap:"wrap"' in line and 'align:"center"' in line
