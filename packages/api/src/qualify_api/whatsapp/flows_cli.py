"""`just wa-flow-create`: publish a business's order form as a WhatsApp Flow (m-25379645).

    python -m qualify_api.whatsapp.flows_cli --tenant <uuid> [--phone <row id>]
        [--publish] [--dry-run]

Calls Meta for real; a published Flow can be neither edited nor deleted. Exit 0 done,
1 Meta or the Flow refused (nothing published), 4 usage / no WhatsApp number.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from qualify_api.tenancy.models import Tenant
from qualify_api.whatsapp.client import WhatsAppApiError, WhatsAppClient
from qualify_api.whatsapp.flow_builder import load_default_spec
from qualify_api.whatsapp.flows import (
    SENDABLE_FLOW_STATUSES,
    FlowBusy,
    FlowService,
    OrderFlowResult,
    PostgresFlowRepository,
    TemplateListing,
)
from qualify_api.whatsapp.models import WhatsAppPhoneNumber
from qualify_api.whatsapp.templates import PostgresTemplateRepository

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_USAGE = 4


def numbers_of(tenant_id: UUID) -> list[tuple[UUID, UUID, str]]:
    """`(row id, connection id, WhatsApp name)` of the tenant's numbers. Never the phone number:
    it is printed."""
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            select(
                WhatsAppPhoneNumber.id,
                WhatsAppPhoneNumber.connection_id,
                WhatsAppPhoneNumber.verified_name,
            ).order_by(WhatsAppPhoneNumber.created_at, WhatsAppPhoneNumber.id)
        ).all()
    return [(row.id, row.connection_id, row.verified_name or "(no name)") for row in rows]


def business_name(tenant_id: UUID) -> str:
    with tenant_session(tenant_id) as session:
        return session.scalar(select(Tenant.name).where(Tenant.id == tenant_id)) or "?"


def production_service() -> FlowService:
    from qualify_api.config import MetaOAuthSettings  # noqa: PLC0415
    from qualify_api.connections.crypto import DevEncryptor  # noqa: PLC0415
    from qualify_api.whatsapp.outbox import ResolverClientFactory  # noqa: PLC0415

    async def clients(*, tenant_id: UUID, connection_id: UUID) -> WhatsAppClient:
        # Settings are read on the first Meta call, so a dry run needs none.
        factory = ResolverClientFactory(MetaOAuthSettings.from_env(), DevEncryptor())
        return await factory(tenant_id=tenant_id, connection_id=connection_id)

    # `chats` is only for `send`, which this command never does.
    return FlowService(
        PostgresFlowRepository(),
        clients,
        PostgresTemplateRepository().waba_for_connection,
        chats=None,  # type: ignore[arg-type]
    )


def _report(result: OrderFlowResult, *, publish: bool, dry_run: bool) -> int:
    flow = result.flow
    if dry_run:
        print("dry run: nothing sent to Meta, nothing written")
    if flow is None:
        print(f"would create a Flow{' and publish it' if publish else ' (DRAFT)'}")
    else:
        print(
            f"{result.action} flow {flow.id} meta_flow_id={flow.meta_flow_id} "
            f"status={flow.status} name={flow.name!r}"
        )
    for old in result.replaced:
        print(f"replaced, not deprecated: meta_flow_id={old.meta_flow_id} status={old.status}")
    if result.templates:
        print(
            "templates whose button still opens a replaced Flow (create a new template and get "
            "it approved before deprecating):"
        )
        for t in result.templates:
            print(f"  {t.name} ({t.language}) status={t.status}")
    if flow is None or dry_run:
        return EXIT_OK
    if flow.validation_errors:
        print("Meta found errors in the form; not published:", file=sys.stderr)
        for error in flow.validation_errors:
            print(f"  {json.dumps(error, ensure_ascii=False)}", file=sys.stderr)
        return EXIT_REFUSED
    usable = SENDABLE_FLOW_STATUSES if publish else ("DRAFT", *SENDABLE_FLOW_STATUSES)
    if flow.status not in usable:
        print(f"the Flow is {flow.status} at Meta and cannot be used", file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_OK


def main(
    argv: list[str] | None = None,
    *,
    service: FlowService | None = None,
    templates: TemplateListing | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="qualify_api.whatsapp.flows_cli", description=__doc__)
    parser.add_argument("--tenant", required=True, type=UUID, help="tenant id")
    parser.add_argument("--phone", type=UUID, help="whatsapp_phone_numbers row id")
    parser.add_argument("--publish", action="store_true", help="publish (cannot be undone)")
    parser.add_argument("--dry-run", action="store_true", help="no Meta calls, no writes")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    numbers = numbers_of(args.tenant)
    chosen = [n for n in numbers if args.phone is None or n[0] == args.phone]
    if len(chosen) != 1:
        if not numbers:
            print("this business has no WhatsApp number; nothing created", file=sys.stderr)
        else:
            why = "several numbers: pass --phone" if args.phone is None else "no such --phone"
            print(f"{why}; nothing created", file=sys.stderr)
            for row_id, _, name in numbers:
                print(f"  {row_id}  {name}", file=sys.stderr)
        return EXIT_USAGE

    # A published Flow cannot be undone: say whose it is before anything else.
    print(
        f"business: {business_name(args.tenant)} | number: {chosen[0][2]} {chosen[0][0]}",
        flush=True,
    )
    try:
        result = asyncio.run(
            (service or production_service()).ensure_order_flow(
                tenant_id=args.tenant,
                connection_id=chosen[0][1],
                spec=load_default_spec(),
                templates=templates or PostgresTemplateRepository(),
                publish=args.publish,
                dry_run=args.dry_run,
            )
        )
    except WhatsAppApiError as exc:
        print(f"Meta refused: {exc}", file=sys.stderr)
        for line in (exc.meta_text, exc.error_data_details):
            if line:
                print(f"  {line}", file=sys.stderr)
        return EXIT_REFUSED
    except FlowBusy:
        print("another run is publishing this number's form; try again", file=sys.stderr)
        return EXIT_REFUSED
    return _report(result, publish=args.publish, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
