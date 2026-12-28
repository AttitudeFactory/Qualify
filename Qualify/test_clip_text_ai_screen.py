"""m-25367364: «Mejorar con IA» wired under the caption of a Clip's review page. Offline: the
page is built, never served; the database reads are faked."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from uuid import UUID

import pytest
from qualify_api.creative.service import PostgresContentRepository

from . import catalog_provider, creative_pages, creative_provider
from .auth_state import business_state_classes
from .clip_text_ai_state import ClipTextAiState
from .creative_state import CreativeState
from .creative_vm import DraftVM

_TENANT, _BRAND, _DRAFT, _PRODUCT = (UUID(int=n) for n in (1, 2, 3, 4))


def test_a_business_switch_clears_the_cards() -> None:
    assert ClipTextAiState in business_state_classes()


def test_the_card_hangs_under_the_caption_field_only_when_offered() -> None:
    drawn = str(creative_pages._generated_editor())
    assert "q-rv-publication-text" in drawn and "q-rv-publication-text-ai" in drawn
    assert drawn.index("q-rv-publication-text") < drawn.index("____clip_text_ai_state")
    assert drawn.index("____clip_text_ai_state") < drawn.index("q-rv-publication-text-ai")


def _editing(**changed: object) -> SimpleNamespace:
    return SimpleNamespace(
        **{
            "edit_mode": True,
            "draft": SimpleNamespace(draft_id="d"),
            "selected_variant_id": "v",
            "edit_caption": "antes",
            **changed,
        }
    )


def test_a_version_goes_into_the_field_as_if_typed_and_reads_its_tags() -> None:
    state = _editing()
    after = CreativeState.use_suggested_caption.fn(state, "Arepas ricas.", "d", "v")
    assert state.edit_caption == "Arepas ricas."
    assert after is CreativeState.load_catalog_hashtags


@pytest.mark.parametrize(
    "changed",
    [
        {"edit_mode": False},
        {"draft": None},
        {"draft": SimpleNamespace(draft_id="other")},
        {"selected_variant_id": "other"},
    ],
)
def test_nothing_is_written_once_that_text_is_not_being_edited(changed: dict) -> None:
    state = _editing(**changed)
    assert CreativeState.use_suggested_caption.fn(state, "tarde", "d", "v") is None
    assert state.edit_caption == "antes"


def _detail(monkeypatch: pytest.MonkeyPatch, *, kind: str, on: bool) -> DraftVM:
    vm = DraftVM(
        draft_id=str(_DRAFT), status="generated", status_label="", status_tone="",
        kind=kind, can_edit=True,
    )  # fmt: skip
    detail = SimpleNamespace(brand_id=_BRAND, brief_id=UUID(int=5))
    service = SimpleNamespace(get_draft=lambda **_kw: detail)
    monkeypatch.setattr(creative_provider, "production_content_service", lambda: service)
    monkeypatch.setattr(creative_provider, "_detail_to_vm", lambda _t, _d: vm)
    monkeypatch.setattr(creative_provider, "draft_queue", lambda _t, _d: vm.queue)
    monkeypatch.setattr(creative_provider, "clip_text_on", lambda: on)
    found = creative_provider.draft_detail(_TENANT, _DRAFT)
    assert found is not None
    return found


@pytest.fixture(autouse=True)
def _no_cached_context() -> None:
    creative_provider._clip_brief_context.cache_clear()
    creative_provider._catalog_names.cache_clear()


def _brief(monkeypatch: pytest.MonkeyPatch, *, references: tuple[UUID, ...] = ()) -> list[int]:
    brief = SimpleNamespace(
        topic="Arepas de la casa",
        product_ref="Arepa",
        media=SimpleNamespace(
            clip_references=tuple(SimpleNamespace(product_id=p) for p in references)
        ),
    )
    reads: list[int] = []

    def get_brief(_self: object, **_kw: object) -> object:
        reads.append(1)
        return brief

    monkeypatch.setattr(PostgresContentRepository, "get_brief", get_brief)
    product = SimpleNamespace(product_id=str(_PRODUCT), name="Arepa")
    monkeypatch.setattr(catalog_provider, "list_products", lambda _t, _b: (product,))
    return reads


def test_a_clip_brings_what_it_is_about_and_its_product(monkeypatch: pytest.MonkeyPatch) -> None:
    _brief(monkeypatch)
    found = _detail(monkeypatch, kind="clip", on=True)
    assert found.clip_text_ai
    assert (found.clip_about, found.clip_product_id) == ("Arepas de la casa", str(_PRODUCT))


@pytest.mark.parametrize(("kind", "on"), [("clip", False), ("static_flyer", True)])
def test_switched_off_or_not_a_clip_the_piece_is_read_as_before(
    monkeypatch: pytest.MonkeyPatch, kind: str, on: bool
) -> None:
    def never(*_a: object, **_k: object) -> None:
        raise AssertionError("nothing extra is read")

    monkeypatch.setattr(PostgresContentRepository, "get_brief", never)
    found = _detail(monkeypatch, kind=kind, on=on)
    assert dataclasses.astuple(found)[-3:] == (False, "", "")


def test_the_card_is_mounted_only_editing_a_piece_that_offers_it() -> None:
    drawn = str(creative_pages._generated_editor())
    offered = 'draft_rx_state_?.["clip_text_ai"]))?(jsx(Fragment,{},jsx("div"'
    assert offered in drawn
    before = drawn[: drawn.index(offered)]
    assert before.rsplit("pyAnd(", 1)[1].count("edit_mode_rx_state_") == 1


def test_the_suggestion_is_asked_with_the_clips_about_and_product() -> None:
    drawn = str(creative_pages._generated_editor())
    assert '["about"] : ' in drawn
    assert '?.["clip_about"], ["draft_id"]' in drawn
    assert '?.["clip_product_id"], ["seconds"]' in drawn


@pytest.mark.parametrize(
    ("products", "expected"),
    [((_PRODUCT,), str(_PRODUCT)), ((_PRODUCT, _PRODUCT), str(_PRODUCT)),
     ((_PRODUCT, UUID(int=9)), "")],
)  # fmt: skip
def test_the_product_of_the_references_only_when_they_agree(
    monkeypatch: pytest.MonkeyPatch, products: tuple[UUID, ...], expected: str
) -> None:
    _brief(monkeypatch, references=products)
    assert _detail(monkeypatch, kind="clip", on=True).clip_product_id == expected


def test_each_poll_does_not_read_the_brief_again(monkeypatch: pytest.MonkeyPatch) -> None:
    reads = _brief(monkeypatch)
    for _ in range(3):
        assert _detail(monkeypatch, kind="clip", on=True).clip_about == "Arepas de la casa"
    assert len(reads) == 1


def test_the_card_compares_the_field_with_the_saved_caption() -> None:
    drawn = str(creative_pages._generated_editor())
    assert '["saved"] : ' in drawn and '?.["caption"]' in drawn


def test_a_renamed_product_is_seen_within_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    reads = _brief(monkeypatch)
    now = [600.0]
    monkeypatch.setattr(creative_provider, "monotonic", lambda: now[0])
    name = ["Arepa"]
    product = SimpleNamespace(product_id=str(_PRODUCT))

    def listed(_t: UUID, _b: UUID) -> tuple[object, ...]:
        product.name = name[0]
        return (product,)

    monkeypatch.setattr(catalog_provider, "list_products", listed)

    def found() -> str:
        return _detail(monkeypatch, kind="clip", on=True).clip_product_id

    assert found() == str(_PRODUCT)
    name[0] = "Arepa de queso"
    assert found() == str(_PRODUCT)  # still the same minute
    now[0] += 61
    assert found() == ""
    assert len(reads) == 1


def test_the_catalog_is_kept_per_business_and_brand(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr(catalog_provider, "list_products", lambda t, b: asked.append((t, b)) or ())
    for tenant, brand in ((_TENANT, _BRAND), (_TENANT, _DRAFT), (_DRAFT, _BRAND)):
        creative_provider._catalog_names(tenant, brand, 1)
    assert len(asked) == 3
