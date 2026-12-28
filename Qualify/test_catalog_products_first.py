"""m-25418627: the products first in Galería; the rest is under them or in «Más opciones».

Structural, on the compiled render: no server, no database.
"""

from __future__ import annotations

import inspect
import json

import reflex as rx

from . import catalog_page
from .catalog_choose_page import can_choose
from .catalog_choose_vm import CHOOSE_BUTTON
from .catalog_order_vm import ORDER_BUTTON
from .catalog_vm import (
    GALLERY_SECTION_ID,
    GO_TO_MEDIA,
    GO_TO_WHATSAPP,
    MORE_OPTIONS,
    WHATSAPP_BLOCK_ID,
    WHATSAPP_REGION_LABEL,
)
from .catalog_whatsapp_state import CatalogWhatsAppState as W
from .pinterest_state import PinterestState as P
from .pinterest_ui import pinterest_section
from .ui import menu_item, more_menu

C = catalog_page.CatalogState
G = catalog_page.CatalogGalleryState
#: The connected WhatsApp block has something that cannot wait under the grid.
_ATTENTION = W.running | (W.summary_text != "") | (W.bulk_error != "") | (W.bulk_tone == "warn")
_FIRST = W.connected & _ATTENTION
_BELOW = W.not_connected | (
    W.connected & ~_ATTENTION & ((W.bulk_text != "") | (W.bulk_button != ""))
)


def _js(words: str) -> str:
    """The compiled page escapes non-ASCII the way JSON does."""
    return json.dumps(words)[1:-1]


def _conds(node: rx.Component) -> list[tuple[str, rx.Component]]:
    """(condition, what it draws) of every `rx.cond` under ``node``, in page order."""
    cond = getattr(node, "cond", None)
    own = [] if cond is None else [(str(cond), node.children[0])]
    return own + [found for child in node.children for found in _conds(child)]


def _as_drawn(condition: rx.Var[bool]) -> str:
    return _conds(rx.cond(condition, rx.box()))[0][0]


def _drawing(root: rx.Component, words: str) -> list[str]:
    """The conditions right around ``words``: no other condition in between."""
    return [c for c, then in _conds(root) if words in str(then) and not _conds(then)]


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


def test_each_menu_item_has_its_own_condition() -> None:
    menu = catalog_page._more_options()
    expected = {
        CHOOSE_BUTTON: can_choose(),
        ORDER_BUTTON: ~C.retired_on & C.has_products,
        "toggle_retired": C.has_retired & ~C.retired_on,
        GO_TO_MEDIA: G.loaded & G.available,
        GO_TO_WHATSAPP: _BELOW,
    }
    for words, condition in expected.items():
        found = _drawing(menu, words if words == "toggle_retired" else _js(words))
        assert found == [_as_drawn(condition)], words


def test_ordering_is_not_a_button_of_the_page_body() -> None:
    assert not hasattr(catalog_page, "_order_button")
    assert inspect.getsource(catalog_page._products_section).count("open_order") == 0
    assert str(catalog_page._products_section()).count(".open_order") == 1  # the menu's


def test_what_needs_attention_is_over_the_grid_and_the_rest_under_it() -> None:
    source = inspect.getsource(catalog_page._products_section)
    assert source.index("lost_access_block()") < source.index("attention_block()")
    assert source.index("attention_block()") < source.index("_grid()")
    assert source.index("_grid()") < source.index("bulk_block()")
    conds = _conds(catalog_page._products_section())
    [above] = [then for c, then in conds if c == _as_drawn(_FIRST)]
    [below] = [then for c, then in conds if c == _as_drawn(_BELOW) and "role:" in str(then)]
    assert "bulk_error" in str(above) and WHATSAPP_BLOCK_ID not in str(above)
    assert WHATSAPP_BLOCK_ID in str(below) and _js(WHATSAPP_REGION_LABEL) in str(below)
    assert 'role:"region"' in str(below) and "bulk_error" in str(below)


def test_pinterest_is_conditional_in_galeria_but_always_finds_out() -> None:
    mount, block = pinterest_section().children
    assert "on_mount" in mount.event_triggers  # outside the condition
    # a failed first read still shows its error
    [(condition, then), *_] = _conds(block)
    assert condition == _as_drawn(P.available | P.connected | P.load_failed)
    assert "Ideas de Pinterest" in str(then)
    clip = pinterest_section(from_clip=True)
    assert "on_mount" in clip.children[1].event_triggers  # as before: inside its section


def test_more_menu_with_words_shows_its_name() -> None:
    worded = str(more_menu(menu_item("Cerrar", "archive"), label=MORE_OPTIONS, words=True))
    assert f'"{_js(MORE_OPTIONS)}"' in worded
    assert "aria-label" not in worded and "IconButton" not in worded
    assert 'variant:"soft"' in worded and 'type:"button"' in worded
    plain = str(more_menu(menu_item("Cerrar", "archive"), label=MORE_OPTIONS))
    assert "aria-label" in plain and "IconButton" in plain and "title:" in plain
