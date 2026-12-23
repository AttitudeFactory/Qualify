"""The notice under «Qué decir» (m-25017300 §2): what the owner wrote speaks of their hours
or their place, and either the datum is missing or this is what the image will print.

Words only, no AI, and it never blocks «Siguiente».
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from . import business_info_vm as info_vm

#: Imagen and Carrusel only; the templates require the datum before spending.
KINDS = ("static_flyer", "carousel")

MISSING = "missing"
SAVED = "saved"

MISSING_HOURS = (
    "Hablas de tu horario y todavía no lo tenemos. Agrégalo para que salga bien en la imagen."
)
MISSING_ADDRESS = (
    "Hablas de tu local y todavía no tenemos tu dirección. "
    "Agrégala para que salga bien en la imagen."
)
MISSING_BOTH = (
    "Todavía no tenemos tu horario ni tu dirección. Agrégalos para que salgan bien en la imagen."
)
ADD_HOURS = "Agregar mi horario"
ADD_ADDRESS = "Agregar mi dirección"
ADD_DATA = "Agregar mis datos"
CHANGE = "Cambiar"
SAVED_HOURS = "Tu horario guardado: "
SAVED_ADDRESS = "Tu dirección guardada: "

# «hasta las…» only before a time: not «hasta las últimas», nor «hasta las 2 x 1»
_TIME = (
    r"(?:(?:\d{1,2})(?![\d%])(?!\s*(?:x\s*\d|unidades|porciones))"
    r"|(?:una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|medianoche)\b)"
)
_HOURS = re.compile(rf"\b(?:horarios?|abrimos|abiertos?|cerramos|hasta\s+las?\s+{_TIME})(?!\w)")
_PLACE = re.compile(r"\b(?:direccion|ubicacion|donde\s+estamos|visitanos|ven\s+al\s+local)\b")


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def speaks_of(text: str) -> tuple[bool, bool]:
    """(hours, place)."""
    plain = _plain(text or "")
    return bool(_HOURS.search(plain)), bool(_PLACE.search(plain))


@dataclass(frozen=True)
class Notice:
    kind: str
    text: str
    button: str
    #: The view of «Datos de tu negocio» the button opens ("" = the summary).
    view: str


def notices(text: str, *, hours: str, address: str) -> list[Notice]:
    """`hours` and `address` as an image made now would print them ("" = not saved)."""
    wants_hours, wants_place = speaks_of(text)
    if wants_hours and wants_place and not hours and not address:
        return [Notice(MISSING, MISSING_BOTH, ADD_DATA, info_vm.VIEW_SUMMARY)]
    found: list[Notice] = []
    if wants_hours:
        found.append(
            Notice(SAVED, SAVED_HOURS + hours, CHANGE, info_vm.VIEW_HOURS)
            if hours
            else Notice(MISSING, MISSING_HOURS, ADD_HOURS, info_vm.VIEW_HOURS)
        )
    if wants_place:
        found.append(
            Notice(SAVED, SAVED_ADDRESS + address, CHANGE, info_vm.VIEW_ADDRESS)
            if address
            else Notice(MISSING, MISSING_ADDRESS, ADD_ADDRESS, info_vm.VIEW_ADDRESS)
        )
    return found
