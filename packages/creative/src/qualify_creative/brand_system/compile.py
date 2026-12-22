"""``v1`` proposal + the library version it was validated with -> the drawable document.

Deterministic (ADR 52 §2.2): it is compiled at compose time and never stored, so the same
version and the same library must give the same document. No clock, no randomness, and no
dependence on key order (Postgres ``jsonb`` does not keep it).
"""

from __future__ import annotations

from qualify_creative.brand_system.library import load_library
from qualify_creative.brand_system.model_v1 import BackgroundChoice, Face, ProposalV1


def _background(choice: BackgroundChoice) -> dict:
    layer = {
        "color": choice.color,
        "opacity": choice.opacity,
        "scale": choice.scale,
        "angle_deg": choice.angle_deg,
        "center": [0.5, 0.42],
    }
    variant = choice.variant
    if variant == "solid":
        return {"base": "solid", "layers": []}
    if variant == "gradient":
        return {"base": "linear", "layers": []}
    if variant == "rays_rings":
        rings = {
            **layer,
            "kind": "rings",
            "color": "accent",
            "opacity": round(choice.opacity * 0.4, 3),
        }
        return {"base": "radial", "layers": [{**layer, "kind": "rays"}, rings]}
    if variant == "pattern":
        if choice.image is None:
            return {"base": "radial", "layers": [{**layer, "kind": "dots"}]}
        return {
            "base": "radial",
            "layers": [{**layer, "kind": "pattern_image", "image": choice.image}],
        }
    return {"base": "radial", "layers": [{**layer, "kind": variant}]}


def fill_tags(node: object, tag: str) -> object:
    """A fresh copy of a library recipe with ``{{tag}}`` replaced."""
    if isinstance(node, dict):
        return {k: (tag if v == "{{tag}}" else fill_tags(v, tag)) for k, v in node.items()}
    if isinstance(node, list):
        return [fill_tags(x, tag) for x in node]
    return node


def _face(face: Face, line_height: float) -> dict:
    return {**face.model_dump(), "line_height": line_height}


def recipe_variants(proposal: ProposalV1, library_version: int) -> dict[str, str]:
    """The layout behind each recipe of the compiled style: what the proposal chose and what came
    with it."""
    companions = load_library(library_version).companions_of(proposal.recipes)
    return {**proposal.recipes, **{c.piece: c.id for c in companions}}


def compile_to_v0(
    proposal: ProposalV1,
    *,
    library_version: int,
    brand: str,
    model: str,
    prompt_version: str,
    created_at: str,
) -> dict:
    """The document ``brand_still`` draws. Recipe ids must already have passed the validator."""
    library = load_library(library_version)
    recipes: dict = {}
    for piece, variant_id in sorted(proposal.recipes.items()):
        variant = library.variant(variant_id)
        if variant is None:
            raise ValueError(f"unknown variant {variant_id!r} in library v{library_version}")
        recipes[piece] = fill_tags(variant.recipe, proposal.tone.tags.get(piece, ""))
    for companion in library.companions_of(proposal.recipes):
        recipes[companion.piece] = fill_tags(companion.recipe, "")
    components = proposal.components.model_dump()
    components["ticker"]["separator"] = "✦"
    components["sparkle"]["glyph"] = "✦"
    # **strong** words keep the body colour (bold caps): an accent there would be small text
    # that no proposal colour is guaranteed to carry.
    components["body"] = {
        "strong_color": "ink",
        "strong_uppercase": True,
        "chip_fill": "surface",
        "chip_ink": "on_surface",
    }
    chosen = ", ".join(f"{p}={v}" for p, v in sorted(proposal.recipes.items()))
    typography = proposal.typography
    # Absent for a version without the rules, and without the ones that came after it: its
    # compiled documents never change.
    legibility = library.legibility
    rules = {"legibility": legibility.model_dump(exclude_unset=True)} if legibility else {}
    return {
        "schema_version": 0,
        "id": proposal.id,
        "version": 1,
        "parent_version": None,
        "brand": brand,
        "name": proposal.name,
        "style_family": proposal.style_family,
        "rationale": proposal.rationale,
        "provenance": {
            "source": "ai_proposal",
            "model": model,
            "prompt_version": prompt_version,
            "created_at": created_at,
            "notes": f"schema v1, library v{library_version}: {chosen}",
        },
        "colors": {**proposal.colors.model_dump(), "background_edge": None, "shadow_deep": None},
        "typography": {
            "display": _face(typography.display, 0.98),
            "body": _face(typography.body, 1.35),
            "label": _face(typography.label, 1.0),
        },
        "background": _background(proposal.background),
        "shapes": {**proposal.shapes.model_dump(), "stroke_px": 0},
        "components": components,
        "tone": {"voice": proposal.tone.voice, "exclamations": True},
        **rules,
        "recipes": recipes,
    }
