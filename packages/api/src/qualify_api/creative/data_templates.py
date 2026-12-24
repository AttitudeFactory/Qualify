"""The data templates (m-25042561): a publication drawn from what the business saved, with no
model. Pure: which templates there are, their fixed words and what each one puts on the piece.
`data_template_piece` reads, draws and stores.

A template's recipes are the system's (`data_recipes.v1.json`, one per format) and take the
colours, faces and components of the brand's style: without a style there is no template.
Nothing is written that is not saved: no «cerca de», no map, no city, no ticker phrases.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import cache
from importlib import resources
from typing import Any, Protocol
from uuid import UUID

from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.layer_spec import InfoKind, catalog

from qualify_api.business_info.hours import Shift, clock_text, days_text, hours_groups

#: `piece_layers.pipeline_version` and `content_drafts.pipeline_version` of these pieces.
PIPELINE_VERSION = "data-template-v1"
#: `piece_layers.source` (0213).
SOURCE = "template"
RECIPES_VERSION = 1
FORMATS = ("4:5", "9:16")


class Template(StrEnum):
    LOCATION = "location"
    HOURS = "hours"
    PAYMENTS = "payments"
    CONTACT = "contact"
    MENU = "menu"


TITLES = {
    Template.LOCATION: "Dónde estamos",
    Template.HOURS: "Nuestro horario",
    Template.PAYMENTS: "Formas de pago",
    Template.CONTACT: "Contacto",
    Template.MENU: "Nuestro menú",
}
#: What the owner reads beside a menu that leaves out descriptions, where a warning may be.
MENU_NOTICE = (
    "La imagen muestra solo nombres y precios. Si un producto tiene una advertencia, "
    "agrégala al texto de la publicación con «Editar texto»."
)


def menu_notices(media: Iterable[Any]) -> tuple[str, ...]:
    """The menu's notice, when a product on any of its images has a description."""
    for item in media:
        if ((item.params or {}).get("data_template") or {}).get("descriptions_left_out"):
            return (MENU_NOTICE,)
    return ()


#: The menu's title for a business that does not sell food, or that did not say.
PRODUCTS_TITLE = "Nuestros productos"

#: Why a template cannot be made, in the owner's words (`qualify-copy-es`).
REFUSALS = {
    "off": "Las plantillas todavía no están disponibles.",
    "no_style": "Elige el estilo de tu marca en «Tu marca» para crear esta publicación.",
    "no_address": "Agrega tu dirección en «Datos de tu negocio» para crear esta publicación.",
    "too_long": "Tu dirección es muy larga para este diseño. Escríbela más corta en «Datos de "
    "tu negocio» y vuelve a crearla.",
    "missing_characters": "Tu dirección tiene un símbolo que tu tipo de letra no puede "
    "mostrar. Quítalo en «Datos de tu negocio» y vuelve a crearla.",
    "not_drawn": "No pudimos crear la publicación. Inténtalo de nuevo.",
    # a week of many different shifts, in a wide face
    "hours_too_long": "Tu horario tiene muchos turnos distintos y no cabe en una publicación. "
    "Revisa en «Datos de tu negocio» que esté bien escrito. Si lo está, compártelo en el texto "
    "de una publicación.",
    "no_payments": "Agrega una forma de pago en «Datos de tu negocio» para crear esta publicación.",
    "payment_name": "El nombre «{name}» parece tener un número, un correo o un enlace, y lo "
    "vería todo el mundo. En «Datos de tu negocio» deja solo el nombre, por ejemplo «Nequi», y "
    "vuelve a crearla.",
    "payments_too_long": "Tus formas de pago no caben en una sola imagen. Escríbelas en el "
    "texto de una publicación.",
    "payments_symbol": "El nombre de una forma de pago tiene un símbolo que tu tipo de letra "
    "no puede mostrar. Quítalo en «Datos de tu negocio» y vuelve a crearla.",
    "no_contact": "Conecta tu WhatsApp o tu Instagram en «Tus redes», o agrega tu página web en "
    "«Datos de tu negocio», para crear esta publicación.",
    "contact_choose": "Elige qué datos quieres mostrar en la publicación: tu WhatsApp, tu "
    "Instagram o tu página web.",
    "contact_gone": "Uno de los datos que elegiste ya no está disponible. Revisa tus datos y "
    "vuelve a crear la publicación.",
    "contact_too_long": "Tu página web es muy larga para esta publicación. Revisa en «Datos de "
    "tu negocio» que esté bien escrita. Si lo está, compártela en el texto de una publicación.",
    "contact_symbol_website": "Tu página web tiene un símbolo que tu tipo de letra no puede "
    "mostrar. Compártela en el texto de una publicación.",
    "contact_symbol_instagram": "Tu usuario de Instagram tiene un símbolo que tu tipo de letra "
    "no puede mostrar. Compártelo en el texto de una publicación.",
    "no_products": "Agrega tus productos en Galería para crear esta publicación.",
    "menu_currency": "Hay precios en otra moneda: {name}. En Galería, escribe su precio en la "
    "moneda de tu negocio y vuelve a crear la publicación.",
    # no screen lets the owner pick categories yet: a must for «Plantillas» (m-25042563)
    "menu_too_long": "Son demasiados productos para una sola publicación. Elige menos "
    "categorías y vuelve a crearla.",
    "menu_name": "El nombre «{name}» es muy largo para la publicación. Acórtalo en Galería y "
    "vuelve a crearla.",
    "menu_category_symbol": "La categoría «{name}» tiene un símbolo que tu tipo de letra no "
    "puede mostrar. Cámbiala en Galería y vuelve a crear la publicación.",
    "menu_symbol": "El nombre «{name}» tiene un símbolo que tu tipo de letra no puede mostrar. "
    "Cámbialo en Galería y vuelve a crear la publicación.",
    "no_hours": "Agrega tu horario en «Datos de tu negocio» para crear esta publicación.",
}

#: The least air between the logo and the title, px: what 4:5 leaves between their boxes.
LOGO_GAP = 54
#: What a story keeps free for Instagram's own buttons, px of 1920.
_STORY_SAFE = (270, 1536)
_CANVAS = {"4:5": (1080, 1350), "9:16": (1080, 1920)}
#: Words of an address that never part from the number or letter that follows them.
_PAIRED = frozenset(
    "apartamento apto av avenida bloque bodega calle carrera casa cl cra diagonal etapa int "
    "interior kilómetro km local manzana mz oficina of piso torre transversal #".split()
)
#: The words for «number», held to it while the piece takes it (`no_break`'s `tied`).
_NUMBER_WORDS = frozenset("n° nº n.° n.º no".split())
_NBSP = "\u00a0"
NO_BREAK_DASH = "\u2011"


def no_break(address: str, *, glued: bool = False, tied: bool = True) -> str:
    """The address with «local 214», «piso 2», «# 5-20», «etapa III» held on one line. What
    is read never changes: a space becomes a no-break one, and the dash of a house number
    («5-20») a dash that does not break. A line never starts with «#»; `glued` also holds the
    parts of a short address between commas, so it breaks at a comma. `tied` also holds «N° 12»
    and «15 - 20»: a preference, given up before an address is refused (`fit_drawing`)."""
    words = address.split(" ")
    pairing = _PAIRED | _NUMBER_WORDS if tied else _PAIRED
    out = words[0]
    for before, word in zip(words, words[1:]):
        within = glued and len(address) <= _SHORT and "," in address
        paired = (within and not before.endswith(",")) or word.startswith("#")
        paired = (
            paired
            or before.lower().strip(".,;") in pairing
            and (
                before == "#"
                or any(c.isdigit() for c in word)
                or re.fullmatch(r"[A-ZÁÉÍÓÚÑ]{1,3}[.,;]?", word) is not None
            )
        )
        out += (_NBSP if paired else " ") + word
    if tied:  # «15 - 20» is one number: no line starts or ends at its dash
        out = re.sub(
            r"(\d[A-Za-z]?)([ \u00a0]*)-([ \u00a0]*)(?=\d)",
            lambda m: m[1] + _NBSP * len(m[2]) + NO_BREAK_DASH + _NBSP * len(m[3]),
            out,
        )
    return re.sub(r"(?<=\w)-(?=\w)", NO_BREAK_DASH, out)


def readable(address: str) -> bool:
    """An address of only punctuation («||») says nothing: it counts as none."""
    return any(c.isalnum() for c in address)


Area = tuple[float, float, float, float]  # x, y, w, h in px of the canvas


#: Above this many lines the hours go in two columns, and above that many in one of them, in
#: the dense recipe: smaller logo and title, so a week of broken days still fits one piece.
_ONE_COLUMN_LINES = 8
_COLUMN_LINES = 12
#: A closed day, as the owner's own screen says it (`business_info_vm`).
CLOSED = "Cerrado"


@dataclass(frozen=True)
class Row:
    """A group of the piece: «Lunes a viernes» and its ranges, or a currency and the ways of
    paying in it."""

    label: str
    lines: tuple[str, ...]
    #: whether its lines may go on in a second column
    splits: bool = field(default=False, compare=False)


def _held(text: str) -> str:
    """«lunes a viernes» and «y sábado» never part, so no line ends on one short word."""
    return text.replace(" a ", f"{_NBSP}a{_NBSP}").replace(" y ", f" y{_NBSP}")


def hours_rows(shifts: Sequence[Shift], *, twenty_four_hour: bool = False) -> tuple[Row, ...]:
    """The saved week: the days with the same hours together, then the closed ones (the days
    the owner left unmarked, which the screen told them count as closed). No hours, no rows."""
    groups = hours_groups(shifts)
    rows = []
    for group in groups:
        ranges = []
        for opens, closes in group.ranges:
            if opens == closes:  # 00:00 to 00:00, the only equal pair that is saved
                ranges.append("24 horas" if len(group.days) == 7 else "Todo el día")
                continue
            start, end = (
                clock_text(t, twenty_four_hour=twenty_four_hour).replace(" ", _NBSP)
                for t in (opens, closes)
            )
            ranges.append(_capital(f"{start}{_NBSP}a{_NBSP}{end}"))
        rows.append(Row(_capital(days_text(group.days)), tuple(ranges)))
    closed = [d for d in range(1, 8) if not any(d in g.days for g in groups)]
    if rows and closed:
        rows.append(Row(_capital(days_text(closed)), (CLOSED,)))
    return tuple(rows)


#: No currency set, when other methods have one.
OTHER_METHODS = "También aceptamos"
PAY_ON_DELIVERY = "al recibir"
#: A column's stack holds 8 items, a label and its lines each group.
_COLUMN_ROWS = 4
#: A dot with no spaces joining two words, and what ends the address of a link.
_JOINING_DOT = re.compile(r"\.(?=([^\W_]+))")
_WORD_BEFORE = re.compile(r"[^\W_]+$")
#: «CASA.PERRO.SOL»: how a payment alias is written, however it is capitalised.
_ALIAS = re.compile(r"[^\W\d_]{2,}(?:\.[^\W\d_]{2,}){2}")
_ENDINGS = frozenset(
    "com net org edu gov info biz co la li io ly me gg to id tv cc ws am fm gl ai be is in de "
    "app dev page link shop store site web online xyz top club live pro one bank cash money pay "
    "ar bo br cl cr cu do ec es gt hn mx ni pa pe pr py sv us uy ve ee eu click lat".split()
)
_WORDS_WITH_DIGITS = re.compile(r"(?<![\w/.])\d{1,3}(?:/\d{1,3})+(?![\w/.])")
_ALL_HOURS = re.compile(r"(?<!\w)24/7(?!\w)")
#: «Visa/Mastercard»: a bar between two words of letters.
_BETWEEN_WORDS = re.compile(r"[^\W\d_] */ *(?=[^\W\d_])")
#: What passes for a dot or an «@»: other scripts' stops, «(at)», «[.]», a dot spaced out.
_STOPS = re.compile(r"[\u3002\uff61\u2024\ufe52]|[\[(] *\. *[\])]|(?<=\w)[·∙⋅•](?=\w)")
_AT = re.compile(r"[\[({] *at *[\])}]", re.IGNORECASE)
_SPACED_DOT = re.compile(r"\s+\.\s*")
_SPOKEN_NUMBERS = frozenset(
    "cero uno un una dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce "
    "quince dieciseis diecisiete dieciocho diecinueve veinte veintiun veintiuno veintidos "
    "veintitres veinticuatro veinticinco veintiseis veintisiete veintiocho veintinueve treinta "
    "cuarenta cincuenta sesenta setenta ochenta noventa cien ciento mil".split()
)
_SPOKEN_IN_A_ROW = 4


class Method(Protocol):
    name: str
    currency: str
    pay_on_delivery: bool


def _reads_as_link(plain: str) -> bool:
    """A known ending, «www.», or a dot followed by a word in lower case (a user, an alias, a
    domain). «S.A.», «$20.000» and an abbreviation before a capital («Bco.Venezuela») are
    none of them; three words or more joined by dots are an alias. A path is judged with the
    bars."""
    if _ALIAS.search(plain):
        return True
    for dot in _JOINING_DOT.finditer(plain):
        before = _WORD_BEFORE.search(plain[: dot.start()])
        if before is None:
            continue
        left, right = before[0], dot[1]
        if (len(left) < 2 and len(right) < 2) or (left.isdigit() and right.isdigit()):
            continue
        if left.casefold() == "www" or right.casefold() in _ENDINGS or not right[0].isupper():
            return True
    return False


def printable_name(name: str) -> bool:
    """Whether a method's name, as it would be printed, holds no account, phone, payment key
    nor link: judged by its shape. Refused whole, never cut."""
    plain = unicodedata.normalize("NFKC", name)
    plain = "".join(c for c in plain if unicodedata.category(c) != "Cf")
    plain = _SPACED_DOT.sub(".", _AT.sub("@", _STOPS.sub(".", plain)))
    bare = "".join(
        c for c in unicodedata.normalize("NFD", plain.casefold()) if not unicodedata.combining(c)
    )
    if not any(c.isalnum() for c in plain) or "@" in plain or _reads_as_link(plain):
        return False
    # «24/7» and terms like «30/60» are no path
    slashed = _WORDS_WITH_DIGITS.sub("", _ALL_HOURS.sub("", bare))
    if "/" in slashed and (
        len(_BETWEEN_WORDS.findall(slashed)) != slashed.count("/")
        or "." in slashed
        or any(c.isnumeric() for c in slashed)
    ):
        return False
    if sum(unicodedata.numeric(c, None) is not None for c in plain) >= 6:
        return False
    run = 0
    for word in re.findall(r"[a-z]+", bare):
        if word == "arroba":
            return False
        if word != "y":  # «treinta y uno»
            run = run + 1 if word in _SPOKEN_NUMBERS else 0
        if run >= _SPOKEN_IN_A_ROW:
            return False
    return True


#: The currencies a heading names; any other value is no currency.
_HEADINGS = {
    "COP": "En pesos",
    "UYU": "En pesos",
    "USD": "En dólares",
    "VES": "En bolívares",
    "EUR": "En euros",
    "USDT": "En USDT",
}
#: With both kinds of pesos, each by its full name.
_BOTH_PESOS = {"COP": "En pesos colombianos", "UYU": "En pesos uruguayos"}
_SAYS_WHEN = re.compile(r"al recibir|contra ?entrega", re.IGNORECASE)


def payment_rows(methods: Sequence[Method], home: str = "") -> tuple[Row, ...]:
    """The methods the business offers, in its order, one group per currency; those without
    one last. Only the name, the currency and «al recibir». With no other currency than the
    business's own (`home`) it is one list, with no heading."""
    groups: dict[str, list[str]] = {}
    listed: list[str] = []
    for method in methods:
        name = method.name
        if method.pay_on_delivery and not _SAYS_WHEN.search(name):
            name = f"{name} {PAY_ON_DELIVERY.replace(' ', _NBSP)}"
        listed.append(name)
        groups.setdefault(method.currency if method.currency in _HEADINGS else "", []).append(name)
    if listed and groups.keys() <= {home, ""}:
        return (Row("", tuple(listed), splits=True),)
    rest = groups.pop("", None)
    both = _BOTH_PESOS.keys() <= groups.keys()
    headings = {**_HEADINGS, **(_BOTH_PESOS if both else {})}
    rows = [Row(headings[code], tuple(lines), splits=True) for code, lines in groups.items()]
    if rest:
        rows.append(Row(OTHER_METHODS if rows else "", tuple(rest), splits=True))
    return tuple(rows)


def payments_value(rows: Sequence[Row]) -> str | None:
    """What the piece prints, as one comparable value (`business_info.stale`)."""
    text = " / ".join(f"{row.label}: {', '.join(row.lines)}" for row in rows)
    return text.replace(_NBSP, " ") or None


#: The most slides of one menu: a carousel holds no more.
MAX_PAGES = 10
#: Lines a page holds, tried from the most.
MENU_CAPACITIES = (12, 9, 6, 3)
#: The most sections of one page: each is two items (title, lines), and the render's stack holds
#: eight (`brand_system.ported_v0`).
_PAGE_SECTIONS = 4
#: What a menu keeps free at each side, px.
_MENU_MARGIN = 64
#: About the characters of one line of a menu at its size.
_MENU_LINE = 38
#: The sizes of a menu's lines: the least, then larger ones that every page must take alike.
MENU_SIZES = (40, 48, 56)


@dataclass(frozen=True)
class Dish:
    """One product of the menu as it prints: its section and «name · price»."""

    category: str
    name: str
    price: str = ""

    @property
    def line(self) -> str:
        """The name, a tab and the price: the render sets them at the two sides."""
        return f"{self.name}\t{self.price}"

    @property
    def value(self) -> str:
        return f"{self.name} · {self.price}" if self.price else self.name


def menu_pages(
    dishes: Sequence[Dish],
    capacity: int,
    *,
    long_names: bool = False,
    titled: bool | None = None,
) -> tuple[tuple[Row, ...], ...]:
    """The dishes in their order, in pages of about `capacity` lines. A section that goes on
    repeats its title, and a title is never left without a dish. «Otros» alone needs none.
    A dish counts as one line; with `long_names`, for a page that did not fit, a long one
    counts as two. `titled` says so for a part of a longer menu."""
    titled = _titled(dishes) if titled is None else titled
    pages: list[list[tuple[str, list[str]]]] = [[]]
    used = 0
    for dish in dishes:
        title = dish.category if titled else ""
        page = pages[-1]
        opens = not page or page[-1][0] != title
        need = (2 if long_names and len(dish.value) > _MENU_LINE else 1) + bool(opens and title)
        if page and (used + need > capacity or (opens and len(page) == _PAGE_SECTIONS)):
            pages.append([])
            page, used = pages[-1], 0
            if not opens and title:
                need += 1
            opens = True
        if opens:
            page.append((title, []))
        page[-1][1].append(dish.line)
        used += need
    return tuple(tuple(Row(title, tuple(lines)) for title, lines in page) for page in pages if page)


#: A last page with fewer dishes than this looks forgotten.
_LAST_PAGE_LEAST = 3


def evened_pages(
    dishes: Sequence[Dish],
    pages: Sequence[Sequence[Row]],
    capacity: int,
    *,
    long_names: bool = False,
) -> tuple[tuple[Row, ...], ...] | None:
    """`pages` with the dishes shared evenly among as many, when the last one holds only one
    or two. `None` where there is nothing to share or an even page would not be a page."""
    if len(pages) < 2 or sum(len(row.lines) for row in pages[-1]) >= _LAST_PAGE_LEAST:
        return None
    share, over = divmod(len(dishes), len(pages))
    evened: list[tuple[Row, ...]] = []
    start = 0
    for n in range(len(pages)):
        end = start + share + (n < over)
        # one page of them, or it does not fit
        whole = menu_pages(
            dishes[start:end], capacity, long_names=long_names, titled=_titled(dishes)
        )
        if len(whole) != 1:
            return None
        evened.append(whole[0])
        start = end
    return tuple(evened)


def _titled(dishes: Sequence[Dish]) -> bool:
    return len({dish.category for dish in dishes}) > 1


def menu_blocks(dishes: Sequence[Dish]) -> list[dict[str, str]]:
    """One info block per dish, what `business_info.stale` compares."""
    return [
        {
            "kind": InfoKind.PRODUCTS.value,
            "label": dish.name,
            "value": dish.value,
        }
        for dish in dishes
    ]


#: What the render reads as markup: a value holding one of these would not print as saved.
_MARKUP = re.compile(r"\[\[.+\]\]|\*\*.+\*\*|__.+__|[<>|]")


def printable_value(value: str) -> bool:
    return not _MARKUP.search(value)


@dataclass(frozen=True)
class ContactChoice:
    """What the owner chose to show in one «Contacto»: nothing is printed for being connected."""

    #: the WhatsApp number's row, and the Instagram connection
    whatsapp: UUID | None = None
    instagram: UUID | None = None
    website: bool = False

    def __bool__(self) -> bool:
        return bool(self.whatsapp or self.instagram or self.website)

    def as_params(self) -> dict[str, Any]:
        return {
            "whatsapp": str(self.whatsapp) if self.whatsapp else None,
            "instagram": str(self.instagram) if self.instagram else None,
            "website": self.website,
        }


def phone_number(display: str, internal_id: str) -> str:
    """The number as saved if it reads as one (country code, 8 to 15 digits) and is not the
    connection's internal id, which is stored there when Meta sends none; else ""."""
    text = display.strip()
    digits = re.sub(r"\D", "", text)
    if not re.fullmatch(r"\+[\d ()\-]+", text) or not 8 <= len(digits) <= 15:
        return ""
    return "" if digits == re.sub(r"\D", "", internal_id) else text


def contact_rows(phone: str, instagram: str, website: str) -> tuple[Row, ...]:
    """Only what exists, each as saved; the website is kept short already (`clean_website`)."""
    saved = (
        ("WhatsApp", phone),
        ("Instagram", f"@{instagram}" if instagram else ""),
        ("Página web", website),
    )
    return tuple(Row(label, (value,)) for label, value in saved if value)


def contact_blocks(phone: str, instagram: str, website: str) -> list[dict[str, str]]:
    """The same as info blocks, one per datum (`business_info.stale`). «website» is no
    `InfoKind`: the AI's layers offer the model every one of those."""
    blocks = [
        {"kind": InfoKind.CONTACT.value, "label": "WhatsApp", "value": phone},
        {
            "kind": InfoKind.CONTACT.value,
            "label": "Instagram",
            "value": f"@{instagram}" if instagram else "",
        },
        {"kind": "website", "label": "Página web", "value": website},
    ]
    return [block for block in blocks if block["value"]]


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _lines(rows: Sequence[Row]) -> int:
    return sum(1 + len(row.lines) for row in rows)


def _splittable(rows: Sequence[Row]) -> bool:
    return len(rows) == 1 and rows[0].splits and len(rows[0].lines) > 1


def columns(rows: Sequence[Row], *, two: bool = False) -> tuple[tuple[Row, ...], ...]:
    """One column, or the two whose longer one is the shortest, in the same order. `two`
    splits a short week too."""
    fits = _lines(rows) <= _ONE_COLUMN_LINES and len(rows) <= _COLUMN_ROWS
    if fits and not two:
        return (tuple(rows),)
    if len(rows) < 2:
        if not _splittable(rows):
            return (tuple(rows),)
        [row] = rows  # one long list goes on in the second column
        half = (len(row.lines) + 1) // 2
        return (
            (Row(row.label, row.lines[:half], splits=True),),
            (Row("", row.lines[half:], splits=True),),
        )
    cuts = range(max(1, len(rows) - _COLUMN_ROWS), min(len(rows), _COLUMN_ROWS + 1))
    at = min(cuts, key=lambda n: (max(_lines(rows[:n]), _lines(rows[n:])), -n))
    return (tuple(rows[:at]), tuple(rows[at:]))


#: Sizes of «Contacto», px: the label of each datum, and its value's (least, most). The number
#: is read first; a value is never smaller than its label.
_CONTACT_LABEL = 36
_CONTACT_VALUE = {"WhatsApp": (56, 96)}
_CONTACT_OTHER = (36, 72)
#: The ceilings tried, from the most.
CONTACT_SIZES = (96, 80, 72, 60, 52, 46, 1)


def _by_datum(recipe: dict[str, Any], rows: Sequence[Row]) -> dict[str, Any]:
    """The recipe with a stack per datum, sharing the room of the one it has for them: each
    grows and shrinks on its own, so a long web page never makes the number small."""
    [stack] = _blocks_with(recipe, "body")
    label, value = stack["items"]
    x, y, w, h = stack["box"]
    stacks = []
    for n, row in enumerate(rows):
        least, most = _CONTACT_VALUE.get(row.label, _CONTACT_OTHER)
        slot = f"{Template.CONTACT.value}."
        first = {k: v for k, v in label.items() if k != "grow_to"}
        first.update(slot=f"{slot}days{n}", size=_CONTACT_LABEL, space_before=0)
        datum = {**value, "slot": f"{slot}time{n}", "size": least, "grow_to": most}
        box = [x, round(y + n * h / len(rows), 4), w, round(h / len(rows), 4)]
        stacks.append({**stack, "box": box, "items": [first, datum]})
    at = recipe["blocks"].index(stack)
    recipe["blocks"][at : at + 1] = stacks
    return recipe


def _recipe(
    template: Template,
    fmt: str,
    rows: Sequence[Row],
    two: bool = False,
    dense: bool = False,
    size: int = 0,
) -> dict[str, Any]:
    """The system recipe of this data, at its own sizes: for the hours, a column's pair of
    items (days, hours) once per group of days."""
    menu = template is Template.MENU  # one column, one size: its pages read alike
    size = size or MENU_SIZES[0]
    contact = template is Template.CONTACT
    split = (tuple(rows),) if menu or contact else columns(rows, two=two or dense) if rows else ()
    # «Formas de pago» is the same layout of rows as the hours, with its own icon and slots
    name = Template.HOURS.value if rows else template.value
    if len(split) == 1 and len(rows) == 1 and not menu:
        name = "hours_clock"  # the clock only where one group of days leaves it room
    elif len(split) == 2:
        dense = dense or max(_lines(column) for column in split) > _COLUMN_LINES
        name = "hours_dense" if dense else "hours_columns"
    recipe = json.loads(json.dumps(_recipes()[name][fmt]))
    if not split:
        return recipe
    icons = {Template.PAYMENTS: "card", Template.CONTACT: "chat"}
    for block in recipe["blocks"]:
        if block["type"] == "icon_feature" and template in icons:
            block["icon"] = icons[template]
        for item in block.get("items", ()):
            if item.get("slot", "").startswith(f"{Template.HOURS.value}."):
                item["slot"] = item["slot"].replace(Template.HOURS.value, template.value, 1)
    if contact:
        return _by_datum(recipe, rows)
    stacks = [b for b in recipe["blocks"] if any(i["type"] == "body" for i in b.get("items", ()))]
    n = 0
    for block, column in zip(stacks, split, strict=True):
        days, hours = block["items"]
        if menu:  # every title and every line at one size, between 64 px margins
            days = {**days, "size": size, "grow_to": size}
            hours = {**hours, "size": size, "grow_to": size}
            width = _CANVAS[fmt][0]
            margin = round(_MENU_MARGIN / width, 4)
            block["box"] = [margin, block["box"][1], round(1 - 2 * margin, 4), block["box"][3]]
        block["items"] = []
        for row in column:
            first = {"space_before": 0} if not block["items"] else {}
            block["items"].append({**days, "slot": f"{template.value}.days{n}", **first})
            block["items"].append({**hours, "slot": f"{template.value}.time{n}"})
            n += 1
    return recipe


def fit_rows[Drawn](
    name: str,
    draw: Callable[[Fit, bool], tuple[Drawn, str | None, bool]],
    rows: Sequence[Row],
) -> tuple[Fit, Drawn, str | None]:
    """`fit_drawing` for the hours, giving up only what would otherwise refuse the piece:
    first the no-break spaces; then one column for two, for the faces that draw large; and
    last the airy recipe for the dense one."""
    natural = columns(rows)
    levels = [(False, False)]
    if len(rows) > 1 or _splittable(rows):
        if len(natural) == 1:
            levels.append((True, False))
        if max(map(_lines, natural)) <= _COLUMN_LINES or len(natural) == 1:
            levels.append((True, True))
    for two, dense in levels:
        for tied in (True, False):
            fit, drawn, problem = fit_drawing(
                name,
                lambda fit: draw(fit, tied),
                # hours have no commas to hold, and grow further than an address
                start=Fit(grow_to=_HOURS_SIZES[0], glued=False, two=two, dense=dense),
                sizes=_HOURS_SIZES,
                # several lines grow in height too, and some faces then fill their box
                smaller_on=("too_wide", "too_long"),
            )
            # `not_drawn` is the title's or an overlap's: no other level of the hours cures it
            if not problem or problem == "not_drawn":
                return fit, drawn, problem
    return fit, drawn, problem


def rows_content(
    template: Template,
    rows: Sequence[Row],
    logo: str | None,
    name: str = "",
    *,
    tied: bool = True,
    title: str = "",
) -> dict[str, Any]:
    """The slot data of a template made of rows. `tied` holds «7 a. m.», each range and
    «lunes a viernes» on one line."""
    content: dict[str, Any] = {"brand": {"logo": logo}} if logo else {}
    week: dict[str, str] = {
        "title": title or TITLES[template],
        **({"place": name} if name else {}),
    }
    for n, row in enumerate(row for column in columns(rows) for row in column):
        days, hours = _held(row.label), "\n".join(row.lines)
        if template is Template.CONTACT and "__" not in hours:
            hours = f"__{hours}__"  # a number, a user or an address never breaks in two
        if template is Template.PAYMENTS and tied:  # each name on its line, while it fits
            hours = "\n".join(f"__{line}__" for line in row.lines)
        if not tied:
            # «a. m.» and «p. m.» are one word: those never part
            days, hours = (re.sub(rf"(?<![ap]\.){_NBSP}", " ", x) for x in (days, hours))
        if days:  # a single group with no currency has no heading
            week[f"days{n}"] = f"**{days}**"
        week[f"time{n}"] = hours
    content[template.value] = week
    return content


def _blocks_with(recipe: Mapping[str, Any], item: str) -> list[dict[str, Any]]:
    return [b for b in recipe["blocks"] if any(i["type"] == item for i in b.get("items", ()))]


def _area(fmt: str, block: Mapping[str, Any]) -> Area:
    width, height = _CANVAS[fmt]
    x, y, w, h = block["box"]
    return (x * width, y * height, w * width, h * height)


def _overlap(a: Area, b: Area) -> bool:
    return (
        min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]) > 1
        and min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]) > 1
    )


def _by_column(
    texts: Sequence[Any], fmt: str, recipe: Mapping[str, Any]
) -> tuple[list[Area], list[list[Any]]]:
    """The boxes of the datum's stacks, and the datum's measured texts in each."""
    rooms = [_area(fmt, block) for block in _blocks_with(recipe, "body")]
    held: list[list[Any]] = [[] for _ in rooms]
    for text in texts:
        if text.item == "body":
            middle = text.box[0] + text.box[2] / 2
            level = text.box[1] + text.box[3] / 2
            column = min(
                range(len(rooms)),
                key=lambda n: (
                    abs(rooms[n][0] + rooms[n][2] / 2 - middle)
                    + abs(rooms[n][1] + rooms[n][3] / 2 - level)
                ),
            )
            held[column].append(text)
    return rooms, held


def even_columns(
    document: Mapping[str, Any], report: PieceReport, fmt: str
) -> dict[str, Any] | None:
    """The same drawing with both columns at the size of the smaller one: each stack grows on
    its own, and one week reads at one size. `None` when there is nothing to even out."""
    [(name, recipe)] = document["recipes"].items()
    if report.layout is None:
        return None
    _, held = _by_column(report.layout.texts, fmt, recipe)
    # by the hours, the largest text: the days often sit at the style's least size in both
    reached = [max(t.px for t in column) for column in held if column]
    if len(reached) < 2 or max(reached) - min(reached) <= 1:
        return None
    recipe = json.loads(json.dumps(recipe))
    items = [i for b in _blocks_with(recipe, "body") for i in b["items"]]
    hours = items[1]  # after the days of its column
    if "grow_to" not in hours or hours["grow_to"] <= hours["size"]:
        return None
    share = (min(reached) - hours["size"]) / (hours["grow_to"] - hours["size"])
    share = min(1.0, max(0.0, share))
    for item in items:
        top = item.pop("grow_to", item["size"])
        item["size"] += int((max(top, item["size"]) - item["size"]) * share)
    return {**document, "recipes": {name: recipe}}


#: The most one piece is drawn. A piece that reaches it has nothing left worth trying.
MAX_DRAWINGS = 30
#: A menu has many pages: its limit follows its products, up to this.
MENU_MAX_DRAWINGS = 90


#: The longest a whole menu is waited for: one drawing alone may queue three minutes.
MENU_DEADLINE_SECONDS = 90.0


def menu_drawing_limit(products: int) -> int:
    return min(MAX_DRAWINGS + products, MENU_MAX_DRAWINGS)


def keeps_sizes(before: PieceReport, after: PieceReport) -> bool:
    """Whether no text of `after` reads smaller than in `before`: size wins over centring."""
    if before.layout is None or after.layout is None:
        return False
    return all(
        b.px >= a.px - 0.5 for a, b in zip(before.layout.texts, after.layout.texts, strict=False)
    )


#: What a 4:5 publication keeps free above and below when its block is centred, px of 1350.
_FEED_MARGIN = (54, 1296)


def centred(document: Mapping[str, Any], report: PieceReport, fmt: str) -> dict[str, Any] | None:
    """The same drawing moved as one block to the middle of its canvas (a story's safe band):
    every text at the size it reached. `None` when it already is, near enough."""
    [(name, recipe)] = document["recipes"].items()
    layout = report.layout
    if layout is None or not layout.texts:
        return None
    boxes = [t.box for t in layout.texts] + ([layout.logo] if layout.logo else [])
    top, bottom = _STORY_SAFE if fmt == "9:16" else _FEED_MARGIN
    above = min(y for _, y, _, _ in boxes) - top
    below = bottom - max(y + h for _, y, _, h in boxes)
    move = (below - above) / 2 / _CANVAS[fmt][1]
    if abs(below - above) < 24:
        return None
    recipe = json.loads(json.dumps(recipe))
    for block in recipe["blocks"]:
        x, y, w, h = block["box"]
        y = max(0.0, y + move)
        block["box"] = [x, round(y, 4), w, round(min(h, 1.0 - y), 4)]
    return {**document, "recipes": {name: recipe}}


#: How much each column gives up on its inner side, of the canvas's width: it leaves 56 px
#: between the two.
_AIR = 0.016


def spread(document: Mapping[str, Any]) -> dict[str, Any] | None:
    """The same drawing with more air between its two columns. `None` with one column.
    Whoever draws it keeps it only if no letter got smaller."""
    [(name, recipe)] = document["recipes"].items()
    recipe = json.loads(json.dumps(recipe))
    stacks = _blocks_with(recipe, "body")
    if len(stacks) != 2:
        return None
    left, right = sorted(stacks, key=lambda block: block["box"][0])
    left["box"][2] = round(left["box"][2] - _AIR, 4)
    right["box"][0] = round(right["box"][0] + _AIR, 4)
    right["box"][2] = round(right["box"][2] - _AIR, 4)
    return {**document, "recipes": {name: recipe}}


def even_gaps(document: Mapping[str, Any], report: PieceReport, fmt: str) -> dict[str, Any] | None:
    """«Contacto» with the same air above each datum, the first one's to the business's name
    included: the stacks move within what they already take. `None` with one datum."""
    [(name, recipe)] = document["recipes"].items()
    recipe = json.loads(json.dumps(recipe))
    stacks = _blocks_with(recipe, "body")
    if report.layout is None or len(stacks) < 2:
        return None
    _, held = _by_column(report.layout.texts, fmt, recipe)
    if not all(held):
        return None
    spans = [
        (min(t.box[1] for t in texts), max(t.box[1] + t.box[3] for t in texts)) for texts in held
    ]
    above = [t.box[1] + t.box[3] for t in report.layout.texts if t.item == "note"]
    start = max(above) if above else spans[0][1]  # without the name, the first datum stays
    moving = list(zip(stacks, spans, strict=True))[0 if above else 1 :]
    gap = (spans[-1][1] - start - sum(bottom - top for _, (top, bottom) in moving)) / len(moving)
    if gap <= 0:
        return None
    height = _CANVAS[fmt][1]
    for block, (top, bottom) in moving:
        x, y, w, h = block["box"]
        y += (start + gap - top) / height
        block["box"] = [x, round(y, 4), w, round(min(h, 1.0 - y), 4)]
        start += gap + bottom - top
    return {**document, "recipes": {name: recipe}}


def layout_problem(
    report: PieceReport, fmt: str, recipe: Mapping[str, Any] | None = None
) -> str | None:
    """Why this drawing is not shown, from what the render measured. `too_long` and
    `too_wide` are the datum's doing (under its recipe's size, or past its box);
    `not_drawn` is anything else: a title that does not fit, something on top of something.
    `recipe` is the one drawn, `None` for «Ubicación»'s."""
    layout = report.layout
    if layout is None:
        return "not_drawn"
    width, height = _CANVAS[fmt]
    recipe = recipe or _recipes()[Template.LOCATION.value][fmt]
    least = min(
        i["size"] for b in _blocks_with(recipe, "body") for i in b["items"] if i["type"] == "body"
    )
    rooms, held = _by_column(layout.texts, fmt, recipe)
    datum = [t for column in held for t in column]
    for room, column in zip(rooms, held, strict=True):
        if any(t.box[2] > room[2] + 1 for t in column):
            return "too_wide"
    shrunk = report.smallest_text_scale < 0.999  # no text goes under its recipe's size
    full = any(
        max(t.box[1] + t.box[3] for t in column) - min(t.box[1] for t in column) >= 0.92 * room[3]
        for column, room in zip(held, rooms, strict=True)
        if column
    )
    if any(t.cut > 0 or t.px < least - 0.5 for t in datum) or (shrunk and full):
        return "too_long"
    contact = any(
        item.get("slot", "").startswith(f"{Template.CONTACT.value}.")
        for block in recipe["blocks"]
        for item in block.get("items", ())
    )
    if shrunk:  # «Contacto»'s small stacks shrink from a ceiling too high for the face
        return "too_long" if contact else "not_drawn"
    if contact and any(t.box[3] > 2 * t.px for t in datum):
        return "too_long"  # each of its values reads on one line or not at all
    for text in layout.texts:
        x, y, w, h = text.box
        if text.cut > 0 or x < 0 or y < 0 or x + w > width or y + h > height:
            return "not_drawn"
    titles = [t.box[1] for t in layout.texts if t.item == "headline"]
    if layout.logo and titles and min(titles) - (layout.logo[1] + layout.logo[3]) < LOGO_GAP:
        return "not_drawn"
    areas: list[tuple[str, Area]] = [(t.item, t.box) for t in layout.texts]
    areas += [("logo", layout.logo)] if layout.logo else []
    if fmt == "9:16":
        top, bottom = _STORY_SAFE
        if any(y < top or y + h > bottom for _, (_, y, _, h) in areas):
            return "not_drawn"
    areas += [("icon", _area(fmt, b)) for b in recipe["blocks"] if b["type"] == "icon_feature"]
    for n, (kind, a) in enumerate(areas):
        for other, b in areas[n + 1 :]:
            # the datum's own lines are the render's to space
            if not kind == other == "body" and _overlap(a, b):
                return "not_drawn"
    return None


def name_wraps(report: PieceReport) -> bool:
    """Whether the business's name did not fit on its one line."""
    layout = report.layout
    return layout is not None and any(
        t.item == "note" and t.box[3] > 2 * t.px for t in layout.texts
    )


@dataclass(frozen=True)
class Unavailable:
    """Nothing was made. `code` is stable, `text` is what the owner reads."""

    code: str
    #: what the text names; out of `repr`, so it never reaches a log
    name: str = field(default="", repr=False)

    @property
    def text(self) -> str:
        return REFUSALS[self.code].format(name=self.name)


@cache
def _recipes() -> Mapping[str, Any]:
    path = (
        resources.files("qualify_creative.brand_system") / f"data_recipes.v{RECIPES_VERSION}.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))["recipes"]


@dataclass(frozen=True)
class Fit:
    """What one drawing tries. Every data template shares it: the title shrinks to the room it
    has whatever its face, the datum grows to fill its own, the business's name is left out."""

    name: str = ""
    title_size: int = 100
    grow_to: int = 100
    #: hold each comma part of a short datum on its line, so it breaks at the comma
    glued: bool = True
    #: hold «N° 12» and «15 - 20» too (`no_break`)
    tied: bool = True
    #: two columns of hours, however few lines they are
    two: bool = False
    #: and those in the dense recipe
    dense: bool = False
    size: int = 0  # the menu's lines


#: Tried in order; the last one is the least a title is read at.
TITLE_SIZES = (100, 90, 80, 72, 64)
#: The sizes a short datum grows to; under the last one it stays at its recipe's size.
GROW_SIZES = (100, 90, 80, 70, 1)
#: Past this many characters an address breaks wherever it balances best.
_SHORT = 40
#: The hours' ceilings, finer at the low end: their long lines seldom reach the address's.
_HOURS_SIZES = (120, 100, 90, 80, 70, 60, 52, 46, 40, 1)


def fit_drawing[Drawn](
    name: str,
    draw: Callable[[Fit], tuple[Drawn, str | None, bool]],
    differs: Callable[[Fit], bool] = lambda _: False,
    *,
    start: Fit = Fit(),
    sizes: tuple[int, ...] = GROW_SIZES,
    smaller_on: tuple[str, ...] = ("too_wide",),
) -> tuple[Fit, Drawn, str | None]:
    """Draw until nothing is wrong or there is nothing left to give. `draw` answers the
    drawing, its `layout_problem` and whether the name wrapped; `differs`, whether `tied`
    changes the text. Where it does, a size that fails is tried again without it before any
    other change, so it never costs a piece. It can cost one step of letter size, always
    above the recipe's own. `smaller_on`: the problems a lower ceiling can cure."""
    fit = replace(start, name=name)
    probed = False
    while True:
        drawn, problem, wrapped = draw(fit)
        if wrapped and fit.name:
            fit = start
            continue
        if problem and problem != "missing_characters" and fit.tied and differs(fit):
            fit = replace(fit, tied=False)
            continue
        if problem in smaller_on and not probed:
            # one look at the loosest and smallest: if not even that, no size in between
            probed = True
            least = replace(start, grow_to=sizes[-1], glued=False, tied=False)
            last, at_least, _ = draw(least)
            if at_least in ("too_long", "too_wide"):
                return least, last, "too_long"
        if problem in smaller_on and fit.grow_to != sizes[-1]:
            fit = replace(fit, grow_to=sizes[sizes.index(fit.grow_to) + 1], tied=True)
        elif problem == "too_wide" and fit.glued:
            fit = replace(fit, grow_to=sizes[0], glued=False, tied=True)
        elif problem == "not_drawn" and fit.title_size != TITLE_SIZES[-1]:
            fit = replace(
                fit, title_size=TITLE_SIZES[TITLE_SIZES.index(fit.title_size) + 1], tied=True
            )
        elif problem in ("too_long", "not_drawn", "too_wide") and fit.name:
            fit = start
        else:
            return fit, drawn, "too_long" if problem == "too_wide" else problem


def recipe_name(template: Template) -> str:
    """What the render calls the recipe: it knows a closed list, without «menu». The menu
    is drawn as the hours, which share its layout of rows."""
    return Template.HOURS.value if template is Template.MENU else template.value


def styled_document(
    style_document: Mapping[str, Any],
    template: Template,
    fmt: str,
    fit: Fit = Fit(),
    rows: Sequence[Row] = (),
) -> dict[str, Any]:
    """The brand's drawable document with the template's recipe as its only one: the style
    keeps its look, and nothing of its own recipes or fixed phrases reaches the piece.

    Three drawing rules are on whatever the style says (a ported one asks for none): the logo
    stays whole inside its box, lines come out even, and a least text size, which is also what
    lets the address grow and the drawing be measured."""
    rules = dict(style_document.get("legibility") or {})
    rules.update(contain_logo=True, balance_title=True, min_text_px=rules.get("min_text_px") or 30)
    recipe = _recipe(template, fmt, rows, fit.two, fit.dense, fit.size)
    for item in (i for block in recipe["blocks"] for i in block.get("items", ())):
        if item["type"] == "headline":
            item["size"] = fit.title_size
        if "grow_to" in item:  # each keeps its own ceiling
            item["grow_to"] = min(item["grow_to"], fit.grow_to)
    return {**style_document, "legibility": rules, "recipes": {recipe_name(template): recipe}}


def location_content(
    address: str, logo: str | None, name: str = "", *, glued: bool = True, tied: bool = True
) -> dict[str, Any]:
    """The slot data of «Ubicación» for the system recipe; `name` is the business's."""
    content: dict[str, Any] = {"brand": {"logo": logo}} if logo else {}
    content[Template.LOCATION.value] = {
        "title": TITLES[Template.LOCATION],
        **({"place": name} if name else {}),
        "address": no_break(address, glued=glued, tied=tied),
    }
    return content


def ties(address: str, fit: Fit) -> bool:
    """Whether `tied` changes what `fit` would print."""
    loose = no_break(address, glued=fit.glued, tied=False)
    return no_break(address, glued=fit.glued) != loose


def info_blocks(address: str) -> list[dict[str, str]]:
    """The saved datum a piece prints, as `info_card` holds it: what the notice for old data
    (`business_info.stale`) compares."""
    label = catalog()["info_blocks"][InfoKind.LOCATION.value]["label"]
    return [{"kind": InfoKind.LOCATION.value, "label": label, "value": address}]


def payment_blocks(value: str) -> list[dict[str, str]]:
    """The same for the ways of paying, as `payments_value` writes them."""
    label = catalog()["info_blocks"][InfoKind.PAYMENT.value]["label"]
    return [{"kind": InfoKind.PAYMENT.value, "label": label, "value": value}]


def hours_blocks(hours: str) -> list[dict[str, str]]:
    """The same for the hours, in the words `load_business_facts` compares them by."""
    label = catalog()["info_blocks"][InfoKind.HOURS.value]["label"]
    return [{"kind": InfoKind.HOURS.value, "label": label, "value": hours}]


def data_sha256(template: Template, data: Mapping[str, str]) -> str:
    canonical = json.dumps({"template": template.value, **data}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()
