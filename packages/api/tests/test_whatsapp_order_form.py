"""m-25379649, offline: the draft check and the test request's text."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from qualify_api.whatsapp import order_form
from qualify_api.whatsapp.flow_builder import (
    build_spec,
    draft_from_spec,
    load_default_spec,
    load_unstored_spec,
    spec_hash,
)
from qualify_api.whatsapp.flow_trial import new_code, request_text, requested_code
from qualify_api.whatsapp.order_form import LABEL_LIMITS, validate_draft

DEFAULT = draft_from_spec(load_default_spec().to_dict())


def test_the_default_form_as_a_draft_is_the_same_form() -> None:
    assert validate_draft(DEFAULT) == []
    assert spec_hash(build_spec(DEFAULT)) == spec_hash(load_default_spec())


def test_only_an_owner_with_nothing_saved_starts_with_the_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved: list[Any] = [None]

    @contextmanager
    def session(_: Any) -> Iterator[Any]:
        yield SimpleNamespace(get=lambda *_: saved[0])

    monkeypatch.setattr(order_form, "tenant_session", session)
    monkeypatch.setattr(order_form, "list_order_flows", lambda *_: [])
    service = order_form.OrderFormService(None)
    monkeypatch.setattr(service, "_number", lambda *_: None)

    def kinds() -> list[str]:
        return [f["kind"] for f in service.load(uuid4(), uuid4()).draft["screens"][0]["fields"]]

    assert kinds() == ["product", "quantity", "delivery", "address", "text"]
    old = draft_from_spec(load_unstored_spec().to_dict())
    saved[0] = SimpleNamespace(draft=old, revision=1, updated_by_user_id=None, updated_at=None)
    assert kinds() == ["product", "quantity", "delivery", "text"]


def test_every_problem_is_reported_at_its_place() -> None:
    draft = copy.deepcopy(DEFAULT)
    screen = draft["screens"][0]
    screen["title"] = ""
    screen["fields"][1]["label"] = "x" * (LABEL_LIMITS["quantity"] + 1)
    screen["fields"].append({"kind": "choice", "label": "Salsa", "required": True, "options": []})
    draft["screens"].append({"title": "Entrega", "fields": [{"kind": "name", "label": " "}]})
    places = [(p.screen, p.field) for p in validate_draft(draft)]
    assert places == [(0, None), (0, 1), (0, 5), (1, 0)]


@pytest.mark.parametrize(
    "draft",
    [
        None,
        {},
        {"screens": []},
        {"screens": [None]},
        {"screens": [{"title": "a", "fields": [None]}]},
        {"screens": [{"title": "a", "fields": [{"kind": ["product"]}]}]},
        {"screens": [{"title": "a", "fields": [{"kind": "name", "label": "a", "required": True}]}]},
    ],
)
def test_a_broken_draft_is_a_problem_never_a_crash(draft: Any) -> None:
    assert validate_draft(draft)


def test_an_empty_step_is_said_with_the_other_problems() -> None:
    draft = copy.deepcopy(DEFAULT)
    draft["screens"] += [{"title": "Entrega", "fields": []}, {"title": "", "fields": []}]
    places = [(p.screen, p.field) for p in validate_draft(draft)]
    assert places == [(1, None), (2, None), (2, None)]


def test_rules_between_fields_are_checked_last() -> None:
    draft = copy.deepcopy(DEFAULT)
    draft["screens"][0]["fields"].append(dict(draft["screens"][0]["fields"][0]))
    (problem,) = validate_draft(draft)
    assert (problem.screen, problem.field) == (0, 5)


def test_only_the_exact_request_carries_a_code() -> None:
    code = new_code()
    assert requested_code(f" {request_text(code)}\n") == code
    assert new_code() != code
    for message in (None, "", code, f"hola {request_text(code)}", request_text(code[:-1])):
        assert requested_code(message) is None
