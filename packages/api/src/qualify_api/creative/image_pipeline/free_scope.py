"""Which pieces Claude designs freely («Diseño libre», docs/plan-diseno-libre.md §2).

One image, 4:5 or 9:16, with the owner's photos or none. Nothing here makes a photo: a request that
describes one («un shawarma sobre una mesa de madera») needs an image model and keeps today's path.
That is told by plain rules over the owner's words, so the same request always goes the same way and
nothing is paid to decide it. In doubt it is a scene: today's path can make both. Asking for «una
foto» or «una imagen» of the product is not a scene (every piece is one), nor is «en un plato»
(how it is served): what counts is a place, a light, a camera or somebody in it.
"""

from __future__ import annotations

import re
import unicodedata

from qualify_creative.enums import AdImageMode, ContentFormat, ContentKind
from qualify_creative.render.free_still import SIZE_FOR_FORMAT
from qualify_creative.schemas import ContentBrief

_SURFACES = (
    "mesa|mesas|mesita|mesada|tabla|barra|mostrador|mantel|madera|marmol|piedra|"
    "pizarra|arena|cesped|pasto|piso|suelo|repisa|estante|pedestal|podio|silla|sofa|cama|roca|nubes"
)
_PLACES = (
    "playa|parque|jardin|bosque|montana|montanas|campo|selva|desierto|rio|lago|mar|ciudad|estudio|"
    "cocina|comedor|sala|habitacion|oficina|patio|balcon|terraza|calle|carretera|atardecer|amanecer"
)
_PEOPLE = (
    "mujer|mujeres|hombre|hombres|chica|chicas|chico|chicos|nina|nino|ninas|ninos|senora|senor|"
    "familia|pareja|amigos|amigas|persona|personas|modelo|chef|cocinero|cocinera|mesero|mesera|"
    "cliente|clientes"
)
_SCENE = re.compile(
    "|".join(
        (
            r"(?<!a )\bfondos?\b(?! de (?:pantalla|inversion|empleados))",
            r"\b(?:escena|escenario|ambiente|ambientacion|primer(?:os)? planos?|plano cenital|"
            r"iluminacion|iluminad[oa]s?|desenfocad[oa]s?|bokeh|sombras?|contraluz)\b",
            r"\bluz (?:calida|natural|suave|tenue|dorada|del?|baja|de)\b",
            r"\b(?:foto|fotografia|imagen|toma|vista) (?:desde|aerea|cenital|realista)\b",
            r"\b(?:toma|vista|retrato|dibujo|ilustracion) (?:de|del|con|en)\b",
            r"\bvist[oa]s? desde\b|\brodead[oa]s? de\b|\bflotando\b|\bsalpicaduras?\b",
            # «sobre una mesa rústica», «sobre madera»
            rf"\b(?:sobre|encima de) (?:(?:una?|la|el|las|los|unas|unos) )?"
            rf"(?:{_SURFACES}|bandeja|plato)\b",
            rf"\b(?:en|frente a|junto a|al lado de) (?:una?|unas|unos) (?:\w+ ){{0,2}}?"
            rf"(?:{_SURFACES}|{_PLACES})\b",
            r"\ben (?:la playa|el parque|el bosque|la selva|la montana|el jardin|el campo|"
            r"el desierto|un paisaje)\b",
            # somebody in the photo; «para una familia» is who it is for
            rf"(?<!para )(?<!de )\b(?:una?|unas|unos) (?:\w+ )?(?:{_PEOPLE})\b",
            rf"\b(?:foto|fotografia|imagen) de (?:una?|unas|unos) (?:\w+ )?(?:{_PEOPLE})\b",
            # «lleva dos amigos y paga uno» is an offer: a number of them has to be doing something
            rf"\b(?:dos|tres|cuatro) (?:\w+ )?(?:{_PEOPLE}) (?:\w+[aei]ndo|sentad[oa]s|con|en)\b",
            r"\b(?:manos?|alguien|gente|personas) (?:sosteniendo|sostiene|agarrando|comiendo|"
            r"sirviendo|tomando|cocinando|sonriendo|disfrutando|con)\b|\buna mano\b",
        )
    )
)


def _plain(text: str) -> str:
    letters = unicodedata.normalize("NFD", text.lower())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


def describes_a_scene(text: str) -> bool:
    """Whether the request asks for a photo that somebody would have to make."""
    return _SCENE.search(_plain(text)) is not None


def why_not_free(brief: ContentBrief) -> str | None:
    """Why this piece cannot be designed freely, whatever the switch says; None: it can."""
    media = brief.media
    if brief.kind is not ContentKind.STATIC_FLYER or media.carousel:
        return "not_one_image"
    if (
        brief.format.aspect_ratio not in SIZE_FOR_FORMAT
        or brief.format is ContentFormat.REELS_9_16  # a video
    ):
        return "format"
    if media.ad_mode is AdImageMode.OWN_PHOTO:
        return None  # their text says what the piece says, never how a photo would be
    if media.background_key or media.ad_mode in (AdImageMode.BACKGROUND, AdImageMode.BOTH):
        return "background"
    if media.brand_element_keys:  # a mascot goes inside a generated photo
        return "brand_element"
    if any(map(describes_a_scene, (media.scene_prompt, brief.topic))):
        return "scene"
    return None


def takes_free_design(brief: ContentBrief) -> bool:
    return why_not_free(brief) is None


__all__ = ["describes_a_scene", "takes_free_design", "why_not_free"]
