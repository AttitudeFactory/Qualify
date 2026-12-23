"""m-25026640 / m-25389771: what «Quitar» says on a waiting Clip, against the real
`ClipAiPartActions` over the backend suite's memory world — not a double of its answers.

The waking of a part that only waits is the queue's (Postgres): here it is seen that the
server asks for it; `test_clip_ai_part_remove_follower_db.py` proves it happens."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative.fsm import DRAFTING, FAILED
from qualify_api.creative.part_actions import PartChangeRefused
from qualify_api.creative.part_extend import EXTEND_SWITCH
from qualify_api.creative.video_pipeline.ai_parts import CLIP_EXTEND_OWN_VIDEO_SWITCH

from packages.api.tests.test_clip_ai_part_actions import (
    _actions,
    _fail,
    _split_clip,
    _split_cuts_checked,
)
from packages.api.tests.test_clip_ai_parts import (
    World,
    _block,
    _brief_of,
    _clip,
    _create,
    _entry,
    _made,
    _own,
    _switches,
    _world,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    queue_on,
)
from packages.api.tests.test_content_service import TENANT_ID, USER_ID

from . import clip_parts_wait_vm as vm
from . import creative_provider

__all__ = [  # fixtures used by name, or autouse
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]


@pytest.fixture
def woken(monkeypatch: pytest.MonkeyPatch) -> list[UUID]:
    """The parts whose preparation run the server takes back to wake them."""
    taken: list[UUID] = []
    monkeypatch.setattr(
        act.ClipAiPartActions, "_take_run", lambda _self, _t, row: taken.append(row.id)
    )
    return taken


def _screen(monkeypatch: pytest.MonkeyPatch, world: World, clip_id: UUID) -> list[vm.PartRow]:
    """The list the waiting Clip shows, read as the app reads it."""
    patches: dict[str, Any] = {
        "_plain_repository": lambda: world.repo,
        "_plain_parts": lambda: world.store,
        "clip_ai_part_reader": lambda t, c, *_: _actions(world).parts_view(tenant_id=t, clip_id=c),
        "_part_briefs": lambda _t, _c, rows: {
            r.id: _brief_of(world, r.id) for r in rows if not r.removed
        },
        "_mode_options": lambda *_: (),
        "draft_queue": lambda *_: SimpleNamespace(queued=False),
        "_previews_left": lambda *_: None,
        "_business_time": lambda _t, when: when,
        "_avatar_pending": lambda *_: False,
    }
    for name, value in patches.items():
        monkeypatch.setattr(creative_provider, name, value)
    read = creative_provider.clip_parts_wait_read(TENANT_ID, clip_id)
    assert read is not None
    return vm.rows(read.parts)


def _chain(monkeypatch: pytest.MonkeyPatch) -> tuple[World, UUID, UUID, UUID]:
    """A waiting Clip whose first part failed and whose second continues it."""
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    _split_cuts_checked(monkeypatch)
    world = _world()
    made = _create(world, _split_clip())
    first, follower = made.part_ids
    _fail(world, first)
    return world, made.clip_id, first, follower


def _charges(world: World) -> dict[Any, str]:
    assert world.ledger is not None
    return {key: row.status for key, row in world.ledger.rows.items()}


def _remove(world: World, clip_id: UUID, part_id: UUID) -> None:
    assert _actions(world).remove_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=clip_id, part_id=part_id
    )


def _mode_of(world: World, part_id: UUID) -> str:
    part = _brief_of(world, part_id).media.part
    assert part is not None
    return part.mode


def test_the_next_part_waiting_is_made_on_its_own_for_free(
    monkeypatch: pytest.MonkeyPatch, woken: list[UUID]
) -> None:
    world, clip_id, first, follower = _chain(monkeypatch)
    row, held = _screen(monkeypatch, world, clip_id)
    assert row.remove_confirm == vm.REMOVE_CONFIRM_WAITING.format(n=1, next=2)
    assert row.removed_says == vm.REMOVED_NEXT_TEXT.format(n=1) and row.remove_note == ""
    assert held.state == vm.HELD
    charges, calls = _charges(world), len(world.dispatcher.calls)

    _remove(world, clip_id, first)

    assert woken == [follower] and _mode_of(world, follower) == "reference"
    assert world.repo.drafts[follower].status == DRAFTING
    assert _charges(world) == charges and world.dispatcher.calls[calls:] == []
    (left,) = _screen(monkeypatch, world, clip_id)
    assert left.state == vm.CREATING and left.buttons == []  # nothing for the owner to do


def test_the_next_part_failed_too_is_made_apart_with_one_preview(
    monkeypatch: pytest.MonkeyPatch, woken: list[UUID]
) -> None:
    world, clip_id, first, follower = _chain(monkeypatch)
    _fail(world, follower, reason="part_failed")
    row, _ = _screen(monkeypatch, world, clip_id)
    assert row.remove_confirm == vm.REMOVE_CONFIRM_FAILED.format(n=1, next=2)
    assert row.removed_says == vm.REMOVED_TEXT.format(n=1)
    charges = _charges(world)

    _remove(world, clip_id, first)

    assert woken == [] and _mode_of(world, follower) == "reference"
    assert world.repo.drafts[follower].status == FAILED and _charges(world) == charges
    (left,) = _screen(monkeypatch, world, clip_id)
    assert any(button.spends for button in left.buttons)
    _actions(world).retry_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=clip_id, part_id=follower
    )
    assert sum(s == "charged" for s in _charges(world).values()) == 1 + sum(
        s == "charged" for s in charges.values()
    )


def test_the_next_part_already_made_asks_nothing(
    monkeypatch: pytest.MonkeyPatch, woken: list[UUID]
) -> None:
    world, clip_id, first, follower = _chain(monkeypatch)
    _made(world, follower)
    row, _ = _screen(monkeypatch, world, clip_id)
    assert row.remove_confirm == "" and row.remove_note == ""
    assert row.removed_says == vm.REMOVED_TEXT.format(n=1)
    charges = _charges(world)

    _remove(world, clip_id, first)

    assert woken == [] and _charges(world) == charges


def test_the_next_part_that_continues_the_owners_video_asks_nothing(
    monkeypatch: pytest.MonkeyPatch, woken: list[UUID]
) -> None:
    monkeypatch.setenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, "on")
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    world = _world()
    brief = _clip(
        (_block(0), _own(4.0, transition_in=None), _block(1)),
        (_entry(), _entry(mode="extend")),
    )
    made = _create(world, brief)
    first, follower = made.part_ids
    _fail(world, first)
    row, _ = _screen(monkeypatch, world, made.clip_id)
    assert row.remove_confirm == "" and row.remove_note == ""
    assert row.removed_says == vm.REMOVED_TEXT.format(n=1)
    charges = _charges(world)

    _remove(world, made.clip_id, first)

    assert woken == [] and _mode_of(world, follower) == "extend"
    assert _charges(world) == charges


def test_the_next_part_already_asked_of_the_vendor_leaves_no_remove(
    monkeypatch: pytest.MonkeyPatch, woken: list[UUID]
) -> None:
    world, clip_id, first, follower = _chain(monkeypatch)
    world.store.asked.add(follower)
    row, _ = _screen(monkeypatch, world, clip_id)
    assert row.remove_note == vm.NO_REMOVE.format(next=2) and row.remove_confirm == ""
    assert "Quitar" not in [button.label for button in row.buttons]
    with pytest.raises(PartChangeRefused):
        _remove(world, clip_id, first)
    assert woken == []
