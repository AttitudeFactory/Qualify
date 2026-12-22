"""Do real product names fit whole in the style's recipes? Free: it runs `offers` and `fitting`,
what the product decides before paying, and no model.

    just eval-capa-estilo-nombres --names <file outside the repo>

The file is `{"<business>": ["<name>", ...]}`. Only counts are printed: the names belong to the
businesses and the repo is public. The rule is in README.md, «Los nombres que caben».
"""

from __future__ import annotations

import argparse
import copy
import json
import math
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import run as bench
from qualify_creative.brand_system.library import LIBRARY_VERSION, load_fonts, load_library
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem

from qualify_api.creative.brand_style import ActiveStyle
from qualify_api.creative.image_pipeline.layer import PRODUCT_PROMOTION
from qualify_api.creative.image_pipeline.style_layer import (
    STYLE_PROMPT_VERSION,
    drawable_document,
    fitting,
    offers,
)

FORMATS = ("4:5", "9:16")
#: of the names, those that need a recipe with the whole name in every format
FIT = Decimal("0.90")
#: under this many names the count is a sample and decides nothing
ENOUGH = 30
REPO = Path(__file__).resolve().parents[4]


def with_face(style: ActiveStyle, family: str) -> ActiveStyle:
    """The style with its titles in another face of the closed list, in its heaviest weight."""
    document = copy.deepcopy(style.doc)
    weight = max(load_fonts(load_library().fonts_version).families[family].weights)
    document["typography"]["display"] |= {"family": family, "weight": weight}
    return replace(style, doc=document)


def name_fits(style: ActiveStyle) -> Callable[[str, str], bool]:
    """Whether a product's whole name gets a recipe of the style, by name and format."""
    document = drawable_document(style)
    system = BrandVisualSystem.model_validate(document)

    def fits(name: str, format_: str) -> bool:
        product = {"name": name, "price": "$22.000", "currency": "COP"}
        case: dict[str, Any] = {"format": format_, "piece_type": PRODUCT_PROMOTION, "topic": name}
        case |= {"brand": "Negocio", "sector": "comida", "style": "este", "product": product}
        found, _ = offers(bench.style_request(case, {"este": style}, None), system)
        return bool(fitting(document, found)[0])

    return fits


def count(names: list[str], styles: list[ActiveStyle]) -> dict[str, set[str]]:
    """By format, the names that fit in every one of the styles."""
    readers = [name_fits(style) for style in styles]
    return {f: {n for n in names if all(fits(n, f) for fits in readers)} for f in FORMATS}


def judged(fit: int, names: int) -> str:
    if names < ENOUGH:
        return "MUESTRA: no decide"
    return "PASA" if fit >= math.ceil(FIT * names) else "NO PASA"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--names", type=Path, required=True)
    path = parser.parse_args(argv).names.resolve()
    if path.is_relative_to(REPO):
        print("the names never go into the repo")
        return 2
    given: dict[str, list[str]] = json.loads(path.read_text("utf-8"))
    names = list(dict.fromkeys(name for some in given.values() for name in some))
    styles = bench.load_styles(bench.HERE / "styles.json")
    styles.pop(bench.PORTED)  # one business's own recipes: no library has them
    faces = load_fonts(load_library().fonts_version).families
    longest = max(map(len, names), default=0)
    print(f"{STYLE_PROMPT_VERSION}, library {LIBRARY_VERSION}, {len(styles)} styles")
    print(f"{len(names)} names, by business {[len(some) for some in given.values()]}")
    print(f"longest: {longest} characters")
    every = [with_face(style, face) for style in styles.values() for face in faces]
    own, worst = count(names, list(styles.values())), count(names, every)
    for f in FORMATS:
        print(
            f"{f}: {len(own[f])}/{len(names)}, in every one of {len(faces)} faces {len(worst[f])}"
        )
    both = len(set.intersection(*own.values()))
    print(f"both formats: {both}/{len(names)}, {judged(both, len(names))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
