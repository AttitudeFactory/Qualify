"""The clauses of a sentence that describes a scene, and which of them can go on the piece without
the others (m-25042550).

The screen asks for the scene of the photo, and an owner writes there a fact too: «Una mesa con
manteles, y los lunes la segunda copa va por la casa». Printed whole, the scene reads as part of
the offer. Both models label each clause as a sentence (`style_unit_labels`); here the code says
whether the ones for the customer say by themselves what they say in their sentence.

That is only so for the shapes below: whatever is not one of them is in doubt, and is not printed
(`style_units.read_units` leaves it out with the whole sentence quoted)."""

from __future__ import annotations

import re

from qualify_creative.layer_spec.text_rules import tokens

from qualify_api.creative.image_pipeline.style_line_breaks import DOT

_CUT = re.compile(rf"(?:\s*[,;]|\s+{DOT})\s+(?:[ye]\s+)?")
_OPEN, _CLOSE = "«“(¡¿", "»”)!?"

_DAYS = frozenset("lunes martes miercoles jueves viernes sabado sabados domingo domingos".split())
_SPANS = frozenset("dia dias semana mes noche tarde manana finde fin".split())
_NOW = frozenset(["hoy", "manana"])
#: what reaches further than its clause, on either side of a cut
_REACH = frozenset(
    "no ni sin nunca jamas tampoco nada nadie ningun ninguno ninguna solo solamente unicamente "
    "excepto salvo menos si cuando aunque pero sino mientras segun".split()
)
#: What says when, how many, for whom or on what condition the rest of the sentence is true,
#: wherever it is in the part that would be left out: «Una terraza los lunes, 2x1 en cervezas».
_LIMITS = (
    _REACH
    | _DAYS
    | _SPANS
    | _NOW
    | frozenset(
        "con por para desde hasta durante entre despues antes cada siempre aqui ahora ya todos "
        "todas gratis precio hora horas noches tardes mananas mediodia semanas meses ano anos "
        "edad mayor mayores menor menores adulto adultos adulta adultas nino ninos nina ninas "
        "bebe bebes festivo festivos feriado feriados navidad verano invierno otono primavera "
        "amanecer atardecer atardeceres anochecer madrugada madrugadas medianoche ocaso vacaciones "
        "temporada temporadas fines findes "
        "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre "
        "diciembre dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce "
        "quince veinte treinta cuarenta cincuenta cien ciento mil media medio docena par primer "
        "primera primero segunda segundo ultima ultimo ultimas ultimos".split()
    )
)
#: what speaks of something that was said before
_POINTS_BACK = frozenset(
    "lo se esto eso ese esa esos esas aquel aquella su sus ella ellas ellos ahi alli asi mismo "
    "misma mitad resto tambien ademas otro otra otros otras cual cuyo cuya que donde quien".split()
)
#: what a customer does on the business's side, with nobody to look for
_WE = frozenset(
    "abrimos cerramos atendemos tenemos hacemos vendemos entregamos enviamos ofrecemos aceptamos "
    "recibimos regalamos celebramos estrenamos trabajamos repartimos estamos esperamos "
    "invitamos".split()
)
#: which of those say nothing without what comes next: «tenemos una», «hacemos por encargo»
_WHAT = frozenset(
    "tenemos hacemos vendemos ofrecemos aceptamos recibimos regalamos celebramos estrenamos "
    "repartimos hay".split()
)
_BEFORE_IT = frozenset("a al con de del en para por desde hasta y mas todos todas".split())
#: a third person: without its subject nobody knows of what it is said
_IT = frozenset(
    "va van es son esta estan sale salen cuesta cuestan vale valen tiene tienen trae traen lleva "
    "llevan incluye incluyen viene vienen sirve sirven dura duran baja bajan queda quedan "
    "contiene contienen puede pueden".split()
)
_THINGS = frozenset(
    "envio envios domicilio domicilios entrega entregas entrada descuento descuentos promocion "
    "promociones reserva reservas pedidos".split()
)
#: what is no thing that is seen, though it ends as one
_NO_THINGS = _THINGS | _POINTS_BACK | frozenset("los las unos unas mis tus nuestros mas".split())
_FREE = frozenset("gratis libre".split())
_THE = frozenset("el la los las".split())
_A = frozenset("un una unos unas".split())
_ORDINAL = re.compile(r"(?:primer|segund|tercer)(?:o|a|os|as)?")
#: «2x1», «20 % de descuento»
_DEAL = re.compile(r"\d+ (?:x \d+|de descuento)\b")
#: what goes before says where or of what the rest is true when it begins with one of these
_PLACES = frozenset("a al de del en todo toda como".split())


def clauses_in(sentence: str) -> list[tuple[int, int]]:
    """Where each clause of a sentence begins and ends: a comma, a semicolon or the dot of a
    line break parts them, with the «y» that follows it. Never inside a quote or brackets."""
    out, begin = [], 0
    for cut in _CUT.finditer(sentence):
        before = sentence[: cut.start()]
        if not before.strip() or cut.end() == len(sentence):
            continue
        if any(before.count(a) > before.count(b) for a, b in zip("«“(", "»”)", strict=True)):
            continue
        out.append((begin, cut.start()))
        begin = cut.end()
    return [*out, (begin, len(sentence))]


def _words(text: str) -> list[str]:
    return [word for word in tokens(text) if word[0].isalnum()]


def _after_when(words: list[str]) -> list[str] | None:
    """The words after the one that says when («los lunes», «de lunes a viernes», «hoy»); None when
    they do not begin with one."""
    at = 0
    if words[:1] and words[0] in _NOW:
        at = 1
    elif words[:1] and words[0] in _DAYS:
        at = 1
    elif len(words) > 1 and words[0] in _THE | {"este", "esta", "cada"}:
        if words[1] in _DAYS or (words[0] not in _THE and words[1] in _SPANS):
            at = 2
    elif words[:3] == ["todos", "los", "dias"]:
        at = 3
    elif len(words) > 3 and words[0] == "de" and words[1] in _DAYS and words[2] == "a":
        at = 4 if words[3] in _DAYS else 0
    if not at:
        return None
    while words[at : at + 1] == ["y"] and words[at + 1 : at + 2]:  # «los lunes y los martes»
        more = _after_when(words[at + 1 :])
        if more is None:
            break
        at = len(words) - len(more)
    return words[at:]


def _is_said(words: list[str], *, dated: bool) -> bool:
    """Whether some words are a clause with everything it needs. `dated`: it already says when."""
    if dated and len(words) == 1:  # «los domingos abrimos»
        return words[0] in _WE - _WHAT
    if len(words) < 2:
        return False
    first, second = words[0], words[1]
    if first == "no":
        return second in _WE and (second not in _WHAT or _is_said(words[1:], dated=dated))
    if first in _WHAT:
        return second not in _BEFORE_IT
    if first in _WE:
        return True
    if first in ("te", "los", "les") and second in ("esperamos", "invitamos", "atendemos"):
        return True
    if _DEAL.match(" ".join(words)):
        return True
    if first in _THINGS:  # «entrega la caja» is an order, and «promoción de hoy» is of something
        return second not in _THE and (second not in ("de", "del") or first.startswith("desc"))
    if first in _THE or (dated and first in _A):
        if second in _WE | _IT | {"hay"}:  # «la hacemos», «los trae»
            return False
        if _ORDINAL.fullmatch(second) and (len(words) < 4 or words[2] in _IT | _FREE):
            return False  # the second what?
        return bool(set(words[2:]) & (_IT | _FREE))
    return False


def _speaks_back(words: list[str]) -> bool:
    if words[-1:] and words[-1] in _A:  # «tenemos una»
        return True
    for i, word in enumerate(words):
        if word in _POINTS_BACK:
            return True
        after = words[i + 1] if i + 1 < len(words) else ""
        if word in ("este", "esta") and after not in _DAYS | _SPANS:
            return True
        if word in _THE and (not after or after in _WE - {"esperamos", "invitamos"}):
            return True  # «los lunes la hacemos», «para él»
    return False


def _are_things(word: list[str]) -> bool:
    return bool(word) and word[0].endswith("s") and word[0] not in _NO_THINGS


def adults_only(clause: str) -> bool:
    """«Solo para mayores de un año»: who it is for, whatever it is said of."""
    words = _words(clause)
    if words[:1] != ["solo"]:
        return False
    whom = words[2:] if words[1:2] == ["para"] else words[1:]
    return whom[:1] in (["mayores"], ["adultos"]) and not _REACH.intersection(whom)


def _is_only_seen(words: list[str]) -> bool:
    """Whether the part of a sentence that is left out changes nothing of the rest. The things that
    are seen with another one, in plural and with no article («una mesa con manteles»), do not;
    «con reserva», «con tu café» and «con la compra» may."""
    words = [
        word
        for i, word in enumerate(words)
        if not (word == "con" and i and _are_things(words[i + 1 : i + 2]))
    ]
    return not _LIMITS.intersection(words) and not any(c.isdigit() for w in words for c in w)


def stands_alone(before: str, clause: str, after: str) -> bool:
    """Whether what a customer may read of a sentence says alone what it says there. `before` and
    `after`: the rest of it, which only describes the scene."""
    words, first = _words(clause), _words(before)
    if any(clause.count(a) != clause.count(b) for a, b in zip(_OPEN, _CLOSE, strict=True)):
        return False
    if (
        not _is_only_seen(first)
        or not _is_only_seen(_words(after))
        or _PLACES.intersection(first[:1])
    ):
        return False
    if after:  # «…, en el local» may be of the offer, and a «no» may reach it
        if _words(after)[:1] not in [[word] for word in sorted(_A)]:
            return False
        if _REACH.intersection(words):
            return False
    if adults_only(clause):
        return True
    if _speaks_back(words):
        return False
    rest = _after_when(words)
    return _is_said(words, dated=False) if rest is None else _is_said(rest, dated=True)


__all__ = ["adults_only", "clauses_in", "stands_alone"]
