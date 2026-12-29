"""m-25026640 «Probar esta parte» on the screen, end to end against the server's
`ClipAiPartsService` over its in-memory doubles: the cost shown is the cost charged, the
brief tried is the one «Crear» sends (so «Crear» adopts the try), and every state of the
panel. Offline: no database, no network, no paid call."""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import parts
from qualify_api.creative.fsm import FAILED, GENERATED
from qualify_api.creative.part_extend import EXTEND_SWITCH
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from packages.api.tests.test_clip_ai_parts import World, _world
from packages.api.tests.test_content_service import BRAND_ID, TENANT_ID, USER_ID

from . import ai_block_vm as ai_vm
from . import clip_editor_view, clip_editor_vm, part_review_provider
from . import clip_part_try_state as try_module
from . import clip_part_try_vm as try_vm
from . import creative_provider as provider
from . import creative_state as state_module
from .creative_state import CreativeState
from .test_generator_campaign import _Proxy

_FOLLOW = CreativeState._clip_try_follow
_ONE = f"uploads/{TENANT_ID}/clip/uno.jpg"
_TWO = f"uploads/{TENANT_ID}/clip/dos.jpg"
_TAKE = "0f8a3c52-0000-4000-8000-000000000001"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    """The editor on, the AI parts and the queue on, and the server over doubles."""
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setenv("QUALIFY_CREATIVE_DISPATCHER", "queue")
    monkeypatch.setattr(provider, "queue_enabled", lambda: True)
    monkeypatch.setenv(EXTEND_SWITCH, "draft")  # «Sigue a la anterior» can be made
    monkeypatch.setattr(parts, "check_split_parts_for_tenant", lambda **_: None)
    made = _world()
    monkeypatch.setattr(provider, "clip_blocks_service", lambda: made.service)
    monkeypatch.setattr(
        try_module,
        "clip_try_status",
        lambda tenant, draft: (made.repo.drafts[draft].status, ""),
    )
    monkeypatch.setattr(try_module, "POLL_SECONDS", 0)

    async def no_poll(self: CreativeState, closes: int) -> None:
        return None

    # the poll is its own test (`_FOLLOW`): here a try stays as the last read left it
    monkeypatch.setattr(CreativeState, "_clip_try_follow", no_poll)

    async def session_ids(self: CreativeState) -> tuple[UUID, UUID, UUID]:
        return TENANT_ID, BRAND_ID, USER_ID

    async def refresh(self: CreativeState, tenant_id: UUID, brand_id: UUID) -> None:
        assert made.ledger is not None
        month = made.ledger.balance(tenant_id=tenant_id, brand_id=brand_id)
        self.creations_left = 10
        self.previews_quota, self.previews_left = month.preview_quota, month.previews_left

    monkeypatch.setattr(CreativeState, "_session_ids", session_ids)
    monkeypatch.setattr(CreativeState, "_refresh_creations", refresh)
    monkeypatch.setattr(state_module, "brand_campaign_options", lambda *a: [])
    monkeypatch.setattr(state_module, "apply_post_choice", lambda *a, **k: None)
    return made


def _state() -> CreativeState:
    state = CreativeState()
    state.choose_category("clip")
    state.brief_topic = "Promoción de 2×1 los martes"
    state.clip_images = [
        {"key": _ONE, "name": "uno.jpg", "source": "upload", "role": "product"},
        {"key": _TWO, "name": "dos.jpg", "source": "upload", "role": "product"},
    ]
    state.clip_sequence = [_ONE, _TWO]
    state._clip_session_tenant = str(TENANT_ID)
    state.creations_left, state.previews_left, state.previews_quota = 10, 15, 15
    return state


def _add(state: CreativeState, words: str, at_s: float = 100.0) -> str:
    state.clip_edit_playhead = at_s
    CreativeState.open_clip_flow.fn(state, ai_vm.ADD_KEY)
    block = state.clip_edit_block
    _describe(state, block, words)
    return block


def _describe(state: CreativeState, block: str, words: str) -> None:
    state.clip_edit_block = block
    CreativeState.set_clip_ai_description.fn(state, block, words)


async def _read(state: CreativeState) -> None:
    await CreativeState.refresh_clip_try.fn(_Proxy(state))


async def _tap(state: CreativeState) -> None:
    await CreativeState.tap_clip_try.fn(_Proxy(state))


async def _create(state: CreativeState) -> None:
    async for _ in CreativeState.submit_generator_form.fn(_Proxy(state)):
        pass


def _charges(world: World) -> dict[Any, int]:
    assert world.ledger is not None
    return {draft: row.price.videos for (draft, _), row in world.ledger.rows.items()}


def _previews_charged(world: World) -> int:
    return sum(_charges(world).values())


def _settle(world: World, status: str) -> None:
    for draft_id, draft in list(world.repo.drafts.items()):
        if draft.try_key is not None:
            world.repo.drafts[draft_id] = replace(draft, status=status)


def _follow(state: CreativeState, block: str) -> None:
    """«Sigue a la anterior» for `block`, as a reel's plan lays it: both from one take, it
    starting on the last cut of the part before."""
    at = state._clip_ai_index(block)
    take = {"analysis_id": _TAKE, "shot_indexes": [1]}
    before = ai_vm.token(str(state.clip_ai_parts[at - 1]["uid"]))
    state._clip_ai_put(before, {**state.clip_ai_parts[at - 1]["plan"], **take})
    state._clip_ai_put(
        block,
        {**state.clip_ai_parts[at]["plan"], **take, "mode": "extend", "original_mode": "extend"},
    )
    state.clip_edit_block = block


# -- the cost and the touch ---------------------------------------------------------------


async def test_the_cost_shown_is_the_cost_charged_and_a_second_tap_charges_nothing(
    world: World,
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    panel = state.clip_try_panel
    assert panel["label"] == "Probar esta parte · 1 vista previa" and panel["off"] == ""
    assert panel["line"].startswith(f"Usa 1 vista previa. Te quedan {state.previews_left}.")
    await _tap(state)
    assert _previews_charged(world) == 1
    panel = state.clip_try_panel
    assert panel["off"] == "1"
    assert panel["status"] == ai_vm.TRY_STARTED_LINE.format(n=1)
    await _tap(state)  # a second touch, or the event sent again
    assert _previews_charged(world) == 1 and len(world.repo.drafts) == 1


async def test_two_touches_at_once_charge_once(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[UUID] = []
    real = try_module.submit_clip_try

    def slow(*args: Any, **kw: Any) -> Any:
        calls.append(kw["try_key"])
        time.sleep(0.05)
        return real(*args, **kw)

    monkeypatch.setattr(try_module, "submit_clip_try", slow)
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await asyncio.gather(_tap(state), _tap(state))
    assert len(calls) == 1 and _previews_charged(world) == 1


async def test_the_same_attempt_keeps_its_key_and_a_changed_part_takes_another(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys: list[UUID] = []

    def refused(*args: Any, **kw: Any) -> None:
        keys.append(kw["try_key"])
        raise RuntimeError("the answer was lost")

    monkeypatch.setattr(try_module, "submit_clip_try", refused)
    state = _state()
    block = _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    await _tap(state)
    assert keys[0] == keys[1]
    _describe(state, block, "Una arepa con queso")
    await _read(state)
    await _tap(state)
    assert keys[2] != keys[0]


async def test_a_chain_of_two_is_quoted_and_charged_as_two(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    second = _add(state, "La arepa sale lista")
    _follow(state, second)
    await _read(state)
    panel = state.clip_try_panel
    assert panel["label"] == "Probar las 2 partes · 2 vistas previas"
    assert panel["line"] == f"{cap.TRY_CHAIN_HINT} Te quedan {state.previews_left}."
    await _tap(state)
    assert _previews_charged(world) == 2


async def test_a_cost_that_changed_between_looking_and_touching_charges_nothing(
    world: World,
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    second = _add(state, "La arepa sale lista")
    _follow(state, second)
    await _read(state)
    uid = state.clip_ai_parts[1]["uid"]
    state._clip_try_quotes = {
        **state._clip_try_quotes,
        uid: {**state._clip_try_quotes[uid], "previews": 1},
    }
    await _tap(state)
    assert world.repo.drafts == {}
    panel = state.clip_try_panel
    assert panel["status"] == cap.quote_changed_text(2)
    assert panel["label"] == "Probar las 2 partes · 2 vistas previas"


# -- the states ----------------------------------------------------------------------------


async def test_a_made_try_is_seen_in_the_panel_and_a_changed_part_no_longer_matches(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(try_module, "clip_try_video", lambda tenant, draft: "/r2media/x")
    state = _state()
    block = _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    _settle(world, GENERATED)
    await _read(state)
    assert state.clip_try_panel["label"] == "Ver la prueba"
    await _tap(state)
    assert state.clip_try_panel["video"] == "/r2media/x"
    await _tap(state)
    assert state.clip_try_panel["video"] == ""
    _describe(state, block, "Una arepa con queso")
    assert state.clip_try_panel["label"] == ai_vm.TRY_LABEL  # the old quote is not kept
    await _read(state)
    panel = state.clip_try_panel
    assert panel["status"] == ai_vm.TRY_CHANGED_LINE
    assert panel["label"] == "Probar esta parte · 1 vista previa"


async def test_a_failed_try_is_said_and_tried_again_with_another_key(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    uid = state.clip_ai_parts[0]["uid"]
    first = state._clip_try_keys[uid][1]
    _settle(world, FAILED)
    state._clip_try_runs = {uid: {**state._clip_try_runs[uid], "status": FAILED}}
    await _read(state)
    panel = state.clip_try_panel
    assert panel["status"] == try_vm.failed_line(1)
    assert panel["label"] == "Probar esta parte · 1 vista previa"
    await _tap(state)
    assert state._clip_try_keys[uid][1] != first and len(world.repo.drafts) == 2


async def test_an_expired_try_is_said(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    _settle(world, GENERATED)
    (draft,) = world.repo.drafts.values()
    world.clock[0] = draft.created_at + cap.CLIP_AI_PART_TRY_TTL + timedelta(days=1)
    uid = state.clip_ai_parts[0]["uid"]
    state._clip_try_runs = {
        uid: {**state._clip_try_runs[uid], "expires": "2000-01-01T00:00:00+00:00"}
    }
    await _read(state)
    assert state.clip_try_panel["status"] == try_vm.expired_line(1)


async def test_no_previews_left_and_queue_off(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    state.previews_left = 0
    panel = state.clip_try_panel
    assert panel["off"] == "1" and panel["line"] == ai_vm.no_previews_text("")
    monkeypatch.setenv("QUALIFY_CREATIVE_DISPATCHER", "inline")
    await _read(state)
    panel = state.clip_try_panel
    assert panel["hidden"] == "1" and panel["line"] == cap.QUEUE_OFF_TEXT


async def test_the_poll_ends_when_the_try_is_made(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(CreativeState, "_clip_try_follow", _FOLLOW)
    state = _state()
    _add(state, "Una arepa en la plancha")

    def made(tenant: UUID, draft: UUID) -> tuple[str, str]:
        _settle(world, GENERATED)
        return GENERATED, ""

    monkeypatch.setattr(try_module, "clip_try_status", made)
    await _read(state)
    await _tap(state)
    assert state.clip_try_panel["label"] == "Ver la prueba"
    assert state._clip_try_pending() == []


# -- the lock and the track (design 04B) ---------------------------------------------------


def _track(state: CreativeState) -> list[dict[str, str]]:
    return [r for r in state.clip_tl_media_rows if r["kind"] == "ai"]


async def test_a_part_being_tried_is_locked_and_the_track_says_so(world: World) -> None:
    state = _state()
    block = _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    assert state.clip_try_panel["locked"] == "1"
    (row,) = _track(state)
    assert row["ai_state"] == "creating" and row["handles"] == ""
    assert row["name"].endswith(", creando")
    CreativeState.set_clip_ai_description.fn(state, block, "Otra cosa")
    CreativeState.step_clip_ai_seconds.fn(state, 1)
    assert state.clip_ai_parts[0]["plan"]["description"] == "Una arepa en la plancha"
    assert state.clip_ai_parts[0]["plan"]["seconds"] == 5
    # made: unlocked, the block as before, and a change now leaves the try behind
    _settle(world, GENERATED)
    await _read(state)
    assert state.clip_try_panel["locked"] == ""
    assert _track(state)[0]["ai_state"] == "plan"
    _describe(state, block, "Otra cosa")
    assert state.clip_ai_parts[0]["plan"]["description"] == "Otra cosa"


async def test_the_second_of_a_chain_waits_in_line(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    second = _add(state, "La arepa sale lista")
    _follow(state, second)
    await _read(state)
    await _tap(state)
    assert [r["ai_state"] for r in _track(state)] == ["creating", "queued"]


@pytest.mark.parametrize("how", ["left", "time", "failures"])
async def test_a_part_is_never_left_locked(
    world: World, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    assert state.clip_try_panel["locked"] == "1"
    if how == "left":
        CreativeState.stop_clip_try.fn(state)
    else:

        def unreadable(tenant: UUID, draft: UUID) -> tuple[str, str]:
            raise OSError("no connection")

        monkeypatch.setattr(try_module, "clip_try_status", unreadable)
        monkeypatch.setattr(try_module, "POLL_MAX_SECONDS", 0 if how == "time" else 60)
        await _FOLLOW(_Proxy(state), state._clip_try_closes)
    assert state.clip_try_panel["locked"] == ""


async def test_a_month_short_of_the_chain_never_turns_off_in_silence(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    second = _add(state, "La arepa sale lista")
    _follow(state, second)
    await _read(state)
    state.previews_left = 1
    panel = state.clip_try_panel
    assert panel["off"] == "1" and panel["line"] == (
        "Te queda 1 vista previa y estas 2 partes usan 2. Vuelven el próximo mes."
    )


# -- coming back, another business, the switches -----------------------------------------


async def test_coming_back_finds_the_live_try_on_the_server(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    _settle(world, GENERATED)
    state._clip_try_reset()  # a new visit: nothing kept on the screen
    await _read(state)
    assert state.clip_try_panel["label"] == "Ver la prueba"
    assert _previews_charged(world) == 1


async def test_another_business_gets_nothing_of_this_one(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    state._clip_try_own(uuid4(), uuid4())
    assert state._clip_try_runs == {} and state._clip_try_adopted() == 0


async def test_with_the_switch_off_nothing_is_read(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH)
    await _read(state)
    assert state.clip_try_panel == {} and state._clip_try_quotes == {}


# -- «Crear» adopts, and the screen counts what it charges ---------------------------------


@pytest.mark.parametrize("tried", [0, 1, 2])
async def test_the_review_counts_what_crear_charges(world: World, tried: int) -> None:
    state = _state()
    blocks = [_add(state, "Una arepa en la plancha"), _add(state, "La salsa cayendo")]
    await _read(state)
    for block in blocks[:tried]:
        state.clip_edit_block = block
        await _tap(state)
    await _read(state)
    paid = _previews_charged(world)
    assert paid == tried and state._clip_new_ai_parts() == 2 - tried
    review = state.clip_ai_review
    expected = {0: "Usa 2 vistas previas.", 1: "Usa 1 vista previa.", 2: ai_vm.ALL_TRIED_FOOT}[
        tried
    ]
    assert review["foot"].startswith(expected)
    await _create(state)
    assert state.create_error == ""
    # «Crear» charged exactly the parts the screen counted: the tried ones are adopted
    assert _previews_charged(world) - paid == 2 - tried


async def test_a_month_that_only_pays_thanks_to_the_try(world: World) -> None:
    state = _state()
    block = _add(state, "Una arepa en la plancha")
    _add(state, "La salsa cayendo")
    await _read(state)
    state.clip_edit_block = block
    await _tap(state)
    assert world.ledger is not None
    # the month: the try already paid and ONE vista previa more
    month = world.ledger.balance(tenant_id=TENANT_ID, brand_id=BRAND_ID)
    world.ledger._opening_previews += month.previews_left - 1
    await _read(state)
    assert state.previews_left == 1
    body, foot = ai_vm.create_reason(
        state._clip_ai_segments(),
        ai_vm.plans(state.clip_ai_parts),
        previews_left=state.previews_left,
        previews_quota=state.previews_quota,
        adopted=state._clip_try_adopted(),
    )
    assert (body, foot) == ("", "")
    await _create(state)
    assert state.create_error == ""


# -- what can go wrong on the way ----------------------------------------------------------


def _session(monkeypatch: pytest.MonkeyPatch, odd_call: int, answer: Any) -> None:
    """`_session_ids` answers `answer` (or raises it) on its call number `odd_call`."""
    calls = [0]

    async def session_ids(self: CreativeState) -> Any:
        calls[0] += 1
        if calls[0] != odd_call:
            return TENANT_ID, BRAND_ID, USER_ID
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(CreativeState, "_session_ids", session_ids)


async def test_a_send_that_breaks_never_stays_on_its_way(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    _session(monkeypatch, 2, RuntimeError("no session"))
    with pytest.raises(RuntimeError):
        await _tap(state)
    assert state._clip_try_sending == "" and _previews_charged(world) == 1
    assert state.clip_try_panel["status"] == ai_vm.TRY_STARTED_LINE.format(n=1)


async def test_a_touch_left_by_a_restart_is_dropped(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    state._clip_try_sending = state.clip_ai_parts[0]["uid"]
    state._clip_try_sending_token = "of another process"
    assert state.clip_try_panel["locked"] == ""
    await _read(state)
    assert state._clip_try_sending == ""


async def test_a_session_that_changes_while_reading_keeps_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    _session(monkeypatch, 2, (uuid4(), uuid4(), uuid4()))
    await _read(state)
    assert state._clip_try_quotes == {}


async def test_a_try_that_failed_while_away_is_said_and_gets_a_new_key(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    uid = state.clip_ai_parts[0]["uid"]
    first = state._clip_try_keys[uid][1]
    CreativeState.stop_clip_try.fn(state)
    _settle(world, FAILED)
    await _read(state)
    assert state.clip_try_panel["status"] == try_vm.failed_line(1)
    await _tap(state)
    assert state._clip_try_keys[uid][1] != first and len(world.repo.drafts) == 2


async def test_after_crear_nothing_of_its_tries_is_kept(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    _settle(world, GENERATED)
    await _create(state)
    assert state.create_error == ""
    assert state._clip_try_keys == {} and state._clip_try_runs == {}


async def test_an_adopted_try_spends_its_key(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    class Adopted(Exception):
        code = "ai_part_try_adopted"
        owner_message = "Esta prueba ya está en tu video."

    def adopted(*args: Any, **kw: Any) -> None:
        raise Adopted

    monkeypatch.setattr(try_module, "submit_clip_try", adopted)
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    assert state._clip_try_keys == {}
    assert state.clip_try_panel["status"] == Adopted.owner_message


@pytest.mark.parametrize("field", ["brief_must_mention", "brief_product_ref", "reference"])
async def test_what_changes_the_part_drops_the_quote(world: World, field: str) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    _settle(world, GENERATED)
    await _read(state)
    assert state._clip_try_adopted() == 1
    if field == "reference":
        state._clip_refs_put_product("p1", "Arepa", [_ONE])
    else:
        setattr(state, field, "otra cosa")
    assert state._clip_try_adopted() == 0


async def test_while_it_is_made_its_references_topic_and_quitar_wait(world: World) -> None:
    state = _state()
    block = _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    CreativeState.set_brief_topic.fn(state, "Otro tema")
    assert state.brief_topic == "Promoción de 2×1 los martes"
    state._clip_refs_put_product("p1", "Arepa", [_ONE])
    assert state.clip_refs == []
    assert state._clip_remove_ai_part(block) == []
    assert len(state.clip_ai_parts) == 1


async def test_a_quote_that_fails_in_passing_leaves_the_button_on(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*args: Any, **kw: Any) -> None:
        raise OSError("no connection")

    monkeypatch.setattr(try_module, "clip_try_reads", down)
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    panel = state.clip_try_panel
    assert panel["off"] == "" and panel["busy"] == "" and panel["status"]


async def test_no_video_to_show_is_said_and_can_be_asked_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(try_module, "clip_try_video", lambda tenant, draft: "")
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    _settle(world, GENERATED)
    await _read(state)
    await _tap(state)
    panel = state.clip_try_panel
    assert panel["status"] == try_vm.OPEN_FAILED_LINE and panel["off"] == ""


async def test_a_try_that_fails_afterwards_is_not_hidden_by_the_video_notice(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(try_module, "clip_try_video", lambda tenant, draft: "")
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    _settle(world, GENERATED)
    await _read(state)
    await _tap(state)
    assert state.clip_try_panel["status"] == try_vm.OPEN_FAILED_LINE
    _settle(world, FAILED)
    await _read(state)
    status = state.clip_try_panel["status"]
    assert status and status != try_vm.OPEN_FAILED_LINE


def _nodes(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for inner in node:
            yield from _nodes(inner)


def test_the_try_panel_mounts_the_player_and_gives_it_a_height() -> None:
    component = clip_editor_view._ai_try()
    # `on_mount` is a hook of the component, not one of its rendered props
    assert "__qClipPlayer" in str(component._get_all_hooks())
    tree = component.render()
    players = [str(n["props"]) for n in _nodes(tree) if "data-clip-src" in str(n.get("props", ""))]
    assert players and all("aspectRatio" in props and "9 / 16" in props for props in players)


async def test_status_and_video_are_read_of_this_business_only(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    ((draft_id, draft),) = world.repo.drafts.items()
    read = provider.clip_try_status(TENANT_ID, draft_id, content=world.content)
    assert read == (str(draft.status), "")
    # another business's draft is RLS's to hide (`*_db.py`); here, one that does not exist
    assert provider.clip_try_status(TENANT_ID, uuid4(), content=world.content) == ("", "")
    monkeypatch.setattr(part_review_provider, "_view", lambda tenant, key, kind: f"/r2media/{key}")
    video = SimpleNamespace(object_key="k", params={})
    store = SimpleNamespace(
        part_video=lambda *, tenant_id, part_id: video if tenant_id == TENANT_ID else None
    )
    assert provider.clip_try_video(TENANT_ID, draft_id, parts_store=store) == "/r2media/k"
    assert provider.clip_try_video(uuid4(), draft_id, parts_store=store) == ""


async def test_the_avatars_go_with_the_quote_and_the_touch(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    placements: list[dict[str, Any]] = [{"avatar_id": "a1", "seconds": 4}]
    monkeypatch.setattr(CreativeState, "_clip_avatar_placements", lambda self: list(placements))
    sent: list[Any] = []

    def reads(*args: Any, **kw: Any) -> dict[int, Any]:
        sent.append(kw["avatar_blocks"])
        return {at: provider.ClipTryRead(previews=1) for at in kw["entries"]}

    def submit(*args: Any, **kw: Any) -> None:
        sent.append(kw["avatar_blocks"])
        raise OSError("stop here")

    monkeypatch.setattr(try_module, "clip_try_reads", reads)
    monkeypatch.setattr(try_module, "submit_clip_try", submit)
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    assert sent[:2] == [placements, placements]
    placements[0]["seconds"] = 6
    assert state.clip_try_panel["label"] == ai_vm.TRY_LABEL  # the quote was for the other


async def test_a_late_send_of_an_earlier_visit_leaves_the_new_poll_alone(world: World) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    earlier = state._clip_try_closes
    CreativeState.stop_clip_try.fn(state)
    await _read(state)  # the new visit finds the try and polls it
    state._clip_try_token = "the new poll"
    await _FOLLOW(_Proxy(state), earlier)
    assert state.clip_try_panel["locked"] == "1"
    state._clip_try_token = ""  # nobody polls: let go
    await _FOLLOW(_Proxy(state), earlier)
    assert state.clip_try_panel["locked"] == ""


async def test_a_session_that_breaks_before_the_poll_leaves_nothing_locked(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    await _tap(state)
    _session(monkeypatch, 1, RuntimeError("no session"))
    await _FOLLOW(_Proxy(state), state._clip_try_closes)
    assert state.clip_try_panel["locked"] == ""


async def test_a_good_read_takes_the_passing_failure_away(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = try_module.clip_try_reads

    def down(*args: Any, **kw: Any) -> None:
        raise OSError("no connection")

    monkeypatch.setattr(try_module, "clip_try_reads", down)
    state = _state()
    _add(state, "Una arepa en la plancha")
    await _read(state)
    assert state.clip_try_panel["status"]
    monkeypatch.setattr(try_module, "clip_try_reads", real)
    await _read(state)
    assert state.clip_try_panel["status"] == ""


async def test_the_review_reads_again_after_a_passing_failure(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = try_module.clip_try_reads
    calls: list[int] = []

    def flaky(*args: Any, **kw: Any) -> Any:
        calls.append(1)
        if len(calls) < 3:
            raise OSError("no connection")
        return real(*args, **kw)

    monkeypatch.setattr(try_module, "RETRY_SECONDS", 0)
    state = _state()
    _add(state, "Una arepa en la plancha")
    monkeypatch.setattr(try_module, "clip_try_reads", flaky)
    await CreativeState.refresh_clip_try_review.fn(_Proxy(state))
    assert len(calls) == 3 and state._clip_try_quotes
    calls.clear()
    monkeypatch.setattr(try_module, "clip_try_reads", lambda *a, **k: (calls.append(1), {}[0]))
    state._clip_try_quotes = {}
    await CreativeState.refresh_clip_try_review.fn(_Proxy(state))
    assert len(calls) == 3  # no more than two more tries


@pytest.mark.parametrize("tried", [0, 1])
async def test_a_short_month_turns_crear_off_without_the_tried_parts(
    world: World, tried: int
) -> None:
    state = _state()
    blocks = [_add(state, "Una arepa en la plancha"), _add(state, "La salsa cayendo")]
    await _read(state)
    for block in blocks[:tried]:
        state.clip_edit_block = block
        await _tap(state)
    await _read(state)
    state.previews_left = 1
    body, foot = state._clip_month_block()
    if tried:
        assert (body, foot) == ("", "")
    else:
        assert body == (
            "Crear tu video usa 2 vistas previas y este mes te queda 1. Quita 1 parte con IA, "
            "prueba una sola o espera al próximo mes, cuando vuelven tus "
            f"{state.previews_quota} vistas previas."
        )
        assert foot


async def test_leaving_the_editor_stops_the_retries(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state()
    _add(state, "Una arepa en la plancha")
    calls: list[int] = []

    def down_and_left(*args: Any, **kw: Any) -> Any:
        calls.append(1)
        state._clip_try_closes += 1  # what `stop_clip_try` counts, while this read runs
        raise OSError("no connection")

    monkeypatch.setattr(try_module, "RETRY_SECONDS", 0)
    monkeypatch.setattr(try_module, "clip_try_reads", down_and_left)
    await CreativeState.refresh_clip_try_review.fn(_Proxy(state))
    assert len(calls) == 1
