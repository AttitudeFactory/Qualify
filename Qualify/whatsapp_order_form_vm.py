"""What the menu editor says about the order form (m-25434832): how the number's form is, and
what happens when a customer orders. Pure: the facts come from the form's service, the paths
from `menu_route`. Nothing here is a step or decides what the engine does."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from qualify_api.whatsapp.flows import SENDABLE_FLOW_STATUSES
from qualify_api.whatsapp.menus.schema import ORDER_CONFIRM_ID

from .whatsapp_form_vm import EDIT_EDITOR, OPEN_EDITOR
from .whatsapp_menu_route import FORM_MISSING, NOTE_CANCELS, MenuRoute
from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_COLLECT,
    KIND_FLOW,
    KIND_HANDOFF,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_TEXT,
    MenuForm,
)

FORM_WORKING: Final = "Tu formulario está funcionando en tu menú."
FORM_MENU_UNPUBLISHED: Final = (
    "Tu formulario está listo. Falta publicar tu menú para que tus clientes lo vean."
)
FORM_NOT_CONNECTED: Final = "Tu formulario está listo, pero todavía no está conectado a tu menú."
FORM_NOT_CONNECTED_HERE: Final = (
    "Tu formulario funciona en el menú que ven tus clientes, pero no está conectado en este."
)
FORM_MENU_PAUSED: Final = "Tu formulario está listo, pero tu menú está en pausa."
FORM_CHANGED: Final = (
    "Tus clientes ven el formulario anterior. Publica tus cambios para que vean el nuevo."
)
FORM_UNPUBLISHED: Final = (
    "Te falta publicar tu formulario. Hasta entonces no puedes publicar este menú."
)
FORM_UNREADABLE: Final = "No pudimos revisar tu formulario."
CONTINUE_EDITOR: Final = "Seguir con mi formulario"
RETRY: Final = "Intentar de nuevo"

ACTION_EDIT: Final = "edit"  # the button opens the form's editor
ACTION_RETRY: Final = "retry"  # the button reads the form again

TYPES_PRODUCT: Final = "Tu cliente escribe lo que quiere."
PICKS_PRODUCT: Final = "Tu cliente elige de tus productos, con los precios de hoy."
ORDER_ARRIVES: Final = "Te llega el pedido al chat y ya puedes responder."
ASKS_PAYMENT: Final = "Le preguntamos cómo quiere pagar."
YOU_CONFIRM_TOTAL: Final = (
    "Tú le confirmas el total y, si no paga al recibir, le mandas los datos para pagar."
)
TOTAL_IF_UNCHANGED: Final = (
    "Si los precios no cambiaron y tienes existencias, le mandamos el total y la información "
    "de la forma de pago que elija. Si no, tú le confirmas el total y, si no paga al recibir, "
    "le mandas los datos para pagar."
)
YOU_AGREE_PAYMENT: Final = "Tú acuerdas el pago con tu cliente."
PAYMENTS_UNREADABLE: Final = "No pudimos revisar tus formas de pago."
ASKED_BEFORE_PERSON: Final = "Antes de pasarte el chat, le preguntamos cómo quiere pagar."
PAYMENT_REPLACES_MESSAGE: Final = (
    "Si viene de un pedido y elige una forma de pago, recibe esa información en lugar de este "
    "mensaje."
)


@dataclass(frozen=True)
class OrderFormStatus:
    text: str
    button: str = ""  # "" = no button
    action: str = ""  # ACTION_*, what `button` does
    asks_help: bool = False  # WhatsApp limited or blocked it: offer to write to us
    warns: bool = False  # the owner has something to look at
    says_loose: bool = False  # `text` already says the form is not connected


def order_form_status(
    *, ready: bool, notice: str, facts: Mapping[str, object] | None, loose: bool = False
) -> OrderFormStatus:
    """`ready`: customers can get a form now. `notice`: WhatsApp's warning about it. `facts`:
    `whatsapp_form_provider.order_form_facts`; empty = they could not be read. `loose`: in the
    menu on screen no customer gets to the form."""
    if notice:
        if ready:
            return OrderFormStatus(notice, EDIT_EDITOR, ACTION_EDIT, asks_help=True, warns=True)
        return OrderFormStatus(notice, asks_help=True, warns=True)
    if not facts:
        return OrderFormStatus(FORM_UNREADABLE, RETRY, ACTION_RETRY, warns=True)
    saved = facts["revision"] != 0
    if not ready:
        if saved:
            return OrderFormStatus(FORM_UNPUBLISHED, CONTINUE_EDITOR, ACTION_EDIT, warns=True)
        return OrderFormStatus(FORM_MISSING, OPEN_EDITOR, ACTION_EDIT, warns=True)
    # The service compares with the form it can publish over; when only the one with today's
    # prices works there is none, and «no es el mismo» would not mean unpublished changes.
    comparable = facts["published_status"] in SENDABLE_FLOW_STATUSES
    use = facts["menu_use"]
    if use == "live" and saved and comparable and not facts["same_as_published"]:
        text = FORM_CHANGED
    elif use == "paused":
        text = FORM_MENU_PAUSED
    elif loose:
        # `live` with a loose step: the menu that answers is not the one on screen.
        text = FORM_NOT_CONNECTED_HERE if use == "live" else FORM_NOT_CONNECTED
        return OrderFormStatus(text, EDIT_EDITOR, ACTION_EDIT, says_loose=True)
    else:
        text = FORM_WORKING if use == "live" else FORM_MENU_UNPUBLISHED
    return OrderFormStatus(text, EDIT_EDITOR, ACTION_EDIT)


@dataclass(frozen=True)
class OrderNotes:
    """What one step says about ordering; all empty on a step with nothing to say."""

    intro: str = ""
    then: list[str] = field(default_factory=list)  # numbered
    payment: str = ""  # a line without number
    adds_payments: bool = False  # «Agregar formas de pago»
    exit_keys: list[str] = field(default_factory=list)  # `RouteExit.key`s that show `exit_note`
    exit_note: str = ""
    person_note: str = ""


def order_notes(
    form: MenuForm, route: MenuRoute, *, live_form: bool, payments: int, blocked: bool = False
) -> list[OrderNotes]:
    """Parallel to `form.nodes`. `live_form`: the form has the products and today's prices.
    `payments`: active payment methods, -1 = could not be read. `blocked`: WhatsApp blocked the
    form, so its step takes the customer straight to a person."""
    kinds = {node_id: _kind(form, node_id) for node_id in route.steps}
    exits, people = _before_person(route, kinds) if payments > 0 else ({}, set())
    found: list[OrderNotes] = []
    for node in form.nodes:
        node_id = node.node_id.strip()
        if node.kind == KIND_FLOW:
            found.append(OrderNotes() if blocked else _form_notes(live_form, payments))
        elif node.kind == KIND_ORDER_SUMMARY and payments <= 0:
            unread = payments < 0
            found.append(
                OrderNotes(payment=PAYMENTS_UNREADABLE if unread else "", adds_payments=not unread)
            )
        elif node_id in people:
            found.append(OrderNotes(person_note=PAYMENT_REPLACES_MESSAGE))
        elif node_id in exits:
            found.append(OrderNotes(exit_keys=exits[node_id], exit_note=ASKED_BEFORE_PERSON))
        else:
            found.append(OrderNotes())
    return found


def _kind(form: MenuForm, node_id: str) -> str:
    return next(n.kind for n in form.nodes if n.node_id.strip() == node_id)


def _form_notes(live_form: bool, payments: int) -> OrderNotes:
    intro = PICKS_PRODUCT if live_form else TYPES_PRODUCT
    if payments < 0:
        return OrderNotes(intro=intro, payment=PAYMENTS_UNREADABLE)
    if not payments:
        return OrderNotes(intro=intro, payment=YOU_AGREE_PAYMENT, adds_payments=True)
    last = TOTAL_IF_UNCHANGED if live_form else YOU_CONFIRM_TOTAL
    return OrderNotes(intro=intro, then=[ORDER_ARRIVES, ASKS_PAYMENT, last])


#: The steps a confirmed order goes through on its way to a person. Picking a product changes
#: the order and undoes the confirmation; another summary confirms by itself.
_PASSES: Final = (KIND_TEXT, KIND_COLLECT, KIND_BUTTONS, KIND_LIST)


def _before_person(
    route: MenuRoute, kinds: Mapping[str, str]
) -> tuple[dict[str, list[str]], set[str]]:
    """({step: its exits where the engine asks how to pay}, {person steps they lead to}), from
    «Confirmar» of every summary customers reach, however many questions there are between."""
    exits: dict[str, list[str]] = {}
    people: set[str] = set()
    pending = [
        i for i, s in route.steps.items() if kinds[i] == KIND_ORDER_SUMMARY and not s.is_loose
    ]
    seen = set(pending)
    while pending:
        node_id = pending.pop()
        for way in route.steps[node_id].exits:
            if way.target is None or way.note == NOTE_CANCELS:
                continue
            if kinds[node_id] == KIND_ORDER_SUMMARY and way.key != ORDER_CONFIRM_ID:
                continue
            if kinds[way.target] == KIND_HANDOFF:
                exits.setdefault(node_id, []).append(way.key)
                people.add(way.target)
            elif kinds[way.target] in _PASSES and way.target not in seen:
                seen.add(way.target)
                pending.append(way.target)
    return exits, people
