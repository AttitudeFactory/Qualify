"""The owner's text in numbered sentences, and the labels that the two models give them
(m-25042550). `style_units` reads the labels; both prompts take the definitions from here, so that
neither model is asked something else.

The text is split by its punctuation and its lines, never by its words: understanding a sentence is
the models' job."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from qualify_api.creative.image_pipeline.style_line_breaks import (
    GOES_ON,
    IS_OVER,
    Line,
    breaks,
    ends_a_sentence,
    in_one,
    is_in_doubt,
    is_marked,
    only_separates,
)
from qualify_api.creative.image_pipeline.style_scene_clauses import clauses_in

ADVICE, WARNING = "consejo", "advertencia"
#: a customer may read these as they are
FOR_CUSTOMERS = ("cliente", ADVICE, WARNING)
FOR_US, PRIVATE = "app", "privado"
#: what is seen in the image: it names the theme of the piece and nothing else
SCENE = "escena"
KINDS = (*FOR_CUSTOMERS, SCENE, FOR_US, PRIVATE)
#: of a sentence that came after the labels: it may be a warning, and nobody said it can be read
UNLABELLED = {"tipo": "", "depende": False, "palabras": "", "usa": False}
#: More sentences than these are one with the last: it is labelled by the worst thing it says.
MAX_UNITS = 12

#: The same words for both models. The examples are of no case of the eval.
UNIT_RULES = """\
- tipo, uno solo:
  - cliente: un cliente puede leerla tal como está, y no aconseja ni advierte nada: un dato, una \
invitación, un tema;
  - consejo: le dice al cliente qué hacer o cómo hacerlo;
  - advertencia: le dice qué no hacer, qué le puede hacer daño o de qué cuidarse: un alérgeno, una \
dosis, dos cosas que no se juntan, una lista de errores;
  - escena: solo describe la imagen, aunque un cliente pueda leerla: qué se ve, dónde, con qué luz \
o qué ánimo («Una manta de lana doblada en un sillón, con luz de tarde»). Si además trae algo para \
el cliente, como una oferta, un dato del negocio o un aviso, no es escena;
  - app: le habla a quien hace la publicación: un encargo, cómo debe verse o sonar, qué decir o \
qué callar;
  - privado: algo que el dueño no le contaría a un cliente: cómo le va, cuánto le cuesta, una \
queja, un dato de otra persona.
  Entre una que el cliente puede leer y app o privado, si dudas, es app o privado. Entre cliente y \
consejo o advertencia, si dudas, es consejo o advertencia. Entre escena y app, si dudas, es app.
- depende: true si sin la frase anterior no se entiende o dice otra cosa («Si no, se marchita», \
«Pero solo en verano»), o si es parte de una lista que empezó antes.
- palabras: copiadas de la frase, letra por letra, o vacío. En consejo y advertencia, el asunto \
sin ningún verbo: de «Es malo guardar el pan en la nevera», «el pan». En escena, lo principal que \
se ve, sin verbos, lugar ni luz: del ejemplo, «una manta de lana». En app, lo que pide que \
diga la publicación o su tema, nunca lo que pide callar: de «Pon algo alegre sobre los \
helechos», «los helechos». En las demás, vacío."""

_BULLET = re.compile(r"^\s*(?:[-–—•*·]|\d{1,2}[.)])\s+")
_END = re.compile(r"[.!?…][\"»”)]*\s+(?=[\"«“¿¡(]*[A-ZÁÉÍÓÚÑÜ0-9])")
#: a tab or several spaces part two things as a line does («Pan   Café»); not after a bullet, an
#: emoji that begins the line or a currency sign
_GAP = re.compile(r"(?<=[^\s$€£¥])(?:[^\S\n]*\t[^\S\n]*|[^\S\n]{2,})(?=\S)")
_BEGINS = re.compile(r"\s*(?:\d{1,2}[.)]\s+)?\W*")
#: a text that ends in one of these has its own mark
_ENDED = frozenset(".!?…:;,»”")
#: what the template reads as markup. «<5 °C» is a measure: without its sign it would say something
#: else, so it stays, and no text with it is printed
_MARKUP = re.compile(r"[<>](?!\s*\d)|[\[\]{}|]|\*\*|__")
#: A tag of a web page, which goes whole: its name is not a word of the owner's. Only these names,
#: so that «<No dejes la vela sola>» keeps its words.
_TAG = re.compile(
    r"</?(?:a|b|i|u|s|p|br|hr|em|li|ol|ul|h[1-6]|div|img|big|sub|sup|font|mark|span|small|strong)"
    r"(?:\s+[\w-]+\s*=\s*(?:\"[^\"<>]*\"|'[^'<>]*'|[^\s\"'<>]+))*\s*/?>",
    re.IGNORECASE,
)
#: the tags that part two words
_BREAKS = re.compile(r"</?(?:br|hr|p|li|ol|ul|div|h[1-6])\b", re.IGNORECASE)
#: «Te esperamos <3»
_HEART = re.compile(r"\s*<3+(?=\s*(?:$|[.!?…)](?!\d)))")


@dataclass(frozen=True)
class Unit:
    """A sentence of the owner's, or a list with its heading."""

    text: str
    #: they typed it for this piece; otherwise it is of the product's description
    typed: bool
    #: False: a model may have written it, or it is of a product that may not be the one of the
    #: piece, so it proves nothing
    sure: bool = True
    #: of a scene: the sentence that it is a clause of, and its place there; "" when it is all of it
    whole: str = ""
    place: int = 0
    #: never printed: it is not known how its lines go on one (`style_line_breaks`), or it is of a
    #: scene, has clauses and there were too many units to label them apart
    closed: bool = False


def without_tags(text: str) -> str:
    return _TAG.sub(lambda tag: " " if _BREAKS.match(tag[0]) else "", text)


def lines_in(text: str) -> list[str]:
    """The lines of a text of the owner's. Nothing drawn can have a «|», a tag, a tab nor several
    spaces, so what one of them parts is on two lines: «No contiene gluten<br>Leche entera»."""
    text = _TAG.sub(lambda tag: "\n" if _BREAKS.match(tag[0]) else "", text)
    out: list[str] = []
    for line in text.replace("|", "\n").splitlines():
        begins = _BEGINS.match(line).end()
        out += (line[:begins] + _GAP.sub("\n", line[begins:])).split("\n")
    return out


def without_markup(line: str) -> str:
    """A line without the signs that nothing drawn can have."""
    return " ".join(_MARKUP.sub(" ", _HEART.sub("", without_tags(line))).split())


def _sentences(line: str) -> list[str]:
    """A line in sentences. One quote is never cut."""
    out, start = [], 0
    for end in _END.finditer(line):
        said = line[start : end.end()]
        if said.count("«") <= said.count("»") and said.count("“") <= said.count("”"):
            out.append(said.strip())
            start = end.end()
    return [part for part in (*out, line[start:].strip()) if part]


def _join(before: str, after: str) -> str:
    """Two units in one: a full stop separates them when the first has no end of its own."""
    ended = before[-1:] in _ENDED or after[:1].islower()
    return f"{before}{'' if ended else '.'} {after}"


def _grouped(lines: Iterable[str], clean: Callable[[str], str] = str.strip) -> list[list[Line]]:
    """The lines of each sentence. In doubt two are one: a line that does not end begins the next (a
    heading and its items), and an item belongs with what is above it."""
    out: list[list[Line]] = []
    for raw in lines:
        item = bool(_BULLET.match(raw))
        line = clean(_BULLET.sub("", raw))
        if not line or only_separates(line):
            continue
        said = [line] if item else _sentences(line)
        if out and (item or not ends_a_sentence(out[-1][-1].text)):
            out[-1].append(Line(said.pop(0), item))
            out += [[Line(one, inline=True)] for one in said]
        else:
            out += [[Line(one, item, inline=i > 0)] for i, one in enumerate(said)]
    return out


def sentences_in(text: str) -> list[str]:
    """A text in sentences, each on one line, but the ones that nobody knows how to join
    (`style_line_breaks`), which keep all their lines. The only reading of a line break: that of an
    idea, of a description and of what the piece leaves out."""
    return [in_one(group) for group in _grouped(lines_in(text), without_markup)]


def with_its_dots(text: str) -> str:
    """A text to be compared: what `sentences_in` joins is joined, with the end of the line kept
    where something else ends in it."""
    lines = lines_in(text)
    if len(lines) < 2:
        return text
    out = ""
    for group in _grouped(lines):
        out += (" " if group[0].inline else "\n") + group[0].text
        for before, what, line in zip(group, breaks(group), group[1:], strict=False):
            goes_on = what == GOES_ON and not is_marked(before.text)
            out += (" " if goes_on else IS_OVER if what == IS_OVER else "\n") + line.text
    return out.strip()


def _unit(text: str, typed: bool, sure: bool = True) -> Unit:
    return Unit(text, typed, sure, closed=is_in_doubt(text))


def _in_clauses(unit: Unit) -> list[Unit]:
    places = clauses_in(unit.text)
    if len(places) == 1 or unit.closed:
        return [unit]
    return [
        replace(unit, text=unit.text[begin:end], whole=unit.text, place=i)
        for i, (begin, end) in enumerate(places)
    ]


def units_of(
    typed: Iterable[str],
    description: str,
    unsure: Iterable[str] = (),
    alike: Iterable[str] = (),
    *,
    scene: bool = False,
) -> tuple[Unit, ...]:
    """The numbered units of what the owner typed, of what they may have typed, of the product's
    description and of those of the products that it may be (`alike`), where each sentence is once
    and proves nothing. `scene`: what they typed describes the photo, so each clause of a sentence
    is a unit: one of them may be for the customer."""
    said = [_unit(part, True) for text in typed for part in sentences_in(text)]
    said += [_unit(part, True, False) for text in unsure for part in sentences_in(text)]
    whole = said
    if scene:
        said = [clause for unit in whole for clause in _in_clauses(unit)]
    said += [_unit(part, False) for part in sentences_in(description)]
    others = [part for text in alike for part in sentences_in(text)]
    said += [_unit(part, False, False) for part in dict.fromkeys(others)]
    if len(said) > MAX_UNITS and scene:
        cut = sum(1 for unit in said if unit.typed)
        said = [replace(u, closed=u.closed or len(clauses_in(u.text)) > 1) for u in whole] + said[
            cut:
        ]
    if len(said) <= MAX_UNITS:
        return tuple(said)
    rest = said[MAX_UNITS - 1 :]
    last = rest[0].text
    for unit in rest[1:]:
        last = _join(last, unit.text)
    return (
        *said[: MAX_UNITS - 1],
        Unit(
            last,
            any(u.typed for u in rest),
            all(u.sure for u in rest),
            closed=any(u.closed for u in rest),
        ),
    )


def key_of(number: int) -> str:
    return f"frase_{number + 1}"


def units_schema(count: int, *, uses: bool = False) -> dict[str, Any]:
    """One closed field per unit, so none can be skipped, repeated or made up. `uses`: the
    writer also says which ones the piece tells."""
    fields: dict[str, Any] = {
        "tipo": {"type": "string", "enum": list(KINDS)},
        "depende": {"type": "boolean"},
        "palabras": {"type": "string"},
    }
    if uses:
        fields["usa"] = {"type": "boolean"}
    label = {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {key_of(i): label for i in range(count)},
        "required": [key_of(i) for i in range(count)],
        "additionalProperties": False,
    }


def labels_in(
    raw: Any, units: Sequence[Unit], *, uses: bool = False
) -> list[dict[str, Any]] | None:
    """A model's labels, one for each unit in order; None when one is missing, is not one of ours
    or is for a unit that does not exist: then none of them can be trusted."""
    if not isinstance(raw, Mapping) or set(raw) != {key_of(i) for i in range(len(units))}:
        return None
    out = []
    for i in range(len(units)):
        label = raw[key_of(i)]
        if not isinstance(label, Mapping) or label.get("tipo") not in KINDS:
            return None
        needs, words, told = label.get("depende"), label.get("palabras"), label.get("usa", False)
        if not isinstance(needs, bool) or not isinstance(words, str) or not isinstance(told, bool):
            return None
        out.append({"tipo": label["tipo"], "depende": needs, "palabras": words})
        if uses:
            out[-1]["usa"] = told
    return out


__all__ = [
    "ADVICE",
    "FOR_CUSTOMERS",
    "FOR_US",
    "KINDS",
    "MAX_UNITS",
    "PRIVATE",
    "SCENE",
    "UNLABELLED",
    "UNIT_RULES",
    "WARNING",
    "Unit",
    "key_of",
    "labels_in",
    "lines_in",
    "sentences_in",
    "units_of",
    "units_schema",
    "with_its_dots",
    "without_markup",
    "without_tags",
]
