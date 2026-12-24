"""What the owner wrote, sentence by sentence: the models understand it, the code copies it
(m-25042550).

A text of the owner's may be for the customer («Riega de noche»), an order to us («Que se vea
elegante») or something private («Entre nosotros, nos está yendo mal»), and no pattern tells them
apart. So:

1. **The code splits** the text into numbered units (`units_of`) by its punctuation and its lines,
   never by its words.
2. **Two models label each unit** with the same definitions (`style_unit_labels`), and neither sees
   what the other said: the writer (`style_layer`) and the reader of the second check
   (`style_check`).
3. **The code reads both** (`read_units`). A unit goes on the piece only if both say that a customer
   may read it. A disagreement, a label that is missing or one for a unit that does not exist: not
   printed.
4. **Advice and warnings are copied, never written.** When either model says that it is one, it goes
   whole and word for word, or not at all, and a text that uses its words without it is refused
   («Sin nuez», of «puede contener trazas de nuez»). A title may name its subject with the words
   that BOTH models gave for it.
5. **A warning is never left out** of a piece about what the owner typed: with no room for it, or
   with no agreement on who it is for, today's design tells the idea.
6. **A product's warning is not contradicted.** Its description does not have to be told, but a
   text of ours that claims something about the product (`style_check.claims_something`, passed as
   `claiming`) needs ALL the product's warnings whole beside it, in another text or in its own
   when that is the owner's («Apta para celíacos. Puede contener trazas de gluten.»). No word says
   whether the two are related, so nobody asks. With no room for them the text is not written.
   What is no claim (an invitation, the kind of product) still needs the warning whose words it
   uses: «Compártela con los niños», of «No apta para niños». So does the product's name, and all
   of them when it denies something («Crema sin lácteos»): when they do not fit, today's design
   draws the product.

7. **A scene names the theme and proves nothing else.** The screen asks for one («Qué se ve, dónde y
   cómo se siente») when the piece has no photo of the owner's. When both models say that a unit is
   one, the texts may only use the words that both copied for its subject, and those alone are the
   safe title. One that also says something for the customer («…, y los lunes 2x1») is never printed
   whole: there each clause is a unit (`Unit.whole`), and the part for the customer goes alone when
   it says by itself what it says in its sentence (`style_scene_clauses`). In doubt none of it goes
   and the owner reads the whole sentence in the notice.
8. **What a model may have written proves nothing** (`Unit.sure`): only a warning of it counts, as
   if the owner had typed it.

A unit that needs the one before («Si no, …») is one with it: it is enough that one model says so.
Of an order to us, only the words that both models copied from it («diga que abrimos hoy») may be
said, and they pass the proofs of any other text.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, field, replace
from functools import reduce
from itertools import pairwise
from typing import Any

from qualify_creative.layer_spec.text_rules import (
    NEGATIONS,
    WRITTEN,
    claims_in,
    normalise,
    price_problem,
    tokens,
)

from qualify_api.creative.image_pipeline.style_check import (
    name_denies,
    offers_in,
    promises,
    stated_words,
    states_something,
)
from qualify_api.creative.image_pipeline.style_line_breaks import DENYING as _DENYING
from qualify_api.creative.image_pipeline.style_line_breaks import DOT, IS_OVER, is_in_doubt, limits
from qualify_api.creative.image_pipeline.style_scene_clauses import (
    _is_only_seen,
    adults_only,
    clauses_in,
    stands_alone,
)
from qualify_api.creative.image_pipeline.style_unit_labels import (
    ADVICE,
    FOR_CUSTOMERS,
    FOR_US,
    PRIVATE,
    SCENE,
    UNLABELLED,
    WARNING,
    Unit,
    sentences_in,
    with_its_dots,
)

#: what a label says of a sentence that is, or may be, a warning
_WARNS_OF = frozenset({WARNING, UNLABELLED["tipo"]})
_OURS = frozenset({FOR_US, SCENE, PRIVATE})

_ARTICLES = frozenset("el la los las un una unos unas mi mis tu tus su sus".split())
#: what may join the words of a title without saying more
_JOINERS = _ARTICLES | {"y", "e", "de", "del"}
#: what joins the name of a thing to what it is of or with, and what says where it is: no quality
#: is before them
_ABOUT = frozenset("de del con y e".split())
_PLACED = frozenset("en sobre junto para a al bajo entre".split())
#: The adjectives that usually go before the thing («una deliciosa torta»): with another word after
#: it, one of them is not taken for its name.
_QUALITY = re.compile(
    r"gran|grandes?|buen[oa]?s?|mal[oa]?s?|nuev[oa]s?|viej[oa]s?|antigu[oa]s?|pequen[oa]s?"
    r"|lind[oa]s?|bonit[oa]s?|bell[oa]s?|ric[oa]s?|dulces?|fin[oa]s?|fresc[oa]s?|larg[oa]s?"
    r"|autentic[oa]s?|verdader[oa]s?|elegantes?|impresionantes?|tradicional(?:es)?|artesanal(?:es)?"
    r"|(?:primer|segund|tercer|ultim|unic)[oa]?s?|mejor(?:es)?|\w+(?:os[oa]|isim[oa]|ble)s?"
)
#: a clause that begins with one of them says how or where the scene is, not what it is of
_BESIDE = _ABOUT | _PLACED | {"sin", "desde", "hacia", "tras"}
_POINTS = '.,;:!?¡¿«»"()'
#: The only words that say where a thing of the photo is and nothing else. «En la playa», «sobre la
#: mesa» and «con su relleno» may say what it is, or what it is on condition of.
_PLACE = re.compile(r"(?:(?:encima|debajo|al lado|delante|detras) del?|junto al?|al fondo del?)\b")
#: what makes one thing of what comes after it: «de nueces picadas» may be what the thing has
_ONE_THING = frozenset("un una el la los las unos unas".split())
#: what goes before one of them and says nothing without it: «puesto encima de»
_SET = re.compile(r"(?:apilad|puest|colocad|acomodad|servid)[oa]s?")
#: what a warning only calls the attention with
_CALLS = stated_words("ojo atencion cuidado aviso avisar importante nota advertencia alerta")
#: an order about what the photo shows, and one of words to write
_SHOWS = re.compile(
    r"\b(?:salgan?|aparezcan?|vean?|ver|muestr\w+|mostrar|fotos?|imagen|imagenes)"
    r"(?: (?:de|con|a))?(?: (?:el|la|los|las|un|una|unos|unas))?\W*$"
)
_WRITES = re.compile(
    r"[«“\"]|\b(?:dig[ao]n?|decir|escrib\w+|escrit\w+|lean?|leer(?:se)?|titul\w*|textos?|letreros?"
    r"|letras?|frases?|pon(?:er(?:le)?|gan?|gas|gamos|le|lo|la)?)\b"
)
#: the photo itself: with one of them a «no» is about what it shows («sin personas en la foto»)
_THE_PHOTO = re.compile(r"\b(?:fotos?|fotografias?|imagen|imagenes|fondos?|escenas?)\b")
_WRITES_NOTHING = re.compile(rf"\b(?:no|nunca|ni|tampoco|sin) (?:{_WRITES.pattern})")
#: an instruction and not a fact: «Que no salga gente», «Sin flores», «No pongas flores»
_AN_ORDER = re.compile(
    r"^\W*(?:que|sin)\b|\b(?:no|nunca|ni|tampoco) (?:se |le |lo |la )?"
    r"(?:salgan?|aparezcan?|vean?|muestr\w+|pon(?:gan?|gas|gamos))\b"
)
#: how an order to write begins, that nobody says to a customer («Que en la foto se lea …»)
_BE_WRITTEN = re.compile(
    r"\W*que (?:(?:en|sobre) (?:la|el) \w+ )?(?:se lean?|digan?|pongan?)\b", re.IGNORECASE
)
#: The only words that are ever taken from such a sentence, at its very start, to print the rest:
#: the verb, the photo and a colon right after them. A colon further on is of the words to write
#: («Solo para socios: Copa gratis»). «Escribe» and «Pon» are also said to a customer («Escribe:
#: Hola y te enviamos el menú»): they are an order only with the photo and then a colon or quotes.
_ON_IT = r"en la (?:foto|fotografía|imagen)"
_OPENING = re.compile(
    rf"(?:[Qq]ue (?:{_ON_IT} (?:se lean?|digan?|pongan?)|(?:se lean?|digan?|pongan?)(?: {_ON_IT})?)"
    r")(?:\s*:\s*|\s+|(?=[«“\"]))"
)
_WRITE_ON_IT = re.compile(
    r"(?:[Ee]scrib[ea]|[Pp]on(?:le|ga)?|[Aa]grega|[Aa]gregue|[Cc]oloca|[Cc]oloque|[Aa]ñad[ea])"
    rf" {_ON_IT}(?:\s*:\s*|\s*(?=[«“\"]))"
)
#: The words of an order that only asks to write or to show some others, without accents: with
#: nothing more in it, printing those others cuts nothing. Any word that is not here is something
#: that the owner did say.
_ASKING = re.compile(
    rf"{_WRITES.pattern}|(?:salgan?|aparezcan?|vean?|sepan?|muestr\w+|mostr\w+|resalt\w+|destac\w+"
    r"|avis\w+|aclar\w+|cont(?:a|ale|ales|ar|arle|arles)|cuent(?:a|ale|ales|e|en)|recuerd\w+|record\w+|anunci\w+"
    r"|agreg\w+|coloc\w+|anad\w+|inclu\w+|pon(?:e|ele|elo|ela|me|eme)|di(?:les|ga|gan)?|deci(?:les)?"
    r"|quier[oe]|quisiera|necesit[oa]|ha(?:z|zme|ce|ceme|cer)|debe|deben|ser|sea"
    r"|fotos?|imagen|imagenes|mensajes?|publicacion(?:es)?|historias?|piezas?|clientes?|gente"
    r"|que|se|en|el|la|lo|los|las|le|les|me|un|una|de|del|con|y|a|al|para|mi|mis|esto|aqui"
    r"|bien|grandes?|arriba|abajo|favor|por|porfa)"
)
#: words between quotes with nothing else
_QUOTED = re.compile(r"[«“\"]([^«»“”\"]+)[»”\"][\s.]*")

UNREAD = "the owner's sentences were not labelled by both models"
CUT_FROM_AN_ORDER = "what the owner asks to say is only a part of what they wrote"
MIXED = "a warning of the owner's is in the same sentence as the scene"
IN_LINES = "it is not known how the lines of a sentence of the owner's go on one"
NOTHING = "nothing of what the owner wrote is for a customer to read"
FACT_LOST = "the piece has nothing of what the owner wrote for the customer beside the scene"
_WARNS = "a warning of the owner's cannot go on the piece whole"
_CUT = (
    "it uses the words of an advice or a warning of the owner's: the program copies it whole when "
    "you mark it in `usa`, and any other text may only name its subject with its `palabras`"
)
WARNED = (
    "the product has a warning that the piece does not have whole, and this text claims something "
    "about the product or uses the words of the warning: write an invitation that claims nothing, "
    "or mark the warning in `usa` and leave the text empty for it"
)
ONLY_FOR_US = "it says something that the owner did not write for a customer to read"
_NOT_WHOLE = "it says in part, or in other words, what the owner asks to say: write it as they do"


def _words(text: str) -> list[str]:
    """Every word of a text, none left out: «no» and «con» count."""
    return [w for w in tokens(text.replace("|", " ")) if w[0].isalnum()]


def _at(there: Sequence[str], said: Sequence[str]) -> bool:
    return any(list(there[i : i + len(said)]) == list(said) for i in range(len(there)))


#: Everything that two ways of writing a sentence may differ in and still say the same, besides
#: capitals, accents, «|», emoji and the punctuation of `_DROPPED`: (what, one way, the other).
#: Anything else is a difference: in doubt, the owner is told. So is « · » for a comma, a full stop
#: or a space of theirs.
ACCEPTED: tuple[tuple[str, str, str], ...] = (
    ("the dot of a line break", "Pan de leche\nCafé", "Pan de leche · Café"),
    ("the space before a measure", "1 kg", "1kg"),
    ("the space before «mil»", "15 mil", "15mil"),
    ("the spaces of the dash of a range", "10 - 15", "10-15"),
    ("the spaces of «2 x 1»", "2 x 1", "2x1"),
    ("the space before «%»", "20 %", "20%"),
    ("the space after a currency sign", "$ 22.000", "$22.000"),
    ("a currency sign after its only figure", "22.000$", "$22.000"),
    ("the space after «Bs»", "Bs. 120", "Bs.120"),
    ("«Bs» after its only figure", "120 Bs", "Bs. 120"),
    ("«a. m.» and «am»", "8 a. m.", "8am"),
    ("the sign of a number", "N.º 5", "Nº 5"),
)
#: and, one way only, a currency sign added to an amount that had none (`_prints`)

#: «N.º», «No.» and «Nº» before a figure, which are no «no»
_NUMBER_SIGN = re.compile(r"(?:№|\b[Nn]\.? ?[º°]\.?|\bNo\.)\s*(?=\d)")
#: «a. m.» and «a.m.», with the full stop of a sentence that they also close, or without it
_HALF_DAY_END = re.compile(r"(?<![^\W\d_])([apAP])\. ?[mM]\.(?=\s+[A-ZÁÉÍÓÚÑ¿¡]|\s*$)")
_HALF_DAY = re.compile(r"(?<![^\W\d_])([ap])\. ?m\b\.?", re.IGNORECASE)
#: the measures that may be written joined to their figure («1 kg», «1kg»)
_UNITS = "kg|g|gr|mg|l|lt|ml|cl|km|m|cm|mm|oz|lb|h|min|k"
#: What is written apart and is one figure with its neighbour: «2 x 1», a measure, «mil», «millón»,
#: «millones», «a. m.», «p. m.», its signs (`_signed`) and a range with any dash
_TIMES = re.compile(r"(?<=\d) ?[x×] ?(?=\d)")
_MEASURE = re.compile(rf"(?<=\d) (?:\x01 )?(?=(?:mil|millon|millones|am|pm|{_UNITS})\b)")
_PERCENT = re.compile(r"(?<=\d) (?=%)")
#: the dash of a range, with a space on both sides or on neither
_RANGE = re.compile(rf"(\d(?:[%°]|am|pm|mil|{_UNITS})?)( ?)[-‐‑‒–—―−]\2(?=(?:bs|(?:us)?[$€£¥])?\d)")
#: any other dash between spaces is a break
_DASH = re.compile(r" [-‐‑‒–—―−]+ ")
#: a currency sign written apart from any figure
_LONE_SIGN = re.compile(r"""([(¡¿"«]*)((?:us)?[$€£¥]|bs\.?)([.,;:!?)»"]*)""")
#: one number: the only figure that a sign after it goes before («22.000 $»)
_NUMBER = r"\d[\d.,]*(?:mil|millon|millones)?"
#: a figure with its measure: a sign after it is not its own («1 kg $ 22.000»)
_MEASURED = rf"{_NUMBER}(?:%|{_UNITS}|am|pm)"
#: where the reach of a «no» ends: a mark that closes a sentence or a colon (not that of «10:30»,
#: which is inside its figure), a line break, and a dash between spaces or an emoji
_LINE, _BREAK = "\x01", "\x02"
_ENDS = f".!?:{_LINE}{_BREAK}"
#: what turns «No abrimos» into «No, abrimos»
_MARKS = ".,;:!?"
#: «🙅» with its skin tone or gender is the same sign
_GESTURE = re.compile("(🙅)[\U0001f3fb-\U0001f3ff]?(?:\u200d[♀♂])?\ufe0f?")
#: a quote or a prime, and the two ways each is written after a figure; several may go together
_QUOTE = re.compile("''|′′|[\"“”″'‘’′]")
_QUOTES = re.compile(f"(?:{_QUOTE.pattern})+")
_DOUBLE = frozenset(["''", "′′", '"', "“", "”", "″"])
_INCHES, _FEET = "\x03", "\x04"
#: The only characters, besides spaces, that are not compared: the punctuation of a sentence and
#: its quotes. Every other one that is no letter nor figure has to be there («#», «/», «+», «*»,
#: brackets, currency signs…).
_DROPPED = frozenset(""".,;:!?¡¿…«»"'“”‘’""") | {_LINE, _BREAK}
#: what goes around a figure without being of it; «.5» and «,5» keep their mark
_BEFORE_FIGURE = re.compile(r"""(?:[¡¿«»"'“”‘’!?;:]|[.,](?!\d))*""")
_AFTER_FIGURE = re.compile(r"""[.,;:!?¡¿…«»"'“”‘’]*$""")


def _signed(plain: str) -> str:
    """Each sign before its figure, when there is a figure on one side of it only: between two
    figures it stays where it is written."""
    plain = re.sub(r"(?<![^\W\d_])bs\.?(?=\d)", "bs", plain)
    plain = re.sub(r"(?<![\w.,])(\d[\d.,]*)bs\b", r"bs\1", plain)
    runs = plain.split()
    at = 0
    while at < len(runs):
        found = _LONE_SIGN.fullmatch(runs[at])
        if found:
            lead, sign, trail = found[1], found[2].removesuffix("."), found[3]
            left = runs[at - 1] if at else ""
            right = runs[at + 1] if at + 1 < len(runs) else ""
            before = (
                bool(re.search(r"\d", left))
                and left[-1] not in ".,;:!?"
                and not re.fullmatch(_MEASURED, left)
            )
            after = bool(re.match(r"[-+]?\d", right)) and not trail
            if after and not before:
                runs[at : at + 2] = [lead + sign + right]
            elif before and not after and not lead:
                number = re.fullmatch(rf"""([(¡¿"«]*)({_NUMBER})""", left)
                if number:
                    joined = number[1] + sign + number[2]
                    runs[at - 1 : at + 1] = [joined, trail] if trail else [joined]
        at += 1
    return " ".join(runs)


def _measures(text: str) -> str:
    """A quote or a prime right after a figure is its measure («12"», «5'») and is compared,
    unless it closes a quote of its kind that was opened before («"Combo 12"»)."""
    opened: set[bool] = set()

    def read(found: re.Match[str]) -> str:
        marks = _QUOTE.findall(found[0])
        before = text[: found.start()][-1:]
        after = text[found.end() : found.end() + 1]
        for i, mark in enumerate(marks):
            double = mark in _DOUBLE
            # only the last of several closes a quote: in «12''"» the first is a measure
            if i == len(marks) - 1 and double in opened and before.strip():
                opened.discard(double)
            elif before.isdigit():
                marks[i] = _INCHES if double else _FEET
            elif not before.isalnum() and after.strip() and mark not in ("′", "″", "′′"):
                opened.add(double)
        return "".join(marks)

    return _QUOTES.sub(read, text)


def _picture(char: str) -> str:
    """An emoji parts what is around it, and is not compared, unless it denies."""
    if char in _DENYING:
        return f" {char} "
    code, kind = ord(char), unicodedata.category(char)
    if kind == "Cf" or char in "\ufe0f\u20e3":  # what is not seen
        return ""
    emoji = (kind == "So" and code >= 0x2190) or (kind == "Sk" and code >= 0x1F000)
    return f" {_BREAK} " if emoji else char


def _printed(text: str) -> tuple[list[str], set[int], dict[int, set[str]], set[int]]:
    """What a text says, piece by piece: its words, its figures (the whole run without spaces that
    has a digit) and every other character not in `_DROPPED`; before which of them the reach of a
    «no» ends, before which there are marks or a line break, and before which a sentence or a line
    ends."""
    # «|» parts the two lines of a title, not two sentences
    text = _NUMBER_SIGN.sub("nro ", with_its_dots(re.sub(r"\s*\|\s*", " ", text)))
    text = _HALF_DAY.sub(r"\1m", _HALF_DAY_END.sub(r"\1m.", text))
    text = "".join(map(_picture, _GESTURE.sub(r"\1", _measures(text))))
    plain = f" {_LINE} ".join(map(normalise, re.split(r"[\r\n]+", text)))
    plain = _PERCENT.sub("", _MEASURE.sub("", _TIMES.sub("x", plain)))
    plain = _DASH.sub(f" {_BREAK} ", _RANGE.sub(r"\1-", _signed(plain)))
    words: list[str] = []
    ends: set[int] = set()
    marks: dict[int, set[str]] = {}
    stops: set[int] = set()
    for run in plain.split():
        if any(c.isdigit() for c in run):
            lead = _BEFORE_FIGURE.match(run)[0]
            trail = _AFTER_FIGURE.search(run[len(lead) :])[0]
            figure = run[len(lead) : len(run) - len(trail)]
            if re.fullmatch(rf"{_NUMBER}[$€£¥]", figure):  # the sign always before its figure
                figure = figure[-1] + figure[:-1]
            found = [*lead, figure, *trail]
        else:
            found = re.findall(r"[^\W\d_]+|.", run)
        for token in found:
            if token == DOT:  # it is compared, and parts what is on each side as a full stop does
                stops.add(len(words))
                words.append(token)
                ends.add(len(words))
                continue
            if token not in _DROPPED:
                words.append(token)
                continue
            if token in _ENDS:
                ends.add(len(words))
            if token in _MARKS or token == _LINE:
                marks.setdefault(len(words), set()).add(token)
            if token in _ENDS and token not in (":", _BREAK):
                stops.add(len(words))
    return words, ends, marks, stops


def _prints(there: str, said: str) -> bool:
    """A currency sign may be added to an amount that had none; nothing else changes."""
    added = re.fullmatch(r"(?:(?:us)?[$€£¥]|bs)(\d.*)", there)
    amount = re.fullmatch(r"\d[\d.,-]*(?:mil|millon|millones)?", said)
    return there == said or bool(added and amount) and added[1] == said


def _parted_alike(one: Set[str], other: Set[str]) -> bool:
    """Whether two texts have a mark in the same place, or neither has. A line break that nobody
    knows how to join is as any of them: the owner chose which."""
    return {_LINE} in (one, other) or bool(one - {_LINE}) == bool(other - {_LINE})


def says_whole(sentence: str, texts: Iterable[str]) -> bool:
    """Whether one of `texts` has what a sentence says (`_printed`), together and in order, written
    as it is or as `ACCEPTED` allows, and with no «no» more or less: «No abrimos hoy» does not say
    «Abrimos hoy». The exam of the layer counts the same (`is_whole`)."""
    said, _, cut, _ = _printed(sentence.replace("|", "\n"))
    denials = (NEGATIONS - {"sin"}) | _DENYING
    if any(
        map(is_in_doubt, sentences_in(sentence))
    ):  # only the owner writes it on one line, with the dot too
        texts = [form for text in texts for form in (text, text.replace(f" {DOT} ", "\n"))]
    for text in texts:
        there, ends, marks, stops = _printed(text)
        for at in range(len(there) - len(said) + 1):
            if not all(map(_prints, there[at : at + len(said)], said)):
                continue
            begin = max((i for i in ends if i <= at), default=0)
            before = there[begin:at]
            if denials.intersection(before) or before[-1:] == ["sin"]:
                continue
            # «Domicilio ❌»; in «❌ Gluten ❌ Lactosa» the second one is of what follows it
            last = at + len(said)
            if there[last : last + 1] and there[last] in _DENYING and last not in stops:
                if last + 1 == len(there) or last + 1 in stops | marks.keys():
                    continue
            # «No, abrimos hoy» is not «No abrimos hoy»
            if not any(
                not _parted_alike(cut.get(i + 1, set()), marks.get(at + i + 1, set()))
                for i in range(len(said) - 1)
                if said[i] in denials
            ):
                return True
    return False


#: an answer that takes back what goes before it
_NO = frozenset("no nunca jamas tampoco nada ninguna ninguno falso mentira".split())
#: what does it in the same sentence: «Con trazas de nuez: falso»
_NOT_SO = re.compile(r"\b(?:fals[oa]|mentira|ya no|no es (?:cierto|verdad))\b")


def is_told(entry: Mapping[str, Any], texts: Iterable[str]) -> bool:
    """Whether some texts have what the owner reads that is missing (`style_notices`): the whole
    sentence, or of a scene with something else, when the code knows which part is not the scene,
    all of that part («Con trazas de nuez»), when nothing beside it denies it (`_affirms`). Of one
    whose clauses the two models read apart (`Group.apart`), what both say is for the customer and
    then all the rest of it, wherever each one is."""
    texts, text = list(texts), str(entry["text"])
    if not text:
        return False
    if each := entry.get("each"):  # an offer and what goes with it
        return all(is_told({"text": one}, texts) for one in each)
    fact, rest = str(entry.get("mixed") or ""), entry.get("rest") or ()
    if rest and all(any(_affirms(one, said) for said in texts) for one in rest):
        if entry.get("image") or _affirmed_in(str(entry["agreed"]), texts):
            return True
    return any(
        (says_whole(text, [said]) and not _taken_back(text, said))
        or (bool(fact) and bool(_affirms(fact, said)))
        for said in texts
    )


def _taken_back(text: str, said: str) -> bool:
    """Whether every sentence that has another one whole only asks it or then denies it:
    «¿Contienen maní? No», «Contienen maní: falso»."""
    there = sentences_in(said)
    has = [i for i, one in enumerate(there) if says_whole(text, [one])]
    return bool(has) and all(
        "?" in there[i]
        or any(map(_answers_no, there[i + 1 : i + 2]))
        or all(_NOT_SO.search(" · ".join(x)) or _answers_no(x[1]) for x in _beside(text, there[i]))
        for i in has
    )


def _beside(text: str, sentence: str) -> list[tuple[str, str]]:
    """What a sentence has before and after another text, each time that it has it word for word;
    all of it, when it is written in another way that `ACCEPTED` allows."""
    said, there = [t for t in tokens(text) if t != "."], tokens(sentence)
    found = [at for at in range(len(there)) if there[at : at + len(said)] == said]
    return [(" ".join(there[:at]), " ".join(there[at + len(said) :])) for at in found] or [
        (sentence, "")
    ]


def _answers_no(sentence: str) -> bool:
    words = _words(sentence)
    return len(words) <= 3 and bool(_NO.intersection(words[:1]))


def not_told(entry: Mapping[str, Any], texts: Iterable[str]) -> dict[str, Any] | None:
    """An entry of what the owner typed as an image leaves it: None when its texts have it, and
    with `image`, the sentence there that has the part of it that both models agree on. Of several
    sentences that are told together (`each`), only the ones that are not there."""
    texts = list(texts)
    if each := entry.get("each"):
        left = [one for one in each if not is_told({"text": one}, texts)]
        return told_together(entry, left) if left else None
    one = {key: value for key, value in entry.items() if key != "image"}
    if is_told(one, texts):
        return None
    said = _affirmed_in(str(one["agreed"]), texts) if one.get("rest") else ""
    return one | ({"image": said} if said else {})


#: a number or a month in letters, that may be a figure of the owner's; «un» only for «1»
_SPOKEN = re.compile(
    r"\b(?:cero|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince"
    r"|dieci\w+|veint\w+|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|cien\w*|mil"
    r"|mitad|medi[oa]s?|docenas?|doble|triple|primer[oa]?|segund[oa]|tercer[oa]?|enero|febrero"
    r"|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre)\b"
)
_FIGURES = re.compile(r"\d+(?:[.,\s-]+\d+)*")


def _lacks_a_figure(said: str, there: str, spoken: Set[str]) -> bool:
    """Whether a figure of theirs is surely not in the texts: not in another shape («1.500»,
    «1500»), at another clock («18:00», «6 p. m.») nor in letters, but for what they wrote so
    themselves (`spoken`)."""
    texts = normalise(there)
    if set(_SPOKEN.findall(texts)) - spoken:
        return False
    printed = {int(one) for one in re.findall(r"\d+", there)}
    printed |= {0} | {hour % 12 for hour in printed if 12 < hour < 24}
    if re.search(r"\bun[oa]?\b", texts):
        printed.add(1)
    digits = re.sub(r"\D", "", there)
    figures = {
        int(one)
        for run in _FIGURES.findall(said)
        if re.sub(r"\D", "", run) not in digits
        for one in re.findall(r"\d+", run)
    }
    return any(n not in printed and not (12 < n < 24 and n % 12 in printed) for n in figures)


def as_known(
    entry: Mapping[str, Any],
    texts: Iterable[str],
    subject: Collection[str] = (),
    *,
    ours: bool = True,
) -> dict[str, Any]:
    """An entry of what an image leaves out (`not_told`) with `maybe` when nobody knows it for
    sure: another writer may have said it in other words, and `not_told` only knows the owner's. It
    is sure when a figure of theirs is not there, or no word that says something of a warning, an
    offer, an order to us or a sentence that no model read, but those of its `subject`. With the
    style, a warning is whole or not there at all, and of anything else our texts only say what its
    words prove; not once the owner writes them (`ours`). `days` is of a piece that never was to
    have the style."""
    one = {key: value for key, value in entry.items() if key != "maybe"}
    proven = ours and not entry.get("todays")
    warns = entry.get("warning") or entry.get("product")
    if not entry["text"] or entry.get("days") or (warns and proven):
        return one
    said, there = str(entry["text"]), " ".join(texts)
    if entry.get("rest"):  # what both models say is for the customer or, once it is there, the rest
        said = " ".join(entry["rest"]) if entry.get("image") else str(entry["agreed"])
    said = str(entry.get("mixed") or "") or said
    # of a scene with something else that nobody knows how to part, it may be of the scene
    spoken = set(_SPOKEN.findall(normalise(str(entry["text"]))))
    theirs = entry.get("mixed") != "" or entry.get("image")
    if theirs and _lacks_a_figure(said, there, spoken):
        return one
    beside = stated_words(" ".join(subject))
    known = proven or warns or entry.get("unread") or entry.get("for_us") or offers_in(said)
    if known and not (stated_words(said) - beside) & stated_words(there):
        return one
    return one | {"maybe": True}


def told_together(entry: Mapping[str, Any], each: Sequence[str]) -> dict[str, Any]:
    """An entry that quotes some sentences of theirs one after another; a plain one of only one."""
    more = {key: value for key, value in entry.items() if key not in ("text", "each")}
    if len(each) == 1:
        return {"text": each[0], **more}
    return {"text": " ".join(map(_drawn, each)), "each": list(each), **more}


def _affirmed_in(fact: str, texts: Iterable[str]) -> str:
    """The sentence of some texts that has a fact (`_affirms`); "" without one."""
    return next((said for text in texts if (said := _affirms(fact, text))), "")


def _affirms(fact: str, text: str) -> str:
    """The sentence of a text that has a fact whole, with nothing in it that asks, denies or limits,
    nor a next one that answers no; "" without one. In doubt there is none: the notice stays."""
    there = sentences_in(text)
    for i, one in enumerate(there):
        if not says_whole(fact, [one]) or "?" in one or any(map(_answers_no, there[i + 1 : i + 2])):
            continue
        around = [" · ".join(x) for x in _beside(fact, one)]
        if not any(limits(x) or _NOT_SO.search(x) for x in around):
            return one
    return ""


def _same(text: str) -> str:
    """A text without what may change in it: its first capital, its spaces, its final full stop."""
    text = " ".join(text.replace("|", " ").split()).removesuffix(".")
    return text[:1].casefold() + text[1:]


def _drawn(text: str) -> str:
    text = text[:1].upper() + text[1:]
    return text if text[-1:] in '.!?…:;)»”"' else f"{text}."


@dataclass(frozen=True)
class Group:
    """Units that go together, by the worst that either model says of them."""

    parts: tuple[str, ...]
    typed: bool
    #: both models say, of each unit, that a customer may read it
    readable: bool
    #: either says that it is advice or a warning
    copied: bool
    warns: bool
    used: bool
    #: the words that both models gave: of its subject, or of what the owner asks to say
    subject: frozenset[str] = frozenset()
    says: tuple[str, ...] = ()
    #: False: a model may have written it, or it is of a product that may be another one
    sure: bool = True
    #: both models say that it only describes the image; its theme, in words of both, is in `says`
    scene: bool = False
    #: both say the same of it, that it describes the image or is an order to us: with nothing in it
    #: that a customer should know, it is left out of the piece without a word
    for_us: bool = False
    #: a scene and something else in one sentence, as its clauses or the two models read it, that
    #: nobody knows how to part
    mixed: bool = False
    #: what is not the scene in such a sentence, in the owner's words, when the code knows
    facts: tuple[str, ...] = ()
    #: both say that it is an order to us
    order: bool = False
    #: it was in the middle of a sentence of the scene, so it has no capital of its own
    from_the_middle: bool = False
    #: its parts that no label says a customer may read: a scene, an order to us or something of
    #: the business's own
    ours: tuple[str, ...] = ()
    #: those of `ours` that some label says are an order or a scene, and not something private
    asked_of_us: tuple[str, ...] = ()
    #: every label says that it is private
    private: bool = False
    #: some label of some clause of it says that it is private
    some_private: bool = False
    #: the two labels of one of its clauses are «privado» and «advertencia», and no other
    warns_or_private: bool = False
    #: its parts that are a warning for one label and an order to us or something private for
    #: another: only the owner knows. For the rest of the piece they are warnings, and one that is
    #: private for the other label is one that nobody can print (`warns_or_private`)
    perhaps: tuple[str, ...] = ()
    #: one of its parts -> the clause of it that warns, when the rest is private: it is all that the
    #: owner is told to publish
    quotes: Mapping[str, str] = field(default_factory=dict)
    #: a part whose clauses the two models read differently -> the ones that both say are for the
    #: customer, and the others but the scene. The whole sentence is quoted all the same
    apart: Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]] = field(default_factory=dict)
    #: nothing of it is printed, and both models say that a part of it is for the customer and that
    #: the rest only describes the scene
    held: bool = False

    def is_an_instruction(self, part: str) -> bool:
        """Whether a part that is quoted whole is an order or a scene, or private, for every label,
        with a «no» or about the photo itself: it may well be for nobody but us, and goes in its own
        notice. The words that an order asks to write are for the customer."""
        ours = part in self.asked_of_us and part not in self.says
        return ours and (_denies(part) or is_of_the_photo(part))

    @property
    def in_doubt(self) -> bool:
        """Whether nobody knows how its lines go on one (`style_line_breaks`)."""
        return any(map(is_in_doubt, self.parts))

    @property
    def unplaced(self) -> bool:
        """Whether it is a warning typed for this piece that nobody can print, for how it is
        written, or because one model says that it is private: the piece keeps the style without it,
        the owner is told, and beside it only goes what is in a closed list (`_Rules.claiming`),
        whatever their other sentences say."""
        hidden = self.mixed or self.in_doubt or self.warns_or_private
        return self.typed and self.warns and not self.readable and hidden

    @property
    def of_another(self) -> bool:
        """Whether it is of the description of a product that may not be the one of the piece."""
        return not self.typed and not self.sure

    @property
    def warned_words(self) -> Set[str]:
        """The words of a warning, without those of the scene that it is written with."""
        parts = (next((f for f in self.facts if f in part), part) for part in self.parts)
        return stated_words(" ".join(parts))

    @property
    def cuts(self) -> bool:
        """Whether it is an order to us that asks for words with something for the customer, an
        offer or a warning, and says something else too («Una foto de los conos, y que diga que los
        jueves hay 2x1»): those words are a part of what the owner wrote, and the thing that they
        are said of may be in the rest. One that only asks to write them is not (`_ASKING`)."""
        if not (self.typed and self.order and any(map(says_more, self.says))):
            return False
        rest = " ".join(_words(self.text))
        for said in self.says:
            rest = rest.replace(" ".join(_words(said)), " ", 1)
        return not all(map(_ASKING.fullmatch, rest.split()))

    @property
    def tells(self) -> bool:
        """Whether it can go on the piece as it is."""
        return self.readable and (self.sure or self.warns)

    @property
    def text(self) -> str:
        return " ".join(map(_drawn, self.parts))


@dataclass(frozen=True)
class Reading:
    """What the two labels let the piece say."""

    groups: tuple[Group, ...] = ()
    #: words that are not only the owner's: the product's name, the trade
    known: frozenset[str] = frozenset()
    #: a label is missing: nothing the owner wrote is printed
    unread: bool = False

    # -- what our own texts may be proven with

    def said(self, *, typed: bool, copies: bool = False) -> str:
        """What the owner wrote that our texts may say in part, by the usual proofs. With
        `copies`, also what may only be copied."""
        out: list[str] = []
        for group in self.groups:
            if group.typed is not typed:
                continue
            if group.tells and (copies or not group.copied):
                out += group.parts
            if group.sure:
                out += group.says
        return " ".join([*map(_drawn, out[:-1]), *out[-1:]])

    # -- the copy

    def can_print_the_description(self) -> bool:
        return all(g.readable for g in self.groups if not g.typed)

    def refusal(self, *, needs: bool = True) -> str | None:
        """Why today's design has to tell what the owner typed, whatever the texts say. `needs`
        false: the piece already says something without their words."""
        mine = [g for g in self.groups if g.typed]
        if not mine:
            return None
        if self.unread:
            return UNREAD
        if any(g.warns and not g.readable and not g.unplaced for g in mine):
            return _WARNS
        # today's writer reads all of it: never what a model says is private
        if any(g.cuts for g in mine) and not any(g.some_private for g in mine):
            return CUT_FROM_AN_ORDER
        told = any(g.readable or g.says or (g.scene and not g.in_doubt) for g in mine)
        if why := self.unplaced():
            told = bool(self.themes())
        if told or not needs:
            return None
        return why or (IN_LINES if any(g.in_doubt for g in mine) else NOTHING)

    def unplaced(self) -> str | None:
        """Why a warning typed for this piece cannot be printed."""
        found = [g for g in self.groups if g.unplaced]
        if not found:
            return None
        if all(g.warns_or_private for g in found):  # nothing says that a scene is written with it
            return _WARNS
        return IN_LINES if any(g.in_doubt for g in found) else MIXED

    def themes(self) -> list[str]:
        """The only words of the owner's, with no product, that may be the title of a piece without
        a warning that they typed (`unplaced`): the theme of a scene. Not one with the words of that
        warning nor one that denies."""
        about = {w for g in self.groups if g.unplaced for w in g.warned_words}
        return [x for x in self.subjects() if not (about & stated_words(x) or name_denies(x))]

    def in_its_place(self, title: str) -> str:
        """The thing that an order about the photo is of, when a title names it with where the photo
        has it («Un gato dormido encima de un libro»); "" for any other title, for the words of a
        sentence for the customer, and when the owner's say more after it."""
        name = _bare(without_its_place(title))
        if not name or any(g.readable and _at(_words(g.text), _words(title)) for g in self.groups):
            return ""
        orders = (
            thing_shown(g.text, x) for g in self.groups if g.typed and g.order for x in g.says
        )
        return without_its_place(title) if name in map(_bare, orders) else ""

    def subject(self) -> str:
        """What the first scene that the owner describes is of; "" without one."""
        return next(iter(self.subjects()), "")

    def subjects(self) -> list[str]:
        """What a title may say of the scenes that the owner describes (`_themes`), in order. Of
        one that a model may have written, only the thing: «Collar» of «Collar de oro»."""
        scenes = [(g.sure, _themes(x)) for g in self.groups if g.typed and g.scene for x in g.says]
        proven = [name for sure, names in scenes if sure for name in names]
        return [*proven, *(names[-1] for sure, names in scenes if not sure and names)]

    # -- what the piece leaves out

    def tells_nothing(self, texts: Iterable[str] | None = None) -> bool:
        """Whether all that the owner typed for the customer is in the sentence of a scene and the
        piece does not have it. Without `texts`, whether no text may say it. False when a warning of
        theirs is lost, alone or with something else: today's design may print half of it, and here
        it is left out whole and told; so is one of allergens or safety that both models label as
        for the customer (`_CAUTION`). False with something private in what they typed, even for one
        model only: today's design would read it, and here it is known not to be printed."""
        mine = [g for g in self.groups if g.typed]
        theirs = any(g.some_private or (g.ours and not g.for_us) for g in mine)
        if self.unread or self.unplaced() or theirs:
            return False
        missing = self.unsaid(texts or ())
        if any(_CAUTION.search(" ".join(tokens(self.groups[i].text))) for i in missing):
            return False
        lost = [g for i, g in enumerate(self.groups) if i in missing and g.held]
        return bool(lost) and not any(g.readable for g in mine if g not in lost)

    def left_out(self, texts: Iterable[str]) -> list[int]:
        """The groups of what the owner typed that the piece does not say (`unsaid`)."""
        return list(self.unsaid(texts))

    def unsaid(self, texts: Iterable[str]) -> dict[int, tuple[str, ...]]:
        """The groups of what the owner typed that the piece does not say and that they have to
        know of, each with what to quote: the sentences that are not whole in one of `texts`
        (`says_whole`), or only the words that an order asks to print, when it tells nothing else;
        of one about the photo, a title that names the thing is enough (`in_its_place`).
        An order or a scene, as both models say, that asks for no words and tells a customer
        nothing is left out in silence. Of one that a model may have written, only what does
        tell."""
        texts = list(texts)
        out: dict[str, tuple[int, tuple[str, ...]]] = {}
        for i, g in enumerate(self.groups):
            if not g.typed:
                continue
            asked = () if g.scene else g.says
            named = [x for x in asked if _bare(thing_shown(g.text, x)) in map(_bare, texts)]
            quote = tuple(x for x in asked if x not in named and not says_whole(x, texts))
            whole = tuple(part for part in g.parts if not says_whole(part, texts))
            if not (quote or whole):
                continue
            rest = g.text
            for said in asked:  # what else does it tell?
                rest = re.sub(re.escape(said), " ", rest, flags=re.IGNORECASE)
            if g.warns or (g.sure and not g.for_us) or says_more(rest):
                quote = whole or quote
            denied = tuple(part for part in whole if part in g.asked_of_us and _denies(part))
            if denied and not all(_are_all_of(asked, part) for part in denied):
                quote = whole
            if quote:
                out.setdefault(_same(g.text), (i, quote))
        return dict(out.values())

    def denied(self, texts: Iterable[str]) -> list[tuple[Group, str]]:
        """What `unsaid` quotes of the sentences for us with a «no» (`_denies`): whatever the
        models and our lists read in them, none is left out in silence."""

        def told(g: Group, part: str) -> bool:
            return _denies(part) and g.is_an_instruction(part)

        return [
            (g, part)
            for i, quoted in self.unsaid(texts).items()
            for g in [self.groups[i]]
            for part in quoted
            if told(g, part) or (part in g.says and any(told(g, one) for one in g.asked_of_us))
        ]

    def keeps_back(self, texts: Iterable[str]) -> bool:
        """Whether something that the owner typed for the customer, as some label says, is not in
        the piece, or anything else that they are told of (`unsaid`) but is not private."""
        some = ((self.groups[i], parts) for i, parts in self.unsaid(texts).items())
        return any(g.for_us or any(part not in g.ours for part in parts) for g, parts in some)

    def in_a_row(self, missing: Collection[int]) -> list[tuple[int, int]]:
        """Each two sentences that the owner typed for the customer one right after the other: what
        is between them and only for us, as every label says, does not part them, but when it is one
        of those that they are told of (`missing`, of `unsaid`). An instruction about the photo is
        never one."""
        return list(
            pairwise(
                i
                for i, g in enumerate(self.groups)
                if g.typed
                and not all(map(asks_for_the_photo, g.parts))
                and ((i in missing and g.for_us) or any(part not in g.ours for part in g.parts))
            )
        )

    def copied_in(self, text: str) -> tuple[int, ...]:
        """The groups that a text is, whole, word for word and in the owner's order; () when it
        has anything else."""
        said = _same(text)

        def rest(before: str, begin: int) -> tuple[int, ...]:
            for i in range(begin, len(self.groups)):
                if not self.groups[i].tells:
                    continue
                whole = f"{before} {self.groups[i].text}".strip()
                if _same(whole) == said:
                    return (i,)
                if said.startswith(_same(f"{whole}.")):  # with its full stop: more has to follow
                    if after := rest(whole, i + 1):
                        return (i, *after)
            return ()

        return rest("", 0) if said else ()

    def warned(self) -> str:
        """The warnings that the owner typed, whole, as the piece has to have them; "" without
        any."""
        must = (g.text for g in self.groups if g.readable and g.warns and g.typed)
        return " ".join(dict.fromkeys(must))

    def _told(self, texts: Iterable[str]) -> set[str]:
        """What the owner wrote that is whole in the texts. The same sentence twice is one."""
        return {_same(self.groups[i].text) for text in texts for i in self.copied_in(text)}

    def warnings_in(self, text: str) -> list[str]:
        """The warnings that a text has whole, as the owner wrote them."""
        return [self.groups[i].text for i in self.copied_in(text) if self.groups[i].warns]

    def is_copy(self, text: str) -> bool:
        """Whether a text is the owner's own, with an advice or a warning in it."""
        return any(self.groups[i].copied for i in self.copied_in(text))

    def is_warning(self, text: str) -> bool:
        """Whether a text is warnings of the owner's and nothing else."""
        which = self.copied_in(text)
        return bool(which) and all(self.groups[i].warns for i in which)

    def to_copy(self, texts: Iterable[str]) -> list[str]:
        """The advice that the piece uses and the warnings that the owner typed, in their order,
        and then the warnings alone, for a piece where all of it does not fit. Empty when the texts
        already say them. A warning of the product is not among them, whatever the writer marks:
        `warnings_beside` says which the texts need."""
        told = self._told(texts)
        must = [g for g in self.groups if g.readable and g.warns and g.typed]
        used = [
            g
            for g in self.groups
            if g.used and (g.typed or not g.warns) and not asks_for_the_photo(g.text)
        ]
        want = [g for g in self.groups if g.tells and g.copied and (g in used or g in must)]
        if self.unplaced():  # beside that one, no advice
            want = must
        if all(_same(g.text) in told for g in want):
            return []
        out = [" ".join(dict.fromkeys(g.text for g in some)) for some in (want, must) if some]
        return list(dict.fromkeys(out))

    def leaves_out_a_warning(self, texts: Iterable[str]) -> bool:
        """Whether a warning that the owner typed for this piece, and can go on it, is not whole
        in it."""
        told = self._told(texts)
        mine = (g for g in self.groups if g.typed and g.warns and not g.unplaced)
        return any(_same(g.text) not in told for g in mine)

    def lacks_a_warning(self, texts: Iterable[str], *, that_fits: bool = False) -> bool:
        """Whether some warning, of the product or typed for this piece, is not whole in it.
        `that_fits`: besides those that nobody can print (`Group.unplaced`)."""
        told = self._told(texts)
        some = (g for g in self.groups if g.warns and not (that_fits and g.unplaced))
        return any(_same(g.text) not in told for g in some)

    def product_warnings_missing(self, texts: Iterable[str]) -> list[str]:
        """The sentences of each warning of the product that are not whole in one of `texts`, each
        once: the owner did not type them for this piece, so `unsaid` has none of them."""
        texts = list(texts)
        parts = (part for g in self.groups if g.warns and not g.typed for part in g.parts)
        return [part for part in dict.fromkeys(parts) if not says_whole(part, texts)]

    def described_beside_no_warning(self, texts: Iterable[str]) -> list[str]:
        """The sentences of the product's description that are not whole in one of `texts`, when a
        warning typed for this piece is not on it (`unplaced`): none of them is printed then."""
        if not self.unplaced():
            return []
        texts = list(texts)
        mine = (g for g in self.groups if not g.typed and g.tells and not g.warns)
        parts = (part for g in mine for part in g.parts)
        return [part for part in dict.fromkeys(parts) if not says_whole(part, texts)]

    def of_the_product_in_doubt(self, texts: Iterable[str]) -> list[str]:
        """The sentences of the product's description that nobody knows how to write on one line
        and no text has: the owner reads which. Those that may be a warning are in
        `product_warnings_missing`."""
        texts = list(texts)
        mine = (g for g in self.groups if not g.typed and g.sure and not g.warns)
        parts = (part for g in mine for part in g.parts if is_in_doubt(part))
        return [part for part in dict.fromkeys(parts) if not says_whole(part, texts)]

    @property
    def warns_of_the_product(self) -> bool:
        return any(g.warns and not g.typed for g in self.groups)

    def warnings_beside(
        self, texts: Iterable[str], piece: Iterable[str], claiming: Collection[str] = ()
    ) -> tuple[int, ...]:
        """The groups of the product's warnings that some texts need beside them: all of them
        beside one that is `claiming`, and those whose words it uses beside any other. One that is
        copied may need another («trazas de nuez», «trazas de soya»)."""
        texts = list(texts)
        told, said = self._told(piece), {w for text in texts for w in stated_words(text)}
        every = any(text in claiming for text in texts)
        out: set[int] = set()
        while True:
            more = {
                i
                for i, g in enumerate(self.groups)
                if i not in out and g.warns and not g.typed and _same(g.text) not in told
                if every or said & stated_words(g.text)
            }
            if not more:
                return tuple(sorted(out))
            out |= more
            said |= {w for i in more for w in stated_words(self.groups[i].text)}

    def copy_of(self, which: Iterable[int]) -> str | None:
        """Some groups as the owner wrote them; None when a customer may not read one."""
        groups = [self.groups[i] for i in sorted(set(which))]
        if not all(g.readable for g in groups):
            return None
        return " ".join(dict.fromkeys(g.text for g in groups))

    def described(self) -> str | None:
        """The whole description of the product; None when a customer may not read some of it, or
        nobody knows which product it is."""
        if any(g.of_another for g in self.groups):
            return None
        return self.copy_of(i for i, g in enumerate(self.groups) if not g.typed)

    # -- our own texts

    def problems(
        self, texts: Mapping[str, str], shown: str = "", claiming: Collection[str] = ()
    ) -> dict[str, str]:
        """Each text of a piece, by its slot, that uses words of what may not be said freely: why
        it cannot stay, or "" when it copies it or names it beside the copy. `shown`: what the
        piece is about whatever the owner wrote («Nuestro horario»). `claiming`: the texts that say
        something of the product."""
        told, out = self._told(texts.values()), {}
        free = self.known | stated_words(shown)
        for group in self.groups:
            if group.readable and not group.copied and not group.of_another:
                free |= stated_words(group.text)
            if group.scene:  # its subject is a theme: any text may name some of it
                free |= {w for x in group.says for w in stated_words(x)}
        asked = [x for g in self.groups for x in g.says if not g.scene]
        shown_as = {x: _bare(thing_shown(g.text, x)) for g in self.groups for x in g.says}
        for slot, text in texts.items():
            # the order, and not its words
            if not self.is_copy(text) and _to_write(text.replace("|", " ")) is not None:
                out[slot] = ONLY_FOR_US
                continue
            # first of all: a warning's words are of nobody else, whoever has them too
            every, said = text in claiming, stated_words(text)
            warned = [g for g in self.groups if g.warns and _same(g.text) not in told]
            if self.is_warning(text):  # another one of theirs does not leave out this one
                warned = [g for g in warned if not g.unplaced]
            if any(
                said & g.warned_words or (every and (not g.typed or g.unplaced)) for g in warned
            ):
                out[slot] = WARNED
                continue
            if self.is_copy(text):
                out[slot] = ""
                continue
            stated = stated_words(text) - free
            near = [g for g in self.groups if g.copied and stated & stated_words(g.text)]
            if near:
                # beside the whole sentence, what it is about
                subject = {w for g in near if _same(g.text) in told for w in g.subject}
                out[slot] = "" if subject and set(_words(text)) <= subject | _JOINERS else _CUT
                continue
            said = [x for x in asked if stated & stated_words(x)]
            if any(not _at(_words(text), _bare(x)) and _bare(text) != shown_as[x] for x in said):
                out[slot] = _NOT_WHOLE
                continue
            stated -= {w for x in said for w in stated_words(x)}
            closed = (g for g in self.groups if not g.readable or g.of_another)
            if any(stated & stated_words(" ".join(g.parts)) for g in closed):
                out[slot] = ONLY_FOR_US
        return out


def _bare(text: str) -> list[str]:
    """The words of a text without the articles it begins with."""
    words = _words(text)
    while words and words[0] in _ARTICLES:
        words = words[1:]
    return words


def _themes(subject: str) -> list[str]:
    """What the title of a scene may call it, the longest first: the thing, and what it is of or
    with («una taza de café», «una taza»), never what the scene says of it («pan» of «pan sin
    gluten», «músicos» of «cuatro músicos»). [] when its words do not tell which one is the thing
    («deliciosa torta»)."""
    raw = subject.split()
    words = [word for (word,) in map(_words, raw)]
    at = next((i for i, w in enumerate(words) if w not in _ARTICLES | WRITTEN), len(words))
    if at == len(words):
        return []
    followed = at + 1 < len(words) and words[at + 1] not in _ABOUT | _PLACED
    if followed and _QUALITY.fullmatch(words[at]):
        return []
    begin = 0 if _ARTICLES.issuperset(words[:at]) else at  # how many there are is a claim
    ends = [at + 1]
    while _joins(words, ends[-1]):
        next_one = ends[-1] + 1
        while next_one < len(words) and words[next_one] in _ARTICLES:
            next_one += 1
        if next_one >= len(words) or not (
            next_one + 1 == len(words) or words[next_one + 1] in _ABOUT | _PLACED
        ):
            break
        ends.append(next_one + 1)
    names = (" ".join(raw[begin:end]).strip(_POINTS) for end in reversed(ends))
    return [name for name in names if not says_more(name)]


def thing_shown(order: str, asked: str) -> str:
    """Of an order about the photo («Que salga un gato dormido encima de un libro»), only the thing
    in the words that both models gave; the same words of one that asks to write them («Ponle “Un
    café al lado del mar”»), that does not say which of the two it is or that says more after it."""
    before = order.casefold().partition(asked.casefold())[0]
    if not _SHOWS.search(normalise(before)) or _WRITES.search(normalise(order)):
        return asked
    return without_its_place(asked) if without_its_place(_from(_words(asked), order)) else asked


def _denied_in(unit: Unit, asked: str) -> bool:
    """Whether the words that both models gave of an order may be what the owner does not want. In
    one that says what the photo shows, with any «no» («Que no salga un gato»). In any other, the
    «no» may be of the words to write («Que se lea No apto para niños»): only when it is before them
    or just after, out of what the models gave."""
    writes = _WRITES.search(normalise(unit.text))
    order = unit.text if writes else unit.whole or unit.text
    words, said = _words(order), _words(asked)
    before = order.casefold().partition(asked.casefold())[0]
    # nothing that a photo shows begins with a «no»: «Que salga No apto para niños» asks for words
    if not (writes or said[0] in NEGATIONS) and _SHOWS.search(normalise(before)):
        return bool((NEGATIONS - {"sin"}).intersection(words))
    at = next((i for i in range(len(words)) if words[i : i + len(said)] == said), 0)
    end = at + len(said)
    return bool(NEGATIONS.intersection([*words[:at], *words[end : end + 1]]))


def _denies(part: str) -> bool:
    """Whether a sentence that the models took for an order or a scene has a «no» that the owner has
    to know of when it is not in the image: any, whatever our lists read in it, but of one that
    names the photo itself and asks for no words («Sin personas en la foto»)."""
    about = _THE_PHOTO.search(normalise(part)) and not _WRITES.search(normalise(part))
    return bool(NEGATIONS.intersection(_words(part))) and not about


def is_of_the_photo(text: str) -> bool:
    """Whether a sentence speaks of what the photo shows and asks for no words: «No pongas flores de
    fondo» asks for none."""
    plain = _WRITES_NOTHING.sub(" ", normalise(text))
    shows = _THE_PHOTO.search(plain) or any(map(_SHOWS.search, _beginnings(plain)))
    return bool(shows) and not _WRITES.search(plain)


def asks_for_the_photo(text: str) -> bool:
    """Whether a sentence is written as an instruction about the photo, whatever the models said of
    it: it is quoted after all the others. «No incluye los muebles de la foto» is not one: it may be
    a limit, and goes in its place."""
    return is_of_the_photo(text) and bool(_AN_ORDER.search(normalise(text)))


def _beginnings(plain: str) -> list[str]:
    words = plain.split()
    return [" ".join(words[:end]) for end in range(1, len(words) + 1)]


def _to_write(part: str) -> str | None:
    """The words that a sentence asks to write, when a model took it for one for the customer («Que
    se lea No apto para niños»): all that goes after its `_OPENING`, inner colons included. "" when
    they cannot be told apart for sure («Que se lea bien el precio»), and None when it asks for
    none, or may be said to a customer: then nothing is cut."""
    asked = _BE_WRITTEN.match(part)
    opening = _OPENING.match(part) if asked else _WRITE_ON_IT.match(part)
    if not opening:
        return "" if asked else None
    said = part[opening.end() :].strip()
    if quoted := _QUOTED.fullmatch(said):
        said = quoted[1].strip()
    sure = said[:1].isupper() and not re.search(r"[«»“”\"]", said)
    if sure and not re.match(_ON_IT, said, re.IGNORECASE):
        return said
    return "" if asked else None


def _without_the_order(group: Group) -> Group:
    """A group that would be printed as it is, with only the words to write of each of its
    sentences that ask for them; closed, so quoted, when one of those cannot be told apart."""
    if not (group.typed and group.readable):
        return group
    asked = {part: said for part in group.parts if (said := _to_write(part)) is not None}
    if not all(asked.values()):
        return replace(group, readable=False)
    if not asked:
        return group
    return replace(group, parts=tuple(asked.get(part, part) for part in group.parts))


def _are_all_of(asked: Sequence[str], part: str) -> bool:
    """Whether the words that an order asks to write are all that it says after asking: nothing is
    left after them, or they are between quotes."""
    said, words = [_words(x) for x in asked], _words(part)
    quoted = [_words(x) for x in re.findall(r"[«“\"]([^»”\"]+)[»”\"]", part)]
    return bool(said) and all(x in quoted or words[-len(x) :] == x for x in said)


def _from(said: Sequence[str], text: str) -> str:
    """A text from the words `said` on; "" when it does not have them."""
    raw = text.split()
    begins = (i for i in range(len(raw)) if _words(" ".join(raw[i:]))[: len(said)] == list(said))
    return " ".join(raw[max(begins, default=len(raw)) :])


def without_its_place(text: str) -> str:
    """What goes before the words that say where a thing is (`_PLACE`), when after them there is
    only one other thing, with its article and its adjectives, and no other «de»; "" when it is not
    so: in doubt a text is whole."""
    raw = text.split()
    words = [" ".join(_words(word)) for word in raw]
    for at in range(1, len(words)):
        place = _PLACE.match(" ".join(words[at:]))
        if not place:
            continue
        beside = words[at + len(place[0].split()) :]
        if not place[0].endswith("l"):  # «del» and «al» have it
            if beside[:1] and beside[0] not in _ONE_THING:
                return ""
            beside = beside[1:]
        if not 0 < len(beside) <= 3 or not _is_a_thing(beside) or _SET.fullmatch(words[at - 1]):
            return ""
        name = " ".join(raw[:at]).strip(_POINTS)
        return name if stated_words(name) else ""
    return ""


def _is_a_thing(words: Sequence[str]) -> bool:
    """Whether some words say nothing but what a thing is and how it looks: no «para», «sin»,
    «solo», number, price or time."""
    joined = " ".join(words)
    links = _BESIDE | _TURNS | _ARTICLES | {"que", "o", "u", "como", "donde", "por", "hasta"}
    return not links.intersection(words) and _is_only_seen(list(words)) and not says_more(joined)


def _joins(words: Sequence[str], at: int) -> bool:
    return at < len(words) and words[at] in _ABOUT


def _asked(unit: Unit, writer: Mapping[str, Any], reader: Mapping[str, Any]) -> str:
    """The words of an order to us that both models say the piece may have; "" when they do not
    give the same ones, or they are not the owner's."""
    mine, theirs = _bare(writer["palabras"]), _bare(reader["palabras"])
    lines = map(_words, unit.text.split(IS_OVER))  # never words of two of them
    if mine != theirs or not mine or not any(_at(line, mine) for line in lines):
        return ""
    return " ".join(str(writer["palabras"]).replace(DOT, " ").split())


#: Words before the subject of a scene that change what it is: «torta sin gluten» is not «gluten».
_TURNS = frozenset("sin no ni nunca casi menos excepto salvo".split())
#: What a scene never says, and a warning does.
_WARNING_WORDS = re.compile(r"\b(?:no|nunca|evit\w+|cuidado|alerg\w+|contien\w+|contener)\b")
#: What is said of allergens or of safety, whatever its label: losing it keeps the style.
_CAUTION = re.compile(
    r"\b(?:trazas|(?<!no )contien\w+\b(?! \d)|no contien\w+\b(?! (?:\d|azucar\b))|contener"
    r"|alerg\w+|no (?:es |son )?apt[oa]s?|no (?:recomendad[oa]s?|se recomienda|consumir|usar)"
    r"|ingerir|cuidado con|inflamables?|fuera del alcance)\b"
)


def says_more(text: str) -> bool:
    """Whether a sentence that describes an image also tells the customer something: an offer, a
    figure, a day, a delivery, a warning. In doubt it does."""
    words = " ".join(tokens(text))
    # «un sol de verano» is no amount, and «a cinco mil pesos» is one without its articles too
    amounts = " ".join(w for w in tokens(text) if w not in _ARTICLES)
    return bool(
        any(c.isdigit() for c in words)
        or _WARNING_WORDS.search(words)
        or claims_in(text, product_names=[]).types
        or promises(text, [])
        or price_problem(amounts)
        or states_something(text, text)
    )


def _shared(unit: Unit, writer: str, reader: str) -> str:
    """The longest part of the scene that both models copied as its subject, in the owner's words;
    "" when there is none or it says something else without what goes before it."""
    whole, theirs, raw = _words(unit.text), _words(reader), writer.split()
    mine = [_words(word) for word in raw]
    if DOT in unit.text:  # too many clauses to label them apart
        return ""
    if any(len(word) != 1 for word in mine) or not _at(whole, _words(writer)):
        return ""
    if not theirs or not _at(whole, theirs):
        return ""
    said = [word for (word,) in mine]
    runs = ((i, j) for i in range(len(said)) for j in range(i + 1, len(said) + 1))
    for i, j in sorted(runs, key=lambda run: (run[0] - run[1], run[0])):
        run = said[i:j]
        if run[-1] in _JOINERS or not stated_words(" ".join(run)) or not _at(theirs, run):
            continue
        before = [whole[k - 1] for k in range(1, len(whole)) if _at(whole[k:][: len(run)], run)]
        if _TURNS.intersection(before):
            return ""
        return " ".join(raw[i:j]).strip(_POINTS)
    return ""


def read_units(
    units: Sequence[Unit],
    writer: Sequence[Sequence[Mapping[str, Any]] | None],
    reader: Sequence[Mapping[str, Any]] | None,
    known: Iterable[str] = (),
) -> Reading:
    """What both models' labels let the piece say. `writer`: those of each of its answers, since a
    second one cannot open what the first closed."""
    words = frozenset(w for text in known for w in stated_words(text))
    answers = [*writer, reader]
    if not units:
        return Reading(known=words)
    if reader is None or not writer or any(a is None or len(a) != len(units) for a in answers):
        # one that a model did label as a warning is one, and so may be any that nobody labelled
        some = [a for a in answers if a is not None and len(a) == len(units)]
        closed = []
        for i, u in enumerate(units):
            warns = not some or any(a[i]["tipo"] in _WARNS_OF for a in some)
            one = Group((u.whole or u.text,), u.typed, False, True, warns, False, sure=u.sure)
            if u.place:  # a clause of the sentence before
                closed[-1] = replace(closed[-1], warns=closed[-1].warns or warns)
            else:
                closed.append(one)
        return Reading(tuple(closed), words, unread=True)
    # the same sentence written twice is one thing: the worst label of the two is of both
    same: dict[str, list[Mapping[str, Any]]] = {}
    for i, unit in enumerate(units):
        same.setdefault(_same(unit.text), []).extend(a[i] for a in answers if a is not None)
    groups: list[Group] = []
    clauses: list[tuple[Group, bool]] = []  # of the sentence being read, and whether each depends
    for i, unit in enumerate(units):
        labels = same[_same(unit.text)]
        kinds = {label["tipo"] for label in labels}
        subject = frozenset.intersection(*(frozenset(_words(x["palabras"])) for x in labels))
        copied = bool(kinds & {ADVICE, WARNING})
        scene = kinds == {SCENE}
        both = [(a[i], reader[i]) for a in writer if a is not None]
        if scene:
            asks = [_shared(unit, mine["palabras"], theirs["palabras"]) for mine, theirs in both]
            # a sentence of one word tells no scene: «Prueba» is not the theme of a piece
            tells = all(asks) and len(stated_words(unit.whole or unit.text)) > 1
            says = tuple(_themes(min(asks, key=len))[:1]) if tells else ()
        else:
            asks = [_asked(unit, mine, theirs) for mine, theirs in both]
            says = (
                (asks[-1],)
                if kinds == {FOR_US}
                and all(a == asks[0] != "" for a in asks)
                and not _denied_in(unit, asks[-1])
                else ()
            )
        one = Group(
            parts=(unit.text,),
            typed=unit.typed,
            readable=kinds <= set(FOR_CUSTOMERS) and not unit.closed,
            copied=copied,
            warns=bool(kinds & _WARNS_OF),
            used=bool(writer[-1] and writer[-1][i].get("usa")),
            subject=subject & frozenset(_words(unit.text)) if copied else frozenset(),
            says=says,
            sure=unit.sure,
            scene=scene,
            for_us=len(kinds) == 1 and kinds <= {FOR_US, SCENE},
            order=kinds == {FOR_US},
            private=kinds == {PRIVATE},
            some_private=PRIVATE in kinds,
            warns_or_private=kinds == {PRIVATE, WARNING},
            mixed=SCENE in kinds and len(kinds) > 1,
            ours=() if kinds & {*FOR_CUSTOMERS, UNLABELLED["tipo"]} else (unit.text,),
            asked_of_us=(unit.text,) if kinds <= _OURS and kinds != {PRIVATE} else (),
            perhaps=(unit.text,) if WARNING in kinds and kinds & {FOR_US, PRIVATE} else (),
        )
        if one.in_doubt:  # never printed, not even in part, and always quoted
            one = replace(one, says=(), subject=frozenset(), for_us=False)
        needs = any(label["depende"] for label in labels)
        found = [one]
        if unit.whole:
            clauses = [*(clauses if unit.place else []), (one, needs)]
            if i + 1 < len(units) and units[i + 1].place:
                continue
            needs = clauses[0][1]
            leans = needs and bool(groups) and groups[-1].typed is unit.typed
            found = _of_a_sentence(unit.whole, clauses, leans=leans)
        if needs and groups and groups[-1].typed is unit.typed:
            groups[-1] = _together(groups[-1], found.pop(0))
        groups += found
    return Reading(tuple(map(_without_the_order, groups)), words)


def _of_a_sentence(
    whole: str, clauses: Sequence[tuple[Group, bool]], *, leans: bool
) -> list[Group]:
    """The groups of a sentence whose clauses were labelled apart. It is one, as it was written,
    when all of them are of the scene or all are for the customer. With some of each, the ones for
    the customer go alone if they say there what they say in it (`stands_alone`). In any doubt the
    sentence is closed: nothing of it is printed but the theme of the scene, and the owner reads all
    of it. `leans`: it is one with the sentence before."""
    every = [group for group, _ in clauses]
    warned = [group for group in every if group.warns]
    private = any(g.private for g in every)
    alone = _warning_alone(whole, clauses) if private else ""
    doubted = (private and not alone) or all(g.perhaps for g in warned)
    denied = [part for g in every for part in g.asked_of_us if _denies(part)]
    of_photo = any(map(is_of_the_photo, (part for g in every for part in g.asked_of_us)))
    if private and denied and not alone:  # nothing private is offered for the publication
        alone = ", ".join(denied)
    one = replace(
        reduce(_together, every),
        parts=(whole,),
        ours=(whole,) if all(g.ours for g in every) else (),
        asked_of_us=(whole,) if (denied or of_photo) and all(g.ours for g in every) else (),
        perhaps=(whole,) if warned and doubted else (),
        quotes={whole: alone} if alone else {},
        apart={} if warned or private else _read_apart(whole, every),
    )
    scene = [i for i, g in enumerate(every) if g.scene]
    ours = [i for i, g in enumerate(every) if g.readable]
    if len(ours) == len(every):
        return [one]
    if len(scene) == len(every):
        return [replace(one, says=_theme_of(every))]
    if scene:
        places, rest = clauses_in(whole), [i for i in range(len(every)) if i not in scene]
        fact = whole[places[rest[0]][0] : places[rest[-1]][1]]
        one = replace(one, mixed=True, facts=(fact,))
    if not scene or leans:
        return [replace(one, says=tuple(x for g in every for x in g.says) if one.for_us else ())]
    theme = [every[i] for i in scene]
    theme = replace(reduce(_together, theme), says=_theme_of(theme))
    agreed = len(ours) + len(scene) == len(every)
    if agreed and ours == list(range(ours[0], ours[-1] + 1)):
        begin, end = places[ours[0]][0], places[ours[-1]][1]
        said, before = whole[begin:end], whole[: places[ours[0] - 1][1]] if ours[0] else ""
        after = whole[places[ours[-1] + 1][0] :] if ours[-1] + 1 < len(places) else ""
        depends = clauses[ours[0]][1] and not adults_only(said)
        if not (depends or says_more(before) or says_more(after)) and stands_alone(
            before, said, after
        ):
            alone = reduce(_together, (every[i] for i in ours))
            alone = replace(alone, parts=(said,), ours=(), perhaps=(), from_the_middle=ours[0] > 0)
            return [theme, alone]  # what comes next may depend on it, never on the scene
    closed = replace(one, readable=False, says=(), subject=frozenset(), held=agreed and bool(ours))
    return [replace(theme, parts=()), closed]


def _read_apart(
    whole: str, every: Sequence[Group]
) -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    """`Group.apart` of a sentence, each run of clauses in one."""
    runs: list[tuple[str, int, int]] = []
    for group, (begin, end) in zip(every, clauses_in(whole), strict=True):
        kind = "ours" if group.readable else "scene" if group.scene else "rest"
        if runs and runs[-1][0] == kind:
            begin = runs.pop()[1]
        runs.append((kind, begin, end))
    ours, rest = (tuple(whole[a:b] for of, a, b in runs if of == k) for k in ("ours", "rest"))
    return {whole: (ours, rest)} if ours else {}


def _warning_alone(whole: str, clauses: Sequence[tuple[Group, bool]]) -> str:
    """What warns in a sentence that also says something private, as every label says of each of
    the two («Contiene maní, el proveedor nos lo cambió»); "" when it cannot be told apart: it only
    calls the attention («Ojo, nos deben el pedido») or goes with what is before it, or the sentence
    says something else that the owner would not read."""
    every, places = [group for group, _ in clauses], clauses_in(whole)
    warned = [i for i, g in enumerate(every) if g.warns]
    if len(places) != len(every) or not warned or warned != [*range(warned[0], warned[-1] + 1)]:
        return ""
    if any(not (every[i].readable if i in warned else every[i].ours) for i in range(len(every))):
        return ""
    said = whole[places[warned[0]][0] : places[warned[-1]][1]]
    depends = clauses[warned[0]][1] and not adults_only(said)
    return "" if depends or is_in_doubt(whole) or not stated_words(said) - _CALLS else said


def _theme_of(scene: Iterable[Group]) -> tuple[str, ...]:
    """What the scene is of: the subject of its first clause that does not only say where or with
    what («con luz de tarde»)."""
    named = (g.says for g in scene if _words(g.text)[:1] and _words(g.text)[0] not in _BESIDE)
    return next(named, ())


def _together(first: Group, then: Group) -> Group:
    """Two units that only say what they do together: the worst of each."""
    closed = [g for g in (first, then) if g.warns and not g.readable] or [first, then]
    alone = len(closed) == 2 and closed[0].warns and closed[1].warns
    return Group(
        mixed=(all if alone else any)(g.mixed for g in closed),
        facts=(*first.facts, *then.facts),
        parts=(*first.parts, *then.parts),
        typed=first.typed,
        readable=first.readable and then.readable,
        copied=first.copied or then.copied,
        warns=first.warns or then.warns,
        used=first.used or then.used,
        subject=first.subject | then.subject,
        says=(*first.says, *then.says) if first.scene and then.scene else (),
        sure=first.sure and then.sure,
        from_the_middle=first.from_the_middle,
        scene=first.scene and then.scene,
        for_us=first.for_us and then.for_us,
        order=first.order and then.order,
        some_private=first.some_private or then.some_private,
        warns_or_private=(first.warns_or_private or then.warns_or_private)
        and all(g.warns_or_private for g in (first, then) if g.warns and not g.readable),
        ours=(*first.ours, *then.ours),
        asked_of_us=(*first.asked_of_us, *then.asked_of_us),
        perhaps=(*first.perhaps, *then.perhaps),
        quotes={**first.quotes, **then.quotes},
        apart={**first.apart, **then.apart},
    )


__all__ = [
    "ACCEPTED",
    "CUT_FROM_AN_ORDER",
    "FACT_LOST",
    "MIXED",
    "NOTHING",
    "IN_LINES",
    "UNREAD",
    "WARNED",
    "Group",
    "Reading",
    "as_known",
    "is_told",
    "not_told",
    "read_units",
    "says_more",
    "says_whole",
    "without_its_place",
]
