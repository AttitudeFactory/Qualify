"""m-25367033: which AI parts of a made Clip «Recortar partes» offers and how it numbers them —
by where each really plays in the video (`ClipAiPartRead.places`). Offline."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative import clip_ai_parts, service
from qualify_api.creative.fsm import GENERATED
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import clip_made_edit_state as made
from . import creative_provider as provider
from .creative_provider import ClipAiPartRead

_TENANT, _CLIP = UUID(int=1), UUID(int=2)


def _read(n: int, places: tuple[int, ...], state: str = "to_review") -> ClipAiPartRead:
    return ClipAiPartRead(str(UUID(int=n)), n, state, 6.0, 0.0, 5.0, places)


def _offered(*reads: ClipAiPartRead) -> list[tuple[int, int]]:
    """`(part, number)` of what is offered, in order."""
    return [(UUID(p["id"]).int, p["n"]) for p in made._entries(reads)]


def test_parts_are_numbered_as_they_play_not_by_slot() -> None:
    assert _offered(_read(1, (3,)), _read(2, (0,))) == [(2, 1), (1, 2)]


def test_a_part_not_in_the_video_or_split_is_not_offered() -> None:
    assert _offered(_read(1, ()), _read(2, (0, 2))) == []


def test_parts_not_offered_still_count_as_in_the_editor() -> None:
    reads = (_read(1, (0,), "failed"), _read(2, (1, 3)), _read(3, (4,)))
    assert _offered(*reads) == [(3, 4)]  # blocks 1, 2 and 3 of the track come before it


def test_the_read_says_where_each_part_plays(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    rows = [SimpleNamespace(id=UUID(int=n), slot=n) for n in (0, 1, 2)]
    keys = {0: "a.mp4", 1: "b.mp4", 2: "gone.mp4"}

    class Store:
        def parts_of(self, **_: Any) -> list[Any]:
            return rows

        def part_video(self, *, tenant_id: UUID, part_id: UUID) -> Any:
            params = {"part": {"seconds": 5, "made_seconds": 6.0, "generation_seconds": 6}}
            return SimpleNamespace(object_key=keys[part_id.int], params=params)

    segment = lambda kind, key: SimpleNamespace(kind=kind, key=key)  # noqa: E731
    brief = SimpleNamespace(
        media=SimpleNamespace(
            segments=[
                segment("video", "b.mp4"),
                segment("video", "own.mp4"),
                segment("video", "a.mp4"),
                segment("video", "b.mp4"),
            ]
        )
    )
    clip = SimpleNamespace(status=GENERATED, parent_draft_id=None, brief_id=UUID(int=8))

    @contextlib.contextmanager
    def session(_tenant: UUID) -> Iterator[Any]:
        yield SimpleNamespace(get=lambda _model, _id: clip)

    repo = SimpleNamespace(get_brief=lambda **_: brief)
    monkeypatch.setattr(provider, "tenant_session", session)
    monkeypatch.setattr(service, "PostgresContentRepository", lambda: repo)
    monkeypatch.setattr(clip_ai_parts, "PostgresAiPartsStore", Store)
    monkeypatch.setattr(clip_ai_parts, "part_state", lambda _row: "ready")

    reads = provider.clip_ai_parts_read(_TENANT, _CLIP)
    assert [r.places for r in reads] == [(2,), (0, 3), ()]
