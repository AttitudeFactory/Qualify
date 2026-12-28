"""m-25379653: which form customers get when a number has a live and a fixed one, against
Postgres: the webhook worker's lookup (0211), fallback, the owner's editor and other tenants."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from qualify_shared.db.session import tenant_session

from qualify_api.connections.crypto import DevEncryptor
from qualify_api.whatsapp.client import FlowInfo
from qualify_api.whatsapp.flow_builder import parse_spec
from qualify_api.whatsapp.flow_keys import FlowKeyService, private_keys_for_number
from qualify_api.whatsapp.flows import (
    FlowRecord,
    FlowService,
    LiveEndpoint,
    PostgresFlowRepository,
    WabaRef,
    has_order_flow,
    list_order_flows,
    load_flow_spec,
    load_order_flow_for_phone,
)
from qualify_api.whatsapp.models import WhatsAppPhoneNumber

from .test_whatsapp_order_form_db import OTHER_TENANT, World, _secret, _titled  # noqa: F401

pytestmark = pytest.mark.db
repo = PostgresFlowRepository()


class LiveWorld(World):
    """The owner's editor plus the operator's command."""

    keys: list[str]

    def go_live(self, *, publish: bool = True) -> FlowRecord:
        self.keys = getattr(self, "keys", [])
        with tenant_session(self.tenant) as session:
            row = session.get(WhatsAppPhoneNumber, self.phone)
            assert row is not None
            ref, connection = WabaRef(row.waba_id, row.id), row.connection_id

        async def clients(**_: Any) -> Any:
            return self.meta

        async def upload(pem: str) -> None:
            self.keys.append(pem)

        self.meta.set_business_public_key = upload  # type: ignore[attr-defined]

        class NoTemplates:
            def list(self, **_: Any) -> list[Any]:
                return []

        result = asyncio.run(
            FlowService(repo, clients, lambda **_: ref, chats=None).ensure_order_flow(  # type: ignore[arg-type]
                tenant_id=self.tenant,
                connection_id=connection,
                spec=parse_spec(list_order_flows(self.tenant, self.phone)[0].spec),
                templates=NoTemplates(),
                publish=publish,
                live=LiveEndpoint(
                    "https://q.test", FlowKeyService(clients, DevEncryptor()).ensure_key
                ),
            )
        )
        assert result.flow is not None
        return result.flow

    def turn_off(self) -> tuple[list[FlowRecord], FlowRecord | None]:
        with tenant_session(self.tenant) as session:
            row = session.get(WhatsAppPhoneNumber, self.phone)
            assert row is not None
            ref, connection = WabaRef(row.waba_id, row.id), row.connection_id
        service = FlowService(repo, None, lambda **_: ref, chats=None)  # type: ignore[arg-type]
        return service.turn_off_live(tenant_id=self.tenant, connection_id=connection)

    def sent(self) -> tuple[Any, bool] | None:
        """What the menu sends, as the webhook worker reads it."""
        ref = load_order_flow_for_phone(self.phone)
        return None if ref is None else (ref.id, ref.live)

    def status_of(self, flow: FlowRecord, status: str) -> None:
        assert repo.set_status(tenant_id=self.tenant, flow_id=flow.id, status=status)

    def fixed(self) -> FlowRecord:
        return list_order_flows(self.tenant, self.phone)[0]


@pytest.fixture
def world() -> LiveWorld:
    world = LiveWorld()
    assert world.publish().status == "published"
    return world


def test_live_is_preferred_and_blocked_falls_back_to_the_fixed_form(world: LiveWorld) -> None:
    fixed = world.fixed()
    assert world.sent() == (fixed.id, False)
    live = world.go_live()
    assert live.endpoint_mode == "live" and live.replaced_at is None
    assert world.sent() == (live.id, True)
    for status, expected in (
        ("BLOCKED", (fixed.id, False)),
        ("THROTTLED", (fixed.id, False)),  # past 10 an hour the customer would get nothing
        ("PUBLISHED", (live.id, True)),
        ("DEPRECATED", (fixed.id, False)),
    ):
        world.status_of(live, status)
        assert world.sent() == expected, status


def test_a_blocked_fixed_form_leaves_live_working(world: LiveWorld) -> None:
    fixed, live = world.fixed(), world.go_live()
    world.status_of(fixed, "BLOCKED")
    assert world.sent() == (live.id, True)
    world.status_of(live, "THROTTLED")  # better than nothing
    assert world.sent() == (live.id, True)
    world.status_of(fixed, "THROTTLED")
    assert world.sent() == (live.id, True)
    world.status_of(fixed, "BLOCKED")
    world.status_of(live, "BLOCKED")
    assert world.sent() is None and not has_order_flow(world.tenant, world.phone)


def test_running_it_again_makes_nothing_and_keeps_one_key(world: LiveWorld) -> None:
    first = world.go_live()
    calls = list(world.meta.calls)
    assert world.go_live().id == first.id
    assert world.meta.calls == calls and len(world.keys) == 1
    assert len(private_keys_for_number(tenant_id=world.tenant, phone_row_id=world.phone)) == 1


def test_the_owner_publishing_other_questions_pauses_live_until_the_operator_runs_again(
    world: LiveWorld,
) -> None:
    first_fixed, first_live = world.fixed(), world.go_live()
    edited = world.save(_titled(world.load().draft, "Tu pedido"), 0)
    assert world.publish(edited.revision).status == "published"
    second_fixed = world.fixed()
    assert second_fixed.id != first_fixed.id
    assert world.sent() == (second_fixed.id, False)  # the new questions at once

    # The same questions again: live resumes by itself.
    back = world.save(_titled(edited.draft, "Hacer pedido"), edited.revision)
    assert world.publish(back.revision).status == "published"
    assert world.sent() == (first_live.id, True)
    edited = world.save(_titled(edited.draft, "Tu pedido"), back.revision)
    assert world.publish(edited.revision).status == "published"
    assert world.sent() == (second_fixed.id, False)

    second_live = world.go_live()
    assert world.sent() == (second_live.id, True)
    rows = {f.id: f for f in repo.list(tenant_id=world.tenant, waba_id=first_live.waba_id)}
    # Each mode replaces its own.
    assert rows[first_live.id].replaced_by_flow_id == second_live.id
    assert rows[first_fixed.id].replaced_by_flow_id == second_fixed.id
    assert rows[second_fixed.id].replaced_at is None

    # Back to the first questions: a replaced live form (it may be deprecated) is not used.
    again = world.save(_titled(edited.draft, "Hacer pedido"), edited.revision)
    assert world.publish(again.revision).status == "published"
    assert world.sent() == (first_fixed.id, False)
    assert world.go_live().id == first_live.id
    assert world.sent() == (first_live.id, True)


def test_the_editor_and_the_templates_only_see_the_fixed_form(world: LiveWorld) -> None:
    fixed, live = world.fixed(), world.go_live()
    assert [f.id for f in list_order_flows(world.tenant, world.phone)] == [fixed.id]
    form = world.load()
    assert (form.published_status, form.same_as_published) == ("PUBLISHED", True)
    calls = len(world.meta.calls)
    assert world.publish().status == "published"  # changes nothing
    assert len(world.meta.calls) == calls and world.sent() == (live.id, True)


def test_another_business_never_gets_or_touches_a_live_form(world: LiveWorld) -> None:
    live = world.go_live()
    other = LiveWorld(OTHER_TENANT)
    assert other.sent() is None and not has_order_flow(OTHER_TENANT, world.phone)
    assert load_flow_spec(OTHER_TENANT, live.id) is None
    other.publish()
    theirs = other.go_live()
    assert other.sent() == (theirs.id, True) and world.sent() == (live.id, True)
    repo.take_over(tenant_id=OTHER_TENANT, flow_id=live.id, phone_number_row_id=world.phone)
    kept = repo.get(tenant_id=world.tenant, flow_id=live.id)
    assert kept is not None and kept.replaced_at is None


def test_turning_live_off_sends_the_fixed_form_and_publishing_turns_it_on_again(
    world: LiveWorld,
) -> None:
    fixed, live = world.fixed(), world.go_live()
    calls = list(world.meta.calls)
    turned, stays = world.turn_off()
    assert ([f.id for f in turned], stays and stays.id) == ([live.id], fixed.id)
    assert world.sent() == (fixed.id, False) and world.meta.calls == calls
    off = repo.get(tenant_id=world.tenant, flow_id=live.id)
    assert off is not None and off.replaced_by_flow_id == fixed.id and off.replaced_at
    assert load_flow_spec(world.tenant, live.id) is not None  # open forms keep working
    assert world.turn_off() == ([], None)
    # The owner publishing again never brings back a live form turned off.
    form = world.load()
    edited = world.save(_titled(form.draft, "Tu pedido"), form.revision)
    assert world.publish(edited.revision).status == "published"
    back_again = world.save(_titled(edited.draft, "Hacer pedido"), edited.revision)
    assert world.publish(back_again.revision).status == "published"
    assert world.sent() == (fixed.id, False)

    assert world.go_live().id == live.id
    assert world.sent() == (live.id, True)
    back = repo.get(tenant_id=world.tenant, flow_id=live.id)
    assert back is not None and back.replaced_at is None and back.replaced_by_flow_id is None
    assert len(world.keys) == 1


def test_a_live_draft_turned_off_is_not_sent_once_meta_publishes_it(world: LiveWorld) -> None:
    fixed, draft = world.fixed(), world.go_live(publish=False)
    assert draft.status == "DRAFT"
    assert world.turn_off() == ([], None)  # already off from the start
    world.status_of(draft, "PUBLISHED")  # by hand, at Meta
    assert world.sent() == (fixed.id, False)


def test_a_live_draft_is_off_until_published_and_trying_again_reuses_it(
    world: LiveWorld,
) -> None:
    fixed, draft = world.fixed(), world.go_live(publish=False)
    assert (draft.status, draft.replaced_by_flow_id) == ("DRAFT", fixed.id)
    calls = list(world.meta.calls)
    assert world.go_live(publish=False).id == draft.id
    assert world.meta.calls == calls
    on = world.go_live()
    assert (on.id, on.replaced_at) == (draft.id, None) and world.sent() == (draft.id, True)
    kept = world.go_live(publish=False)  # a test never turns off what customers get
    assert kept.replaced_at is None and world.sent() == (draft.id, True)


@pytest.mark.parametrize("status", ["PUBLISHED", "BLOCKED"])
def test_live_without_publish_never_activates_a_form_meta_already_publishes(
    world: LiveWorld, status: str
) -> None:
    fixed, draft = world.fixed(), world.go_live(publish=False)

    async def published(waba_id: str) -> list[FlowInfo]:  # a publish whose answer was lost
        return [FlowInfo(id=draft.meta_flow_id, name=draft.name, status=status)]

    world.meta.list_flows = published  # type: ignore[method-assign]
    again = world.go_live(publish=False)
    assert (again.id, again.status) == (draft.id, status)
    world.status_of(draft, "PUBLISHED")  # unblocked later, when it was blocked
    assert world.sent() == (fixed.id, False)
    assert world.go_live().id == draft.id and world.sent() == (draft.id, True)
