"""One shape for empty, error and refresh notices (CONS-13, m-25418615)."""

from __future__ import annotations

import ast
import importlib
import inspect
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import reflex as rx

from Qualify.ui import empty_state, refresh_button, retry_callout
from Qualify.ui.tokens import TAP

_HERE = Path(__file__).parent

_RETRY_SCREENS = (
    "responder_page",
    "home_page",
    "results_page",
    "inbox_list_page",
    "chat_thread",
    "ice_breakers_panel",
    "conversations_page",
    "variations_view",
)

#: Files this change did not touch (other open PRs own them).
_NOT_WALKED = {"content_generator", "whatsapp_tab_chats"}


class _Probe(rx.State):
    busy: bool = False
    lost: bool = False


def _walk(component: rx.Component) -> Iterator[rx.Component]:
    yield component
    for child in component.children:
        yield from _walk(child)


def _is_card(component: rx.Component) -> bool:
    return "q-card" in str(component.class_name)


def _is_notice(component: rx.Component) -> bool:
    return "q-empty" in str(component.class_name)


def _nested_cards(tree: rx.Component) -> list[rx.Component]:
    """The cards `empty_state(card=True)` produced that sit inside another card."""
    found: list[rx.Component] = []

    def visit(node: rx.Component, inside_card: bool) -> None:
        card = _is_card(node)
        if card and inside_card and any(_is_notice(child) for child in node.children):
            found.append(node)
        for child in node.children:
            visit(child, inside_card or card)

    visit(tree, False)
    return found


def test_retry_callout_passes_loading_to_the_button() -> None:
    rendered = str(retry_callout("Falló", rx.toast.info("x"), loading=_Probe.busy))
    assert "loading:" in rendered and "busy" in rendered
    assert "Reintentar" in rendered and TAP in rendered
    assert 'type:"button"' in rendered


def test_retry_callout_offers_login_when_the_session_is_gone() -> None:
    tree = retry_callout("Falló", rx.toast.info("x"), session_lost=_Probe.lost)
    assert "Iniciar sesi" in str(tree) and "/login" in str(tree)
    # soft, like «Reintentar»: it shows next to content and its filled button
    assert str(tree).count('variant:"soft"') == 2
    assert "Iniciar sesi" not in str(retry_callout("Falló", rx.toast.info("x")))


def test_empty_state_takes_a_card_only_when_asked() -> None:
    assert not any(map(_is_card, _walk(empty_state("inbox", "Título", "Texto"))))
    tree = empty_state("inbox", "Título", "Texto", card=True)
    assert _is_card(tree) and any(map(_is_notice, _walk(tree)))


def test_empty_state_refuses_a_compact_card() -> None:
    with pytest.raises(ValueError):
        empty_state("inbox", "Título", "Texto", compact=True, card=True)


def test_refresh_button_has_a_word_a_name_and_a_thumb_size() -> None:
    rendered = str(refresh_button(rx.toast.info("x"), aria_label="Actualizar menciones"))
    assert "Actualizar" in rendered and "Actualizar menciones" in rendered
    assert TAP in rendered and 'size:"2"' in rendered and 'variant:"ghost"' in rendered
    assert 'type:"button"' in rendered
    assert "aria-label" not in str(refresh_button(rx.toast.info("x")))


@pytest.mark.parametrize("module", _RETRY_SCREENS)
def test_the_screen_uses_retry_callout_and_draws_no_retry_of_its_own(module: str) -> None:
    tree = ast.parse((_HERE / f"{module}.py").read_text(encoding="utf-8"))
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    names = [getattr(call.func, "id", getattr(call.func, "attr", "")) for call in calls]
    assert "retry_callout" in names
    for call, name in zip(calls, names, strict=True):
        if name in ("button", "icon_button"):
            words = [a.value for a in call.args if isinstance(a, ast.Constant)]
            assert "Reintentar" not in words, f"{module}.py:{call.lineno}"


def test_the_empty_campaigns_title_says_what_is_missing() -> None:
    source = (_HERE / "whatsapp_tab_campaigns.py").read_text(encoding="utf-8")
    assert '"Todavía no has enviado promociones"' in source


def _modules_with_empty_notices() -> list[str]:
    return sorted(
        path.stem
        for path in _HERE.glob("*.py")
        if not path.name.startswith("test_")
        and path.stem not in _NOT_WALKED
        and re.search(r"(?<!\w)empty_state\(", path.read_text(encoding="utf-8"))
    )


def _trees(module: str) -> Iterator[tuple[str, rx.Component]]:
    """Every component a module builds without arguments: pages, tabs and blocks."""
    loaded = importlib.import_module(f"Qualify.{module}")
    for name, function in inspect.getmembers(loaded, inspect.isfunction):
        if function.__module__ != loaded.__name__ or inspect.signature(function).parameters:
            continue
        try:
            tree = function()
        except Exception:  # helpers that need a Reflex context of their own
            continue
        if isinstance(tree, rx.Component):
            yield name, tree


@pytest.mark.parametrize("module", _modules_with_empty_notices())
def test_no_empty_notice_puts_a_card_inside_a_card(module: str) -> None:
    for name, tree in _trees(module):
        assert not _nested_cards(tree), f"{module}.{name}"


def test_the_walk_sees_the_notices_it_is_asked_about() -> None:
    """A walk that reaches no notice would pass for any nesting."""
    reached = {
        module
        for module in _modules_with_empty_notices()
        if any(_is_notice(node) for _, tree in _trees(module) for node in _walk(tree))
    }
    print("not reached:", sorted(set(_modules_with_empty_notices()) - reached))
    assert len(reached) > 25


def test_a_failed_replies_read_is_never_an_empty_queue() -> None:
    """The error offers «Reintentar» and the «No hay respuestas» notice waits."""
    from . import inbox_page

    assert "retry_callout(" in inspect.getsource(inbox_page._replies_load_error_block)
    assert "load_error" in inspect.getsource(inbox_page._replies_list)
