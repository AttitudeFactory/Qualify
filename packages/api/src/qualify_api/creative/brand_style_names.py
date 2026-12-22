"""The name of a proposed style (m-25042555). Pure and free.

The owner reads it, so it goes through the same check as any other text: our rules and Haiku. When
it does not pass, or nobody could read it, the style is called by what it looks like: its colours
and what its background and its frame draw (`neutral_names`). A proposal is never lost for its
name.

`only_looks` is the closed vocabulary of a name that states nothing whatever the check calls it.
No word of it is also something a business sells («crema», «menta», «naranja», «vino») or a quality
(«fresco», «puro»).
"""

from __future__ import annotations

import colorsys
import re
from collections.abc import Iterator, Mapping, Sequence
from itertools import product
from typing import Any, Final

from qualify_creative.layer_spec.text_rules import normalise, tokens

#: The `name` of a stored proposal.
SHORTEST: Final = 3
LONGEST: Final = 32

_LINKS = frozenset("a al con de del el en entre la las los sobre un una y".split())
_LOOKS = frozenset(
    "rojo roja rojos rojas amarillo amarilla amarillos amarillas anaranjado anaranjada verde "
    "verdes turquesa celeste azul azules morado morada morados moradas violeta lila rosado rosada "
    "rosa fucsia blanco blanca blancos blancas negro negra negros negras gris grises marron beige "
    "claro clara claros claras oscuro oscura oscuros oscuras intenso intensa palido palida color "
    "colores fondo rayos rayas lineas puntos lunares anillos ondas olas cuadros curvas confeti "
    "franjas circulo circulos arco arcos marco marcos sol luna cielo noche amanecer atardecer luz "
    "sombra letra letras redonda redondas redondo redondos gruesa gruesas fina finas".split()
)

_PATTERNS: Final = {
    "rays": "rayos",
    "rays_rings": "rayos",
    "rings": "anillos",
    "dots": "puntos",
    "stripes": "rayas",
    "grid": "cuadros",
    "waves": "ondas",
    "blobs": "curvas",
    "confetti": "confeti",
}
_FRAMES: Final = {
    "disc": "círculo",
    "arch": "arco",
    "rounded": "marco",
    "blob": "curvas",
    "cutout_glow": "luz",
    "cutout_sun": "sol",
}
#: Where each colour begins, in degrees; before the first one it is red again.
_HUES: Final = (
    (340, "rojo"),
    (292, "fucsia"),
    (255, "morado"),
    (195, "azul"),
    (160, "turquesa"),
    (68, "verde"),
    (42, "amarillo"),
    (12, "anaranjado"),
    (0, "rojo"),
)
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def only_looks(name: str) -> bool:
    """Whether every word of `name` only says how something looks."""
    words = set(tokens(name))
    return bool(words & _LOOKS) and words <= _LOOKS | _LINKS


def colour_name(value: str) -> str:
    """What an owner would call a `#RRGGBB`."""
    red, green, blue = (int(value[i : i + 2], 16) / 255 for i in (1, 3, 5))
    hue, light, _ = colorsys.rgb_to_hls(red, green, blue)
    degrees, chroma = hue * 360, max(red, green, blue) - min(red, green, blue)
    if light >= 0.93:
        return "blanco"
    if light <= 0.1:
        return "negro"
    shade = " claro" if light >= 0.72 else " oscuro" if light <= 0.28 else ""
    if chroma < 0.08:
        return f"gris{shade}"
    name = next(name for start, name in _HUES if degrees >= start)
    if light >= 0.72:
        if chroma < 0.25 and 20 <= degrees < 68:
            return "beige"
        if name in ("rojo", "fucsia"):
            return "rosado"
        if name == "azul":
            return "celeste"
    if name == "anaranjado" and light < 0.36:
        return "marrón"
    return f"{name}{shade}"


def _descriptions(raw: Mapping[str, Any]) -> Iterator[str]:
    """What a proposal looks like, the simplest words first."""
    colours = raw["colors"]
    ground, *others = (
        colour_name(colours[role]) for role in ("background", "accent", "pop", "surface", "ink")
    )
    pattern = _PATTERNS.get((raw.get("background") or {}).get("variant", ""), "")
    frame = _FRAMES.get(((raw["components"].get("product_frame") or {}).get("variant", "")), "")
    pairs = [f"{ground} y {other}" for other in dict.fromkeys(others) if other != ground]
    drawn = [f" con {what}" for what in (pattern, frame) if what]
    yield from pairs[:1]
    yield from (f"{ground}{what}" for what in drawn)
    yield from (f"{pair}{what}" for pair, what in product(pairs, drawn))
    yield from pairs[1:]
    yield from (f"fondo {ground}{what}" for what in (*drawn, ""))
    ends = [(what, end) for what in (pattern, frame) for end in _ENDS if what and what != end]
    yield from (f"{ground} con {what} y {end}" for what, end in ends)
    yield from (f"{ground} con {end}" for end in _ENDS)


#: Every style has letters and a light and a dark side: there is always one more name.
_ENDS: Final = ("letras", "luz", "sombra", "color")


def _neutral(raw: Any, taken: set[str]) -> str | None:
    try:
        found = list(_descriptions(raw)) if _coloured(raw) else []
    except (AttributeError, KeyError, TypeError):
        return None  # not a proposal: the validator says why
    fits = [text for text in found if len(text) <= LONGEST]
    text = next((text for text in fits if normalise(text) not in taken), None)
    return text and text[0].upper() + text[1:]


def _coloured(raw: Any) -> bool:
    roles = ("background", "accent", "pop", "surface", "ink")
    return all(_HEX.fullmatch(str(raw["colors"][role])) for role in roles)


def neutral_names(raws: Sequence[Any], seen: Sequence[str] = ()) -> list[str | None]:
    """What each proposal of an answer is called if its own name does not pass: a different name
    for each one, that no other proposal has and the business has not seen. None: it has no
    colours to be named after."""
    own = {normalise(raw["name"]) for raw in raws if isinstance(raw, dict) and _is_text(raw)}
    taken = own | {normalise(name) for name in seen}
    names = []
    for raw in raws:
        name = _neutral(raw, taken) or _neutral(raw, own | {normalise(n) for n in names if n})
        names.append(name)
        taken |= {normalise(name)} if name else set()
    return names


def _is_text(raw: Mapping[str, Any]) -> bool:
    return isinstance(raw.get("name"), str)
