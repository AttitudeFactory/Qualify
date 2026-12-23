"""m-25042561: making «Ubicación» on the real schema, with a fake render and bucket."""

from __future__ import annotations

import io
from collections.abc import Iterator
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from PIL import Image
from qualify_creative.schemas import CopyPayload
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.memory import MemoryObjectStore
from sqlalchemy import select, text

from qualify_api.business_info import BusinessInfoService, PostgresBusinessInfoRepository
from qualify_api.business_info.stale import StaleCounts, StalePieces, stale_pieces
from qualify_api.creative import data_template_piece as making
from qualify_api.creative import models as orm
from qualify_api.creative.data_template_piece import TemplatePiece, make_template
from qualify_api.creative.data_templates import Template, Unavailable
from qualify_api.creative.fsm import APPROVED, GENERATED
from qualify_api.creative.service import TemplatePieceLocked

from .test_creative_media_byteplus import MemoryStore
from .test_piece_style_db import _layers, _use, _version
from .test_text_edit import Composer
from .test_text_edit_db import Business, _service, world  # noqa: F401 - a fixture

pytestmark = pytest.mark.db

ADDRESS = "Calle 10 # 5-20, Centro"


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 10), "white").save(out, "PNG")
    return out.getvalue()


class _Still(SimpleNamespace):
    pass


@pytest.fixture
def drawn(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[object]]:
    """A render that draws anything; the requests it was asked are kept."""
    requests: list[object] = []

    def styled(_client: object, request: object, **_: object) -> _Still:
        requests.append(request)
        return _Still(png=_png(), job_id="job-1", report={}, piece_report=None)

    def plain(_client: object, request: object, **_: object) -> _Still:
        requests.append(request)
        return _Still(png=_png(), job_id="job-2")

    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    monkeypatch.setattr(making, "compose_brand_still", styled)
    monkeypatch.setattr(making, "compose_layer", plain)
    monkeypatch.setattr(making, "check_render", lambda *_, **__: [])
    yield requests


def _address(w: Business, address: str) -> None:
    BusinessInfoService(PostgresBusinessInfoRepository()).save_address(
        tenant_id=w.tenant, brand_id=w.brand, address=address, user_id=w.user
    )


def _make(
    w: Business,
    store: MemoryObjectStore,
    *,
    brand: UUID | None = None,
    fmt: str = "4:5",
    key: UUID | None = None,
) -> TemplatePiece | Unavailable:
    return make_template(
        tenant_id=w.tenant,
        brand_id=brand or w.brand,
        user_id=w.user,
        template=Template.LOCATION,
        fmt=fmt,
        request_key=key or uuid4(),
        gate=ObjectGate(store),
        render=None,  # type: ignore[arg-type] - the composers are faked
    )


def _count(w: Business, table: str) -> int:
    with tenant_session(w.tenant) as session:
        return session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def test_with_the_switch_off_nothing_is_read_drawn_or_written(world, drawn, monkeypatch) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _address(w, ADDRESS)
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    assert _make(w, store) == Unavailable("off")
    assert not drawn and not store.objects and _count(w, "content_drafts") == 0


def test_without_a_saved_address_there_is_no_piece_and_another_s_is_never_read(
    world,  # noqa: F811
    drawn,
) -> None:
    a, b, store = world["a"], world["b"], MemoryObjectStore()
    assert _make(a, store) == Unavailable("no_address")
    _address(a, ADDRESS)
    assert _make(b, store, brand=a.brand) == Unavailable("no_address")
    assert not drawn and not store.objects and _count(b, "content_drafts") == 0


def test_without_a_style_it_waits_for_approval_once_and_costs_nothing(world, drawn) -> None:  # noqa: F811
    w, store, key = world["a"], MemoryObjectStore(), uuid4()
    _address(w, ADDRESS)
    made = _make(w, store, key=key)
    assert isinstance(made, TemplatePiece) and made.created
    assert _make(w, store, key=key) == TemplatePiece(made.draft_id, created=False)
    assert len(drawn) == 1 and len(store.objects) == 1
    other = _make(w, store, fmt="9:16", key=key)
    assert isinstance(other, TemplatePiece) and other.draft_id != made.draft_id

    with tenant_session(w.tenant) as session:
        draft = session.get(orm.ContentDraft, made.draft_id)
        assert (draft.status, draft.pipeline_version) == (GENERATED, "data-template-v1")
        assert draft.selected_variant_id and draft.active_version_id
        image = session.scalar(select(orm.ImageAsset).where(orm.ImageAsset.draft_id == draft.id))
        assert image.params["data_template"]["sources"] == {"brand_business_info": str(w.brand)}
        assert image.object_key.startswith(f"t/{w.tenant}/generated/{draft.id}/template/")
    [layer] = _layers(w, made.draft_id)
    assert (layer.source, layer.model_id, layer.prompt_version) == ("template", None, None)
    assert [b["value"] for b in layer.spec["info_blocks"]] == [ADDRESS]
    assert _count(w, "creation_charges") == 0 and _count(w, "consumption_ledger") == 0


def test_an_address_the_card_cannot_hold_is_refused_not_cut(world, drawn) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _address(w, "Carrera " + "larga " * 12)
    assert _make(w, store) == Unavailable("too_long")
    assert not drawn and not store.objects and _count(w, "content_drafts") == 0


def test_a_render_that_fails_the_gate_writes_nothing(world, drawn, monkeypatch) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _address(w, ADDRESS)
    _use(w, _version(w))
    monkeypatch.setattr(making, "check_render", lambda *_, **__: ["a text block shrank"])
    assert _make(w, store) == Unavailable("too_long")
    assert not store.objects and _count(w, "content_drafts") == 0


def test_with_a_style_the_layer_pins_it_and_the_old_address_is_noticed(world, drawn) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _address(w, ADDRESS)
    version = _version(w)
    _use(w, version)
    made = _make(w, store)
    assert isinstance(made, TemplatePiece)
    [layer] = _layers(w, made.draft_id)
    assert layer.style_version_id == version and layer.source == "template"
    [request] = drawn
    assert request.content == {"location": {"title": "Dónde estamos", "address": ADDRESS}}
    assert list(request.document["recipes"]) == ["location"]

    assert stale_pieces(w.tenant, w.brand) == StalePieces()
    _address(w, "Calle 99 # 1-2, Norte")
    assert stale_pieces(w.tenant, w.brand) == StalePieces(location=StaleCounts(pending=1))


def test_it_is_approved_like_any_piece_and_never_regenerated(world, drawn) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _address(w, ADDRESS)
    made = _make(w, store)
    assert isinstance(made, TemplatePiece)
    service = _service(Composer(), MemoryStore())
    detail = service.get_draft(tenant_id=w.tenant, draft_id=made.draft_id)
    assert detail is not None
    [variant] = detail.variants
    with pytest.raises(TemplatePieceLocked):
        service.reject(
            tenant_id=w.tenant,
            draft_id=made.draft_id,
            reason="otra",
            user_id=w.user,
            regenerate=True,
        )
    assert service.get_draft(tenant_id=w.tenant, draft_id=made.draft_id).status == GENERATED
    failures = service.edit_variant(
        tenant_id=w.tenant,
        variant_id=variant.id,
        copy=CopyPayload(hook="", caption="Te esperamos"),
        user_id=w.user,
    )
    assert not failures
    approved = service.approve(
        tenant_id=w.tenant,
        draft_id=made.draft_id,
        variant_id=variant.id,
        user_id=w.user,
    )
    assert approved.status == APPROVED
