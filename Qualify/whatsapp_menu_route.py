"""Where each step of a menu draft leads and who reaches it (m-25434824).

Pure: no Reflex, database, network or positions. It takes the editor's `MenuForm`, even
with errors, and describes what the engine does that is not written as an arrow, in the
words the list and the map share. Everything is keyed by step id, never by list index.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from qualify_api.whatsapp.menus.engine import (
    CatalogItem,
    Inbound,
    cancels_order,
    global_route,
    is_categories_mode,
    person_step,
)
from qualify_api.whatsapp.menus.phrases import is_address_field
from qualify_api.whatsapp.menus.schema import (
    MAX_LIST_ROWS,
    ORDER_ADD_MORE_ID,
    ORDER_CANCEL_ID,
    ORDER_CONFIRM_ID,
    Command,
    EntryConfig,
    HandoffNode,
    IceBreaker,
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
    excerpt,
    node_label,
    node_labels,
    page_size_value,
    referenced_node_ids,
)

EXIT_AFTER: Final = "Después"
EXIT_PRODUCT_PICKED: Final = "Al elegir un producto"

END_HERE: Final = "Termina aquí"
END_PERSON: Final = "Sigue una persona"
END_FLOW: Final = "Te llega el pedido al chat"

BROKEN_TARGET: Final = "Falta elegir a dónde lleva"
RETURN_TO: Final = "Vuelve a {step}"

NOTE_NO_PRODUCTS: Final = "Si no hay productos, el menú termina aquí."
NOTE_CATEGORIES_FIRST: Final = "Tu cliente elige primero la categoría."
NOTE_YES_NO: Final = "Las dos respuestas llevan al mismo paso."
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
#: The step it leads to, in the list and on the map.
START_STEP: Final = "Inicio"
KEYWORD_LABEL: Final = "palabra clave «{word}»"
ICE_BREAKER_LABEL: Final = "pregunta inicial «{text}»"
ICE_BREAKER_EMPTY: Final = "pregunta inicial sin texto"
COMMAND_LABEL: Final = "comando «/{name}»"
COMMAND_EMPTY: Final = "comando sin nombre"
FALLBACK_LABEL: Final = "si seguimos sin entender"
NOTE_FALLBACK: Final = "Llega aquí si, después de dos ayudas, seguimos sin entender."
FALLBACK_UNSET: Final = (
    "Después de dos ayudas, si seguimos sin entender, el chat pasa a una persona."
)
#: The «Entrada» field that picks the fallback step.
FALLBACK_FIELD: Final = "Después de dos ayudas, si seguimos sin entender"

#: The list's lines (m-25434825).
LEADS_TO: Final = "Lleva a: {names}"
COMES_FROM: Final = "Llegan desde: {names}"
MORE_NAMES: Final = "{names} y {n} más"
NAMES_SHOWN: Final = 2
KEYWORDS_LABEL: Final = "palabras clave {words}"
KEYWORDS_COUNT: Final = "{n} palabras clave"
LOOSE_STEP: Final = (
    "Ningún cliente nuevo llega a este paso. Para usarlo, abre el paso que quieres poner "
    "antes y elige este como el siguiente."
)
#: A loose step that other loose steps still point to.
UNUSED_ROW: Final = "No se usa"
UNUSED_STEP: Final = (
    "Ningún cliente nuevo llega a este paso: los pasos que llevan aquí tampoco se usan."
)
LOOSE_PUBLISHED: Final = (
    "Si lo quitas, los botones de mensajes viejos de este paso dejan de funcionar."
)
LOOSE_FORM: Final = "Tu formulario todavía no está conectado a tu menú."
FORM_SPARE: Final = (
    "Tienes otro formulario de pedido sin conectar. Con uno basta: puedes quitar este."
)
CONNECT_NEEDS_STEP: Final = "Para guardar, abre este paso y completa lo que falta."
CONNECT_NEEDS_OTHER: Final = (
    "Para conectarlo, primero corrige lo que falta en otra parte de tu menú."
)
START_MISSING: Final = "Falta elegir con qué paso empieza tu menú. Elígelo en Entrada."
FORM_MISSING: Final = (
    "Todavía no tienes tu formulario de pedido, así que el menú no se puede publicar con este paso."
)

NOTE_WELCOME: Final = "En su primer mensaje, cada cliente recibe antes tu bienvenida."
NOTE_ONLY_KNOWN: Final = (
    "Al primer mensaje, el menú solo contesta si reconoce lo que pide tu cliente."
)
#: The legend of the keyword, ice breaker and command entries.
GLOBAL_ENTRIES_LEGEND: Final = (
    "Funcionan en cualquier momento, mientras no esté atendiendo una persona."
)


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
    word: str = ""  # the keyword or ice breaker as typed, for the list to group or cut
    row: int = field(default=-1, compare=False)  # its place in the table it is written in, if any


@dataclass(frozen=True)
class RouteStep:
    node_id: str
    exits: tuple[RouteExit, ...]
    ending: str  # "" when the conversation goes on
    notes: tuple[str, ...]
    # ids of the steps with an exit here; the summary also lists a form that jumps to it
    from_steps: tuple[str, ...]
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


def _engine_view(form: MenuForm, nodes: dict[str, NodeForm]) -> MenuDefinition:
    """The unvalidated slice of the draft that `engine.cancels_order`, `person_step` and
    `global_route` read. Each shortcut leads to its own row's mark, to tell which wins."""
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
    keywords: dict[str, str] = {}
    for i, kw in enumerate(form.keywords):
        keywords.setdefault(normalize_keyword(kw.word), f"keyword:{i}")
    entry = EntryConfig.model_construct(
        commands=[
            Command.model_construct(name=c.name.strip(), node=f"command:{i}")
            for i, c in enumerate(form.commands)
        ],
        ice_breakers=[
            IceBreaker.model_construct(text=ib.text, node=f"ice_breaker:{i}")
            for i, ib in enumerate(form.ice_breakers)
        ],
        keywords=keywords,
        fallback_node=None if form.fallback_node == NONE_VALUE else form.fallback_node,
    )
    return MenuDefinition.model_construct(nodes=built, start_node=form.start_node, entry=entry)


def _entries(form: MenuForm, known: dict[str, NodeForm], view: MenuDefinition) -> list[RouteEntry]:
    def entry(
        kind: str,
        label: str,
        value: str,
        notes: tuple[str, ...] = (),
        word: str = "",
        row: int = -1,
    ) -> RouteEntry:
        found = value in known
        return RouteEntry(kind, label, value if found else None, not found, notes, word, row)

    def wins(typed: str, mark: str) -> bool:
        return global_route(view, Inbound.text(typed)) == mark

    if not form.on_first_message:
        start_notes: tuple[str, ...] = (NOTE_ONLY_KNOWN,)
    else:
        start_notes = (NOTE_WELCOME,) if form.welcome.strip() else ()
    out = [entry(ENTRY_START, START_LABEL, form.start_node, start_notes)]
    # An empty or repeated word, or one an earlier rule takes, never routes.
    for i, kw in enumerate(form.keywords):
        if wins(kw.word, f"keyword:{i}"):
            word = kw.word.strip()
            label = KEYWORD_LABEL.format(word=word)
            out.append(entry(ENTRY_KEYWORD, label, kw.node, word=word, row=i))
    for i, ib in enumerate(form.ice_breakers):
        text = ib.text.strip()
        if not text:  # the row exists and points to a step
            out.append(entry(ENTRY_ICE_BREAKER, ICE_BREAKER_EMPTY, ib.node, row=i))
        elif wins(text, f"ice_breaker:{i}"):
            label = ICE_BREAKER_LABEL.format(text=text)
            out.append(entry(ENTRY_ICE_BREAKER, label, ib.node, word=text, row=i))
    for i, c in enumerate(form.commands):
        name = c.name.strip()
        if not name:  # as an empty ice breaker
            out.append(entry(ENTRY_COMMAND, COMMAND_EMPTY, c.node, row=i))
        elif global_route(view, Inbound("command", name)) == f"command:{i}":  # not a repeat
            label = COMMAND_LABEL.format(name=name)
            out.append(entry(ENTRY_COMMAND, label, c.node, row=i))
    if form.fallback_node in ("", NONE_VALUE):
        out.append(RouteEntry(ENTRY_FALLBACK, FALLBACK_UNSET, None))
    else:
        out.append(entry(ENTRY_FALLBACK, FALLBACK_LABEL, form.fallback_node, (NOTE_FALLBACK,)))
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
        size = page_size_value(node.page_size)
        products = ProductsNode.model_construct(
            page_size=size if isinstance(size, int) else MAX_LIST_ROWS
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
    view = _engine_view(form, nodes)
    entries = _entries(form, nodes, view)
    raw = {node_id: _raw_exits(node) for node_id, node in nodes.items()}
    refs = {node_id: [target for *_, target in exits] for node_id, exits in raw.items()}

    roots = [e.target for e in entries if e.target is not None]
    person = person_step(view)
    if person is not None:
        roots.append(person)
    reachable = set(reachable_from(roots, refs))
    # m-25396782: a form reached with an open order shows the menu's first summary first. An
    # order needs a products step; without one the jump never happens.
    summary = next((i for i, n in nodes.items() if n.kind == KIND_ORDER_SUMMARY), None)
    forms = tuple(sorted(i for i in reachable if nodes[i].kind == KIND_FLOW))
    ordering = any(nodes[i].kind == KIND_PRODUCTS for i in reachable)
    jumps_from = forms if summary is not None and ordering else ()
    if jumps_from:
        reachable.update(reachable_from([summary], refs))
    # The jump is not an arrow: walking from the summary only orients its own loops.
    returns = _returns([*roots, *([summary] if jumps_from else []), *sorted(nodes)], refs)
    # «Agregar más» skips the jump and «Cancelar» empties the order: a form only they lead to
    # is sent as is, so it is no source of the summary.
    # shortcut: «Agregar más» → buttons → form loses that source too; follow the order per
    # path if owners miss it.
    leading: set[str] = set()
    if jumps_from:
        confirm_only = [t for key, _, _, t in raw[summary] if key == ORDER_CONFIRM_ID]
        leading = set(reachable_from(roots, {**refs, summary: confirm_only}))
    steps: dict[str, RouteStep] = {}
    for node_id, node in nodes.items():
        exits: list[RouteExit] = []
        for key, label, section, target in raw[node_id]:
            found = target in nodes
            cancels = (node.kind == KIND_ORDER_SUMMARY and key == ORDER_CANCEL_ID) or (
                node.kind in (KIND_BUTTONS, KIND_LIST) and cancels_order(view, key, target)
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
        notes = _notes(node_id, node, catalog, payments_offered, summary is not None)
        if node_id == person:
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
        jumped = leading.intersection(jumps_from) if node_id == summary else ()
        sources = tuple(s for s in sorted(nodes) if node_id in refs[s] or s in jumped)
        steps[node_id] = replace(step, from_steps=sources)
    return MenuRoute(steps=steps, entries=tuple(entries))


@dataclass(frozen=True)
class StepLines:
    """What one step's row and editor say, ready to show: names, never ids."""

    leads_to: str = ""  # the row: up to `NAMES_SHOWN` names
    returns: str = ""  # without the «↩», which is decoration
    broken: str = ""
    ending: str = ""
    comes_from: str = ""
    all_leads_to: str = ""  # the open step: every name, nothing cut
    all_returns: str = ""
    all_comes_from: str = ""
    notes: list[str] = field(default_factory=list)
    kind_line: str = ""  # the row: the kind and how it ends
    unused_note: str = ""  # the open step, when `is_unused`
    is_loose: bool = False  # no new customer gets here
    is_unused: bool = False  # loose, and only loose steps point to it
    is_loose_form: bool = False  # the form step to connect, while no form is in the menu
    is_spare_form: bool = False  # one more loose form besides that one, safe to remove
    can_remove: bool = False  # loose, and removing it leaves no dangling target


def _names(template: str, names: Sequence[str], shown: int | None = NAMES_SHOWN) -> str:
    """`template` with `names` joined, the ones past `shown` counted; "" without names."""
    if not names:
        return ""
    text = ", ".join(names[:shown])
    if shown is not None and len(names) > shown:
        text = MORE_NAMES.format(names=text, n=len(names) - shown)
    return template.format(names=text)


def _sources(entries: Sequence[RouteEntry], *, full: bool) -> list[str]:
    """The entries into one step as names: the keywords grouped, a long ice breaker cut."""
    words = [f"«{e.word}»" for e in entries if e.kind == ENTRY_KEYWORD]
    out: list[str] = []
    grouped = False
    for e in entries:
        if e.kind == ENTRY_KEYWORD and len(words) > 1:
            if not grouped:
                grouped = True
                if full or len(words) <= NAMES_SHOWN:
                    out.append(KEYWORDS_LABEL.format(words=", ".join(words)))
                else:
                    out.append(KEYWORDS_COUNT.format(n=len(words)))
        elif e.kind == ENTRY_ICE_BREAKER and e.word and not full:
            out.append(ICE_BREAKER_LABEL.format(text=excerpt(e.word)))
        else:
            out.append(e.label)
    return out


def unused_notice(count: int, *, published: bool) -> str:
    """Said once above the list; "" without unused steps."""
    if not count:
        return ""
    if count == 1:
        text = "Hay 1 paso que ya no se usa: ningún cliente nuevo llega a él. Puedes dejarlo así."
        old = " Si lo quitas, los botones de sus mensajes viejos dejan de funcionar."
    else:
        text = (
            f"Hay {count} pasos que ya no se usan: ningún cliente nuevo llega a ellos. "
            "Puedes dejarlos así."
        )
        old = " Si los quitas, los botones de sus mensajes viejos dejan de funcionar."
    return text + old if published else text


def _has_form_door(form: MenuForm, route: MenuRoute, kinds: dict[str, str]) -> bool:
    """Whether a form is already in the menu as `find_doors` counts it: from every entry as
    typed, one another entry overrides included."""
    roots = [
        form.start_node,
        form.fallback_node,
        *(k.node for k in form.keywords),
        *(i.node for i in form.ice_breakers),
        *(c.node for c in form.commands),
    ]
    refs = {i: [e.target for e in s.exits if e.target] for i, s in route.steps.items()}
    reached = set(reachable_from(roots, refs))
    return any(
        kinds[i] == KIND_FLOW and (i in reached or not s.is_loose) for i, s in route.steps.items()
    )


def _kind_line(node: NodeForm, ending: str) -> str:
    """«Texto · Termina aquí»: nothing said twice."""
    kind = "" if node_label(node) == node.kind_label else node.kind_label
    end = "" if node.kind == KIND_HANDOFF else ending
    return " · ".join(part for part in (kind, end) if part)


def step_lines(form: MenuForm, route: MenuRoute) -> list[StepLines]:
    """The lines of each step of `form`, in its order (empty for a step without an id)."""
    names: dict[str, str] = {}
    kinds: dict[str, str] = {}
    for node, label in zip(form.nodes, node_labels(form.nodes), strict=True):
        names.setdefault(node.node_id.strip(), label)
        kinds.setdefault(node.node_id.strip(), node.kind)
    connectable = not _has_form_door(form, route, kinds)
    form_taken = False
    entry_targets = referenced_node_ids(replace(form, nodes=[]))  # once: runs per keystroke
    # Without a start step nothing is reached, so no step can be called unused or removed.
    start_missing = route.entries[0].broken
    out: list[StepLines] = []
    for node in form.nodes:
        step = route.steps.get(node.node_id.strip())
        if step is None:
            out.append(StepLines(kind_line=node.kind_label))
            continue
        ahead = [
            names[t]
            for t in dict.fromkeys(
                e.target for e in step.exits if e.target is not None and not e.is_return
            )
        ]
        back = [
            names[t]
            for t in dict.fromkeys(
                e.target for e in step.exits if e.target is not None and e.is_return
            )
        ]
        before = [names[i] for i in step.from_steps]
        all_from = [*_sources(step.from_entries, full=True), *before]
        entry_notes = (n for e in step.from_entries for n in e.notes)
        exit_notes = (
            f"{e.label}: {e.note}" if e.label.strip() else e.note for e in step.exits if e.note
        )
        is_loose = step.is_loose and not start_missing
        loose_form = connectable and is_loose and node.kind == KIND_FLOW
        first_form = loose_form and not form_taken
        form_taken = form_taken or loose_form
        led_to = any(i != step.node_id for i in step.from_steps)
        unused = is_loose and not first_form and led_to
        can_remove = is_loose and not led_to and step.node_id not in entry_targets
        comes_from = _names(COMES_FROM, [*_sources(step.from_entries, full=False), *before])
        out.append(
            StepLines(
                leads_to=_names(LEADS_TO, ahead),
                returns=_names(RETURN_TO.format(step="{names}"), back),
                broken=BROKEN_TARGET if any(e.broken for e in step.exits) else "",
                ending=step.ending,
                comes_from=UNUSED_ROW if unused else comes_from,
                all_leads_to=_names(LEADS_TO, ahead, None),
                all_returns=_names(RETURN_TO.format(step="{names}"), back, None),
                all_comes_from=_names(COMES_FROM, all_from, None),
                notes=list(dict.fromkeys([*step.notes, *exit_notes, *entry_notes])),
                kind_line=_kind_line(node, step.ending),
                unused_note=UNUSED_STEP if unused else "",
                is_loose=is_loose,
                is_unused=unused,
                is_loose_form=first_form,
                is_spare_form=loose_form and not first_form and can_remove,
                can_remove=can_remove,
            )
        )
    return out
