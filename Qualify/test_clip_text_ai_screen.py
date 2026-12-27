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


def test_a_version_goes_into_the_field_as_if_typed_and_reads_its_tags() -> None:
    state = SimpleNamespace(edit_caption="antes")
    after = CreativeState.use_suggested_caption.fn(state, "Arepas ricas.")
    assert state.edit_caption == "Arepas ricas."
    assert after is CreativeState.load_catalog_hashtags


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


def _brief(monkeypatch: pytest.MonkeyPatch) -> None:
    brief = SimpleNamespace(
        topic="Arepas de la casa",
        product_ref="Arepa",
        media=SimpleNamespace(clip_references=()),
    )
    monkeypatch.setattr(PostgresContentRepository, "get_brief", lambda _self, **_kw: brief)
    product = SimpleNamespace(product_id=str(_PRODUCT), name="Arepa")
    monkeypatch.setattr(catalog_provider, "list_products", lambda _t, _b: (product,))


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
