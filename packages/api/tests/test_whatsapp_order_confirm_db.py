"""m-25379654: confirming an order lowers the stock once, against Postgres and through the
production doors: double and concurrent taps, short stock, an order that changed meanwhile,
several lines, untracked and deleted products, tenant isolation, and the webhook's own save."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import update

from qualify_api.catalog.models import BrandProduct
from qualify_api.catalog.service import CatalogService, StockChanged
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.creative.media import LocalMediaStore
from qualify_api.inbox.models import Thread
from qualify_api.tenancy.models import Brand, Tenant, User
from qualify_api.whatsapp.catalog import load_cart_products_for_phone
from qualify_api.whatsapp.models import WhatsAppPhoneNumber, WhatsAppThreadState
from qualify_api.whatsapp.order_confirm import (
    OrderChanged,
    StockCheck,
    check_stock,
    confirm_order,
)
from qualify_api.whatsapp.orders import FlowLine, read_order, record_flow_order
from qualify_api.whatsapp.orders import FlowOrder as Answer
from qualify_api.whatsapp.repository import PostgresWhatsAppInboxRepository

pytestmark = pytest.mark.db

NOW = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)


@dataclass(frozen=True)
class Shop:
    tenant: UUID
    user: UUID
    brand: UUID
    phone: UUID
    thread: UUID

    def product(self, name: str, stock: int | None) -> str:
        with tenant_session(self.tenant) as session:
            product = BrandProduct(
                tenant_id=self.tenant,
                brand_id=self.brand,
                name=name,
                slug=f"s-{uuid4()}",
                price_amount=Decimal(6000),
                price_currency="COP",
                stock_qty=stock,
            )
            session.add(product)
            session.flush()
            return str(product.id)

    def stock(self, product_id: str) -> int | None:
        with tenant_session(self.tenant) as session:
            row = session.get(BrandProduct, UUID(product_id))
            assert row is not None
            return row.stock_qty

    def context(self) -> dict[str, Any]:
        with tenant_session(self.tenant) as session:
            row = session.get(WhatsAppThreadState, self.thread)
            return dict(row.context) if row is not None else {}

    def order(self, *lines: tuple[str, str, int], wamid: str = "wamid.1") -> str:
        record = {
            "items": [
                {"product_id": i, "name": name, "qty": qty, "linked": True}
                for i, name, qty in lines
            ],
            "source": "flow",
            "confirmable": True,
            "source_message_id": wamid,
        }
        with tenant_session(self.tenant) as session:
            session.merge(
                WhatsAppThreadState(
                    thread_id=self.thread, tenant_id=self.tenant, context={"_order": record}
                )
            )
        return wamid

    def check(self) -> StockCheck:
        order = read_order(self.context())
        assert order is not None
        return check_stock(self.tenant, [order])[0]

    def confirm(self, wamid: str = "wamid.1", seen: StockCheck | None = None) -> bool:
        return confirm_order(
            self.tenant,
            self.thread,
            self.user,
            source_message_id=wamid,
            seen=seen or self.check(),
            at=NOW,
        )


@pytest.fixture
def shop() -> Shop:
    return _shop()


def _shop() -> Shop:
    tenant_id = uuid4()
    with admin_session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                name="t-order-confirm",
                country="CO",
                timezone="America/Bogota",
                currency="COP",
            )
        )
        session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant_id, email=f"{uuid4()}@orders.co", display_name="A")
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
            waba_id=f"waba-{uuid4()}",
            phone_number_id=f"pn-{uuid4()}",
            display_phone_number="+57 300 000 0000",
        )
        thread = Thread(
            tenant_id=tenant_id,
            connection_id=connection.id,
            channel="whatsapp",
            external_thread_id=f"57{uuid4().int % 10**10}",
            status="open",
        )
        session.add_all([phone, thread])
        session.flush()
        return Shop(tenant_id, user_id, brand_id, phone.id, thread.id)


def test_confirming_twice_lowers_the_stock_once(shop: Shop) -> None:
    arepa = shop.product("Arepa", 5)
    shop.order((arepa, "Arepa", 2))
    seen = shop.check()
    assert seen == StockCheck(tracked=1)
    assert shop.stock(arepa) == 5  # an order nobody confirmed touches nothing

    assert shop.confirm(seen=seen) is True
    assert shop.confirm("wamid.1", StockCheck()) is True  # it was: nothing is taken again

    assert shop.stock(arepa) == 3
    mark = shop.context()["_order"]["owner_confirmed"]
    assert mark == {"at": NOW.isoformat(), "by": str(shop.user), "stock": {arepa: 2}}
    order = read_order(shop.context())
    assert order is not None and order.owner_confirmed_at == NOW


def test_concurrent_confirmations_lower_the_stock_once(shop: Shop) -> None:
    arepa = shop.product("Arepa", 50)
    shop.order((arepa, "Arepa", 2))
    seen = shop.check()
    with ThreadPoolExecutor(6) as pool:
        done = list(pool.map(lambda _: shop.confirm(seen=seen), range(12)))
    assert done == [True] * 12  # every tap reads the same answer
    assert shop.stock(arepa) == 48


def test_short_stock_is_told_first_and_confirming_leaves_zero(shop: Shop) -> None:
    arepa = shop.product("Arepa", 2)
    shop.order((arepa, "Arepa", 5))
    with pytest.raises(OrderChanged):  # the owner had not seen that it falls short
        shop.confirm(seen=StockCheck(tracked=1))
    assert shop.stock(arepa) == 2 and "owner_confirmed" not in shop.context()["_order"]

    assert shop.check() == StockCheck(tracked=1, short=(("Arepa", 2),))
    assert shop.confirm() is True
    assert shop.stock(arepa) == 0
    assert shop.context()["_order"]["owner_confirmed"]["stock"] == {arepa: 2}


def test_two_orders_for_the_last_unit_the_second_is_asked_again(shop: Shop) -> None:
    arepa = shop.product("Arepa", 1)
    shop.order((arepa, "Arepa", 1))
    seen = shop.check()
    shop.confirm(seen=seen)
    shop.order((arepa, "Arepa", 1), wamid="wamid.2")
    with pytest.raises(OrderChanged):
        shop.confirm("wamid.2", seen)
    assert shop.stock(arepa) == 0


def test_a_replaced_order_is_not_confirmed(shop: Shop) -> None:
    arepa = shop.product("Arepa", 5)
    shop.order((arepa, "Arepa", 1), wamid="wamid.new")
    with pytest.raises(OrderChanged):
        shop.confirm("wamid.old", StockCheck(tracked=1))
    assert shop.stock(arepa) == 5


def test_several_lines_go_together(shop: Shop) -> None:
    arepa, jugo = shop.product("Arepa", 9), shop.product("Jugo", 9)
    agua = shop.product("Agua", None)
    shop.order((arepa, "Arepa", 1), (jugo, "Jugo", 2), (arepa, "Arepa", 3), (agua, "Agua", 4))
    seen = shop.check()
    assert seen == StockCheck(tracked=2, partial=True)
    with tenant_session(shop.tenant) as session:
        session.get_one(BrandProduct, UUID(jugo)).stock_qty = 1
    with pytest.raises(OrderChanged):
        shop.confirm(seen=seen)
    assert (shop.stock(arepa), shop.stock(jugo)) == (9, 1)

    shop.confirm()
    assert (shop.stock(arepa), shop.stock(jugo), shop.stock(agua)) == (5, 0, None)


def test_a_deleted_product_does_not_block_the_rest(shop: Shop) -> None:
    arepa, gone = shop.product("Arepa", 5), str(uuid4())
    shop.order((arepa, "Arepa", 1), (gone, "Jugo", 1))
    assert shop.check() == StockCheck(tracked=1, partial=True, missing=("Jugo",))
    assert shop.confirm() is True
    assert shop.stock(arepa) == 4


def test_another_business_neither_confirms_nor_lowers(shop: Shop) -> None:
    other = _shop()
    arepa = shop.product("Arepa", 5)
    shop.order((arepa, "Arepa", 1))
    with pytest.raises(OrderChanged):
        confirm_order(
            other.tenant,
            shop.thread,
            other.user,
            source_message_id="wamid.1",
            seen=StockCheck(tracked=1),
            at=NOW,
        )
    # An order of `other` that names a product of `shop` finds nothing to lower.
    other.order((arepa, "Arepa", 1))
    assert other.check() == StockCheck(missing=("Arepa",))
    other.confirm()
    assert shop.stock(arepa) == 5


def test_the_product_is_looked_up_in_the_numbers_brand_only(shop: Shop) -> None:
    mine, foreign = shop.product("Arepa", 5), _shop().product("Ajena", 5)
    with admin_session() as session:
        brand = Brand(tenant_id=shop.tenant, name="Otra marca")
        session.add(brand)
        session.flush()
        brand_id = brand.id
    sibling = Shop(shop.tenant, shop.user, brand_id, shop.phone, shop.thread).product("Otra", 5)
    found = load_cart_products_for_phone(shop.phone, [UUID(i) for i in (mine, foreign, sibling)])
    assert set(found) == {mine}


def test_the_webhooks_next_order_keeps_the_mark_in_the_archive(shop: Shop) -> None:
    arepa = shop.product("Arepa", 5)
    shop.order((arepa, "Arepa", 1))
    shop.confirm()
    repo = PostgresWhatsAppInboxRepository()
    with repo.transaction() as tx:
        tx.lock_thread(shop.thread)
        stored = tx.get_thread_state(shop.thread)
        assert stored is not None
        record_flow_order(
            stored.context,
            Answer(product="Arepa", qty=1),
            confirmed_at=NOW,
            source_message_id="wamid.2",
            archived_at=NOW,
            flow_id=uuid4(),
        )
        tx.save_thread_state(
            thread_id=shop.thread, tenant_id=shop.tenant, state=stored, archive_payment=True
        )
    context = shop.context()
    assert "owner_confirmed" not in context["_order"]
    assert context["_orders_previous"][0]["order"]["owner_confirmed"]["stock"] == {arepa: 1}
    with pytest.raises(OrderChanged):  # the archived order is not confirmed again
        shop.confirm("wamid.1", StockCheck(tracked=1))
    assert shop.stock(arepa) == 4


def test_a_confirmation_waits_for_the_webhook_and_is_refused_if_it_replaced_the_order(
    shop: Shop,
) -> None:
    arepa = shop.product("Arepa", 5)
    shop.order((arepa, "Arepa", 1))
    seen = shop.check()
    repo = PostgresWhatsAppInboxRepository()
    with ThreadPoolExecutor(1) as pool:
        with repo.transaction() as tx:
            tx.lock_thread(shop.thread)
            stored = tx.get_thread_state(shop.thread)
            assert stored is not None
            tap = pool.submit(shop.confirm, "wamid.1", seen)
            with pytest.raises(TimeoutError):
                tap.result(timeout=1)
            stored.context["_order"]["source_message_id"] = "wamid.2"
            tx.save_thread_state(thread_id=shop.thread, tenant_id=shop.tenant, state=stored)
        with pytest.raises(OrderChanged):
            tap.result(timeout=20)
    assert shop.stock(arepa) == 5


def test_every_line_of_a_form_order_takes_its_stock(shop: Shop) -> None:
    arepa, jugo = shop.product("Arepa", 5), shop.product("Jugo", 4)
    context: dict[str, Any] = {}
    record_flow_order(
        context,
        Answer(
            product="Arepa",
            qty=2,
            product_id=UUID(arepa),
            more=(FlowLine("Jugo", 3, UUID(jugo)),),
        ),
        confirmed_at=NOW,
        source_message_id="wamid.1",
        archived_at=NOW,
        flow_id=uuid4(),
        products=load_cart_products_for_phone(shop.phone, [UUID(arepa), UUID(jugo)]),
    )
    with tenant_session(shop.tenant) as session:
        session.merge(
            WhatsAppThreadState(thread_id=shop.thread, tenant_id=shop.tenant, context=context)
        )

    assert shop.confirm() is True

    assert (shop.stock(arepa), shop.stock(jugo)) == (3, 1)


def test_nothing_tracked_only_marks_the_order(shop: Shop) -> None:
    agua = shop.product("Agua", None)
    shop.order((agua, "Agua", 1))
    assert shop.check() == StockCheck()
    assert shop.confirm() is False
    assert shop.stock(agua) is None and "owner_confirmed" in shop.context()["_order"]


def test_a_cart_stored_before_the_mark_is_not_confirmed(shop: Shop) -> None:
    arepa = shop.product("Arepa", 5)
    shop.order((arepa, "Arepa", 1))
    old = shop.context()["_order"] | {"source": "cart"}
    del old["confirmable"]
    with tenant_session(shop.tenant) as session:
        session.get_one(WhatsAppThreadState, shop.thread).context = {"_order": old}
    with pytest.raises(OrderChanged):
        shop.confirm(seen=StockCheck(tracked=1))
    assert shop.stock(arepa) == 5


def test_the_editor_never_erases_a_deduction(shop: Shop, tmp_path: Path) -> None:
    arepa = shop.product("Arepa", 9)
    shop.order((arepa, "Arepa", 2))
    catalog = CatalogService(store=LocalMediaStore(tmp_path))

    def save(shown: int | None, new: int | None) -> None:
        catalog.update_product(
            tenant_id=shop.tenant, product_id=UUID(arepa), name="Otra", stock_change=(shown, new)
        )

    shop.confirm()  # while the editor shows 9
    with pytest.raises(StockChanged, match="de Arepa cambiaron mientras editabas: ahora son 7"):
        save(9, 20)
    with tenant_session(shop.tenant) as session:
        row = session.get_one(BrandProduct, UUID(arepa))
        assert (row.stock_qty, row.name) == (7, "Arepa")  # nothing was saved, not even the name
    save(7, 20)
    assert shop.stock(arepa) == 20
    with pytest.raises(StockChanged, match="ahora son 20"):
        save(None, 3)
    save(20, None)
    with pytest.raises(StockChanged, match="ahora no llevas la cuenta"):
        save(20, 5)


def test_an_editor_save_waits_for_a_confirmation_in_flight(shop: Shop, tmp_path: Path) -> None:
    arepa = shop.product("Arepa", 9)
    with ThreadPoolExecutor(1) as pool:
        with tenant_session(shop.tenant) as session:
            session.execute(
                update(BrandProduct).where(BrandProduct.id == UUID(arepa)).values(stock_qty=7)
            )
            edit = pool.submit(
                CatalogService(store=LocalMediaStore(tmp_path)).update_product,
                tenant_id=shop.tenant,
                product_id=UUID(arepa),
                stock_change=(9, 20),
            )
            with pytest.raises(TimeoutError):
                edit.result(timeout=1)
        with pytest.raises(StockChanged):
            edit.result(timeout=20)
    assert shop.stock(arepa) == 7
