"""Referentes (Creadores) and Oportunidades in the new style (m-25249767): each failed read
of the list, a creator's sheet and Comparar has its own «Reintentar» or «Iniciar sesión»
and never reads as «no creators yet»; a wrong or foreign address is «not found» with the
way back; a failed session lookup never leaves a skeleton forever."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import pytest
import reflex as rx

from . import creators_state
from .creator_sheet_page import _foot, _not_read_yet, _sheet_unread, creator_sheet_index
from .creators_compare_page import _compare_unread, creators_compare_index
from .creators_page import _list_unread, _module_body, creators_index
from .creators_state import CreatorsCompareState, CreatorSheetState, CreatorsState
from .creators_vm import COMPARE_LOAD_FAILED, LOAD_FAILED, SHEET_LOAD_FAILED
from .signals_page import signals_index


def _rendered(component: rx.Component) -> str:
    return json.dumps(component.render(), default=str, ensure_ascii=False)


def _link_with_button(node: object, inside_link: bool = False) -> bool:
    if isinstance(node, dict):
        name = str(node.get("name", ""))
        if inside_link and "Button" in name:
            return True
        here = inside_link or name == "RadixThemesLink"
        return any(_link_with_button(child, here) for child in node.values())
    if isinstance(node, list):
        return any(_link_with_button(child, inside_link) for child in node)
    return False


def test_the_list_retries_and_never_shows_the_empty_state_on_a_failed_read() -> None:
    unread = _rendered(_list_unread())
    assert "Reintentar" in unread and "/login" in unread and "load" in unread
    body = _rendered(_module_body())
    assert body.index("Reintentar") < body.index("no revisaste")


def test_the_sheet_sends_a_wrong_address_back_and_retries_a_failed_read() -> None:
    page = _rendered(_sheet_unread())
    assert "No encontramos a este creador" in page and "/creadores" in page
    assert "Reintentar" in page and "/login" in page
    assert "Ir a tus creadores" not in _rendered(creator_sheet_index())


def test_a_creator_never_read_has_one_solid_button() -> None:
    page = _rendered(_not_read_yet())
    assert "Revisar ahora" in page
    # the foot's next step is soft here, solid on a read sheet
    assert "soft" in _rendered(_foot(solid=False))
    assert "soft" not in _rendered(_foot()).split("Quitar de tu lista")[0]


def test_comparar_retries_a_failed_read() -> None:
    page = _rendered(_compare_unread())
    assert "Reintentar" in page and "/login" in page


def test_no_link_wraps_a_button_on_these_screens() -> None:
    for page in (creators_index(), creator_sheet_index(), creators_compare_index()):
        assert not _link_with_button(page.render())
    assert not _link_with_button(signals_index().render())


@pytest.fixture
def broken_session(monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(_state: Any) -> None:
        raise RuntimeError("database down")

    monkeypatch.setattr(creators_state, "_session_ids", boom)


async def _drain(events: Any) -> None:
    if hasattr(events, "__aiter__"):
        async for _ in events:
            pass
    else:
        await events


@pytest.mark.asyncio
async def test_a_failed_session_lookup_is_an_error_never_a_skeleton(broken_session, monkeypatch):
    listing = CreatorsState()
    await _drain(CreatorsState.load.fn(listing))
    assert listing.load_error == LOAD_FAILED and not listing.loading

    sheet = CreatorSheetState()
    monkeypatch.setattr(CreatorSheetState, "_route_id", lambda self: UUID(int=1), raising=True)
    await _drain(CreatorSheetState.load.fn(sheet))
    assert sheet.load_error == SHEET_LOAD_FAILED and not sheet.loading

    comp = CreatorsCompareState()
    monkeypatch.setattr(CreatorsCompareState, "_requested", lambda self: [])
    await _drain(CreatorsCompareState.load.fn(comp))
    assert comp.load_error == COMPARE_LOAD_FAILED and not comp.loading
