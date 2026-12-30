"""The owner's order-form editor (m-25379649, WA-22b F-6): draft, check, try, publish.

`OrderFormService` is everything the screen calls. Every method is synchronous and blocks
(database, and Meta in `start_test` / `resend_test` / `publish`), so the UI calls it as
`with acting_login(uid): await asyncio.to_thread(service.publish, …)`. Who may edit: whoever
may edit the number's menu, i.e. a current member of the business (`require_acting_member`,
checked fresh on every write), under the RLS of `tenant_session`.

- **Draft** (`whatsapp_flow_drafts`): `load` gives the stored one, else the form customers see
  now, else the standard one. `save` stores what the owner typed as is, even incomplete; it
  names the revision it started from and `DraftConflict` carries the newer one. Nothing here
  reaches Meta.
- **Try it** (`whatsapp_flow_tests`): `start_test` uploads the draft to Meta as a DRAFT Flow
  (`FlowService.ensure_order_flow` without `publish`: an unchanged form reuses its Flow) and
  returns a `wa.me` link with a single-use code. The owner sends that message from their own
  phone and the WEBHOOK answers that chat (`handler._flow_test`), so it works with the page in
  the background and no typed number can send a draft to a customer. With `live` the DRAFT is
  the live form (our endpoint: today's products, prices and stock); it never takes over, and
  `publish` never publishes a live form.
- **Publish**: only `publish`, only the revision the owner was looking at.

shortcut: each distinct form tried and never published stays at Meta (and in
`whatsapp_flows`) as a DRAFT Flow. No customer can receive it and trying that same form again
reuses it; delete them with `DELETE /{FLOW_ID}` if a WABA ever fills up.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal
from urllib.parse import quote
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import and_, case, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError

from qualify_api.auth.invites import signup_base_url
from qualify_api.connections.credential_reader import CredentialNotFound
from qualify_api.inbox.models import Thread
from qualify_api.tenancy.acting import require_acting_member
from qualify_api.whatsapp import flow_builder
from qualify_api.whatsapp.catalog_sync.mapping import default_link
from qualify_api.whatsapp.client import WhatsAppApiError, WhatsAppClient
from qualify_api.whatsapp.flow_builder import (
    FlowSpecError,
    FormSpec,
    build_spec,
    draft_from_spec,
    load_default_spec,
    spec_hash,
)
from qualify_api.whatsapp.flow_endpoint import sells_anything
from qualify_api.whatsapp.flow_errors import (
    DISCONNECTED_MESSAGE,
    NOTHING_ON_SALE_MESSAGE,
    UNKNOWN_MESSAGE,
    FlowProblem,
    from_meta_errors,
    from_spec_error,
)
from qualify_api.whatsapp.flow_keys import (
    FlowKeyBusy,
    FlowKeyNotFound,
    production_flow_key_service,
)
from qualify_api.whatsapp.flow_token import FlowTokenUnavailable
from qualify_api.whatsapp.flow_trial import (
    ATTACHMENT_KIND_FLOW_TEST,
    FlowTestRef,
    build_test_message,
    new_code,
    request_text,
)
from qualify_api.whatsapp.flows import (
    SENDABLE_FLOW_STATUSES,
    FlowError,
    FlowRecord,
    FlowService,
    LiveEndpoint,
    PostgresFlowRepository,
    list_order_flows,
)
from qualify_api.whatsapp.menus.order_form_upgrade import find_doors
from qualify_api.whatsapp.menus.repository import PostgresMenuRepository
from qualify_api.whatsapp.models import (
    WhatsAppFlow,
    WhatsAppFlowDraft,
    WhatsAppFlowTest,
    WhatsAppOutboxItem,
    WhatsAppPhoneNumber,
)
from qualify_api.whatsapp.outbox import PostgresOutboxRepository
from qualify_api.whatsapp.repository import OUTBOX_KIND_AUTOMATION
from qualify_api.whatsapp.templates import NoWhatsAppNumber, PostgresTemplateRepository, WabaRef
from qualify_api.whatsapp.window import WINDOW

logger = logging.getLogger(__name__)

#: How long the code of a test link works.
TEST_CODE_TTL: Final = timedelta(minutes=15)
#: Far above any form that compiles; only stops a runaway write.
MAX_DRAFT_BYTES: Final = 200_000
MAX_DRAFT_DEPTH: Final = 20
#: Longest name the owner may give a field, by `kind` (the other limits are the `MAX_*` of
#: `flow_builder`).
LABEL_LIMITS: Final = {kind: limit for kind, (_, limit) in flow_builder._KINDS.items()}

#: One of each per form; the other kinds repeat.
SINGLE_KINDS: Final = frozenset(flow_builder._FIXED_KEYS)
#: «Obligatorio» cannot be turned off.
ALWAYS_REQUIRED_KINDS: Final = frozenset(flow_builder._REQUIRED_KINDS)

_NEEDS_HELP: Final = FlowProblem(UNKNOWN_MESSAGE, needs_help=True)
_DISCONNECTED: Final = FlowProblem(DISCONNECTED_MESSAGE, needs_help=True)

ClientOpener = Callable[[UUID, UUID], AbstractAsyncContextManager[WhatsAppClient]]


@dataclass(frozen=True)
class OrderForm:
    """What the editor shows. `draft` is `{"screens": [{"title", "fields": [{"kind", "label",
    "required", "options"?}]}]}` (`build_spec`'s input), possibly incomplete."""

    draft: dict[str, Any]
    #: 0: nothing saved yet, `draft` is only the starting point. Pass it back to `save`,
    #: `start_test`, `resend_test` and `publish`.
    revision: int
    #: The status of the form customers have now (`PUBLISHED`, `THROTTLED`, or `BLOCKED` when
    #: no other works); `None` when there is none.
    published_status: str | None
    #: The draft is exactly the form customers receive now and no other one competes with
    #: it: nothing to publish.
    same_as_published: bool
    updated_by_user_id: UUID | None = None
    updated_at: datetime | None = None


class DraftConflict(Exception):
    """Someone (another tab, another person) saved after the revision given. `current` is
    what is stored now; nothing was written, tried or published."""

    def __init__(self, current: OrderForm) -> None:
        super().__init__(f"the stored draft is at revision {current.revision}")
        self.current = current


@dataclass(frozen=True)
class FormTestResult:
    """`ready`: show `link`, valid until `expires_at`. `sending`: `resend_test` queued the
    form in the chat that already tried it. `problems`: see them. `pending`: Meta did not
    answer (or another run holds the form); retrying is safe and creates nothing twice."""

    status: Literal["ready", "sending", "problems", "pending"]
    link: str | None = None
    expires_at: datetime | None = None
    problems: tuple[FlowProblem, ...] = ()


@dataclass(frozen=True)
class FormTestStatus:
    """`none`: never tried. `waiting`: the owner's message has not arrived. `expired`: it did
    not arrive in time. Then the send: `sending`, `sent` or `failed`. `outdated`: the draft
    changed since the form that was tried. `live`: the form tried was the live one."""

    state: Literal["none", "waiting", "expired", "sending", "sent", "failed"]
    outdated: bool = False
    live: bool = False


@dataclass(frozen=True)
class PublishResult:
    """`published`: customers get it from now on. `problems`: nothing changed. `pending`: not
    confirmed (Meta did not answer, or another click is publishing); retrying is safe."""

    status: Literal["published", "problems", "pending"]
    problems: tuple[FlowProblem, ...] = ()


class _Halt(Exception):
    """No Flow to go on with: `problems`, or none for `pending`."""

    def __init__(self, *problems: FlowProblem) -> None:
        super().__init__()
        self.problems = problems

    @property
    def status(self) -> Literal["problems", "pending"]:
        return "problems" if self.problems else "pending"


@dataclass(frozen=True)
class _Number:
    id: UUID
    connection_id: UUID
    waba_id: str
    display: str


def validate_draft(draft: Any) -> list[FlowProblem]:
    """Every problem of the draft the owner must fix, in form order; `[]` compiles."""

    def error(candidate: Any) -> FlowSpecError | None:
        try:
            build_spec(candidate)
        except FlowSpecError as exc:
            return exc
        return None

    # `build_spec` stops at the first error, so each title and field is tried on its own
    # inside a form that is otherwise valid; then the whole, for the rules between them.
    base = [{"kind": k, "label": "x", "required": True} for k in ("product", "quantity")]
    problems: list[FlowProblem] = []
    screens = draft.get("screens") if isinstance(draft, dict) else None
    for s, screen in enumerate(screens if isinstance(screens, list) else []):
        if not isinstance(screen, dict):
            continue
        found = error({"screens": [{"title": screen.get("title"), "fields": base}]})
        if found is not None:
            problems.append(from_spec_error(FlowSpecError(found.code, s)))
        fields = screen.get("fields")
        if fields == []:
            problems.append(from_spec_error(FlowSpecError("no_fields", s)))
        for f, item in enumerate(fields if isinstance(fields, list) else []):
            kind = item.get("kind") if isinstance(item, dict) else None
            rest = [b for b in base if b["kind"] != kind]
            found = error({"screens": [{"title": "x", "fields": [*rest, item]}]})
            if found is not None:
                problems.append(from_spec_error(FlowSpecError(found.code, s, f)))
    if not problems and (found := error(draft)) is not None:
        problems.append(from_spec_error(found))
    return list(dict.fromkeys(problems))


def _compiled(draft: Any) -> FormSpec | None:
    try:
        return build_spec(draft)
    except FlowSpecError:
        return None


def _hash(draft: Any) -> str | None:
    spec = _compiled(draft)
    return None if spec is None else spec_hash(spec)


async def _ensure_key(**ids: UUID) -> object:
    # Settings are read here, so only a live test needs them.
    return await production_flow_key_service().ensure_key(**ids)


def _deeper_than(value: Any, levels: int) -> bool:
    if not isinstance(value, (dict, list, tuple)):
        return False
    children = value.values() if isinstance(value, dict) else value
    return levels == 0 or any(_deeper_than(child, levels - 1) for child in children)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _is_transient(exc: WhatsAppApiError) -> bool:
    """Meta may have done it, or will on a retry; anything else is a refusal."""
    return exc.status is None or exc.status == 429 or exc.status >= 500


class OrderFormService:
    """`phone_row_id` is `whatsapp_phone_numbers.id`; one the tenant does not own raises
    `NoWhatsAppNumber`. `user_id` is the tenant's `users.id` (provenance)."""

    def __init__(
        self,
        open_client: ClientOpener,
        *,
        clock: Callable[[], datetime] = _utcnow,
        ensure_key: Callable[..., Awaitable[object]] = _ensure_key,
    ):
        self._open = open_client
        self._clock = clock
        self._ensure_key = ensure_key

    # --- draft ------------------------------------------------------------------------

    def load(self, tenant_id: UUID, phone_row_id: UUID) -> OrderForm:
        self._number(tenant_id, phone_row_id)
        with tenant_session(tenant_id) as session:
            row = session.get(WhatsAppFlowDraft, phone_row_id)
        flows = list_order_flows(tenant_id, phone_row_id)
        live = next((f for f in flows if f.status in SENDABLE_FLOW_STATUSES), None)
        shown = live or (flows[0] if flows else None)
        # A publish whose answer was lost leaves the previous form unreplaced, and customers
        # could get it again: publishing once more finishes the job.
        rival = any(
            f is not live
            and f.status in SENDABLE_FLOW_STATUSES
            and f.phone_number_row_id == phone_row_id
            and f.replaced_at is None
            for f in flows
        )
        if row is not None:
            draft = row.draft
        elif shown is not None and shown.spec is not None:
            draft = draft_from_spec(shown.spec)
        else:
            draft = draft_from_spec(load_default_spec().to_dict())
        return OrderForm(
            draft=draft,
            revision=row.revision if row else 0,
            published_status=shown.status if shown else None,
            same_as_published=(
                live is not None
                and not rival
                and live.spec_hash is not None
                and live.spec_hash == _hash(draft)
            ),
            updated_by_user_id=row.updated_by_user_id if row else None,
            updated_at=row.updated_at if row else None,
        )

    def save(
        self,
        tenant_id: UUID,
        phone_row_id: UUID,
        draft: dict[str, Any],
        *,
        revision: int,
        user_id: UUID | None,
    ) -> OrderForm:
        """Store the draft over `revision`. `DraftConflict` when a newer one is stored
        (saving again what is already stored is not a conflict: a lost answer, retried).
        `ValueError` for something that is not a storable JSON object."""
        require_acting_member(tenant_id)
        self._number(tenant_id, phone_row_id)
        # Encoding refuses lone surrogates; Postgres refuses NUL inside jsonb.
        try:
            encoded = json.dumps(draft, ensure_ascii=False, allow_nan=False).encode()
        except (TypeError, RecursionError) as exc:
            raise ValueError("the draft is not storable JSON") from exc
        if (
            not isinstance(draft, dict)
            or len(encoded) > MAX_DRAFT_BYTES
            or b"\\u0000" in encoded
            or _deeper_than(draft, MAX_DRAFT_DEPTH)
        ):
            raise ValueError("the draft must be a JSON object of a reasonable size")
        table = WhatsAppFlowDraft
        if revision == 0:
            statement = (
                pg_insert(table)
                .values(
                    phone_number_row_id=phone_row_id,
                    tenant_id=tenant_id,
                    draft=draft,
                    updated_by_user_id=user_id,
                )
                .on_conflict_do_nothing(index_elements=[table.phone_number_row_id])
                .returning(table.revision)
            )
        else:
            statement = (
                update(table)
                .where(table.phone_number_row_id == phone_row_id, table.revision == revision)
                .values(
                    draft=draft,
                    revision=revision + 1,
                    updated_by_user_id=user_id,
                    updated_at=func.now(),
                )
                .returning(table.revision)
            )
        with tenant_session(tenant_id) as session:
            saved = session.scalar(statement)
        form = self.load(tenant_id, phone_row_id)
        if saved is None and form.draft != draft:
            raise DraftConflict(form)
        return form

    # --- try it -----------------------------------------------------------------------

    def start_test(
        self,
        tenant_id: UUID,
        phone_row_id: UUID,
        *,
        revision: int,
        user_id: UUID | None,
        live: bool = False,
    ) -> FormTestResult:
        """Prepare the draft at Meta and give the link the owner opens on their phone. While
        the form is the same, a code still unused is given again (a second click or tab), so
        the link already on screen keeps working."""
        try:
            number, _, flow = self._tried(tenant_id, phone_row_id, revision, live=live)
        except _Halt as halt:
            return FormTestResult(halt.status, problems=halt.problems)
        now = self._clock()
        table = WhatsAppFlowTest
        new = pg_insert(table).values(
            phone_number_row_id=phone_row_id,
            tenant_id=tenant_id,
            flow_id=flow.id,
            code=new_code(),
            expires_at=now + TEST_CODE_TTL,
            created_by_user_id=user_id,
        )
        still_open = and_(
            table.used_at.is_(None),
            table.expires_at > now,
            table.flow_id == new.excluded.flow_id,
        )
        statement = new.on_conflict_do_update(
            index_elements=[table.phone_number_row_id],
            set_={
                "code": case((still_open, table.code), else_=new.excluded.code),
                "flow_id": new.excluded.flow_id,
                "expires_at": new.excluded.expires_at,
                "used_at": None,
                "thread_id": None,
                "created_by_user_id": new.excluded.created_by_user_id,
                "created_at": func.now(),
            },
        ).returning(table.code, table.expires_at)
        with tenant_session(tenant_id) as session:
            code, expires_at = session.execute(statement).one()
        link = f"{default_link(number.display)}?text={quote(request_text(code))}"
        return FormTestResult("ready", link=link, expires_at=expires_at)

    def resend_test(
        self,
        tenant_id: UUID,
        phone_row_id: UUID,
        *,
        revision: int,
        user_id: UUID | None,
        live: bool = False,
    ) -> FormTestResult:
        """«Mandarlo otra vez»: the current draft to the chat that proved the last code.
        Without such a chat, past WhatsApp's 24 h, or asking for the other kind (`live`) than
        the last one tried, this is `start_test` (`ready`)."""
        test, last_send, _ = self._last_test(tenant_id, phone_row_id)
        if (
            test is None
            or test.used_at is None
            or self._clock() >= test.used_at + WINDOW
            or (self._tested_flow(tenant_id, test.flow_id).endpoint_mode == "live") != live
        ):
            return self.start_test(
                tenant_id, phone_row_id, revision=revision, user_id=user_id, live=live
            )
        try:
            number, _, flow = self._tried(tenant_id, phone_row_id, revision, live=live)
            with tenant_session(tenant_id) as session:
                to = session.scalar(
                    select(Thread.external_thread_id).where(Thread.id == test.thread_id)
                )
            payload, attachment = build_test_message(
                FlowTestRef(flow.id, flow.meta_flow_id, flow.status, live),
                tenant_id=tenant_id,
                thread_id=test.thread_id,
                to=to,
                code=test.code,
            )
        except _Halt as halt:
            return FormTestResult(halt.status, problems=halt.problems)
        except FlowTokenUnavailable:
            logger.error("whatsapp.order_form.token_secret_missing tenant_id=%s", tenant_id)
            return FormTestResult("problems", problems=(_NEEDS_HELP,))
        with tenant_session(tenant_id) as session:
            session.execute(
                update(WhatsAppFlowTest)
                .where(
                    WhatsAppFlowTest.phone_number_row_id == phone_row_id,
                    WhatsAppFlowTest.code == test.code,
                )
                .values(flow_id=flow.id)
            )
        PostgresOutboxRepository().enqueue(
            tenant_id=tenant_id,
            connection_id=number.connection_id,
            thread_id=test.thread_id,
            # Not a `reply`: that would pause the menu in the owner's own chat.
            kind=OUTBOX_KIND_AUTOMATION,
            payload=payload,
            created_by_user_id=user_id,
            # Two clicks read the same previous send, so they queue one message.
            request_key=f"{ATTACHMENT_KIND_FLOW_TEST}:{last_send or test.code}",
            attachment=attachment,
        )
        return FormTestResult("sending")

    def test_status(self, tenant_id: UUID, phone_row_id: UUID) -> FormTestStatus:
        """What the screen polls while it waits. Reads only."""
        test, _, send = self._last_test(tenant_id, phone_row_id)
        if test is None:
            return FormTestStatus("none")
        tried = self._tested_flow(tenant_id, test.flow_id)
        # The spec, not the hash: a live form's hash also carries its endpoint.
        draft = _compiled(self.load(tenant_id, phone_row_id).draft)
        outdated = draft is None or draft.to_dict() != tried.spec
        live = tried.endpoint_mode == "live"
        if test.used_at is None:
            waiting = test.expires_at > self._clock()
            return FormTestStatus("waiting" if waiting else "expired", outdated, live)
        # Spent with no send: the webhook could not sign the form.
        states = {"pending": "sending", "sending": "sending", "sent": "sent"}
        return FormTestStatus(states.get(send or "", "failed"), outdated, live)

    # --- publish ----------------------------------------------------------------------

    def publish(
        self, tenant_id: UUID, phone_row_id: UUID, *, revision: int, user_id: UUID | None
    ) -> PublishResult:
        """«Publicar mi formulario»: the draft of `revision` becomes the form customers get
        and the previous one is marked replaced. Repeating it changes nothing."""
        try:
            number, spec = self._ready(tenant_id, phone_row_id, revision)
            flow = self._ensure(tenant_id, number, spec, revision, publish=True)
        except _Halt as halt:
            return PublishResult(halt.status, halt.problems)
        logger.info(
            "whatsapp.order_form.published tenant_id=%s flow_id=%s user_id=%s revision=%d",
            tenant_id,
            flow.id,
            user_id,
            revision,
        )
        return PublishResult("published")

    def menu_use(self, tenant_id: UUID, phone_row_id: UUID) -> Literal["live", "paused", "none"]:
        """Do customers reach a «Formulario de pedido» step in the number's published menu?
        `live`: it is answering, so a published form is already in their hands."""
        menus = PostgresMenuRepository()
        use: Literal["paused", "none"] = "none"
        for menu in menus.list_menus(tenant_id=tenant_id, phone_number_row_id=phone_row_id):
            definition = menus.get_published(tenant_id=tenant_id, menu_id=menu.id)
            if definition is not None and find_doors(definition).uses_form:
                if menu.is_answering:
                    return "live"
                use = "paused"
        return use

    # --- internals --------------------------------------------------------------------

    def _number(self, tenant_id: UUID, phone_row_id: UUID) -> _Number:
        with tenant_session(tenant_id) as session:
            row = session.get(WhatsAppPhoneNumber, phone_row_id)
            if row is None:
                raise NoWhatsAppNumber(str(phone_row_id))
            return _Number(row.id, row.connection_id, row.waba_id, row.display_phone_number or "")

    def _last_test(
        self, tenant_id: UUID, phone_row_id: UUID
    ) -> tuple[WhatsAppFlowTest | None, UUID | None, str | None]:
        """The number's test with the id and status of its newest send."""
        with tenant_session(tenant_id) as session:
            test = session.get(WhatsAppFlowTest, phone_row_id)
            if test is None or test.thread_id is None:
                return test, None, None
            send = session.execute(
                select(WhatsAppOutboxItem.id, WhatsAppOutboxItem.status)
                .where(
                    WhatsAppOutboxItem.thread_id == test.thread_id,
                    WhatsAppOutboxItem.attachment["kind"].astext == ATTACHMENT_KIND_FLOW_TEST,
                    WhatsAppOutboxItem.attachment["code"].astext == test.code,
                )
                .order_by(WhatsAppOutboxItem.created_at.desc(), WhatsAppOutboxItem.seq.desc())
                .limit(1)
            ).first()
        return test, *(send or (None, None))

    def _tested_flow(self, tenant_id: UUID, flow_id: UUID) -> Any:
        """`(spec, endpoint_mode)` of the Flow a test names."""
        with tenant_session(tenant_id) as session:
            return session.execute(
                select(WhatsAppFlow.spec, WhatsAppFlow.endpoint_mode).where(
                    WhatsAppFlow.id == flow_id
                )
            ).one()

    def _live_endpoint(self, tenant_id: UUID, phone_row_id: UUID) -> LiveEndpoint:
        """What a live test needs, checked before any call to Meta."""
        if not sells_anything(tenant_id, phone_row_id):
            raise _Halt(FlowProblem(NOTHING_ON_SALE_MESSAGE))
        base_url = signup_base_url()
        if not base_url.startswith("https://"):
            logger.error("whatsapp.order_form.live_without_https tenant_id=%s", tenant_id)
            raise _Halt(_NEEDS_HELP)
        return LiveEndpoint(base_url, self._ensure_key)

    def _at_revision(self, tenant_id: UUID, phone_row_id: UUID, revision: int) -> OrderForm:
        form = self.load(tenant_id, phone_row_id)
        if form.revision != revision:
            raise DraftConflict(form)
        return form

    def _ready(
        self, tenant_id: UUID, phone_row_id: UUID, revision: int
    ) -> tuple[_Number, FormSpec]:
        """The number and the compiled-ready form of exactly `revision`."""
        require_acting_member(tenant_id)
        number = self._number(tenant_id, phone_row_id)
        form = self._at_revision(tenant_id, phone_row_id, revision)
        problems = validate_draft(form.draft)
        if problems:
            raise _Halt(*problems)
        return number, build_spec(form.draft)

    def _tried(
        self, tenant_id: UUID, phone_row_id: UUID, revision: int, *, live: bool = False
    ) -> tuple[_Number, FormSpec, FlowRecord]:
        number, spec = self._ready(tenant_id, phone_row_id, revision)
        endpoint = self._live_endpoint(tenant_id, phone_row_id) if live else None
        flow = self._ensure(tenant_id, number, spec, revision, publish=False, live=endpoint)
        return number, spec, flow

    def _ensure(
        self,
        tenant_id: UUID,
        number: _Number,
        spec: FormSpec,
        revision: int,
        *,
        publish: bool,
        live: LiveEndpoint | None = None,
    ) -> FlowRecord:
        """`ensure_order_flow` for this number; a Flow that can be sent, or `_Halt`.
        `DraftConflict` when a newer draft was saved before this run got the lock."""

        async def run() -> FlowRecord | None:
            async with self._open(tenant_id, number.connection_id) as client:

                async def clients(**_: Any) -> WhatsAppClient:
                    return client

                service = FlowService(
                    PostgresFlowRepository(),
                    clients,
                    # This number, not the connection's first one.
                    lambda **_: WabaRef(number.waba_id, number.id),
                    chats=None,  # type: ignore[arg-type]  # only `send` uses it
                )
                result = await service.ensure_order_flow(
                    tenant_id=tenant_id,
                    connection_id=number.connection_id,
                    spec=spec,
                    templates=PostgresTemplateRepository(),
                    publish=publish,
                    recheck=lambda: self._at_revision(tenant_id, number.id, revision),
                    live=live,
                )
                return result.flow

        try:
            flow = asyncio.run(run())
        except WhatsAppApiError as exc:
            logger.warning(
                "whatsapp.order_form.meta_failed tenant_id=%s status=%s code=%s transport=%s",
                tenant_id,
                exc.status,
                exc.code,
                exc.is_transport,
            )
            if exc.is_auth_error:
                raise _Halt(_DISCONNECTED) from exc
            raise (_Halt() if _is_transient(exc) else _Halt(_NEEDS_HELP)) from exc
        except FlowSpecError as exc:  # no room for the live summary
            raise _Halt(from_spec_error(exc)) from exc
        except FlowKeyBusy as exc:
            raise _Halt() from exc
        except FlowKeyNotFound as exc:
            logger.warning("whatsapp.order_form.no_key_number tenant_id=%s", tenant_id)
            raise _Halt(_NEEDS_HELP) from exc
        except CredentialNotFound as exc:
            logger.warning("whatsapp.order_form.no_credential tenant_id=%s", tenant_id)
            raise _Halt(_DISCONNECTED) from exc
        except (FlowError, SQLAlchemyError) as exc:
            # Another run holds the form, or our save was lost: a retry reconciles.
            logger.warning(
                "whatsapp.order_form.unconfirmed tenant_id=%s error=%s",
                tenant_id,
                type(exc).__name__,
            )
            raise _Halt() from exc
        assert flow is not None  # only a dry run returns none
        if flow.status in SENDABLE_FLOW_STATUSES:
            return flow
        if flow.status == "DRAFT" and flow.validation_errors:
            if live:  # the live JSON has other screens: Meta's positions are not the owner's
                raise _Halt(_NEEDS_HELP)
            raise _Halt(*from_meta_errors(flow.validation_errors, spec))
        if publish or flow.status != "DRAFT":  # blocked at Meta: only a different form works
            raise _Halt(_NEEDS_HELP)
        return flow


@asynccontextmanager
async def _open_client(tenant_id: UUID, connection_id: UUID) -> AsyncIterator[WhatsAppClient]:
    from qualify_api.config import MetaOAuthSettings  # noqa: PLC0415
    from qualify_api.connections.credential_reader import DbCredentialReader  # noqa: PLC0415
    from qualify_api.connections.crypto import DevEncryptor  # noqa: PLC0415
    from qualify_api.connections.resolver import InjectingCredentialResolver  # noqa: PLC0415
    from qualify_api.whatsapp.client import HttpWhatsAppClient  # noqa: PLC0415
    from qualify_api.whatsapp.outbox import phone_number_id_for  # noqa: PLC0415

    settings = MetaOAuthSettings.from_env()
    resolver = InjectingCredentialResolver(DbCredentialReader(tenant_id), DevEncryptor())
    phone_number_id = phone_number_id_for(tenant_id=tenant_id, connection_id=connection_id)
    graph = await resolver.client_for(connection_id, scheme=settings.graph_auth_scheme)
    try:
        yield HttpWhatsAppClient(graph, settings.graph_url, phone_number_id=phone_number_id)
    finally:
        await graph.aclose()


def production_order_form_service() -> OrderFormService:
    return OrderFormService(_open_client)


__all__ = [
    "ALWAYS_REQUIRED_KINDS",
    "LABEL_LIMITS",
    "SINGLE_KINDS",
    "TEST_CODE_TTL",
    "DraftConflict",
    "FormTestResult",
    "FormTestStatus",
    "OrderForm",
    "OrderFormService",
    "PublishResult",
    "production_order_form_service",
    "validate_draft",
]
