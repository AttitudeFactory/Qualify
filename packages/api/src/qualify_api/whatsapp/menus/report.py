"""`just wa-menu-report`: how each number's menu stands before moving it to the order form
(m-25389304).

    python -m qualify_api.whatsapp.menus.report [--tenant <uuid>]...

Read-only: nothing is written and Meta is not called. Without `--tenant` it lists every
business with a WhatsApp number (ids through `admin_session`, then one `tenant_session` per
business). Never prints message texts, payment data or phone numbers: business, number, menu
and step names only.

How a customer can order is read from the steps reachable from any entry point, never from
step names. Exit 0 done, 1 some business or menu could not be read, 2 malformed arguments
(argparse), 4 no WhatsApp number (a requested business, or none at all).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text

from qualify_api.catalog.models import BrandProduct
from qualify_api.connections.fsm import ConnectionStatus
from qualify_api.connections.models import SocialConnection
from qualify_api.tenancy.models import Tenant
from qualify_api.whatsapp.catalog import to_catalog_items
from qualify_api.whatsapp.flow_endpoint import products_on_sale
from qualify_api.whatsapp.flows import find_order_flow
from qualify_api.whatsapp.menus.schema import (
    FlowNode,
    HandoffNode,
    MenuDefinition,
    OrderSummaryNode,
    ProductsNode,
    TextNode,
)
from qualify_api.whatsapp.menus.starter import (
    PAYMENT_ANSWER_NODE_ID,
    gives_payment_data,
    reachable_nodes,
)
from qualify_api.whatsapp.models import (
    BrandPaymentMethod,
    WhatsAppMenu,
    WhatsAppMenuVersion,
    WhatsAppPhoneNumber,
)
from qualify_api.whatsapp.worker import DiscoveredTenants

EXIT_OK = 0
EXIT_UNREADABLE = 1
EXIT_USAGE = 4
BY_MENU = "pedido por menú"
BY_FORM = "formulario"


@dataclass(frozen=True)
class NumberFacts:
    """What Postgres says about one number. `menu_name` None = no published menu."""

    menu_name: str | None = None
    version: int = 0
    paused: bool = False
    form: str | None = None  # the sendable order form: "en vivo" / "fijo"
    has_business: bool = True
    connected: bool = True  # the sender only claims rows of an `active` connection
    products_on_sale: bool = True  # what the menu's products step would list
    form_has_products: bool = True  # the live form's own rule; a fixed form needs none
    #: Active payment methods as `(has_qr, pay_on_delivery)`.
    methods: tuple[tuple[bool, bool], ...] = ()


@dataclass(frozen=True)
class NumberReport:
    lines: tuple[str, ...]
    unreadable: bool = False


def _join(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} y {parts[-1]}"


def build_report(definition: object, facts: NumberFacts) -> NumberReport:
    """`definition` is the published version's stored jsonb (ignored without a menu)."""
    menu: MenuDefinition | None = None
    unreadable = False
    if facts.menu_name is not None:
        try:
            menu = MenuDefinition.model_validate(definition)
        except ValidationError:  # its message quotes the menu's texts: never printed
            unreadable = True

    lines: list[str] = []
    missing: list[str] = []
    ways: list[str] = []
    lines.append(f"Número conectado: {'sí' if facts.connected else 'no (no puede enviar)'}")
    if not facts.connected:
        missing.append("volver a conectar el número")
    if facts.menu_name is None:
        lines.append("Menú publicado: no")
        missing.append("publicar un menú")
    else:
        paused = " (en pausa)" if facts.paused else ""
        lines.append(f"Menú publicado: «{facts.menu_name}», versión {facts.version}{paused}")
        if facts.paused:
            missing.append("quitar la pausa del menú")
    if unreadable:
        lines.append("No se pudo leer esta versión del menú (es antigua o está dañada).")
        missing.append("revisar el menú publicado")

    empty_form = facts.form == "en vivo" and not facts.form_has_products
    usable_form = facts.form is not None and not empty_form
    state = f"sí, {facts.form}" if facts.form else "no"
    if empty_form:
        state += ", pero no se puede usar: no hay productos disponibles"
        missing.append("poner productos a la venta")
    lines.append(f"Formulario de pedido publicado: {state}")
    if facts.form is None:
        missing.append("publicar el formulario de pedido")

    if menu is not None:
        reachable = reachable_nodes(menu)
        kinds = {type(menu.nodes[i]) for i in reachable}
        # The menu takes an order only with a products list and its summary.
        by_menu = {ProductsNode, OrderSummaryNode} <= kinds
        by_form = FlowNode in kinds
        ways = [
            way
            for way, works in (
                (BY_MENU, by_menu and facts.products_on_sale),
                (BY_FORM, by_form and usable_form),
            )
            if works
        ]
        notes = []
        if by_menu and not facts.products_on_sale:
            notes.append("no hay productos a la venta")
            if "poner productos a la venta" not in missing:
                missing.append("poner productos a la venta")
        if by_form and not usable_form:
            notes.append(f"{BY_FORM} (no disponible)")
        how = " y ".join(ways) or "no puede pedir"
        if notes:
            how += ("; " if ways else ": ") + "; ".join(notes)
        ends = [
            menu.nodes[i].title or i
            for i in reachable
            if isinstance(menu.nodes[i], TextNode)
            and menu.nodes[i].next is None
            # Its methods are there to pick (m-25389784): the conversation goes on.
            and not (i == PAYMENT_ANSWER_NODE_ID and facts.methods and gives_payment_data(menu))
        ]
        # A typed request for a person reaches the `persona` handoff (engine `_person_handoff`).
        lost = [
            node.title or i
            for i, node in menu.nodes.items()
            if i not in reachable and not (i == "persona" and isinstance(node, HandoffNode))
        ]
        lines.append(f"Cómo pide un cliente: {how}")
        lines.append(f"Respuestas que terminan la conversación: {', '.join(ends) or 'ninguna'}")
        lines.append(f"Pasos a los que nadie llega: {', '.join(lost) or 'ninguno'}")
        if not by_menu and not by_form:
            missing.append("agregar en el menú una forma de pedir")
        elif not by_form:
            missing.append("poner el formulario de pedido en el menú")

    active = len(facts.methods)
    with_qr = sum(has_qr for has_qr, _ in facts.methods)
    # Paid on delivery needs no QR to send.
    qr_due = sum(not has_qr and not on_delivery for has_qr, on_delivery in facts.methods)
    cash = active - with_qr - qr_due
    note = f"; al recibir y sin QR a propósito: {cash}" if cash else ""
    if not facts.has_business:
        lines.append("Formas de pago activas: ninguna (el número no tiene un negocio asignado)")
        missing.append("asignar un negocio al número")
    else:
        lines.append(
            f"Formas de pago activas: {active} "
            f"(con QR: {with_qr}, sin QR: {active - with_qr}{note})"
        )
        if not active:
            missing.append("agregar una forma de pago")
        elif qr_due:
            forms = "forma" if qr_due == 1 else "formas"
            missing.append(f"subir el QR de {qr_due} {forms} de pago")

    if not unreadable:
        # The menu's payment step and the form's question (m-25389303); a paused menu
        # cannot open the form.
        runs = facts.connected and bool(active) and bool(ways) and not facts.paused
        lines.append(f"Paso de pago después del pedido: {'sí' if runs else 'no'}")
    if menu is not None:
        if lost:
            missing.append("conectar o quitar los pasos a los que nadie llega")
    lines.append(f"Falta {_join(missing)}." if missing else "No falta nada.")
    return NumberReport(tuple(lines), unreadable)


def read_tenant(tenant_id: UUID) -> tuple[str, list[tuple[str, UUID, object, NumberFacts]]]:
    """The business name and `(number name, row id, definition, facts)` per number, in one
    read-only transaction under the tenant's RLS."""
    with tenant_session(tenant_id) as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        business = session.scalar(select(Tenant.name).where(Tenant.id == tenant_id)) or "?"
        phones = session.execute(
            select(
                WhatsAppPhoneNumber.id,
                WhatsAppPhoneNumber.brand_id,
                WhatsAppPhoneNumber.verified_name,
                SocialConnection.status,
            )
            .join(SocialConnection, SocialConnection.id == WhatsAppPhoneNumber.connection_id)
            .order_by(WhatsAppPhoneNumber.created_at, WhatsAppPhoneNumber.id)
        ).all()
        numbers = []
        for phone in phones:
            menu = session.execute(
                select(
                    WhatsAppMenu.name,
                    WhatsAppMenu.is_paused,
                    WhatsAppMenuVersion.version,
                    WhatsAppMenuVersion.definition,
                )
                .join(
                    WhatsAppMenuVersion,
                    WhatsAppMenuVersion.id == WhatsAppMenu.published_version_id,
                )
                .where(WhatsAppMenu.phone_number_row_id == phone.id)
            ).first()
            form = find_order_flow(session, phone_number_row_id=phone.id)
            methods = (
                session.execute(
                    select(
                        BrandPaymentMethod.qr_media_key.is_not(None),
                        BrandPaymentMethod.pay_on_delivery,
                    ).where(
                        BrandPaymentMethod.brand_id == phone.brand_id,
                        BrandPaymentMethod.active.is_(True),
                    )
                ).all()
                if phone.brand_id
                else []
            )
            products = (
                session.execute(
                    select(
                        BrandProduct.id,
                        BrandProduct.name,
                        BrandProduct.price_amount,
                        BrandProduct.price_currency,
                        BrandProduct.category,
                        BrandProduct.is_active,
                        BrandProduct.position,
                    ).where(BrandProduct.brand_id == phone.brand_id)
                ).all()
                if phone.brand_id
                else []
            )
            facts = NumberFacts(
                menu_name=menu.name if menu else None,
                version=menu.version if menu else 0,
                paused=bool(menu and menu.is_paused),
                form=None if form is None else ("en vivo" if form.live else "fijo"),
                has_business=phone.brand_id is not None,
                connected=phone.status == ConnectionStatus.ACTIVE,
                products_on_sale=bool(to_catalog_items(products)),
                form_has_products=bool(products_on_sale(session, phone.brand_id)),
                methods=tuple((bool(qr), bool(cash)) for qr, cash in methods),
            )
            definition = menu.definition if menu else None
            numbers.append((phone.verified_name or "(sin nombre)", phone.id, definition, facts))
    return business, numbers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qualify_api.whatsapp.menus.report", description=__doc__)
    parser.add_argument(
        "--tenant", action="append", type=UUID, help="tenant id (repeatable); default: all"
    )
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # names carry emoji; cp1252 consoles choke
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    tenants = list(dict.fromkeys(args.tenant or []))
    if not tenants:
        tenants = DiscoveredTenants().tenants(now=datetime.now(UTC))
        if not tenants:
            print("ningún negocio tiene número de WhatsApp", file=sys.stderr)
            return EXIT_USAGE

    failed = without_number = False
    for tenant_id in tenants:
        try:
            business, numbers = read_tenant(tenant_id)
            if not numbers:
                print(f"negocio {tenant_id}: no tiene número de WhatsApp", file=sys.stderr)
                without_number = True
            for name, row_id, definition, facts in numbers:
                report = build_report(definition, facts)
                failed |= report.unreadable
                print(f"Negocio: {business} | {tenant_id}")
                print(f"Número: {name} | {row_id}")
                for line in report.lines:
                    print(f"  {line}")
                print()
        except Exception as exc:  # noqa: BLE001 - one business never stops the rest
            # The type only: a database error's message can carry row data.
            print(f"negocio {tenant_id}: no se pudo leer ({type(exc).__name__})", file=sys.stderr)
            failed = True
    if failed:
        return EXIT_UNREADABLE
    return EXIT_USAGE if without_number else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
