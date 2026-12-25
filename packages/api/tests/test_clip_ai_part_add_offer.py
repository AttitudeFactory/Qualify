"""m-25142982: `ClipAiPartActions.add_part_offer`, the one rule of «Agregar → Parte con IA»
— whether it is offered, why it is off (in `add_part`'s own words) and whether the new part
takes its files from the Clip's reference tracks. Offline: the database is a set of dicts."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db import session as session_door

from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import parts
from qualify_api.creative.fsm import APPROVED, DRAFTING, FAILED, GENERATED, REJECTED
from qualify_api.creative.parts import PURGED_PARENT_TEXT, PartChangeRefused
from qualify_api.creative.video_pipeline.ai_parts import CLIP_AI_PARTS_SWITCH

from .test_clip_ai_part_actions import _actions, _made_clip, _Snapshot
from .test_clip_ai_part_add import _add, _plain_draft
from .test_clip_ai_part_add_references import _made_on_tracks
from .test_clip_ai_parts import (
    World,
    _brief_of,
    _clip,
    _create,
    _own,
    _switches,
    _world,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    queue_on,
)
from .test_clip_ai_parts_references_flow import _on_tracks, _ref
from .test_content_service import TENANT_ID

__all__ = [  # fixtures used by name, or autouse
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]


def _offer(world: World, clip_id: UUID, tenant_id: UUID = TENANT_ID) -> act.AddPartOffer | None:
    return _actions(world).add_part_offer(tenant_id=tenant_id, clip_id=clip_id)


def _status(world: World, clip_id: UUID, status: str) -> None:
    world.repo.drafts[clip_id] = replace(world.repo.drafts[clip_id], status=status)


def _blocks(world: World, clip_id: UUID, extra: int) -> None:
    current = _brief_of(world, clip_id)
    many = (*current.media.segments, *(_own(2.0) for _ in range(extra)))
    world.repo.briefs[world.repo.drafts[clip_id].brief_id] = current.model_copy(
        update={"media": current.media.model_copy(update={"segments": many})}
    )


def _children(world: World, clip_id: UUID, slots: tuple[int, ...]) -> None:
    for slot in slots:
        other = uuid4()
        world.repo.drafts[other] = replace(
            world.repo.drafts[clip_id], id=other, parent_draft_id=clip_id
        )
        world.repo.parents[other] = (clip_id, slot)


def _six_kept(world: World, clip_id: UUID) -> None:
    _children(world, clip_id, (3, 4, 5, 6))


def _no_place(world: World, clip_id: UUID) -> None:
    _six_kept(world, clip_id)
    last = next(d for d, (c, s) in world.repo.parents.items() if c == clip_id and s == 6)
    world.repo.removed.add(last)


def _eight_blocks(world: World, clip_id: UUID) -> None:
    _blocks(world, clip_id, 4)


def _old_can_add(world: World, clip_id: UUID) -> bool:
    """`can_add_part` as it was before `add_part_offer`, to compare."""
    actions: Any = _actions(world)
    repo = world.repo
    clip = repo.get_draft(tenant_id=TENANT_ID, draft_id=clip_id)
    if not cap_on() or clip is None or clip.parent_draft_id is not None:
        return False
    if clip.status not in (GENERATED, REJECTED):
        return False
    brief = repo.get_brief(tenant_id=TENANT_ID, brief_id=clip.brief_id)
    if brief is None or actions._add_unavailable(TENANT_ID, clip_id, brief) is not None:
        return False
    rows = actions._parts.parts_of(tenant_id=TENANT_ID, clip_id=clip_id)
    if any(r.status == DRAFTING and not r.removed for r in rows):
        return False
    out = actions._out_of_video(TENANT_ID, clip_id, brief, rows)
    places = actions._child_places(TENANT_ID, clip_id)
    return actions._place_problem(places, out) is None and len(brief.media.segments) < 8


def cap_on() -> bool:
    from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on

    return clip_ai_parts_on()


CASES = {
    "made": (lambda w, c: None, True),
    "rejected": (lambda w, c: _status(w, c, REJECTED), True),
    "approved": (lambda w, c: _status(w, c, APPROVED), False),
    "failed": (lambda w, c: _status(w, c, FAILED), False),
    "being_made": (lambda w, c: _status(w, c, DRAFTING), False),
    "six_children": (_six_kept, False),
    "no_place": (_no_place, False),
    "eight_blocks": (_eight_blocks, False),
}


@pytest.mark.parametrize("name", list(CASES))
def test_can_add_part_answers_as_it_did(name: str) -> None:
    world = _world()
    made, _ = _made_clip(world)
    change, expected = CASES[name]
    change(world, made.clip_id)
    can = _actions(world).can_add_part(tenant_id=TENANT_ID, clip_id=made.clip_id)
    assert can is expected
    assert _old_can_add(world, made.clip_id) is expected
    offer = _offer(world, made.clip_id)
    assert can is (offer is not None and not offer.reason)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_six_kept, act.ADD_MAX_PARTS_TEXT),
        (_no_place, act.NO_PLACE_LEFT_TEXT),
        (_eight_blocks, act.ADD_TOO_MANY_BLOCKS_TEXT),
    ],
)
def test_the_reason_is_what_add_part_refuses_with(change: Any, reason: str) -> None:
    world = _world()
    made, _ = _made_clip(world)
    change(world, made.clip_id)
    offer = _offer(world, made.clip_id)
    assert offer == act.AddPartOffer(clip_revision=1, reason=reason)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _add(world, made.clip_id)
    assert refused.value.owner_message == reason


def test_with_both_a_place_and_the_blocks_taken_the_place_is_told_first() -> None:
    world = _world()
    made, _ = _made_clip(world)
    _six_kept(world, made.clip_id)
    _eight_blocks(world, made.clip_id)
    offer = _offer(world, made.clip_id)
    assert offer is not None and offer.reason == act.ADD_MAX_PARTS_TEXT


@pytest.mark.parametrize(
    "name", ["approved", "failed", "being_made", "switch_off", "no_clip", "part"]
)
def test_not_offered(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    made, _ = _made_clip(world)
    clip_id = made.clip_id
    if name == "switch_off":
        monkeypatch.setenv(CLIP_AI_PARTS_SWITCH, "off")
    elif name == "no_clip":
        clip_id = uuid4()
    elif name == "part":
        clip_id = made.part_ids[0]
    else:
        _status(world, clip_id, {"approved": APPROVED, "failed": FAILED}.get(name, DRAFTING))
    snap = _Snapshot(world)
    assert _offer(world, clip_id) is None
    assert snap.same(world)


def test_not_offered_on_a_clip_waiting_for_its_first_parts() -> None:
    world = _world()
    waiting = _create(world)
    assert _offer(world, waiting.clip_id) is None


def test_another_business_gets_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """The repository answers for the asking business only (RLS): the `db` twin of this is
    in `test_clip_ai_part_add_db.py`."""
    world = _world()
    made, _ = _made_clip(world)
    read = world.repo.get_draft
    monkeypatch.setattr(
        world.repo,
        "get_draft",
        lambda *, tenant_id, draft_id: (
            read(tenant_id=tenant_id, draft_id=draft_id) if tenant_id == TENANT_ID else None
        ),
    )
    assert _offer(world, made.clip_id) is not None
    assert _offer(world, made.clip_id, uuid4()) is None


def test_a_purged_clip_is_not_offered_one(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    made, _ = _made_clip(world)
    asked: list[UUID] = []

    def purged(_session: object, clip_id: UUID) -> None:
        asked.append(clip_id)
        raise PartChangeRefused(PURGED_PARENT_TEXT)

    monkeypatch.setattr(act.ClipAiPartActions, "_is_postgres", lambda _self: True)
    monkeypatch.setattr(session_door, "tenant_session", lambda _tenant: nullcontext())
    monkeypatch.setattr(parts, "refuse_if_parent_purged", purged)
    assert _offer(world, made.clip_id) is None
    assert asked == [made.clip_id]


def test_offered_on_a_clip_without_parts_and_free() -> None:
    world = _world()
    plain = _plain_draft(world)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=plain)
    snap = _Snapshot(world)
    assert _offer(world, plain) == act.AddPartOffer(clip_revision=1)
    assert snap.same(world)


@pytest.mark.parametrize("tracks", [True, False])
def test_on_tracks_is_what_add_part_decides(tracks: bool) -> None:
    world = _world()
    if tracks:
        made = _made_on_tracks(world, _on_tracks(_clip(), _ref("photo", 4.0, 9.0, "arepa.png")))
    else:
        made, _ = _made_clip(world)
    offer = _offer(world, made.clip_id)
    assert offer is not None and offer.on_tracks is tracks


def _move(world: World, clip_id: UUID) -> None:
    """Another tab changed the Clip: one more block, one more version."""
    _blocks(world, clip_id, 1)
    clip = world.repo.drafts[clip_id]
    world.repo.drafts[clip_id] = replace(clip, revision=clip.revision + 1)


def test_a_part_asked_on_another_version_writes_charges_and_dispatches_nothing() -> None:
    world = _world()
    made, _ = _made_clip(world)
    offer = _offer(world, made.clip_id)
    assert offer is not None
    _move(world, made.clip_id)
    snap = _Snapshot(world)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _add(world, made.clip_id, position=4, expected_revision=offer.clip_revision)
    assert (refused.value.code, refused.value.owner_message) == (
        "clip_moved",
        act.CLIP_MOVED_TEXT,
    )
    assert snap.same(world)


def test_a_part_asked_on_the_version_read_goes_in_and_its_key_still_answers() -> None:
    world = _world()
    made, _ = _made_clip(world)
    offer = _offer(world, made.clip_id)
    assert offer is not None
    key = uuid4()
    asked = {"request_key": key, "expected_revision": offer.clip_revision}
    new = _add(world, made.clip_id, **asked)
    assert world.repo.drafts[made.clip_id].revision == offer.clip_revision + 1
    snap = _Snapshot(world)
    # the same tap again, after the version changed: the same part, nothing more
    assert _add(world, made.clip_id, **asked) == new
    assert snap.same(world)
