"""The name of a proposed style (m-25042555). Pure and free.

The owner reads it to tell four options apart; no piece draws it. It goes through the same check as
any other text: our rules and Haiku. When it does not pass, or nobody could read it, the style is
called by what the eye sees: its main colour and the character of its letters («Amarillo alegre»),
«Noche …» if it is dark (`neutral_names`). A proposal is never lost for its name.

`only_looks` is the closed vocabulary of a name that states nothing whatever the check calls it.
No word of it is also something a business sells or how it is made («menta», «caramelo», «brasa»,
«naranja», «vino») nor a quality of it («fresco», «puro», «dulce»): a food business called «Caramelo
rosado» would say more than a colour. «Crema» is the exception: it is how anybody calls that colour,
and «blanco» is not what the eye sees.
"""

from __future__ import annotations

import colorsys
import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from itertools import product
from typing import Any, Final

from qualify_creative.layer_spec.text_rules import normalise, tokens

#: The `name` of a stored proposal.
SHORTEST: Final = 3
LONGEST: Final = 32

_LINKS = frozenset("a al con de del el en entre la las los sobre un una y".split())
_LOOKS = frozenset(
    "rojo roja rojos rojas amarillo amarilla amarillos amarillas anaranjado anaranjada verde "
    "verdes turquesa turquesas celeste celestes azul azules morado morada morados moradas "
    "violeta violetas lila lilas rosado rosada rosados rosadas "
    "rosa fucsia crema blanco blanca blancos blancas negro negra negros negras gris grises marron "
    "beige claro clara claros claras oscuro oscura oscuros oscuras intenso intensa palido palida "
    "color colores fondo rayos rayas lineas puntos lunares anillos ondas olas cuadros curvas "
    "confeti franjas circulo circulos arco arcos marco marcos sol luna cielo noche amanecer "
    "atardecer luz sombra letra letras redonda redondas redondo redondos gruesa gruesas fina finas "
    "mediodia tarde burbuja burbujas neon fiesta alegre alegres suave suaves firme firmes elegante "
    "elegantes moderno moderna retro amable amables tranquilo tranquila sereno serena vivo viva "
    "brillante brillantes".split()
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
#: What the letters of the titles look like, in a word of the owner's.
_CHARACTERS: Final = {
    "alegre": "Baloo 2|Chewy|Fredoka|Lilita One|Paytone One|Peralta|Sour Gummy|Titan One",
    "firme": "Anton|Archivo Black|Barlow Condensed|Bebas Neue|Bungee|Dela Gothic One|Oswald",
    "elegante": "Abril Fatface|DM Serif Display|Fraunces|Lora|Playfair Display|Young Serif",
    "amable": "Caveat|Kalam|Lobster|Pacifico|Permanent Marker",
    "retro": "Righteous|Shrikhand",
    "suave": "Comfortaa|Nunito|Quicksand",
}
#: Every other face is a plain one.
_PLAIN: Final = "moderno"
#: A colour beside «Noche».
_NIGHT: Final = {
    "rojo": "roja",
    "amarillo": "amarilla",
    "anaranjado": "anaranjada",
    "morado": "morada",
    "rosado": "rosada",
    "blanco": "blanca",
    "negro": "negra",
}
#: They say little of a style: the next colour names it.
_NEUTRALS: Final = frozenset({"blanco", "negro", "gris", "beige"})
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
    if light >= 0.86 and 20 <= degrees < 68 and 0.04 <= chroma < 0.25:
        return "crema"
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
        if name in ("azul", "morado"):
            return "celeste" if name == "azul" else "lila"
    if name == "anaranjado" and light < 0.36:
        return "marrón"
    return f"{name}{shade}"


def character(family: str) -> str:
    """How the letters of `family` look."""
    return next((c for c, faces in _CHARACTERS.items() if family in faces.split("|")), _PLAIN)


def _characters(raw: Mapping[str, Any]) -> Iterator[str]:
    """Two or three words: the colour that fills the piece and the character of its letters."""
    full = [colour_name(raw["colors"][role]) for role in ("background", "accent", "pop")]
    names = list(dict.fromkeys(name.split()[0] for name in full))
    telling = [name for name in names if name not in _NEUTRALS] or names
    letters = character(str((raw.get("typography") or {}).get("display", {}).get("family")))
    pattern = _PATTERNS.get((raw.get("background") or {}).get("variant", ""), "")
    if full[0].endswith(("oscuro", "negro")):
        yield f"noche {_NIGHT.get(telling[0], telling[0])}"
    if names[0] in ("negro", "gris"):
        yield from (f"{names[0]} y {name}" for name in telling[:1])
    yield from (f"{name} {letters}" for name in telling[:1])
    yield from (f"{names[0]} y {name}" for name in telling[:1] if name != names[0])
    yield from (f"{name} con {pattern}" for name in telling[:1] if pattern)


def _descriptions(raw: Mapping[str, Any]) -> Iterator[str]:
    """What a proposal looks like, the words an owner would say first."""
    colours = raw["colors"]
    yield from _characters(raw)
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


def _neutral(raw: Any, taken: set[str], begun: Collection[str] = ()) -> str | None:
    """The first description that is not in `taken`. `begun`: the colours that open the name of
    another style; one of them opens this one only when nothing else says it in a few words."""
    try:
        found = list(_descriptions(raw)) if _coloured(raw) else []
        short = list(_characters(raw)) if found else []
    except (AttributeError, KeyError, TypeError):
        return None  # not a proposal: the validator says why
    fits = [text for text in found if len(text) <= LONGEST and normalise(text) not in taken]
    apart = (text for text in short if text in fits and text.split()[0] not in begun)
    text = next(apart, None) or next(iter(fits), None)
    return text and text[0].upper() + text[1:]


def _fills(raw: Any) -> str:
    """The colour that fills the piece, or nothing if it is a neutral one."""
    try:
        name = colour_name(raw["colors"]["background"]).split()[0] if _coloured(raw) else ""
    except (KeyError, TypeError):
        return ""
    return "" if name in _NEUTRALS else name


def likeness(one: Mapping[str, Any], other: Mapping[str, Any]) -> int:
    """How much two proposals look alike at a glance, from 0 to 5: the character of the letters,
    both light or both dark, and the colours they share."""
    looks = [
        (
            character(str(raw["typography"]["display"]["family"])),
            colour_name(raw["colors"]["background"]).endswith(("oscuro", "negro")),
            {
                colour_name(raw["colors"][role]).split()[0]
                for role in ("background", "accent", "pop")
            },
        )
        for raw in (one, other)
    ]
    (letters, dark, colours), (letters_too, dark_too, colours_too) = looks
    return (letters == letters_too) + (dark == dark_too) + len(colours & colours_too)


def _coloured(raw: Any) -> bool:
    roles = ("background", "accent", "pop", "surface", "ink")
    return all(_HEX.fullmatch(str(raw["colors"][role])) for role in roles)


def neutral_names(raws: Sequence[Any], seen: Sequence[str] = ()) -> list[str | None]:
    """What each proposal of an answer is called if its own name does not pass: a different name
    for each one, that no other proposal has and the business has not seen. None: it has no
    colours to be named after."""
    own = {normalise(raw["name"]) for raw in raws if isinstance(raw, dict) and _is_text(raw)}
    taken = own | {normalise(name) for name in seen}
    names: list[str | None] = []
    for at, raw in enumerate(raws):
        # the names that stay whatever the check says, the ones given, and the colours to come
        begun = {name.split()[0] for name in own if only_looks(name)}
        begun |= {normalise(name).split()[0] for name in names if name}
        begun |= {_fills(other) for i, other in enumerate(raws) if i != at}
        given = {normalise(name) for name in names if name}
        name = _neutral(raw, taken | given, begun) or _neutral(raw, own | given)
        names.append(name)
    return names


def _is_text(raw: Mapping[str, Any]) -> bool:
    return isinstance(raw.get("name"), str)
