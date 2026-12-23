"""The data templates (m-25042561): a publication drawn from what the business saved, with no
model. Pure: which templates there are, their fixed words and what each one puts on the piece.
`data_template_piece` reads, draws and stores.

A template's recipes are the system's (`data_recipes.v1.json`, one per format) and take the
colours, faces and components of the brand's style; without a style it is today's `info_card`.
Nothing is written that is not saved: no «cerca de», no map, no city, no ticker phrases.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import cache
from importlib import resources
from typing import Any

from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.layer_spec import (
    LAYOUT_VERSION,
    SPEC_VERSION,
    InfoKind,
    LayerSpec,
    LayoutId,
    catalog,
)

#: `piece_layers.pipeline_version` and `content_drafts.pipeline_version` of these pieces.
PIPELINE_VERSION = "data-template-v1"
#: `piece_layers.source` (0213).
SOURCE = "template"
RECIPES_VERSION = 1
FORMATS = ("4:5", "9:16")


class Template(StrEnum):
    LOCATION = "location"


TITLES = {Template.LOCATION: "Dónde estamos"}

#: Why a template cannot be made, in the owner's words (`qualify-copy-es`).
REFUSALS = {
    "off": "Las plantillas todavía no están disponibles.",
    "no_address": "Agrega tu dirección en «Datos de tu negocio» para crear esta publicación.",
    "too_long": "Tu dirección es muy larga para este diseño. Escríbela más corta en «Datos de "
    "tu negocio» y vuelve a crearla.",
    "missing_characters": "Tu dirección tiene un símbolo que tu tipo de letra no puede "
    "mostrar. Quítalo en «Datos de tu negocio» y vuelve a crearla.",
    "not_drawn": "No pudimos crear la publicación. Inténtalo de nuevo.",
}

#: The least air between the logo and the title, px: what 4:5 leaves between their boxes.
LOGO_GAP = 54
#: What a story keeps free for Instagram's own buttons, px of 1920.
_STORY_SAFE = (270, 1536)
_CANVAS = {"4:5": (1080, 1350), "9:16": (1080, 1920)}
#: Beyond Latin-1, the signs every text face draws. Without a style the render does not report
#: what a face lacks, so only these are let through.
_PLAIN_SIGNS = frozenset("\u2018\u2019\u201c\u201d\u2013\u2014\u2026\u2022\u20ac")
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


def plain_characters(address: str) -> bool:
    return all(
        0x20 <= ord(c) <= 0x7E or 0xA0 <= ord(c) <= 0xFF or c in _PLAIN_SIGNS for c in address
    )


Area = tuple[float, float, float, float]  # x, y, w, h in px of the canvas


def _box(fmt: str, kind: str) -> Area:
    """The box of one block of the recipe: the pin's (the render does not measure it), or the
    one holding the item of that type."""
    width, height = _CANVAS[fmt]
    blocks = _recipes()[Template.LOCATION.value][fmt]["blocks"]
    [x, y, w, h] = next(
        b["box"]
        for b in blocks
        if b["type"] == kind or any(i["type"] == kind for i in b.get("items", ()))
    )
    return (x * width, y * height, w * width, h * height)


def _base_size(fmt: str) -> int:
    blocks = _recipes()[Template.LOCATION.value][fmt]["blocks"]
    return next(i["size"] for b in blocks for i in b.get("items", ()) if i["type"] == "body")


def _overlap(a: Area, b: Area) -> bool:
    return (
        min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]) > 1
        and min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]) > 1
    )


def layout_problem(report: PieceReport, fmt: str) -> str | None:
    """Why this drawing is not shown, from what the render measured. `too_long` and
    `too_wide` are the address's doing (under its recipe's size, or past its box);
    `not_drawn` is anything else: a title that does not fit, something on top of something."""
    layout = report.layout
    if layout is None:
        return "not_drawn"
    width, height = _CANVAS[fmt]
    room = _box(fmt, "body")
    body = next((t for t in layout.texts if t.item == "body"), None)
    if body and body.box[2] > room[2] + 1:
        return "too_wide"
    shrunk = report.smallest_text_scale < 0.999  # no text goes under its recipe's size
    if body and (
        body.cut > 0
        or body.px < _base_size(fmt) - 0.5
        or (shrunk and body.box[3] >= 0.92 * room[3])
    ):
        return "too_long"
    if shrunk:
        return "not_drawn"
    for text in layout.texts:
        x, y, w, h = text.box
        if text.cut > 0 or x < 0 or y < 0 or x + w > width or y + h > height:
            return "not_drawn"
    titles = [t.box[1] for t in layout.texts if t.item == "headline"]
    if layout.logo and titles and min(titles) - (layout.logo[1] + layout.logo[3]) < LOGO_GAP:
        return "not_drawn"
    areas: list[Area] = [t.box for t in layout.texts]
    areas += [layout.logo] if layout.logo else []
    if fmt == "9:16":
        top, bottom = _STORY_SAFE
        if any(y < top or y + h > bottom for _, y, _, h in areas):
            return "not_drawn"
    areas.append(_box(fmt, "icon_feature"))
    if any(_overlap(a, b) for n, a in enumerate(areas) for b in areas[n + 1 :]):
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

    @property
    def text(self) -> str:
        return REFUSALS[self.code]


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


#: Tried in order; the last one is the least a title is read at.
TITLE_SIZES = (100, 90, 80, 72, 64)
#: The sizes a short datum grows to; under the last one it stays at its recipe's size.
GROW_SIZES = (100, 90, 80, 70, 1)
#: Past this many characters an address breaks wherever it balances best.
_SHORT = 40


def fit_drawing[Drawn](
    name: str,
    draw: Callable[[Fit], tuple[Drawn, str | None, bool]],
    differs: Callable[[Fit], bool] = lambda _: False,
) -> tuple[Fit, Drawn, str | None]:
    """Draw until nothing is wrong or there is nothing left to give. `draw` answers the
    drawing, its `layout_problem` and whether the name wrapped; `differs`, whether `tied`
    changes the text. Where it does, a size that fails is tried again without it before any
    other change, so it never costs a piece nor a letter size."""
    fit = Fit(name=name)
    while True:
        drawn, problem, wrapped = draw(fit)
        if wrapped and fit.name:
            fit = Fit()
        elif problem and problem != "missing_characters" and fit.tied and differs(fit):
            fit = replace(fit, tied=False)
        elif problem == "too_wide" and fit.grow_to != GROW_SIZES[-1]:
            fit = replace(fit, grow_to=GROW_SIZES[GROW_SIZES.index(fit.grow_to) + 1], tied=True)
        elif problem == "too_wide" and fit.glued:
            fit = replace(fit, grow_to=GROW_SIZES[0], glued=False, tied=True)
        elif problem == "not_drawn" and fit.title_size != TITLE_SIZES[-1]:
            fit = replace(
                fit, title_size=TITLE_SIZES[TITLE_SIZES.index(fit.title_size) + 1], tied=True
            )
        elif problem in ("too_long", "not_drawn", "too_wide") and fit.name:
            fit = Fit()
        else:
            return fit, drawn, "too_long" if problem == "too_wide" else problem


def styled_document(
    style_document: Mapping[str, Any], template: Template, fmt: str, fit: Fit = Fit()
) -> dict[str, Any]:
    """The brand's drawable document with the template's recipe as its only one: the style
    keeps its look, and nothing of its own recipes or fixed phrases reaches the piece.

    Three drawing rules are on whatever the style says (a ported one asks for none): the logo
    stays whole inside its box, lines come out even, and a least text size, which is also what
    lets the address grow and the drawing be measured."""
    rules = dict(style_document.get("legibility") or {})
    rules.update(contain_logo=True, balance_title=True, min_text_px=rules.get("min_text_px") or 30)
    recipe = json.loads(json.dumps(_recipes()[template.value][fmt]))
    for item in (i for block in recipe["blocks"] for i in block.get("items", ())):
        if item["type"] == "headline":
            item["size"] = fit.title_size
        if "grow_to" in item:
            item["grow_to"] = fit.grow_to
    return {**style_document, "legibility": rules, "recipes": {template.value: recipe}}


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


def info_card_spec(address: str, fmt: str) -> LayerSpec:
    """«Ubicación» for a business with no style. Raises `ValueError` when the address does
    not fit the layout: it is never cut. No title: the block's own label says what it is."""
    return LayerSpec.model_validate(
        {
            "spec_version": SPEC_VERSION,
            "layout_id": LayoutId.INFO_CARD,
            "layout_version": LAYOUT_VERSION,
            "format": fmt,
            "container_color": "surface",
            "info_blocks": info_blocks(address),
        }
    )


def data_sha256(template: Template, data: Mapping[str, str]) -> str:
    canonical = json.dumps({"template": template.value, **data}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()
