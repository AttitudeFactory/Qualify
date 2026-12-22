"""The owner confirms an order and the stock goes down, once (m-25379654, E-5).

Only an order linked to the Galería that a person still has to look at is confirmed here: a
catalog cart or a live-form order (`OrderSummary.confirmable`). Nothing is sent to the customer.

**Once.** The mark is `_order.owner_confirmed` (`{at, by, stock}`), written in the transaction
that lowers `brand_products.stock_qty`, under the lock of the conversation's row. The webhook
worker takes the same lock before it reads and saves the whole context, so it can neither drop
the mark nor replace the order halfway. The mark follows the order to the archive.

**What the owner saw is what happens.** `confirm_order` takes the order's `source_message_id`
and the `StockCheck` that was on screen; if either is no longer true nothing changes and
`OrderChanged` asks for another look.

**Not enough stock.** The owner may confirm anyway: the product stays at 0 (what was left went
into this order), never below. NULL stock (not tracked) is never touched; a product deleted
meanwhile has nothing to lower. Several lines go together or not at all.

The Galería editor writes the same column: it saves a new count only over the one it showed
(`CatalogService.update_product`, `stock_change`), so it never erases what was taken here.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from qualify_api.catalog.models import BrandProduct
from qualify_api.inbox.models import Thread
from qualify_api.tenancy.acting import require_acting_member
from qualify_api.whatsapp.models import WhatsAppThreadState
from qualify_api.whatsapp.orders import CTX_ORDER_RECORD, OrderSummary, read_order


class OrderChanged(Exception):
    """The order or its stock is no longer what the owner had on screen; nothing changed."""


@dataclass(frozen=True)
class StockCheck:
    """What confirming an order would find, by the names on its lines."""

    #: Products of the order whose stock is tracked.
    tracked: int = 0
    #: Tracked and not: some line has nothing to subtract from.
    partial: bool = False
    #: (name, units left) of each product with less than the order asks for.
    short: tuple[tuple[str, int], ...] = ()
    #: Products deleted from the Galería since the order arrived.
    missing: tuple[str, ...] = ()


_MARK_CONFIRMED = text(
    """
    UPDATE whatsapp_thread_state
       SET context = jsonb_set(context, '{_order,owner_confirmed}', CAST(:mark AS jsonb)),
           updated_at = now()
     WHERE thread_id = :thread_id
    """
)


def _read_stock(
    session: Session, order: OrderSummary, *, lock: bool = False
) -> tuple[StockCheck, dict[UUID, int]]:
    """The check, and the units to take from each tracked product."""
    wanted: Counter[UUID] = Counter()
    names: dict[UUID, str] = {}
    for line in order.lines:
        if line.linked:
            product_id = UUID(line.product_id)
            wanted[product_id] += line.qty
            names.setdefault(product_id, line.name)
    query = (
        select(BrandProduct.id, BrandProduct.stock_qty)
        .where(BrandProduct.id.in_(wanted))
        .order_by(BrandProduct.id)  # one order of locks: two orders never deadlock
    )
    stock = {r.id: r.stock_qty for r in session.execute(query.with_for_update() if lock else query)}
    tracked = {i: left for i, left in stock.items() if left is not None}
    check = StockCheck(
        tracked=len(tracked),
        partial=bool(tracked)
        and (len(tracked) < len(names) or not all(line.linked for line in order.lines)),
        short=tuple(
            (names[i], tracked[i]) for i in names if i in tracked and tracked[i] < wanted[i]
        ),
        missing=tuple(names[i] for i in names if i not in stock),
    )
    return check, {i: min(wanted[i], left) for i, left in tracked.items()}


def check_stock(tenant_id: UUID, orders: Sequence[OrderSummary]) -> list[StockCheck]:
    with tenant_session(tenant_id) as session:
        return [_read_stock(session, order)[0] for order in orders]


def confirm_order(
    tenant_id: UUID,
    thread_id: UUID,
    user_id: UUID,
    *,
    source_message_id: str | None,
    seen: StockCheck,
    at: datetime,
) -> bool:
    """Whether units were taken for this order. Already confirmed (a second tap, tab or
    person): nothing changes, and the answer is what the first one did."""
    require_acting_member(tenant_id)
    with tenant_session(tenant_id) as session:
        session.execute(
            select(Thread.id).where(Thread.id == thread_id).with_for_update(key_share=True)
        )
        context = session.scalar(
            select(WhatsAppThreadState.context).where(WhatsAppThreadState.thread_id == thread_id)
        )
        order = read_order(context)
        if (
            order is None
            or not order.confirmable
            or order.source_message_id is None
            or order.source_message_id != source_message_id
        ):
            raise OrderChanged
        if order.owner_confirmed_at is not None:
            return any(context[CTX_ORDER_RECORD]["owner_confirmed"]["stock"].values())
        check, taken = _read_stock(session, order, lock=True)
        if check != seen:
            raise OrderChanged
        for product_id, qty in taken.items():
            session.execute(
                update(BrandProduct)
                .where(BrandProduct.id == product_id, BrandProduct.stock_qty >= qty)
                .values(stock_qty=BrandProduct.stock_qty - qty, updated_at=func.now())
            )
        mark = {
            "at": at.isoformat(),
            "by": str(user_id),
            "stock": {str(product_id): qty for product_id, qty in taken.items()},
        }
        session.execute(_MARK_CONFIRMED, {"thread_id": thread_id, "mark": json.dumps(mark)})
    return any(taken.values())


__all__ = ["OrderChanged", "StockCheck", "check_stock", "confirm_order"]
