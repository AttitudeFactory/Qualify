"""What a free design says («Diseño libre»), against what the business saved or typed.

`free_page` already refuses every digit the model typed. This judges the words: amounts and offers
in words («diez mil pesos», «dos por uno»), claims that rest on nothing, and phrases copied from
the example piece. The rules are the ones of the brand's style (`style_check`): Haiku only splits
each line in phrases and names their kind, and what proves a claim is decided here.

Each visible line is judged alone, with the facts as «…»: the system wrote those. A headline is
often split over blocks («HOY», «ABRIMOS»), so a line refused alone also passes when the two or
three lines in a row around it pass as one claim whose words one clause of the saved data has, in
the same order; a line with a fact is never joined. The one exception to those words is «estamos
aquí» or «aquí estamos» on a page that shows the saved address. The free rules also read two and
three lines together, because a design may put «dos» and «por uno» in two blocks.
A line made only of facts has no words to judge, and is not sent to Haiku: what can go wrong there
is two bare figures side by side with nothing that says what each one is, and a rule sees it.

What this cannot see, and the person who approves still has to: a claim that Haiku takes for an
invitation and no rule knows; one split over more than three blocks, or put together only by the
layout; words drawn as shapes or already printed in a photo; a phrase of the example with one word
changed; words cut from a clause that lose a doubt or a verb before them («Tal vez hoy abrimos»,
«Cancelamos la música en vivo»), as already happens on one line.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from qualify_creative.layer_spec.text_rules import WRITTEN, price_problem, tokens

from qualify_api.claude_tools import (
    Attribution,
    ClaudeToolError,
    DollarMeter,
    Meter,
    create_turn,
    forced_or_auto,
    strict_tool,
    tool_uses,
)
from qualify_api.creative.image_pipeline.free_page import PLACEHOLDER, Page
from qualify_api.creative.image_pipeline.free_prompt import image_block
from qualify_api.creative.image_pipeline.style_check import (
    CHECK_MODEL,
    CHECK_PROMPT_VERSION,
    judge,
    names_of,
    promise_proof,
    promises,
    proof,
    read_texts,
    said_in_order,
    seen_by_rules,
)

EXAMPLE_PROMPT_VERSION = "diseno-libre-ejemplo-v1"
EXAMPLE_TOOL = "transcribir"
#: both calls are of the small model; worst case of each, so a piece never starts what it cannot pay
CHECK_USD = Decimal("0.02")

_EXAMPLE_SYSTEM = (
    "Transcribe todo el texto que se ve en las imágenes, una línea por cada renglón, tal como está "
    "escrito. No describas las imágenes ni agregues nada. Si no hay texto, entrega una lista vacía."
)
_NUMBERS = (WRITTEN - {"un", "uno", "una"}) | frozenset(
    "cientos cienes mil miles millon millones billon billones docena docenas".split()
)
_MARK = "…"
#: «mil» that counts nothing: «Mil gracias por venir», but not «{{cifra_1}} mil gracias»
_MANY = re.compile(
    rf"(?<!{_MARK} )\bmil(?=\s+(?:gracias|amores|maneras|formas|razones|motivos|ganas|disculpas|"
    r"besos|abrazos|felicidades)\b)",
    re.IGNORECASE,
)
#: they multiply only the fact they follow: «{{cifra_1}} k», but «Vitamina K», «Lucas te espera»
_TIMES = frozenset("mil k luca lucas mill mll mm".split())
#: the word right after a fact, also in the next tag or line
_AFTER = re.compile(rf"{_MARK}[\s\-–—+*,(«\"“'‘]*([^\W\d_]+)")
#: also a name, which in a line of its own multiplies nothing: «Lucas te espera» under the price
_NAMES = frozenset(("luca", "lucas"))
#: the keys of a figure that says nothing by itself (`free_order`): the price and the typed ones
_BARE = re.compile(r"precio|cifra_\d+")
#: a figure the owner typed: what it is of, only its sentence says
_TYPED = re.compile(r"cifra_\d+")
#: a currency in a text without accents. Which one it is: the name of the group that matched
_MONEY = (
    r"(?:(?P<dolar>us\$|(?<!\w)(?:usd|dolar(?:es)?)(?!\w))"
    r"|(?P<uyu>\$u(?!\w)|(?<!\w)uyu(?!\w))"
    r"|(?P<euro>€|(?<!\w)euros?(?!\w))"
    r"|(?P<bolivar>(?<!\w)(?:bs|ves|bolivar(?:es)?)(?!\w))"
    r"|(?P<cop>(?<!\w)cop(?!\w))"
    r"|(?P<peso>(?<!\w)pesos?(?!\w))"
    r"|(?P<signo>\$))"
)
#: right after a figure, and right before one, whatever sign or line is between them
_MONEY_AFTER = re.compile(rf"[^\w$€]*{_MONEY}", re.IGNORECASE)
_MONEY_BEFORE = re.compile(rf"{_MONEY}[^\w$€]*$", re.IGNORECASE)
#: a run of words is a phrase of the example from here on
_COPIED = 3
#: joined lines that need not be the owner's words, when the page shows the address
_HERE = (["estamos", "aqui"], ["aqui", "estamos"])


def lines_of(page: Page) -> dict[str, tuple[str, ...]]:
    """`linea_N` -> what the model wrote in that block, read with its inline tags as spaces and,
    when it changes something, as nothing (only the CSS says which one is seen)."""
    spaced, glued = (reading.split("\n") for reading in page.written)
    both = list(zip(spaced, glued, strict=True)) if len(spaced) == len(glued) else []
    readings = [tuple(dict.fromkeys(pair)) for pair in both or [(s,) for s in [*spaced, *glued]]]
    kept = [r for r in dict.fromkeys(readings) if any(c.isalpha() for c in r[0])]
    return {f"linea_{i}": reading for i, reading in enumerate(kept, 1)}


def slots(lines: Mapping[str, tuple[str, ...]]) -> dict[str, str]:
    """The texts Haiku reads: one for each reading of each line."""
    return {
        slot if i == 0 else f"{slot}_junto": text
        for slot, texts in lines.items()
        for i, text in enumerate(texts)
    }


def _said(value: Any) -> str:
    return " . ".join(map(_said, value)) if isinstance(value, list | tuple) else str(value)


def _short(text: str) -> str:
    return " ".join(text.split())[:80]


def _has_run(words: Sequence[str], run: Sequence[str]) -> bool:
    size = len(run)
    return any(list(words[i : i + size]) == list(run) for i in range(len(words) - size + 1))


def free_problems(page: Page, data: Mapping[str, Any]) -> list[str]:
    """What the rules alone see, without asking anybody."""
    names = names_of(data)
    own = set(tokens(_said(list(data.values()))))
    found: list[str] = []
    for keys in page.alone:
        bare = [key for key in dict.fromkeys(keys) if _BARE.fullmatch(key)]
        if len(bare) > 1:
            said = " ".join(f"{{{{{key}}}}}" for key in bare)
            found.append(
                f"cifras juntas sin nada que diga qué son: «{said}». Sepáralas o explícalas"
            )
    for reading in page.written:
        reading = _MANY.sub("", reading)
        found += _multiplied(reading, own)
        lines = [line for line in reading.split("\n") if line.strip(f"{_MARK} ")]
        seen: list[str] = []
        for size in (1, 2, 3):
            for i in range(len(lines) - size + 1):
                text = " ".join(lines[i : i + size])
                if any(part in text for part in seen):
                    continue  # already said of fewer lines
                if why := _unproven(text, names, own, data, alone=size == 1):
                    seen.append(text)
                    found.append(why)
    return list(dict.fromkeys([*found, *_relabelled(page, data)]))


def _plain(text: str) -> str:
    """Without accents, a line for each line."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _money_beside(left: str, right: str, *, typed: bool = False) -> Iterator[tuple[str, str]]:
    """(currency, as it is written) of the ones on each side of a figure, except the one of the
    figure that is next to it. `typed`: the owner's text, where a doubt gives it no currency."""
    if after := _MONEY_AFTER.match(right):
        # «50» over «COP 22.000»
        next_ = re.match(r"[^\S\n]*[.:]?[^\S\n]*\d", right[after.end() :])
        if not (next_ and (typed or "\n" in after[0])):
            yield str(after.lastgroup), after[after.lastgroup or 0]
    if before := _MONEY_BEFORE.search(left):
        name, said = str(before.lastgroup), before[before.lastgroup or 0]
        # «22.000 pesos 50 g». A «$» goes before its figure, unless a line ends after it
        last = re.search(r"\d[^\S\n]*$", left[: before.start()])
        theirs = last and ("$" not in said or "\n" in before[0])
        # «Peso: 300 g» is what it weighs
        if not theirs and said.lower() != "peso":
            yield name, said


def _typed_money(figure: str, data: Mapping[str, Any]) -> set[str]:
    """The currencies the owner gave to that figure."""
    digits = re.escape(re.sub(r"[$€\s]", "", figure))
    alone = re.compile(rf"(?<!\d)(?<!\d[.,:/]){digits}(?![.,:/]?\d)")
    return {
        name
        for line in _plain(_lines_said(list(data.values()))).split("\n")
        for match in alone.finditer(line)
        for name, _ in _money_beside(line[: match.start()], line[match.end() :], typed=True)
    }


def _lines_said(value: Any) -> str:
    return "\n".join(map(_lines_said, value)) if isinstance(value, list | tuple) else str(value)


def _relabelled(page: Page, data: Mapping[str, Any]) -> list[str]:
    """The figures the model turns into money: the «50» of «50 g», written «50 pesos»."""

    def shown(match: re.Match[str]) -> str:
        return "0" if any(c.isdigit() for c in page.facts.get(match[1], "")) else "x"

    found: list[str] = []
    for reading in map(_plain, page.keyed):
        for match in PLACEHOLDER.finditer(reading):
            if not _TYPED.fullmatch(match[1]) or match[1] not in page.facts:
                continue
            beside = _money_beside(
                PLACEHOLDER.sub(shown, reading[: match.start()]),
                PLACEHOLDER.sub(shown, reading[match.end() :]),
            )
            found += [
                f"«{said}» le pone moneda a {match[0]}, y el cliente no lo escribió así. "
                f"Quita «{said}»"
                for name, said in beside
                if name not in _typed_money(page.facts[match[1]], data)
            ]
    return found


def _multiplied(reading: str, own: set[str]) -> list[str]:
    """The facts that a word of the model makes a thousand times bigger."""
    return [
        f"«{_short(match[0])}» cambia la cantidad de un dato. Quita «{match[1]}»"
        for match in _AFTER.finditer(reading)
        if (word := "".join(tokens(match[1]))) in _TIMES and word not in own
        if not (word in _NAMES and "\n" in match[0])
    ]


def _unproven(
    text: str, names: list[str], own: set[str], data: Mapping[str, Any], *, alone: bool
) -> str | None:
    if price_problem(text) or any(w in _NUMBERS and w not in own for w in tokens(text)):
        return f"cantidad o precio en palabras: «{_short(text)}». Usa un {{{{dato}}}} o quítalo"
    if any(promise_proof(sentence, data) is None for sentence in promises(text, names)):
        return f"oferta o promesa sin respaldo: «{_short(text)}». Quítala"
    # over several lines the rest of the text would be read as part of the claim
    if alone and any(proof(claim, text, data) is None for claim in seen_by_rules(text, names)):
        return f"sin respaldo en los datos: «{_short(text)}». Quítalo o dilo con los datos"
    return None


def _backed_together(page: Page, data: Mapping[str, Any]) -> set[str]:
    """The lines that pass with their neighbours, two or three in a row, read as one claim."""
    shows_address = bool(data.get("direccion")) and "direccion" in page.keys
    found: set[str] = set()
    for reading in page.written:
        written = reading.split("\n")
        for size in (2, 3):
            for i in range(len(written) - size + 1):
                run = written[i : i + size]
                if any(_MARK in line or not any(c.isalpha() for c in line) for line in run):
                    continue
                joined = " ".join(run)
                # «servicio», the strict kind: the stored price proves nothing here
                if not judge(joined, [{"frase": joined, "tipo": "servicio"}], data).accepted:
                    continue
                # `judge` takes a bag of words: reordered, «hoy no, mañana sí» says the opposite
                here = shows_address and tokens(joined) in _HERE
                if here or said_in_order(joined, data):
                    found.update(run)
    return found


def judged_problems(
    page: Page,
    read: Mapping[str, Sequence[Any]],
    data: Mapping[str, Any],
) -> list[str]:
    """The verdict of every line of `lines_of`, from the phrases Haiku read in it."""
    lines = lines_of(page)
    texts, found = slots(lines), []
    together = _backed_together(page, data)
    for slot, readings in lines.items():
        mine = [name for name in (slot, f"{slot}_junto") if name in texts]
        if not any(
            judge(texts[name], read.get(name) or (), data).accepted
            # joining never rescues a reading Haiku did not read
            or (read.get(name) and texts[name] in together)
            for name in mine
        ):
            found.append(
                f"sin respaldo en los datos: «{_short(readings[0])}». Quítalo o dilo con los datos"
            )
    return found


def _telling(run: Sequence[str]) -> bool:
    """«de la casa» is anybody's; «sabor que nos une», four words in a row, is not."""
    if not all(word.isalnum() for word in run):
        return False
    return len(run) > _COPIED or sum(len(word) > 3 for word in run) > 1


def copied(page: Page, example: Sequence[str], data: Mapping[str, Any]) -> list[str]:
    """The phrases of the example piece that the design repeats and the owner never said."""
    theirs = [tokens(line) for line in example]
    # a phrase of the example may be written there in several lines
    whole = [word for line in theirs for word in line]
    own = tokens(_said(list(data.values())))
    found: list[str] = []
    for line in dict.fromkeys(line for reading in page.written for line in reading.split("\n")):
        words = tokens(line.replace(_MARK, " | "))
        if len(words) > 1 and words in theirs and not _has_run(own, words):
            found.append(line)
            continue
        if any(
            _telling(run) and _has_run(whole, run) and not _has_run(own, run)
            for size in (_COPIED, _COPIED + 1)
            for run in (words[i : i + size] for i in range(len(words) - size + 1))
        ):
            found.append(line)
    return [
        f"frase copiada de la pieza de referencia: «{_short(line)}». Escribe otra" for line in found
    ]


# -- the two small calls ----------------------------------------------------------------------


@dataclass(frozen=True)
class SmallCalls:
    """Who reads, and who pays for it. `client` must not retry by itself: a call sent twice may be
    billed twice."""

    client: Any
    attribution: Attribution

    def claims(self, texts: Mapping[str, str]) -> tuple[dict[str, list[dict[str, Any]]], Meter]:
        meter = Meter(CHECK_MODEL)
        read, _labels = read_texts(
            texts,
            (),
            self.client,
            self.attribution,
            DollarMeter(CHECK_USD),
            meter,
        )
        return read, meter

    def example(self, images: Sequence[bytes]) -> tuple[list[str], Meter]:
        """The text printed in the example pieces."""
        meter = Meter(CHECK_MODEL)
        tool = strict_tool(
            EXAMPLE_TOOL,
            "Entrega el texto que se ve en las imágenes.",
            {"lineas": {"type": "array", "items": {"type": "string"}}},
        )
        response = create_turn(
            self.client,
            CHECK_MODEL,
            meter,
            system=_EXAMPLE_SYSTEM,
            messages=[
                {
                    "role": "user",
                    "content": [
                        *map(image_block, images),
                        {"type": "text", "text": f"Entrega el texto con {EXAMPLE_TOOL}."},
                    ],
                }
            ],
            tools=[tool],
            tool_choice=forced_or_auto(CHECK_MODEL, EXAMPLE_TOOL),
            max_tokens=2_000,
            attribution=self.attribution.versioned(EXAMPLE_PROMPT_VERSION),
        )
        answer = next((u.input for u in tool_uses(response) if u.name == EXAMPLE_TOOL), None)
        lines = answer.get("lineas") if isinstance(answer, Mapping) else None
        if not isinstance(lines, list):
            raise ClaudeToolError("the example was not transcribed", stats=meter.stats())
        return [str(line) for line in lines], meter


__all__ = [
    "CHECK_PROMPT_VERSION",
    "CHECK_USD",
    "EXAMPLE_PROMPT_VERSION",
    "SmallCalls",
    "copied",
    "free_problems",
    "judged_problems",
    "lines_of",
    "slots",
]
