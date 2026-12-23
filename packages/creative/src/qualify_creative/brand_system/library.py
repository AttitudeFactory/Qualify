"""The versioned data a style is validated and compiled against: ``recipe_library.vN.json``
(the team's geometry) and ``fonts.vN.json`` (the closed font list).

A published version is never edited in place: a change is ``vN+1`` (a test pins each file's
hash). A style version stores the ``library_version`` it was validated with, and the library
pins the font list it goes with.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from qualify_creative.brand_system.ported_v0 import Format, Legibility, Recipe

HERE = Path(__file__).parent
#: The version new proposals are written with. A stored style keeps its own ``library_version``.
LIBRARY_VERSION = 3
FONTS_VERSION = 1
#: Spanish glyphs every family must cover (uppercase too: a face may be set in caps).
REQUIRED_GLYPHS = "ñÑ¿¡áéíóúüÁÉÍÓÚÜ"


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FontFamily(_Frozen):
    license: Literal["OFL-1.1", "Apache-2.0"]
    weights: list[int] = Field(min_length=1)
    glyphs: str


class FontList(_Frozen):
    version: int
    source: str
    families: dict[str, FontFamily]


class Variant(_Frozen):
    id: str
    piece: Literal["product_hero", "hours", "story"]
    format: Format
    summary: str
    requires: list[str]
    recipe: dict


class Companion(_Frozen):
    """A piece no proposal chooses: a style gets it with the layout of the same family it chose
    for ``follows`` (``product_hero.side`` brings ``product_square.side``)."""

    id: str
    piece: Literal[
        "product_square",
        "product_story",
        "idea",
        "idea_square",
        "idea_photo",
        "idea_photo_square",
    ]
    follows: Literal["product_hero", "story"]
    format: Format
    summary: str
    requires: list[str]
    recipe: dict


class LayoutLimits(_Frozen):
    """What the render gate accepts of the boxes measured on the drawn piece. Shares are 0-1."""

    text_on_logo: float = Field(description="Of the logo, covered by any text.")
    text_on_product: float = Field(description="Of the product, covered by titles and labels.")
    crossed_text: float = Field(description="Of one title or label, lying on the product.")
    stamp_on_product: float = Field(description="Of the product, covered by its own stamp.")
    hidden_cutout: float = Field(description="Of a cut-out product, not seen.")
    clear_photo: float = Field(description="Least share of a text_over photo left in sight.")
    title_contrast: float = Field(description="Least contrast of large text over a photo.")
    text_contrast: float = Field(description="Least contrast of small text over a photo.")
    story_safe_y: tuple[int, int] = Field(description="9:16: logo and texts stay inside, in px.")


class Library(_Frozen):
    library_version: int
    fonts_version: int
    min_text_scale: float = Field(
        gt=0, le=1, description="Render gate: a text block shrunk below this discards."
    )
    legibility: Legibility | None = Field(
        default=None, description="Copied into every document compiled with this version."
    )
    layout: LayoutLimits | None = Field(
        default=None, description="None = this version predates the measured boxes."
    )
    variants: list[Variant] = Field(description="What a proposal chooses from.")
    companions: list[Companion] = Field(
        default_factory=list, description="What comes with a choice; none before v3."
    )

    def variant(self, variant_id: str) -> Variant | None:
        return next((v for v in self.variants if v.id == variant_id), None)

    def companions_of(self, chosen: Mapping[str, str]) -> list[Companion]:
        """What a style gets with the variant it chose for each piece."""
        families = {(piece, variant.partition(".")[2]) for piece, variant in chosen.items()}
        return [c for c in self.companions if (c.follows, c.id.partition(".")[2]) in families]


@lru_cache
def load_library(version: int = LIBRARY_VERSION) -> Library:
    path = HERE / f"recipe_library.v{version}.json"
    library = Library.model_validate_json(path.read_text(encoding="utf-8"))
    for variant in (*library.variants, *library.companions):
        Recipe.model_validate(variant.recipe)  # a broken recipe never loads
    return library


@lru_cache
def load_fonts(version: int = FONTS_VERSION) -> FontList:
    return FontList.model_validate_json((HERE / f"fonts.v{version}.json").read_text("utf-8"))
