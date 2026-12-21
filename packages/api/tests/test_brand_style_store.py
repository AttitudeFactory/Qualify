"""Offline tests of the brand style store (m-25192165): the document hash, which assets of a
document are locked, and the sentence «Quitar» shows when the style draws the photo."""

from __future__ import annotations

from uuid import uuid4

from qualify_api.creative import brand_style, media_refs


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
        "No puedes quitar esta foto todavía: la usa el estilo de tu marca. "
        "Escríbenos y te ayudamos a cambiarla."
    )


def test_publications_and_style_together_promise_nothing() -> None:
    piece = media_refs.MediaHolder(uuid4(), "Copa", "generated")
    assert media_refs.in_use_text((piece,), style=True) == (
        "No puedes quitar esta foto todavía: la usa tu publicación «Copa». "
        "También la usa el estilo de tu marca. Escríbenos y te ayudamos a cambiarla."
    )
