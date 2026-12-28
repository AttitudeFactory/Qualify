"""m-25381945: a failed action on «Revisar publicación» brings its reason into sight and takes
the keyboard there; success and page load move nothing."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import reflex as rx
from pydantic import BaseModel
from qualify_api.creative.clip_avatar import ClipAvatarRefused
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.image_pipeline.text_edit import ApprovalUnseen
from qualify_api.creative.versions import VersionRefused
from reflex.istate.manager.memory import StateManagerMemory
from reflex_base.event.context import EventContext
from reflex_base.event.processor import base_state_processor

from . import creative_pages
from . import creative_state as state_module
from .creative_state import (
    ACTION_ERROR_ID,
    CreativeState,
    _show_action_error,
    _shows_action_error,
)
from .test_creative_state import _DRAFT_UUID, _approvable_state
from .test_piece_ad_destination import _login, _Proxy

#: Found on the class, so a newly wrapped handler is exercised without editing this file.
_WRAPPED = sorted(
    name
    for name, handler in CreativeState.event_handlers.items()
    if hasattr(handler.fn, "__wrapped__")  # `_shows_action_error` uses `functools.wraps`
)
_SAMPLES = {str: "", bool: True, int: 0}


async def _as_reflex_calls_it(monkeypatch, handler, state, payload: dict) -> list:
    """Reflex's own `process_event` (`fn(state, **payload)`), collecting what it chains."""
    chained: list = []

    async def chain(events, **_kwargs) -> None:
        if events is not None:
            chained.extend(events if isinstance(events, list) else [events])

    monkeypatch.setattr(base_state_processor, "chain_updates", chain)
    # Reflex runs every handler inside the context of its event.
    event = EventContext(
        token="", state_manager=StateManagerMemory(), enqueue_impl=AsyncMock(), emit_delta_impl=None
    )
    reset = EventContext.set(event)
    try:
        await base_state_processor.process_event(handler, payload, state, None)
    finally:
        EventContext.reset(reset)
    return chained


@pytest.mark.parametrize("name", _WRAPPED)
async def test_reflex_can_call_every_wrapped_handler_by_keyword(monkeypatch, name) -> None:
    state = _approvable_state(monkeypatch)
    state.gen_draft_id = str(_DRAFT_UUID)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: _DRAFT_UUID)

    async def session(self):
        return None  # signed out: every handler ends before touching a database

    monkeypatch.setattr(CreativeState, "_session_ids", session)
    _login(monkeypatch, (uuid4(), uuid4(), uuid4()))
    handler = CreativeState.event_handlers[name]
    params = list(inspect.signature(handler.fn).parameters.values())[1:]
    assert all(p.annotation != inspect.Parameter.empty for p in params)
    hints = handler._type_hints
    payload = {p.name: _SAMPLES[hints[p.name]] for p in params}
    events = await _as_reflex_calls_it(monkeypatch, handler, _Proxy(state), payload)
    assert _shown(events) == bool(state.action_error)


def test_every_wrapped_handler_is_found() -> None:
    assert {"reject_current", "view_version", "cancel_queue", "save_edit"} <= set(_WRAPPED)


@pytest.mark.parametrize("generator", [False, True])
async def test_the_wrapper_keeps_arguments_and_defaults(generator: bool) -> None:
    seen: list = []

    class State:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args) -> None:
            return None

    async def single(self, first: str, second: int = 7) -> None:
        seen.append((first, second))

    async def stream(self, first: str, second: int = 7):
        seen.append((first, second))
        yield rx.toast.success("ok")

    handler = stream if generator else single
    wrapped = _shows_action_error(handler)
    assert inspect.signature(wrapped) == inspect.signature(handler)
    for kwargs in ({"first": "a"}, {"first": "b", "second": 2}):
        if generator:
            assert len([event async for event in wrapped(State(), **kwargs)]) == 1
        else:
            assert await wrapped(State(), **kwargs) is None
    assert seen == [("a", 7), ("b", 2)]


def test_the_focus_retries_and_leaves_a_field_alone() -> None:
    script = _scripts(_show_action_error())[0]
    assert "setTimeout(focus, 60); setTimeout(focus, 600)" in script
    assert "done = true" in script and "input, textarea, select, [contenteditable]" in script


def _approving(monkeypatch: pytest.MonkeyPatch, approve) -> CreativeState:
    state = _approvable_state(monkeypatch)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: _DRAFT_UUID)

    async def reload(self) -> None:
        pass

    monkeypatch.setattr(CreativeState, "_reload_detail", reload)
    monkeypatch.setattr(state_module, "approve_draft", approve)
    return state


async def _approve(state: CreativeState) -> list:
    return [event async for event in CreativeState.approve_selected.fn(state)]


def _scripts(events: list | None) -> list[str]:
    """The JavaScript of each `call_script` event (other events left out)."""
    return [
        str(value._var_value)
        for event in events or []
        for name, value in getattr(event, "args", ())
        if str(name) == "javascript_code"
    ]


def _shown(events: list | None) -> bool:
    return any(ACTION_ERROR_ID in script for script in _scripts(events))


async def test_a_failure_shows_the_reason_and_again_when_it_repeats(monkeypatch) -> None:
    def approve(*args):
        raise ApprovalUnseen("Cambió la imagen.")

    state = _approving(monkeypatch, approve)
    for _ in range(2):  # the same text the second time
        events = await _approve(state)
        assert _scripts(events) == _scripts(_show_action_error())
        assert _shown(events)
    assert state.action_error == "Cambió la imagen."


async def test_success_moves_nothing(monkeypatch) -> None:
    async def ready(self, tenant_id, draft_id):
        return True, ""

    state = _approving(monkeypatch, lambda *args: _approvable_state(monkeypatch).draft)
    monkeypatch.setattr(CreativeState, "_schedule_readiness", ready)
    monkeypatch.setattr(CreativeState, "_apply_detail", lambda self, vm: True)
    events = await _approve(state)
    assert events and state.action_error == ""
    assert not _shown(events)


async def test_approving_a_and_moving_to_b_only_recounts(monkeypatch) -> None:
    """m-25434909: no card, no toast (it would read as B's), just the menu's count."""

    async def ready(self, tenant_id, draft_id):
        return True, ""

    state = _approving(monkeypatch, lambda *args: _approvable_state(monkeypatch).draft)
    monkeypatch.setattr(CreativeState, "_schedule_readiness", ready)
    state.detail_for = uuid4().hex  # B's page read its own
    shown = state.draft
    events = await _approve(state)
    assert [e.fn.__qualname__ for e in events] == [
        state_module.PendingState.refresh_now.fn.__qualname__
    ]
    assert not state.just_approved and state.action_error == ""
    assert state.draft.status == shown.status


async def test_a_handler_without_events_returns_the_scroll_on_failure(monkeypatch) -> None:
    state = _approvable_state(monkeypatch)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: _DRAFT_UUID)

    async def session(self):
        return None

    monkeypatch.setattr(CreativeState, "_session_ids", session)
    _login(monkeypatch, (uuid4(), uuid4(), uuid4()))
    assert _shown(await CreativeState.save_edit.fn(state))


async def test_loading_the_page_never_moves_it(monkeypatch) -> None:
    state = _approvable_state(monkeypatch)
    state.action_error = "De antes."
    _login(monkeypatch, (uuid4(), uuid4(), uuid4()))
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: None)
    events = [event async for event in CreativeState.load_draft.fn(state)]
    assert not _shown(events)


def test_every_handler_that_writes_the_reason_shows_it() -> None:
    tree = ast.parse(Path(state_module.__file__).read_text(encoding="utf-8"))
    state = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CreativeState")
    writers = {
        method.name
        for method in state.body
        if isinstance(method, ast.AsyncFunctionDef | ast.FunctionDef)
        for node in ast.walk(method)
        if isinstance(node, ast.Assign)
        and any(getattr(t, "attr", "") == "action_error" for t in node.targets)
        and not (isinstance(node.value, ast.Constant) and node.value.value == "")
    }
    shown = {
        method.name
        for method in state.body
        if isinstance(method, ast.AsyncFunctionDef)
        and any(getattr(d, "id", "") == "_shows_action_error" for d in method.decorator_list)
    }
    # `_finish_gallery` is the helper of the two «Crear las que faltan» handlers
    assert writers - {"_finish_gallery"} <= shown
    assert {"finish_gallery_generated", "finish_gallery_current"} <= shown


def test_the_callout_takes_focus_and_is_announced() -> None:
    rendered = str(creative_pages.draft_detail_index())
    assert ACTION_ERROR_ID in rendered
    start = rendered.index(f'id:"{ACTION_ERROR_ID}"')
    callout = rendered[start - 200 : start + 200]
    assert "tabIndex:-1" in callout
    own = str(
        creative_pages.callout(
            CreativeState.action_error, "error", id=ACTION_ERROR_ID, tab_index=-1
        )
    )
    # announced even when the focus stays in a field
    assert own in rendered and 'role:"alert"' in own


class _Number(BaseModel):
    value: int


def _raising(error: Exception):
    def raise_it(*args, **kwargs):
        raise error

    return raise_it


def _technical() -> ValueError:
    try:
        _Number(value="not a number")
    except ValueError as exc:
        return exc
    raise AssertionError("pydantic accepted it")


async def _call(monkeypatch, state, name: str, payload: dict) -> str:
    _login(monkeypatch, (uuid4(), uuid4(), uuid4()))
    events = await _as_reflex_calls_it(
        monkeypatch, CreativeState.event_handlers[name], _Proxy(state), payload
    )
    assert _shown(events)
    return state.action_error


@pytest.mark.parametrize(
    ("error", "says"),
    [
        (
            ClipAvatarRefused("clip_children_changed", "Tu video cambió."),
            "Tu video cambió.",
        ),
        (ClipAvatarRefused("x", "En español.", raw="english detail"), "En español."),
        (VersionRefused("Esta versión no está disponible."), "Esta versión no está disponible."),
        (_technical(), state_module._DB_ERROR),
        (ValueError("a POST needs a title"), state_module._DB_ERROR),
        (InvalidTransition("no transition from 'published'"), state_module._NOT_APPROVABLE),
    ],
)
async def test_approving_never_shows_a_technical_text(monkeypatch, error, says) -> None:
    state = _approving(monkeypatch, _raising(error))
    assert await _call(monkeypatch, state, "approve_selected", {}) == says


@pytest.mark.parametrize(
    ("error", "says"),
    [
        (VersionRefused("Esta versión no está disponible."), "Esta versión no está disponible."),
        (_technical(), state_module._DB_ERROR),
    ],
)
async def test_viewing_a_version_never_shows_a_technical_text(monkeypatch, error, says) -> None:
    state = _approvable_state(monkeypatch)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: _DRAFT_UUID)
    monkeypatch.setattr(state_module, "preview_draft_version", _raising(error))
    payload = {"requested_version_id": str(uuid4())}
    assert await _call(monkeypatch, state, "view_version", payload) == says
