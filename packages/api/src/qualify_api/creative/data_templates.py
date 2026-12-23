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
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from importlib import resources
from typing import Any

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
    "no_address": "Agrega tu dirección en Tu marca para crear esta plantilla.",
    "too_long": "Tu dirección es muy larga para este diseño. Escríbela más corta en Tu marca "
    "y vuelve a crearla.",
    "missing_characters": "Tu dirección tiene un signo que tu letra no puede dibujar. Cámbialo "
    "en Tu marca y vuelve a crearla.",
    "not_drawn": "No pudimos crear la plantilla. Inténtalo de nuevo.",
}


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


def styled_document(
    style_document: Mapping[str, Any], template: Template, fmt: str
) -> dict[str, Any]:
    """The brand's drawable document with the template's recipe as its only one: the style
    keeps its look, and nothing of its own recipes or fixed phrases reaches the piece."""
    return {**style_document, "recipes": {template.value: _recipes()[template.value][fmt]}}


def location_content(address: str, logo: str | None) -> dict[str, Any]:
    """The slot data of «Ubicación» for the system recipe."""
    content: dict[str, Any] = {"brand": {"logo": logo}} if logo else {}
    content[Template.LOCATION.value] = {"title": TITLES[Template.LOCATION], "address": address}
    return content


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
