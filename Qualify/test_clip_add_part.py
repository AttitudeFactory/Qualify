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
from qualify_api.creative import clip_avatar as avatar
from qualify_api.creative.fsm import APPROVED, DRAFTING
from qualify_api.creative.local_cap import LocalDailyCapReached
from qualify_api.creative.service import UnknownDraft
from qualify_api.creative.video_pipeline import ai_parts as contract_ai
from qualify_api.creative.video_pipeline.recipe import RecipeRefused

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
from packages.api.tests.test_clip_mixed_actions import _avatar_switches, _done
from packages.api.tests.test_clip_mixed_wait import Mixed
from packages.api.tests.test_content_service import TENANT_ID, USER_ID

from . import ai_block_vm, clip_editor_vm, creative_provider
from . import clip_made_edit_state as made
from . import clip_made_edit_view as view
from . import clip_parts_wait_vm as vm
from .clip_made_edit_state import ADD_PANEL, ClipMadeEditState
from .creative_provider import (
    ClipAddPart,
    ClipAiPartRead,
    ClipMadePart,
    ClipMadeParts,
    ClipPartFields,
)
from .creative_state import CreativeState
from .final_video_card_state import NOT_FOUND_TEXT
from .pending_state import PendingState

__all__ = [  # fixtures used by name, or autouse
    "_avatar_switches",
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


def _revision(clip_id: UUID) -> int:
    try:
        read = _read(clip_id)
    except Exception:  # noqa: BLE001 — a test with the server faked: nothing to read
        return 1
    return read.clip_revision if read is not None else 1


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
        "expected_revision": _revision(clip_id),
        "can_trim": False,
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
    assert (read.places, read.room, read.only_left) == ((("video", 1), ("video", 2)), 10, "")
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
        ("seconds", ""),  # the 60 s are the screen's words: it hears of no room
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
    assert (read.room == 0) is (cap == "seconds")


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
    asked = {"request_key": uuid4(), "expected_revision": _revision(made_clip.clip_id)}
    assert _send(made_clip.clip_id, 0, **asked) == ""
    snap = _Snapshot(world)
    assert _send(made_clip.clip_id, 0, **asked) == ""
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
        clip_revision=1,
        places=(("video", 1), ("ai_part", 1), ("photo", 3)),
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


def _spec(event: Any) -> Any:
    """`load_draft(piece)` as its handler; every other event as it is."""
    return event.handler if "CreativeState.load_draft" in str(event) else event


def _events(handler: Any, state: Any, *args: Any) -> list[str]:
    async def run() -> list[Any]:
        return [event async for event in handler.fn(state, *args)]

    return [str(getattr(getattr(_spec(e), "fn", e), "__qualname__", e)) for e in asyncio.run(run())]


def _loaded() -> ClipMadeEditState:
    state = ClipMadeEditState()
    asyncio.run(ClipMadeEditState.load_for.fn(state, str(_CLIP)))
    return state


def _opened() -> ClipMadeEditState:
    state = _loaded()
    _events(ClipMadeEditState.open_add, state)
    return state


def _described() -> ClipMadeEditState:
    state = _opened()
    ClipMadeEditState.set_description.fn(state, "La arepa")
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
        ("1", "Después del video 1"),
        ("2", "Después de la parte con IA 1"),
        ("3", "Al final"),
    ]


def test_the_switch_off_reads_nothing_and_offers_nothing(
    box: _Box, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH)
    state = _loaded()
    assert box.reads == 0 and not state.add_offered


def test_a_photo_block_is_named_by_its_place(box: _Box) -> None:
    box.offer = _offer(places=(("photo", 1), ("video", 2)))
    assert [p["label"] for p in _opened().add_places] == [
        "Al principio",
        "Después de la foto 1",
        "Al final",
    ]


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
    state = _described()
    ClipMadeEditState.toggle_photo.fn(state, _PHOTO)
    state.selected = [_PHOTO, "new"]
    state.photos = [*state.photos, {"key": "new", "url": "", "label": "n"}]
    state.description = "lo que escribí"
    ClipMadeEditState.add_nudge.fn(state, -1)
    events = _events(ClipMadeEditState.add, state)
    assert any(made.ADD_ERROR_ID in e for e in events)
    assert state.add_place == "3"  # the same version: the place stays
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
    state = _described()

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


def test_one_panel_at_a_time_and_what_was_typed_stays(box: _Box) -> None:
    box.parts = ClipMadeParts((ClipMadePart(_PART, 1, ("redo",)),), (10, 30, ""))
    state = _loaded()
    _events(ClipMadeEditState.open_redo, state, _PART)
    assert state.panel_part == _PART
    _events(ClipMadeEditState.open_add, state)
    assert state.panel_part == ADD_PANEL
    ClipMadeEditState.set_description.fn(state, "lo que escribí")
    _events(ClipMadeEditState.open_redo, state, _PART)  # nothing: the text would be lost
    assert state.panel_part == ADD_PANEL and state.description == "lo que escribí"
    ClipMadeEditState.open_edit.fn(state)
    assert not state.editing


def test_a_read_that_fails_on_opening_says_so(box: _Box) -> None:
    state = _loaded()
    box.boom = True
    events = _events(ClipMadeEditState.open_add, state)
    assert state.panel_part == "" and state.redoing_part == ""
    assert any("toast" in e.lower() for e in events)
    assert "agregar esta parte" in vm.ADD_FAILED_TEXT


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
    for words in (vm.ADD_LABEL, "Solo se crea esta parte.", vm.ADD_SUBMIT, "nde va?"):
        assert words in rendered
    for ids in ("q-made-add-minus-why", "q-made-add-plus-why", "q-made-add-only-left"):
        assert ids in rendered
    # the order: the list, «Recortar partes», «Agregar parte con IA»
    assert rendered.index("q-made-redo-list-title") < rendered.index("q-made-trim-open")
    assert rendered.index("q-made-trim-open") < rendered.index("q-made-add-open")
    assert str(view.redo_open()) in rendered


# -- after the reviews ----------------------------------------------------------------------


def test_why_the_button_is_off_in_order(box: _Box) -> None:
    box.offer = _offer(previews=(0, 30, ""))
    state = _opened()
    assert state.add_submit_reason == state.add_cost_line  # before the description
    box.offer = _offer()
    state = _opened()
    assert state.add_submit_reason == server.ADD_NEEDS_DESCRIPTION_TEXT
    state.uploading = True
    assert state.add_submit_reason == vm.UPLOAD_WAIT
    state.uploading = False
    ClipMadeEditState.set_description.fn(state, "La arepa")
    assert state.add_submit_reason == ""
    ClipMadeEditState.toggle_photo.fn(state, _PHOTO)
    assert state.add_submit_reason == made.PHOTO_REQUIRED


@pytest.mark.parametrize("touch", ["write", "photo"])
def test_writing_or_choosing_a_photo_drops_the_old_refusal(box: _Box, touch: str) -> None:
    box.refusal = server.CLIP_BUSY_TEXT
    state = _described()
    _events(ClipMadeEditState.add, state)
    assert state.add_error == server.CLIP_BUSY_TEXT
    if touch == "write":
        ClipMadeEditState.set_description.fn(state, "Otra cosa")
    else:
        ClipMadeEditState.toggle_photo.fn(state, _PHOTO)
    assert state.add_error == ""


def test_a_reason_read_again_is_said_once(box: _Box) -> None:
    box.refusal = server.ADD_MAX_PARTS_TEXT
    state = _described()

    def full() -> None:
        box.offer = _offer(reason=server.ADD_MAX_PARTS_TEXT)

    box.on_add = full
    events = _events(ClipMadeEditState.add, state)
    assert state.add_error == "" and state.add_submit_reason == server.ADD_MAX_PARTS_TEXT
    assert any(made.ADD_WHY_ID in e for e in events)


def test_after_the_clip_moved_the_place_is_chosen_again_and_then_it_goes_in(box: _Box) -> None:
    box.refusal = server.CLIP_MOVED_TEXT
    state = _described()
    ClipMadeEditState.add_nudge.fn(state, -1)

    def moved() -> None:
        box.offer = _offer(clip_revision=2, places=(("video", 1), ("video", 2)))

    box.on_add = moved
    _events(ClipMadeEditState.add, state)
    assert state.panel_part == ADD_PANEL and state.add_place == ""
    assert state.add_error == vm.ADD_MOVED_TEXT
    assert (state.description, state.add_seconds, state.selected) == ("La arepa", 4, [_PHOTO])
    assert [p["value"] for p in state.add_places] == ["0", "1", "2"]
    ClipMadeEditState.set_description.fn(state, "La arepa asada")  # the words stay
    assert state.add_error == vm.ADD_MOVED_TEXT
    box.on_add = None
    box.refusal = ""
    _events(ClipMadeEditState.add, state)  # no place: nothing sent
    assert len(box.sent) == 1
    ClipMadeEditState.set_add_place.fn(state, "1")
    assert state.add_error == ""
    _events(ClipMadeEditState.add, state)
    first, second = box.sent
    assert (first["expected_revision"], second["expected_revision"]) == (1, 2)
    assert second["position"] == 1 and state.panel_part == ""


def test_the_screen_sends_the_version_it_shows_to_the_real_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    made_clip, _ = _made_clip(world)
    clip_id = made_clip.clip_id
    _wire(monkeypatch, world)
    seen = _read(clip_id)
    assert seen is not None
    clip = world.repo.drafts[clip_id]
    world.repo.drafts[clip_id] = replace(clip, revision=clip.revision + 1)
    snap = _Snapshot(world)
    assert _send(clip_id, 4, expected_revision=seen.clip_revision) == server.CLIP_MOVED_TEXT
    assert snap.same(world)
    assert _send(clip_id, 4) == ""


def test_the_blocks_are_named_as_the_other_two_tools_name_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    made_clip, _ = _made_clip(world)
    _wire(monkeypatch, world)
    read = _read(made_clip.clip_id)
    assert read is not None
    segments = _brief_of(world, made_clip.clip_id).media.segments
    assert [kind for kind, _ in read.places].count("ai_part") == 2
    assert [n for kind, n in read.places if kind == "ai_part"] == [1, 2]
    for at, (kind, n) in enumerate(read.places):
        if kind != "ai_part":
            assert (kind, n) == ("photo" if segments[at].kind == "photo" else "video", at + 1)


@pytest.mark.parametrize(("parts", "words"), [(True, "TRIM"), (False, "NEW")])
def test_sixty_seconds_in_the_words_of_what_he_can_do(
    box: _Box, monkeypatch: pytest.MonkeyPatch, parts: bool, words: str
) -> None:
    box.offer = _offer(room=0)
    if parts:
        monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
        monkeypatch.setattr(
            made,
            "clip_ai_parts_read",
            lambda *_a: (ClipAiPartRead(_PART, 1, "to_review", 6.0, 0.0, 5.0, (1,)),),
        )
    state = _loaded()
    expected = vm.ADD_FULL_TRIM_TEXT if words == "TRIM" else vm.ADD_FULL_TEXT
    assert state.add_reason == expected != ai_block_vm.FULL_SECONDS_LINE


def test_the_only_left_line_shows_only_at_that_length(box: _Box) -> None:
    line = ai_block_vm.ONLY_LEFT_LINE.format(n=3)
    box.offer = _offer(room=3, only_left=line)
    state = _opened()
    assert state.add_length["only_left"] == line
    ClipMadeEditState.add_nudge.fn(state, -1)
    assert state.add_length["only_left"] == "" and state.add_length["plus_reason"] == ""


@pytest.mark.parametrize("seconds", [1, 3, 4])
def test_the_note_of_a_short_part(box: _Box, seconds: int) -> None:
    state = _opened()
    state.add_seconds = seconds
    note = state.add_length["short"]
    if seconds < 4:
        assert note == (
            "Se crea de 4 s y, al aprobar tu video, usa 4 s de tu mes. "
            f"En tu video se ven {seconds} s."
        )
    else:
        assert note == ""


def test_a_part_under_four_seconds_is_made_at_four_and_charges_one_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    made_clip, _ = _made_clip(world)
    _wire(monkeypatch, world)
    assert world.ledger is not None
    charged = sum(c.price.videos for c in world.ledger.rows.values())
    assert _send(made_clip.clip_id, 0, seconds=2) == ""
    block = _brief_of(world, made_clip.clip_id).media.segments[0]
    assert (block.start_s, block.end_s) == (0.0, 2.0)
    new = next(d for d, (c, slot) in world.repo.parents.items() if slot == 3)
    child = _brief_of(world, new).media
    assert child.duration_seconds == 4 and child.part is not None and child.part.seconds == 2
    assert sum(c.price.videos for c in world.ledger.rows.values()) == charged + 1


@pytest.mark.parametrize(
    ("code", "can_trim", "words"),
    [
        ("local_length_out_of_range", True, vm.ADD_FULL_TRIM_TEXT),
        ("local_length_out_of_range", False, vm.ADD_FULL_TEXT),
        ("another_rule", True, vm.ADD_FAILED_TEXT),
    ],
)
def test_a_refused_recipe_is_said(
    monkeypatch: pytest.MonkeyPatch, code: str, can_trim: bool, words: str
) -> None:
    def refuse(**_k: Any) -> None:
        raise RecipeRefused([SimpleNamespace(code=code)])  # type: ignore[list-item]

    monkeypatch.setattr(
        creative_provider, "clip_ai_part_actions", lambda: SimpleNamespace(add_part=refuse)
    )
    assert _send(_CLIP, 0, expected_revision=1, can_trim=can_trim) == words


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (LocalDailyCapReached(used=10, cap=10), vm.ADD_CAP_TEXT.format(cap=10)),
        (UnknownDraft("x"), NOT_FOUND_TEXT),
        (RuntimeError("x"), vm.ADD_FAILED_TEXT),
    ],
)
def test_each_failure_has_its_words(
    monkeypatch: pytest.MonkeyPatch, error: Exception, words: str
) -> None:
    def fail(**_k: Any) -> None:
        raise error

    monkeypatch.setattr(
        creative_provider, "clip_ai_part_actions", lambda: SimpleNamespace(add_part=fail)
    )
    assert _send(_CLIP, 0, expected_revision=1) == words


def test_moved_with_the_same_version_also_asks_for_the_place_again(box: _Box) -> None:
    box.refusal = server.CLIP_MOVED_TEXT
    state = _described()
    _events(ClipMadeEditState.add, state)
    assert state.add_place == "" and state.add_error == vm.ADD_MOVED_TEXT


@pytest.mark.parametrize("reread", ["not_offered", "failed"])
def test_moved_with_no_way_to_choose_again_keeps_words_that_fit(box: _Box, reread: str) -> None:
    box.refusal = server.CLIP_MOVED_TEXT
    state = _described()

    def change() -> None:
        if reread == "failed":
            box.boom = True
        else:
            box.offer = None

    box.on_add = change
    events = _events(ClipMadeEditState.add, state)
    if reread == "failed":  # the list is the old one: open the panel again
        assert state.panel_part == ADD_PANEL and state.add_error == server.CLIP_MOVED_TEXT
    else:  # the panel closed: said as a notice, in the server's words
        assert state.panel_part == "" and state.add_error != vm.ADD_MOVED_TEXT
        assert any("toast" in e.lower() for e in events)
        assert CreativeState.load_draft.fn.__qualname__ in events


def _count_avatar_reads(monkeypatch: pytest.MonkeyPatch, sources: Any) -> list[list[str]]:
    asked: list[list[str]] = []

    def read(tenant_id: UUID, keys: Any) -> Any:
        asked.append(list(keys))
        return sources(tenant_id=tenant_id, keys=keys)

    monkeypatch.setattr(avatar, "db_generated_sources", read)
    return asked


def test_a_clip_without_avatars_reads_none(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    made_clip, _ = _made_clip(world)
    asked = _count_avatar_reads(monkeypatch, lambda **_k: pytest.fail("read for nothing"))
    _wire(monkeypatch, world)
    assert _read(made_clip.clip_id) is not None and asked == []


def test_the_clips_own_avatar_is_named_an_avatar(monkeypatch: pytest.MonkeyPatch) -> None:
    mixed = Mixed()
    _done(mixed)
    monkeypatch.setattr(
        avatar.PostgresClipAvatarStore,
        "generated_sources",
        lambda _self, **kw: mixed.avatars.generated_sources(**kw),
    )
    asked = _count_avatar_reads(monkeypatch, mixed.avatars.generated_sources)
    _wire(monkeypatch, mixed.world)
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: mixed.repo)
    monkeypatch.setattr(creative_provider, "production_content_service", lambda: mixed.content)
    read = creative_provider.clip_add_part_read(TENANT_ID, mixed.made.clip_id)
    assert read is not None and len(asked) == 1
    segments = mixed.brief().media.segments
    assert read.places[0] == ("avatar", 1)
    assert [kind for kind, _ in read.places].count("avatar") == 1
    for at, (kind, n) in enumerate(read.places):
        if kind in ("video", "photo"):
            assert n == at + 1 and segments[at].kind == kind


def test_the_place_after_an_avatar(box: _Box) -> None:
    box.offer = _offer(places=(("avatar", 1), ("video", 2), ("avatar", 2)))
    assert [p["label"] for p in _opened().add_places] == [
        "Al principio",
        "Después del avatar 1",
        "Después del video 2",
        "Al final",
    ]
