"""The account pickers have an accessible name (m-25463542).

A Radix select trigger is a `combobox` whose chosen option is only its value: without
`aria-label` a screen reader cannot tell what is being chosen.
"""

from collections.abc import Callable, Iterator

import pytest
import reflex as rx

from . import conversations_page, inbox_page, whatsapp_page


def _walk(component: rx.Component) -> Iterator[rx.Component]:
    yield component
    for child in component.children:
        yield from _walk(child)


@pytest.mark.parametrize(
    ("picker", "name"),
    [
        (inbox_page._connection_selector, "Cuenta de Instagram"),
        (conversations_page.account_selector, "Cuenta de Instagram"),
        (whatsapp_page.number_selector, "Número de WhatsApp"),
    ],
)
def test_the_select_trigger_is_named(picker: Callable[[], rx.Component], name: str) -> None:
    prop = f'"aria-label":{rx.Var.create(name)!s}'
    nodes = list(_walk(picker()))
    triggers = [node for node in nodes if type(node).__name__ == "SelectTrigger"]
    assert len(triggers) == 1
    assert [node for node in nodes if prop in node.render().get("props", [])] == triggers
