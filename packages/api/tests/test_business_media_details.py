"""The Galería's title, description and tags, offline (m-25264111): tag normalization, the
shown-title fallback and the refusals of `update_business_media` (checked before any
session opens, so no database is needed)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from qualify_api.catalog.business_media import (
    DESCRIPTION_TOO_LONG_TEXT,
    MAX_DESCRIPTION_CHARS,
    MAX_TAG_CHARS,
    MAX_TAGS,
    MAX_TITLE_CHARS,
    TAG_TOO_LONG_TEXT,
    TITLE_TOO_LONG_TEXT,
    TOO_MANY_TAGS_TEXT,
    BusinessMediaService,
    normalize_tags,
    shown_title,
)
from qualify_api.catalog.service import CatalogError


def test_tags_are_lowercased_collapsed_and_deduplicated_in_first_seen_order() -> None:
    raw = ["  Fachada ", "FACHADA", "Pan   de  Bono", "", "   ", "pan de bono", "Café"]
    assert normalize_tags(raw) == ("fachada", "pan de bono", "café")


def test_a_leading_hash_is_dropped_and_a_lone_hash_is_empty() -> None:
    assert normalize_tags(["#Fachada", "fachada", "# Pan de bono", "#", "##", "a#b"]) == (
        "fachada",
        "pan de bono",
        "a#b",
    )
    assert normalize_tags(["#" + "a" * MAX_TAG_CHARS]) == ("a" * MAX_TAG_CHARS,)


def test_tags_are_nfc_so_composed_and_decomposed_accents_are_one() -> None:
    assert normalize_tags(["Cafe\u0301", "caf\u00e9"]) == ("caf\u00e9",)


def test_the_limits_are_inclusive_and_refused_in_spanish() -> None:
    assert len(normalize_tags(f"t{i}" for i in range(MAX_TAGS))) == MAX_TAGS
    assert normalize_tags(["a" * MAX_TAG_CHARS]) == ("a" * MAX_TAG_CHARS,)
    with pytest.raises(CatalogError) as many:
        normalize_tags(f"t{i}" for i in range(MAX_TAGS + 1))
    assert many.value.args[0] == TOO_MANY_TAGS_TEXT
    with pytest.raises(CatalogError) as long:
        normalize_tags(["a" * (MAX_TAG_CHARS + 1)])
    assert long.value.args[0] == TAG_TOO_LONG_TEXT
    # repeats do not count toward the limit
    assert len(normalize_tags(["x", "X"] * 30)) == 1


@pytest.mark.parametrize(
    ("title", "filename", "shown"),
    [
        ("Mi fachada", "IMG_1.jpg", "Mi fachada"),
        ("", "IMG_1.jpg", "IMG_1"),
        ("", "clip.final.mp4", "clip.final"),
        ("", "clip.mp4 (parte 2)", "clip (parte 2)"),
        ("", "clip.mp4 (parte 1) (parte 2)", "clip (parte 1) (parte 2)"),
        ("", "sin extension", "sin extension"),
        ("", "", ""),
        ("", "a" * 196 + ".jpg", "a" * MAX_TITLE_CHARS),
    ],
)
def test_an_empty_title_shows_the_file_name_without_its_extension(
    title: str, filename: str, shown: str
) -> None:
    assert shown_title(title, filename) == shown


@pytest.mark.parametrize(
    ("kwargs", "text"),
    [
        ({"title": "x" * (MAX_TITLE_CHARS + 1)}, TITLE_TOO_LONG_TEXT),
        ({"description": "x" * (MAX_DESCRIPTION_CHARS + 1)}, DESCRIPTION_TOO_LONG_TEXT),
        ({"tags": [f"t{i}" for i in range(MAX_TAGS + 1)]}, TOO_MANY_TAGS_TEXT),
        ({"tags": ["x" * (MAX_TAG_CHARS + 1)]}, TAG_TOO_LONG_TEXT),
    ],
)
def test_update_refuses_what_is_over_the_limit_before_touching_the_database(
    kwargs: dict, text: str
) -> None:
    service = BusinessMediaService(gate=None, staging_root=None)  # type: ignore[arg-type]
    args = {"title": "t", "description": "d", "tags": []} | kwargs
    with pytest.raises(CatalogError) as caught:
        service.update_business_media(tenant_id=uuid4(), media_id=uuid4(), **args)
    assert caught.value.args[0] == text
