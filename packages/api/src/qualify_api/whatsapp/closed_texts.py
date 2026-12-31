"""What a customer reads while the business is closed (m-25460500). Pure, no imports of ours:
the menu engine, the handler and the settings service all use it.

Only Qualify's own texts are here. A text the owner wrote in the menu is never changed; the
owner's notice goes through `fill_opening` and nothing else.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

#: The notice's one placeholder: «hoy a las 4 p. m.» (`open_hours.opening_text`).
OPENING_PLACEHOLDER: Final = "{apertura}"

DEFAULT_NOTICE: Final = (
    "¡Hola! Ahora estamos cerrados. Abrimos {apertura}. "
    "Puedes dejar tu pedido y te lo confirmamos cuando abramos."
)
DEFAULT_NOTICE_NO_ORDERS: Final = (
    "¡Hola! Ahora estamos cerrados y no estamos tomando pedidos. Abrimos {apertura}."
)
#: In place of the products, the order and its form while the owner takes no orders.
NO_ORDERS_TEXT: Final = "Ahora estamos cerrados y no estamos tomando pedidos. Abrimos {apertura}."
#: In place of the owner's notice when the customer had already confirmed an order and still has
#: steps to answer: «no estamos tomando pedidos» before «¿Cómo quieres pagar?» contradicts it.
FINISH_ORDER_TEXT: Final = (
    "Ahora estamos cerrados. Abrimos {apertura}. Puedes terminar el pedido que ya empezaste y "
    "te lo confirmamos cuando abramos."
)
#: An order that arrived anyway (WhatsApp's own cart, a form opened before closing).
ORDER_ARRIVED_TEXT: Final = (
    "Recibimos tu pedido, pero ahora estamos cerrados y todavía no está confirmado. "
    "Abrimos {apertura}. Una persona del equipo te responde cuando abramos."
)
#: The same when nothing in it could be read: a person looks at it.
UNREADABLE_ORDER_TEXT: Final = (
    "Ahora estamos cerrados. Abrimos {apertura}. Una persona del equipo te responde cuando abramos."
)


@dataclass(frozen=True)
class ClosedNow:
    """The business is closed right now and its owner turned the notice on."""

    opening: str
    takes_orders: bool = True
    #: The notice sent just before this answer already says no orders are taken.
    refusal_said: bool = False

    @property
    def no_orders(self) -> str:
        return fill_opening(NO_ORDERS_TEXT, self.opening)

    @property
    def finish_order(self) -> str:
        return fill_opening(FINISH_ORDER_TEXT, self.opening)

    def order_arrived(self, *, recorded: bool) -> str:
        return fill_opening(ORDER_ARRIVED_TEXT if recorded else UNREADABLE_ORDER_TEXT, self.opening)

    def instead_of(self, text: str, variants: Mapping[str, str]) -> str:
        """`text`, or its closed variant when it is EXACTLY one of Qualify's own."""
        variant = variants.get(text)
        return text if variant is None else fill_opening(variant, self.opening)


def fill_opening(template: str, opening: str) -> str:
    """The template with the next opening in place. «4 p. m.» already ends in a point, so
    one written right after the placeholder is not doubled."""
    if opening.endswith("."):
        template = re.sub(r"\{apertura\}\.(?!\.)", OPENING_PLACEHOLDER, template)
    return template.replace(OPENING_PLACEHOLDER, opening)
