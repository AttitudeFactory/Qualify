"""m-25205601 (Deivid, 2026-12-19): with the generation queue off (`QUALIFY_CREATIVE_DISPATCHER`
`inline`, the default, or a malformed value) every action that charges or rebuilds a made Clip
would run in a thread of the screen's process. Each is refused with `queue_off` before any lock,
write, charge or dispatch; with the queue on nothing changes (the existing suites run with it on).

Offline only: the database is a set of dicts, no vendor is called."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest
from qualify_creative.schemas import SourceSegment

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative.queue_dispatch import QUEUE_OFF_TEXT, SWITCH

from .test_clip_ai_part_actions import _actions, _fail, _made_clip, _Snapshot
from .test_clip_ai_parts import (
    World,
    _at,
    _block,
    _clip,
    _entry,
    _own,
    _switches,
    _world,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    queue_on,
)
from .test_clip_avatar import BOTH_ON
from .test_content_service import BRAND_ID, TENANT_ID, USER_ID

__all__ = [  # fixtures used by name, or autouse
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]


def _each_action(world: World, clip: UUID, part: UUID) -> dict[str, Callable[[], Any]]:
    from qualify_creative.schemas import VideoPartPlan

    actions = _actions(world)
    ids = {"tenant_id": TENANT_ID, "user_id": USER_ID, "clip_id": clip}
    return {
        "add_part": lambda: actions.add_part(
            **ids,
            entry=VideoPartPlan(mode="reference", seconds=5, description="Una arepa servida"),
            position=0,
        ),
        "retry_part": lambda: actions.retry_part(**ids, part_id=part),
        "make_part_new": lambda: actions.make_part_new(**ids, part_id=part),
        "change_part_mode": lambda: actions.change_part_mode(**ids, part_id=part, mode="extend"),
        "redo_part": lambda: actions.redo_part(**ids, part_id=part),
        "trim_part": lambda: actions.trim_part(**ids, part_id=part, start_s=0.0, end_s=2.0),
        "remove_part": lambda: actions.remove_part(**ids, part_id=part),
        "rearrange": lambda: actions.rearrange(
            **ids,
            segments=[SourceSegment(key=f"uploads/{TENANT_ID}/a.mp4", start_s=0, end_s=2, speed=1)],
        ),
        "retry_block": lambda: actions.retry_block(**ids, block_id=part),
    }


#: the actions that wait for a FAILED part; the rest work on a part that was made
_ON_A_FAILED_PART = {"retry_part", "make_part_new", "change_part_mode", "redo_part", "remove_part"}
_NAMES = [
    "add_part",
    "retry_part",
    "make_part_new",
    "change_part_mode",
    "redo_part",
    "trim_part",
    "remove_part",
    "rearrange",
    "retry_block",
]


def _ready(name: str) -> tuple[World, Callable[[], Any]]:
    world = _world()
    made, _keys = _made_clip(world)
    part = made.part_ids[0]
    if name in _ON_A_FAILED_PART:
        _fail(world, part)
    return world, _each_action(world, made.clip_id, part)[name]


@pytest.mark.parametrize("value", ["inline", "", "nope"])
@pytest.mark.parametrize("name", _NAMES)
def test_every_action_on_a_made_clip_refuses_without_the_queue(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    world, call = _ready(name)
    monkeypatch.setenv(SWITCH, value)
    snap = _Snapshot(world)
    with pytest.raises(ca.ClipAvatarRefused) as refused:
        call()
    assert refused.value.code == "queue_off"
    assert refused.value.owner_message == QUEUE_OFF_TEXT
    assert snap.same(world), "a refusal writes, charges and dispatches nothing"


@pytest.mark.parametrize("name", _NAMES)
def test_with_the_queue_on_the_action_is_not_refused_for_it(name: str) -> None:
    world, call = _ready(name)
    try:
        call()
    except ca.ClipAvatarRefused as refused:
        assert refused.code != "queue_off"
    except Exception:  # noqa: BLE001 - any other answer is the action's own business
        pass


# ---------------------------------------------------------------------------
# «Crear» with avatars: the two paths that were not covered (mixed, avatars only)

_SWITCH_VALUES = ["inline", "", "inlne"]  # the default, empty, and a misspelling: all fail closed


def _created_nothing(world: World, before: Any) -> None:
    assert world.repo.drafts == {} and world.repo.briefs == {}
    assert world.ledger is not None and world.ledger.rows == {}
    assert world.ledger.balance(tenant_id=TENANT_ID, brand_id=BRAND_ID) == before
    assert world.dispatcher.calls == []


def _mixed_create(world: World) -> Any:
    return world.service.create_clip_with_ai_parts(
        tenant_id=TENANT_ID,
        brand_id=BRAND_ID,
        user_id=USER_ID,
        brief=_clip((_own(4.0), _block(0, 5)), (_entry(5),)),
        avatar_blocks=(_at(0),),
    )


def _avatars_only_create(world: World) -> Any:
    return world.service.create_clip_with_blocks(
        tenant_id=TENANT_ID,
        brand_id=BRAND_ID,
        user_id=USER_ID,
        brief=_clip((_own(4.0),), ()),
        blocks=(_at(0),),
    )


@pytest.mark.parametrize("value", _SWITCH_VALUES)
def test_create_with_ai_parts_and_avatars_refuses_without_the_queue(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    world = _world(env=BOTH_ON)
    assert world.ledger is not None
    before = world.ledger.balance(tenant_id=TENANT_ID, brand_id=BRAND_ID)
    monkeypatch.setenv(SWITCH, value)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _mixed_create(world)
    assert refused.value.code == cap.QUEUE_OFF_CODE == "queue_off"
    assert refused.value.owner_message == QUEUE_OFF_TEXT
    _created_nothing(world, before)


@pytest.mark.parametrize("value", _SWITCH_VALUES)
def test_create_with_avatars_only_refuses_without_the_queue(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """Like every other path: `queue_off` with the server's words, first of all (it used to
    answer `RecipeRefused` with `local_unavailable`, from `new_draft_inputs`)."""
    world = _world(env=BOTH_ON)
    assert world.ledger is not None
    before = world.ledger.balance(tenant_id=TENANT_ID, brand_id=BRAND_ID)
    monkeypatch.setenv(SWITCH, value)
    with pytest.raises(ca.ClipAvatarRefused) as refused:
        _avatars_only_create(world)
    assert refused.value.code == "queue_off"
    assert refused.value.owner_message == QUEUE_OFF_TEXT
    _created_nothing(world, before)


@pytest.mark.parametrize("value", _SWITCH_VALUES)
def test_create_with_avatars_only_refuses_before_reading_anything(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """The queue check comes before every read: not even a brief that would be refused for
    another reason (an empty list of avatars) gets past it."""
    world = _world(env=BOTH_ON)
    monkeypatch.setenv(SWITCH, value)
    with pytest.raises(ca.ClipAvatarRefused) as refused:
        world.service.create_clip_with_blocks(
            tenant_id=TENANT_ID,
            brand_id=BRAND_ID,
            user_id=USER_ID,
            brief=_clip((_own(4.0),), ()),
            blocks=(),
        )
    assert refused.value.code == "queue_off"


def test_create_with_avatars_and_the_queue_on_does_create() -> None:
    """The control: the same two calls, queue on, write and charge."""
    mixed = _world(env=BOTH_ON)
    assert _mixed_create(mixed).clip_id in mixed.repo.drafts
    assert mixed.ledger is not None and mixed.ledger.rows
    alone = _world(env=BOTH_ON)
    assert _avatars_only_create(alone).clip_id in alone.repo.drafts
    assert alone.ledger is not None and alone.ledger.rows
