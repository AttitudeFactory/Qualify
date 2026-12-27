"""CONS-7: the two button links that leave the app stay ONE element that opens a new tab.

`ui.button_link` navigates inside the app, so these two are built by hand: a plain `<a>`
that takes the button's look (`as_child`), never a button inside a link.
"""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest
import reflex as rx

from .creative_pages import _inspiration_card
from .planner_drawer import _detail_footer


@pytest.mark.parametrize("build", [lambda: _inspiration_card("piece"), _detail_footer])
def test_external_button_link_opens_a_new_tab(build: Callable[[], rx.Component]) -> None:
    rendered = str(build())
    # one element: the button hands its look to the link right inside it
    assert re.search(r'asChild:true[^<>]*?jsx\(ReactRouterLink,\{[^{}]*target:"_blank"', rendered)
    assert 'target:"_blank"' in rendered
    assert 'rel:"noopener noreferrer"' in rendered
