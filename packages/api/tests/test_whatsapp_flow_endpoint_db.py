"""m-25362560: the Flows data endpoint end to end against Postgres, through the production
doors: which products are offered, tenant isolation, the previous key after a rotation, a
database that does not answer, and a LOCAL latency measurement (not production, not Meta)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient
from httpx import Response
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from qualify_api.catalog.models import BrandProduct, BrandProductCategory
from qualify_api.connections.crypto import DevEncryptor
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.http import whatsapp_routes
from qualify_api.http.app import create_app
from qualify_api.tenancy.models import Brand, Tenant, User
from qualify_api.whatsapp.config import WhatsAppWebhookSettings
from qualify_api.whatsapp.flow_endpoint import LOAD_FAILED, load_offer, sells_anything
from qualify_api.whatsapp.flow_keys import FlowKeyService, private_keys_for_number
from qualify_api.whatsapp.flow_token import sign_flow_token, verify_flow_token
from qualify_api.whatsapp.models import WhatsAppFlow, WhatsAppPhoneNumber

pytestmark = pytest.mark.db

APP_SECRET = "test-app-secret"


@dataclass(frozen=True)
class Shop:
    tenant: UUID
    brand: UUID
    phone: UUID
    flow: UUID

    def token(self) -> str:
        return sign_flow_token(tenant_id=self.tenant, flow_id=self.flow, thread_id=uuid4())


@pytest.fixture(autouse=True)
def _token_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_OAUTH_STATE_SECRET", "test-only-flow-token-key-of-32-characters")


def _shop() -> Shop:
    tenant_id, waba = uuid4(), f"waba-{uuid4()}"
    with admin_session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                name="t-flow-endpoint",
                country="CO",
                timezone="America/Bogota",
                currency="COP",
            )
        )
        session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant_id, email=f"{uuid4()}@flows.co", display_name="A")
        brand = Brand(tenant_id=tenant_id, name="Arepas")
        session.add_all([app, user, brand])
        session.flush()
        app_id, user_id, brand_id = app.id, user.id, brand.id
    with tenant_session(tenant_id) as session:
        connection = SocialConnection(
            tenant_id=tenant_id,
            platform_app_id=app_id,
            platform="whatsapp",
            account_type="waba_phone_number",
            external_account_id=f"wa-{uuid4()}",
            linked_page_id=None,
            granted_scopes=["whatsapp_business_messaging"],
            status="pending",
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(connection)
        session.flush()
        phone = WhatsAppPhoneNumber(
            tenant_id=tenant_id,
            brand_id=brand_id,
            connection_id=connection.id,
            waba_id=waba,
            phone_number_id=f"pn-{uuid4()}",
            display_phone_number="+57 300 000 0000",
        )
        flow = WhatsAppFlow(
            tenant_id=tenant_id,
            waba_id=waba,
            meta_flow_id=f"flow-{uuid4()}",
            name="Pedido",
            category="OTHER",
            pipeline_version="v1",
        )
        session.add_all([phone, flow])
        session.flush()
        return Shop(tenant_id, brand_id, phone.id, flow.id)


def _product(shop: Shop, name: str, **values: Any) -> str:
    fields = {"price_amount": Decimal(6000), "price_currency": "COP"} | values
    with tenant_session(shop.tenant) as session:
        product = BrandProduct(
            tenant_id=shop.tenant,
            brand_id=shop.brand,
            name=name,
            slug=f"s-{uuid4()}",
            **fields,
        )
        session.add(product)
        session.flush()
        return str(product.id)


@dataclass
class Meta:
    """The Graph side: the public keys it was given, in order. Phones encrypt with one."""

    keys: list[str] = field(default_factory=list)

    async def __call__(self, **_: Any) -> Meta:
        return self

    async def set_business_public_key(self, public_key_pem: str) -> None:
        self.keys.append(public_key_pem)


class Phone:
    """A customer's WhatsApp, encrypting to the public key it last downloaded."""

    def __init__(self, http: TestClient, shop: Shop, public_pem: str) -> None:
        self.http, self.shop = http, shop
        self.public = serialization.load_pem_public_key(public_pem.encode())
        self.token = shop.token()

    def post(self, payload: dict[str, Any], *, at: Shop | None = None) -> Response:
        at = at or self.shop
        self.aes_key, self.iv = os.urandom(16), os.urandom(16)
        oaep = padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None)
        parts = {
            "encrypted_flow_data": AESGCM(self.aes_key).encrypt(
                self.iv, json.dumps(payload).encode(), None
            ),
            "encrypted_aes_key": self.public.encrypt(self.aes_key, oaep),  # type: ignore[union-attr]
            "initial_vector": self.iv,
        }
        body = json.dumps({k: base64.b64encode(v).decode() for k, v in parts.items()}).encode()
        digest = hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
        return self.http.post(
            f"/api/whatsapp/flows/data/{at.tenant}/{at.phone}",
            content=body,
            headers={"X-Hub-Signature-256": f"sha256={digest}"},
        )

    def ask(self, action: str = "INIT", **rest: Any) -> dict[str, Any]:
        response = self.post({"action": action, "flow_token": self.token} | rest)
        assert response.status_code == 200, response.status_code
        flipped = bytes(b ^ 0xFF for b in self.iv)
        plain = AESGCM(self.aes_key).decrypt(flipped, base64.b64decode(response.text), None)
        return json.loads(plain)

    def titles(self) -> list[str]:
        return [p["title"] for p in self.ask()["data"]["productos"]]


@pytest.fixture
def http() -> Iterator[TestClient]:
    app = create_app(configure_production=False)
    app.dependency_overrides[whatsapp_routes.get_webhook_settings] = lambda: (
        WhatsAppWebhookSettings(app_secret=APP_SECRET, verify_token="v")
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


async def _upload_key(shop: Shop, *, rotate: bool = False) -> str:
    meta = Meta()
    service = FlowKeyService(meta, DevEncryptor())  # type: ignore[arg-type]
    call = service.rotate_key if rotate else service.ensure_key
    await call(tenant_id=shop.tenant, phone_row_id=shop.phone)
    return meta.keys[-1]


@pytest.fixture
def shop() -> Shop:
    return _shop()


@pytest.fixture
async def phone(http: TestClient, shop: Shop) -> Phone:
    return Phone(http, shop, await _upload_key(shop))


def test_only_active_products_with_stock_are_offered_in_the_owners_order(
    phone: Phone, shop: Shop
) -> None:
    with tenant_session(shop.tenant) as session:
        session.add(
            BrandProductCategory(
                tenant_id=shop.tenant,
                brand_id=shop.brand,
                name="Postres",
                name_key="postres",
                position=0,
            )
        )
    _product(shop, "Arepa", stock_qty=2)
    _product(shop, "Jugo", stock_qty=None, price_amount=Decimal("4500.50"))
    _product(shop, "Agotado", stock_qty=0)
    _product(shop, "Oculto", is_active=False)
    _product(shop, "Flan", category="Postres")
    assert phone.titles() == ["Flan — $ 6.000", "Arepa — $ 6.000", "Jugo — $ 4.500,50"]


def test_the_operator_learns_whether_the_number_sells_anything(shop: Shop) -> None:
    assert not sells_anything(shop.tenant, shop.phone)
    _product(shop, "Agotado", stock_qty=0)
    _product(shop, "Oculto", is_active=False)
    assert not sells_anything(shop.tenant, shop.phone)
    _product(shop, "Arepa")
    assert sells_anything(shop.tenant, shop.phone)
    assert not sells_anything(_shop().tenant, shop.phone)
    with tenant_session(shop.tenant) as session:
        session.execute(
            text("UPDATE whatsapp_phone_numbers SET brand_id = NULL WHERE id = :id"),
            {"id": shop.phone},
        )
    assert not sells_anything(shop.tenant, shop.phone)


@pytest.mark.parametrize(
    ("version", "expected"),
    [("wa-flow-live-0.3.0", True), ("wa-flow-live-0.2.0", False), ("wa-flow-live-0.1.0", False)],
)
def test_the_flows_version_says_how_products_are_added(
    shop: Shop, version: str, expected: bool
) -> None:
    with tenant_session(shop.tenant) as session:
        session.execute(
            text("UPDATE whatsapp_flows SET pipeline_version = :v WHERE id = :id"),
            {"v": version, "id": shop.flow},
        )
    claims = verify_flow_token(shop.token())
    assert load_offer(claims, shop.phone).one_at_a_time is expected


def test_a_choice_is_checked_against_the_database_of_that_moment(phone: Phone, shop: Shop) -> None:
    arepa = _product(shop, "Arepa", stock_qty=5)
    chosen = phone.ask("data_exchange", screen="PRODUCTO", data={"producto": arepa})
    assert len(chosen["data"]["cantidades"]) == 5
    data = {"producto": arepa, "cantidad": "4", "precio": chosen["data"]["precio"]}

    def stock(units: int) -> None:
        with tenant_session(shop.tenant) as session:
            session.execute(
                text("UPDATE brand_products SET stock_qty = :n WHERE id = :id"),
                {"n": units, "id": arepa},
            )

    stock(2)
    refused = phone.ask("data_exchange", screen="PASO_A", data=data)
    assert refused["data"]["error_message"].startswith("De «Arepa» solo quedan 2.")
    stock(4)
    sent = phone.ask("data_exchange", screen="PASO_A", data=data)
    params = sent["data"]["extension_message_response"]["params"]
    assert (params["product_id"], params["unit_price"]) == (arepa, "6000.00")
    # Nothing is written: the stock moves when the owner confirms (E-5).
    with tenant_session(shop.tenant) as session:
        assert session.get(BrandProduct, UUID(arepa)).stock_qty == 4  # type: ignore[union-attr]


async def test_a_tenant_never_reaches_another_ones_data(
    phone: Phone, shop: Shop, http: TestClient
) -> None:
    other = _shop()
    theirs = _product(other, "Ajeno")
    _product(shop, "Propio")
    assert phone.titles() == ["Propio — $ 6.000"]
    chosen = phone.ask("data_exchange", screen="PRODUCTO", data={"producto": theirs})
    assert chosen["screen"] == "PRODUCTO"

    init = {"action": "INIT", "flow_token": phone.token}
    # Our key does not open the other number, nor our number under the other tenant.
    assert phone.post(init, at=other).status_code == 421
    assert phone.post(init, at=replace(shop, tenant=other.tenant)).status_code == 421
    # Encrypted for the other number's key, a valid token of ours is still refused.
    intruder = Phone(http, other, await _upload_key(other))
    assert intruder.post(init).status_code == 427


def test_a_flow_of_another_waba_is_refused(phone: Phone, shop: Shop) -> None:
    with tenant_session(shop.tenant) as session:
        session.execute(
            text("UPDATE whatsapp_phone_numbers SET waba_id = 'moved' WHERE id = :id"),
            {"id": shop.phone},
        )
    assert phone.post({"action": "INIT", "flow_token": phone.token}).status_code == 427


def test_a_disconnected_number_is_refused(phone: Phone, shop: Shop) -> None:
    _product(shop, "Arepa")
    init = {"action": "INIT", "flow_token": phone.token}
    for status, answered in (("active", 200), ("degraded", 200), ("revoked", 427)):
        with tenant_session(shop.tenant) as session:
            session.execute(
                text(
                    "UPDATE social_connections SET status = :status WHERE id = (SELECT "
                    "connection_id FROM whatsapp_phone_numbers WHERE id = :phone)"
                ),
                {"status": status, "phone": shop.phone},
            )
        assert phone.post(init).status_code == answered


async def test_a_phone_with_the_previous_key_still_works_after_a_rotation(
    phone: Phone, shop: Shop, http: TestClient
) -> None:
    _product(shop, "Arepa")
    fresh = Phone(http, shop, await _upload_key(shop, rotate=True))
    assert phone.titles() == fresh.titles() == ["Arepa — $ 6.000"]
    with create_engine(os.environ["QUALIFY_MIGRATION_DSN"]).begin() as conn:
        conn.execute(
            text(
                "UPDATE whatsapp_flow_keys SET rotated_at = now() - interval '25 hours' "
                "WHERE phone_number_row_id = :p AND rotated_at IS NOT NULL"
            ),
            {"p": shop.phone},
        )
    assert phone.post({"action": "ping"}).status_code == 421
    assert fresh.titles() == ["Arepa — $ 6.000"]


def test_a_database_that_does_not_answer_is_a_message_within_the_budget(
    phone: Phone, shop: Shop
) -> None:
    _product(shop, "Arepa")
    with create_engine(os.environ["QUALIFY_MIGRATION_DSN"]).begin() as conn:
        conn.execute(text("LOCK TABLE brand_products IN ACCESS EXCLUSIVE MODE"))
        started = time.perf_counter()
        failed = phone.ask()
        elapsed = time.perf_counter() - started
    assert failed["data"]["error_message"] == LOAD_FAILED
    assert elapsed < whatsapp_routes.FLOW_BUDGET_SECONDS + 0.5
    assert phone.titles() == ["Arepa — $ 6.000"]


def test_a_key_read_that_hangs_is_stopped_by_the_database(phone: Phone, shop: Shop) -> None:
    with create_engine(os.environ["QUALIFY_MIGRATION_DSN"]).begin() as conn:
        conn.execute(text("LOCK TABLE whatsapp_flow_keys IN ACCESS EXCLUSIVE MODE"))
        started = time.perf_counter()
        with pytest.raises(OperationalError, match="statement timeout"):
            private_keys_for_number(tenant_id=shop.tenant, phone_row_id=shop.phone)
        assert time.perf_counter() - started < whatsapp_routes.FLOW_BUDGET_SECONDS + 0.5
        assert phone.post({"action": "ping"}).status_code == 421
    assert phone.post({"action": "ping"}).status_code == 200


def test_local_latency_p90(phone: Phone, shop: Shop, capsys: pytest.CaptureFixture[str]) -> None:
    """LOCAL: in-process client, Postgres on this machine, 60 products."""
    for n in range(60):
        _product(shop, f"Producto {n}")
    phone.ask()
    times = []
    for _ in range(50):
        started = time.perf_counter()
        phone.ask()
        times.append((time.perf_counter() - started) * 1000)
    p90 = sorted(times)[math.ceil(len(times) * 0.9) - 1]
    with capsys.disabled():
        print(f"\nLOCAL flow endpoint INIT, 60 products, n={len(times)}: p90={p90:.0f} ms")
    assert p90 < 1000
