"""A new menu, born with the business's usual answers (m-24936836).

`build_starter_menu(facts)` is what «Nuevo menú» saves as version 1: the greeting with the
business's name, and the answers a food business is asked every day — «Ver menú y pedir»,
«Horario», «Domicilio», «Dónde estamos», «Formas de pago», «Reservas», «Hablar con
alguien» (spec: `docs/ux-whatsapp-respuestas-de-siempre.md` §2). What Qualify knows goes
in (`StarterFacts`); what it does not is a **gap in brackets**, `[hora de abrir]`, never an
invented datum — the fast-food example (`examples.BIANKI_DEMO_MENU`, «Calle 10 # 5-20»,
«12:00 a 22:00») stays for the engine tests and never seeds a menu.

**A gap never reaches a customer.** `definition_gaps` lists every gap a customer could
read (the welcome, the shortcuts and command hints, and every step reachable from the
entry); the editor refuses to publish
while there is one and the provider refuses again (`MenuHasGaps`), so a stale tab or an
older version cannot slip one through.

**How answers become WhatsApp messages** (Meta: 3 reply buttons, a list of 10 rows): up to
`MAX_BUTTONS` answers are all buttons; with more, the first `BUTTONS_WITH_MORE` are
buttons and the last button is «Más preguntas», which opens a list with the rest — at
most `MAX_ANSWERS` in all. The editor's guided step re-lays them out with the same rule.

What counts as a gap: text in square brackets on one line, `[hora de abrir]`. A Markdown
link, `[nuestra carta](https://…)` — brackets followed by «(» — is NOT a gap, so an older
version with links still publishes.

Pure: no DB, no network. The definition shape is `schema.MenuDefinition` as is — nothing
here needs a migration.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from qualify_api.catalog.order import category_key
from qualify_api.whatsapp.menus.schema import (
    MAX_BUTTONS,
    MAX_LIST_ROWS,
    ButtonsNode,
    CollectNode,
    ListNode,
    MenuDefinition,
    OrderSummaryNode,
    ProductsNode,
    TextNode,
)

#: The categories list's text in a food menu (m-24955838); the schema default is neutral.
FOOD_CATEGORIES_BODY: Final = "¿Qué se te antoja?"

# --- The layout rule ---------------------------------------------------------------------

#: With more answers than buttons, the last button opens the list of the rest.
BUTTONS_WITH_MORE: Final = MAX_BUTTONS - 1
MAX_ANSWERS: Final = BUTTONS_WITH_MORE + MAX_LIST_ROWS  # 12
#: An answer may be a button (20 characters) or a list row (24): 20 keeps it movable.
ANSWER_LABEL_MAX: Final = 20

MORE_OPTION_ID: Final = "mas_preguntas"
MORE_NODE_ID: Final = "mas_preguntas"
MORE_LABEL: Final = "Más preguntas"
MORE_BODY: Final = "Elige lo que quieres saber."
MORE_BUTTON: Final = "Ver preguntas"
MORE_SECTION: Final = "Más preguntas"

# --- Gaps --------------------------------------------------------------------------------

# «[…]» on one line, not followed by «(» (that is a Markdown link, not a gap).
_GAP_RE = re.compile(r"\[([^\[\]\n]{1,80})\](?!\()")
#: `Gap.node_id` of the entry's shortcuts and command hints (a node id never has «:»).
ENTRY_SHORTCUTS: Final = "entry:shortcuts"
# Keys whose values are identifiers or enums, never text a customer reads.
_NOT_TEXT_KEYS = frozenset(
    {
        "id",
        "kind",
        "next",
        "next_after_pick",
        "confirm_next",
        "add_more_next",
        "cancel_next",
        "source",
        "reason",
        "field",
        "validation",
    }
)


def find_gaps(text: str) -> list[str]:
    """The bracketed gaps of `text`, in order, each once: «[hora de abrir]» → «hora de
    abrir»."""
    out: list[str] = []
    for match in _GAP_RE.finditer(text or ""):
        name = match.group(1).strip()
        if name and name not in out:
            out.append(name)
    return out


def _texts(value: Any, key: str = "") -> Iterable[str]:
    if key in _NOT_TEXT_KEYS:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for k, v in value.items():
            yield from _texts(v, str(k))
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _texts(item)


def _refs(node: Any) -> list[str]:
    if isinstance(node, TextNode | CollectNode):
        return [node.next] if node.next else []
    if isinstance(node, ButtonsNode):
        return [o.next for o in node.options]
    if isinstance(node, ListNode):
        return [r.next for s in node.sections for r in s.rows]
    if isinstance(node, ProductsNode):
        return [node.next_after_pick]
    if isinstance(node, OrderSummaryNode):
        return [node.confirm_next, node.add_more_next, node.cancel_next]
    return []


def reachable_nodes(definition: MenuDefinition) -> list[str]:
    """Every step a customer can reach: from the start step and from every entry door
    (keywords, shortcuts, commands, the fallback), along the arrows."""
    entry = definition.entry
    roots = [
        definition.start_node,
        *entry.keywords.values(),
        *(ib.node for ib in entry.ice_breakers),
        *(c.node for c in entry.commands),
        *([entry.fallback_node] if entry.fallback_node else []),
    ]
    return reachable_from(roots, {i: _refs(n) for i, n in definition.nodes.items()})


def reachable_from(roots: Iterable[str], refs: Mapping[str, Sequence[str]]) -> list[str]:
    """`reachable_nodes` over bare arrows (`refs`: step id → where it leads), for a draft
    that does not validate yet; a root or arrow to a step not in `refs` is ignored."""
    queue = list(roots)
    seen: list[str] = []
    while queue:
        node_id = queue.pop(0)
        if node_id in seen or node_id not in refs:
            continue
        seen.append(node_id)
        queue.extend(refs[node_id])
    return seen


@dataclass(frozen=True)
class Gap:
    """The gaps of one place a customer reads: a step (`node_id`), the welcome (None) or
    the shortcuts and commands (`ENTRY_SHORTCUTS`)."""

    node_id: str | None
    names: tuple[str, ...]


def definition_gaps(definition: MenuDefinition, *, payments_offered: bool = False) -> list[Gap]:
    """Every gap a customer could read; empty when the menu can be published. With
    `payments_offered` (the business offers ≥ 1 payment method, m-24955648) the
    starter's «Formas de pago» answer is composed live from them, so its stored gap is
    never read and does not block; without, it blocks as before."""
    out: list[Gap] = []
    welcome = find_gaps(definition.entry.welcome or "")
    if welcome:
        out.append(Gap(None, tuple(welcome)))
    entry = definition.entry
    shortcuts: list[str] = []
    for text in [*(ib.text for ib in entry.ice_breakers), *(c.hint for c in entry.commands)]:
        shortcuts.extend(n for n in find_gaps(text) if n not in shortcuts)
    if shortcuts:
        out.append(Gap(ENTRY_SHORTCUTS, tuple(shortcuts)))
    for node_id in reachable_nodes(definition):
        if payments_offered and is_payment_answer(node_id, definition.nodes[node_id]):
            continue
        node = definition.nodes[node_id].model_dump(mode="json", exclude={"title"})
        names: list[str] = []
        for text in _texts(node):
            names.extend(n for n in find_gaps(text) if n not in names)
        if names:
            out.append(Gap(node_id, tuple(names)))
    return out


class MenuHasGaps(Exception):
    """A version with a gap was asked to go live: refused before anything is written."""


# --- What Qualify knows ------------------------------------------------------------------


@dataclass(frozen=True)
class StarterFacts:
    """Facts already in Postgres (or already on screen): never a guess."""

    business_name: str = ""  # the brand's name, else the number's verified name
    address: str = ""  # the WhatsApp profile's address, when the screen already read it
    city: str = ""  # «Tu marca» → connect.city
    sector: str = ""  # «Tu marca» → connect.sector (only the food set exists yet)
    #: m-24955648: the business's ACTIVE payment methods, in their order, each already
    #: phrased (`payment_phrase`). Empty → the answer keeps its gap.
    payment_methods: tuple[str, ...] = ()


# --- The food set (spec §2, the table «Respuestas con las que nace el menú de comida») ----

NAME_GAP: Final = "[nombre de tu negocio]"
GREETING: Final = (
    "¡Hola! Gracias por escribir a {name}. Aquí ves el menú, haces tu pedido y resuelves tus dudas."
)
QUESTION: Final = "¿En qué te ayudamos?"
HOURS_TEXT: Final = (
    "Abrimos de [qué días], de [hora de abrir] a [hora de cerrar]. Cuando quieras pedir, "
    "escribe *menú*."
)
DELIVERY_TEXT: Final = (
    "Llevamos tu pedido a [barrios o zona]. El envío cuesta [precio del envío] y tarda unos "
    "[minutos] minutos. Para pedir, escribe *menú*."
)
LOCATION_TEXT: Final = "Estamos en {address}. ¡Te esperamos!"
LOCATION_GAP: Final = "[dirección y barrio]"
PAYMENT_TEXT: Final = (
    "Puedes pagar con [formas de pago: efectivo, transferencia…]. Te confirmamos el total "
    "antes de pagar."
)
RESERVATIONS_TEXT: Final = (
    "Para reservar, escríbenos el día, la hora y para cuántas personas. Te confirmamos en "
    "[cuánto tardas en responder]."
)
PERSON_TEXT: Final = "Te paso con una persona del equipo; en un momento te responden."
#: «Producto agregado» (m-25192038 UX review): says what the customer can type next. A
#: menu published with the old text (`ADDED_BODY_V1`) shows the new one at runtime; an
#: owner's own wording is never replaced.
ADDED_BODY: Final = (
    "Listo, lo agregué a tu pedido. ¿Quieres más de uno? Escribe cuántos (por ejemplo, "
    "2). También puedes escribir una nota, como «sin cebolla»."
)
ADDED_BODY_V1: Final = "Listo, lo agregué a tu pedido. ¿Qué sigue?"
#: The confirmed-order handoff's default text, and what it says to a customer who picks
#: the order up (m-25192038) — swapped only while the text is still this default.
CONFIRMED_MESSAGE: Final = (
    "¡Gracias! Una persona del equipo confirma tu pedido y el tiempo de entrega en un momento."
)
PICKUP_CONFIRMED_MESSAGE: Final = (
    "¡Gracias! Una persona del equipo te confirma a qué hora puedes pasar a buscarlo."
)


#: How the «Formas de pago» answer names a currency (UX spec `ux-paso-de-pago.md` §6).
CURRENCY_WORDS: Final[dict[str, str]] = {
    "VES": "bolívares",
    "COP": "pesos",
    "UYU": "pesos",
    "USD": "dólares",
    "USDT": "USDT",
}
PAYMENT_LIST_CLOSING: Final = "Te pasamos los datos al terminar tu pedido."
#: The same, when the customer picks a method right there (m-25389784).
PAYMENT_DATA_CLOSING: Final = "Elige una opción y te pasamos los datos."


# --- The live «Formas de pago» answer (m-24955648, spec ux-paso-de-pago.md §6) ---------

#: The id the starter gives its «Formas de pago» answer (also when «Agregar otra
#: respuesta» brings it back). A step the owner creates gets a slug PLUS a random suffix
#: (`ids.new_node_id`: «formas-de-pago-3fa9»), so a hand-made answer can never carry this
#: bare id: identity, not title, decides which answer is composed.
PAYMENT_ANSWER_NODE_ID: Final = "pagos"


#: Sent instead of a stored gap when a menu published while methods were offered later
#: has none: «a gap never reaches a customer» (copy to confirm with UX).
PAYMENT_ANSWER_UNSET: Final = "Al terminar tu pedido, una persona del equipo te dice cómo pagar."


def is_payment_answer(node_id: str, node: Any) -> bool:
    """The starter's «Formas de pago» text answer — the one composed live."""
    return node_id == PAYMENT_ANSWER_NODE_ID and getattr(node, "kind", None) == "text"


def gives_payment_data(definition: MenuDefinition) -> bool:
    """Whether this menu version lets the customer pick a method in its «Formas de pago»
    answer and get its data without an order (m-25389784)."""
    node = definition.nodes.get(PAYMENT_ANSWER_NODE_ID)
    return isinstance(node, TextNode) and node.offers_payment_data


def composed_payment_text(options: Iterable[Any], *, gives_data: bool = False) -> str:
    """The answer a customer reads while the business offers methods: `payment_text`
    over `options` (anything with `name`, `currency`, `pay_on_delivery`, in order).
    `gives_data`: the methods to pick from go under it (`gives_payment_data`)."""
    return payment_text(
        tuple(
            payment_phrase(o.name, getattr(o, "currency", ""), getattr(o, "pay_on_delivery", False))
            for o in options
        ),
        closing=PAYMENT_DATA_CLOSING if gives_data else PAYMENT_LIST_CLOSING,
    )


@dataclass(frozen=True)
class PaymentAnswer:
    """For the editor (m-24955648 §6): whether the starter's «Formas de pago» answer is
    composed live right now, and the text a customer would read."""

    node_id: str
    auto_composed: bool
    text: str
    stored_text: str
    #: The stored text still holds a `[…]` gap: the editor shows it as unfinished, and a
    #: customer would read `PAYMENT_ANSWER_UNSET` instead if no method were offered.
    stored_has_gap: bool = False


def payment_answer(definition: MenuDefinition, options: Sequence[Any]) -> PaymentAnswer | None:
    """`None` when the menu has no starter «Formas de pago» answer."""
    node = definition.nodes.get(PAYMENT_ANSWER_NODE_ID)
    if node is None or not is_payment_answer(PAYMENT_ANSWER_NODE_ID, node):
        return None
    stored = str(getattr(node, "body", ""))
    composed = bool(options)
    return PaymentAnswer(
        node_id=PAYMENT_ANSWER_NODE_ID,
        auto_composed=composed,
        text=(
            composed_payment_text(options, gives_data=gives_payment_data(definition))
            if composed
            else stored
        ),
        stored_text=stored,
        stored_has_gap=bool(find_gaps(stored)),
    )


#: Folded words that already say «paid on delivery» in a method's name.
_ON_DELIVERY_WORDS: Final = ("recibir", "contra entrega", "contraentrega", "al entregar")


def payment_phrase(name: str, currency: str = "", pay_on_delivery: bool = False) -> str:
    """One method as the answer names it: «Pago móvil (en bolívares)», «Efectivo al
    recibir». The owner's spelling is kept."""
    cleaned = " ".join((name or "").split())
    if not cleaned:
        return ""
    if pay_on_delivery:
        # «Efectivo al recibir» (the screen's shortcut) already says it: never twice.
        folded = category_key(cleaned)
        if any(word in folded for word in _ON_DELIVERY_WORDS):
            return cleaned
        return f"{cleaned} al recibir"
    word = CURRENCY_WORDS.get((currency or "").strip().upper())
    return f"{cleaned} (en {word})" if word else cleaned


def _join_es(items: Sequence[str]) -> str:
    """«A», «A y B», «A, B y C»."""
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} y {items[-1]}"


def payment_text(phrases: Sequence[str], *, closing: str = PAYMENT_LIST_CLOSING) -> str:
    """The «Formas de pago» answer: the business's active methods when it has them
    («Aceptamos Pago móvil (en bolívares), Bre-B (en pesos) y Efectivo al recibir. Te
    pasamos los datos al terminar tu pedido.»), else `PAYMENT_TEXT` with its gap — so
    `definition_gaps` still asks for it until the owner adds a method or writes it."""
    listed = _join_es(phrases)
    if not listed:
        return PAYMENT_TEXT
    return f"Aceptamos {listed}. {closing}"


#: Answers marked «Sugerida» while their text is still the one they were born with.
SUGGESTED_TEXTS: Final = frozenset({PAYMENT_TEXT, RESERVATIONS_TEXT})


@dataclass(frozen=True)
class StarterAnswer:
    """One answer of the food set, as «Agregar otra respuesta» brings it back after it
    was removed: `kind` is `products`, `text`, `handoff` (answers and passes the chat) or
    `person` (the fallback «hablar con una persona»)."""

    key: str  # the step id the starter gives it
    label: str
    kind: str
    text: str


STARTER_ANSWERS: Final[tuple[StarterAnswer, ...]] = (
    StarterAnswer("productos", "Ver menú y pedir", "products", ""),
    StarterAnswer("horario", "Horario", "text", HOURS_TEXT),
    StarterAnswer("domicilio", "Domicilio", "text", DELIVERY_TEXT),
    StarterAnswer("ubicacion", "Dónde estamos", "text", LOCATION_TEXT.format(address=LOCATION_GAP)),
    StarterAnswer("pagos", "Formas de pago", "text", PAYMENT_TEXT),
    StarterAnswer("reservas", "Reservas", "handoff", RESERVATIONS_TEXT),
    StarterAnswer("persona", "Hablar con alguien", "person", PERSON_TEXT),
)


def _clean(value: str, limit: int = 120) -> str:
    """One line, no brackets (a fact must never read as a gap), at most `limit`."""
    line = " ".join((value or "").split()).replace("[", "(").replace("]", ")")
    return line[:limit].rstrip()


def _location(facts: StarterFacts) -> str:
    address = _clean(facts.address, 200)
    if address:
        return LOCATION_TEXT.format(address=address.rstrip("."))
    city = _clean(facts.city, 60)
    place = f"{LOCATION_GAP}, {city}" if city else LOCATION_GAP
    return LOCATION_TEXT.format(address=place)


#: (option id, label, step id) in the starting order — the founder's 2026-11-03 call:
#: «Ver menú y pedir» and «Horario» are the two buttons.
_ANSWERS: Final[tuple[tuple[str, str, str], ...]] = (
    ("ver_menu", "Ver menú y pedir", "productos"),
    ("horario", "Horario", "horario"),
    ("domicilio", "Domicilio", "domicilio"),
    ("ubicacion", "Dónde estamos", "ubicacion"),
    ("pagos", "Formas de pago", "pagos"),
    ("reservas", "Reservas", "reservas"),
    ("persona", "Hablar con alguien", "persona"),
)


def lay_out(answers: list[dict[str, str]]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """(buttons, list rows) for ordered answers, by the layout rule. Each answer is
    `{"id", "label", "next"}`; the «Más preguntas» button is NOT included in `buttons`."""
    if len(answers) <= MAX_BUTTONS:
        return list(answers), []
    return list(answers[:BUTTONS_WITH_MORE]), list(answers[BUTTONS_WITH_MORE:MAX_ANSWERS])


def order_nodes(
    *,
    title: str = "Ver menú y pedir",
    added_body: str = ADDED_BODY,
    categories_body: str = FOOD_CATEGORIES_BODY,
) -> dict[str, Any]:
    """The steps of taking an order, from the catalog to the handoff. The defaults are the
    food set's; an empty `categories_body` leaves the schema's neutral one."""
    return {
        "productos": {
            "kind": "products",
            "title": title,
            "source": "catalog",
            "body": "Elige un producto para agregarlo a tu pedido.",
            "button_label": "Ver productos",
            "more_label": "Ver más",
            "page_size": MAX_LIST_ROWS,
            **({"categories_body": categories_body} if categories_body else {}),
            "next_after_pick": "agregado",
            "empty_body": "Por ahora no tenemos productos cargados. Escríbenos y te atendemos.",
        },
        "agregado": {
            "kind": "buttons",
            "title": "Producto agregado",
            "body": added_body,
            "options": [
                {"id": "agregar_mas", "label": "Agregar más", "next": "productos"},
                {"id": "ver_pedido", "label": "Ver mi pedido", "next": "resumen"},
                {"id": "cancelar", "label": "Cancelar pedido", "next": "cancelado"},
            ],
        },
        "resumen": {
            "kind": "order_summary",
            "title": "Resumen del pedido",
            "body": "Total: {total}\n¿Confirmas tu pedido?",
            "confirm_next": "direccion",
            "add_more_next": "productos",
            "cancel_next": "cancelado",
        },
        "direccion": {
            "kind": "collect",
            "title": "Pedir la dirección",
            "prompt": "¿A qué dirección te lo llevamos? Escríbela completa, con barrio.",
            "field": "direccion",
            "validation": "text",
            "error_message": "Necesito la dirección escrita para poder tomar el pedido.",
            "next": "pedido_confirmado",
        },
        "pedido_confirmado": {
            "kind": "handoff",
            "title": "Pedido confirmado",
            "message": CONFIRMED_MESSAGE,
            "reason": "order_confirmed",
        },
        "cancelado": {
            "kind": "text",
            "title": "Pedido cancelado",
            "body": "Listo, cancelé el pedido. Cuando quieras volver a empezar, escribe *menú*.",
        },
    }


def assemble_menu(
    answers: list[dict[str, str]],
    nodes: Mapping[str, Any],
    *,
    welcome: str,
    question: str = QUESTION,
) -> MenuDefinition:
    """A whole menu around its ordered `answers` (`lay_out`'s shape) and their steps, which
    must include `persona`. With the order steps, «menú» and «pedir» open the products."""
    buttons, rows = lay_out(answers)
    options = [*buttons]
    more: dict[str, Any] = {}
    if rows:
        options.append({"id": MORE_OPTION_ID, "label": MORE_LABEL, "next": MORE_NODE_ID})
        more[MORE_NODE_ID] = {
            "kind": "list",
            "title": MORE_LABEL,
            "body": MORE_BODY,
            "button_label": MORE_BUTTON,
            "sections": [
                {
                    "title": MORE_SECTION,
                    "rows": [{"id": r["id"], "title": r["label"], "next": r["next"]} for r in rows],
                }
            ],
        }
    keywords = {"hola": "inicio", "menú": "inicio"}
    if "productos" in nodes:
        keywords |= {"menú": "productos", "pedido": "productos", "pedir": "productos"}
    return MenuDefinition.model_validate(
        {
            "version": 1,
            "start_node": "inicio",
            "entry": {
                "on_first_message": True,
                "welcome": welcome,
                "keywords": {**keywords, "persona": "persona", "ayuda": "persona"},
                "fallback_node": "persona",
            },
            "nodes": {
                "inicio": {
                    "kind": "buttons",
                    "title": "Saludo",
                    "body": question,
                    "options": options,
                },
                **more,
                **nodes,
            },
        }
    )


def build_starter_menu(facts: StarterFacts) -> MenuDefinition:
    """The definition a new menu starts from. Valid as is (the gaps are text); publishing
    waits until `definition_gaps` is empty."""
    name = _clean(facts.business_name, 80) or NAME_GAP
    answers = [{"id": i, "label": label, "next": node} for i, label, node in _ANSWERS]
    nodes = {
        **order_nodes(),
        "horario": {"kind": "text", "title": "Horario", "body": HOURS_TEXT},
        "domicilio": {"kind": "text", "title": "Domicilio", "body": DELIVERY_TEXT},
        "ubicacion": {"kind": "text", "title": "Dónde estamos", "body": _location(facts)},
        "pagos": {
            "kind": "text",
            "title": "Formas de pago",
            "body": payment_text(facts.payment_methods),
            "offers_payment_data": True,
        },
        "reservas": {
            "kind": "handoff",
            "title": "Reservas",
            "message": RESERVATIONS_TEXT,
            "reason": "customer_request",
        },
        "persona": {
            "kind": "handoff",
            "title": "Hablar con alguien",
            "message": PERSON_TEXT,
            "reason": "customer_request",
        },
    }
    return assemble_menu(answers, nodes, welcome=GREETING.format(name=name))


__all__ = [
    "ANSWER_LABEL_MAX",
    "ENTRY_SHORTCUTS",
    "FOOD_CATEGORIES_BODY",
    "STARTER_ANSWERS",
    "BUTTONS_WITH_MORE",
    "MAX_ANSWERS",
    "MORE_BODY",
    "MORE_BUTTON",
    "MORE_LABEL",
    "MORE_NODE_ID",
    "MORE_OPTION_ID",
    "MORE_SECTION",
    "SUGGESTED_TEXTS",
    "Gap",
    "StarterAnswer",
    "MenuHasGaps",
    "PAYMENT_ANSWER_NODE_ID",
    "PAYMENT_ANSWER_UNSET",
    "PaymentAnswer",
    "composed_payment_text",
    "gives_payment_data",
    "is_payment_answer",
    "payment_answer",
    "reachable_from",
    "StarterFacts",
    "assemble_menu",
    "build_starter_menu",
    "definition_gaps",
    "find_gaps",
    "lay_out",
    "order_nodes",
    "reachable_nodes",
]
