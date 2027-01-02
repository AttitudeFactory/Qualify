"""«Cuéntanos cómo vendes» (m-25414545): the words and the cards of the proposal that
`qualify_api.whatsapp.menus.propose_ai` makes with the owner's own words. No state, no
database."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Final

from qualify_api.whatsapp.menus.propose_ai import MAX_DESCRIPTION_CHARS, ProposalWarning
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.menus.starter import Gap

from .whatsapp_menu_vm import (
    IMPORT_PAGE,
    IMPORT_PHOTO,
    answers_view,
    definition_to_form,
    read_answers,
)

#: `import_phase` while a menu is being proposed, with IMPORT_PHOTO / _PAGE / _FAILED_PHASE.
UNSAVED: Final = "propose_unsaved"
TELL: Final = "propose_tell"
LIST: Final = "propose_list"
BUILDING: Final = "propose_building"
REVIEW: Final = "propose_review"
PRODUCTS: Final = "propose_products"
FORM: Final = "propose_form"
DONE: Final = "propose_done"
#: «Paso N de 3».
STEP_OF: Final[dict[str, int]] = {TELL: 1, LIST: 2, IMPORT_PHOTO: 2, IMPORT_PAGE: 2, REVIEW: 3}

#: Why there is no proposal, besides a source that cannot be read ("").
FAILED_AI: Final = "ai"
FAILED_LIMIT: Final = "limit"

TEMPLATE_TITLE: Final = "Cuéntanos cómo vendes"
TEMPLATE_HELP: Final = "Armamos tus respuestas con tus propias palabras. Tú las revisas."
MENU_ITEM: Final = "Armar otra versión con mis palabras"

UNSAVED_TITLE: Final = "Guarda tus cambios primero"
UNSAVED_TEXT: Final = "Tienes cambios sin guardar. Guárdalos primero para no perderlos."
#: Once the editor saves by itself it is asked only about what cannot be kept as a version.
REPLACE_TITLE: Final = "¿Reemplazar tus cambios?"
REPLACE_TEXT: Final = "Tu menú tiene cambios sin terminar. Si usas esta versión, se pierden."
REPLACE: Final = "Reemplazarlos"
UNSAVED_FIX: Final = "Para guardar, cancela y completa lo marcado en rojo."

TELL_TITLE: Final = "Cuéntanos cómo vendes"
TELL_HELP: Final = (
    "Escríbelo como se lo dirías a un cliente: qué vendes, tu horario, si haces entregas y "
    "cómo te piden."
)
TELL_EXAMPLE: Final = "Ej.: Abrimos de martes a domingo, de 11 a 9. Llevamos a Barrio Obrero."
TELL_EMPTY: Final = (
    "Escribe al menos qué vendes y tu horario. Si prefieres usar tu lista de precios, toca "
    "Siguiente."
)
TELL_FROM_ZERO: Final = "Esta versión empieza de cero: no trae las respuestas de tu menú actual."

LIST_TITLE: Final = "¿Tienes tu lista de precios?"
LIST_HELP: Final = "Es opcional. Sacamos de ahí tus productos y precios."
WITHOUT_LIST: Final = "Seguir sin la lista"
STILL_BUSY: Final = "Todavía estamos cerrando el intento anterior. Espera un momento."

BUILDING_TITLE: Final = "Estamos armando tu menú…"
BUILDING_TEXT: Final = "Puede tardar un minuto."
BUILDING_SLOW: Final = (
    "Está tardando más de lo normal. Puedes esperar o cancelar; lo que escribiste sigue aquí."
)
FAILED_TITLE: Final = "No pudimos armar tu menú"
SOURCE_TITLE: Final = "No pudimos leer tu lista"
OTHER_PHOTO: Final = "Subir una foto"
LIMIT_TITLE: Final = "Llegaste al máximo de hoy"
BUILD_FAILED: Final = "No pudimos armar tu menú ahora mismo. Lo que escribiste sigue aquí."
TRY_AGAIN: Final = "Intentar otra vez"
CLOSE: Final = "Volver a tus respuestas"

REVIEW_TITLE: Final = "Así quedaría tu menú"
REVIEW_HELP: Final = (
    "Usamos tus frases y marcamos lo que falta: lo completas después de guardar. Nadie lo ve "
    "hasta que publiques."
)
REVIEW_HELP_ALONE: Final = REVIEW_HELP.replace("después de guardar", "después")
USE_IT: Final = "Usar esta versión"
MISSING: Final = "Falta completar"
GREETING_MISSING: Final = "En tu saludo falta completar: {names}."
SAVE_FAILED: Final = "No pudimos guardar tu menú. Vuelve a intentarlo en un momento."
CHANGED_ELSEWHERE: Final = (
    "Este menú cambió en otra pestaña o en otro equipo. Abrimos la versión más nueva; tu "
    "propuesta sigue aquí."
)

CHECKED: Final = "Marcaste {n} de {total}"
EDITED_MEANWHILE: Final = (
    "Tu menú tiene cambios sin guardar, así que no guardamos la propuesta. Guárdalos y empieza "
    "otra vez: lo que escribiste sigue aquí."
)
EDITED_MEANWHILE_ALONE: Final = (
    "Tu menú cambió mientras tanto, así que no guardamos la propuesta. Empieza otra vez: lo que "
    "escribiste sigue aquí."
)
EDIT_KEPT: Final = (
    "Guardamos la versión {n} con la propuesta, sin publicar. Tus últimos cambios no entraron en "
    "esa versión: siguen aquí sin guardar."
)
EDIT_KEPT_ALONE: Final = EDIT_KEPT.replace("siguen aquí sin guardar", "siguen aquí")
PRODUCTS_TITLE: Final = "Encontramos productos en tu lista"
WITHOUT_PRODUCTS: Final = "Seguir sin agregar"
FORM_TITLE: Final = "También preparamos las preguntas de tu pedido"
FORM_EXISTS: Final = "Ya tienes un formulario. Estas preguntas lo reemplazan solo si las guardas."
PROPOSAL_UNSAVED: Final = "Son las preguntas que preparamos. Revísalas y guárdalas."
PROPOSAL_WAITS: Final = (
    "Aquí tienes cambios sin guardar. Guárdalos, o sal sin guardarlos, y vuelve a abrir tu "
    "formulario para ver las preguntas que preparamos."
)
FORM_REVIEW: Final = "Revisar mi formulario"
NOT_NOW: Final = "Ahora no"

SAVED_TITLE: Final = "Tu menú está guardado"
SAVED: Final = "Guardamos la versión {n}. Tus clientes no la ven hasta que publiques."
COMPLETE: Final = "Completar lo que falta"
TRY_MENU: Final = "Probar el menú"

_FROM: Final[dict[str, str]] = {
    "image": "De tu foto",
    "pdf": "De tu PDF",
    "url": "De tu página",
}


def letters(text: str) -> str:
    """«0 de 3.000 letras»."""
    return f"{len(text):,} de {MAX_DESCRIPTION_CHARS:,} letras".replace(",", ".")


@dataclass(frozen=True)
class ProposalCardVM:
    label: str
    text: str
    source: str  # «De tu página», "" when it is the owner's own words
    missing: str  # the names of its gaps
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ReviewVM:
    cards: list[ProposalCardVM]
    notes: list[str]  # what is about no answer in particular
    form_notes: list[str]  # what is about the form's questions
    checks: dict[str, str]  # answer (its option id) → what the owner must check in it


def review(
    definition: MenuDefinition,
    *,
    gaps: Iterable[Gap],
    warnings: Iterable[ProposalWarning],
    source_steps: Iterable[str],
    kind: str,
) -> ReviewVM:
    form = definition_to_form(definition)
    answers = read_answers(form)
    view = answers_view(form, 1)
    steps = {a.next for a in answers}
    names: Mapping[str | None, tuple[str, ...]] = {g.node_id: g.names for g in gaps}
    said: dict[str, list[str]] = {}
    notes: list[str] = []
    form_notes: list[str] = []
    for warning in warnings:
        if warning.node_id in steps:
            said.setdefault(str(warning.node_id), []).append(warning.text)
        else:
            (form_notes if warning.form else notes).append(warning.text)
    greeting = [n for step, found in names.items() if step not in steps for n in found]
    if greeting:
        notes.append(GREETING_MISSING.format(names=" · ".join(dict.fromkeys(greeting))))
    from_source = set(source_steps)
    cards = [
        ProposalCardVM(
            label=vm.label,
            text=vm.text or vm.preview,
            source=_FROM.get(kind, "") if answer.next in from_source else "",
            missing=" · ".join(names.get(answer.next, ())),
            warnings=said.get(answer.next, []),
        )
        for answer, vm in zip(answers, [*view.buttons, *view.rows], strict=True)
    ]
    checks = {a.option_id: " ".join(said[a.next]) for a in answers if a.next in said}
    return ReviewVM(cards, notes, form_notes, checks)
