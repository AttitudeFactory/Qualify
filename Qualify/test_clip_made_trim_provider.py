"""m-25367033: `trim_clip_ai_parts`, the one call that saves several parts' trims. Offline."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.local_cap import LocalDailyCapReached
from qualify_api.creative.service import UnknownDraft

from . import creative_provider as provider

_TENANT, _USER, _CLIP = UUID(int=1), UUID(int=2), UUID(int=3)
_TRIMS = [(UUID(int=4), 0.0, 2.0), (UUID(int=5), 1.0, 3.0)]


class _Actions:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.error = error

    def trim_parts(self, **kwargs: Any) -> UUID:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return _CLIP


def _run(monkeypatch: pytest.MonkeyPatch, actions: _Actions) -> provider.TrimOutcome:
    monkeypatch.setattr(provider, "clip_ai_part_actions", lambda: actions)
    return provider.trim_clip_ai_parts(_TENANT, _USER, _CLIP, _TRIMS)


def test_all_the_parts_go_in_one_call(monkeypatch: pytest.MonkeyPatch) -> None:
    actions = _Actions()
    assert _run(monkeypatch, actions) == provider.TrimOutcome()
    assert actions.calls == [
        {"tenant_id": _TENANT, "user_id": _USER, "clip_id": _CLIP, "trims": _TRIMS}
    ]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ClipAiPartsRefused("clip_moved", "se movió"), provider.TRIM_MOVED),
        (ClipAiPartsRefused("clip_busy", "ocupado"), provider.TRIM_BUSY),
        (ClipAiPartsRefused("trim_step", "paso"), provider.TRIM_OTHER),
    ],
)
def test_a_refusal_keeps_the_servers_words(
    monkeypatch: pytest.MonkeyPatch, error: ClipAiPartsRefused, code: str
) -> None:
    outcome = _run(monkeypatch, _Actions(error))
    assert outcome == provider.TrimOutcome(error.owner_message, code)


def test_the_cap_and_unknown_texts_do_not_say_the_part_went_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capped = _run(monkeypatch, _Actions(LocalDailyCapReached(used=10, cap=10)))
    assert capped == provider.TrimOutcome(provider.TRIMS_CAP_TEXT.format(cap=10), "cap")
    unknown = _run(monkeypatch, _Actions(UnknownDraft("x")))
    assert unknown.text == provider.TRIMS_UNSAVED_TEXT
    assert "volvió" not in capped.text + unknown.text
