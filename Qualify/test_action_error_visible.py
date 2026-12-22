"""m-25381945: a failed action on «Revisar publicación» brings its reason into sight and takes
the keyboard there; success and page load move nothing."""

from __future__ import annotations

import ast
from pathlib import Path
from uuid import uuid4

import pytest
from qualify_api.creative.image_pipeline.text_edit import ApprovalUnseen

from . import creative_pages
from . import creative_state as state_module
from .creative_state import ACTION_ERROR_ID, CreativeState, _show_action_error
from .test_creative_state import _DRAFT_UUID, _approvable_state
from .test_piece_ad_destination import _login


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
    monkeypatch.setattr(CreativeState, "_apply_detail", lambda self, vm: None)
    events = await _approve(state)
    assert events and state.action_error == ""
    assert not _shown(events)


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


def test_the_callout_can_be_focused_and_is_announced() -> None:
    rendered = str(creative_pages.draft_detail_index())
    assert ACTION_ERROR_ID in rendered
    start = rendered.index(f'id:"{ACTION_ERROR_ID}"')
    callout = rendered[start - 200 : start + 200]
    assert 'role:"alert"' in callout and "tabIndex:-1" in callout
