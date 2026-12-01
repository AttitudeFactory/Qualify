"""What a customer types, read by fixed rules (m-25192038, m-25192040). Pure, no AI.

Bianki's real chats (2026-11-30) showed customers writing instead of tapping: «Puedo
hablar con alguien», «Me puede enviar los datos de pago móvil», «2» right after a
product, «Sin cebolla», «No, yo lo paso buscando». Each reader here takes the text
through `normalize_keyword` (case, accents and spacing do not matter) and answers with a
plain value; the engine decides what to do with it.

The lists are deliberately short and literal: a phrase that is not here falls through to
the menu's usual «No entendí», which is the safe outcome. Adding a phrase is a one-line
change with a test.
"""

from __future__ import annotations

import re
from typing import Final

from qualify_api.whatsapp.menus.schema import normalize_keyword

# --- asking for a person (m-25192040) ------------------------------------------------

#: Folded fragments that, anywhere in the message, ask for a human.
PERSON_PHRASES: Final = (
    "hablar con alguien",
    "hablar con una persona",
    "hablar con un humano",
    "hablar con un asesor",
    "hablar con una asesora",
    "hablar con el encargado",
    "hablar con la encargada",
    "hablar con el dueno",
    "hablar con la duena",
    "hablar con un agente",
    "hablar con alguno",
    "hablar con ustedes",
    "una persona real",
    "un humano",
    "atencion humana",
    "atencion personalizada",
    "me atienda alguien",
    "me atienda una persona",
    "que me llame",
    "me pueden llamar",
    "me puede llamar",
    "pasame con alguien",
    "comunicarme con alguien",
    "comunicarme con una persona",
)

# --- asking for the payment data (m-25192040) ---------------------------------------

PAYMENT_PHRASES: Final = (
    "datos de pago",
    "datos para pagar",
    "datos para el pago",
    "datos del pago",
    "datos de pago movil",
    "datos del pago movil",
    "datos bancarios",
    "datos de la cuenta",
    "numero de cuenta",
    "cuenta para transferir",
    "como pago",
    "como puedo pagar",
    "como te pago",
    "como le pago",
    "como les pago",
    "donde pago",
    "a donde transfiero",
    "donde transfiero",
    "formas de pago",
    "forma de pago",
    "metodos de pago",
    "metodo de pago",
    "medios de pago",
    "pago movil",
)

#: Where free text is the expected answer (an address, a note) a request must also be
#: short: «Calle 5, al lado del pago móvil» is an address, not a request.
MAX_REQUEST_WORDS_IN_FREE_TEXT: Final = 8


def _contains(text: str, phrases: tuple[str, ...]) -> bool:
    folded = f" {normalize_keyword(text)} "
    folded = re.sub(r"[^\w ]", " ", folded)
    folded = f" {' '.join(folded.split())} "
    return any(f" {p} " in folded for p in phrases)


def _short(text: str) -> bool:
    return len(normalize_keyword(text).split()) <= MAX_REQUEST_WORDS_IN_FREE_TEXT


def asks_for_person(text: str, *, free_text_expected: bool = False) -> bool:
    """«Puedo hablar con alguien?», «Quiero hablar con una persona». Where free text is
    expected, only a short message counts."""
    if free_text_expected and not _short(text):
        return False
    return _contains(text, PERSON_PHRASES)


def asks_for_payment(text: str, *, free_text_expected: bool = False) -> bool:
    """«Me puede enviar los datos de pago móvil», «¿Cómo pago?»."""
    if free_text_expected and not _short(text):
        return False
    return _contains(text, PAYMENT_PHRASES)


# --- quantity right after a product (m-25192038) -------------------------------------

#: The most a typed number sets on one line («Puedo anotar de 1 a 20»).
MAX_LINE_QTY: Final = 20
_QTY_RE = re.compile(
    r"^(?:x\s*)?(\d{1,3})\s*(?:x|unidad|unidades|porcion|porciones|de esos|de esas|"
    r"de ese|de esa|por favor|porfa|pf)?$"
)
_QTY_WORDS: Final[dict[str, int]] = {
    "uno": 1,
    "una": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
    "ocho": 8,
    "nueve": 9,
    "diez": 10,
}


def quantity(text: str) -> int | None:
    """«2», «x3», «3 unidades», «dos» → the number (unbounded: the engine bounds it);
    anything else → `None`."""
    folded = re.sub(r"[^\w ]", " ", normalize_keyword(text))
    folded = " ".join(folded.split())
    if folded in _QTY_WORDS:
        return _QTY_WORDS[folded]
    match = _QTY_RE.match(folded)
    return int(match.group(1)) if match else None


# --- a note on the order (m-25192038) -------------------------------------------------

MAX_NOTE_CHARS: Final = 300
#: Small talk that is not a note on the order.
_NOT_A_NOTE: Final = frozenset(
    {
        "hola",
        "buenas",
        "buenos dias",
        "buenas tardes",
        "buenas noches",
        "gracias",
        "muchas gracias",
        "ok",
        "okey",
        "vale",
        "listo",
        "si",
        "no",
        "dale",
        "perfecto",
        "bien",
        "ya",
        "que",
        "como",
        "ah",
        "aja",
    }
)


def note_text(text: str) -> str | None:
    """The customer's words as an order note («Sin cebolla», «Bien tostado, por
    favor»), or `None` for small talk, a question («¿y el domicilio?» is for the menu or
    a person, not a note), a bare symbol or a number."""
    cleaned = " ".join(text.split())
    if "?" in cleaned or "¿" in cleaned:
        return None
    folded = re.sub(r"[^\w ]", " ", normalize_keyword(cleaned))
    folded = " ".join(folded.split())
    if len(folded) < 3 or folded in _NOT_A_NOTE or folded.isdigit():
        return None
    return cleaned[:MAX_NOTE_CHARS]


# --- picking it up instead of delivery (m-25192038) ----------------------------------

PICKUP_PHRASES: Final = (
    "paso a buscar",
    "paso a buscarlo",
    "paso a buscarla",
    "paso a buscarlos",
    "lo paso buscando",
    "la paso buscando",
    "los paso buscando",
    "paso buscando",
    "voy a buscarlo",
    "voy a buscarla",
    "voy a buscar",
    "lo busco",
    "la busco",
    "lo buscamos",
    "lo recojo",
    "la recojo",
    "lo retiro",
    "la retiro",
    "paso a recoger",
    "paso a retirar",
    "voy a recoger",
    "voy a retirar",
    "retiro en el local",
    "recojo en el local",
    "para llevar",
    "paso por el",
    "paso por ella",
    "pick up",
    "pickup",
)
#: Field names of a `collect` step that asks for the delivery address.
ADDRESS_FIELDS: Final = frozenset({"direccion", "direccion_de_entrega", "address", "domicilio"})


def is_address_field(field: str) -> bool:
    return normalize_keyword(field).replace(" ", "_") in ADDRESS_FIELDS


def picks_up(text: str) -> bool:
    """«No, yo lo paso buscando», «Paso a recogerlo» — the customer collects it."""
    return _contains(text, PICKUP_PHRASES)


__all__ = [
    "ADDRESS_FIELDS",
    "MAX_LINE_QTY",
    "MAX_NOTE_CHARS",
    "MAX_REQUEST_WORDS_IN_FREE_TEXT",
    "PAYMENT_PHRASES",
    "PERSON_PHRASES",
    "PICKUP_PHRASES",
    "asks_for_payment",
    "asks_for_person",
    "is_address_field",
    "note_text",
    "picks_up",
    "quantity",
]
