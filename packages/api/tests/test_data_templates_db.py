"""m-25042561: making a data template on the real schema, with a fake render and bucket."""

from __future__ import annotations

import io
import re
from collections.abc import Iterator
from datetime import time
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image
from qualify_creative.render.client import RenderServiceError
from qualify_creative.schemas import CopyPayload
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.memory import MemoryObjectStore
from sqlalchemy import select, text

from qualify_api.business_info import BusinessInfoService, PostgresBusinessInfoRepository
from qualify_api.business_info.hours import Shift
from qualify_api.business_info.stale import StaleCounts, StalePieces, stale_pieces
from qualify_api.catalog.models import BrandProduct
from qualify_api.connections.models import SocialConnection
from qualify_api.creative import data_template_piece as making
from qualify_api.creative import data_templates as templates
from qualify_api.creative import models as orm
from qualify_api.creative.data_template_piece import TemplatePiece, make_template
from qualify_api.creative.data_templates import (
    REFUSALS,
    ContactChoice,
    Template,
    Unavailable,
)
from qualify_api.creative.fsm import APPROVED, GENERATED
from qualify_api.creative.retention import piece_prefix
from qualify_api.creative.service import TemplatePieceLocked
from qualify_api.whatsapp.models import BrandPaymentMethod, WhatsAppPhoneNumber

from .test_business_info_stale_db import _connection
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
        report = SimpleNamespace(smallest_text_scale=1.0, layout=None)
        return _Still(png=_png(), job_id="job-1", report={}, piece_report=report)

    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    monkeypatch.setattr(making, "compose_brand_still", styled)
    monkeypatch.setattr(making, "check_render", lambda *_, **__: [])
    monkeypatch.setattr(templates, "layout_problem", lambda *_: None)
    monkeypatch.setattr(templates, "name_wraps", lambda *_: False)
    yield requests


def _address(w: Business, address: str) -> None:
    BusinessInfoService(PostgresBusinessInfoRepository()).save_address(
        tenant_id=w.tenant, brand_id=w.brand, address=address, user_id=w.user
    )


def _hours(w: Business, opens: int = 8) -> None:
    BusinessInfoService(PostgresBusinessInfoRepository()).save_hours(
        tenant_id=w.tenant,
        brand_id=w.brand,
        shifts=[Shift(day, time(opens), time(18)) for day in range(1, 6)],
        user_id=w.user,
    )


def _styled(w: Business) -> UUID:
    version = _version(w)
    _use(w, version)
    return version


def _make(
    w: Business,
    store: MemoryObjectStore,
    *,
    brand: UUID | None = None,
    fmt: str = "4:5",
    key: UUID | None = None,
    template: Template = Template.LOCATION,
    categories: tuple[str, ...] | list[str] = (),
    contact: ContactChoice | None = None,
) -> TemplatePiece | Unavailable:
    return make_template(
        tenant_id=w.tenant,
        brand_id=brand or w.brand,
        user_id=w.user,
        template=template,
        fmt=fmt,
        request_key=key or uuid4(),
        gate=ObjectGate(store),
        render=None,  # type: ignore[arg-type] - the composers are faked
        categories=categories,
        contact=contact,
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
    _styled(a)
    _styled(b)
    assert _make(a, store) == Unavailable("no_address")
    _address(a, ADDRESS)
    assert _make(b, store, brand=a.brand) == Unavailable("no_style")  # nothing of a's
    assert not drawn and not store.objects and _count(b, "content_drafts") == 0


@pytest.mark.parametrize("template", list(Template))
def test_without_a_style_nothing_is_drawn_or_stored(world, drawn, template: Template) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _address(w, ADDRESS)
    _hours(w)
    assert _make(w, store, template=template) == Unavailable("no_style")
    assert REFUSALS["no_style"].startswith("Elige el estilo de tu marca")
    assert not drawn and not store.objects and _count(w, "content_drafts") == 0


def test_it_waits_for_approval_once_and_costs_nothing(world, drawn) -> None:  # noqa: F811
    w, store, key = world["a"], MemoryObjectStore(), uuid4()
    _address(w, ADDRESS)
    _styled(w)
    made = _make(w, store, key=key)
    assert isinstance(made, TemplatePiece) and made.created
    _use(w, _version(w))  # a later style does not redraw what is already made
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


@pytest.mark.parametrize("address", ["|| --", "   "])
def test_an_address_that_says_nothing_is_refused(world, drawn, address: str) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _address(w, address)
    _styled(w)
    assert _make(w, store) == Unavailable("no_address")
    assert not drawn and not store.objects and _count(w, "content_drafts") == 0


def test_a_call_that_crashed_before_the_row_leaves_no_second_file(
    world,  # noqa: F811
    drawn,
    monkeypatch,
) -> None:
    w, store, key = world["a"], MemoryObjectStore(), uuid4()
    _address(w, ADDRESS)
    _styled(w)
    write = making._write_piece

    def crash(**_: object) -> TemplatePiece:
        raise ConnectionError("the database is gone")

    monkeypatch.setattr(making, "_write_piece", crash)
    with pytest.raises(ConnectionError):
        _make(w, store, key=key)
    monkeypatch.setattr(making, "_write_piece", write)
    made = _make(w, store, key=key)
    assert isinstance(made, TemplatePiece) and made.created
    assert list(store.objects) == store.puts and len(store.puts) == 1


def test_a_render_that_fails_the_gate_writes_nothing(world, drawn, monkeypatch) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _address(w, ADDRESS)
    _use(w, _version(w))
    monkeypatch.setattr(making, "check_render", lambda *_, **__: ["a text block shrank"])
    assert _make(w, store) == Unavailable("not_drawn")
    assert not store.objects and _count(w, "content_drafts") == 0


def test_a_face_without_the_no_break_dash_gets_the_plain_one(
    world,  # noqa: F811
    drawn,
    monkeypatch,
) -> None:
    w, store = world["a"], MemoryObjectStore()
    _address(w, ADDRESS)
    _use(w, _version(w))
    draw = making.compose_brand_still

    def without_dash(client: object, request: object, **kwargs: object) -> object:
        still = draw(client, request, **kwargs)
        if templates.NO_BREAK_DASH in request.content["location"]["address"]:
            still.report = {"missing_characters": [templates.NO_BREAK_DASH]}
        return still

    monkeypatch.setattr(making, "compose_brand_still", without_dash)
    made = _make(w, store)
    assert isinstance(made, TemplatePiece) and len(drawn) == 2
    [layer] = _layers(w, made.draft_id)
    assert "5-20" in layer.spec["content"]["location"]["address"]


def test_a_name_that_does_not_fit_is_left_out_whole(
    world,  # noqa: F811
    drawn,
    monkeypatch,
) -> None:
    w, store = world["a"], MemoryObjectStore()
    _address(w, ADDRESS)
    _use(w, _version(w))
    monkeypatch.setattr(templates, "name_wraps", lambda *_: True)  # only asked while named
    made = _make(w, store)
    assert isinstance(made, TemplatePiece)
    assert ["place" in r.content["location"] for r in drawn] == [True, False]
    [layer] = _layers(w, made.draft_id)
    assert "place" not in layer.spec["content"]["location"]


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
    printed = request.content["location"]
    assert printed["title"] == "Dónde estamos" and printed["place"]
    assert printed["address"].replace("\u2011", "-").replace("\u00a0", " ") == ADDRESS
    assert list(request.document["recipes"]) == ["location"]

    assert stale_pieces(w.tenant, w.brand) == StalePieces()
    _address(w, "Calle 99 # 1-2, Norte")
    assert stale_pieces(w.tenant, w.brand) == StalePieces(location=StaleCounts(pending=1))


def test_it_is_approved_like_any_piece_and_never_regenerated(world, drawn) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _address(w, ADDRESS)
    _styled(w)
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
    assert _count(w, "creation_charges") == 0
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


def test_the_hours_are_printed_as_saved_and_their_change_is_noticed(world, drawn) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    assert _make(w, store, template=Template.HOURS) == Unavailable("no_hours")
    assert not drawn and not store.objects
    _hours(w)
    made = _make(w, store, template=Template.HOURS)
    assert isinstance(made, TemplatePiece) and made.created
    [request] = drawn
    printed = {k: v.replace("\u00a0", " ").strip("*") for k, v in request.content["hours"].items()}
    assert printed["title"] == "Nuestro horario" and printed["place"]
    assert printed["days0"] == "Lunes a viernes" and printed["time0"] == "8 a. m. a 6 p. m."
    assert printed["days1"] == "Sábado y domingo" and printed["time1"] == "Cerrado"
    with tenant_session(w.tenant) as session:
        draft = session.get(orm.ContentDraft, made.draft_id)
        assert (draft.title, draft.pipeline_version) == ("Nuestro horario", "data-template-v1")

    assert stale_pieces(w.tenant, w.brand) == StalePieces()
    _hours(w, opens=9)
    assert stale_pieces(w.tenant, w.brand) == StalePieces(hours=StaleCounts(pending=1))


def test_the_spaces_that_hold_a_time_are_given_up_before_refusing(
    world,  # noqa: F811
    drawn,
    monkeypatch,
) -> None:
    w, store = world["a"], MemoryObjectStore()
    _hours(w)
    _styled(w)

    def held_is_too_wide(*_: object) -> str | None:
        return "too_wide" if "\u00a0a\u00a0" in drawn[-1].content["hours"]["time0"] else None

    monkeypatch.setattr(templates, "layout_problem", held_is_too_wide)
    made = _make(w, store, template=Template.HOURS)
    assert isinstance(made, TemplatePiece)
    [layer] = _layers(w, made.draft_id)
    printed = layer.spec["content"]["hours"]["time0"]
    assert printed.replace("\u00a0", " ") == "8 a. m. a 6 p. m." and "a.\u00a0m." in printed
    monkeypatch.setattr(templates, "layout_problem", lambda *_: "too_long")
    assert _make(w, store, template=Template.HOURS) == Unavailable("hours_too_long")


@pytest.mark.parametrize(
    "error",
    [
        RenderServiceError("gone", 503, "the render is gone"),
        httpx.ConnectError("connection refused"),
        httpx.ReadTimeout("timed out"),
    ],
)
def test_a_centring_that_fails_leaves_the_good_drawing(
    world,  # noqa: F811
    drawn,
    monkeypatch,
    error: Exception,
) -> None:
    w, store = world["a"], MemoryObjectStore()
    _hours(w)
    _styled(w)
    good = making.compose_brand_still
    moved = {"recipes": {"hours": {}}, "moved": True}
    monkeypatch.setattr(templates, "centred", lambda *_: moved)

    def fails_when_centring(client: object, request: object, **kwargs: object) -> object:
        if request.document == moved:
            raise error
        return good(client, request, **kwargs)

    monkeypatch.setattr(making, "compose_brand_still", fails_when_centring)
    assert isinstance(_make(w, store, template=Template.HOURS), TemplatePiece)


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("connection refused"), httpx.ReadTimeout("timed out")]
)
def test_a_render_out_of_reach_asks_to_try_again(
    world,  # noqa: F811
    drawn,
    monkeypatch,
    error: Exception,
) -> None:
    w, store = world["a"], MemoryObjectStore()
    _hours(w)
    _styled(w)

    def unreachable(*_: object, **__: object) -> object:
        raise error

    monkeypatch.setattr(making, "compose_brand_still", unreachable)
    assert _make(w, store, template=Template.HOURS) == Unavailable("not_drawn")
    assert "Inténtalo de nuevo" in Unavailable("not_drawn").text
    assert not store.objects and _count(w, "content_drafts") == 0


def test_one_piece_is_never_drawn_more_than_the_limit(world, drawn, monkeypatch) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _hours(w)
    _styled(w)
    monkeypatch.setattr(templates, "layout_problem", lambda *_: "too_wide")
    monkeypatch.setattr(templates, "MAX_DRAWINGS", 3)
    assert _make(w, store, template=Template.HOURS) == Unavailable("hours_too_long")
    assert len(drawn) <= 3 and not store.objects


def _pays(w: Business, name: str, *, active: bool = True, position: int = 0) -> UUID:
    with tenant_session(w.tenant) as session:
        row = BrandPaymentMethod(
            tenant_id=w.tenant,
            brand_id=w.brand,
            name=name,
            name_key=name.casefold(),
            currency="COP",
            instructions="Cuenta 123456789",
            active=active,
            position=position,
        )
        session.add(row)
        session.flush()
        return row.id


def test_the_ways_of_paying_print_names_only_and_a_removed_one_is_noticed(
    world,  # noqa: F811
    drawn,
) -> None:
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    assert _make(w, store, template=Template.PAYMENTS) == Unavailable("no_payments")
    nequi = _pays(w, "Nequi")
    for n in range(5):
        _pays(w, f"Banco {n}", position=n + 1)
    _pays(w, "Guardada", active=False, position=9)
    made = _make(w, store, template=Template.PAYMENTS)
    assert isinstance(made, TemplatePiece) and made.created
    [request] = drawn
    printed = str(request.content["payments"])
    assert "Banco 4" in printed and "Guardada" not in printed and "123456789" not in printed
    assert stale_pieces(w.tenant, w.brand) == StalePieces()
    with tenant_session(w.tenant) as session:
        session.delete(session.get(BrandPaymentMethod, nequi))
    assert stale_pieces(w.tenant, w.brand) == StalePieces(payment=StaleCounts(pending=1))


def test_a_name_with_an_account_refuses_the_piece_and_another_s_are_never_read(
    world,  # noqa: F811
    drawn,
    caplog,
) -> None:
    a, b, store = world["a"], world["b"], MemoryObjectStore()
    _styled(a)
    _styled(b)
    _pays(a, "Nequi 3001234567")
    refused = _make(a, store, template=Template.PAYMENTS)
    assert refused == Unavailable("payment_name", name="Nequi 3001234567")
    assert "3001234567" not in caplog.text
    assert _make(b, store, template=Template.PAYMENTS) == Unavailable("no_payments")
    assert not drawn and not store.objects and _count(a, "content_drafts") == 0


def _instagram(w: Business, number_connection: UUID) -> None:
    with tenant_session(w.tenant) as session:
        app = session.get(SocialConnection, number_connection).platform_app_id
        session.add(
            SocialConnection(
                tenant_id=w.tenant,
                brand_id=w.brand,
                platform_app_id=app,
                platform="instagram",
                account_type="business",
                external_account_id=f"ig-{uuid4()}",
                external_username="mi.negocio",
                linked_page_id="1",
                granted_scopes=[],
                status="active",
                access_posture="development",
                current_credential_version=1,
                connected_by_user_id=w.user,
            )
        )


def _number(w: Business, connection: UUID) -> None:
    with tenant_session(w.tenant) as session:
        session.add(
            WhatsAppPhoneNumber(
                connection_id=connection,
                tenant_id=w.tenant,
                brand_id=w.brand,
                phone_number_id=str(connection.int)[:20],
                waba_id=f"waba-{connection}",
                display_phone_number="+57 300 000 0000",
            )
        )


def test_the_contact_prints_what_was_chosen_and_a_change_is_noticed(world, drawn) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    web = ContactChoice(website=True)
    assert _make(w, store, template=Template.CONTACT, contact=web) == Unavailable("no_contact")
    info = BusinessInfoService(PostgresBusinessInfoRepository())
    info.save_website(
        tenant_id=w.tenant, brand_id=w.brand, website="https://MiNegocio.com/", user_id=w.user
    )
    assert _make(w, store, template=Template.CONTACT) == Unavailable("contact_choose")
    assert not drawn and not store.objects
    made = _make(w, store, template=Template.CONTACT, contact=web)
    assert isinstance(made, TemplatePiece) and made.created
    [request] = drawn
    assert request.content["contact"]["time0"] == "__minegocio.com__"
    assert stale_pieces(w.tenant, w.brand) == StalePieces()
    info.save_website(tenant_id=w.tenant, brand_id=w.brand, website="otro.com", user_id=w.user)
    assert stale_pieces(w.tenant, w.brand) == StalePieces(website=StaleCounts(pending=1))


def _number_id(w: Business) -> UUID:
    with tenant_session(w.tenant) as session:
        return session.scalar(select(WhatsAppPhoneNumber.id))


def _account_id(w: Business) -> UUID:
    with tenant_session(w.tenant) as session:
        return session.scalar(
            select(SocialConnection.id).where(SocialConnection.external_username == "mi.negocio")
        )


def test_only_the_chosen_number_and_account_go_and_leaving_is_noticed(world, drawn) -> None:  # noqa: F811
    w, other, store = world["a"], world["b"], MemoryObjectStore()
    _styled(w)
    _styled(other)
    connection = _connection(w.tenant, w.brand, w.user)
    _number(w, connection)
    _instagram(w, connection)
    number, account, key = _number_id(w), _account_id(w), uuid4()
    only = ContactChoice(whatsapp=number)
    made = _make(w, store, template=Template.CONTACT, contact=only, key=key)
    assert isinstance(made, TemplatePiece) and made.created
    [request] = drawn
    printed = request.content["contact"]
    assert "+57 300 000 0000" in printed["time0"] and "time1" not in printed
    assert _make(w, store, template=Template.CONTACT, contact=only, key=key) == TemplatePiece(
        made.draft_id, created=False
    )
    # the same click with another choice is another publication, and keeps its choice
    both = ContactChoice(whatsapp=number, instagram=account)
    second = _make(w, store, template=Template.CONTACT, contact=both, key=key)
    assert isinstance(second, TemplatePiece) and second.draft_id != made.draft_id
    with tenant_session(w.tenant) as session:
        params = session.scalar(
            text("SELECT params FROM image_assets WHERE draft_id = :id"), {"id": second.draft_id}
        )
    assert params["data_template"]["choice"] == both.as_params()
    # another business's choice finds nothing of this one
    assert _make(other, store, template=Template.CONTACT, contact=both) == Unavailable("no_contact")
    assert stale_pieces(w.tenant, w.brand) == StalePieces()
    with tenant_session(w.tenant) as session:
        session.execute(
            text("UPDATE social_connections SET status = 'revoked' WHERE id = :id"),
            {"id": connection},
        )
    assert stale_pieces(w.tenant, w.brand).contact == StaleCounts(pending=2)
    assert _make(w, store, template=Template.CONTACT, contact=only) == Unavailable("contact_gone")


def _dish(
    w: Business, name: str, price: str | None, category: str = "", currency: str = "",
    active: bool = True, stock: int | None = None,
) -> None:  # fmt: skip
    with tenant_session(w.tenant) as session:
        session.add(
            BrandProduct(
                tenant_id=w.tenant,
                brand_id=w.brand,
                name=name,
                slug=f"p-{uuid4().hex[:8]}",
                description="nunca se imprime",
                price_amount=Decimal(price) if price else None,
                price_currency=currency,
                category=category,
                is_active=active,
                stock_qty=stock,
            )
        )


def _printed(request) -> str:
    return " ".join(request.content["menu"].values()).replace("\t", " · ")


def test_the_menu_prints_what_is_offered_and_a_change_of_price_is_noticed(world, drawn) -> None:  # noqa: F811
    w, other, store = world["a"], world["b"], MemoryObjectStore()
    _styled(w)
    assert _make(w, store, template=Template.MENU) == Unavailable("no_products")
    _dish(w, "Shawarma", "18000", "Platos")
    _dish(w, "Agua", None, "Bebidas")
    _dish(w, "Oculto", "1", active=False)
    _dish(w, "Agotado", "1", stock=0)
    _dish(other, "Ajeno", "1")
    made = _make(w, store, template=Template.MENU)
    assert isinstance(made, TemplatePiece) and made.created and not made.more
    printed = _printed(drawn[-1])
    assert "Shawarma · $18.000" in printed and "Agua" in printed and "Agua · $" not in printed
    for absent in ("Oculto", "Agotado", "Ajeno", "nunca"):
        assert absent not in printed
    assert stale_pieces(w.tenant, w.brand) == StalePieces()
    _dish(w, "Nuevo", "1000")  # a dish added makes nothing old wrong
    assert stale_pieces(w.tenant, w.brand) == StalePieces()
    with tenant_session(w.tenant) as session:
        session.execute(
            text("UPDATE brand_products SET price_amount = 19000 WHERE name = 'Shawarma'")
        )
    assert stale_pieces(w.tenant, w.brand) == StalePieces(products=StaleCounts(pending=1))


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_a_long_menu_is_one_carousel_or_one_story_per_page(world, drawn, fmt) -> None:  # noqa: F811
    w, store, key = world["a"], MemoryObjectStore(), uuid4()
    _styled(w)
    for n in range(30):
        _dish(w, f"Plato {n:02d}", "1000")
    made = _make(w, store, template=Template.MENU, fmt=fmt, key=key)
    assert isinstance(made, TemplatePiece)
    assert len(drawn) == 9 and len(made.more) == (0 if fmt == "4:5" else 2)
    with tenant_session(w.tenant) as session:
        positions = session.execute(
            text("SELECT draft_id, position FROM image_assets ORDER BY position")
        ).all()
        layers = session.scalar(text("SELECT count(*) FROM piece_layers"))
    assert len(positions) == layers == 3
    assert [p.position for p in positions] == ([0, 1, 2] if fmt == "4:5" else [0, 0, 0])
    assert len({p.draft_id for p in positions}) == (1 if fmt == "4:5" else 3)
    markers = [r.content["menu"]["place"] for r in drawn[-3:]]
    assert [m.rsplit(" · ", 1)[-1] for m in markers] == ["1 de 3", "2 de 3", "3 de 3"]
    again = _make(w, store, template=Template.MENU, fmt=fmt, key=key)
    assert again == TemplatePiece(made.draft_id, created=False, more=made.more)
    assert len(drawn) == 9


def test_a_menu_that_cannot_be_whole_is_not_made(world, drawn) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    _dish(w, "En dólares", "3", "Importados", currency="USD")
    assert _make(w, store, template=Template.MENU) == Unavailable(
        "menu_currency", name="En dólares"
    )
    for n in range(130):
        _dish(w, f"Plato {n:03d}", "1000", "Platos")
    assert _make(w, store, template=Template.MENU) == Unavailable(
        "menu_currency", name="En dólares"
    )
    made = _make(w, store, template=Template.MENU, categories=["Platos"])
    assert made == Unavailable("menu_too_long")
    assert not drawn and not store.objects


@pytest.mark.parametrize(
    ("sector", "title"), [("food_drink", "Nuestro menú"), ("", "Nuestros productos")]
)
def test_the_title_says_menu_only_for_a_food_business(
    world, drawn, monkeypatch: pytest.MonkeyPatch, sector: str, title: str  # noqa: F811
) -> None:  # fmt: skip
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    _dish(w, "Arepa", "1000")
    details = SimpleNamespace(connect={"sector": sector})
    monkeypatch.setattr(making.BrandKitStore, "load_details", lambda self, **_: details)
    made = _make(w, store, template=Template.MENU)
    assert isinstance(made, TemplatePiece)
    assert drawn[0].content["menu"]["title"] == title
    with tenant_session(w.tenant) as session:
        assert session.get(orm.ContentDraft, made.draft_id).title == title


def test_every_page_of_a_menu_takes_the_same_letter(world, drawn) -> None:  # noqa: F811
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    for n in range(30):
        _dish(w, f"Plato {n:02d}", "1000")
    assert isinstance(_make(w, store, template=Template.MENU), TemplatePiece)
    sizes = [r.document["recipes"]["hours"]["blocks"][-1]["items"][-1]["size"] for r in drawn]
    assert len(drawn) == 9 and sizes == [40] * 3 + [48] * 3 + [56] * 3
    with tenant_session(w.tenant) as session:
        params = session.scalars(text("SELECT params FROM image_assets")).all()
    # they all carry a description («nunca se imprime»)
    assert all(p["data_template"]["descriptions_left_out"] for p in params)


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_deleting_one_publication_of_a_menu_leaves_the_files_of_the_others(
    world, drawn, fmt: str  # noqa: F811
) -> None:  # fmt: skip
    w, store = world["a"], MemoryObjectStore(locked=False)
    _styled(w)
    for n in range(30):
        _dish(w, f"Plato {n:02d}", "1000")
    made = _make(w, store, template=Template.MENU, fmt=fmt)
    ids = [made.draft_id, *made.more]
    assert len(ids) == (1 if fmt == "4:5" else 3)
    with tenant_session(w.tenant) as session:
        files = session.execute(text("SELECT draft_id, object_key FROM image_assets")).all()
    assert len(files) == 3
    assert all(key.startswith(piece_prefix(w.tenant, draft)) for draft, key in files)

    gate = ObjectGate(store)
    gate.delete_prefix(w.tenant, piece_prefix(w.tenant, ids[0]), execute=True)  # as retention does

    kept = {key for draft, key in files if draft != ids[0]}
    assert kept <= set(store.objects)
    assert len(kept) == (0 if fmt == "4:5" else 2)


@pytest.mark.parametrize(
    ("category", "name", "code", "quoted"),
    [
        ("Postres 🍰", "Torta", "menu_category_symbol", "Postres 🍰"),
        ("Postres", "Torta 🍰", "menu_symbol", "Torta 🍰"),
    ],
)
def test_a_sign_the_face_lacks_names_the_category_or_the_product(
    world, drawn, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
    category: str, name: str, code: str, quoted: str,
) -> None:  # fmt: skip
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    _dish(w, name, "1000", category)
    _dish(w, "Agua", "500", "Bebidas")

    def lacking(_client: object, request: object, **_: object) -> _Still:
        report = SimpleNamespace(smallest_text_scale=1.0, layout=None)
        return _Still(
            png=_png(), job_id="j", report={"missing_characters": ["🍰"]}, piece_report=report
        )

    monkeypatch.setattr(making, "compose_brand_still", lacking)
    refused = _make(w, store, template=Template.MENU)
    assert isinstance(refused, Unavailable)
    assert (refused.code, refused.name) == (code, quoted)
    assert "dirección" not in refused.text.lower() and f"«{quoted}»" in refused.text


def test_other_categories_with_the_same_click_are_another_menu(
    world, drawn  # noqa: F811
) -> None:  # fmt: skip
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    _dish(w, "Arepa", "1000", "Platos")
    _dish(w, "Agua", "500", "Bebidas")
    key = uuid4()

    def menu(*categories: str) -> TemplatePiece:
        made = _make(w, store, template=Template.MENU, key=key, categories=categories)
        assert isinstance(made, TemplatePiece)
        return made

    whole, drinks = menu(), menu("Bebidas")
    assert len({whole.draft_id, drinks.draft_id, menu("Platos").draft_id}) == 3
    assert menu("bebidas", "Bebidas") == TemplatePiece(drinks.draft_id, created=False)
    with tenant_session(w.tenant) as session:
        stored = session.scalars(
            text("SELECT params FROM image_assets WHERE draft_id = :id"), {"id": drinks.draft_id}
        ).one()
    assert stored["data_template"]["choice"] == {"categories": ["bebidas"]}


@pytest.mark.parametrize("products", [38, 45])
def test_a_wrapping_name_and_a_wide_title_do_not_make_a_menu_too_long(
    world, drawn, monkeypatch: pytest.MonkeyPatch, products: int  # noqa: F811
) -> None:  # fmt: skip
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    for n in range(products):
        _dish(w, f"Ensalada mediterránea grande con pollo asado y queso {n:02d}", "1000")

    def wide(_client: object, request: object, **_: object) -> _Still:
        drawn.append(request)
        words = request.content["menu"]  # type: ignore[attr-defined]
        [recipe] = request.document["recipes"].values()  # type: ignore[attr-defined]
        [title] = [
            i for b in recipe["blocks"] for i in b.get("items", ()) if i["type"] == "headline"
        ]
        dishes = sum(v.count("\n") + 1 for k, v in words.items() if k.startswith("time"))
        report = SimpleNamespace(
            smallest_text_scale=1.0,
            layout=None,
            wraps=not re.fullmatch(r"(\d+ de \d+)?", words.get("place", "")),
            problem="too_long" if dishes > 6 else "not_drawn" if title["size"] > 72 else None,
        )
        return _Still(png=_png(), job_id="j", report={}, piece_report=report)

    monkeypatch.setattr(making, "compose_brand_still", wide)
    monkeypatch.setattr(templates, "name_wraps", lambda report: report.wraps)
    monkeypatch.setattr(templates, "layout_problem", lambda report, *_: report.problem)

    made = _make(w, store, template=Template.MENU)

    assert isinstance(made, TemplatePiece), made
    pages = _count(w, "image_assets")
    assert 7 <= pages <= templates.MAX_PAGES
    # the name and the title are measured once, not on every page
    assert len(drawn) < templates.menu_drawing_limit(products) and len(drawn) < 6 * pages


def test_a_menu_is_never_drawn_more_than_its_limit(
    world, drawn, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    w, store = world["a"], MemoryObjectStore()
    _styled(w)
    for n in range(40):
        _dish(w, f"Plato {n:02d}", "1000")
    assert templates.menu_drawing_limit(40) == 70
    assert templates.menu_drawing_limit(120) == templates.MENU_MAX_DRAWINGS == 90
    monkeypatch.setattr(templates, "menu_drawing_limit", lambda _: 3)

    # out of drawings is not «too many products»: those pages do fit
    assert _make(w, store, template=Template.MENU) == Unavailable("not_drawn")
    assert len(drawn) == 3 and not store.objects and _count(w, "content_drafts") == 0
