"""m-25367033: what the detail shows and says when the poll of a piece lands.

The page was read while the piece was `drafting`, so what approving it uses is read again;
and a new version that did not come out leaves the previous one `generated` with its note,
which is a failure to announce, not a new version ready."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX

from . import creative_state as creative_state_module
from .creative_state import CreativeState
from .test_draft_detail_parts import PARENT, _creative, _drain, _parent


async def _land(
    monkeypatch: pytest.MonkeyPatch, *, failure_detail: str = ""
) -> tuple[CreativeState, list[Any], list[str]]:
    """The piece on screen, polled once: it comes back `generated`."""
    state = _creative(monkeypatch, PARENT)
    state._polling_draft_id = str(PARENT)
    said: list[str] = []
    monkeypatch.setattr(creative_state_module, "_POLL_DELAYS", (0.0,))
    monkeypatch.setattr(
        creative_state_module,
        "draft_detail",
        lambda tenant, draft: replace(_parent("generated"), failure_detail=failure_detail),
    )

    def quote(tenant: UUID, draft: UUID) -> tuple[int, int, int, str]:
        return 11, 40, 40, "1 de enero"

    monkeypatch.setattr(creative_state_module, "approval_videos", quote)
    monkeypatch.setattr(
        creative_state_module,
        "_generation_done_events",
        lambda outcome, source="generator", says="", **kwargs: said.append(outcome + says) or [],
    )
    events = await _drain(CreativeState.poll_draft.fn(state))
    return state, events, said


async def test_what_approving_uses_is_read_again_when_the_piece_lands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, _, said = await _land(monkeypatch)
    assert state.approve_videos_text != "" and "11" in state.approve_videos_text
    assert said == ["ready"]


async def test_a_new_version_that_did_not_come_out_is_not_announced_as_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    note = f"{KEPT_PREVIOUS_PREFIX} algo falló. Se mantiene la versión anterior."
    _, _, said = await _land(monkeypatch, failure_detail=note)
    assert said == ["failed"]


@pytest.mark.parametrize(
    ("path", "said_above"),
    [
        (f"/drafts/{PARENT}", True),
        (f"/drafts/{PARENT}/", True),
        (f"/drafts/{UUID(int=999)}", False),  # another publication's page
        (f"/drafts/{PARENT}/promote", False),
        ("/drafts", False),
        ("/create", False),
    ],
)
async def test_the_failed_notice_points_up_only_on_that_publications_page(
    monkeypatch: pytest.MonkeyPatch, path: str, said_above: bool
) -> None:
    note = f"{KEPT_PREVIOUS_PREFIX} algo falló. Se mantiene la versión anterior."
    router = SimpleNamespace(url=SimpleNamespace(path=path, query_parameters={}))
    monkeypatch.setattr(CreativeState, "router", router, raising=False)
    said = await _land_toasts(monkeypatch, failure_detail=note)
    above = "Arriba te contamos qué pasó"
    assert (above in said) is said_above
    assert ("El detalle está en Por aprobar" in said) is not said_above


async def test_leaving_the_page_while_the_piece_lands_keeps_naming_the_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    note = f"{KEPT_PREVIOUS_PREFIX} algo falló. Se mantiene la versión anterior."
    url = SimpleNamespace(path=f"/drafts/{PARENT}", query_parameters={})
    monkeypatch.setattr(CreativeState, "router", SimpleNamespace(url=url), raising=False)

    def leave(*args: Any) -> None:  # one of the reads awaited after the piece landed
        url.path = "/drafts"

    said = await _land_toasts(monkeypatch, failure_detail=note, while_reading=leave)
    assert url.path == "/drafts"
    assert "El detalle está en Por aprobar" in said


_OLDER = f"/drafts/{PARENT}"


@pytest.mark.parametrize(
    ("path", "query", "older", "failed", "quiet"),
    [
        (_OLDER, {}, False, False, True),
        (_OLDER, {}, False, True, False),  # why it failed is never only for a screen reader
        (_OLDER, {"editar": "video"}, False, False, False),  # the editor covers the page
        (_OLDER, {}, True, False, False),  # he looks at an older version
        ("/drafts", {}, False, False, False),
        (f"/drafts/{UUID(int=999)}", {}, False, False, False),
    ],
)
async def test_a_save_of_editar_video_ends_quietly_only_on_the_page_that_shows_it(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    query: dict[str, str],
    older: bool,
    failed: bool,
    quiet: bool,
) -> None:
    async def saved_there(_self: CreativeState, _clip: str) -> bool:
        return True

    url = SimpleNamespace(path=path, query_parameters=query)
    monkeypatch.setattr(CreativeState, "router", SimpleNamespace(url=url), raising=False)
    monkeypatch.setattr(CreativeState, "_saved_in_editor", saved_there)
    note = f"{KEPT_PREVIOUS_PREFIX} algo falló. Se mantiene la versión anterior."
    said = await _land_toasts(
        monkeypatch, failure_detail=note if failed else "", kind="clip", older=older
    )
    assert ("say_landed" in said, "toast" in said) == (quiet, not quiet)


async def _land_toasts(
    monkeypatch: pytest.MonkeyPatch,
    *,
    failure_detail: str,
    kind: str = "",
    older: bool = False,
    while_reading: Callable[..., None] | None = None,
) -> str:
    """The text of the toast the poll raises when the piece lands (not the browser's)."""
    real = creative_state_module._generation_done_events
    toasts: list[str] = []

    def done(*args: Any, **kwargs: Any) -> list[Any]:
        toasts.append(str(real(*args, **kwargs)[0]))
        return []

    state = _creative(monkeypatch, PARENT)
    state._polling_draft_id = str(PARENT)
    made = replace(_parent("generated"), failure_detail=failure_detail)
    if kind:
        made = replace(made, kind=kind)
        state.draft = replace(made, viewing_previous_version=older)
    monkeypatch.setattr(creative_state_module, "_POLL_DELAYS", (0.0,))
    monkeypatch.setattr(creative_state_module, "draft_detail", lambda tenant, draft: made)
    monkeypatch.setattr(creative_state_module, "_generation_done_events", done)
    if while_reading is not None:
        monkeypatch.setattr(creative_state_module, "approval_videos", while_reading)
    await _drain(CreativeState.poll_draft.fn(state))
    return toasts[0]
