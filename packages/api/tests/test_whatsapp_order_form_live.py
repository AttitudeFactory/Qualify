"""Trying the LIVE form from the order-form editor, with a fake Meta and no database: a DRAFT
that never takes over, checked before Meta is called."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from packages.api.tests.test_whatsapp_order_flow import (
    CONNECTION,
    PHONE,
    SPEC,
    TENANT,
    World,
)

from qualify_api.whatsapp import flows, order_form
from qualify_api.whatsapp.flow_builder import draft_from_spec, spec_hash
from qualify_api.whatsapp.flow_errors import NOTHING_ON_SALE_MESSAGE, FlowProblem
from qualify_api.whatsapp.flow_keys import FlowKeyBusy
from qualify_api.whatsapp.flow_token import SECRET_ENV, verify_flow_token
from qualify_api.whatsapp.flow_trial import FlowTestRef, build_test_message

NOW = datetime(2026, 12, 27, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_PUBLIC_URL", "https://q.test")
    monkeypatch.setenv(SECRET_ENV, "x" * 48)


def _service(
    monkeypatch: pytest.MonkeyPatch,
    world: World,
    *,
    on_sale: bool = True,
    key_error: Exception | None = None,
) -> order_form.OrderFormService:
    async def ensure_key(**_: Any) -> None:
        if key_error:
            raise key_error

    @asynccontextmanager
    async def opener(*_: Any):
        yield world.meta

    service = order_form.OrderFormService(opener, ensure_key=ensure_key)
    number = order_form._Number(PHONE, CONNECTION, "waba", "573000000000")
    monkeypatch.setattr(service, "_ready", lambda *_: (number, SPEC))
    monkeypatch.setattr(service, "_at_revision", lambda *_: None)
    monkeypatch.setattr(order_form, "sells_anything", lambda *_: on_sale)
    monkeypatch.setattr(order_form, "PostgresFlowRepository", lambda: world.repo)
    monkeypatch.setattr(order_form, "PostgresTemplateRepository", lambda: world.templates)
    monkeypatch.setattr(flows, "require_acting_member", lambda *_: None)
    return service


def test_a_live_test_is_a_draft_that_never_takes_over(monkeypatch: pytest.MonkeyPatch) -> None:
    world = World()
    fixed = world.run(publish=True).flow
    service = _service(monkeypatch, world)

    _, _, made = service._tried(TENANT, PHONE, 1, live=True)

    assert (made.status, made.endpoint_mode) == ("DRAFT", "live")
    assert world.meta.calls.count("publish") == 1  # only the fixed one above
    assert world.repo.rows[fixed.id].replaced_at is None

    ref = FlowTestRef(made.id, made.meta_flow_id, made.status, live=True)
    payload, _ = build_test_message(
        ref, tenant_id=TENANT, thread_id=uuid4(), to="573001112233", code="ABCDE23456"
    )
    params = payload["interactive"]["action"]["parameters"]
    assert (params["flow_action"], params["mode"]) == ("data_exchange", "draft")
    assert verify_flow_token(params["flow_token"]).test


@pytest.mark.parametrize(
    ("setup", "status", "message"),
    [
        ({"on_sale": False}, "problems", NOTHING_ON_SALE_MESSAGE),
        ({"url": "http://localhost:3100"}, "problems", order_form._NEEDS_HELP.message),
        ({"key_error": FlowKeyBusy("busy")}, "pending", None),
    ],
)
def test_a_live_test_that_cannot_be_made_touches_nothing_at_meta(
    monkeypatch: pytest.MonkeyPatch, setup: dict, status: str, message: str | None
) -> None:
    world = World()
    if url := setup.pop("url", None):
        monkeypatch.setenv("QUALIFY_PUBLIC_URL", url)
    service = _service(monkeypatch, world, **setup)

    result = service.start_test(TENANT, PHONE, revision=1, user_id=None, live=True)

    assert result.status == status
    assert [p.message for p in result.problems] == ([message] if message else [])
    assert world.meta.calls == [] and world.repo.rows == {}


def test_metas_errors_on_a_live_form_ask_for_help(monkeypatch: pytest.MonkeyPatch) -> None:
    world = World()
    world.meta.upload_errors = [{"error": "INVALID_PROPERTY_VALUE", "message": "x"}]
    service = _service(monkeypatch, world)

    result = service.start_test(TENANT, PHONE, revision=1, user_id=None, live=True)

    assert (result.status, result.problems) == ("problems", (order_form._NEEDS_HELP,))


@pytest.mark.parametrize("live", [False, True])
def test_outdated_compares_the_questions_of_either_kind(
    monkeypatch: pytest.MonkeyPatch, live: bool
) -> None:
    service = order_form.OrderFormService(lambda *_: None)
    draft = draft_from_spec(SPEC.to_dict())
    row = SimpleNamespace(
        spec=SPEC.to_dict(),
        spec_hash=spec_hash(SPEC, "https://q.test/x" if live else None),
        endpoint_mode="live" if live else "none",
    )
    test = SimpleNamespace(flow_id=uuid4(), used_at=NOW, expires_at=NOW)
    monkeypatch.setattr(service, "_last_test", lambda *_: (test, uuid4(), "sent"))
    monkeypatch.setattr(service, "_tested_flow", lambda *_: row)
    monkeypatch.setattr(service, "load", lambda *_: SimpleNamespace(draft=draft))

    status = service.test_status(TENANT, PHONE)
    assert (status.state, status.outdated, status.live) == ("sent", False, live)

    draft["screens"][0]["title"] = "Otro título"
    assert service.test_status(TENANT, PHONE).outdated


@pytest.mark.parametrize(("tried", "asked"), [("none", True), ("live", False)])
def test_asking_for_the_other_kind_starts_a_new_test(
    monkeypatch: pytest.MonkeyPatch, tried: str, asked: bool
) -> None:
    service = order_form.OrderFormService(lambda *_: None, clock=lambda: NOW)
    test = SimpleNamespace(flow_id=uuid4(), used_at=NOW, expires_at=NOW)
    started: list[bool] = []

    def start(*_: Any, live: bool, **__: Any) -> order_form.FormTestResult:
        started.append(live)
        return order_form.FormTestResult("problems", problems=(FlowProblem("x"),))

    monkeypatch.setattr(service, "_last_test", lambda *_: (test, uuid4(), "sent"))
    monkeypatch.setattr(service, "_tested_flow", lambda *_: SimpleNamespace(endpoint_mode=tried))
    monkeypatch.setattr(service, "start_test", start)

    service.resend_test(TENANT, PHONE, revision=1, user_id=None, live=asked)

    assert started == [asked]
