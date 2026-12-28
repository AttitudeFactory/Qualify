"""Where each step of a menu draft leads and who reaches it (m-25434824).

Pure: no Reflex, database, network or positions. It takes the editor's `MenuForm`, even
with errors, and describes what the engine does that is not written as an arrow, in the
words the list and the map share. Everything is keyed by step id, never by list index.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

from qualify_api.whatsapp.menus.engine import CatalogItem, cancels_order, is_categories_mode
from qualify_api.whatsapp.menus.phrases import is_address_field
from qualify_api.whatsapp.menus.schema import (
    MAX_LIST_ROWS,
    ORDER_ADD_MORE_ID,
    ORDER_CANCEL_ID,
    ORDER_CONFIRM_ID,
    HandoffNode,
    MenuDefinition,
    OrderSummaryNode,
    ProductsNode,
    TextNode,
    normalize_keyword,
)
from qualify_api.whatsapp.menus.starter import is_payment_answer, reachable_from

from .whatsapp_menu_vm import (
    KIND_BUTTONS,
    KIND_COLLECT,
    KIND_FLOW,
    KIND_HANDOFF,
    KIND_LIST,
    KIND_ORDER_SUMMARY,
    KIND_PRODUCTS,
    KIND_TEXT,
    NONE_VALUE,
    MenuForm,
    NodeForm,
)

EXIT_AFTER: Final = "Después"
EXIT_PRODUCT_PICKED: Final = "Al elegir un producto"

END_HERE: Final = "Termina aquí"
END_PERSON: Final = "Sigue una persona"
END_FLOW: Final = "Te llega el pedido al chat"

BROKEN_TARGET: Final = "Falta elegir a dónde lleva"
RETURN_TO: Final = "↩ Vuelve a {step}"

NOTE_NO_PRODUCTS: Final = "Si no hay productos, el menú termina aquí."
NOTE_CATEGORIES_FIRST: Final = "Tu cliente elige primero la categoría."
NOTE_YES_NO: Final = "Las dos respuestas siguen al mismo paso."
NOTE_PICKUP: Final = "Agregamos el botón «Paso a buscarlo»."
NOTE_OPEN_ORDER: Final = "Si tu cliente ya tiene un pedido abierto, primero ve el resumen."
NOTE_PAYMENT_METHODS: Final = "Aquí mostramos tus formas de pago activas."
NOTE_PAYMENT_DATA: Final = "Tu cliente puede elegir una y recibir los datos."
NOTE_CANCELS: Final = "Cancela el pedido abierto."
NOTE_ASKS_PERSON: Final = "También llega aquí quien pide hablar con una persona."

ENTRY_START: Final = "start"
ENTRY_KEYWORD: Final = "keyword"
ENTRY_ICE_BREAKER: Final = "ice_breaker"
ENTRY_COMMAND: Final = "command"
ENTRY_FALLBACK: Final = "fallback"

START_LABEL: Final = "Cuando te escriben"
KEYWORD_LABEL: Final = "palabra clave «{word}»"
ICE_BREAKER_LABEL: Final = "pregunta inicial «{text}»"
COMMAND_LABEL: Final = "comando «/{name}»"
FALLBACK_LABEL: Final = "Llega aquí si, después de dos ayudas, seguimos sin entender."
FALLBACK_UNSET: Final = (
    "Después de dos ayudas, si seguimos sin entender, el chat pasa a una persona."
)
NOTE_WELCOME: Final = "Primero enviamos tu bienvenida."
NOTE_ONLY_KNOWN: Final = "Al primer mensaje solo contesta si reconoce lo que pide."
#: The legend of the keyword, ice breaker and command entries.
GLOBAL_ENTRIES_LEGEND: Final = "Funcionan en cualquier momento del chat."

_PERSON_NODE_ID: Final = "persona"  # the step `engine._person_handoff` looks for first


@dataclass(frozen=True)
class RouteExit:
    key: str  # the option id, or "next", "next_after_pick", "confirm", "add_more", "cancel"
    label: str
    section: str  # list rows only
    target: str | None  # None when `broken`
    broken: bool  # empty, or a step that no longer exists
    is_return: bool = False  # goes back to a step on the way here
    note: str = ""


@dataclass(frozen=True)
class RouteEntry:
    kind: str  # ENTRY_*
    label: str
    target: str | None  # None when `broken`, or on a fallback left to the engine
    broken: bool = False
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class RouteStep:
    node_id: str
    exits: tuple[RouteExit, ...]
    ending: str  # "" when the conversation goes on
    notes: tuple[str, ...]
    from_steps: tuple[str, ...]  # ids of the steps with an exit here
    from_entries: tuple[RouteEntry, ...]
    is_loose: bool  # no new customer gets here


@dataclass(frozen=True)
class MenuRoute:
    steps: dict[str, RouteStep]
    entries: tuple[RouteEntry, ...]


def _raw_exits(node: NodeForm) -> list[tuple[str, str, str, str]]:
    """(key, label, section, target as typed) of the CURRENT kind only: the form keeps the
    destinations of the kinds it had before."""
    kind = node.kind
    if kind == KIND_TEXT:
        # No «Después» chosen is how a text step ends, not a missing destination.
        return [] if node.next in ("", NONE_VALUE) else [("next", EXIT_AFTER, "", node.next)]
    if kind == KIND_COLLECT:
        return [("next", EXIT_AFTER, "", node.next)]
    if kind in (KIND_BUTTONS, KIND_LIST):
        return [
            (
                o.option_id.strip(),
                o.label,
                o.section.strip() if kind == KIND_LIST else "",
                o.next,
            )
            for o in node.options
        ]
    if kind == KIND_PRODUCTS:
        return [("next_after_pick", EXIT_PRODUCT_PICKED, "", node.next_after_pick)]
    if kind == KIND_ORDER_SUMMARY:
        return [
            (ORDER_CONFIRM_ID, node.confirm_label, "", node.confirm_next),
            (ORDER_ADD_MORE_ID, node.add_more_label, "", node.add_more_next),
            (ORDER_CANCEL_ID, node.cancel_label, "", node.cancel_next),
        ]
    if kind in (KIND_HANDOFF, KIND_FLOW):
        return []
    raise ValueError(f"unknown step kind {kind!r}")


def _cancel_view(form: MenuForm, nodes: dict[str, NodeForm]) -> MenuDefinition:
    """The unvalidated slice of the draft that `engine.cancels_order` reads."""
    built: dict[str, object] = {}
    for node_id, node in nodes.items():
        if node.kind == KIND_ORDER_SUMMARY:
            built[node_id] = OrderSummaryNode.model_construct(
                confirm_next=node.confirm_next,
                add_more_next=node.add_more_next,
                cancel_next=node.cancel_next,
            )
        elif node.kind == KIND_TEXT:
            built[node_id] = TextNode.model_construct()
        elif node.kind == KIND_HANDOFF:
            built[node_id] = HandoffNode.model_construct()
    return MenuDefinition.model_construct(nodes=built, start_node=form.start_node)


def _entries(form: MenuForm, known: dict[str, NodeForm]) -> list[RouteEntry]:
    def entry(kind: str, label: str, value: str, notes: tuple[str, ...] = ()) -> RouteEntry:
        found = value in known
        return RouteEntry(kind, label, value if found else None, not found, notes)

    if not form.on_first_message:
        start_notes: tuple[str, ...] = (NOTE_ONLY_KNOWN,)
    else:
        start_notes = (NOTE_WELCOME,) if form.welcome.strip() else ()
    out = [entry(ENTRY_START, START_LABEL, form.start_node, start_notes)]
    seen_words: set[str] = set()
    for kw in form.keywords:
        # As the saved payload does: an empty or repeated word never routes.
        word = normalize_keyword(kw.word)
        if word and word not in seen_words:
            seen_words.add(word)
            out.append(entry(ENTRY_KEYWORD, KEYWORD_LABEL.format(word=kw.word.strip()), kw.node))
    out += [
        entry(ENTRY_ICE_BREAKER, ICE_BREAKER_LABEL.format(text=ib.text.strip()), ib.node)
        for ib in form.ice_breakers
    ]
    out += [
        entry(ENTRY_COMMAND, COMMAND_LABEL.format(name=c.name.strip()), c.node)
        for c in form.commands
    ]
    if form.fallback_node in ("", NONE_VALUE):
        out.append(RouteEntry(ENTRY_FALLBACK, FALLBACK_UNSET, None))
    else:
        out.append(entry(ENTRY_FALLBACK, FALLBACK_LABEL, form.fallback_node))
    return out


def _returns(roots: Sequence[str], refs: dict[str, list[str]]) -> set[tuple[str, str]]:
    """The arrows that close a loop, walking depth first from `roots`."""
    found: set[tuple[str, str]] = set()
    path: set[str] = set()
    done: set[str] = set()

    def walk(node_id: str) -> None:
        path.add(node_id)
        for target in refs[node_id]:
            if target in path:
                found.add((node_id, target))
            elif target in refs and target not in done:
                walk(target)
        path.remove(node_id)
        done.add(node_id)

    for root in roots:
        if root in refs and root not in done:
            walk(root)
    return found


def _notes(
    node_id: str,
    node: NodeForm,
    catalog: Sequence[CatalogItem],
    payments_offered: bool,
    has_summary: bool,
) -> tuple[str, ...]:
    notes: list[str] = []
    if node.kind == KIND_PRODUCTS:
        notes.append(NOTE_NO_PRODUCTS)
        size = node.page_size.strip()
        products = ProductsNode.model_construct(
            page_size=int(size) if size.isdigit() else MAX_LIST_ROWS
        )
        if is_categories_mode(products, catalog):
            notes.append(NOTE_CATEGORIES_FIRST)
    elif node.kind == KIND_COLLECT:
        if node.validation == "yes_no":
            notes.append(NOTE_YES_NO)
        elif node.validation == "text" and is_address_field(node.field_name):
            notes.append(NOTE_PICKUP)
    elif node.kind == KIND_FLOW and has_summary:
        notes.append(NOTE_OPEN_ORDER)
    elif payments_offered and is_payment_answer(node_id, node):
        notes.append(NOTE_PAYMENT_METHODS)
        if node.offers_payment_data:
            notes.append(NOTE_PAYMENT_DATA)
    return tuple(notes)


_ENDINGS: Final = {KIND_HANDOFF: END_PERSON, KIND_FLOW: END_FLOW}


def menu_route(
    form: MenuForm,
    *,
    catalog: Sequence[CatalogItem] = (),
    payments_offered: bool = False,
) -> MenuRoute:
    """The route of the draft `form`. `catalog` and `payments_offered` (the business has an
    active payment method) only add notes. A step id used twice counts once, the first, as
    in the saved payload. Raises `ValueError` on a step kind it does not know."""
    nodes: dict[str, NodeForm] = {}
    for node in form.nodes:
        if node.node_id.strip():
            nodes.setdefault(node.node_id.strip(), node)
    entries = _entries(form, nodes)
    raw = {node_id: _raw_exits(node) for node_id, node in nodes.items()}
    refs = {node_id: [target for *_, target in exits] for node_id, exits in raw.items()}

    roots = [e.target for e in entries if e.target is not None]
    person = nodes.get(_PERSON_NODE_ID)
    if person is not None and person.kind == KIND_HANDOFF:
        roots.append(_PERSON_NODE_ID)
    reachable = set(reachable_from(roots, refs))
    returns = _returns([*roots, *sorted(nodes)], refs)

    cancel_view = _cancel_view(form, nodes)
    has_summary = any(n.kind == KIND_ORDER_SUMMARY for n in nodes.values())
    steps: dict[str, RouteStep] = {}
    for node_id, node in nodes.items():
        exits: list[RouteExit] = []
        for key, label, section, target in raw[node_id]:
            found = target in nodes
            cancels = (node.kind == KIND_ORDER_SUMMARY and key == ORDER_CANCEL_ID) or (
                node.kind in (KIND_BUTTONS, KIND_LIST) and cancels_order(cancel_view, key, target)
            )
            exits.append(
                RouteExit(
                    key=key,
                    label=label,
                    section=section,
                    target=target if found else None,
                    broken=not found,
                    is_return=(node_id, target) in returns,
                    note=NOTE_CANCELS if cancels else "",
                )
            )
        notes = _notes(node_id, node, catalog, payments_offered, has_summary)
        if node_id == _PERSON_NODE_ID and node.kind == KIND_HANDOFF:
            notes = (*notes, NOTE_ASKS_PERSON)
        ending = _ENDINGS.get(node.kind, "")
        if node.kind == KIND_TEXT and not exits:
            ending = END_HERE
        steps[node_id] = RouteStep(
            node_id=node_id,
            exits=tuple(exits),
            ending=ending,
            notes=notes,
            from_steps=(),
            from_entries=tuple(e for e in entries if e.target == node_id),
            is_loose=node_id not in reachable,
        )

    # Sorted, so reordering the list never changes what a step says.
    for node_id, step in steps.items():
        sources = tuple(s for s in sorted(nodes) if node_id in refs[s])
        steps[node_id] = replace(step, from_steps=sources)
    return MenuRoute(steps=steps, entries=tuple(entries))
