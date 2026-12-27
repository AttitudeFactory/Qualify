"""m-25379653: the live order form, offline. The compiled Flow JSON is driven by a small phone
through `flow_endpoint`'s own answers, so the form and its endpoint cannot drift; then
`ensure_order_flow` and the command in live mode, with a fake Meta."""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from qualify_api.whatsapp import flow_endpoint, flows_cli
from qualify_api.whatsapp.client import WhatsAppApiError
from qualify_api.whatsapp.flow_builder import (
    MAX_ORDER_LINES,
    FlowSpecError,
    FormSpec,
    build_spec,
    compile_live_spec,
    compile_spec,
    live_screens,
    load_default_spec,
    load_unstored_spec,
    spec_hash,
)
from qualify_api.whatsapp.flow_endpoint import (
    ORDER_CHANGED,
    Offer,
    OfferedProduct,
    UnknownFlowAction,
    answer,
    static_answer,
)
from qualify_api.whatsapp.flow_keys import FlowKeyStatus
from qualify_api.whatsapp.flow_token import SECRET_ENV, sign_flow_token
from qualify_api.whatsapp.flows import FlowRecord, LiveEndpoint
from qualify_api.whatsapp.handler import read_flow_reply
from qualify_api.whatsapp.orders import flow_order_from_response, flow_order_text

from .test_whatsapp_order_flow import (
    CONNECTION,
    PHONE,
    SPEC,
    TENANT,
    World,
    _cli,
    _other_spec,
)

AREPA = OfferedProduct("p-arepa", "Arepa", Decimal("6000.00"), "COP", stock=3)
JUGO = OfferedProduct("p-jugo", "Jugo", None, "", stock=None)
FLOW = uuid4()


def _spec(*screens: tuple[str, list[dict[str, Any]]]) -> FormSpec:
    return build_spec({"screens": [{"title": t, "fields": f} for t, f in screens]})


def _f(kind: str, label: str, **rest: Any) -> dict[str, Any]:
    return {"kind": kind, "label": label, "required": True} | rest


PRODUCT, QUANTITY = _f("product", "¿Qué quieres?"), _f("quantity", "¿Cuántos?")
ONLY_BASICS = _spec(("Pedido", [PRODUCT, QUANTITY]))
SEVERAL_STEPS = _spec(
    ("Pedido", [PRODUCT]),
    ("Cuánto", [QUANTITY, _f("choice", "Salsa", options=["Ajo", "Picante"])]),
    ("Entrega", [_f("delivery", "¿Cómo?"), _f("address", "Dirección", required=False)]),
    ("Final", [_f("checkbox", "Acepto"), _f("text", "Notas", required=False)]),
)


class Phone:
    """Renders the compiled JSON as WhatsApp does: every reference must resolve, and what the
    endpoint sends must be exactly the `data` the screen declares."""

    REF = re.compile(r"\$\{(?:screen\.(\w+)\.)?(form|data)\.(\w+)\}")

    def __init__(self, spec: FormSpec, *products: OfferedProduct, kept: bool = False) -> None:
        #: Meta does not say whether the inputs stay when the same screen is answered.
        self.kept = kept
        self.json = compile_live_spec(spec)
        self.screens = {s["id"]: s for s in self.json["screens"]}
        keys = frozenset(f.key for s in spec.screens for f in s.fields)
        self.offer = Offer(products, keys, live_screens(spec), one_at_a_time=True)
        self.token = sign_flow_token(tenant_id=TENANT, flow_id=FLOW, thread_id=uuid4())
        self.values: dict[str, dict[str, dict[str, Any]]] = {}
        self.current = ""
        self.error: str | None = None
        self.params: dict[str, Any] | None = None
        self._ask("INIT")

    def _ask(self, action: str, **rest: Any) -> None:
        payload = {"action": action, "flow_token": self.token} | rest
        assert static_answer(payload) is None
        reply = answer(payload, self.offer)
        data = dict(reply["data"])
        if reply["screen"] == "SUCCESS":
            self.params = data["extension_message_response"]["params"]
            return
        self.error = data.pop("error_message", None)
        if action == "data_exchange" and reply["screen"] != self.current:
            assert reply["screen"] in self.json["routing_model"][self.current]
        if self.error and not data:
            assert reply["screen"] == self.current  # stays where it is
            return
        declared = self.screens[reply["screen"]].get("data", {})
        assert set(data) == set(declared)
        for name, model in declared.items():
            if model["type"] == "string":
                assert isinstance(data[name], str)
                continue
            for item in data[name]:
                known = set(model["items"]["properties"])
                assert {"id", "title"} <= set(item) <= known  # Meta: `description` is optional
                assert set(item) == known or item["title"] == "Jugo"  # the one without a price
                assert all(isinstance(v, str) for v in item.values())
        self._show(reply["screen"], data)

    def _show(self, screen: str, data: dict[str, Any]) -> None:
        keep = self.kept and screen == self.current
        form = self.values[screen]["form"] if keep else {}
        self.current = screen
        self.values[screen] = {"data": data, "form": form}

    def _resolve(self, value: str) -> Any:
        match = self.REF.fullmatch(value)
        if match is None:
            assert "${" not in value
            return value
        where = self.values[match[1] or self.current][match[2]]
        assert match[2] == "form" or match[3] in where, value
        return where.get(match[3], "")

    @property
    def children(self) -> list[dict[str, Any]]:
        return self.screens[self.current]["layout"]["children"]

    def texts(self) -> list[str]:
        return [self._resolve(c["text"]) for c in self.children if c["type"] == "TextBody"]

    def options(self, name: str) -> list[dict[str, str]]:
        source = next(c for c in self.children if c.get("name") == name)["data-source"]
        return self._resolve(source) if isinstance(source, str) else source

    def next(self, *, stale: dict[str, str] | None = None, **typed: Any) -> None:
        """`stale`: what a now hidden field still holds, if the phone sends it."""
        self._tap(self.children[-1]["on-click-action"], typed, footer=True, stale=stale)

    def add(self, **typed: Any) -> None:
        """Taps the EmbeddedLink, within Meta's limits for it."""
        links = [c for c in self.children if c["type"] == "EmbeddedLink"]
        assert len(links) <= 2 and all(len(c["text"]) <= 25 for c in links)
        assert len(self.children) <= 50
        (link,) = links
        self._tap(link["on-click-action"], typed, footer=False)

    def _tap(
        self,
        action: dict[str, Any],
        typed: dict[str, Any],
        *,
        footer: bool,
        stale: dict[str, str] | None = None,
    ) -> None:
        fields = {c["name"]: c for c in self.children if "name" in c}
        assert set(typed) <= set(fields)
        kept = self.values[self.current]["form"] if self.kept else {}
        form = {n: "" for n in fields} | kept | typed  # untouched: ""
        for name, component in fields.items():
            required = component["required"]
            if "visible" in component:
                assert component["visible"] == required  # hidden is never required
            if isinstance(required, str):  # the only expression the compiler writes
                assert required == "`${form.entrega} == 'envio'`"
                required = form.get("entrega") == "envio"
                if "visible" in component and not required:
                    assert name not in typed, "a hidden field cannot be typed into"
                    form[name] = (stale or {}).get(name, "")
            assert not (footer and required) or form[name], name
        self.values[self.current]["form"] = form
        payload = {k: self._resolve(v) for k, v in action["payload"].items()}
        if action["name"] == "navigate":
            following = action["next"]["name"]
            assert self.json["routing_model"][self.current] == [following]
            self._show(following, {})
        else:
            assert action["name"] == "data_exchange"
            self._ask("data_exchange", screen=self.current, data=payload)

    def back(self) -> None:
        (previous,) = [k for k, v in self.json["routing_model"].items() if self.current in v]
        if self.screens[self.current].get("refresh_on_back"):
            self._ask("BACK", screen=self.current)
        else:
            self.current = previous


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "x" * 48)


def _order(phone: Phone, spec: FormSpec) -> str:
    assert phone.params is not None
    reply = read_flow_reply(
        phone.params, tenant_id=TENANT, spec_loader=lambda *_: (spec.to_dict(), "hash")
    )
    assert reply.order is not None and reply.claims is not None
    assert reply.claims.flow_id == FLOW
    return flow_order_text(reply.order)


def _one(product: str, quantity: int) -> dict[str, str]:
    return {"producto": product, "cantidad": str(quantity)}


BOTH = "Elige un producto y su cantidad."
EMPTY = "No hay productos en tu pedido."
UNREADABLE = "No pudimos leer tu pedido. Agrega tus productos otra vez."
CART_GONE = (
    "Sacamos de tu pedido lo que ya no está disponible. "
    "Mira cómo quedó en «Tu pedido» antes de continuar."
)
OR_GO = "Elige un producto y su cantidad, o toca «Continuar» si ya terminaste."
HELP = (
    "Elige un producto y su cantidad. Si quieres más, toca «Agregar otro» antes de elegir el "
    "siguiente."
)
ADD_OR_GO = "Elige otro producto o toca «Continuar»."
modes = pytest.mark.parametrize("kept", [True, False], ids=["kept", "cleared"])


def _pedido(phone: Phone) -> str:
    return phone.values["PRODUCTO"]["data"]["pedido"]


def _carrito(phone: Phone) -> str:
    return phone.values["PRODUCTO"]["data"]["carrito"]


def _said(phone: Phone) -> str:
    return phone.values["PRODUCTO"]["data"]["mensaje"]


@modes
def test_the_default_form_from_opening_to_a_readable_order(kept: bool) -> None:
    phone = Phone(SPEC, AREPA, JUGO, kept=kept)
    assert [o["title"] for o in phone.options("producto")] == ["Arepa — $ 6.000", "Jugo"]
    assert [phone.options("cantidad")[i]["title"] for i in (0, 1, -1)] == ["Quitar", "1", "199"]
    assert (_pedido(phone), _carrito(phone)) == (EMPTY, "")
    phone.next(**_one("p-arepa", 1))  # straight on, without «Agregar otro»
    phone.back()  # nothing is asked again: the choices are edited and sent
    assert phone.current == "PRODUCTO"
    phone.next(**_one("p-arepa", 2))
    summary = "2 × Arepa — $ 12.000 COP\nTotal de los productos: $ 12.000 COP"
    assert phone.texts() == [summary]
    phone.next(entrega="envio", direccion="Calle 5", notas="sin queso")
    assert phone.params is not None
    assert (phone.params["product_id"], phone.params["unit_price"]) == ("p-arepa", "6000.00")
    assert set(phone.params) == {
        *("flow_token", "producto", "product_id", "cantidad", "unit_price", "currency"),
        *("entrega", "direccion", "notas"),
    }
    assert _order(phone, SPEC) == (
        "Pedido: 2 × Arepa · Envío a domicilio · Dirección de envío: Calle 5 · Notas: sin queso"
    )


@modes
def test_added_one_by_one_and_continuing_never_doubles_the_last(kept: bool) -> None:
    phone = Phone(SPEC, AREPA, JUGO, kept=kept)
    phone.add(**_one("p-arepa", 2))
    assert phone.current == "PRODUCTO" and phone.error is None
    assert _pedido(phone) == "2 × Arepa — $ 12.000 COP\nTotal de los productos: $ 12.000 COP"
    phone.add(**_one("p-jugo", 1))
    phone.add(**_one("p-jugo", 1))  # a second tap
    assert _carrito(phone) == "p-arepa|2|6000.00|COP;p-jugo|1||"
    phone.next()  # kept: the last choice is still selected
    assert phone.texts() == [
        "2 × Arepa — $ 12.000 COP\n1 × Jugo — precio por confirmar\n"
        "Total de los productos con precio: $ 12.000 COP. "
        "Lo que falta por sumar te lo confirmamos por el chat."
    ]
    phone.next(entrega="retiro")
    assert phone.params is not None
    assert "producto" not in phone.params and "cantidad" not in phone.params
    assert phone.params["producto_2"] == "Jugo" and phone.params["cantidad_1"] == "2"
    assert "unit_price_2" not in phone.params and phone.params["unit_price_1"] == "6000.00"
    assert _order(phone, SPEC) == "Pedido: 2 × Arepa, 1 × Jugo · Paso a recogerlo"


@modes
def test_a_quantity_is_changed_in_place_and_quitar_takes_the_product_out(kept: bool) -> None:
    phone = Phone(SPEC, AREPA, JUGO, kept=kept)
    phone.add(**_one("p-arepa", 1))
    phone.add(**_one("p-jugo", 1))
    phone.add(**_one("p-arepa", 3))  # it keeps its place
    assert _carrito(phone) == "p-arepa|3|6000.00|COP;p-jugo|1||"
    assert _said(phone) == f"Listo: 3 × Arepa en tu pedido. {ADD_OR_GO}"
    phone.add(**_one("p-arepa", 0))
    assert _carrito(phone) == "p-jugo|1||"
    assert _said(phone) == f"Sacamos «Arepa» de tu pedido. {ADD_OR_GO}"
    phone.add(**_one("p-arepa", 0))  # not there: nothing happens
    absent = "Ese producto no está en tu pedido."
    assert (_carrito(phone), phone.error) == ("p-jugo|1||", None)
    assert _said(phone) == f"{absent} {ADD_OR_GO}"
    phone.add(**_one("p-jugo", 0))
    assert (_pedido(phone), _carrito(phone), phone.error) == (EMPTY, "", None)
    assert _said(phone) == "Tu pedido quedó vacío. Elige un producto y su cantidad."
    phone.add(**_one("p-jugo", 0))
    assert _said(phone) == f"{absent} Elige un producto y su cantidad."
    phone.next(**_one("p-jugo", 0))  # nothing left to remove
    assert (phone.current, phone.error, _carrito(phone)) == ("PRODUCTO", BOTH, "")


@modes
def test_continuing_after_removing_the_last_product_says_the_order_is_empty(kept: bool) -> None:
    phone = Phone(SPEC, AREPA, kept=kept)
    assert _said(phone) == HELP
    phone.add(**_one("p-arepa", 1))
    phone.next(**_one("p-arepa", 0))
    assert (phone.current, _carrito(phone)) == ("PRODUCTO", "")
    assert phone.error == "Tu pedido quedó vacío. Elige un producto y su cantidad para continuar."


@modes
def test_quitar_on_a_product_gone_never_loops(kept: bool) -> None:
    phone = Phone(SPEC, AREPA, JUGO, kept=kept)
    phone.add(**_one("p-arepa", 1))
    phone.offer = replace(phone.offer, products=(AREPA,))
    phone.add(**_one("p-jugo", 1))
    assert phone.error == (
        "Ese producto ya no está disponible. Elige otro, o «Quitar» en la cantidad y toca "
        "«Continuar»."
    )
    phone.next(**_one("p-jugo", 0))
    assert phone.current != "PRODUCTO" and phone.error is None
    assert phone.texts()[0].startswith("1 × Arepa")


def test_a_line_gone_and_a_refused_pick_are_both_said() -> None:
    phone = Phone(SPEC, AREPA, JUGO)
    phone.add(**_one("p-jugo", 1))
    phone.offer = replace(phone.offer, products=(AREPA,))
    phone.add(producto="p-arepa")
    assert phone.error == (
        f"{CART_GONE} Elige cuántos quieres de «Arepa», o «Quitar» si no lo quieres."
    )
    assert _carrito(phone) == ""


@modes
def test_back_and_another_product_without_adding_loses_the_continued_pick(kept: bool) -> None:
    """The accepted limitation: the summary shows the real order."""
    flan = OfferedProduct("p-flan", "Flan", Decimal("2000"), "COP", stock=None)
    phone = Phone(SPEC, AREPA, JUGO, flan, kept=kept)
    phone.add(**_one("p-arepa", 1))
    phone.next(**_one("p-jugo", 1))
    phone.back()
    phone.next(**_one("p-flan", 1))
    assert "Jugo" not in phone.texts()[0]
    assert phone.texts()[0].startswith("1 × Arepa — $ 6.000 COP\n1 × Flan")


@modes
def test_back_brings_back_what_continuar_had_removed(kept: bool) -> None:
    phone = Phone(SPEC, AREPA, JUGO, kept=kept)
    phone.add(**_one("p-arepa", 1))
    phone.add(**_one("p-jugo", 1))
    phone.next(**_one("p-arepa", 0))
    assert "Arepa" not in phone.texts()[0]
    phone.back()
    phone.next(**_one("p-jugo", 2))
    assert phone.texts()[0].startswith("1 × Arepa — $ 6.000 COP\n2 × Jugo")


def test_a_full_order_of_very_long_names_fits_the_text_body() -> None:
    price = Decimal("9999999999.99")
    products = [OfferedProduct(str(uuid4()), "N" * 300, price, "C" * 10, None) for _ in range(15)]
    phone = Phone(SPEC, *products)
    for product in products:
        phone.add(**_one(product.id, 199))
    assert phone.error is None and len(_pedido(phone).splitlines()) == 16
    assert len(_pedido(phone)) < 4096


@modes
def test_fifteen_products_reach_the_order_and_the_sixteenth_has_a_way_out(kept: bool) -> None:
    products = [OfferedProduct(f"p{n}", f"P{n}", Decimal("1000"), "COP", None) for n in range(14)]
    products += [OfferedProduct(f"p{n}", f"P{n}", Decimal("5"), "USD", None) for n in (14, 15)]
    phone = Phone(SPEC, *products, kept=kept)
    for n in range(15):
        phone.add(**_one(f"p{n}", 1))
    full = "en tu pedido. Ya tienes 15 productos distintos, el máximo. Toca «Continuar»."
    assert _said(phone) == f"Listo: 1 × P14 {full}"
    phone.add(**_one("p0", 2))  # a changed quantity says it too
    assert _said(phone) == f"Listo: 2 × P0 {full}"
    phone.add(**_one("p0", 1))
    before = _carrito(phone)
    phone.add(**_one("p15", 1))
    assert phone.error == (
        "Tu pedido ya tiene 15 productos distintos, el máximo. Para seguir sin «P15», elige "
        "«Quitar» en la cantidad y toca «Continuar»."
    )
    assert _carrito(phone) == before
    phone.next(cantidad="0", **({"producto": "p15"} if kept else {}))
    assert phone.texts()[0].endswith("Total de los productos: $ 14.000 COP + $ 5 USD")
    phone.next(entrega="retiro")
    assert phone.params is not None and phone.params["currency_15"] == "USD"
    assert _order(phone, SPEC) == (
        "Pedido: " + ", ".join(f"1 × P{n}" for n in range(15)) + " · Paso a recogerlo"
    )


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        ({}, BOTH),
        ({"cantidad": "0"}, BOTH),
        ({"producto": "p-jugo"}, "Elige cuántos quieres de «Jugo», o «Quitar» si no lo quieres."),
        (
            {"producto": "p-jugo", "cantidad": "x"},
            "Elige cuántos quieres de «Jugo», o «Quitar» si no lo quieres.",
        ),
        ({"cantidad": "2"}, "Elige el producto, o «Quitar» en la cantidad si no quieres otro."),
        (
            _one("p-arepa", 4),
            "De «Arepa» solo quedan 3. Elige ese producto y una cantidad de 3 o menos.",
        ),
        (
            _one("p-jugo", 200),
            "De «Jugo» puedes pedir hasta 199. Elige ese producto y una cantidad de 199 o menos.",
        ),
    ],
)
@pytest.mark.parametrize("tap", ["add", "next"])
def test_what_is_wrong_is_said_and_the_order_stays(
    typed: dict[str, str], message: str, tap: str
) -> None:
    phone = Phone(SPEC, AREPA, JUGO)
    getattr(phone, tap)(**typed)
    assert (phone.current, phone.error, _carrito(phone)) == ("PRODUCTO", message, "")


def test_adding_nothing_to_an_order_says_to_choose() -> None:
    phone = Phone(SPEC, AREPA)
    phone.add(**_one("p-arepa", 1))
    phone.add()
    assert (phone.error, _carrito(phone)) == (OR_GO, "p-arepa|1|6000.00|COP")


@modes
def test_short_stock_of_an_older_line_is_fixed_by_choosing_it_again(kept: bool) -> None:
    flan = OfferedProduct("p-flan", "Flan", Decimal("2000"), "COP", stock=5)
    phone = Phone(SPEC, AREPA, flan, kept=kept)
    phone.add(**_one("p-arepa", 3))
    phone.add(**_one("p-flan", 5))
    phone.offer = replace(phone.offer, products=(replace(AREPA, stock=1), replace(flan, stock=2)))
    phone.next(producto="", cantidad="")
    assert phone.current == "PRODUCTO"
    assert phone.error == "De «Arepa» solo queda 1. Elige ese producto y cantidad 1."
    phone.add(**_one("p-arepa", 1))  # the other one is still short: the fix is not lost
    assert phone.error == "De «Flan» solo quedan 2. Elige ese producto y una cantidad de 2 o menos."
    phone.add(**_one("p-flan", 2))
    assert (phone.error, _carrito(phone)) == (None, "p-arepa|1|6000.00|COP;p-flan|2|2000|COP")


@modes
def test_a_product_gone_leaves_the_order_before_going_on(kept: bool) -> None:
    phone = Phone(SPEC, AREPA, JUGO, kept=kept)
    phone.add(**_one("p-arepa", 1))
    phone.add(**_one("p-jugo", 1))
    phone.offer = replace(phone.offer, products=(AREPA,))
    phone.next(**_one("p-arepa", 2))  # applied too
    assert (phone.current, phone.error) == ("PRODUCTO", CART_GONE)
    assert _carrito(phone) == "p-arepa|2|6000.00|COP"
    assert [o["id"] for o in phone.options("producto")] == ["p-arepa"]
    phone.add(**_one("p-jugo", 1))  # the one chosen is gone, the order is not touched
    assert phone.error and phone.error.startswith("Ese producto ya no está disponible.")
    assert _carrito(phone) == "p-arepa|2|6000.00|COP"


@pytest.mark.parametrize(
    "carrito",
    [
        None,
        7,
        "p-arepa|1|6000.00",
        "p-arepa|0||",
        "p-arepa|x||",
        "p-arepa|1||;p-arepa|1||",
        ";".join(f"p{n}|1||" for n in range(16)),
        "p-arepa|1||" + " " * 2000,
    ],
)
def test_a_cart_that_is_not_ours_starts_an_empty_order(carrito: Any) -> None:
    phone = Phone(SPEC, AREPA)
    phone.values["PRODUCTO"]["data"]["carrito"] = carrito
    phone.add(**_one("p-arepa", 1))
    assert (phone.error, _carrito(phone), _pedido(phone)) == (UNREADABLE, "", EMPTY)


def test_prices_and_names_are_the_offers_and_reload_keeps_the_order() -> None:
    phone = Phone(SPEC, AREPA)
    phone.add(**_one("p-arepa", 1))
    phone.offer = replace(phone.offer, products=(replace(AREPA, price=Decimal("7000.00")),))
    phone.values["PRODUCTO"]["data"]["carrito"] = "p-arepa|1|1.00|USD"
    phone.add(producto="recargar")
    assert (phone.error, _carrito(phone)) == (None, "p-arepa|1|7000.00|COP")
    assert _pedido(phone).startswith("1 × Arepa — $ 7.000 COP")


def test_an_unknown_action_is_refused() -> None:
    phone = Phone(SPEC, AREPA)
    with pytest.raises(UnknownFlowAction):
        phone._ask("data_exchange", screen="PRODUCTO", data={"accion": "borrar"})


def test_the_longest_order_fits_the_cart_limit() -> None:
    line = f"{uuid4()}|200|9999999999.99|{'C' * 10}"
    assert len(";".join([line] * MAX_ORDER_LINES)) <= flow_endpoint._MAX_CART_CHARS


# --- forms made with 0.2.0: all the rows at once ----------------------------------------------


def _rows(
    rows: dict[str, str], *products: OfferedProduct
) -> tuple[str, str | None, dict[str, Any]]:
    offer = Offer(products or (AREPA, JUGO), frozenset(), live_screens(SPEC))
    token = sign_flow_token(tenant_id=TENANT, flow_id=FLOW, thread_id=uuid4())
    reply = answer(
        {"action": "data_exchange", "screen": "PRODUCTO", "flow_token": token, "data": rows}, offer
    )
    data = dict(reply["data"])
    return reply["screen"], data.pop("error_message", None), data


def _old(product: str, quantity: int, **more: str) -> dict[str, str]:
    return {"producto_1": product, "cantidad_1": str(quantity)} | more


def test_0_2_0_rows_skip_gaps_drop_quitar_and_add_up_the_same_product() -> None:
    screen, error, data = _rows(
        _old("p-arepa", 1, producto_2="p-jugo", cantidad_2="0", producto_4="p-arepa")
        | {"cantidad_4": "2"}
    )
    assert (screen, error) == (live_screens(SPEC)[0].id, None)
    assert data["pedido"] == "3 × Arepa — $ 18.000 COP\nTotal de los productos: $ 18.000 COP"


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        (
            _old("p-arepa", 2, producto_2="p-arepa", cantidad_2="2"),
            "De «Arepa» solo quedan 3. Elige 3 o menos en total.",
        ),
        (
            _old("p-arepa", 1, producto_2="p-jugo"),
            "Elige en «Cantidad 2» cuántos quieres de «Jugo», o «Quitar» si ya no lo quieres.",
        ),
        ({"producto_1": "p-jugo", "cantidad_1": "x"}, "Elige cuántos quieres de «Jugo»."),
        (
            _old("p-arepa", 1, cantidad_3="2"),
            "Falta elegir «Producto 3». Si no lo quieres, elige «Quitar» en «Cantidad 3».",
        ),
        (
            _old("p-jugo", 150, producto_2="p-jugo", cantidad_2="100"),
            "De «Jugo» puedes pedir hasta 200. Elige 200 o menos en total.",
        ),
    ],
)
def test_0_2_0_a_row_that_is_wrong_keeps_the_choices(rows: dict[str, str], message: str) -> None:
    assert _rows(rows) == ("PRODUCTO", message, {})


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (1, "El primer producto ya no está disponible. Elige otro."),
        (
            3,
            "Lo que elegiste en «Producto 3» ya no está disponible. Elige otro, o «Quitar» en "
            "«Cantidad 3».",
        ),
    ],
)
def test_0_2_0_a_product_gone_brings_the_fresh_list(row: int, message: str) -> None:
    rows = _old("p-arepa", 1) | {f"producto_{row}": "p-jugo", f"cantidad_{row}": "1"}
    screen, error, data = _rows(rows, AREPA)
    assert (screen, error) == ("PRODUCTO", message)
    assert set(data) == {"mensaje", "productos"}  # nothing the older form does not declare
    assert [o["id"] for o in data["productos"]] == ["p-arepa"]


@pytest.mark.parametrize("products", [(replace(AREPA, stock=1),), ()], ids=["short", "gone"])
def test_what_changed_meanwhile_is_said_on_the_last_screen(
    products: tuple[OfferedProduct, ...],
) -> None:
    phone = Phone(SPEC, AREPA)
    phone.next(**_one("p-arepa", 3))
    phone.offer = replace(phone.offer, products=products)
    phone.next(entrega="retiro")
    assert phone.params is None
    assert phone.error == ORDER_CHANGED


def test_a_form_with_only_product_and_quantity_ends_in_a_confirmation() -> None:
    phone = Phone(ONLY_BASICS, JUGO)
    phone.next(**_one("p-jugo", 4))
    assert phone.current == "CONFIRMAR"
    assert phone.texts() == [
        "4 × Jugo — precio por confirmar\nTotal: te lo confirmamos por el chat."
    ]
    phone.next()
    assert _order(phone, ONLY_BASICS) == "Pedido: 4 × Jugo"


def test_several_steps_keep_their_answers_and_drop_the_emptied_one() -> None:
    phone = Phone(SEVERAL_STEPS, AREPA)
    assert [s["title"] for s in phone.json["screens"]] == [
        "Elige tus productos",
        "Datos de tu pedido",  # it asked the quantity: «Cuánto» no longer fits
        "Entrega",
        "Final",
    ]
    phone.next(**_one("p-arepa", 1))
    phone.next(extra_1="Ajo")
    phone.next(entrega="retiro")
    summary = "1 × Arepa — $ 6.000 COP\nTotal de los productos: $ 6.000 COP"
    assert phone.texts() == [summary]  # from the first screen after the rows
    phone.next(extra_2=True)
    text = _order(phone, SEVERAL_STEPS)
    assert text.startswith("Pedido: 1 × Arepa") and "Salsa: Ajo" in text and "Acepto: Sí" in text


def _delivery(*screens: list[dict[str, Any]]) -> FormSpec:
    return _spec(("Pedido", [PRODUCT, QUANTITY]), *(("Entrega", s) for s in screens))


def _address(spec: FormSpec) -> Any:
    components = [c for s in compile_live_spec(spec)["screens"] for c in s["layout"]["children"]]
    return next(c["required"] for c in components if c.get("name") == "direccion")


def test_the_default_live_form_asks_the_address_only_for_delivery() -> None:
    phone = Phone(load_default_spec(), AREPA)
    phone.next(**_one("p-arepa", 1))
    phone.next(entrega="envio", direccion="  ")
    assert phone.params is None
    assert phone.error == "Para el envío a domicilio, escribe tu dirección en «Datos de tu pedido»."
    phone.next(entrega="retiro")
    assert phone.params is not None


HOW = _f("delivery", "¿Cómo?")
OPTIONAL = _f("address", "Dirección", required=False)
REQUIRED = _f("address", "Dirección")
STALE = pytest.mark.parametrize("stale", [{"direccion": "Calle 5"}, None], ids=["sent", "unsent"])


@STALE
@pytest.mark.parametrize("address", [OPTIONAL, REQUIRED], ids=["optional", "required"])
def test_a_pickup_has_no_address_even_after_typing_one(
    address: dict[str, Any], stale: dict[str, str] | None
) -> None:
    spec = _delivery([HOW, address])
    phone = Phone(spec, AREPA)
    phone.next(**_one("p-arepa", 1))
    phone.next(entrega="envio", direccion="  ")  # delivery still needs one
    assert phone.params is None and phone.error is not None
    phone.next(entrega="retiro", stale=stale)
    assert phone.params is not None and "direccion" not in phone.params
    assert _order(phone, spec) == "Pedido: 1 × Arepa · Paso a recogerlo"


@pytest.mark.parametrize("typed", ["", "Calle 5"], ids=["empty", "typed"])
def test_an_address_on_another_screen_is_not_needed_or_sent_for_pickup(typed: str) -> None:
    spec = _delivery([HOW], [REQUIRED])
    phone = Phone(spec, AREPA)
    phone.next(**_one("p-arepa", 1))
    phone.next(entrega="retiro")
    phone.next(direccion=typed)
    assert phone.params is not None and "direccion" not in phone.params
    assert _order(phone, spec) == "Pedido: 1 × Arepa · Paso a recogerlo"


def test_delivery_without_the_address_of_another_screen_is_refused() -> None:
    spec = _delivery([HOW], [REQUIRED])
    phone = Phone(spec, AREPA)
    phone.add(**_one("p-arepa", 1))
    phone.next()
    phone.next(entrega="envio")
    phone.next()
    assert phone.params is None
    assert phone.error == "Para el envío a domicilio, escribe tu dirección en «Entrega»."
    phone.next(direccion="Calle 5")
    assert phone.params is not None and phone.params["direccion"] == "Calle 5"


@pytest.mark.parametrize(
    ("answered", "readable"),
    [
        ({"entrega": "retiro", "product_id": "x"}, True),
        ({"entrega": "retiro"}, False),  # the fixed form: as before
        ({"entrega": "envio", "product_id": "x"}, False),
        ({"product_id": "x"}, False),
    ],
)
def test_only_a_live_pickup_may_lack_a_required_address(
    answered: dict[str, str], readable: bool
) -> None:
    spec = _delivery([HOW | {"required": False}, REQUIRED])
    order = flow_order_from_response({"producto": "Arepa", "cantidad": "1"} | answered, spec)
    assert (order is not None) is readable


@pytest.mark.parametrize(("choice", "sent"), [("retiro", False), ("envio", True)])
def test_a_0_1_0_form_sends_no_address_for_pickup(choice: str, sent: bool) -> None:
    offer = Offer(
        (AREPA,), frozenset({"entrega", "direccion"}), live_screens(_delivery([HOW, OPTIONAL]))
    )
    reply = answer(
        {
            "action": "data_exchange",
            "screen": "PASO_A",
            "flow_token": "t",
            "data": {
                "producto": "p-arepa",
                "cantidad": "1",
                "entrega": choice,
                "direccion": "Calle 5",
            },
        },
        offer,
    )
    assert ("direccion" in reply["data"]["extension_message_response"]["params"]) is sent


def test_an_optional_address_is_required_for_delivery_on_the_same_screen_only() -> None:
    together = _delivery([HOW, OPTIONAL])
    assert _address(together) == "`${form.entrega} == 'envio'`"
    required = _delivery([HOW | {"required": False}, _f("address", "Dirección")])
    assert _address(required) == "`${form.entrega} == 'envio'`"
    components = compile_live_spec(required)["screens"][-1]["layout"]["children"]
    assert next(c["required"] for c in components if c.get("name") == "entrega") is True
    for address in (OPTIONAL, REQUIRED):
        apart = compile_live_spec(_delivery([HOW | {"required": False}], [address]))["screens"]
        parts = {c.get("name"): c for s in apart for c in s["layout"]["children"]}
        assert parts["entrega"]["required"] is True
        assert parts["direccion"]["required"] is False and "visible" not in parts["direccion"]
        assert parts["direccion"]["helper-text"] == "Solo si elegiste envío a domicilio."
    assert _address(_delivery([OPTIONAL])) is False
    assert _address(_delivery([REQUIRED])) is True  # no delivery: as written
    fixed = compile_spec(together)["screens"][-1]["layout"]["children"]
    assert [c["required"] for c in fixed if c.get("name") == "direccion"] == [False]

    phone = Phone(together, AREPA)
    phone.next(**_one("p-arepa", 1))
    phone.next(entrega="retiro")  # pickup: the address may stay empty
    assert phone.params is not None


def test_delivery_with_the_address_on_another_screen_is_checked_on_sending() -> None:
    phone = Phone(_delivery([OPTIONAL], [HOW]), AREPA)
    phone.next(**_one("p-arepa", 1))
    phone.next()
    phone.next(entrega="envio")
    assert phone.params is None
    assert phone.error == "Vuelve a «Entrega» y escribe tu dirección para el envío a domicilio."


def test_delivery_with_the_address_on_the_last_screen_says_so_there() -> None:
    phone = Phone(_delivery([HOW], [OPTIONAL]), AREPA)
    phone.next(**_one("p-arepa", 1))
    phone.next(entrega="envio")
    phone.next()
    assert phone.error == "Para el envío a domicilio, escribe tu dirección en «Entrega»."


@pytest.mark.parametrize("spec", [SPEC, ONLY_BASICS, SEVERAL_STEPS])
def test_the_rest_of_the_contract(spec: FormSpec) -> None:
    form = compile_live_spec(spec)
    assert (form["version"], form["data_api_version"]) == ("7.3", "4.0")
    screens = form["screens"]
    assert [s["id"] for s in screens][0] == "PRODUCTO" and len(screens) > 1
    assert not any(s["id"] == "CANTIDAD" or s.get("refresh_on_back") for s in screens)
    assert [s["id"] for s in screens if s.get("terminal")] == [screens[-1]["id"]]
    assert set(screens[1]["data"]) == {"pedido", "carrito"}
    assert all("data" not in s for s in screens[2:])
    assert screens[0]["title"] == "Elige tus productos"  # as the errors say
    first = screens[0]["layout"]["children"]
    assert [(c["name"], c["required"]) for c in first if c["type"] == "Dropdown"] == [
        ("producto", False),
        ("cantidad", False),
    ]
    (link,) = [c for c in first if c["type"] == "EmbeddedLink"]
    assert link["text"] == "Agregar otro"
    assert set(screens[0]["data"]) == {"mensaje", "productos", "pedido", "carrito"}
    *_, heading, summary, footer = screens[-1]["layout"]["children"]
    assert (heading["type"], heading["text"]) == ("TextSubheading", "Revisa tu pedido")
    assert summary["text"].endswith(".pedido}")
    static = [
        c["data-source"]
        for s in screens
        for c in s["layout"]["children"]
        if isinstance(c.get("data-source"), list)
    ]
    assert static and all(len(source) <= 200 for source in static)  # Meta's limit
    assert footer["label"] == "Enviar pedido"
    assert all(len(s["layout"]["children"]) <= 50 for s in screens)
    assert set(form["routing_model"]) == {s["id"] for s in screens}
    assert form["routing_model"][screens[-1]["id"]] == []


def test_a_screen_named_like_ours_is_refused() -> None:
    clash = replace(SPEC, screens=(replace(SPEC.screens[0], id="CANTIDAD"),))
    with pytest.raises(FlowSpecError):
        compile_live_spec(clash)


def _with_extras(count: int) -> FormSpec:
    extras = [_f("text", f"Dato {n}") for n in range(count)]
    return _spec(("Pedido", [PRODUCT, QUANTITY]), ("Datos", extras))


def test_a_last_screen_without_room_for_the_summary_is_refused() -> None:
    """Meta's 50 components: the heading, the summary and the button take 3."""
    last = compile_live_spec(_with_extras(47))["screens"][-1]
    assert len(last["layout"]["children"]) == 50
    with pytest.raises(FlowSpecError) as refused:
        compile_live_spec(_with_extras(48))
    assert (refused.value.code, refused.value.screen) == ("too_many_fields", 1)


# --- at Meta ----------------------------------------------------------------------------------


class Keys:
    def __init__(self, world: World) -> None:
        self.world, self.asked = world, []

    async def __call__(self, *, tenant_id: UUID, phone_row_id: UUID) -> None:
        self.asked.append((tenant_id, phone_row_id, list(self.world.meta.calls)))


def _live(world: World) -> LiveEndpoint:
    return LiveEndpoint("https://q.test/", Keys(world))


URI = f"https://q.test/api/whatsapp/flows/data/{TENANT}/{PHONE}"


def test_live_and_fixed_are_two_flows_and_neither_replaces_the_other() -> None:
    world = World()
    fixed = world.run(publish=True).flow
    before = list(world.meta.calls)
    live = _live(world)
    result = world.run(publish=True, live=live)
    made = result.flow
    assert (made.status, made.endpoint_mode, made.flow_json) == (
        "PUBLISHED",
        "live",
        compile_live_spec(SPEC),
    )
    assert (made.spec, made.spec_hash) == (SPEC.to_dict(), spec_hash(SPEC, URI))
    assert world.meta.endpoints == [None, URI]
    assert live.ensure_key.asked == [(TENANT, PHONE, before)]  # before anything at Meta
    assert result.replaced == []
    # Again: nothing new. Another address needs another Flow.
    assert world.run(publish=True, live=live).flow.id == made.id
    assert len(world.meta.flows) == 2 and world.meta.calls.count("publish") == 2
    moved = world.run(publish=True, live=replace(live, base_url="https://other.test"))
    assert [f.id for f in moved.replaced] == [made.id]
    assert world.repo.rows[fixed.id].replaced_at is None
    assert world.repo.rows[fixed.id].flow_json == compile_spec(SPEC)


def test_a_key_that_fails_creates_nothing_and_a_dry_run_asks_for_none() -> None:
    world = World()

    async def broken(**_: Any) -> None:
        raise RuntimeError("no key")

    live = LiveEndpoint("https://q.test", broken)
    assert world.run(live=live, dry_run=True).action == "would_create"
    with pytest.raises(RuntimeError):
        world.run(publish=True, live=live)
    assert world.meta.calls == [] and world.repo.rows == {}


def test_publishing_other_questions_says_that_live_is_paused(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    world.run(publish=True)
    live = world.run(publish=True, live=_live(world)).flow
    world.run(publish=True)
    assert "live_paused" not in caplog.text
    world.run(_other_spec(), publish=True)
    assert "live_paused" in caplog.text and str(live.id) in caplog.text
    assert world.repo.rows[live.id].replaced_at is None


def test_a_live_draft_is_off_until_published_and_is_made_only_once() -> None:
    world = World()
    fixed = world.run(publish=True).flow
    draft = world.run(live=_live(world))
    assert (draft.flow.status, draft.flow.replaced_by_flow_id) == ("DRAFT", fixed.id)
    assert draft.replaced == []
    again = world.run(live=_live(world)).flow
    assert again.id == draft.flow.id and world.meta.calls.count("create") == 2
    on = world.run(publish=True, live=_live(world)).flow
    assert (on.id, on.status, on.replaced_at) == (again.id, "PUBLISHED", None)
    assert world.run(live=_live(world)).flow.replaced_at is None


def test_a_live_draft_made_before_any_fixed_form_is_closed_by_the_first_one() -> None:
    world = World()
    draft = world.run(live=_live(world)).flow
    assert draft.replaced_at is None
    fixed = world.run(publish=True).flow
    assert world.repo.rows[draft.id].replaced_by_flow_id == fixed.id


def test_the_first_fixed_form_closes_a_live_one_published_by_hand() -> None:
    world = World()
    draft = world.run(live=_live(world)).flow
    world.repo.set_status(tenant_id=TENANT, flow_id=draft.id, status="PUBLISHED")  # the webhook
    fixed = world.run(publish=True).flow
    assert world.repo.rows[draft.id].replaced_by_flow_id == fixed.id


def test_a_new_fixed_form_never_turns_off_the_operators_live_one() -> None:
    world = World()
    fixed = world.run(publish=True).flow
    on = world.run(publish=True, live=_live(world)).flow
    world.repo.set_status(tenant_id=TENANT, flow_id=fixed.id, status="BLOCKED")
    world.run(_other_spec(), publish=True)
    assert world.repo.rows[on.id].replaced_at is None


# --- the command ------------------------------------------------------------------------------


def _live_cli(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    fixed: list[FlowRecord],
    *args: str,
    on_sale: bool = True,
    allowed: str = str(TENANT),
) -> int:
    monkeypatch.setenv(flows_cli.LIVE_TENANTS_ENV, allowed)
    monkeypatch.setattr(flows_cli, "sells_anything", lambda *_: on_sale)
    monkeypatch.setattr(flows_cli, "list_order_flows", lambda *_: fixed)
    monkeypatch.setattr(flows_cli, "production_flow_key_service", lambda: _KeyService(world))
    return _cli(world, monkeypatch, 1, "--live", *args)


class _KeyService:
    def __init__(self, world: World) -> None:
        self.ensure_key = Keys(world)


def test_cli_live_uses_the_questions_of_the_published_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_PUBLIC_URL", "https://q.test")
    world = World()
    fixed = world.run(_other_spec(), publish=True).flow
    assert _live_cli(world, monkeypatch, [fixed], "--publish") == 0
    (live,) = [f for f in world.repo.rows.values() if f.endpoint_mode == "live"]
    assert (live.spec, live.status) == (fixed.spec, "PUBLISHED")


@pytest.mark.parametrize("case", ["no form", "blocked", "no spec", "http"])
def test_cli_live_refuses_without_a_fallback_or_an_https_address(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    monkeypatch.setenv("QUALIFY_PUBLIC_URL", "http://q.test" if case == "http" else "https://q")
    world = World()
    fixed = world.run(publish=True).flow
    calls = list(world.meta.calls)
    forms = {
        "no form": [],
        "blocked": [replace(fixed, status="BLOCKED"), fixed],
        "no spec": [replace(fixed, spec=None)],
        "http": [fixed],
    }[case]
    assert _live_cli(world, monkeypatch, forms, "--publish") == flows_cli.EXIT_USAGE
    assert world.meta.calls == calls


def test_cli_live_is_not_published_with_nothing_on_sale(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("QUALIFY_PUBLIC_URL", "https://q.test")
    world = World()
    fixed = [world.run(publish=True).flow]
    calls = list(world.meta.calls)
    code = _live_cli(world, monkeypatch, fixed, "--publish", on_sale=False)
    assert code == flows_cli.EXIT_USAGE and world.meta.calls == calls
    assert "no product on sale" in capsys.readouterr().err
    assert _live_cli(world, monkeypatch, fixed, on_sale=False) == 0  # without --publish: not sent


@pytest.mark.parametrize("args", [("--publish",), ("--dry-run",)])
def test_cli_says_when_the_form_is_too_long_for_live(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], args: tuple[str, ...]
) -> None:
    monkeypatch.setenv("QUALIFY_PUBLIC_URL", "https://q.test")
    world = World()
    fixed = [world.run(_with_extras(49), publish=True).flow]
    calls = list(world.meta.calls)
    assert _live_cli(world, monkeypatch, fixed, *args) == flows_cli.EXIT_REFUSED
    assert "el paso 2 tiene demasiados datos" in capsys.readouterr().err
    assert world.meta.calls == calls


def test_without_the_flag_nothing_live_is_made(monkeypatch: pytest.MonkeyPatch) -> None:
    world = World()
    assert _cli(world, monkeypatch, 1, "--publish") == 0
    assert [f.endpoint_mode for f in world.repo.rows.values()] == ["none"]
    with pytest.raises(SystemExit):
        _live_cli(world, monkeypatch, [], "--deprecate-replaced")


def test_the_fixed_form_did_not_change() -> None:
    """Its hash names every Flow already at Meta."""
    assert spec_hash(load_unstored_spec()) == HASH_BEFORE_LIVE


def test_a_flow_with_no_stored_spec_is_read_as_before_the_address_question() -> None:
    sent = {"producto": "Arepa", "cantidad": "2", "entrega": "envio", "notas": ""}
    order = flow_order_from_response(sent)
    assert order is not None and (order.spec_hash, order.fields) == (HASH_BEFORE_LIVE, ())
    assert flow_order_text(order) == "Pedido: 2 × Arepa · Envío a domicilio"


def test_a_published_fixed_form_changes_only_when_published_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = World()
    old = world.run(load_unstored_spec(), publish=True).flow
    assert world.repo.rows == {old.id: old}
    assert _cli(world, monkeypatch, 1, "--publish") == 0  # the operator, standard form
    (new,) = [f for f in world.repo.rows.values() if f.id != old.id]
    assert (new.spec, new.status) == (SPEC.to_dict(), "PUBLISHED")
    assert world.repo.rows[old.id].replaced_by_flow_id == new.id
    assert world.repo.rows[old.id].spec == old.spec


HASH_BEFORE_LIVE = "9e08431071d2e14556006094e4802cfafcaa7fcf627347fa7c4f055bb157b2ec"


# --- the off switch, the allowlist and the key rotation (m-25379656) --------------------------


def _on(monkeypatch: pytest.MonkeyPatch) -> tuple[World, FlowRecord, FlowRecord]:
    monkeypatch.setenv("QUALIFY_PUBLIC_URL", "https://q.test")
    world = World()
    fixed = world.run(publish=True).flow
    assert _live_cli(world, monkeypatch, [fixed], "--publish") == 0
    (live,) = [f for f in world.repo.rows.values() if f.endpoint_mode == "live"]
    return world, fixed, live


def test_cli_off_marks_live_replaced_by_the_fixed_form_without_calling_meta(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world, fixed, live = _on(monkeypatch)
    monkeypatch.delenv("QUALIFY_PUBLIC_URL")  # not needed to turn it off
    calls = list(world.meta.calls)
    assert _live_cli(world, monkeypatch, [fixed], "--off", "--dry-run", allowed="") == 0
    assert world.repo.rows[live.id].replaced_at is None
    assert "se apagaría" in capsys.readouterr().out
    assert _live_cli(world, monkeypatch, [fixed], "--off", allowed="") == 0
    off = world.repo.rows[live.id]
    assert off.replaced_by_flow_id == fixed.id and off.replaced_at is not None
    assert world.repo.rows[fixed.id].replaced_at is None and world.meta.calls == calls
    assert _live_cli(world, monkeypatch, [fixed], "--off", allowed="") == 0
    assert "ya está apagado" in capsys.readouterr().out
    assert world.repo.rows[live.id] == off


def test_cli_off_refuses_when_no_fixed_form_was_ever_published(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world, fixed, live = _on(monkeypatch)
    world.repo.rows[fixed.id] = replace(fixed, status="DRAFT")  # never published
    assert _live_cli(world, monkeypatch, [], "--off") == flows_cli.EXIT_USAGE
    assert world.repo.rows[live.id].replaced_at is None
    assert "ningún formulario fijo publicado" in capsys.readouterr().err


def test_a_live_form_turned_off_is_deprecated_only_after_7_days_and_then_made_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, fixed, live = _on(monkeypatch)
    assert _live_cli(world, monkeypatch, [fixed], "--off") == 0

    def deprecate(after: timedelta) -> list[str]:
        class Synced:
            async def sync_from_meta(self, **_: Any) -> None:
                return None

        class NoCampaigns:
            def list_campaigns(self, **_: Any) -> list[Any]:
                return []

        world.repo.recent_sends = lambda **_: []  # type: ignore[method-assign]
        results = asyncio.run(
            world.service.deprecate_replaced(
                tenant_id=TENANT,
                connection_id=CONNECTION,
                templates=world.templates,
                template_sync=Synced(),
                campaigns=NoCampaigns(),
                now=datetime.now(UTC) + after,
                dry_run=True,
            )
        )
        return [r.outcome for r in results]

    assert deprecate(timedelta(days=6)) == ["too_recent"]
    assert deprecate(timedelta(days=8)) == ["would_deprecate"]
    world.repo.set_status(tenant_id=TENANT, flow_id=live.id, status="DEPRECATED")
    world.meta.flows = [
        replace(f, status="DEPRECATED") if f.id == live.meta_flow_id else f
        for f in world.meta.flows
    ]
    assert _live_cli(world, monkeypatch, [fixed], "--publish") == 0
    (again,) = [
        f for f in world.repo.rows.values() if f.endpoint_mode == "live" and f.id != live.id
    ]
    assert (again.status, again.replaced_at) == ("PUBLISHED", None)


@pytest.mark.parametrize(
    "allowed, message",
    [
        ("", "no está autorizado"),
        (str(UUID(int=13)), "no está autorizado"),
        (f"{TENANT},bianki", "no es un UUID"),
    ],
    ids=["empty", "another business", "not a uuid"],
)
def test_cli_publishes_live_only_for_listed_businesses(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    allowed: str,
    message: str,
) -> None:
    monkeypatch.setenv("QUALIFY_PUBLIC_URL", "https://q.test")
    world = World()
    fixed = [world.run(publish=True).flow]
    calls = list(world.meta.calls)
    for args in (("--publish",), ()):  # without --publish too
        code = _live_cli(world, monkeypatch, fixed, *args, allowed=allowed)
        assert code == flows_cli.EXIT_USAGE and world.meta.calls == calls
        assert message in capsys.readouterr().err
    assert _live_cli(world, monkeypatch, fixed, "--publish", "--dry-run", allowed=allowed) == 0
    assert "sin --dry-run se negaría" in capsys.readouterr().out


class _Rotation:
    def __init__(self, signature: str = "VALID") -> None:
        self.signature, self.calls = signature, []

    async def rotate_key(self, **ids: UUID) -> object:
        self.calls.append(("rotate", ids))
        return SimpleNamespace(public_key_pem="PUBLIC-KEY-PEM")

    async def read_signature_status(self, **ids: UUID) -> FlowKeyStatus:
        self.calls.append(("status", ids))
        return FlowKeyStatus(self.signature, True)


@pytest.mark.parametrize("signature, code", [("VALID", 0), ("MISMATCH", 1)])
def test_cli_rotate_key_rotates_and_says_what_meta_answers(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    signature: str,
    code: int,
) -> None:
    world, keys = World(), _Rotation(signature)
    monkeypatch.setattr(flows_cli, "business_name", lambda _: "Bianki")
    monkeypatch.setattr(flows_cli, "numbers_of", lambda _: [(PHONE, CONNECTION, "+57 1")])
    args = ["--tenant", str(TENANT), "--rotate-key"]
    assert flows_cli.main([*args, "--dry-run"], keys=keys) == 0 and keys.calls == []
    assert flows_cli.main(args, keys=keys) == code
    ids = {"tenant_id": TENANT, "phone_row_id": PHONE}
    assert keys.calls == [("rotate", ids), ("status", ids)]
    out, err = capsys.readouterr()
    assert signature in out and "PUBLIC-KEY-PEM" not in out + err
    assert (flows_cli.KEY_UNCONFIRMED in err) == (signature != "VALID")
    assert world.meta.calls == []


@pytest.mark.parametrize(
    "status, replaced, warning",
    [
        ("BLOCKED", False, "no reciben ninguno"),
        ("THROTTLED", False, "10 clientes por hora"),
        ("PUBLISHED", True, "versión anterior"),
    ],
)
def test_cli_off_warns_about_the_fixed_form_customers_are_left_with(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status: str,
    replaced: bool,
    warning: str,
) -> None:
    world, fixed, live = _on(monkeypatch)
    at = datetime.now(UTC) if replaced else None
    world.repo.rows[fixed.id] = replace(fixed, status=status, replaced_at=at)
    assert _live_cli(world, monkeypatch, [], "--off", "--dry-run") == 0
    out = capsys.readouterr().out
    assert warning in out and "sin --dry-run" in out and "negocio: Bianki" in out
    assert _live_cli(world, monkeypatch, [], "--off") == 0
    assert warning in capsys.readouterr().out
    assert world.repo.rows[live.id].replaced_by_flow_id == fixed.id


@pytest.mark.parametrize("fails", ["rotate", "status"])
def test_cli_rotate_key_only_says_the_key_changed_once_it_did(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fails: str
) -> None:
    class Failing(_Rotation):
        async def rotate_key(self, **ids: UUID) -> object:
            if fails == "rotate":
                raise WhatsAppApiError("no", status=400)
            return await super().rotate_key(**ids)

        async def read_signature_status(self, **ids: UUID) -> FlowKeyStatus:
            raise WhatsAppApiError("no", status=500)

    monkeypatch.setattr(flows_cli, "business_name", lambda _: "Bianki")
    monkeypatch.setattr(flows_cli, "numbers_of", lambda _: [(PHONE, CONNECTION, "+57 1")])
    args = ["--tenant", str(TENANT), "--rotate-key"]
    assert flows_cli.main(args, keys=Failing()) == flows_cli.EXIT_REFUSED
    err = capsys.readouterr().err
    assert "Meta rechazó" in err and (flows_cli.KEY_UNCONFIRMED in err) == (fails == "status")
