"""Offline tests of the brand style store (m-25192165): what `save_version` refuses, the
document hash, which assets of a document are locked, and the sentence «Quitar» shows when the
style draws the photo."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.brand_system.validator import BrandContext

from qualify_api.creative import brand_style, media_refs

_SAMPLE = Path(__file__).parents[2] / "creative/tests/fixtures/brand_style_compiled.library_v1.json"


def _doc() -> dict:
    return json.loads(_SAMPLE.read_text("utf-8"))["document"]


def _gate(
    doc: dict, *, pieces: list[str] | None = None, library: int | None = None, **report: object
) -> object:
    pieces = list(doc["recipes"]) if pieces is None else pieces
    said = {"price_drawn": True, "smallest_text_scale": 1.0, **report}
    return brand_style.RenderGate(
        doc_sha256=brand_style.doc_sha256(doc),
        library_version=library,
        reports=[PieceReport(piece=p, **said) for p in pieces],
        priced=dict.fromkeys(pieces, True),
    )


def _refusal(doc: dict, render: object, *, schema: str = "ported_v0") -> list[str]:
    """Why `save_version` refuses. It raises before opening any database session."""
    version = brand_style.NewStyleVersion(
        origin="ported",
        schema_version=schema,
        doc=doc,
        brand=BrandContext(
            business_name="Negocio", product_names=[], places=[], has_second_price=False
        ),
        render=render,
        pipeline_version="test",
    )
    with pytest.raises(brand_style.StyleRefused) as refused:
        brand_style.save_version(tenant_id=uuid4(), brand_id=uuid4(), version=version)
    return refused.value.reasons


def test_the_validator_runs_before_anything_is_stored() -> None:
    doc = _doc()
    doc["typography"]["display"]["family"] = "Comic Sans MS"
    assert any(reason.startswith("font:") for reason in _refusal(doc, _gate(doc)))
    assert _refusal(_doc(), _gate(_doc()), schema="v1")[0].startswith("schema:")


def test_the_render_report_must_be_about_this_document() -> None:
    other = _doc() | {"name": "Otro estilo"}
    assert _refusal(_doc(), _gate(other)) == ["render: the report is about another document"]


def test_the_render_report_must_be_drawn_with_the_version_s_library() -> None:
    doc = _doc()
    assert _refusal(doc, _gate(doc, library=1)) == [
        "render: the report was drawn with another library"
    ]


def test_the_render_report_must_pass_and_cover_the_pieces() -> None:
    doc = _doc()
    assert "the price was not drawn" in _refusal(doc, _gate(doc, price_drawn=False))[0]
    assert "shrank" in _refusal(doc, _gate(doc, smallest_text_scale=0.5))[0]
    assert _refusal(doc, _gate(doc, pieces=["product_hero", "product_alt"])) == [
        "render: story: not drawn"
    ]  # hours may be missing, the rest may not
    assert _refusal(doc, _gate(doc, pieces=[*doc["recipes"], "banner"])) == [
        "render: banner: not a piece of this document"
    ]


def test_the_hash_ignores_key_order() -> None:
    assert brand_style.doc_sha256({"a": 1, "b": {"c": "ñ", "d": 2}}) == brand_style.doc_sha256(
        {"b": {"d": 2, "c": "ñ"}, "a": 1}
    )
    assert brand_style.doc_sha256({"a": 1}) != brand_style.doc_sha256({"a": 2})


def test_every_image_reference_is_found_and_fonts_are_not() -> None:
    doc = {
        "background": {"layers": [{"image": "asset://one"}, {"image": None}]},
        "recipes": {"story": {"background": {"layers": [{"image": "asset://two"}]}}},
        "typography": {"display": {"src": "asset://a-font"}},
    }
    assert sorted(brand_style._images(doc)) == ["asset://one", "asset://two"]


def test_the_refusal_names_the_style() -> None:
    assert media_refs.in_use_text((), style=True) == (
        "No puedes quitar esta foto todavía: la usa un estilo de tu marca, actual o anterior. "
        "Escríbenos y te ayudamos a cambiarla."
    )


def test_publications_and_style_together_promise_nothing() -> None:
    piece = media_refs.MediaHolder(uuid4(), "Copa", "generated")
    assert media_refs.in_use_text((piece,), style=True) == (
        "No puedes quitar esta foto todavía: la usa tu publicación «Copa». "
        "También la usa un estilo de tu marca, actual o anterior. "
        "Escríbenos y te ayudamos a cambiarla."
    )
