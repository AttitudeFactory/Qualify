"""m-25418627: the products first in Galería; the rest is under them or in «Más opciones».

Structural, on the compiled render: no server, no database.
"""

from __future__ import annotations

import inspect
import json

from . import catalog_page
from .catalog_choose_vm import CHOOSE_BUTTON
from .catalog_order_vm import ORDER_BUTTON
from .catalog_vm import (
    GALLERY_SECTION_ID,
    GO_TO_MEDIA,
    GO_TO_WHATSAPP,
    MORE_OPTIONS,
    WHATSAPP_BLOCK_ID,
)
from .pinterest_ui import pinterest_section
from .ui import menu_item, more_menu


def _js(words: str) -> str:
    """The compiled page escapes non-ASCII the way JSON does."""
    return json.dumps(words)[1:-1]


def test_the_products_come_before_the_media_and_pinterest() -> None:
    source = inspect.getsource(catalog_page.catalog_index)
    normal = source[source.index("choose_view(),") :]
    order = [
        "_products_section()",
        "_empty(), choose_button()",
        "gallery_section()",
        "style_images_group()",
        "pinterest_section()",
    ]
    positions = [normal.index(part) for part in order]
    assert positions == sorted(positions)
    assert normal.count("choose_button()") == 1


def test_more_options_holds_the_seldom_used_actions() -> None:
    menu = str(catalog_page._more_options())
    for words in (MORE_OPTIONS, CHOOSE_BUTTON, ORDER_BUTTON, GO_TO_MEDIA, GO_TO_WHATSAPP):
        assert _js(words) in menu, words
    for handler in ("catalog_choose_state.start", "open_order", "toggle_retired"):
        assert handler in menu, handler
    assert GALLERY_SECTION_ID in menu and WHATSAPP_BLOCK_ID in menu
    assert "preventScroll: true" in menu and "prefers-reduced-motion" in menu


def test_ordering_is_not_a_button_of_the_page_body() -> None:
    assert not hasattr(catalog_page, "_order_button")
    assert inspect.getsource(catalog_page._products_section).count("open_order") == 0
    assert str(catalog_page._products_section()).count(".open_order") == 1  # the menu's


def test_the_whatsapp_block_is_under_the_grid_and_the_lost_access_over_it() -> None:
    source = inspect.getsource(catalog_page._products_section)
    assert source.index("lost_access_block()") < source.index("_grid()")
    assert source.index("_grid()") < source.index("bulk_block()")


def test_pinterest_is_conditional_in_galeria_but_always_finds_out() -> None:
    mount, block = pinterest_section().children
    assert "on_mount" in mount.event_triggers  # outside the condition
    assert "available_rx_state_" in str(block) and "Ideas de Pinterest" in str(block)
    clip = pinterest_section(from_clip=True)
    assert "on_mount" in clip.children[1].event_triggers  # as before: inside its section


def test_more_menu_with_words_shows_its_name() -> None:
    worded = str(more_menu(menu_item("Cerrar", "archive"), label=MORE_OPTIONS, words=True))
    assert f'"{_js(MORE_OPTIONS)}"' in worded
    assert "aria-label" not in worded and "IconButton" not in worded
    assert 'variant:"soft"' in worded and 'type:"button"' in worded
    plain = str(more_menu(menu_item("Cerrar", "archive"), label=MORE_OPTIONS))
    assert "aria-label" in plain and "IconButton" in plain and "title:" in plain
