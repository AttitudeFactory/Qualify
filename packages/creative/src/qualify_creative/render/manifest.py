"""Template manifest — CONTRACT.md §1, as a pydantic model.

A manifest is the template's public face: which ports it takes, which outputs it yields,
how long a render takes. It is versioned and immutable once published: a change bumps
`version`, and every piece ever rendered keeps `(id, version)` in its provenance, which is
what makes "template v2 outperforms v1" a query instead of an anecdote (design D16).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PortType(StrEnum):
    STRING = "string"
    NUMBER = "number"
    BOOLEAN = "boolean"
    IMAGE = "image"
    IMAGE_LIST = "image[]"
    VIDEO = "video"
    BRAND_KIT = "brand_kit"
    PRODUCT_LIST = "product[]"
    #: `layer_still` (m-25017285): the LayerSpec of ADR 49, checked by the service against
    #: the manifest's `layer_catalog` for the format of each requested port.
    LAYER_SPEC = "layer_spec"
    #: `brand_still` (m-25042547, ADR 52): the brand style (schema ``ported_v0``), the id of one
    #: of its recipes and the owner's slot data; the service validates the style against the
    #: exported JSON schema (``qualify_creative.brand_system.schema``).
    BRAND_VISUAL_SYSTEM = "brand_visual_system"
    RECIPE_ID = "recipe_id"
    SLOT_DATA = "slot_data"
    #: `free_still` (docs/plan-diseno-libre.md): the sanitized HTML of one design, its photos by
    #: name and its bundled font families. See `qualify_creative.render.free_still`.
    FREE_HTML = "free_html"
    IMAGE_MAP = "image_map"
    FONT_FAMILIES = "font_families"


class OutputKind(StrEnum):
    VIDEO = "video"
    STILL = "still"


class InputPort(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    type: PortType
    optional: bool = False
    #: `string`: max characters. `image[]` / `product[]`: max items.
    max: int | None = Field(default=None, ge=1)
    #: `image[]` / `product[]`: min items.
    min: int | None = Field(default=None, ge=0)
    #: `string`: the only values accepted.
    enum: tuple[str, ...] | None = None

    @model_validator(mode="after")
    def _bounds(self) -> InputPort:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("port min cannot exceed max")
        if self.enum is not None and self.type is not PortType.STRING:
            raise ValueError("enum applies to string ports only")
        return self

    @property
    def is_list(self) -> bool:
        return self.type in (PortType.IMAGE_LIST, PortType.PRODUCT_LIST)


class OutputPort(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: OutputKind
    width: int = Field(ge=16)
    height: int = Field(ge=16)
    #: The Remotion composition id, `<template-id>-v<version>--<port>` (CONTRACT §3; Remotion
    #: only allows letters, digits and hyphens in an id, so underscores become hyphens).
    composition: str
    #: `layer_still`: the catalog format this port renders (`4:5`, `1:1`, `9:16`).
    format: str | None = None

    @property
    def aspect_ratio(self) -> str:
        return _aspect(self.width, self.height)

    @property
    def media_type(self) -> str:
        """The `image_assets.media_type` value this output lands as."""
        return "video" if self.kind is OutputKind.VIDEO else "image"

    @property
    def extension(self) -> str:
        return "mp4" if self.kind is OutputKind.VIDEO else "png"


class DurationSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    #: `script` — derived from the texts/photos by the composition; `fixed` — `min_sec`.
    from_: str = Field(default="script", alias="from")
    min_sec: float = Field(default=8, gt=0)
    max_sec: float = Field(default=30, gt=0)

    @model_validator(mode="after")
    def _range(self) -> DurationSpec:
        if self.min_sec > self.max_sec:
            raise ValueError("duration min_sec cannot exceed max_sec")
        return self


class CostModel(BaseModel):
    """Render TIME, not money (CONTRACT §1): the service runs on our own machine."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seconds_per_video_sec: float = Field(default=2.0, ge=0)
    seconds_per_still: float = Field(default=4.0, ge=0)

    def eta_seconds(self, outputs: dict[str, OutputPort], video_duration_sec: float) -> float:
        total = 0.0
        for port in outputs.values():
            if port.kind is OutputKind.VIDEO:
                total += self.seconds_per_video_sec * video_duration_sec
            else:
                total += self.seconds_per_still
        return round(total, 1)


class SheetSpec(BaseModel):
    """A still that holds every frame of a short loop as a grid (CONTRACT §1, the
    `sticker` template, m-24987158): `frames` cells of `cell` px, `columns` per row,
    sampled at `fps`. Python slices the grid and encodes the animation itself."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cell: int = Field(ge=16)
    columns: int = Field(ge=1)
    frames: int = Field(ge=2)
    fps: int = Field(ge=1, le=60)


class RenderSpec(BaseModel):
    """How the service renders this template (CONTRACT §1, m-25016848): `concurrency` caps
    the Chromium tabs of one render (never above the service's own `REMOTION_CONCURRENCY`)
    so a heavy video stays inside the container's memory cap."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    concurrency: int | None = Field(default=None, ge=1)
    #: seconds an output may take (never above the service's own `RENDER_TIMEOUT_SEC`)
    timeout_sec: int | None = Field(default=None, ge=1)
    #: out of memory, the kernel ends this template's Chrome and not the service
    browser_dies_first: bool = False


class TemplateManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    version: int = Field(ge=1)
    name: str
    niche: tuple[str, ...] = ()
    serves_angles: tuple[str, ...] = ()
    inputs: dict[str, InputPort]
    outputs: dict[str, OutputPort]
    duration: DurationSpec = DurationSpec()
    cost_model: CostModel = CostModel()
    sheet: SheetSpec | None = None
    render: RenderSpec | None = None
    #: `layer_still`: the closed layout catalog (docs/catalogo-disenos-imagen-carrusel.md) —
    #: formats, safe zones, font sizes, per-layout slot limits. The service reads it to
    #: validate a layer — what the render enforces. The layer stage (m-25017283) keeps its own
    #: `qualify_creative/layer_spec/catalog_v1.json`; a test comparing the two lands with
    #: whichever of the two branches merges second.
    layer_catalog: dict[str, Any] | None = None
    #: `video_text` (EF-05, m-25026573): how the owner's text over a video reuses
    #: `layer_still`'s catalog — its own `overlay_revision`, the title lines and scrim heights
    #: a video text may take, the centre of «middle». See `qualify_creative.render.video_text`.
    video_text: dict[str, Any] | None = None
    #: What a version draws beyond its first publication (`video_text` v2: ``position``). The
    #: service lists it in ``/health`` so Python can tell an older deploy apart.
    features: tuple[str, ...] = ()
    #: `brand_still` (m-25042547): its ``engine_revision`` (part of the compose job id), the
    #: schema / font list / font bundle files it validates and draws with, and the render gate's
    #: ``min_text_scale``. See `qualify_creative.render.brand_still`.
    brand_still: dict[str, Any] | None = None
    #: `free_still`: its ``engine_revision``, the tags a design may use and its maximum length.
    free_still: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> TemplateManifest:
        if not self.outputs:
            raise ValueError(f"template {self.id} declares no outputs")
        if self.sheet is not None:
            rows = -(-self.sheet.frames // self.sheet.columns)
            grid = (self.sheet.columns * self.sheet.cell, rows * self.sheet.cell)
            stills = [o for o in self.outputs.values() if o.kind is OutputKind.STILL]
            if not any((o.width, o.height) == grid for o in stills):
                raise ValueError(f"template {self.id}: no still output is the {grid} sheet")
        for port, out in self.outputs.items():
            expected = self.composition_id(port)
            if out.composition != expected:
                raise ValueError(
                    f"output {port!r} of {self.id} v{self.version} names composition "
                    f"{out.composition!r}; the contract requires {expected!r}"
                )
        return self

    def composition_id(self, port: str) -> str:
        return f"{self.id.replace('_', '-')}-v{self.version}--{port}"

    @property
    def key(self) -> str:
        return f"{self.id}@{self.version}"

    @property
    def render_count(self) -> int:
        """Every output is one render for licensing purposes (backlog §0.1)."""
        return len(self.outputs)

    @property
    def has_video_output(self) -> bool:
        return any(o.kind is OutputKind.VIDEO for o in self.outputs.values())

    def serves(self, angle: str) -> bool:
        return not self.serves_angles or angle in self.serves_angles

    def fits_niche(self, niche: str | None) -> bool:
        return niche is None or not self.niche or niche in self.niche

    def required_photos(self) -> tuple[int, int | None]:
        """(min, max) photos the template takes; (0, 0) when it has no photo port."""
        port = self.inputs.get("photos")
        if port is None or port.type is not PortType.IMAGE_LIST:
            return (0, 0)
        return (port.min or 0, port.max)

    @property
    def needs_video(self) -> bool:
        port = self.inputs.get("video")
        return port is not None and port.type is PortType.VIDEO and not port.optional


def _aspect(width: int, height: int) -> str:
    from math import gcd

    g = gcd(width, height)
    return f"{width // g}:{height // g}"
