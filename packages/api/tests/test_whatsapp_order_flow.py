"""m-25379645: `FlowService.ensure_order_flow` and `flows_cli` with a fake Graph client."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from qualify_api.whatsapp import flows_cli
from qualify_api.whatsapp.client import (
    FlowCreateResult,
    FlowInfo,
    HttpWhatsAppClient,
    WhatsAppApiError,
    _raise_for_status,
)
from qualify_api.whatsapp.flow_builder import compile_spec, load_default_spec, spec_hash
from qualify_api.whatsapp.flows import (
    LISTED_ORDER_FLOW_STATUSES,
    FlowBusy,
    FlowNotReady,
    FlowRecord,
    FlowService,
    OrderFlowResult,
    RecentSend,
    TemplatesNotSynced,
)
from qualify_api.whatsapp.templates import WabaRef

TENANT, CONNECTION, PHONE = uuid4(), uuid4(), uuid4()
SPEC = load_default_spec()


class Repo:
    def __init__(self) -> None:
        self.rows: dict[UUID, FlowRecord] = {}
        self.fail_saves = 0
        self.locked = False
        self.sends: list[tuple[datetime, RecentSend]] = []

    def recent_sends(self, *, tenant_id: UUID, since: datetime) -> list[RecentSend]:
        return [send for at, send in self.sends if at > since]

    def get(self, *, tenant_id: UUID, flow_id: UUID) -> FlowRecord | None:
        return self.rows.get(flow_id)

    def list(self, *, tenant_id: UUID, waba_id: str | None = None) -> list[FlowRecord]:
        return [r for r in self.rows.values() if waba_id in (None, r.waba_id)]

    def save(self, record: FlowRecord) -> FlowRecord:
        if self.fail_saves:
            self.fail_saves -= 1
            raise RuntimeError("crash")
        self.rows[record.id] = record
        return record

    def set_status(self, *, tenant_id: UUID, flow_id: UUID, status: str) -> bool:
        self.rows[flow_id] = replace(self.rows[flow_id], status=status)
        return True

    @contextmanager
    def order_flow_lock(self, **_: Any) -> Iterator[None]:
        if self.locked:
            raise FlowBusy("busy")
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def take_over(self, *, tenant_id: UUID, flow_id: UUID, phone_number_row_id: UUID) -> None:
        mode = self.rows[flow_id].endpoint_mode
        for row in list(self.rows.values()):
            if row.endpoint_mode != mode:
                continue
            if row.id == flow_id:
                self.rows[row.id] = replace(row, replaced_by_flow_id=None, replaced_at=None)
            elif row.status not in ("DRAFT", "DEPRECATED") and row.replaced_at is None:
                self.rows[row.id] = replace(
                    row, replaced_by_flow_id=flow_id, replaced_at=datetime.now(UTC)
                )

    def order_forms(self, *, tenant_id: UUID, phone_number_row_id: UUID) -> list[FlowRecord]:
        rows = [
            r
            for r in self.rows.values()
            if r.endpoint_mode == "none" and r.status in LISTED_ORDER_FLOW_STATUSES
        ]
        return sorted(rows, key=lambda r: r.replaced_at is not None)

    def mark_replaced(self, *, tenant_id: UUID, flow_id: UUID, by_flow_id: UUID) -> None:
        if self.rows[flow_id].replaced_at is None:
            self.rows[flow_id] = replace(
                self.rows[flow_id], replaced_by_flow_id=by_flow_id, replaced_at=datetime.now(UTC)
            )


class Meta:
    """The fake Graph client."""

    def __init__(self) -> None:
        self.flows: list[FlowInfo] = []
        self.statuses: dict[str, str] = {}  # by id, for Flows the list omits
        self.calls: list[str] = []
        self.endpoints: list[str | None] = []
        self.upload_errors: list[dict[str, Any]] = []
        self.fail: str | None = None

    def _call(self, name: str) -> None:
        self.calls.append(name)
        if self.fail == name:
            self.fail = None
            error = WhatsAppApiError(f"{name} failed", error_data_details="not verified")
            error.meta_text = "Your business is not verified"
            raise error

    async def list_flows(self, waba_id: str) -> list[FlowInfo]:
        self._call("list")
        return list(self.flows)

    async def get_flow_status(self, flow_id: str) -> str | None:
        self._call("get")
        return self.statuses.get(flow_id)

    async def create_flow(
        self, waba_id: str, name: str, category: str, *, endpoint_uri: str | None = None
    ) -> FlowCreateResult:
        await asyncio.sleep(0)  # let a concurrent run in
        self._call("create")
        self.endpoints.append(endpoint_uri)
        self.flows.append(FlowInfo(str(len(self.flows) + 1), name, "DRAFT"))
        return FlowCreateResult(self.flows[-1].id)

    async def upload_flow_json(self, flow_id: str, flow_json: dict) -> list[dict[str, Any]]:
        self._call("upload")
        return list(self.upload_errors)

    async def publish_flow(self, flow_id: str) -> None:
        self._call("publish")
        self.flows = [replace(f, status="PUBLISHED") if f.id == flow_id else f for f in self.flows]

    async def deprecate_flow(self, flow_id: str) -> None:
        self._call("deprecate")
        self.flows = [replace(f, status="DEPRECATED") if f.id == flow_id else f for f in self.flows]


class Templates:
    rows: list[Any] = []
    at_meta: list[Any] | None = None  # what a sync brings, when it differs from the mirror
    sync_error: Exception | None = None
    syncs = 0

    async def sync_from_meta(self, **_: Any) -> None:
        self.syncs += 1
        if self.sync_error:
            raise self.sync_error
        if self.at_meta is not None:
            self.rows = self.at_meta

    def list(self, *, tenant_id: UUID, waba_id: str | None = None) -> list[Any]:
        return self.rows


class World:
    def __init__(self) -> None:
        self.repo, self.meta, self.templates = Repo(), Meta(), Templates()
        self.waba = "waba"

        async def clients(**_: Any) -> Meta:
            return self.meta

        self.service = FlowService(
            self.repo, clients, lambda **_: WabaRef(self.waba, PHONE), chats=None
        )

    async def ensure(self, spec: Any = SPEC, **kwargs: Any) -> OrderFlowResult:
        return await self.service.ensure_order_flow(
            tenant_id=TENANT,
            connection_id=CONNECTION,
            spec=spec,
            templates=self.templates,
            **kwargs,
        )

    def run(self, spec: Any = SPEC, **kwargs: Any) -> OrderFlowResult:
        return asyncio.run(self.ensure(spec, **kwargs))


def _other_spec() -> Any:
    screen = SPEC.screens[0]
    return replace(SPEC, screens=(replace(screen, title="Otro"), *SPEC.screens[1:]))


def test_creates_uploads_publishes_and_stores_the_spec() -> None:
    world = World()
    result = world.run(publish=True)
    assert world.meta.calls == ["list", "create", "upload", "publish"]
    flow = result.flow
    assert (result.action, flow.status) == ("created", "PUBLISHED")
    assert (flow.spec, flow.spec_hash, flow.spec_version) == (SPEC.to_dict(), spec_hash(SPEC), 1)
    assert flow.flow_json == compile_spec(SPEC)


def test_running_twice_creates_one_flow_and_publishes_a_draft_later() -> None:
    world = World()
    world.run()
    world.run()
    assert world.meta.calls.count("create") == world.meta.calls.count("upload") == 1
    assert world.run(publish=True).flow.status == "PUBLISHED"
    world.run(publish=True)
    assert world.meta.calls.count("create") == world.meta.calls.count("publish") == 1
    assert len(world.meta.flows) == 1


def test_a_lost_save_after_create_adopts_the_flow_at_meta() -> None:
    world = World()
    world.repo.fail_saves = 1
    with pytest.raises(RuntimeError):
        world.run()
    result = world.run(publish=True)
    assert (result.action, result.flow.meta_flow_id) == ("adopted", "1")
    assert result.flow.status == "PUBLISHED" and len(world.meta.flows) == 1


def test_a_draft_without_json_is_uploaded_on_retry() -> None:
    world = World()
    world.meta.fail = "upload"
    with pytest.raises(WhatsAppApiError):
        world.run(publish=True)
    assert world.run(publish=True).flow.status == "PUBLISHED"
    assert len(world.meta.flows) == 1


def test_validation_errors_block_publishing_until_a_clean_upload() -> None:
    world = World()
    world.meta.upload_errors = [{"error": "BAD"}]
    result = world.run(publish=True)
    assert result.flow.validation_errors == [{"error": "BAD"}]
    assert "publish" not in world.meta.calls
    world.meta.upload_errors = []
    assert world.run(publish=True).flow.status == "PUBLISHED"
    assert len(world.meta.flows) == 1


def test_a_publish_meta_accepted_but_we_never_saved_is_not_repeated() -> None:
    world = World()
    world.run()
    world.meta.flows = [replace(world.meta.flows[0], status="PUBLISHED")]
    assert world.run(publish=True).flow.status == "PUBLISHED"
    assert "publish" not in world.meta.calls


def test_trying_a_form_whose_publish_answer_was_lost_finishes_the_take_over() -> None:
    world = World()
    old = world.run(publish=True).flow
    new = world.run(_other_spec()).flow
    world.meta.flows = [replace(f, status="PUBLISHED") for f in world.meta.flows]
    for _ in range(2):  # the second run changes nothing
        result = world.run(_other_spec())
        assert (result.flow.id, result.flow.status) == (new.id, "PUBLISHED")
        assert [(f.id, f.replaced_by_flow_id) for f in result.replaced] == [(old.id, new.id)]
    # Trying the replaced form again does not bring it back.
    assert [f.id for f in world.run().replaced] == [old.id]


def test_a_new_form_replaces_the_old_only_once_published() -> None:
    world = World()
    old = world.run(publish=True).flow
    assert world.run(_other_spec()).replaced == []
    world.templates.rows = [
        SimpleNamespace(
            components=[{"type": "BUTTONS", "buttons": [{"flow_id": old.meta_flow_id}]}]
        ),
        SimpleNamespace(components=[{"type": "BODY"}]),
    ]
    result = world.run(_other_spec(), publish=True)
    assert [f.id for f in result.replaced] == [old.id]
    assert result.replaced[0].replaced_by_flow_id == result.flow.id
    assert result.templates == world.templates.rows[:1]
    back = world.run(publish=True)  # the first form again: reused, no third Flow
    assert back.flow.id == old.id and back.flow.replaced_at is None
    assert [f.id for f in back.replaced] == [result.flow.id]
    assert len(world.meta.flows) == 2


def test_a_deprecated_form_is_created_again_under_a_new_name() -> None:
    world = World()
    old = world.run(publish=True).flow
    world.repo.set_status(tenant_id=TENANT, flow_id=old.id, status="DEPRECATED")
    world.meta.flows = [replace(world.meta.flows[0], status="DEPRECATED")]
    assert world.run().flow.name == f"{old.name} 2"


def test_two_concurrent_runs_create_one_flow() -> None:
    world = World()

    async def both() -> list[Any]:
        return await asyncio.gather(world.ensure(), world.ensure(), return_exceptions=True)

    results = asyncio.run(both())
    assert sorted(type(r).__name__ for r in results) == ["FlowBusy", "OrderFlowResult"]
    assert len(world.meta.flows) == 1


def test_dry_run_neither_calls_meta_nor_writes() -> None:
    world = World()
    result = world.run(publish=True, dry_run=True)
    assert result.action == "would_create"
    assert world.meta.calls == [] and world.repo.rows == {}


# --- the command ----------------------------------------------------------------------------


def _cli(world: World, monkeypatch: pytest.MonkeyPatch, numbers: int, *args: str) -> int:
    rows = [(PHONE, CONNECTION, "+57 1"), (uuid4(), uuid4(), "+57 2")][:numbers]
    monkeypatch.setattr(flows_cli, "business_name", lambda _: "Bianki")
    monkeypatch.setattr(flows_cli, "numbers_of", lambda _: rows)
    return flows_cli.main(
        ["--tenant", str(TENANT), *args], service=world.service, templates=world.templates
    )


@pytest.mark.parametrize("numbers", [0, 2])
def test_cli_needs_one_number(monkeypatch: pytest.MonkeyPatch, numbers: int) -> None:
    world = World()
    assert _cli(world, monkeypatch, numbers) == flows_cli.EXIT_USAGE
    assert world.meta.calls == [] and world.repo.rows == {}


def test_cli_phone_picks_one_of_several(monkeypatch: pytest.MonkeyPatch) -> None:
    world = World()
    assert _cli(world, monkeypatch, 2, "--phone", str(PHONE), "--publish") == 0
    assert world.meta.calls[-1] == "publish"


def test_cli_exits_non_zero_and_prints_validation_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World()
    world.meta.upload_errors = [{"error": "BAD_TITLE"}]
    assert _cli(world, monkeypatch, 1, "--publish") == flows_cli.EXIT_REFUSED
    assert "BAD_TITLE" in capsys.readouterr().err
    assert "publish" not in world.meta.calls


def test_cli_prints_metas_publish_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World()
    world.meta.fail = "publish"
    assert _cli(world, monkeypatch, 1, "--publish") == flows_cli.EXIT_REFUSED
    err = capsys.readouterr().err
    assert "Your business is not verified" in err and "not verified" in err


def test_a_draft_deleted_at_meta_is_made_again_once() -> None:
    world = World()
    old = world.run().flow
    world.meta.flows = []
    result = world.run(publish=True)
    assert (result.action, result.flow.status) == ("created", "PUBLISHED")
    assert world.repo.rows[old.id].status == "DEPRECATED"
    assert world.run(publish=True).flow.id == result.flow.id
    assert len(world.meta.flows) == 1


def test_after_moving_to_another_waba_the_form_is_made_there() -> None:
    world = World()
    old = world.run(publish=True).flow
    world.waba, world.meta.flows = "waba-2", []
    result = world.run(publish=True)
    assert result.flow.id != old.id and result.flow.waba_id == "waba-2"
    assert result.replaced == []


@pytest.mark.parametrize("args", [("--dry-run",), ("--publish",)])
def test_cli_names_the_business_and_number(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], args: tuple[str, ...]
) -> None:
    _cli(World(), monkeypatch, 1, *args)
    assert capsys.readouterr().out.startswith("business: Bianki | number: +57 1 ")


def test_metas_message_is_kept_apart_and_without_tokens() -> None:
    body = {"error": {"message": "Bad EAAabcdefgh123456", "error_user_msg": "Verify it"}}
    with pytest.raises(WhatsAppApiError) as caught:
        _raise_for_status(httpx.Response(400, json=body), "publish_flow")
    assert caught.value.meta_text == "Bad [redacted] | Verify it"
    assert "Verify it" not in str(caught.value)


@pytest.mark.parametrize("fail", [None, "get"])
def test_a_draft_missing_from_the_list_is_kept_unless_meta_says_it_is_gone(
    fail: str | None,
) -> None:
    world = World()
    old = world.run().flow
    listed, world.meta.flows = world.meta.flows, []
    world.meta.statuses = {old.meta_flow_id: "DRAFT"}
    world.meta.fail = fail
    if fail:
        with pytest.raises(WhatsAppApiError):
            world.run()
    else:
        assert world.run().flow.id == old.id
    assert world.repo.rows[old.id].status == "DRAFT" and world.meta.calls.count("create") == 1
    world.meta.flows = listed
    assert world.run(publish=True).flow.id == old.id


def _graph(status: int, body: dict[str, Any]) -> HttpWhatsAppClient:
    transport = httpx.MockTransport(lambda _: httpx.Response(status, json=body))
    return HttpWhatsAppClient(
        httpx.AsyncClient(transport=transport), "https://graph.test/v21.0", phone_number_id="1"
    )


@pytest.mark.parametrize(
    "body",
    [
        {"data": [{"id": "1", "name": "n"}]},
        {"data": ["x"]},
        {"data": [], "paging": {"next": "https://graph.test/next"}},
    ],
)
def test_list_flows_refuses_a_list_it_cannot_trust(body: dict[str, Any]) -> None:
    with pytest.raises(WhatsAppApiError):
        asyncio.run(_graph(200, body).list_flows("1"))


def test_get_flow_status_is_none_only_when_meta_says_it_is_gone() -> None:
    gone = {"error": {"code": 100, "error_subcode": 33}}
    assert asyncio.run(_graph(400, gone).get_flow_status("1")) is None
    assert asyncio.run(_graph(200, {"status": "DRAFT"}).get_flow_status("1")) == "DRAFT"
    for status, body in [(400, {"error": {"code": 100}}), (500, {}), (200, {})]:
        with pytest.raises(WhatsAppApiError):
            asyncio.run(_graph(status, body).get_flow_status("1"))


# --- deprecating replaced forms (m-25379647) ------------------------------------------------

NOW = datetime(2026, 12, 21, tzinfo=UTC)


class Campaigns:
    def __init__(self, *rows: Any) -> None:
        self.rows = list(rows)

    def list_campaigns(self, *, tenant_id: UUID) -> list[Any]:
        return self.rows


def _replaced_world(days: float = 7) -> tuple[World, FlowRecord, FlowRecord]:
    """A published form replaced `days` before `NOW` by a second one."""
    world = World()
    world.templates.rows = []
    old = world.run(publish=True).flow
    new = world.run(_other_spec(), publish=True).flow
    old = replace(world.repo.rows[old.id], replaced_at=NOW - timedelta(days=days))
    world.repo.rows[old.id] = old
    world.meta.calls.clear()
    return world, old, new


def _template(flow: FlowRecord, status: str) -> Any:
    components = [{"type": "BUTTONS", "buttons": [{"flow_id": flow.meta_flow_id}]}]
    return SimpleNamespace(
        id=uuid4(), name="promo", language="es", status=status, components=components
    )


def _deprecate(world: World, *campaigns: Any, dry_run: bool = False) -> list[Any]:
    return asyncio.run(
        world.service.deprecate_replaced(
            tenant_id=TENANT,
            connection_id=CONNECTION,
            templates=world.templates,
            template_sync=world.templates,
            campaigns=Campaigns(*campaigns),
            now=NOW,
            dry_run=dry_run,
        )
    )


def test_six_days_is_too_recent_seven_is_deprecated_once() -> None:
    world, old, new = _replaced_world(days=6)
    assert [r.outcome for r in _deprecate(world)] == ["too_recent"]
    assert world.meta.calls == []
    world, old, new = _replaced_world(days=7)
    assert [(r.flow.id, r.outcome) for r in _deprecate(world)] == [(old.id, "deprecated")]
    assert world.repo.rows[new.id].status == "PUBLISHED"
    assert _deprecate(world) == []
    assert world.meta.calls == ["list", "deprecate"]


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        ("APPROVED", "template_in_use"),
        ("PENDING", "template_in_use"),
        ("PAUSED", "template_in_use"),
        ("DISABLED", "template_in_use"),
        ("REJECTED", "deprecated"),
        ("DELETED", "deprecated"),
    ],
)
def test_a_template_that_may_still_be_sent_holds_the_flow(status: str, outcome: str) -> None:
    world, old, _ = _replaced_world()
    world.templates.rows = [_template(old, status)]
    [result] = _deprecate(world)
    assert result.outcome == outcome
    assert result.detail == (["promo (es)"] if outcome == "template_in_use" else [])


def test_templates_are_synced_before_deciding() -> None:
    world, old, _ = _replaced_world()
    world.templates.at_meta = [_template(old, "PENDING")]  # not in the mirror yet
    assert [r.outcome for r in _deprecate(world)] == ["template_in_use"]
    assert world.templates.syncs == 1


def test_a_failed_sync_deprecates_nothing() -> None:
    world, old, _ = _replaced_world()
    world.templates.sync_error = WhatsAppApiError("list_templates failed")
    with pytest.raises(TemplatesNotSynced):
        _deprecate(world)
    assert world.meta.calls == [] and world.repo.rows[old.id].status == "PUBLISHED"


def test_dry_run_does_not_sync() -> None:
    world, _, _ = _replaced_world()
    assert [r.outcome for r in _deprecate(world, dry_run=True)] == ["would_deprecate"]
    assert world.templates.syncs == 0


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        ("draft", "campaign_in_use"),
        ("scheduled", "campaign_in_use"),
        ("running", "campaign_in_use"),
        ("done", "deprecated"),
    ],
)
def test_an_open_campaign_holds_the_flow(status: str, outcome: str) -> None:
    world, old, _ = _replaced_world()
    template = _template(old, "REJECTED")
    world.templates.rows = [template]
    campaign = SimpleNamespace(name="Navidad", status=status, template_id=template.id)
    assert [r.outcome for r in _deprecate(world, campaign)] == [outcome]


def test_the_form_the_menu_falls_back_to_stays() -> None:
    world, _, new = _replaced_world()
    world.repo.set_status(tenant_id=TENANT, flow_id=new.id, status="BLOCKED")
    assert [r.outcome for r in _deprecate(world)] == ["replacement_unusable"]
    assert world.meta.calls == []


def test_a_chain_of_replacements_is_followed_to_the_form_in_use() -> None:
    world, old, middle = _replaced_world()
    newest = replace(middle, id=uuid4(), meta_flow_id="3")
    world.repo.rows[newest.id] = newest
    world.meta.flows.append(FlowInfo("3", "newest", "PUBLISHED"))
    world.repo.rows[middle.id] = replace(
        middle, status="DEPRECATED", replaced_at=NOW, replaced_by_flow_id=newest.id
    )
    assert [(r.flow.id, r.outcome) for r in _deprecate(world)] == [(old.id, "deprecated")]


def test_already_deprecated_at_meta_reconciles_the_row() -> None:
    world, old, _ = _replaced_world()
    world.meta.flows[0] = replace(world.meta.flows[0], status="DEPRECATED")
    world.meta.fail = "deprecate"
    assert [r.outcome for r in _deprecate(world)] == ["already_deprecated"]
    assert world.repo.rows[old.id].status == "DEPRECATED"


def test_a_refusal_from_meta_leaves_the_row_published() -> None:
    world, old, _ = _replaced_world()
    world.meta.fail = "deprecate"
    [result] = _deprecate(world)
    assert result.outcome == "failed" and "not verified" in result.detail[0]
    assert world.repo.rows[old.id].status == "PUBLISHED"


def test_cli_deprecate_dry_run_then_for_real(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world, old, _ = _replaced_world()
    monkeypatch.setattr(flows_cli, "business_name", lambda _: "Bianki")
    monkeypatch.setattr(flows_cli, "numbers_of", lambda _: [(PHONE, CONNECTION, "+57 1")])

    def run(*args: str) -> int:
        return flows_cli.main(
            ["--tenant", str(TENANT), "--deprecate-replaced", *args],
            service=world.service,
            templates=world.templates,
            template_sync=world.templates,
            campaigns=Campaigns(),
            now=NOW,
        )

    assert run("--dry-run") == 0
    out = capsys.readouterr().out
    assert "would deprecate" in out and "not checked at Meta" in out
    assert world.meta.calls == [] and world.repo.rows[old.id].status == "PUBLISHED"
    assert run() == 0
    assert world.repo.rows[old.id].status == "DEPRECATED"


@pytest.mark.parametrize(("days", "outcome"), [(6, "recent_send"), (8, "deprecated")])
@pytest.mark.parametrize("way", ["menu_or_chat", "campaign", "single_template"])
def test_a_flow_sent_in_the_last_seven_days_is_kept(way: str, days: int, outcome: str) -> None:
    world, old, _ = _replaced_world(days=30)
    template = _template(old, "REJECTED")  # holds nothing by itself
    world.templates.rows = [template]
    send = {
        "menu_or_chat": RecentSend(meta_flow_id=old.meta_flow_id),
        "campaign": RecentSend(flow_id=str(old.id), template_name="promo", template_language="es"),
        "single_template": RecentSend(template_id=template.id, template_name="promo"),
    }[way]
    world.repo.sends = [(NOW - timedelta(days=days), send)]
    assert [r.outcome for r in _deprecate(world)] == [outcome]


def test_a_send_of_an_unknown_template_keeps_the_flow() -> None:
    world, _, _ = _replaced_world()
    send = RecentSend(template_name="ghost", template_language="es")
    world.repo.sends = [(NOW, send)]
    assert [r.outcome for r in _deprecate(world)] == ["recent_send"]


def test_the_replacement_is_confirmed_at_meta() -> None:
    world, old, new = _replaced_world()
    world.meta.flows = [
        replace(f, status="BLOCKED") if f.id == new.meta_flow_id else f for f in world.meta.flows
    ]
    assert [r.outcome for r in _deprecate(world)] == ["replacement_unusable"]
    assert world.meta.calls == ["list"]
    assert world.repo.rows[old.id].status == "PUBLISHED"


@pytest.mark.parametrize("failing", ["list", "not_ready"])
def test_one_failure_does_not_hide_the_other_flows(
    failing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    world, first, new = _replaced_world()
    second = replace(first, id=uuid4(), meta_flow_id="9")
    world.repo.rows[second.id] = second
    if failing == "list":
        world.meta.fail = "list"
    else:
        deprecate = world.service.deprecate

        async def flaky(**kwargs: Any) -> Any:
            if kwargs["flow_id"] == first.id:
                raise FlowNotReady("not_published")
            return await deprecate(**kwargs)

        monkeypatch.setattr(world.service, "deprecate", flaky)
    assert [r.outcome for r in _deprecate(world)] == ["failed", "deprecated"]
