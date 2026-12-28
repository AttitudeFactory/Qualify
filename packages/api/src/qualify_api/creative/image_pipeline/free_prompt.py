"""What Claude reads to design a piece freely, and to review its own drawing.

The eval (`packages/api/evals/diseno_libre`) and the product send the same words: a change here is
a new `PROMPT_VERSION`, and is measured there before it goes on for a business.
"""

from __future__ import annotations

import base64
import io
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from PIL import Image, ImageOps

from qualify_api.claude_tools import ModelConfig

MODEL = ModelConfig("claude-opus-5-6", effort="medium")
#: v1 is what the blind test measured. v2 only says the rules the checks gained afterwards
PROMPT_VERSION = "diseno-libre-v2"
#: every call of one piece together
PIECE_USD = Decimal("0.75")
MAX_REVIEWS = 3
#: thinking and answer together; lowered to what the money left can pay, never under the minimum
MAX_TOKENS, MIN_TOKENS = 16_000, 6_000
CALL_EDGE_PX = 1200

SYSTEM = """Eres director de arte y diseñador de una marca pequeña. Diseñas una pieza de Instagram \
como un documento HTML completo con CSS propio. La meta: una pieza que detenga el dedo, que se vea \
hecha por un estudio y no por una plantilla. Tienes libertad creativa total: composición, \
tipografía, color, recortes, capas, formas y SVG en línea son decisión tuya.

Exigencia: una idea clara, el producto como protagonista, jerarquía que se entiende en un segundo, \
texto legible en un teléfono, buen contraste, sin espacio muerto ni cortes accidentales, fiel a la \
marca.

Datos: todo precio, hora, dirección, peso o cualquier otro dato se escribe como {{clave}} usando \
solo las claves recibidas, y solo en texto visible. Dos claves nunca van pegadas: sepáralas con \
palabras o ponlas en bloques distintos. La palabra o la «x» que separa dos cifras va del mismo \
color que ellas y opaca. Nunca escribas una cifra tú, ni en el texto ni \
en CSS. No inventes datos, promesas, ofertas ni cualidades que no te hayan dado, tampoco en \
palabras («diez mil», «dos por uno»). De una pieza de referencia se toma el estilo, nunca \
sus frases.

Texto: español neutro, trato de «tú», sin emojis.

Técnica:
- El lienzo mide exactamente el tamaño indicado; nada se desplaza.
- Todo el CSS en un solo <style> o en atributos style. Sin JavaScript, enlaces externos, rutas de \
archivo, @import ni @font-face. Sin comentarios ni barras invertidas en el CSS.
- Imágenes: solo las asset:NOMBRE recibidas, en src, href de SVG o url().
- Las fuentes de la marca ya están cargadas: úsalas por su nombre de familia.
- El CSS no escribe texto: sin contadores ni listas numeradas, y content solo vacío o con un \
símbolo.

Responde con el documento completo en un único bloque ```html."""

REVIEW = """Mira el PNG de tu pieza como un director de arte exigente: jerarquía, el producto como \
protagonista, espacio desperdiciado, recortes, contraste, legibilidad en un teléfono y coherencia \
con la marca. Di en pocas líneas qué falla y devuelve el documento corregido completo en un bloque \
```html. Si ya no hay nada que mejorar, no devuelvas HTML y termina con una línea que diga solo \
approved."""


@dataclass(frozen=True)
class Photo:
    """A file the design may place, by its name."""

    name: str
    data: bytes
    about: str = ""


@dataclass(frozen=True)
class Order:
    """One piece, as the designer receives it. `facts`: key -> the exact text it becomes."""

    request: str
    size: tuple[int, int]
    #: x0, y0, x1, y1 where Instagram covers nothing
    safe: tuple[int, int, int, int]
    brand: str
    palette: Any
    families: Sequence[str]
    facts: Mapping[str, str]
    logo: bytes | None
    photos: Sequence[Photo] = ()
    #: pieces of the brand whose look is followed
    examples: Sequence[bytes] = ()
    #: the key of the price the owner asked for
    price_key: str | None = None


def _text(value: str) -> dict[str, Any]:
    return {"type": "text", "text": value}


def image_block(data: bytes) -> dict[str, Any]:
    """As the model sees it: at most `CALL_EDGE_PX` on its long edge."""
    with Image.open(io.BytesIO(data)) as opened:
        image = ImageOps.exif_transpose(opened)
        image.thumbnail((CALL_EDGE_PX, CALL_EDGE_PX))
        alpha = image.mode in ("RGBA", "LA") or "transparency" in image.info
        out = io.BytesIO()
        if alpha:
            image.convert("RGBA").save(out, "PNG")
        else:
            image.convert("RGB").save(out, "JPEG", quality=90)
    source = {
        "type": "base64",
        "media_type": "image/png" if alpha else "image/jpeg",
        "data": base64.b64encode(out.getvalue()).decode(),
    }
    return {"type": "image", "source": source}


def brief(order: Order) -> list[dict[str, Any]]:
    width, height = order.size
    left, top, right, bottom = order.safe
    facts = "\n".join(f"- {{{{{key}}}}} = {value}" for key, value in order.facts.items())
    price = (
        f"\nEl pedido lleva precio: {{{{{order.price_key}}}}} se ve entero, sin nada encima y "
        "dentro de la zona segura."
        if order.price_key
        else ""
    )
    blocks = [
        _text(
            f"Pedido del cliente: {order.request}\nLienzo: {width}x{height} px\n"
            f"Zona segura para los textos: de x={left} a x={right} y de y={top} a y={bottom}\n"
            f"Marca: {order.brand}\n"
            f"Paleta: {json.dumps(order.palette, ensure_ascii=False)}\n"
            f"Familias de fuente cargadas: {', '.join(order.families)}\n"
            f"Datos disponibles (escribe la clave, no el valor):\n{facts or '- ninguno'}{price}"
        )
    ]
    if order.logo:
        blocks += [_text("Logo (asset:logo):"), image_block(order.logo)]
    else:
        blocks.append(_text("No hay logo: si hace falta, escribe el nombre de la marca."))
    for example in order.examples:
        blocks += [
            _text("Pieza de referencia de la marca (no se inserta ni se copian sus frases):"),
            image_block(example),
        ]
    for photo in order.photos:
        blocks += [_text(f"Foto asset:{photo.name}: {photo.about}"), image_block(photo.data)]
    return blocks


def first_turn(order: Order) -> list[dict[str, Any]]:
    return [*brief(order), _text("Diseña la pieza.")]


def review_turn(
    order: Order, document: str, drawing: bytes | None, problems: Sequence[str]
) -> list[dict[str, Any]]:
    """`drawing`: the PNG or JPEG of `document`; None when it was not drawn."""
    content = [*brief(order), _text(f"Tu HTML actual:\n```html\n{document}\n```")]
    if drawing:
        content += [_text("Así se ve:"), image_block(drawing)]
    found = "\n".join(f"- {problem}" for problem in problems) or "- ninguno"
    content.append(_text(f"Problemas que debes corregir:\n{found}\n\n{REVIEW}"))
    return content


__all__ = [
    "CALL_EDGE_PX",
    "MAX_REVIEWS",
    "MAX_TOKENS",
    "MIN_TOKENS",
    "MODEL",
    "PIECE_USD",
    "PROMPT_VERSION",
    "REVIEW",
    "SYSTEM",
    "Order",
    "Photo",
    "brief",
    "first_turn",
    "image_block",
    "review_turn",
]
