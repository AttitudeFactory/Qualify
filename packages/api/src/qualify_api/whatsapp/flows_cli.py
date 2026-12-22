"""`just wa-flow-create`: publish a business's order form as a WhatsApp Flow (m-25379645).

    python -m qualify_api.whatsapp.flows_cli --tenant <uuid> [--phone <row id>]
        [--live] [--publish | --deprecate-replaced] [--dry-run]

`--live` (m-25379653) makes the LIVE form instead (products, prices and stock from our
endpoint) with the questions of the number's published fixed form, which stays as the
fallback. With `--publish` customers start getting it: NOT for a client before the security
review (E-7, m-25379656), and refused while the number has no brand or nothing on sale.
Nothing else turns it on. Run it again after the owner publishes other questions: until then
customers get the fixed form (publishing the same questions again resumes it by itself). The
endpoint's address is `QUALIFY_PUBLIC_URL`, https.

Calls Meta for real; a published Flow can be neither edited nor deleted, and a deprecated one
cannot come back. `--deprecate-replaced` (m-25379647) deprecates the forms replaced 7 or more
days ago that no live template or open campaign uses and nobody received in 7 days.
Exit 0 done, 1 Meta or the Flow refused, 4 usage / no WhatsApp number.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from qualify_api.auth.invites import signup_base_url
from qualify_api.tenancy.models import Tenant
from qualify_api.whatsapp.campaigns import PostgresCampaignRepository
from qualify_api.whatsapp.client import WhatsAppApiError, WhatsAppClient
from qualify_api.whatsapp.flow_builder import FlowSpecError, load_default_spec, parse_spec
from qualify_api.whatsapp.flow_endpoint import sells_anything
from qualify_api.whatsapp.flow_errors import from_spec_error
from qualify_api.whatsapp.flow_keys import FlowKeyBusy, production_flow_key_service
from qualify_api.whatsapp.flows import (
    SENDABLE_FLOW_STATUSES,
    CampaignListing,
    Deprecation,
    FlowBusy,
    FlowService,
    LiveEndpoint,
    OrderFlowResult,
    PostgresFlowRepository,
    TemplateListing,
    TemplatesNotSynced,
    TemplateSync,
    list_order_flows,
)
from qualify_api.whatsapp.models import WhatsAppPhoneNumber
from qualify_api.whatsapp.templates import PostgresTemplateRepository, TemplateService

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


async def _clients(*, tenant_id: UUID, connection_id: UUID) -> WhatsAppClient:
    from qualify_api.config import MetaOAuthSettings  # noqa: PLC0415
    from qualify_api.connections.crypto import DevEncryptor  # noqa: PLC0415
    from qualify_api.whatsapp.outbox import ResolverClientFactory  # noqa: PLC0415

    # Settings are read on the first Meta call, so a dry run needs none.
    factory = ResolverClientFactory(MetaOAuthSettings.from_env(), DevEncryptor())
    return await factory(tenant_id=tenant_id, connection_id=connection_id)


def production_service() -> FlowService:
    # `chats` is only for `send`, which this command never does.
    return FlowService(
        PostgresFlowRepository(),
        _clients,
        PostgresTemplateRepository().waba_for_connection,
        chats=None,  # type: ignore[arg-type]
    )


async def _ensure_key(**ids: UUID) -> object:
    # Settings are read here, so a dry run needs none.
    return await production_flow_key_service().ensure_key(**ids)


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


_OUTCOMES = {
    "deprecated": "deprecated",
    "already_deprecated": "was already deprecated at Meta; row updated",
    "would_deprecate": "would deprecate",
    "too_recent": "kept: replaced less than 7 days ago",
    "replacement_unusable": "kept: its replacement cannot be sent",
    "not_published": "kept: only a PUBLISHED Flow can be deprecated, this one is",
    "template_in_use": "kept: used by template(s)",
    "campaign_in_use": "kept: used by scheduled or running campaign(s)",
    "recent_send": "kept: sent to someone in the last 7 days",
    "failed": "failed",
}


def _report_deprecations(results: list[Deprecation], *, dry_run: bool) -> int:
    if dry_run:
        print("dry run: nothing sent to Meta, nothing written")
        print("warning: not checked at Meta; the real run syncs templates and reads statuses")
    if not results:
        print("no replaced forms to deprecate")
    for r in results:
        detail = f": {', '.join(r.detail)}" if r.detail else ""
        print(f"meta_flow_id={r.flow.meta_flow_id} {_OUTCOMES[r.outcome]}{detail}")
    return EXIT_REFUSED if any(r.outcome == "failed" for r in results) else EXIT_OK


def main(
    argv: list[str] | None = None,
    *,
    service: FlowService | None = None,
    templates: TemplateListing | None = None,
    template_sync: TemplateSync | None = None,
    campaigns: CampaignListing | None = None,
    now: datetime | None = None,
    ensure_key: Callable[..., Awaitable[object]] = _ensure_key,
) -> int:
    parser = argparse.ArgumentParser(prog="qualify_api.whatsapp.flows_cli", description=__doc__)
    parser.add_argument("--tenant", required=True, type=UUID, help="tenant id")
    parser.add_argument("--phone", type=UUID, help="whatsapp_phone_numbers row id")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--publish", action="store_true", help="publish (cannot be undone)")
    action.add_argument(
        "--deprecate-replaced", action="store_true", help="retire old forms (cannot be undone)"
    )
    parser.add_argument(
        "--live", action="store_true", help="the live form; not for a client before E-7"
    )
    parser.add_argument("--dry-run", action="store_true", help="no Meta calls, no writes")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if args.live and args.deprecate_replaced:
        parser.error("--deprecate-replaced already covers live forms: drop --live")

    numbers = numbers_of(args.tenant)
    chosen = [n for n in numbers if args.phone is None or n[0] == args.phone]
    if len(chosen) != 1:
        if not numbers:
            print("this business has no WhatsApp number; nothing done", file=sys.stderr)
        else:
            why = "several numbers: pass --phone" if args.phone is None else "no such --phone"
            print(f"{why}; nothing done", file=sys.stderr)
            for row_id, _, name in numbers:
                print(f"  {row_id}  {name}", file=sys.stderr)
        return EXIT_USAGE

    # A published Flow cannot be undone: say whose it is before anything else.
    print(
        f"business: {business_name(args.tenant)} | number: {chosen[0][2]} {chosen[0][0]}",
        flush=True,
    )
    spec, live = load_default_spec(), None
    if args.live:
        fixed = next(iter(list_order_flows(args.tenant, chosen[0][0])), None)
        if fixed is None or fixed.spec is None or fixed.status not in SENDABLE_FLOW_STATUSES:
            print("a live form needs the published fixed form as fallback", file=sys.stderr)
            return EXIT_USAGE
        live = LiveEndpoint(signup_base_url(), ensure_key)
        if not live.base_url.startswith("https://"):
            print("set QUALIFY_PUBLIC_URL to the public https address", file=sys.stderr)
            return EXIT_USAGE
        if args.publish and not sells_anything(args.tenant, chosen[0][0]):
            print(
                "this number has no brand, or its brand has no product on sale (active and with "
                "stock): customers would open an empty form; nothing done",
                file=sys.stderr,
            )
            return EXIT_USAGE
        spec = parse_spec(fixed.spec, limits=False)
    try:
        if args.deprecate_replaced:
            results = asyncio.run(
                (service or production_service()).deprecate_replaced(
                    tenant_id=args.tenant,
                    connection_id=chosen[0][1],
                    templates=templates or PostgresTemplateRepository(),
                    template_sync=template_sync
                    or TemplateService(PostgresTemplateRepository(), _clients),
                    campaigns=campaigns or PostgresCampaignRepository(),
                    now=now or datetime.now(UTC),
                    dry_run=args.dry_run,
                )
            )
            return _report_deprecations(results, dry_run=args.dry_run)
        result = asyncio.run(
            (service or production_service()).ensure_order_flow(
                tenant_id=args.tenant,
                connection_id=chosen[0][1],
                spec=spec,
                templates=templates or PostgresTemplateRepository(),
                publish=args.publish,
                dry_run=args.dry_run,
                live=live,
            )
        )
    except FlowSpecError as exc:
        print(f"{exc.code}: {from_spec_error(exc).message}; nothing done", file=sys.stderr)
        return EXIT_REFUSED
    except WhatsAppApiError as exc:
        print(f"Meta refused: {exc}", file=sys.stderr)
        for line in (exc.meta_text, exc.error_data_details):
            if line:
                print(f"  {line}", file=sys.stderr)
        return EXIT_REFUSED
    except TemplatesNotSynced as exc:
        print(f"templates not synced from Meta: {exc}; nothing deprecated", file=sys.stderr)
        return EXIT_REFUSED
    except (FlowBusy, FlowKeyBusy):
        print("another run is working on this number's form; try again", file=sys.stderr)
        return EXIT_REFUSED
    return _report(result, publish=args.publish, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
