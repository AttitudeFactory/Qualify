"""CONS-9 (m-25418611): one tabs piece for every screen (§12.4)."""

from __future__ import annotations

import inspect
from collections.abc import Callable

import pytest
import reflex as rx

from . import responder_page, results_page, whatsapp_page
from .ui import tab_strip
from .ui import tokens as T


class _TabState(rx.State):
    tabs: list[dict[str, str]] = []
    active: str = "a"

    @rx.event
    def pick(self, value: str | list[str]) -> None:
        self.active = str(value)


def _render(tabs: object) -> str:
    return str(
        tab_strip(
            tabs,  # type: ignore[arg-type]
            value=_TabState.active,
            on_change=_TabState.pick,
            label="Listas",
            select_id="sample-tabs",
        )
    )


def test_a_static_list_draws_both_controls() -> None:
    rendered = _render((("a", "Primera"), ("b", "Segunda")))
    assert "RadixThemesSegmentedControl.Root" in rendered and "RadixThemesSelect.Root" in rendered
    assert rendered.count('"Primera"') == 2 and rendered.count('"Segunda"') == 2


def test_a_var_list_is_walked_by_both_controls() -> None:
    rendered = _render(_TabState.tabs)
    assert rendered.count('value:tab_rx_state_?.["key"]') == 2
    assert rendered.count('tab_rx_state_?.["label"]') == 2


def test_the_handler_is_on_both_controls() -> None:
    rendered = _render((("a", "Primera"), ("b", "Segunda")))
    assert rendered.count("onValueChange:") == 2
    assert rendered.count(".pick") == 2


def test_the_visible_label_is_tied_to_a_44_px_select() -> None:
    rendered = _render((("a", "Primera"),))
    assert 'htmlFor:"sample-tabs"' in rendered and 'id:"sample-tabs"' in rendered
    assert "viendo" in rendered
    assert f'["minHeight"] : "{T.TAP}"' in rendered
    assert f'["height"] : "{T.TAP}"' in rendered  # the segments too
    # Only the segmented control takes the name: on the trigger it would hide the label.
    assert rendered.count('"aria-label":"Listas"') == 1


def test_the_segments_show_only_where_their_column_has_room() -> None:
    """Measured on the column: at 768 px beside the open menu the last tab was cut off."""
    rendered = _render((("a", "Primera"),))
    assert '["containerType"] : "inline-size"' in rendered
    segments, select = rendered.split("RadixThemesSegmentedControl.Root")
    hidden = '["@container %s(min-width: 800px)"] : ({ ["display"] : "none" })'
    assert hidden % "not " in segments and hidden % "" not in segments
    assert hidden % "" in select and hidden % "not " not in select


@pytest.mark.parametrize("strip", [responder_page._tab_strip, whatsapp_page.sub_strip])
def test_the_screens_draw_the_piece(strip: Callable[[], rx.Component]) -> None:
    rendered = str(strip())
    assert "RadixThemesSegmentedControl.Root" in rendered and "@container" in rendered


@pytest.mark.parametrize("module", [responder_page, results_page, whatsapp_page])
def test_no_screen_builds_its_own_strip(module: object) -> None:
    source = inspect.getsource(module)  # type: ignore[arg-type]
    assert "tab_strip(" in source
    assert "segmented_control" not in source
    assert "def _segment(" not in source and "def _choice_strip(" not in source
