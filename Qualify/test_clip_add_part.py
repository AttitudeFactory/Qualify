"""m-25142982: «Agregar parte con IA» on a made Clip's detail — what the screen reads and
sends over the real `ClipAiPartActions` (in memory), and the panel's own behaviour with the
provider faked. Offline: no vendor, no database, no storage."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.creative import clip_ai_part_actions as server
from qualify_api.creative.fsm import APPROVED, DRAFTING
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from packages.api.tests.test_clip_ai_part_actions import _actions, _made_clip, _Snapshot
from packages.api.tests.test_clip_ai_part_add import _plain_draft
from packages.api.tests.test_clip_ai_part_add_references import _made_on_tracks
from packages.api.tests.test_clip_ai_parts import (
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
from packages.api.tests.test_clip_ai_parts_references_flow import _on_tracks, _ref
from packages.api.tests.test_content_service import TENANT_ID, USER_ID

from . import ai_block_vm, creative_provider
from . import clip_made_edit_state as made
from . import clip_made_edit_view as view
from . import clip_parts_wait_vm as vm
from .clip_made_edit_state import ADD_PANEL, ClipMadeEditState
from .creative_provider import ClipAddPart, ClipMadePart, ClipMadeParts, ClipPartFields
from .creative_state import CreativeState
from .pending_state import PendingState

__all__ = [  # fixtures used by name, or autouse
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]


# -- the provider over the server's own rules ------------------------------------------------


def _wire(monkeypatch: pytest.MonkeyPatch, world: World, previews: int = 10) -> None:
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: world.repo)
    monkeypatch.setattr(creative_provider, "_plain_parts", lambda: world.store)
    monkeypatch.setattr(creative_provider, "production_content_service", lambda: world.content)
    monkeypatch.setattr(creative_provider, "clip_ai_part_actions", lambda: _actions(world))
    monkeypatch.setattr(creative_provider, "_previews_left", lambda *_a: (previews, 30, ""))
    monkeypatch.setattr(creative_provider, "clip_part_photo_url", lambda _t, key: f"/r2media/{key}")


def _read(clip_id: UUID) -> ClipAddPart | None:
    return creative_provider.clip_add_part_read(TENANT_ID, clip_id)


def _send(clip_id: UUID, position: int, **over: Any) -> str:
    asked: dict[str, Any] = {
        "description": "La arepa servida en la mesa",
        "seconds": 4,
        "position": position,
        "photo_keys": None,
        "photo_roles": (),
        "request_key": uuid4(),
    }
    asked.update(over)
    return creative_provider.clip_add_part(TENANT_ID, USER_ID, clip_id, **asked)


def _with_blocks(world: World, clip_id: UUID, *extra: Any) -> None:
    current = _brief_of(world, clip_id)
    world.repo.briefs[world.repo.drafts[clip_id].brief_id] = current.model_copy(
        update={
            "media": current.media.model_copy(
                update={"segments": (*current.media.segments, *extra)}
            )
        }
    )


def test_a_clip_without_ai_parts_is_offered_one(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    plain = _plain_draft(world)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=plain)
    _wire(monkeypatch, world)
    read = _read(plain)
    assert read is not None and read.reason == "" and not read.on_tracks
    assert (read.blocks, read.room, read.only_left) == (2, 10, "")
    assert _send(plain, 1) == ""
    assert [s.kind for s in _brief_of(world, plain).media.segments] == ["video", "ai_part", "video"]


def test_with_the_switch_off_nothing_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)
    monkeypatch.setattr(
        creative_provider, "_plain_repository", lambda: pytest.fail("read with it off")
    )
    assert _read(uuid4()) is None


@pytest.mark.parametrize("state", ["approved", "waiting", "rejected"])
def test_not_offered_off_por_aprobar(monkeypatch: pytest.MonkeyPatch, state: str) -> None:
    world = _world()
    if state == "waiting":
        clip_id = _create(world).clip_id
    else:
        clip_id = _made_clip(world)[0].clip_id
        status = APPROVED if state == "approved" else "rejected"
        world.repo.drafts[clip_id] = replace(world.repo.drafts[clip_id], status=status)
    _wire(monkeypatch, world)
    assert _read(clip_id) is None


@pytest.mark.parametrize(
    ("cap", "reason"),
    [
        ("blocks", server.ADD_TOO_MANY_BLOCKS_TEXT),
        ("seconds", ai_block_vm.FULL_SECONDS_LINE),
        ("parts", server.ADD_MAX_PARTS_TEXT),
    ],
)
def test_each_cap_says_its_reason(monkeypatch: pytest.MonkeyPatch, cap: str, reason: str) -> None:
    world = _world()
    made_clip, _ = _made_clip(world)
    clip_id = made_clip.clip_id
    if cap == "blocks":
        _with_blocks(world, clip_id, *(_own(1.0) for _ in range(4)))
    elif cap == "seconds":
        _with_blocks(world, clip_id, _own(44.0))
    else:
        for slot in (3, 4, 5, 6):
            other = uuid4()
            world.repo.drafts[other] = replace(
                world.repo.drafts[clip_id], id=other, parent_draft_id=clip_id
            )
            world.repo.parents[other] = (clip_id, slot)
    _wire(monkeypatch, world)
    read = _read(clip_id)
    assert read is not None and read.reason == reason


def test_less_than_five_seconds_left_is_said(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    made_clip, _ = _made_clip(world)
    seconds = ai_block_vm.laid_seconds(
        [s.model_dump(mode="json") for s in _brief_of(world, made_clip.clip_id).media.segments]
    )
    _with_blocks(world, made_clip.clip_id, _own(57.0 - seconds))
    _wire(monkeypatch, world)
    read = _read(made_clip.clip_id)
    assert read is not None and read.room == 3
    assert read.only_left == ai_block_vm.ONLY_LEFT_LINE.format(n=3)


@pytest.mark.parametrize("position", [0, 1, 2, 3, 4])
def test_every_place_counts_every_block(monkeypatch: pytest.MonkeyPatch, position: int) -> None:
    """The made Clip mixes the owner's own videos and AI parts: `position` counts both."""
    world = _world()
    made_clip, _ = _made_clip(world)
    keys = [s.key for s in _brief_of(world, made_clip.clip_id).media.segments]
    assert len(keys) == 4
    _wire(monkeypatch, world)
    assert _send(made_clip.clip_id, position) == ""
    segments = _brief_of(world, made_clip.clip_id).media.segments
    assert segments[position].kind == "ai_part" and segments[position].transition_in is None
    assert [s.key for s in segments if s.kind != "ai_part"] == keys


def test_the_cost_said_is_what_add_part_charges(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    made_clip, _ = _made_clip(world)
    _wire(monkeypatch, world)
    read = _read(made_clip.clip_id)
    assert read is not None
    line, out = vm.redo_cost_line(read.previews, cap=10)
    assert line == "Usa 1 vista previa (te quedan 10) y 1 de tus 10 cambios de hoy." and not out
    assert world.ledger is not None
    charged = sum(c.price.videos for c in world.ledger.rows.values())
    local = world.repo.local_builds_today(tenant_id=TENANT_ID)
    assert _send(made_clip.clip_id, 0) == ""
    assert sum(c.price.videos for c in world.ledger.rows.values()) == charged + 1
    assert world.repo.local_builds_today(tenant_id=TENANT_ID) == local + 1


def test_the_same_key_twice_adds_one_part(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    made_clip, _ = _made_clip(world)
    _wire(monkeypatch, world)
    key = uuid4()
    assert _send(made_clip.clip_id, 0, request_key=key) == ""
    snap = _Snapshot(world)
    assert _send(made_clip.clip_id, 0, request_key=key) == ""
    assert snap.same(world)


def test_a_refusal_is_the_servers_words_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    made_clip, _ = _made_clip(world)
    _wire(monkeypatch, world)
    snap = _Snapshot(world)
    assert _send(made_clip.clip_id, 0, description="  ") == server.ADD_NEEDS_DESCRIPTION_TEXT
    assert snap.same(world)


def test_a_clip_on_the_reference_tracks_takes_no_photos_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    tracks = _on_tracks(_clip(), _ref("photo", 4.0, 9.0, "arepa.png"))
    clip_id = _made_on_tracks(world, tracks).clip_id
    _wire(monkeypatch, world)
    read = _read(clip_id)
    assert read is not None and read.on_tracks
    assert (read.photos, read.chosen, read.all_keys) == ((), (), ())
    assert _send(clip_id, 1) == ""
    assert world.repo.drafts[clip_id].status == DRAFTING


# -- the panel ------------------------------------------------------------------------------

_USER = UUID(int=103)
_CLIP = UUID(int=7)
_PART = str(UUID(int=21))
_PHOTO, _PLACE = (f"t/{TENANT_ID}/uploads/{n}.jpg" for n in ("a", "place"))


def _offer(**over: Any) -> ClipAddPart:
    read = ClipAddPart(
        reason="",
        on_tracks=False,
        blocks=3,
        room=10,
        photos=((_PHOTO, "/r2media/a"),),
        chosen=(_PHOTO,),
        all_keys=(_PHOTO, _PLACE),
        roles=((_PHOTO, "product"), (_PLACE, "place")),
        previews=(10, 30, ""),
    )
    return replace(read, **over)


class _Box:
    def __init__(self) -> None:
        self.offer: ClipAddPart | None = _offer()
        self.parts: ClipMadeParts | None = None
        self.sent: list[dict[str, Any]] = []
        self.refusal = ""
        self.on_add: Any = None
        self.boom = False
        self.reads = 0


@pytest.fixture
def box(monkeypatch: pytest.MonkeyPatch) -> _Box:
    world = _Box()

    async def get_state(self: Any, cls: type) -> Any:
        if cls is CreativeState:
            return SimpleNamespace(edit_mode=False)
        return SimpleNamespace(session_tenant_id=str(TENANT_ID))

    def read(_tenant: UUID, _clip: UUID) -> ClipAddPart | None:
        world.reads += 1
        if world.boom:
            raise RuntimeError("no database")
        return world.offer

    def send(*_args: Any, **asked: Any) -> str:
        world.sent.append(asked)
        if world.on_add is not None:
            world.on_add()
        return world.refusal

    monkeypatch.setattr(ClipMadeEditState, "get_state", get_state)
    monkeypatch.setattr(made, "clip_add_part_read", read)
    monkeypatch.setattr(made, "clip_add_part", send)
    monkeypatch.setattr(made, "clip_ai_parts_read", lambda *_a: ())
    monkeypatch.setattr(made, "clip_made_parts_read", lambda *_a: world.parts)
    monkeypatch.setattr(
        made,
        "clip_part_fields",
        lambda *_a: ClipPartFields(description="x", photos=(), chosen=(), all_keys=(), modes=()),
    )
    monkeypatch.setattr(made, "acting_user_id", lambda _tenant: _USER)
    return world


def _events(handler: Any, state: Any, *args: Any) -> list[str]:
    async def run() -> list[Any]:
        return [event async for event in handler.fn(state, *args)]

    return [str(getattr(getattr(e, "fn", e), "__qualname__", e)) for e in asyncio.run(run())]


def _loaded() -> ClipMadeEditState:
    state = ClipMadeEditState()
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(_CLIP)))
    return state


def _opened() -> ClipMadeEditState:
    state = _loaded()
    _events(ClipMadeEditState.open_add, state)
    return state


def test_offered_on_a_clip_without_parts_and_opening_spends_nothing(box: _Box) -> None:
    state = _loaded()
    assert state.add_offered and state.redo_rows == [] and state.panel_part == ""
    events = _events(ClipMadeEditState.open_add, state)
    assert any(made.ADD_TITLE_ID in e for e in events)
    assert state.panel_part == ADD_PANEL and box.sent == []
    assert state.add_seconds == 5 and state.add_place == "3"
    assert state.selected == [_PHOTO]
    assert state.add_cost_line == "Usa 1 vista previa (te quedan 10) y 1 de tus 10 cambios de hoy."
    assert [(p["value"], p["label"]) for p in state.add_places] == [
        ("0", "Al principio"),
        ("1", "Después de la parte 1"),
        ("2", "Después de la parte 2"),
        ("3", "Al final"),
    ]


def test_the_switch_off_reads_nothing_and_offers_nothing(
    box: _Box, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH)
    state = _loaded()
    assert box.reads == 0 and not state.add_offered


def test_with_a_reason_the_button_does_not_open(box: _Box) -> None:
    box.offer = _offer(reason=server.ADD_MAX_PARTS_TEXT)
    state = _loaded()
    assert state.add_offered and state.add_reason == server.ADD_MAX_PARTS_TEXT
    _events(ClipMadeEditState.open_add, state)
    assert state.panel_part == ""


def test_the_length_stays_between_one_and_what_fits(box: _Box) -> None:
    box.offer = _offer(room=3, only_left=ai_block_vm.ONLY_LEFT_LINE.format(n=3))
    state = _opened()
    assert state.add_seconds == 3
    assert state.add_length["plus_reason"] == ai_block_vm.PLUS_OFF_CLIP
    for _ in range(4):
        ClipMadeEditState.add_nudge.fn(state, -1)
    assert state.add_seconds == 1
    assert state.add_length["minus_reason"] == ai_block_vm.MINUS_OFF
    for _ in range(5):
        ClipMadeEditState.add_nudge.fn(state, 1)
    assert state.add_seconds == 3


def test_a_double_tap_sends_one_and_untouched_photos_are_the_videos_own(box: _Box) -> None:
    state = _opened()
    state.description = "La arepa"
    ClipMadeEditState.set_add_place.fn(state, "1")

    def again() -> None:  # the second tap lands while the first is on its way
        _events(ClipMadeEditState.add, state)

    box.on_add = again
    events = _events(ClipMadeEditState.add, state)
    (asked,) = box.sent
    assert asked["position"] == 1 and asked["seconds"] == 5
    assert asked["description"] == "La arepa" and asked["photo_keys"] is None
    assert asked["photo_roles"] == ()
    assert state.panel_part == "" and not state.add_offered and not state.saving
    assert CreativeState.load_draft.fn.__qualname__ in events
    assert PendingState.refresh_now.fn.__qualname__ in events


def test_a_refusal_keeps_the_panel_and_what_was_typed_and_the_key(box: _Box) -> None:
    box.refusal = server.ADD_NEEDS_DESCRIPTION_TEXT
    state = _opened()
    ClipMadeEditState.toggle_photo.fn(state, _PHOTO)
    state.selected = [_PHOTO, "new"]
    state.photos = [*state.photos, {"key": "new", "url": "", "label": "n"}]
    state.description = "lo que escribí"
    ClipMadeEditState.add_nudge.fn(state, -1)
    events = _events(ClipMadeEditState.add, state)
    assert any(made.ADD_ERROR_ID in e for e in events)
    assert state.panel_part == ADD_PANEL and state.add_error == server.ADD_NEEDS_DESCRIPTION_TEXT
    assert (state.description, state.add_seconds, state.selected) == (
        "lo que escribí",
        4,
        [_PHOTO, "new"],
    )
    _events(ClipMadeEditState.add, state)
    first, second = box.sent
    assert first["request_key"] == second["request_key"]
    assert first["photo_keys"] == (_PHOTO, _PLACE, "new")
    assert first["photo_roles"] == ("product", "place", "product")


def test_a_refusal_of_a_clip_that_takes_none_now_closes_and_reads_the_detail(box: _Box) -> None:
    box.refusal = server.CLIP_BUSY_TEXT
    state = _opened()

    def gone() -> None:
        box.offer = None

    box.on_add = gone
    events = _events(ClipMadeEditState.add, state)
    assert state.panel_part == "" and not state.add_offered
    assert CreativeState.load_draft.fn.__qualname__ in events


def test_every_new_panel_has_its_own_key(box: _Box) -> None:
    state = _opened()
    first = state._add_key
    ClipMadeEditState.close_add.fn(state)
    assert state.panel_part == "" and first
    _events(ClipMadeEditState.open_add, state)
    assert state._add_key != first


def test_cancel_gives_the_focus_back_to_the_button(box: _Box) -> None:
    state = _opened()
    event = ClipMadeEditState.close_add.fn(state)
    assert made.ADD_BUTTON_ID in str(event)


def test_one_panel_at_a_time(box: _Box) -> None:
    box.parts = ClipMadeParts((ClipMadePart(_PART, 1, ("redo",)),), (10, 30, ""))
    state = _opened()
    _events(ClipMadeEditState.open_redo, state, _PART)
    assert state.panel_part == _PART
    _events(ClipMadeEditState.open_add, state)
    assert state.panel_part == ADD_PANEL
    ClipMadeEditState.open_edit.fn(state)
    assert not state.editing


def test_a_read_that_fails_on_opening_says_so(box: _Box) -> None:
    state = _loaded()
    box.boom = True
    events = _events(ClipMadeEditState.open_add, state)
    assert state.panel_part == "" and state.redoing_part == ""
    assert any("toast" in e.lower() for e in events)


def test_no_preview_left_keeps_the_button_of_the_panel_off(box: _Box) -> None:
    box.offer = _offer(previews=(0, 30, ""))
    state = _opened()
    assert state.add_submit_reason == state.add_cost_line != ""
    _events(ClipMadeEditState.add, state)
    assert box.sent == []


def test_the_section_is_on_the_detail_and_the_decision_waits_for_the_panel() -> None:
    from . import creative_pages

    rendered = str(creative_pages._single_piece_detail().render())
    # the rendered tree escapes accents: the ASCII stretches of the plan's words
    for words in (made.ADD_LABEL, "Solo se crea esta parte.", made.ADD_SUBMIT, "nde va?"):
        assert words in rendered
    assert str(view.redo_open()) in rendered
