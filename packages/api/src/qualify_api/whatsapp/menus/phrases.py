"""What a customer types, read by fixed rules (m-25192038, m-25192040). Pure, no AI.

Bianki's real chats (2026-11-30) showed customers writing instead of tapping: «Puedo
hablar con alguien», «Me puede enviar los datos de pago móvil», «2» right after a
product, «Sin cebolla», «No, yo lo paso buscando». Each reader here takes the text
through `normalize_keyword` (case, accents and spacing do not matter), fixes a few
common spellings («kiero», «ablar», «pa»), and answers with a plain value; the engine
decides what to do with it.

**Where free text is the expected answer** (the address, a note) the rules are strict,
because Venezuelan and Colombian addresses are full of landmarks and verbs: «paso por el
puente», «que me llame al llegar», «al lado del pago móvil». There a message is a
request only when it is short, has no digit, and uses an explicit phrase; calling
phrases and bare payment words never count. When in doubt, it stays the address.

The lists are deliberately short and literal: a phrase that is not here falls through to
the menu's usual «No entendí», which is the safe outcome.
"""

from __future__ import annotations

import re
from typing import Final

from qualify_api.whatsapp.menus.schema import normalize_keyword

#: Spellings customers use, mapped to the word the phrases are written with.
_SPELLINGS: Final[dict[str, str]] = {
    "kiero": "quiero",
    "qiero": "quiero",
    "ablar": "hablar",
    "habar": "hablar",
    "pa": "para",
    "q": "que",
    "k": "que",
    "xq": "porque",
    "ahy": "ahi",
    "alguein": "alguien",
    "algien": "alguien",
    "nro": "numero",
}


def _fold(text: str) -> str:
    folded = re.sub(r"[^\w ]", " ", normalize_keyword(text))
    return " ".join(_SPELLINGS.get(w, w) for w in folded.split())


def _contains(text: str, phrases: tuple[str, ...]) -> bool:
    folded = f" {_fold(text)} "
    return any(f" {p} " in folded for p in phrases)


#: Free text: a request is short and has no digit (an address almost always has one).
MAX_REQUEST_WORDS_IN_FREE_TEXT: Final = 8


def _plain_short(text: str) -> bool:
    folded = _fold(text)
    return len(folded.split()) <= MAX_REQUEST_WORDS_IN_FREE_TEXT and not re.search(r"\d", folded)


# --- asking for a person (m-25192040) ------------------------------------------------

#: Explicit: count anywhere (in free text, only in a short message without digits).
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
    "hablar con ustedes",
    "una persona real",
    "atencion humana",
    "atencion personalizada",
    "me atienda alguien",
    "me atienda una persona",
    "pasame con alguien",
    "comunicarme con alguien",
    "comunicarme con una persona",
    "alguien que me atienda",
    "alguien que me ayude",
)
#: «¿Hay alguien ahí?» and asking to be called: a request at a menu step, but in an
#: address («que me llamen al llegar», «donde hay alguien vendiendo») it is a landmark or
#: an instruction for the courier — never counted where free text is due.
PERSON_CALL_PHRASES: Final = (
    "hay alguien",
    "alguien ahi",
    "alguien por ahi",
    "que me llame",
    "que me llamen",
    "me pueden llamar",
    "me puede llamar",
    "llamenme",
    "llameme",
)


def asks_for_person(text: str, *, free_text_expected: bool = False) -> bool:
    """«Puedo hablar con alguien?», «kiero ablar con alguien», «hay alguien ahí?»."""
    if free_text_expected:
        return _plain_short(text) and _contains(text, PERSON_PHRASES)
    return _contains(text, PERSON_PHRASES + PERSON_CALL_PHRASES)


# --- asking for the payment data (m-25192040) ---------------------------------------

PAYMENT_PHRASES: Final = (
    "datos de pago",
    "datos para pagar",
    "datos para el pago",
    "datos del pago",
    "datos bancarios",
    "datos de la cuenta",
    "numero de cuenta",
    "cuenta para transferir",
    "a que cuenta",
    "que cuenta transfiero",
    "a donde transfiero",
    "donde transfiero",
    "como pago",
    "como puedo pagar",
    "como te pago",
    "como le pago",
    "como les pago",
    "formas de pago",
    "forma de pago",
    "metodos de pago",
    "metodo de pago",
    "medios de pago",
)
#: Only at a menu step: in free text these are landmarks («al lado del pago móvil»).
PAYMENT_LOOSE_PHRASES: Final = ("pago movil", "donde pago")


def asks_for_payment(text: str, *, free_text_expected: bool = False) -> bool:
    """«Me puede enviar los datos de pago móvil», «me pasas los datos pa pagar», «¿a qué
    cuenta transfiero?»."""
    if free_text_expected:
        return _plain_short(text) and _contains(text, PAYMENT_PHRASES)
    return _contains(text, PAYMENT_PHRASES + PAYMENT_LOOSE_PHRASES)


# --- «ya pagué», after a method's data was sent (m-25389784) -------------------------

#: The payment is said to be done. «cuando pague», «donde pagué la luz» and «no pagué» are
#: not. Bare «cancelé» and «deposite» are left out: an order, and a courier's instruction.
_PAID_RE: Final = re.compile(
    r"(?<!\S)(?:pague|transferi"
    r"|(?:hice|realice|envie|mande) (?:el|la|un|una) (?:pago|transferencia|deposito|consignacion)"
    r"|pago (?:movil )?(?:hecho|listo|realizado|enviado)"
    r"|transferencia (?:hecha|lista|realizada|enviada)"
    r"|ya (?:deposite|consigne|he pagado|(?:esta|quedo) (?:pago|pagado|pagada)))(?!\S)"
)
_NOT_PAID_BEFORE_RE: Final = re.compile(
    r"(?<!\S)(?:no|nunca|que|cuando|donde|hasta)(?: (?:yo|aun|lo|le|les|te))*$"
)
#: The number right after the word, space or not: «ref: la farmacia, casa 1234» is an address.
_REFERENCE_RE: Final = re.compile(
    r"(?<!\S)(?:ref|referencia|comprobante|operacion|transaccion)"
    r"(?: (?:numero|no|n|es|la|el|de|del|pago|movil))* ?\d{4}"
)
_NUMBER_ALONE_RE: Final = re.compile(
    r"(?:(?:hola|aqui|esta|este|es|el|la|mi|numero|no|n|de|del|pago|movil"
    r"|ref|referencia|comprobante) )*(?=[\d ]*\d{4})\d[\d ]*"
    r"(?: (?:es|la|el|mi|referencia|ref|comprobante|gracias))*"
)


def says_paid(text: str) -> bool:
    """«Ya pagué», «ya hice el pago móvil, ref 00987654», «transferencia lista», «ref
    00987654». An address or a note with a number in it is none of these."""
    folded = _fold(text)
    done = any(
        not _NOT_PAID_BEFORE_RE.search(folded[: m.start()].rstrip())
        for m in _PAID_RE.finditer(folded)
    )
    return done or _REFERENCE_RE.search(folded) is not None


def is_reference_number(text: str) -> bool:
    """The message is just a number of four digits or more («00987654», «es el 0098»)."""
    return _NUMBER_ALONE_RE.fullmatch(_fold(text)) is not None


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
    folded = " ".join(re.sub(r"[^\w ]", " ", normalize_keyword(text)).split())
    if folded in _QTY_WORDS:
        return _QTY_WORDS[folded]
    match = _QTY_RE.match(folded)
    return int(match.group(1)) if match else None


# --- a note on the order (m-25192038) -------------------------------------------------

MAX_NOTE_CHARS: Final = 300
#: Words that make up small talk: a message made ONLY of these is not a note («ok
#: gracias», «eso sería todo», «sí porfa», «listo, confirmo»).
_SMALL_TALK_WORDS: Final = frozenset(
    {
        "hola",
        "buenas",
        "buenos",
        "buen",
        "dia",
        "dias",
        "tardes",
        "noches",
        "gracias",
        "quedo",
        "atenta",
        "atento",
        "muchas",
        "mil",
        "ok",
        "okey",
        "okay",
        "oki",
        "vale",
        "listo",
        "lista",
        "si",
        "no",
        "dale",
        "perfecto",
        "excelente",
        "bien",
        "muy",
        "ya",
        "eso",
        "seria",
        "es",
        "todo",
        "nada",
        "mas",
        "bueno",
        "porfa",
        "por",
        "favor",
        "pf",
        "confirmo",
        "confirmado",
        "de",
        "acuerdo",
        "claro",
        "chevere",
        "genial",
        "ah",
        "aja",
        "oh",
        "y",
        "a",
        "e",
        "pues",
        "entonces",
    }
)
_LAUGH_RE = re.compile(r"^(?:[jh][aeiou]){2,}[jh]?$")
#: A message that starts like a question is for the menu or a person, not a note
#: («cuánto es el delivery», «tienen delivery»), with or without «?».
_QUESTION_STARTS: Final = (
    "cuanto",
    "cuanta",
    "cuantos",
    "cuantas",
    "que",
    "como",
    "cuando",
    "donde",
    "adonde",
    "cual",
    "cuales",
    "quien",
    "por que",
    "porque",
    "tienen",
    "tiene",
    "hay",
    "hacen",
    "puedo",
    "pueden",
    "puede",
    "me pueden",
    "me puede",
    "a que",
    "es posible",
    "se puede",
)


def note_text(text: str) -> str | None:
    """The customer's words as an order note («Sin cebolla», «Bien tostado, por
    favor»), or `None` for small talk, a laugh, a question (with or without «?»), a bare
    symbol or a number."""
    cleaned = " ".join(text.split())
    if "?" in cleaned or "¿" in cleaned:
        return None
    folded = _fold(cleaned)
    words = folded.split()
    if len(folded) < 3 or folded.isdigit() or not words:
        return None
    if all(w in _SMALL_TALK_WORDS or _LAUGH_RE.match(w) for w in words):
        return None
    if any(folded == q or folded.startswith(f"{q} ") for q in _QUESTION_STARTS):
        return None
    return cleaned[:MAX_NOTE_CHARS]


# --- picking it up instead of delivery (m-25192038) ----------------------------------

#: Only clear pickup phrases: «paso por el puente» is a landmark, not a pickup.
PICKUP_PHRASES: Final = (
    "paso a buscarlo",
    "paso a buscarla",
    "paso a buscarlos",
    "paso a buscar",
    "lo paso buscando",
    "la paso buscando",
    "los paso buscando",
    "lo paso a buscar",
    "voy a buscarlo",
    "voy a buscarla",
    "lo voy a buscar",
    "lo recojo",
    "la recojo",
    "lo retiro",
    "la retiro",
    "paso a recogerlo",
    "paso a recoger",
    "paso a retirarlo",
    "paso a retirar",
    "voy a recogerlo",
    "voy a retirarlo",
    "retiro en el local",
    "recojo en el local",
    "retiro en tienda",
    "para llevar",
    "pick up",
    "pickup",
)
#: At most this many words, and no digit: «No, yo lo paso buscando» is a pickup; «Av
#: principal, paso por el puente, casa 4» is an address.
MAX_PICKUP_WORDS: Final = 8
#: Field names of a `collect` step that asks for the delivery address.
ADDRESS_FIELDS: Final = frozenset({"direccion", "direccion_de_entrega", "address", "domicilio"})


def is_address_field(field: str) -> bool:
    return normalize_keyword(field).replace(" ", "_") in ADDRESS_FIELDS


def picks_up(text: str) -> bool:
    """«No, yo lo paso buscando», «Paso a recogerlo» — the customer collects it. Only a
    short message without digits using a clear phrase: when in doubt, it is an address."""
    folded = _fold(text)
    if len(folded.split()) > MAX_PICKUP_WORDS or re.search(r"\d", folded):
        return False
    return _contains(text, PICKUP_PHRASES)


__all__ = [
    "ADDRESS_FIELDS",
    "MAX_LINE_QTY",
    "MAX_NOTE_CHARS",
    "MAX_PICKUP_WORDS",
    "MAX_REQUEST_WORDS_IN_FREE_TEXT",
    "PAYMENT_LOOSE_PHRASES",
    "PAYMENT_PHRASES",
    "PERSON_CALL_PHRASES",
    "PERSON_PHRASES",
    "PICKUP_PHRASES",
    "asks_for_payment",
    "asks_for_person",
    "is_address_field",
    "is_reference_number",
    "note_text",
    "picks_up",
    "quantity",
    "says_paid",
]
