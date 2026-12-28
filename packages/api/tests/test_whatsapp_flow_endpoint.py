"""m-25362560: the Flows data endpoint over HTTP, with real crypto and no database (the keys
and the products are injected). The database side is `test_whatsapp_flow_endpoint_db.py`.
The requests are built from Meta's docs: E-0's live captures do not exist yet."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient
from httpx import Response

from qualify_api.connections.crypto import DevEncryptor
from qualify_api.http import whatsapp_routes
from qualify_api.http.app import create_app
from qualify_api.webhooks.envelope import MAX_BODY_BYTES
from qualify_api.whatsapp import flow_endpoint, flow_keys
from qualify_api.whatsapp.config import WhatsAppWebhookSettings
from qualify_api.whatsapp.flow_builder import live_screens, load_default_spec
from qualify_api.whatsapp.flow_endpoint import (
    ADD_FAILED,
    CONTINUE_FAILED,
    LOAD_FAILED,
    NOT_SENT,
    ORDER_CHANGED,
    RELOAD_ID,
    FlowTokenRejected,
    Offer,
    OfferedProduct,
)
from qualify_api.whatsapp.flow_token import sign_flow_token

APP_SECRET = "test-app-secret"
TENANT, PHONE, FLOW, THREAD = (uuid4() for _ in range(4))
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
AREPA = OfferedProduct("p-arepa", "Arepa", Decimal("6000.00"), "COP", stock=3)
JUGO = OfferedProduct("p-jugo", "Jugo", None, "", stock=None)
KEYS = frozenset({"producto", "cantidad", "entrega", "notas"})
SCREENS = live_screens(load_default_spec())


class Endpoint:
    def __init__(self) -> None:
        app = create_app(configure_production=False)
        app.dependency_overrides[whatsapp_routes.get_webhook_settings] = lambda: (
            WhatsAppWebhookSettings(app_secret=APP_SECRET, verify_token="v")
        )
        self.http = TestClient(app, raise_server_exceptions=False)
        self.aes_key, self.iv = os.urandom(16), os.urandom(16)

    def envelope(self, payload: Any, key: rsa.RSAPrivateKey = KEY) -> bytes:
        oaep = padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None)
        parts = {
            "encrypted_flow_data": AESGCM(self.aes_key).encrypt(
                self.iv, json.dumps(payload).encode(), None
            ),
            "encrypted_aes_key": key.public_key().encrypt(self.aes_key, oaep),
            "initial_vector": self.iv,
        }
        return json.dumps({k: base64.b64encode(v).decode() for k, v in parts.items()}).encode()

    def post(
        self, body: bytes, *, tenant: UUID = TENANT, phone: UUID = PHONE, secret: str = APP_SECRET
    ) -> Response:
        digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return self.http.post(
            f"/api/whatsapp/flows/data/{tenant}/{phone}",
            content=body,
            headers={"X-Hub-Signature-256": f"sha256={digest}"},
        )

    def ask(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = self.post(self.envelope(payload))
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")
        flipped = bytes(b ^ 0xFF for b in self.iv)
        plain = AESGCM(self.aes_key).decrypt(flipped, base64.b64decode(response.text), None)
        return json.loads(plain)


@pytest.fixture
def token(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("QUALIFY_OAUTH_STATE_SECRET", "test-only-flow-token-key-of-32-characters")
    return sign_flow_token(tenant_id=TENANT, flow_id=FLOW, thread_id=THREAD)


@pytest.fixture
def endpoint(monkeypatch: pytest.MonkeyPatch, token: str) -> Endpoint:
    monkeypatch.setattr(whatsapp_routes, "private_keys_for_number", lambda **_: [KEY])
    _sell(monkeypatch, AREPA, JUGO)
    return Endpoint()


def _sell(monkeypatch: pytest.MonkeyPatch, *products: OfferedProduct) -> None:
    monkeypatch.setattr(whatsapp_routes, "load_offer", lambda *_: Offer(products, KEYS, SCREENS))


def _no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: Any, **__: Any) -> None:
        raise AssertionError("must not be reached")

    monkeypatch.setattr(whatsapp_routes, "load_offer", fail)


def _jwt(claims: dict[str, Any], *, secret: str = APP_SECRET, alg: str = "HS256") -> str:
    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    signed = b64(json.dumps({"alg": alg}).encode()) + "." + b64(json.dumps(claims).encode())
    return f"{signed}.{b64(hmac.new(secret.encode(), signed.encode(), hashlib.sha256).digest())}"


# --- the checks, in order ---------------------------------------------------------------


def test_a_bad_signature_is_432_before_any_key_is_read(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(**_: Any) -> None:
        raise AssertionError("no key may be read")

    monkeypatch.setattr(whatsapp_routes, "private_keys_for_number", fail)
    assert endpoint.post(b"{}", secret="other").status_code == 432
    url = f"/api/whatsapp/flows/data/{TENANT}/{PHONE}"
    assert endpoint.http.post(url, content=b"{}").status_code == 432


def test_a_body_over_the_cap_is_413(endpoint: Endpoint) -> None:
    assert endpoint.post(b"x" * (MAX_BODY_BYTES + 1)).status_code == 413


@pytest.mark.parametrize("body", [b"", b"not json", b"[]", b"{}"])
def test_a_body_that_does_not_decrypt_is_421(endpoint: Endpoint, body: bytes) -> None:
    assert endpoint.post(body).status_code == 421


def test_another_key_no_key_or_an_unreadable_key_is_421(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ping = {"version": "3.0", "action": "ping"}
    assert endpoint.post(endpoint.envelope(ping, other)).status_code == 421
    monkeypatch.setattr(whatsapp_routes, "private_keys_for_number", lambda **_: [])
    assert endpoint.post(endpoint.envelope(ping)).status_code == 421

    def down(**_: Any) -> None:
        raise ConnectionError

    monkeypatch.setattr(whatsapp_routes, "private_keys_for_number", down)
    assert endpoint.post(endpoint.envelope(ping)).status_code == 421


def test_ping_needs_no_token_and_no_products(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_database(monkeypatch)
    assert endpoint.ask({"version": "3.0", "action": "ping"}) == {"data": {"status": "active"}}


def test_a_missing_forged_or_foreign_token_is_427(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_database(monkeypatch)
    foreign = sign_flow_token(tenant_id=uuid4(), flow_id=FLOW, thread_id=THREAD)
    for bad in (None, "x", token[:-4] + "AAAA", foreign):
        response = endpoint.post(endpoint.envelope({"action": "INIT", "flow_token": bad}))
        assert response.status_code == 427
        assert response.json() == {"error_msg": flow_endpoint.FORM_CLOSED}


def test_the_url_of_another_tenant_with_a_valid_token_is_427(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_database(monkeypatch)
    body = endpoint.envelope({"action": "INIT", "flow_token": token})
    assert endpoint.post(body, tenant=uuid4()).status_code == 427


def test_a_flow_that_is_not_the_numbers_is_427(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def reject(*_: Any) -> None:
        raise FlowTokenRejected

    monkeypatch.setattr(whatsapp_routes, "load_offer", reject)
    body = endpoint.envelope({"action": "INIT", "flow_token": token})
    assert endpoint.post(body).status_code == 427


def test_metas_token_signature_is_checked_when_present(endpoint: Endpoint, token: str) -> None:
    init = {"action": "INIT", "flow_token": token}
    good = _jwt({"flow_token": token})
    assert endpoint.ask(init | {"flow_token_signature": good})["screen"] == "PRODUCTO"
    bad: list[Any] = [
        _jwt({"flow_token": token}, secret="other"),
        _jwt({"flow_token": "another"}),
        _jwt({"flow_token": token}, alg="none"),
        _jwt({"flow_token": None}),
        good.rpartition(".")[0] + ".",
        "",
        "a.b.c",
        "ñ.ñ.ñ",
        7,
    ]
    for signature in bad:
        body = endpoint.envelope(init | {"flow_token_signature": signature})
        assert endpoint.post(body).status_code == 427, signature


def test_a_signature_without_the_token_is_accepted_and_logged_without_values(
    endpoint: Endpoint, token: str, caplog: pytest.LogCaptureFixture
) -> None:
    signature = _jwt({"token_of_meta": "a-value"})
    request = {"action": "INIT", "flow_token": token, "flow_token_signature": signature}
    assert endpoint.ask(request)["screen"] == "PRODUCTO"
    assert "claims=['token_of_meta']" in caplog.text
    assert "a-value" not in caplog.text


def test_a_client_error_notice_is_acknowledged(
    endpoint: Endpoint,
    token: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _no_database(monkeypatch)
    notice = {
        "version": "3.0",
        "flow_token": token,
        "screen": "PASO_A",
        "action": "data_exchange",
        "data": {"error": "payload-schema-error", "error_message": "x"},
    }
    assert endpoint.ask(notice) == {"data": {"acknowledged": True}}
    assert "outcome=client_error_payload-schema-error" in caplog.text
    notice["data"] = {"error": "+57 300 000 0000"}
    assert endpoint.ask(notice) == {"data": {"acknowledged": True}}
    assert "300 000" not in caplog.text


@pytest.mark.parametrize(
    "request_",
    [{"action": "other"}, {"action": "data_exchange"}, {}]
    + [{"action": "data_exchange", "screen": s} for s in (7, "CANTIDAD")],
)
def test_an_undocumented_request_is_400(
    endpoint: Endpoint, token: str, request_: dict[str, Any]
) -> None:
    body = endpoint.envelope({"flow_token": token} | request_)
    assert endpoint.post(body).status_code == 400


# --- the screens ------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["INIT", "BACK"])
def test_opening_or_going_back_shows_the_products_with_prices(
    endpoint: Endpoint, token: str, action: str
) -> None:
    assert endpoint.ask({"action": action, "flow_token": token}) == {
        "screen": "PRODUCTO",
        "data": {
            "mensaje": ("Elige de la lista lo que quieres pedir."),
            "productos": [
                {"id": "p-arepa", "title": "Arepa — $ 6.000", "description": "$ 6.000 COP"},
                {"id": "p-jugo", "title": "Jugo"},
            ],
        },
    }


def _choose(token: str, product: str) -> dict[str, Any]:
    return {
        "action": "data_exchange",
        "screen": "PRODUCTO",
        "flow_token": token,
        "data": {"producto": product},
    }


def _send(token: str, **data: Any) -> dict[str, Any]:
    return {
        "action": "data_exchange",
        "screen": "PASO_A",
        "flow_token": token,
        "data": {"producto": "p-arepa", "cantidad": "2", "precio": "6000.00", "moneda": "COP"}
        | data,
    }


def test_the_quantity_stops_at_the_stock(endpoint: Endpoint, token: str) -> None:
    assert endpoint.ask(_choose(token, "p-arepa")) == {
        "screen": "CANTIDAD",
        "data": {
            "resumen": "Arepa — $ 6.000 COP c/u",
            "precio": "6000.00",
            "moneda": "COP",
            "cantidades": [{"id": str(n), "title": str(n)} for n in (1, 2, 3)],
        },
    }
    free = endpoint.ask(_choose(token, "p-jugo"))["data"]
    assert (free["resumen"], free["precio"], len(free["cantidades"])) == ("Jugo", "", 200)


@pytest.mark.parametrize(
    ("currency", "summary"),
    [
        ("ARS", "Arepa — 6000 ARS c/u"),
        ("", "Arepa — 6000 c/u"),
        ("USD", "Arepa — $ 6000 USD c/u"),
    ],
)
def test_the_summary_names_the_currency_once(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch, currency: str, summary: str
) -> None:
    _sell(monkeypatch, OfferedProduct("p-arepa", "Arepa", Decimal("6000"), currency, None))
    assert endpoint.ask(_choose(token, "p-arepa"))["data"]["resumen"] == summary


def test_a_product_gone_since_the_list_was_shown_brings_the_new_list(
    endpoint: Endpoint, token: str
) -> None:
    again = endpoint.ask(_choose(token, "p-gone"))
    assert again["screen"] == "PRODUCTO"
    assert len(again["data"]["productos"]) == 2
    assert again["data"]["error_message"].startswith("Ese producto ya no está disponible")
    assert "error_message" not in endpoint.ask(_choose(token, RELOAD_ID))["data"]


def test_sending_closes_the_flow_with_the_order(endpoint: Endpoint, token: str) -> None:
    sent = endpoint.ask(_send(token, entrega="envio", notas="sin queso", otra="fuera"))
    assert sent == {
        "screen": "SUCCESS",
        "data": {
            "extension_message_response": {
                "params": {
                    "flow_token": token,
                    "producto": "Arepa",
                    "product_id": "p-arepa",
                    "cantidad": "2",
                    "unit_price": "6000.00",
                    "currency": "COP",
                    "entrega": "envio",
                    "notas": "sin queso",
                }
            }
        },
    }


def test_the_order_carries_the_price_the_customer_saw(endpoint: Endpoint, token: str) -> None:
    def params(**data: Any) -> dict[str, Any]:
        sent = endpoint.ask(_send(token, **data))
        return sent["data"]["extension_message_response"]["params"]

    seen = params(precio="5500.00", moneda="USD")
    assert (seen["unit_price"], seen["currency"]) == ("5500.00", "USD")
    assert params(moneda=7)["currency"] == ""
    for unreadable in ("", "NaN", "gratis", 7, None):
        assert "unit_price" not in params(precio=unreadable)


@pytest.mark.parametrize(
    ("stock", "data", "message"),
    [
        (
            2,
            {"cantidad": "3"},
            "De «Arepa» solo quedan 2. Vuelve hasta «Cantidad» y elige 2 o menos.",
        ),
        (1, {"cantidad": "3"}, "De «Arepa» solo queda 1. Vuelve hasta «Cantidad» y elige 1."),
        (None, {"cantidad": "201"}, "Vuelve hasta «Cantidad» y elige cuántos quieres."),
        (None, {"cantidad": "0"}, "Vuelve hasta «Cantidad» y elige cuántos quieres."),
        (None, {"cantidad": "-1"}, "Vuelve hasta «Cantidad» y elige cuántos quieres."),
        (None, {"cantidad": "dos"}, "Vuelve hasta «Cantidad» y elige cuántos quieres."),
        (None, {"cantidad": None}, "Vuelve hasta «Cantidad» y elige cuántos quieres."),
        (
            None,
            {"producto": "x"},
            "Ese producto ya no está disponible. Vuelve hasta «Tu producto» y elige otro.",
        ),
    ],
)
def test_the_last_step_checks_product_and_quantity_again(
    endpoint: Endpoint,
    token: str,
    monkeypatch: pytest.MonkeyPatch,
    stock: int | None,
    data: dict[str, Any],
    message: str,
) -> None:
    _sell(monkeypatch, OfferedProduct("p-arepa", "Arepa", Decimal("6000"), "COP", stock))
    assert endpoint.ask(_send(token, **data)) == {
        "screen": "PASO_A",
        "data": {"error_message": message},
    }


def test_more_products_than_a_dropdown_holds(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "Combo familiar con papas y gaseosa"
    _sell(
        monkeypatch,
        *(OfferedProduct(f"p{n}", name, Decimal("1234567.5"), "COP", None) for n in range(230)),
    )
    data = endpoint.ask({"action": "INIT", "flow_token": token})["data"]
    assert len(data["productos"]) == 200
    assert data["mensaje"].startswith(
        "Elige de la lista lo que quieres pedir. Te mostramos 200 de 230:"
    )
    assert data["mensaje"].endswith("escribe «hablar con una persona» en el chat.")
    assert data["productos"][0]["title"] == "Combo famili… — $ 1.234.567,50"
    assert len(data["productos"][0]["title"]) == 30
    assert data["productos"][0]["description"] == f"{name} — $ 1.234.567,50 COP"
    quantity = endpoint.ask(_choose(token, "p0"))["data"]
    assert quantity["resumen"] == f"{name} — $ 1.234.567,50 COP c/u"


def test_the_description_never_cuts_the_price(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sell(
        monkeypatch,
        OfferedProduct("p0", "Arepa " * 100, Decimal("5"), "USD", None),
        OfferedProduct("p1", "Jugo", Decimal("5"), "USD", None),
    )
    rows = endpoint.ask({"action": "INIT", "flow_token": token})["data"]["productos"]
    assert len(rows[0]["description"]) == 300 and rows[0]["description"].endswith(" — $ 5 USD")
    assert rows[1]["description"] == "$ 5 USD"


def test_an_unknown_long_currency_never_breaks_the_title_limit(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    price, name = Decimal("9999999999.99"), "Combo familiar con papas y gaseosa"
    _sell(
        monkeypatch,
        OfferedProduct("p0", name, price, "PESOS COLOMBIANOS", None),
        OfferedProduct("p1", name, price, "COP", None),
    )
    titles = [
        p["title"]
        for p in endpoint.ask({"action": "INIT", "flow_token": token})["data"]["productos"]
    ]
    assert titles == ["Combo familiar con papas y ga…", "Combo fa… — $ 9.999.999.999,99"]
    assert [len(t) for t in titles] == [30, 30]


def test_without_products_the_list_offers_to_load_again(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sell(monkeypatch)
    data = endpoint.ask({"action": "INIT", "flow_token": token})["data"]
    assert data["mensaje"].startswith("Por ahora no hay productos disponibles")
    assert [p["id"] for p in data["productos"]] == [RELOAD_ID]


# --- several lines ------------------------------------------------------------------


def _rows(token: str, **rows: Any) -> dict[str, Any]:
    data = {"producto_1": "p-arepa", "cantidad_1": "1"} | rows
    return {"action": "data_exchange", "screen": "PRODUCTO", "flow_token": token, "data": data}


def _cart(token: str, carrito: Any, **data: Any) -> dict[str, Any]:
    return {
        "action": "data_exchange",
        "screen": "PASO_A",
        "flow_token": token,
        "data": {"carrito": carrito} | data,
    }


def test_the_rows_answer_with_the_summary_and_the_cart(endpoint: Endpoint, token: str) -> None:
    answered = endpoint.ask(
        _rows(token, cantidad_1="2", producto_2="p-jugo", cantidad_2="1", producto_3=None)
    )
    assert answered == {
        "screen": "PASO_A",
        "data": {
            "pedido": (
                "2 × Arepa — $ 12.000 COP\n1 × Jugo — precio por confirmar\n"
                "Total de los productos con precio: $ 12.000 COP. "
                "Lo que falta por sumar te lo confirmamos por el chat."
            ),
            "carrito": "p-arepa|2|6000.00|COP;p-jugo|1||",
        },
    }


def test_choosing_reload_in_any_row_brings_the_list_again(endpoint: Endpoint, token: str) -> None:
    again = endpoint.ask(_rows(token, producto_3=RELOAD_ID))
    assert again["screen"] == "PRODUCTO" and "error_message" not in again["data"]
    assert len(again["data"]["productos"]) == 2


@pytest.mark.parametrize(
    "carrito",
    [
        None,
        7,
        "",
        "p-arepa|1|6000.00",
        "p-gone|1||",
        "p-arepa|4|6000.00|COP",  # over the stock
        "p-arepa|0|6000.00|COP",
        "p-arepa|x|6000.00|COP",
        "p-arepa|1|NaN|COP",
        "p-arepa|1|-1|COP",
        "p-arepa|1|1E999999999|COP",
        "p-arepa|1|6000.00|" + "C" * 11,
        "p-arepa|1||;p-arepa|1||",
        ";".join(["p-jugo|1||"] * 16),
        "p-jugo|1||" + " " * 2000,
    ],
)
def test_a_cart_that_is_not_ours_is_not_sent(endpoint: Endpoint, token: str, carrito: Any) -> None:
    assert endpoint.ask(_cart(token, carrito)) == {
        "screen": "PASO_A",
        "data": {"error_message": ORDER_CHANGED},
    }


def test_a_database_failure_of_a_form_that_adds_one_at_a_time(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_: Any) -> None:
        raise ConnectionError("db")

    monkeypatch.setattr(whatsapp_routes, "load_offer", down)
    opened = endpoint.ask({"action": "INIT", "flow_token": token})["data"]
    assert opened["pedido"] == flow_endpoint.NOTHING_YET and opened["carrito"] == ""
    for action, message in (("agregar", ADD_FAILED), ("continuar", CONTINUE_FAILED)):
        request = {
            "action": "data_exchange",
            "screen": "PRODUCTO",
            "flow_token": token,
            "data": {"accion": action, "producto": "p-arepa", "cantidad": "1", "carrito": ""},
        }
        assert endpoint.ask(request) == {"screen": "PRODUCTO", "data": {"error_message": message}}


def test_a_form_made_with_0_1_0_still_walks_to_the_order(endpoint: Endpoint, token: str) -> None:
    assert endpoint.ask(_choose(token, "p-arepa"))["screen"] == "CANTIDAD"
    sent = endpoint.ask(_send(token, entrega="retiro"))
    assert sent["data"]["extension_message_response"]["params"]["cantidad"] == "2"


# --- failures and logs ------------------------------------------------------------------


def test_a_database_failure_is_a_message_not_a_500(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_: Any) -> None:
        raise ConnectionError("db")

    monkeypatch.setattr(whatsapp_routes, "load_offer", down)
    for request in ({"action": "INIT", "flow_token": token}, _choose(token, "p-arepa")):
        failed = endpoint.ask(request)
        assert failed["screen"] == "PRODUCTO"
        assert failed["data"]["error_message"] == LOAD_FAILED
        assert [p["id"] for p in failed["data"]["productos"]] == [RELOAD_ID]
    for request in (_send(token), _cart(token, "p-arepa|1||")):
        assert endpoint.ask(request) == {
            "screen": "PASO_A",
            "data": {"error_message": NOT_SENT},
        }
    assert endpoint.ask(_rows(token)) == {
        "screen": "PRODUCTO",
        "data": {"error_message": CONTINUE_FAILED},
    }
    reload = endpoint.ask(_rows(token, producto_1=RELOAD_ID))
    assert reload["data"]["error_message"] == LOAD_FAILED


def test_a_slow_read_is_answered_inside_the_budget(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(whatsapp_routes, "FLOW_BUDGET_SECONDS", 0.2)
    with endpoint.http:  # one event loop, so its shutdown is not part of the measured time
        monkeypatch.setattr(whatsapp_routes, "load_offer", lambda *_: time.sleep(1.5))
        started = time.perf_counter()
        failed = endpoint.ask({"action": "INIT", "flow_token": token})
        assert time.perf_counter() - started < 1.2
        assert failed["data"]["error_message"] == LOAD_FAILED
        monkeypatch.setattr(whatsapp_routes, "private_keys_for_number", lambda **_: time.sleep(1.5))
        assert endpoint.post(endpoint.envelope({"action": "ping"})).status_code == 421


def test_a_hung_database_does_not_take_the_shared_threads(
    endpoint: Endpoint, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    names: list[str] = []

    def load(*_: Any) -> Offer:
        names.append(threading.current_thread().name)
        return Offer((AREPA,), KEYS, SCREENS)

    monkeypatch.setattr(whatsapp_routes, "load_offer", load)
    endpoint.ask({"action": "INIT", "flow_token": token})
    assert names[0].startswith("flow-data")


def test_the_logs_never_carry_the_payload_the_token_or_a_key(
    endpoint: Endpoint, token: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    endpoint.ask(_send(token, notas="casa azul"))
    endpoint.post(endpoint.envelope({"action": "INIT", "flow_token": "bad-token"}))
    endpoint.post(b'{"encrypted_flow_data": "c2VjcmV0"}')
    assert "outcome=answered" in caplog.text
    assert "outcome=token_rejected" in caplog.text
    assert "outcome=undecryptable_envelope" in caplog.text
    aes_key = base64.b64encode(endpoint.aes_key).decode()
    for secret in (token, "bad-token", "casa azul", "Arepa", "c2VjcmV0", aes_key, APP_SECRET):
        assert secret not in caplog.text


def test_the_endpoint_never_opens_the_admin_door() -> None:
    assert not hasattr(flow_endpoint, "admin_session")
    assert not hasattr(whatsapp_routes, "admin_session")


def test_a_lone_surrogate_typed_by_a_customer_is_not_a_500(endpoint: Endpoint, token: str) -> None:
    answered = endpoint.ask(_send(token, notas="sin queso \ud800"))
    assert answered["screen"] == "SUCCESS"


def test_the_stored_key_is_loaded_without_validating_it_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []
    pem = KEY.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    encryptor = DevEncryptor()
    row = SimpleNamespace(ciphertext=encryptor.encrypt(pem), key_id=encryptor.key_id)
    monkeypatch.setattr(flow_keys, "read_flow_key_ciphertexts", lambda *_: [row])
    load = serialization.load_pem_private_key

    def spy(data: bytes, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return load(data, **kwargs)

    monkeypatch.setattr(flow_keys.serialization, "load_pem_private_key", spy)
    (key,) = flow_keys.private_keys_for_number(tenant_id=TENANT, phone_row_id=PHONE)
    assert key.private_numbers() == KEY.private_numbers()
    assert seen == [{"password": None, "unsafe_skip_rsa_key_validation": True}]
