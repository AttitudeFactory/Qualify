"""Whether a business sells food, from «Tu marca» (spec §2.1 of the chats, m-25042561)."""

from __future__ import annotations

import unicodedata

_FOOD_WORDS = (
    "comida",
    "restaur",
    "gastronom",
    "cocina",
    "shawarma",
    "helad",
    "yogur",
    "cafe",
    "panader",
    "pasteler",
    "reposter",
    "postre",
    "pizz",
    "hamburgues",
    "arepa",
    "empanad",
    "ensalad",
    "almuerzo",
    "sushi",
    "pollo",
    "parrill",
    "asado",
    "bebida",
    "jugo",
)
#: `brand_kit_details.connect.sector` niche key (`referentes.discovery_seed.NICHE_LABELS`).
FOOD_SECTOR = "food_drink"


def fold_text(text: str) -> str:
    folded = unicodedata.normalize("NFKD", (text or "").casefold())
    return "".join(ch for ch in folded if not unicodedata.combining(ch))


def is_food_business(sector: str, rubro: str = "") -> bool:
    """«¿Te lo preparo?» or «¿Te interesa?» (spec §2.1): a food business is one whose
    «Tu marca» niche is «Comida y bebida», or whose own words for its rubro name food.
    Unknown means not food — the neutral question never sounds wrong."""
    if (sector or "").strip() == FOOD_SECTOR:
        return True
    plain = fold_text(rubro)
    return any(word in plain for word in _FOOD_WORDS)
