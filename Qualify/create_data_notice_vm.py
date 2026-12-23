"""The notice under «Qué decir» (m-25017300 §2): what the owner wrote speaks of their hours,
their place or their ways to pay, and either the datum is missing or this is what the image
will print.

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
MISSING_PAYMENTS = (
    "Hablas de cómo te pagan y todavía no lo tenemos. Agrégalo para que salga bien en la imagen."
)
ADD_PAYMENTS = "Agregar mis formas de pago"
ADD_HOURS = "Agregar mi horario"
ADD_ADDRESS = "Agregar mi dirección"
ADD_DATA = "Agregar mis datos"
CHANGE = "Cambiar"
SAVED_HOURS = "Tu horario guardado: "
SAVED_ADDRESS = "Tu dirección guardada: "
SAVED_PAYMENTS = "Tus formas de pago guardadas: "

# «hasta las…» only before a time: not «hasta las últimas», nor «hasta las 2 x 1»
_TIME = (
    r"(?:(?:\d{1,2})(?![\d%])(?!\s*(?:x\s*\d|unidades|porciones))"
    r"|(?:una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|medianoche)\b)"
)
#: A day or an hour: what «abre» and «cerrado» need beside them.
_WHEN = (
    r"\b(?:lunes|martes|miercoles|jueves|viernes|sabados?|domingos?|festivos?"
    r"|fin(?:es)?\s+de\s+semana"
    r"|\d{1,2}(?::\d\d)?\s*(?:a\.?\s?m\b|p\.?\s?m\b|h\b)"
    rf"|(?:a|desde|hasta)\s+las?\s+{_TIME})"
)
#: «abre tu regalo» is about opening a thing, not the shop: after a determiner, only the
#: shop, its doors or a day.
_SHOP_OR_DAY = (
    r"(?:puertas?|local|negocio|tienda|proximo|lunes|martes|miercoles|jueves|viernes"
    r"|sabado|domingo|fin)"
)
_OPENS = (
    r"\b(?:abren?\b(?!\s+(?:tu|tus|su|sus|el|un|una|este|esta)\s+(?!" + _SHOP_OR_DAY + r"))"
    r"|cerrados?\b)"
)
_NEAR = r"[^.!?\n]{0,30}?"
_HOURS = re.compile(
    r"\b(?:horarios?|cerramos|estamos\s+abiert[oa]s?"
    r"|abrimos\b(?!\s+(?:el|tu|su)\s+(?:apetito|antojo))"
    r"|abiertos?\s+(?:hoy|de|desde|hasta|todos|los|24\s*horas))\b"
    rf"|\bhasta\s+las?\s+{_TIME}"
    rf"|\batendemos\b{_NEAR}(?:{_WHEN}|\b(?:de|desde)\s+(?:las?\s+)?{_TIME}"
    rf"\s*(?:a|hasta)\s+(?:las?\s+)?{_TIME}(?!\s+(?:personas|mesas|anos)))"
    rf"|{_OPENS}{_NEAR}{_WHEN}"
    rf"|{_WHEN}{_NEAR}{_OPENS}"
)
_PLACE = re.compile(r"\b(?:direccion|ubicacion|donde\s+estamos|visitanos|ven\s+al\s+local)\b")
#: «nuestro local» speaks of the place only with words of an address.
_OUR_PLACE = re.compile(r"\bnuestro\s+local\b")
_ADDRESS_WORDS = re.compile(
    r"\b(?:calle|carrera|cra|avenida|av|esquina|centro\s+comercial|barrio|diagonal"
    r"|transversal|queda|estamos\s+en)\b|#\s*\d"
)
_PAYMENT = re.compile(
    r"\b(?:(?:formas?|medios?|metodos?)\s+de\s+pago|nequi|daviplata|pago\s*movil|zelle"
    r"|mercado\s+pago)\b"
    rf"|\b(?:aceptamos|recibimos|pagas?\s+con)\b{_NEAR}\b(?:tarjetas?|efectivo|transferencias?)\b"
)


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def speaks_of(text: str) -> tuple[bool, bool, bool]:
    """(hours, place, ways to pay)."""
    plain = _plain(text or "")
    place = _PLACE.search(plain) or (_OUR_PLACE.search(plain) and _ADDRESS_WORDS.search(plain))
    return bool(_HOURS.search(plain)), bool(place), bool(_PAYMENT.search(plain))


@dataclass(frozen=True)
class Notice:
    kind: str
    text: str
    button: str
    #: The view of «Datos de tu negocio» the button opens ("" = the summary).
    view: str


def _one(value: str, saved: str, missing: str, add: str, view: str) -> Notice:
    if value:
        return Notice(SAVED, saved + value, CHANGE, view)
    return Notice(MISSING, missing, add, view)


def notices(text: str, *, hours: str, address: str, payments: str) -> list[Notice]:
    """`hours`, `address` and `payments` as an image made now would print them ("" = not
    saved)."""
    wants_hours, wants_place, wants_pay = speaks_of(text)
    found: list[Notice] = []
    if wants_hours and wants_place and not hours and not address:
        found.append(Notice(MISSING, MISSING_BOTH, ADD_DATA, info_vm.VIEW_SUMMARY))
    else:
        if wants_hours:
            view = info_vm.VIEW_HOURS
            found.append(_one(hours, SAVED_HOURS, MISSING_HOURS, ADD_HOURS, view))
        if wants_place:
            view = info_vm.VIEW_ADDRESS
            found.append(_one(address, SAVED_ADDRESS, MISSING_ADDRESS, ADD_ADDRESS, view))
    if wants_pay:
        view = info_vm.VIEW_PAYMENTS
        found.append(_one(payments, SAVED_PAYMENTS, MISSING_PAYMENTS, ADD_PAYMENTS, view))
    return found
