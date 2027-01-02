"""«Usar mi formulario de pedido» (m-25362551): the words and the pure decisions of the
assistant that makes an existing menu open the WhatsApp order form. What changes in the menu
is `menus.order_form_upgrade`'s; here it becomes something the owner can read: names of
steps and buttons, never ids. No state, no database.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Final

from qualify_api.whatsapp.menus.order_form_upgrade import (
    Door,
    DoorChange,
    DoorSearch,
    UpgradeChanges,
    UpgradeMode,
    find_doors,
    upgrade,
)
from qualify_api.whatsapp.menus.schema import (
    BUTTON_TITLE_MAX_LEN,
    LIST_ROW_TITLE_MAX_LEN,
    ButtonsNode,
    FlowNode,
    ListNode,
    MenuDefinition,
    normalize_keyword,
)
from qualify_api.whatsapp.menus.starter import PAYMENT_ANSWER_NODE_ID

from .whatsapp_menu_vm import definition_to_form, node_choices

STEP_NO_DOORS: Final = "no_doors"
STEP_DOORS: Final = "doors"
STEP_MODE: Final = "mode"
STEP_REVIEW: Final = "review"
MODE_BOTH: Final[UpgradeMode] = "both"
MODE_REPLACE: Final[UpgradeMode] = "replace"

OFFER_TITLE: Final = "Recibe los pedidos con todos los datos"
OFFER_TEXT: Final = (
    "Tu cliente llena tu formulario de pedido sin salir de WhatsApp. Revisas los cambios "
    "antes de guardar, y tus clientes no ven nada nuevo hasta que publiques."
)
OFFER_TEXT_ALONE: Final = (
    "Tu cliente llena tu formulario de pedido sin salir de WhatsApp. Revisas todo antes de "
    "cambiar tu menú, y tus clientes no ven nada nuevo hasta que publiques."
)
OFFER_BUTTON: Final = "Usar mi formulario de pedido"
OFFER_UNSAVED: Final = (
    "Tienes cambios sin guardar. Guárdalos primero para poder usar tu formulario de pedido; tus "
    "clientes no los ven hasta que publiques."
)
OFFER_SAVE: Final = "Guardar mis cambios"

TITLES: Final[dict[str, str]] = {
    STEP_NO_DOORS: "Tu menú todavía no tiene un botón para pedir",
    STEP_DOORS: "¿Dónde piden tus clientes?",
    STEP_MODE: "¿Cómo quieres que pidan?",
    STEP_REVIEW: "Así va a cambiar tu menú",
}
HELP: Final[dict[str, str]] = {
    STEP_NO_DOORS: (
        "El formulario se abre desde un botón o una opción de tu menú, y este no tiene "
        "ninguno. Agrega una respuesta, por ejemplo «Hacer un pedido», guarda y toca "
        "otra vez «Usar mi formulario de pedido»."
    ),
    STEP_DOORS: "Marca lo que debe abrir tu formulario de pedido. Puedes marcar más de uno.",
    STEP_MODE: "Elige qué verá tu cliente cuando quiera hacer un pedido.",
    STEP_REVIEW: "Lo demás queda igual. Tus clientes no ven nada de esto hasta que publiques.",
}
NO_DOORS_ALONE: Final = HELP[STEP_NO_DOORS].replace(", guarda y toca", " y toca")
#: Without an order list, any answer of the menu is shown, even if none is for ordering.
HELP_DOORS_NO_LIST: Final = (
    f"{HELP[STEP_DOORS]} Si ninguno es para pedir, cancela y agrega una respuesta "
    "«Hacer un pedido»."
)
ADD_ANSWER: Final = "Agregar una respuesta"
DOORS_PICK_ONE: Final = "Marca al menos una opción para seguir."
DOORS_FOLLOW: Final = (
    "Las opciones marcadas en gris cambian junto con las que elegiste. No tienes que tocarlas."
)
RECOMMENDED: Final = "Recomendado"
MODE_BOTH_TITLE: Final = "Formulario y lista"
MODE_BOTH_TEXT: Final = "Tu cliente elige: llena el formulario o escoge de tu lista, como hoy."
MODE_REPLACE_TITLE: Final = "Solo el formulario"
MODE_REPLACE_TEXT: Final = "Se abre el formulario de una vez, sin pasar por la lista."
WHY_BOTH: Final = (
    "Te recomendamos dejar los dos: tu formulario no muestra precios y recibe un producto "
    "por pedido. En la lista tu cliente ve los precios y pide varios."
)
WHY_REPLACE: Final = (
    "Te recomendamos solo el formulario: ya muestra tus productos con sus precios. Recibe un "
    "producto por pedido; si tus clientes suelen pedir varios, deja también la lista."
)
BEFORE: Final = "Hoy"
AFTER: Final = "Después"
AFTER_FORM: Final = "Se abre tu formulario de pedido"
AFTER_CHOICE: Final = "Tu cliente elige entre el formulario y la lista"
AFTER_ADD_MORE: Final = "{step}, para que pueda sumar más productos"
PAYMENT_BEFORE: Final = "Dice qué formas de pago aceptas"
PAYMENT_AFTER: Final = (
    "Tu cliente también elige una de las formas de pago que cargaste y recibe los datos para pagar"
)
LABEL_PROPOSAL: Final = "Hacer un pedido"
NEXT_BUTTON: Final = "Siguiente"
BACK_BUTTON: Final = "Atrás"
DO_IT: Final = "Hacer estos cambios"  # once the editor saves by itself

SAVED: Final = (
    "Guardamos la versión {n} con tu formulario de pedido. Todavía no la ven tus clientes: "
    "pruébala y toca «Publicar en mi WhatsApp» cuando quieras. La versión anterior sigue "
    "guardada."
)
SAVED_WITHOUT_EDIT: Final = (
    "Guardamos la versión {n} con tu formulario de pedido, sin publicar. Tus últimos cambios no "
    "entraron en esa versión: siguen aquí sin guardar. Guárdalos y toca otra vez «Usar mi "
    "formulario de pedido» para tener las dos cosas."
)
KEPT_ASIDE_ALONE: Final = (
    "Guardamos la versión {n} con tu formulario de pedido, sin publicar. Tus últimos cambios no "
    "entraron en esa versión: siguen aquí. Toca otra vez «Usar mi formulario de pedido» para "
    "tener las dos cosas."
)
CHANGED_ELSEWHERE: Final = (
    "Este menú cambió en otra pestaña o en otro equipo, así que no guardamos el cambio al "
    "formulario. Ya abrimos la versión más nueva: revísala y empieza otra vez."
)
CHANGED_HERE: Final = (
    "Tu menú cambió mientras elegías, así que no guardamos el cambio al formulario. Guarda "
    "tus cambios y empieza otra vez."
)
CHANGED_HERE_ALONE: Final = CHANGED_HERE.replace("Guarda tus cambios y empieza", "Empieza")
FAILED: Final = "No pudimos guardar el menú nuevo. Vuelve a intentarlo en un momento."
GONE: Final = "Este menú ya no existe y no guardamos nada. Vuelve a cargar la página."
NO_SESSION: Final = "Tu sesión se cerró y no guardamos nada. Vuelve a iniciar sesión."

#: Words of a label that names the list and nothing else a customer could get there.
_LIST_WORDS: Final = frozenset({"menu", "carta", "catalogo", "lista", "productos"})


@dataclass(frozen=True)
class DoorVM:
    index: int
    title: str
    detail: str
    #: Goes along with the marked ones (`order_form_upgrade`), so it is not a choice.
    follows: bool = False


@dataclass(frozen=True)
class ChangeVM:
    title: str
    before: str
    after: str


@dataclass(frozen=True)
class LabelVM:
    """Another name for the changed button: `door` says which, `text` asks the owner."""

    door: Door
    text: str


@dataclass(frozen=True)
class Plan:
    definition: MenuDefinition
    changes: UpgradeChanges
    label: LabelVM | None


def steps_for(found: DoorSearch) -> list[str]:
    """The decisions this menu needs, in order."""
    if not found.doors:
        return [STEP_NO_DOORS]
    return [
        *([] if found.recognised else [STEP_DOORS]),
        *([STEP_MODE] if found.order_lists else []),
        STEP_REVIEW,
    ]


def recommended_mode(found: DoorSearch, *, live_form: bool) -> UpgradeMode:
    return MODE_BOTH if found.order_lists and not live_form else MODE_REPLACE


def _names(definition: MenuDefinition) -> dict[str, str]:
    return {c.node_id: c.label for c in node_choices(definition_to_form(definition).nodes)}


def _title(door: Door, names: Mapping[str, str]) -> str:
    step = names.get(door.step or "", "")
    return {
        "answer": f"«{door.label}», en «{step}»",
        "add_more": f"«{door.label}», en «{step}»",
        "next": f"Lo que sigue después de «{step}»",
        "start": "Lo primero que ve tu cliente",
        "keyword": f"Cuando tu cliente escribe «{door.label}»",
        "command": f"Cuando tu cliente escribe «/{door.label}»",
        "ice_breaker": f"La pregunta inicial «{door.label}»",
    }[door.kind]


def chosen_doors(found: DoorSearch, picked: Collection[int]) -> list[Door]:
    return list(found.recognised) or [d for i, d in enumerate(found.doors) if i in picked]


def door_rows(definition: MenuDefinition, picked: Collection[int]) -> list[DoorVM]:
    found = find_doors(definition)
    chosen = chosen_doors(found, picked)
    moved: set[Door] = set()
    if chosen:
        moved = {c.door for c in upgrade(definition, MODE_REPLACE, chosen)[1].doors}
    names = _names(definition)
    return [
        DoorVM(
            index=i,
            title=_title(door, names),
            detail=f"{BEFORE}: «{names.get(door.target, '')}»",
            follows=door in moved and door not in chosen,
        )
        for i, door in enumerate(found.doors)
    ]


def _step_labels(definition: MenuDefinition, step: str) -> list[str]:
    node = definition.nodes.get(step)
    if isinstance(node, ButtonsNode):
        return [o.label for o in node.options]
    if isinstance(node, ListNode):
        return [r.title for s in node.sections for r in s.rows]
    return []


def _label_proposal(definition: MenuDefinition, changes: UpgradeChanges) -> LabelVM | None:
    """Only for ONE button that names the list: the same new name on two says nothing."""
    listed = [
        c.door
        for c in changes.doors
        if c.door.kind == "answer"
        and _LIST_WORDS & set(normalize_keyword(c.door.label).split())
        and "formulario" not in normalize_keyword(c.door.label)
    ]
    if len(listed) != 1:
        return None
    (door,) = listed
    taken = {normalize_keyword(label) for label in _step_labels(definition, door.step or "")}
    if normalize_keyword(LABEL_PROPOSAL) in taken:
        return None
    return LabelVM(door, f"Opcional: cambiar el nombre de «{door.label}» por «{LABEL_PROPOSAL}»")


def _rename(definition: MenuDefinition, door: Door) -> MenuDefinition:
    data = definition.model_dump(mode="json")
    node = data["nodes"][door.step]
    for option in node.get("options", []):
        if option["id"] == door.key:
            option["label"] = LABEL_PROPOSAL
    for row in (r for s in node.get("sections", []) for r in s["rows"]):
        if row["id"] == door.key:
            row["title"] = LABEL_PROPOSAL
    return MenuDefinition.model_validate(data)


def make_plan(
    definition: MenuDefinition,
    mode: UpgradeMode,
    picked: Collection[int],
    *,
    rename: bool = False,
) -> Plan:
    doors = chosen_doors(find_doors(definition), picked)
    result, changes = upgrade(definition, mode, doors)
    label = _label_proposal(definition, changes) if mode == MODE_BOTH else None
    if rename and label is not None:
        result = _rename(result, label.door)
    return Plan(result, changes, label)


def change_rows(definition: MenuDefinition, plan: Plan) -> list[ChangeVM]:
    names = _names(definition)

    def after(change: DoorChange) -> str:
        if isinstance(plan.definition.nodes[change.after], FlowNode):
            return AFTER_FORM
        if change.after not in names:
            return AFTER_CHOICE
        step = f"«{names[change.after]}»"
        return AFTER_ADD_MORE.format(step=step) if change.door.kind == "add_more" else step

    rows = [
        ChangeVM(_title(c.door, names), f"«{names.get(c.before, '')}»", after(c))
        for c in plan.changes.doors
    ]
    if plan.changes.payment_data == "turned_on":
        name = names.get(PAYMENT_ANSWER_NODE_ID, "Formas de pago")
        rows.append(ChangeVM(f"La respuesta «{name}»", PAYMENT_BEFORE, PAYMENT_AFTER))
    return rows


assert len(LABEL_PROPOSAL) <= min(BUTTON_TITLE_MAX_LEN, LIST_ROW_TITLE_MAX_LEN)
