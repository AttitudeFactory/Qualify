"""`fact` (m-25464047): a labelled datum, «Sin datos» when there is none."""

from __future__ import annotations

import reflex as rx

from Qualify.ad_results_vm import UNAVAILABLE
from Qualify.ui import tokens as T
from Qualify.ui.fact import NO_DATA, fact


class _FactProbe(rx.State):
    text: str = ""
    maybe: str | None = None
    number: int = 0


def _value(component: rx.Component) -> str:
    return str(component.children[1])


_MUTED = f'"{T.TEXT_MUTED}"'


def test_a_value_is_shown_under_its_muted_label_and_wraps() -> None:
    component = fact("Botón", "Comprar")
    label, value = str(component.children[0]), _value(component)
    assert '"Bot\\u00f3n"' in label and 'size:"1"' in label and _MUTED in label
    assert '"Comprar"' in value and 'size:"2"' in value
    assert '["color"] : "inherit"' in value
    assert '["overflowWrap"] : "anywhere"' in value and '["whiteSpace"] : "pre-wrap"' in value
    assert "weight" not in value
    assert 'gap:"1"' in str(component) and '["minWidth"] : "0"' in str(component)


def test_size_3_is_medium() -> None:
    value = _value(fact("Gasto", "$1", size="3"))
    assert 'size:"3"' in value and 'weight:"medium"' in value


def test_empty_and_sin_datos_are_muted() -> None:
    for given in ("", UNAVAILABLE):
        value = _value(fact("Gasto", given))
        assert f'"{UNAVAILABLE}"' in value
        assert _MUTED in value and '"inherit"' not in value


def test_a_var_falls_back_in_the_browser() -> None:
    for var in (_FactProbe.text, _FactProbe.maybe):
        value = _value(fact("Gasto", var))
        assert UNAVAILABLE in value and _MUTED in value and "inherit" in value
        assert "?" in value  # a conditional, not a fixed text


def test_a_zero_is_a_value() -> None:
    for given in (0, "0"):
        value = _value(fact("Clics", given))
        assert UNAVAILABLE not in value and _MUTED not in value
    # compared with null and "", never by truth: a 0 is false in the browser
    shown = _value(fact("Clics", _FactProbe.number))
    assert '?.valueOf?.() === ""' in shown and "null" in shown


def test_props_reach_the_stack() -> None:
    assert '"data-x"' in str(fact("a", "b", custom_attrs={"data-x": "1"}))


def test_the_ads_screen_ships_the_same_words() -> None:
    """`fact` mutes them by comparing, so the two constants must not drift apart."""
    assert NO_DATA == UNAVAILABLE
