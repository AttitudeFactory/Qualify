"""The owner's order-form editor (m-25379649, WA-22b F-6): its words and its pure rules.

The editor holds the backend's own draft shape (`qualify_api.whatsapp.order_form.OrderForm`);
the functions here change a copy of it and turn it into what the screen draws. Limits and
rules come from the backend's constants, never copied. No I/O.
"""

from __future__ import annotations

import copy
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from qualify_api.whatsapp.flow_builder import (
    MAX_OPTION_TITLE_CHARS,
    MAX_OPTIONS,
    MAX_SCREEN_TITLE_CHARS,
    MAX_SCREENS,
)
from qualify_api.whatsapp.flow_errors import DISCONNECTED_MESSAGE, PREFIX, FlowProblem
from qualify_api.whatsapp.order_form import (
    ALWAYS_REQUIRED_KINDS,
    LABEL_LIMITS,
    SINGLE_KINDS,
    TEST_CODE_TTL,
)

Draft = dict[str, Any]

# --- views ------------------------------------------------------------------------------

FLOW_NAME: Final = "formulario"
VIEW_STEPS: Final = "steps"
VIEW_STEP: Final = "step"
VIEW_PICK: Final = "pick"
VIEW_FIELD: Final = "field"
VIEW_TEST: Final = "test"
VIEW_PUBLISH: Final = "publish"
#: Where «Atrás» goes from each view.
PARENT: Final = {
    VIEW_STEP: VIEW_STEPS,
    VIEW_PICK: VIEW_STEP,
    VIEW_FIELD: VIEW_STEP,
    VIEW_TEST: VIEW_STEPS,
    VIEW_PUBLISH: VIEW_TEST,
}
#: `?flujo=formulario&paso=N`: how deep each view is, for the browser's «atrás».
DEPTH: Final = {
    VIEW_STEPS: 1,
    VIEW_STEP: 2,
    VIEW_TEST: 2,
    VIEW_PICK: 3,
    VIEW_FIELD: 3,
    VIEW_PUBLISH: 3,
}

# --- the palette ------------------------------------------------------------------------


@dataclass(frozen=True)
class PaletteItem:
    kind: str
    name: str
    help: str
    #: What a new one says; "" when only the owner knows.
    label: str
    icon: str
    #: Example for the kinds only the owner can word.
    placeholder: str = ""


PALETTE: Final = (
    PaletteItem(
        "product", "Producto", "Tu cliente escribe qué quiere pedir.", "Producto", "shopping-bag"
    ),
    PaletteItem(
        "quantity", "Cantidad", "Tu cliente escribe cuántos quiere.", "Cantidad", "list-ordered"
    ),
    PaletteItem(
        "delivery",
        "Retiro o envío",
        "Tu cliente elige: «Paso a recogerlo» o «Envío a domicilio».",
        "¿Cómo lo recibes?",
        "truck",
    ),
    PaletteItem(
        "address", "Dirección", "Tu cliente escribe a dónde se lo llevas.", "Dirección", "map-pin"
    ),
    PaletteItem(
        "datetime",
        "Fecha y hora",
        "Tu cliente elige el día en un calendario. Si necesitas la hora, agrega también un "
        "«Texto libre».",
        "¿Para qué día?",
        "calendar",
    ),
    PaletteItem("name", "Nombre", "Para saber de quién es el pedido.", "Nombre", "user-round"),
    PaletteItem("phone", "Teléfono", "Por si necesitas llamarlo.", "Teléfono", "phone"),
    PaletteItem(
        "text",
        "Texto libre",
        "Tu cliente responde con sus palabras.",
        "",
        "text",
        "Ej.: ¿Algo que debamos saber?",
    ),
    PaletteItem(
        "choice",
        "Una opción de una lista",
        "Tú escribes las opciones y tu cliente elige una. Por ejemplo, la salsa.",
        "",
        "list",
        "Ej.: ¿Qué salsa?",
    ),
    PaletteItem(
        "checkbox",
        "Casilla para marcar",
        "Tu cliente la marca si quiere. Por ejemplo, «Quiero cubiertos».",
        "",
        "square-check",
        "Ej.: Quiero cubiertos",
    ),
)
_BY_KIND: Final = {item.kind: item for item in PALETTE}

# --- words ------------------------------------------------------------------------------

OPEN_EDITOR: Final = "Armar mi formulario"
EDIT_EDITOR: Final = "Cambiar mi formulario"
TITLE: Final = "Tu formulario de pedido"
STEPS_HELP: Final = (
    "Esto es lo que llena tu cliente para pedirte. Toca un paso para cambiarlo. Nadie ve tus "
    "cambios hasta que publiques."
)
ADD_STEP: Final = "Agregar un paso"
STEPS_FULL: Final = f"Tu formulario ya tiene {MAX_SCREENS} pasos, el máximo."
NO_STEPS: Final = "Tu formulario todavía no tiene pasos. Agrega el primero."
STEP_TITLE_LABEL: Final = "Título del paso"
STEP_TITLE_HINT: Final = "Tu cliente lo lee arriba. Por ejemplo: «Tu pedido»."
STEP_EMPTY: Final = "Este paso todavía no pide nada. Agrega un dato."
ADD_FIELD: Final = "Agregar un dato"
REMOVE_STEP: Final = "Quitar este paso"
REMOVE_STEP_CONFIRM: Final = "Se quitan también los datos que pide este paso."
PICK_TITLE: Final = "¿Qué quieres preguntar?"
ALREADY_THERE: Final = "Ya está en tu formulario."
LABEL_LABEL: Final = "Lo que lee tu cliente"
OPTIONS_LABEL: Final = "Opciones para elegir"
ADD_OPTION: Final = "Agregar otra opción"
OPTIONS_FULL: Final = f"Ya tienes {MAX_OPTIONS} opciones, el máximo."
REQUIRED: Final = "Obligatorio"
REQUIRED_ON: Final = "Tu cliente no puede enviar el pedido sin llenarlo."
REQUIRED_OFF: Final = "Tu cliente puede dejarlo vacío."
CHECKBOX_ON: Final = "Tu cliente no puede enviar el pedido sin marcarla."
CHECKBOX_OFF: Final = "Tu cliente puede dejarla sin marcar."
REQUIRED_LOCKED: Final = "Siempre es obligatorio: sin este dato no hay pedido."
REMOVE_FIELD: Final = "Quitar este dato"
TOO_LONG: Final = "Es muy largo: quítale algunas letras."
UNNAMED: Final = "Sin nombre"
UNTITLED: Final = "Sin título"
SAVE_DRAFT: Final = "Guardar borrador"
SAVED: Final = "Guardamos tu borrador. Tus clientes no ven ningún cambio hasta que publiques."
DONE: Final = "Listo"
NEXT_TEST: Final = "Siguiente: probarlo"
NEXT_PUBLISH: Final = "Siguiente: publicarlo"
SEVERAL_PROBLEMS: Final = "Arregla esto para seguir:"

LOAD_FAILED: Final = "No pudimos abrir tu formulario. Toca «Reintentar» en un momento."
SAVE_FAILED: Final = (
    "No pudimos guardar tu formulario. Lo que escribiste sigue aquí: vuelve a intentarlo en un "
    "momento."
)
SAVED_NOT_LAST: Final = (
    "Guardamos tu formulario, pero falta lo último que cambiaste. Guárdalo otra vez."
)
#: A save, a try or a publish that nobody saw end (the app restarted meanwhile).
INTERRUPTED: Final = (
    "Se cortó lo último que pediste, pero lo que escribiste sigue aquí. Revisa tu formulario y, "
    "si falta algo, inténtalo otra vez."
)
#: Why a button did nothing.
WAIT: Final = "Espera un momento: todavía estamos terminando lo anterior."
CHOOSE_FIRST: Final = "Primero elige con cuál formulario te quedas."
OTHER_NUMBER: Final = (
    "Ahora estás viendo otro número. Cierra este formulario y vuelve al número en el que lo "
    "estabas cambiando: tus cambios te esperan ahí."
)
SAVE_FIRST: Final = (
    "Cambiaste tu formulario y todavía no lo guardaste. Toca «Atrás» hasta ver los pasos y luego "
    "«Siguiente: probarlo»."
)
NO_SESSION: Final = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."

UNSAVED_NOTE: Final = "Tienes cambios sin guardar en tu formulario."
LEAVE_TITLE: Final = "¿Salir sin guardar?"
LEAVE_BODY: Final = "Tienes cambios en tu formulario que todavía no guardaste."
LEAVE_STAY: Final = "Seguir editando"
LEAVE_DISCARD: Final = "Salir sin guardar"
LEAVE_SAVE: Final = "Guardar y salir"

#: The questions we proposed, over a form the owner already has (one draft, no history).
REPLACE_TITLE: Final = "¿Reemplazar tu formulario?"
REPLACE_BODY: Final = "Para probarlo hay que guardarlo, y reemplaza el formulario que ya tienes."
REPLACE_SAVE: Final = "Guardar y probar"
REPLACE_CANCEL: Final = "Cancelar"
LEAVE_REPLACES: Final = (
    "Todavía no guardaste estas preguntas. Si las guardas, reemplazan el formulario que ya tienes."
)

#: Opening the form of a number with another one's still being changed.
SWITCH_TITLE: Final = "¿Abrir este formulario?"
SWITCH_LOSES: Final = (
    "Tienes cambios sin guardar en el formulario de tu otro número. Si abres este, se pierden. "
    "Para guardarlos, cancela y vuelve a ese número."
)
SWITCH_READY: Final = "Ya terminamos con el formulario de tu otro número. Puedes abrir este."
SWITCH_CANCEL: Final = "Cancelar"
SWITCH_OPEN: Final = "Abrir este formulario"

CONFLICT: Final = (
    "Este formulario se guardó desde otra pestaña u otro teléfono mientras lo cambiabas. Lo que "
    "escribiste sigue aquí. Elige con cuál te quedas."
)
CONFLICT_THEIRS: Final = "Lo que se guardó:"
KEEP_MINE: Final = "Quedarme con lo mío"
USE_THEIRS: Final = "Usar lo que se guardó"
CHANGED_ELSEWHERE: Final = (
    "Este formulario cambió desde otra pestaña u otro teléfono. Te mostramos el más reciente: "
    "revísalo antes de probarlo o publicarlo."
)

TEST_TITLE: Final = "Prueba tu formulario"
TEST_LIVE_HELP_ID: Final = "wa-form-test-live-help"
TEST_HELP: Final = (
    "Te lo mandamos por WhatsApp para que lo veas en tu teléfono. Probarlo no lo publica ni crea "
    "un pedido."
)
TEST_BUTTON: Final = "Probar en mi teléfono"
TEST_AGAIN: Final = "Mandarlo otra vez"
TEST_LIVE_BUTTON: Final = "Probar con mis precios de hoy"
TEST_LIVE_HELP: Final = (
    "Con tus precios de hoy, se elige de una lista con los productos de tu Galería. Esa prueba no "
    "cambia lo que reciben tus clientes."
)
OPEN_WHATSAPP: Final = "Abrir WhatsApp"
TEST_OPEN: Final = (
    "Abre WhatsApp y envía el mensaje que ya está escrito. Te respondemos con tu formulario. "
    "Tienes 15 minutos."
)
TEST_SENDING: Final = "Recibimos tu mensaje. Te estamos mandando el formulario…"
TEST_SENT: Final = "Te mandamos el formulario a tu WhatsApp para que lo pruebes."
TEST_FAILED: Final = "No pudimos mandarte el formulario. Toca «Mandarlo otra vez»."
TEST_EXPIRED: Final = (
    "Pasaron los 15 minutos y no recibimos tu mensaje. Toca otra vez el botón de la prueba que "
    "quieres hacer."
)
TEST_OUTDATED: Final = (
    "Cambiaste el formulario después de probarlo. Pruébalo otra vez para ver los cambios."
)
TEST_PENDING: Final = (
    "WhatsApp no nos respondió. Espera un momento y toca el botón otra vez: no se manda dos veces."
)
TEST_ERROR: Final = "No pudimos preparar la prueba. Vuelve a intentarlo en un momento."
TEST_STALLED: Final = "Está tardando más de lo normal. Toca «Revisar otra vez» en un momento."
CHECK_AGAIN: Final = "Revisar otra vez"

PUBLISH_TITLE: Final = "Publica tu formulario"
PUBLISH_BUTTON: Final = "Publicar mi formulario"
PUBLISH_REVIEW: Final = "Esto es lo que tus clientes van a llenar:"
PUBLISHED_LIVE: Final = "Publicamos tu formulario. Tus clientes ya lo ven en el menú."
PUBLISHED_PAUSED: Final = (
    "Publicamos tu formulario. Tu menú está en pausa: tus clientes lo verán cuando actives "
    "«Responder en tu WhatsApp»."
)
PUBLISHED_NO_MENU: Final = (
    "Publicamos tu formulario. Tus clientes todavía no lo ven: publica tu menú con el paso "
    "«Formulario de pedido»."
)
PUBLISHED_ONLY: Final = "Publicamos tu formulario."
#: The menu on screen can start using it (m-25434825).
PUBLISHED_CONNECT: Final = (
    "Tu formulario está listo. Ahora conéctalo a tu menú con «Usar mi formulario de pedido»."
)
PUBLISHED_NOT_LAST: Final = (
    "Publicamos tu formulario, pero sin lo último que cambiaste. Para que tus clientes lo vean, "
    "publícalo otra vez."
)
UNTESTED: Final = (
    "Todavía no probaste el formulario que vas a publicar. Toca «Atrás» si quieres verlo primero "
    "en tu teléfono."
)
PREVIOUS_NOTICE: Final = (
    "Tu formulario anterior sigue funcionando una semana para quien ya lo tenga en su chat."
)
NOTHING_NEW: Final = "Este es el formulario que ya está publicado. No hay cambios por publicar."
PUBLISH_PENDING: Final = (
    "No pudimos confirmar si tu formulario quedó publicado. Toca «Publicar mi formulario» otra "
    "vez en un momento: no se publica dos veces."
)
PUBLISH_FAILED: Final = "No pudimos publicar tu formulario. Vuelve a intentarlo en un momento."

HELP_BUTTON: Final = "Escríbenos"
HELP_MESSAGE: Final = "No puedo preparar mi formulario de pedido de WhatsApp. Quiero revisarlo."
HELP_DISCONNECTED: Final = "Mi WhatsApp está desconectado. Quiero volver a conectarlo."

PUBLISHED_MESSAGE: Final = {
    "live": PUBLISHED_LIVE,
    "paused": PUBLISHED_PAUSED,
    "none": PUBLISHED_NO_MENU,
}

# --- polling («Probar en mi teléfono») --------------------------------------------------

POLL_MS: Final = 4000
#: How often the browser asks whether what runs was lost.
RECOVER_MS: Final = 15_000
#: States where something may still change by itself.
UNSETTLED: Final = frozenset({"waiting", "sending"})
#: The code's life plus 5 minutes for the send; then the owner asks («Revisar otra vez»).
MAX_POLLS: Final = int(TEST_CODE_TTL.total_seconds() + 300) * 1000 // POLL_MS

# --- what the screen draws --------------------------------------------------------------


@dataclass(frozen=True)
class OptionVM:
    text: str = ""
    count: str = ""
    issue: str = ""
    name: str = ""


@dataclass(frozen=True)
class FieldVM:
    kind: str = ""
    kind_name: str = ""
    name: str = ""  # the label, or «Sin nombre»
    label: str = ""
    count: str = ""
    placeholder: str = ""
    required: bool = False
    required_hint: str = ""
    locked: bool = False
    is_choice: bool = False
    options: list[OptionVM] = field(default_factory=list)
    issue: str = ""


@dataclass(frozen=True)
class StepVM:
    number: str = ""  # «Paso 1»
    title: str = ""
    name: str = ""  # the title, or «Sin título»
    count: str = ""
    asks: str = ""  # «Producto, Cantidad, Notas»
    fields: list[FieldVM] = field(default_factory=list)
    issue: str = ""  # of its title or of having no data
    has_issue: bool = False  # its own or of one of its fields


@dataclass(frozen=True)
class PickVM:
    kind: str
    name: str
    help: str
    icon: str
    taken: bool = False


def counter(text: str, limit: int) -> tuple[str, bool]:
    """«18 de 20 letras» and whether it is over, counted as the backend counts it."""
    used = len(unicodedata.normalize("NFC", text).strip())
    return f"{used} de {limit} letras", used > limit


def _plain(problem: FlowProblem) -> str:
    text = problem.message.removeprefix(PREFIX)
    return text[:1].upper() + text[1:]


def problem_lines(problems: Sequence[FlowProblem]) -> tuple[str, list[str]]:
    """(sentence, list): one problem keeps its exact sentence; several share a heading."""
    if not problems:
        return "", []
    if len(problems) == 1:
        return problems[0].message, []
    return SEVERAL_PROBLEMS, [_plain(p) for p in problems]


def help_message(problems: Sequence[FlowProblem]) -> str:
    """What the owner sends us, or "" when they can fix it all."""
    if any(p.message == DISCONNECTED_MESSAGE for p in problems):
        return HELP_DISCONNECTED
    return HELP_MESSAGE if any(p.needs_help for p in problems) else ""


def _issue(problems: Sequence[FlowProblem], step: int, item: int | None) -> str:
    return next((_plain(p) for p in problems if (p.screen, p.field) == (step, item)), "")


def _required_hint(kind: str, required: bool) -> str:
    if kind in ALWAYS_REQUIRED_KINDS:
        return REQUIRED_LOCKED
    if kind == "checkbox":
        return CHECKBOX_ON if required else CHECKBOX_OFF
    return REQUIRED_ON if required else REQUIRED_OFF


def _field_vm(raw: dict[str, Any], issue: str) -> FieldVM:
    kind = raw["kind"]
    label = raw["label"]
    count, too_long = counter(label, LABEL_LIMITS[kind])
    options = []
    for n, text in enumerate(raw.get("options") or [], start=1):
        used, over = counter(text, MAX_OPTION_TITLE_CHARS)
        options.append(OptionVM(text, used, TOO_LONG if over else "", f"Opción {n}"))
    return FieldVM(
        kind=kind,
        kind_name=_BY_KIND[kind].name,
        name=label.strip() or UNNAMED,
        label=label,
        count=count,
        placeholder=_BY_KIND[kind].placeholder,
        required=raw["required"],
        required_hint=_required_hint(kind, raw["required"]),
        locked=kind in ALWAYS_REQUIRED_KINDS,
        is_choice=kind == "choice",
        options=options,
        issue=issue or (TOO_LONG if too_long else ""),
    )


def build_steps(draft: Draft, problems: Sequence[FlowProblem] = ()) -> list[StepVM]:
    steps = []
    for s, screen in enumerate(draft["screens"]):
        fields = [_field_vm(f, _issue(problems, s, i)) for i, f in enumerate(screen["fields"])]
        count, too_long = counter(screen["title"], MAX_SCREEN_TITLE_CHARS)
        issue = _issue(problems, s, None) or (TOO_LONG if too_long else "")
        steps.append(
            StepVM(
                number=f"Paso {s + 1}",
                title=screen["title"],
                name=screen["title"].strip() or UNTITLED,
                count=count,
                asks=", ".join(f.name for f in fields) or STEP_EMPTY,
                fields=fields,
                issue=issue,
                has_issue=bool(issue) or any(f.issue for f in fields),
            )
        )
    return steps


def summary(draft: Draft) -> list[str]:
    """«1. Tu pedido: Producto, Cantidad» per step."""
    return [f"{i}. {s.name}: {s.asks}" for i, s in enumerate(build_steps(draft), start=1)]


def palette_for(draft: Draft) -> list[PickVM]:
    """What can still be added first, what is already there last."""
    used = {f["kind"] for s in draft["screens"] for f in s["fields"]}
    picks = [
        PickVM(p.kind, p.name, p.help, p.icon, taken=p.kind in SINGLE_KINDS & used) for p in PALETTE
    ]
    return sorted(picks, key=lambda pick: pick.taken)


# --- changing the draft (always a copy; positions come over the wire, so they are checked)


def readable(draft: Any) -> Draft:
    """A stored draft in the full shape the editor needs, whatever is missing in it."""

    def items(value: Any) -> list[dict[str, Any]]:
        return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []

    def text(value: Any) -> str:
        return value if isinstance(value, str) else ""

    screens = []
    for screen in items(draft.get("screens") if isinstance(draft, dict) else None):
        fields = []
        for raw in items(screen.get("fields")):
            if raw.get("kind") not in _BY_KIND:
                continue
            item = {
                "kind": raw["kind"],
                "label": text(raw.get("label")),
                "required": raw["kind"] in ALWAYS_REQUIRED_KINDS or raw.get("required") is True,
            }
            if raw["kind"] == "choice":
                options = raw.get("options")
                item["options"] = [text(o) for o in options] if isinstance(options, list) else []
            fields.append(item)
        screens.append({"title": text(screen.get("title")), "fields": fields})
    return {"screens": screens}


def _at(items: list[Any], index: Any) -> bool:
    return type(index) is int and 0 <= index < len(items)


def _swap(items: list[Any], index: Any, by: int) -> bool:
    if by not in (-1, 1) or not _at(items, index) or not _at(items, index + by):
        return False
    items[index], items[index + by] = items[index + by], items[index]
    return True


def add_step(draft: Draft) -> Draft | None:
    if len(draft["screens"]) >= MAX_SCREENS:
        return None
    return {"screens": [*copy.deepcopy(draft["screens"]), {"title": "", "fields": []}]}


def remove_step(draft: Draft, step: Any) -> Draft | None:
    if not _at(draft["screens"], step):
        return None
    new = copy.deepcopy(draft)
    del new["screens"][step]
    return new


def move_step(draft: Draft, step: Any, by: int) -> Draft | None:
    new = copy.deepcopy(draft)
    return new if _swap(new["screens"], step, by) else None


def set_title(draft: Draft, step: Any, title: Any) -> Draft | None:
    if not _at(draft["screens"], step) or not isinstance(title, str):
        return None
    new = copy.deepcopy(draft)
    new["screens"][step]["title"] = title
    return new


def add_field(draft: Draft, step: Any, kind: Any) -> Draft | None:
    pick = next((p for p in palette_for(draft) if p.kind == kind), None)
    if pick is None or pick.taken or not _at(draft["screens"], step):
        return None
    item: dict[str, Any] = {"kind": kind, "label": _BY_KIND[kind].label, "required": True}
    if kind in ("text", "checkbox"):
        item["required"] = False
    if kind == "choice":
        item["options"] = ["", ""]
    new = copy.deepcopy(draft)
    new["screens"][step]["fields"].append(item)
    return new


def _with_field(draft: Draft, step: Any, item: Any) -> tuple[Draft, dict[str, Any]] | None:
    if not _at(draft["screens"], step) or not _at(draft["screens"][step]["fields"], item):
        return None
    new = copy.deepcopy(draft)
    return new, new["screens"][step]["fields"][item]


def remove_field(draft: Draft, step: Any, item: Any) -> Draft | None:
    found = _with_field(draft, step, item)
    if found is None:
        return None
    del found[0]["screens"][step]["fields"][item]
    return found[0]


def move_field(draft: Draft, step: Any, item: Any, by: int) -> Draft | None:
    if not _at(draft["screens"], step):
        return None
    new = copy.deepcopy(draft)
    return new if _swap(new["screens"][step]["fields"], item, by) else None


def set_label(draft: Draft, step: Any, item: Any, label: Any) -> Draft | None:
    found = _with_field(draft, step, item)
    if found is None or not isinstance(label, str):
        return None
    found[1]["label"] = label
    return found[0]


def set_required(draft: Draft, step: Any, item: Any, required: Any) -> Draft | None:
    found = _with_field(draft, step, item)
    if found is None or found[1]["kind"] in ALWAYS_REQUIRED_KINDS:
        return None
    found[1]["required"] = bool(required)
    return found[0]


def add_option(draft: Draft, step: Any, item: Any) -> Draft | None:
    found = _with_field(draft, step, item)
    if found is None or "options" not in found[1] or len(found[1]["options"]) >= MAX_OPTIONS:
        return None
    found[1]["options"].append("")
    return found[0]


def set_option(draft: Draft, step: Any, item: Any, option: Any, text: Any) -> Draft | None:
    found = _with_field(draft, step, item)
    if found is None or not _at(found[1].get("options", []), option) or not isinstance(text, str):
        return None
    found[1]["options"][option] = text
    return found[0]


def remove_option(draft: Draft, step: Any, item: Any, option: Any) -> Draft | None:
    found = _with_field(draft, step, item)
    if found is None or not _at(found[1].get("options", []), option):
        return None
    del found[1]["options"][option]
    return found[0]
