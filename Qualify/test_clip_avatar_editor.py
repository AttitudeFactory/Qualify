"""m-25112921 «+ Avatar» rescued onto main: the pure rules and words of an avatar block, the
«Agregar» option («Avatar · Pronto» while both switches are off), the Clip's wait in
«Por aprobar» (`clip_wait` in its 5 states, «Intentar de nuevo» behind its question,
«Quitar avatar»), the provider's wrappers and `FAILURE_INFO`.

Offline and free: `ClipAvatarService` is always a double; no vendor, worker or database."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from qualify_api.creative import clip_avatar as server
from qualify_api.creative.clip_avatar import BlockWait, ClipAvatarRefused, ClipWait

from . import clip_avatar_vm as vm
from . import clip_editor_view as view
from . import clip_wait_state as wait_module
from . import creative_provider as provider
from . import editor_preview_contract as contract
from .clip_wait_state import ClipWaitState
from .creative_vm import FAILURE_INFO, failure_vm
from .test_generator_campaign import _Proxy

_TENANT = UUID("a0000000-0000-4000-8000-000000000001")
_BRAND = UUID("c0000000-0000-4000-8000-000000000003")
_USER = UUID("d0000000-0000-4000-8000-000000000004")
_SCRIPT = "Hola, ven a probar el 2×1 de los martes."


@pytest.fixture
def switches_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(server.PRESENTER_SWITCH, raising=False)
    monkeypatch.delenv(server.ANIMATED_SWITCH, raising=False)


@pytest.fixture
def presenter_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(server.PRESENTER_SWITCH, "1")
    monkeypatch.delenv(server.ANIMATED_SWITCH, raising=False)


# -- «Agregar»'s option -------------------------------------------------------------------


def test_add_option_says_both_words_and_is_off_while_both_switches_are_off() -> None:
    option = vm.add_option(False, False)
    assert option == {
        "label": "Avatar · Pronto",
        "aria": "Avatar · Pronto",
        "disabled": True,
    }
    assert option["label"] != vm.SOON  # never «Pronto» alone


@pytest.mark.parametrize(("presenter", "animated"), [(True, False), (False, True), (True, True)])
def test_add_option_is_plain_avatar_when_either_switch_is_on(
    presenter: bool, animated: bool
) -> None:
    assert vm.add_option(presenter, animated) == {
        "label": "Avatar",
        "aria": "Avatar",
        "disabled": False,
    }


def test_each_kind_off_is_proximamente_and_both_off_is_the_whole_avatar() -> None:
    rows = vm.kind_rows({"presenter": True, "animated": False}, "presenter")
    assert [(r["label"], r["off"], r["soon"]) for r in rows] == [
        ("Presentador", "", ""),
        ("Avatar animado", "1", "Pronto"),
    ]
    assert vm.add_reason({}, count=0, used=0, cap=3) == vm.ALL_SOON_NOTE
    assert vm.first_enabled({"presenter": False, "animated": True}) == "animated"


def test_the_button_of_a_switched_off_kind_is_disabled_and_sends_no_event() -> None:
    kind = view.S.clip_avatar_kind_rows[0]
    button = view._avatar_kind_button(view.S.clip_avatar_chosen["id"], kind)
    choice = button.render()["children"][0]
    assert '["off"]' in choice["cond_state"]
    off, on = str(choice["true_value"]), str(choice["false_value"])
    assert '"aria-disabled":"true"' in off and "q-button-off" in off
    assert "disabled:true" not in off  # never the native one: a screen reader reaches it
    assert "onClick" not in off
    assert "set_clip_avatar_field" in on and "disabled" not in on


def _conds(node: object) -> Iterator[dict]:
    """Every `rx.cond` of a rendered tree."""
    if isinstance(node, dict):
        if "cond_state" in node:
            yield node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from _conds(child)


def test_the_panel_renders_the_quota_line() -> None:
    (cond,) = [
        c for c in _conds(view._avatar_panel().render()) if '["quota"]' in str(c["cond_state"])
    ]
    # `!= ""` compiles to `!(… === "")`: the line is in the branch of a non-empty value
    assert cond["cond_state"].startswith("!(") and '=== ""' in cond["cond_state"]
    assert '["quota"]' in str(cond["true_value"])
    assert '["quota"]' not in str(cond["false_value"])


# -- the words ----------------------------------------------------------------------------


def test_the_waiting_text_and_the_retry_question() -> None:
    assert vm.LEARNING_LINE == (
        "Tu avatar está aprendiendo a decirlo. Tarda unos minutos; te avisamos."
    )
    assert vm.RETRY == "Intentar de nuevo" and vm.REMOVE == "Quitar avatar"
    assert vm.retry_cost(5) == "Usa 1 vista previa y 1 de tus 5 avatares de hoy."
    # the 3 is the server's cap, not a number written by hand
    assert (
        vm.retry_cost(server.AVATAR_DAILY_CAP) == "Usa 1 vista previa y 1 de tus 3 avatares de hoy."
    )
    assert not hasattr(vm, "RETRY_CONFIRM")  # D5: no confirmation window


def test_the_tickets_exact_words() -> None:
    assert vm.SCRIPT_LABEL == "Escribe lo que dirá tu avatar"
    assert vm.VOICE_LABEL == "Elige la voz"
    assert vm.KIND_LABELS == {"presenter": "Presentador", "animated": "Avatar animado"}
    assert vm.block_use_line(18) == "Este bloque usa unos 18 segundos de tu cupo de video."
    assert vm.block_use_line(1) == "Este bloque usa 1 segundo de tu cupo de video."
    assert vm.TOO_LONG_LINE == "El guion es muy largo: tu avatar puede hablar hasta 30 segundos."


def test_the_dropped_words() -> None:
    assert vm.DROPPED_LINE == "Tus avatares se quitaron: solo se pueden poner en «Arma tu video»."
    assert vm.DRAFT_KEPT_LINE == (
        "Guardamos lo que escribiste de tu avatar. Toca «Avatar» para seguir."
    )


def test_todays_cap_is_the_servers_never_a_three_by_hand() -> None:
    assert vm.daily_left_line(1, 3) == "Hoy puedes crear 2 avatares más."
    assert vm.daily_left_line(3, 3) == (
        "Ya creaste tus 3 avatares de hoy. Mañana puedes crear más."
    )
    assert vm.add_reason({"presenter": True}, count=0, used=3, cap=3) == vm.daily_left_line(3, 3)
    assert vm.add_reason({"presenter": True}, count=0, used=3, cap=3, read=False) == ""


# -- the timeline: any join beside an avatar --------------------------------------------------


def test_no_join_beside_an_avatar_is_forced_to_a_cut() -> None:
    """The server took the «only Corte» rule away (`clip_avatar` allows any join), so the
    view-model keeps no such rule and the avatar's stretch carries no join of its own."""
    assert not hasattr(vm, "CUT_ONLY") and not hasattr(vm, "forced_cut")
    item = vm.track_item({"uid": "a", "seconds": "6"}, 1)
    assert "join" not in item and item["speed"] == 1.0 and item["dur"] == 6.0
    # the old anchoring code (`with_avatars`, `anchored`, `remap`…) is gone: the avatar is a
    # token of the Clip's order like an AI part's
    for gone in ("with_avatars", "anchored", "remap", "anchor_at", "media_item", "position"):
        assert not hasattr(vm, gone)


def test_the_avatar_is_a_block_at_the_seconds_the_owner_gave_it() -> None:
    item = vm.track_item({"uid": "a", "kind": "presenter", "script": "", "seconds": "9"}, 2)
    assert item["kind"] == vm.KIND and item["key"] == vm.placeholder_key("a")
    assert item["id"] == vm.token_of("a") == vm.placeholder_key("a")
    assert vm.token_uid(item["id"]) == "a"  # type: ignore[arg-type]
    assert item["dur"] == 9.0 and item["avatar_n"] == 2
    assert vm.MAX_SECONDS == server.AVATAR_BLOCK_MAX_SECONDS == vm.SECONDS_MAX


def test_the_estimate_the_fit_line_and_the_long_warning() -> None:
    assert vm.estimate("") == 1
    assert vm.estimate("x" * 15) == 1 and vm.estimate("x" * 16) == 2
    assert vm.fit_line(5) == "Caben unos 75 caracteres en 5 s"
    entry = {"uid": "a", "script": "x" * 160, "seconds": "5"}
    assert vm.text_problem(entry) == "Tu texto dura unos 11 s. Acórtalo o estira el bloque."
    assert vm.text_problem({**entry, "seconds": "11"}) == ""
    assert vm.text_problem({**entry, "script": ""}) == ""
    assert vm.start_seconds("") == 5 and vm.start_seconds("x" * 31) == 3
    assert [vm.clamp_seconds(v) for v in (0, 1, 7.4, 99, "x")] == [1, 1, 7, 30, 5]


def test_the_bars_run_from_1_to_30_s_and_say_it() -> None:
    fields = vm.handle_fields(1, 5, start_s=2.0, clip_seconds=10.0)
    assert fields["start_min"] == "1" and fields["end_max"] == "30"
    assert fields["start_now"] == "5"
    assert fields["end_text"] == "5 segundos, del segundo 2 al 7 de tu video"
    assert "barra de inicio" in fields["start_handle"] and "tirador" not in fields["end_handle"]
    data = json.loads(fields["secs_data"])
    assert data["cap"] == 30 and data["words"]
    # 60 s of video bound the bars: 55 s laid, this block 5 s → at most 10 s
    assert vm.handle_fields(1, 5, start_s=0, clip_seconds=55.0)["end_max"] == "10"


def test_avatar_rules_before_crear() -> None:
    on = {"presenter": True, "animated": False}
    entry = {"uid": "a", "kind": "presenter", "script": "Hola", "prompt": "una chef",
             "seconds": "5"}  # fmt: skip
    seg = contract.SourceSegment
    own = (seg("t/x/p.mp4", 0.0, 5.0, 1.0, 0), seg(vm.placeholder_key("a"), 0.0, 5.0, 1.0, 0))
    common = {"enabled": on, "brand_ready": False, "used": 0, "cap": 3}
    assert vm.track_problem([entry], own, [], **common) == ("", "")
    # a text longer than its block waits
    long = {**entry, "script": "x" * 160}
    assert vm.track_problem([long], own, [], **common)[0].startswith("Tu texto dura unos 11 s")
    # today's cap, with what is already on the video
    assert vm.track_problem([entry], own, [], **{**common, "used": 3})[0] == (
        server.FIRST_CREATE_DAILY_CAP_TEXT
    )
    # a «Sigue a la anterior» right after the avatar
    text, _uid = vm.track_problem([entry], own, [], extend_after=True, **common)
    assert text == vm.EXTEND_AFTER_AVATAR
    assert vm.extend_follows_avatar(
        [{"key": vm.placeholder_key("a")}, {"key": "ai_part:0"}], [{"mode": "extend"}]
    )
    assert not vm.extend_follows_avatar(
        [{"key": vm.placeholder_key("a")}, {"key": "ai_part:0"}], [{"mode": "reference"}]
    )


def test_an_animated_avatar_is_the_brands_and_never_asks_for_an_image() -> None:
    # PR A: no own upload — the brand's avatar speaks, or the brand has none yet
    on = {"animated": True}
    entry = {"kind": "animated", "script": "Hola", "brand": "", "image_key": "", "rights": ""}
    assert vm.step_problem(entry, 1, enabled=on, brand_ready=False) == vm.NO_BRAND_LINE
    assert vm.step_problem(entry, 1, enabled=on, brand_ready=True) == ""
    assert vm.entry_problem(entry, enabled=on, brand_ready=False) == vm.NO_BRAND_LINE
    assert vm.request_fields(entry) == {
        "kind": "animated",
        "script": "Hola",
        "voice_id": None,
        "use_brand_avatar": True,
    }
    assert vm.NO_BRAND_LINE == "Tu marca todavía no tiene avatar. Créalo en Tu marca y vuelve aquí."
    assert vm.BRAND_LINE == "Habla el avatar de tu marca."


def test_the_block_lasts_what_the_text_lasts_and_the_bars_are_the_time_to_speak() -> None:
    # a text of 4 s with 10 s of time to speak: the block is 4 s (the server builds the video
    # with the estimate), the bars keep their 10 s and there is no warning
    entry = {"uid": "a", "script": "x" * 60, "seconds": "10"}
    assert vm.estimate("x" * 60) == 4 and vm.block_seconds(entry) == 4
    assert vm.track_item(entry, 1)["dur"] == 4.0
    assert vm.text_problem(entry) == ""
    assert vm.fit_line(10) == "Caben unos 150 caracteres en 10 s"
    assert vm.USED_LINE.format(e=4, s=10) == "Llevas unos 4 s de 10 s."
    # no text: the bars' seconds
    assert vm.block_seconds({"uid": "a", "script": " ", "seconds": "7"}) == 7
    # the bars below the estimate: the block still shows the estimate, with the long warning
    short = {**entry, "seconds": "2"}
    assert vm.block_seconds(short) == 4 and vm.text_problem(short).startswith(
        "Tu texto dura unos 4"
    )
    assert vm.text_problem(short, 2) == (
        "El texto del avatar 2 dura unos 4 s. Acórtalo o estira el bloque."
    )
    assert vm.GIVE_LABEL.format(e=4) == "Darle 4 s"
    assert vm.give_seconds(short, 6.0) == 4
    # no room for it inside the video's 60 s: nothing is offered
    assert vm.give_seconds({**short, "script": "x" * 600}, 60.0) == 0


# -- «Por aprobar»: `clip_wait` in its 5 states ----------------------------------------------


def _wait(state: str, *, block_state: str = "creating", actions: tuple[str, ...] = ()) -> ClipWait:
    block = BlockWait(
        block_id=uuid4(),
        slot=1,
        at=1,
        kind="presenter",
        state=block_state,  # type: ignore[arg-type]
        seconds_estimate=6,
        failure_code="timeout" if block_state == "failed" else None,
        owner_text=server.BLOCK_TIMEOUT_TEXT if block_state == "failed" else None,
        actions=actions,
    )
    return ClipWait(
        clip_id=uuid4(),
        clip_status="drafting" if state not in ("ready", "failed") else "generated",
        state=state,  # type: ignore[arg-type]
        owner_text=f"words of {state}",
        blocks=(block,),
        wait_until=datetime(2026, 11, 28, 20, 40, tzinfo=UTC) if state == "block_failed" else None,
        needs_attention=state == "block_failed",
    )


@pytest.mark.parametrize(
    ("state", "polls", "label", "tone"),
    [
        ("waiting_blocks", "1", "Creando tu avatar", "info"),
        ("assembling", "1", "Armando tu video", "info"),
        ("block_failed", "", "Necesita tu atención", "warn"),
        ("ready", "", "Listo", "ok"),
        ("failed", "", "No se pudo crear", "error"),
    ],
)
def test_each_wait_state_on_the_card(state: str, polls: str, label: str, tone: str) -> None:
    card = vm.wait_card(_wait(state))
    assert (card["polls"], card["label"], card["tone"]) == (polls, label, tone)
    expected = vm.LEARNING_LINE if state == "waiting_blocks" else f"words of {state}"
    assert card["text"] == expected


def test_the_poll_stops_on_block_failed_ready_and_failed() -> None:
    assert vm.polls("waiting_blocks") and vm.polls("assembling")
    for state in ("block_failed", "ready", "failed"):
        assert not vm.polls(state)
    posts = [
        SimpleNamespace(post_id="1", card_state="drafting", kind="video"),
        SimpleNamespace(post_id="2", card_state="review", kind="video"),
        SimpleNamespace(post_id="3", card_state="drafting", kind="image"),
    ]
    assert wait_module.waiting_ids(posts) == ["1"]


def test_a_card_that_cannot_be_read_keeps_its_state_and_the_poll_goes_on() -> None:
    state = ClipWaitState()
    card = vm.wait_card(_wait("block_failed"))
    state.cards = {"c": card}
    state.blocks = [{"clip_id": "c", "block_id": "b", "state": "failed"}]
    assert not state._polling()
    state._show({"c": {}})
    assert state.cards == {"c": card} and state.blocks[0]["block_id"] == "b"
    assert state._polling()


# -- both switches off: no avatar read at all ---------------------------------------------------


def _forbid_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def day(*a: object, **k: object) -> None:
        calls.append("clip_avatar_day")
        raise AssertionError("clip_avatar_day read with both switches off")

    def waits(*a: object, **k: object) -> None:
        calls.append("clip_waits")
        raise AssertionError("clip_waits read with both switches off")

    def service() -> None:
        calls.append("clip_avatar_service")
        raise AssertionError("the avatar service was built with both switches off")

    monkeypatch.setattr(wait_module, "clip_avatar_day", day)
    monkeypatch.setattr(wait_module, "clip_waits", waits)
    monkeypatch.setattr(provider, "clip_avatar_service", service)
    return calls


async def test_with_both_switches_off_the_wait_reads_and_polls_nothing(
    switches_off: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _forbid_reads(monkeypatch)

    class _Spy:
        def avatar_daily_left(self, **kw: object) -> None:
            calls.append("avatar_daily_left")
            raise AssertionError("avatar_daily_left read with both switches off")

    monkeypatch.setattr(provider, "clip_avatar_service", lambda: _Spy())
    state = ClipWaitState()
    events = [e async for e in ClipWaitState.watch.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert events == [] and calls == []
    assert state.cards == {} and state.blocks == [] and state._token == ""
    # the provider's own reads stop at the switches too
    reads = provider.clip_avatar_reads(_TENANT, _BRAND)
    assert not any(reads.enabled.values()) and calls == []
    assert wait_module.clip_avatar_kinds() == {"presenter": False, "animated": False}


async def test_with_a_switch_on_the_wait_reads_the_day_and_the_cards(
    presenter_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(wait_module, "clip_avatar_day", lambda t: seen.append("day") or (1, 3))
    monkeypatch.setattr(wait_module, "clip_waits", lambda t, ids: seen.append("waits") or {})

    async def ids(self: ClipWaitState) -> tuple[UUID | None, list[str]]:
        return _TENANT, ["1"]

    monkeypatch.setattr(ClipWaitState, "_ids", ids)
    state = ClipWaitState()
    [e async for e in ClipWaitState.watch.fn(_Proxy(state))]  # type: ignore[arg-type]
    assert seen == ["day", "waits"]
    assert (state.day_left, state.day_cap) == (2, 3)


# -- «Intentar de nuevo» asks first --------------------------------------------------------------


def _failed_row(clip: str, block: str) -> dict[str, str]:
    return {"clip_id": clip, "block_id": block, "state": "failed", "retry": "1", "remove": "1"}


class _WaitProxy(_Proxy):
    async def get_state(self, cls: type) -> object:
        return SimpleNamespace(session_tenant_id=str(_TENANT))


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    """`self.get_state(AuthState)` of a state reached through the proxy's `__getattr__`."""
    monkeypatch.setattr(wait_module, "clip_retry_previews", lambda t: None)

    async def get_state(self: ClipWaitState, cls: type) -> object:
        return SimpleNamespace(session_tenant_id=str(_TENANT))

    monkeypatch.setattr(ClipWaitState, "get_state", get_state)


async def test_retry_goes_through_once_without_a_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip, block = str(uuid4()), str(uuid4())
    done: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    monkeypatch.setattr(wait_module, "retry_clip_avatar", lambda t, u, c, b: done.append((c, b)))
    state = ClipWaitState()
    state.blocks = [_failed_row(clip, block)]
    state.day_left = 2
    proxy = _WaitProxy(state)
    events = [e async for e in ClipWaitState.retry.fn(proxy, clip, block)]  # type: ignore[arg-type]
    assert done == [(UUID(clip), UUID(block))]
    assert ClipWaitState.watch in events and state.announcement == vm.RETRIED_LINE
    assert state.day_left == 1 and state.busy_block == ""
    # a second tap (the card still on screen): nothing to retry any more, no second charge
    [e async for e in ClipWaitState.retry.fn(proxy, clip, block)]  # type: ignore[arg-type]
    assert len(done) == 1


async def test_a_tap_while_one_runs_does_not_charge_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip, block = str(uuid4()), str(uuid4())
    done: list[object] = []
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    monkeypatch.setattr(wait_module, "retry_clip_avatar", lambda *a: done.append(a))
    state = ClipWaitState()
    state.blocks = [_failed_row(clip, block)]
    state.busy_block = block  # the first tap is in flight
    [e async for e in ClipWaitState.retry.fn(_WaitProxy(state), clip, block)]  # type: ignore[arg-type]
    assert done == []


@pytest.mark.parametrize(
    ("day_left", "queue_on", "expected"),
    [
        (0, True, vm.retry_spent(3)),
        (2, False, vm.queue_off_text()),
        (0, False, vm.queue_off_text()),
        (2, True, ""),
        (-1, True, ""),  # not read: the server decides
    ],
)
async def test_an_off_retry_says_why_and_never_calls_the_server(
    day_left: int, queue_on: bool, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip, block = str(uuid4()), str(uuid4())
    done: list[object] = []
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    monkeypatch.setattr(wait_module, "retry_clip_avatar", lambda *a: done.append(a))
    state = ClipWaitState()
    state.blocks = [_failed_row(clip, block)]
    state.day_left, state.queue_on = day_left, queue_on
    assert state.retry_off == expected
    [e async for e in ClipWaitState.retry.fn(_WaitProxy(state), clip, block)]  # type: ignore[arg-type]
    assert (done == []) is bool(expected)


def test_the_queue_off_text_on_this_card_points_to_removing_the_avatar() -> None:
    from qualify_api.creative.queue_dispatch import QUEUE_OFF_TEXT

    assert (
        vm.queue_off_text()
        == vm.QUEUE_OFF_AVATAR_TEXT
        == (
            "Ahora no podemos crear avatares. Inténtalo más tarde, o quita el avatar y armamos tu "
            "video con lo demás."
        )
    )
    assert vm.QUEUE_OFF_AVATAR_TEXT != QUEUE_OFF_TEXT  # the server's text stays for the rest
    state = ClipWaitState()
    state.day_cap = 3
    assert state.retry_note == "Usa 1 vista previa y 1 de tus 3 avatares de hoy."
    state.queue_on = False
    assert state.retry_note == vm.QUEUE_OFF_AVATAR_TEXT


@pytest.mark.parametrize(
    ("code", "text"),
    [
        ("queue_off", vm.queue_off_text()),
        ("too_long", server.TOO_LONG_TEXT),
        ("kind_change", server.KIND_CHANGE_TEXT),
        ("switched_off", server.FIRST_CREATE_SWITCHED_OFF_TEXT),
        ("block_not_failed", server.BLOCK_NOT_FAILED_TEXT),
    ],
)
def test_each_refusal_has_its_text(code: str, text: str) -> None:
    exc = ClipAvatarRefused(code, "")
    assert vm.action_refusal_text(exc).startswith(text)


def test_the_days_cap_refusal_says_what_the_row_says_not_the_servers_words() -> None:
    exc = server.AvatarDailyCapReached(used=3)
    assert vm.action_refusal_text(exc, 3) == vm.retry_spent(3)
    assert vm.action_refusal_text(exc, 3) != server.DAILY_CAP_TEXT  # «video guardado»: false here


def test_not_enough_creations_has_its_own_words() -> None:
    from qualify_api.creative.creations import NotEnoughCreations

    short = NotEnoughCreations(videos=18, videos_left=0, video_in_seconds=True)
    assert vm.action_refusal_text(short) == vm.NOT_ENOUGH_SECONDS_TEXT
    assert vm.NOT_ENOUGH_SECONDS_TEXT == (
        "No te alcanzan los segundos de video de este mes para crear este avatar. No usamos "
        "ninguna vista previa. Quítalo y armamos tu video con lo demás."
    )


def test_the_remove_button_matches_the_servers_words() -> None:
    assert vm.REMOVE == "Quitar avatar" and "Quitar avatar" in server.KIND_CHANGE_TEXT
    assert vm.REMOVE_NOTE == "Gratis. Armamos tu video con lo demás."
    assert vm.LANDED_BLOCK_FAILED == (
        "Uno de tus avatares no se pudo crear. Entra a Por aprobar para intentarlo de nuevo "
        "o quitarlo."
    )


def test_a_failed_avatar_is_said_once_when_it_arrives() -> None:
    wait, fail = "waiting_blocks", "block_failed"
    assert wait_module.landed({"c": wait}, {"c": fail}) == ["c"]
    # already failed on the next read (or when the list opens): not said again
    assert wait_module.landed({"c": fail}, {"c": fail}) == []
    assert wait_module.landed({}, {"c": fail}) == []
    assert wait_module.landed({"c": "assembling"}, {"c": "ready"}) == ["c"]


async def test_a_failure_that_arrives_writes_the_notice_and_toasts_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = str(uuid4())
    failed = vm.wait_card(_wait("block_failed"))
    reads = [{clip: {"card": failed, "blocks": []}}]
    monkeypatch.setattr(wait_module, "clip_avatar_day", lambda t: (0, 3))
    monkeypatch.setattr(wait_module, "clip_waits", lambda t, ids: reads.pop(0))

    async def ids(self: ClipWaitState) -> tuple[UUID | None, list[str]]:
        return _TENANT, [clip]

    monkeypatch.setattr(ClipWaitState, "_ids", ids)
    monkeypatch.setattr(wait_module, "clip_avatar_kinds", lambda: {"presenter": True})
    state = ClipWaitState()
    state._states = {clip: "waiting_blocks"}
    state.cards = {clip: vm.wait_card(_wait("waiting_blocks"))}
    events = [e async for e in ClipWaitState.watch.fn(_Proxy(state))]  # type: ignore[arg-type]
    # the toast is the one that says it (a polite live region): never twice. No block
    # came with the read, so there is no button to name
    words = json.dumps(vm.LANDED_BLOCK_FAILED)[1:-1].replace("\\", "\\\\")
    assert words in str(events[0]) and state.announcement == ""
    assert len(events) == 2  # the warning toast and the browser's notification, no reload


def test_a_clip_with_no_avatars_leaves_nothing_in_the_state_and_its_box_is_guarded() -> None:
    from .clip_wait_ui import clip_wait_box

    state = ClipWaitState()
    state._show({})  # the server answered None for it: it is left out of the read
    assert state.cards == {} and state.blocks == []
    assert (
        wait_module.waiting_ids([SimpleNamespace(post_id="1", card_state="review", kind="video")])
        == []
    )
    # the box draws only when the id is in `cards`: a `cond` on `cards.contains(id)`
    box = clip_wait_box("not-a-clip")
    rendered = str(box)
    assert "cards" in rendered and "?" in rendered  # a ternary on `cards`, else nothing


async def test_a_refusal_stays_in_the_row_and_the_cap_turns_the_button_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip, block = str(uuid4()), str(uuid4())
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)

    def refused(*a: object) -> None:
        raise server.AvatarDailyCapReached(used=3)

    monkeypatch.setattr(wait_module, "retry_clip_avatar", refused)
    state = ClipWaitState()
    state.blocks = [_failed_row(clip, block)]
    state.day_left = 1
    events = [e async for e in ClipWaitState.retry.fn(_WaitProxy(state), clip, block)]  # type: ignore[arg-type]
    # said once, by the toast; the button's note shows it, the row keeps no second copy
    assert state.refusals == {} and state.announcement == ""
    assert sum("toast" in str(e).lower() for e in events) == 1
    assert state.day_left == 0 and state.retry_off == vm.retry_spent(3)
    assert state.retry_note == vm.retry_spent(3)


async def test_any_other_refusal_stays_in_the_row(monkeypatch: pytest.MonkeyPatch) -> None:
    clip, block = str(uuid4()), str(uuid4())
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)

    def refused(*a: object) -> None:
        raise ClipAvatarRefused("block_not_failed", server.BLOCK_NOT_FAILED_TEXT)

    monkeypatch.setattr(wait_module, "retry_clip_avatar", refused)
    state = ClipWaitState()
    state.blocks = [_failed_row(clip, block)]
    [e async for e in ClipWaitState.retry.fn(_WaitProxy(state), clip, block)]  # type: ignore[arg-type]
    assert state.refusals == {block: server.BLOCK_NOT_FAILED_TEXT}


@pytest.mark.parametrize("retry", [False])
async def test_remove_runs_only_what_the_card_offers(
    retry: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip, block = str(uuid4()), str(uuid4())
    done: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    monkeypatch.setattr(wait_module, "remove_clip_avatar", lambda t, u, c, b: done.append((c, b)))
    state = ClipWaitState()
    proxy = _WaitProxy(state)
    state.blocks = [{**_failed_row(clip, block), "remove": ""}]
    [e async for e in ClipWaitState._act(proxy, clip, block, retry)]  # type: ignore[arg-type]
    assert done == []
    state.blocks = [_failed_row(clip, block)]
    events = [e async for e in ClipWaitState._act(proxy, clip, block, retry)]  # type: ignore[arg-type]
    assert done == [(UUID(clip), UUID(block))] and state.announcement == vm.WAIT_REMOVED_LINE
    assert "{" not in state.announcement  # never the editor's «{n}» template
    assert ClipWaitState.watch in events


def test_no_module_name_of_the_avatar_view_model_is_assigned_twice() -> None:
    """`REMOVED_LINE` was defined twice (the card's and the editor's): the second one
    silently replaced the first. A name assigned twice at module level fails here."""
    import ast
    from pathlib import Path

    tree = ast.parse(Path(vm.__file__).read_text(encoding="utf-8"))
    seen: dict[str, int] = {}
    for node in tree.body:
        targets = (
            node.targets
            if isinstance(node, ast.Assign)
            else [node.target]
            if isinstance(node, ast.AnnAssign) and node.value is not None
            else []
        )
        for target in targets:
            if isinstance(target, ast.Name):
                seen[target.id] = seen.get(target.id, 0) + 1
    assert [name for name, count in seen.items() if count > 1] == []


async def test_an_action_refused_says_the_servers_words(monkeypatch: pytest.MonkeyPatch) -> None:
    clip, block = str(uuid4()), str(uuid4())
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)

    def refused(*a: object) -> None:
        raise ClipAvatarRefused("clip_not_waiting", server.CLIP_NOT_WAITING_TEXT)

    monkeypatch.setattr(wait_module, "retry_clip_avatar", refused)
    state = ClipWaitState()
    state.blocks = [_failed_row(clip, block)]
    events = [e async for e in ClipWaitState._act(_WaitProxy(state), clip, block, True)]  # type: ignore[arg-type]
    toasts = [str(e) for e in events if "toast" in str(e).lower()]
    words = json.dumps(server.CLIP_NOT_WAITING_TEXT)[1:-1].replace("\\", "\\\\")
    assert len(toasts) == 1 and words in toasts[0] and state.announcement == ""
    assert vm.action_refusal_text(RuntimeError("x")) == vm.ACTION_FAILED


# -- the provider's wrappers ---------------------------------------------------------------------


def test_the_provider_reads_with_a_service_double(presenter_on: None) -> None:
    service = SimpleNamespace(
        avatar_daily_left=lambda tenant_id: (1, 3),
        brand_avatar_ready=lambda tenant_id, brand_id: True,
        avatar_quota=lambda tenant_id, brand_id: None,
    )
    reads = provider.clip_avatar_reads(_TENANT, _BRAND, service=service)
    assert reads.enabled == {"presenter": True, "animated": False}
    assert (reads.used, reads.cap, reads.brand_ready, reads.read) == (1, 3, True, True)

    def broken(**kw: object) -> None:
        raise RuntimeError("down")

    unread = provider.clip_avatar_reads(
        _TENANT, _BRAND, service=SimpleNamespace(avatar_daily_left=broken)
    )
    assert unread.read is False  # our own failure never stops «+ Avatar»
    assert provider.clip_avatar_day(_TENANT, service=service) == (1, 3)
    assert (
        provider.clip_avatar_day(_TENANT, service=SimpleNamespace(avatar_daily_left=broken)) is None
    )


def test_a_failed_avatar_shows_its_words_its_buttons_and_until_when(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(provider, "business_zone", lambda _t: ZoneInfo("America/Bogota"))
    wait = _wait("block_failed", block_state="failed", actions=("retry", "remove"))
    read = provider.clip_waits(
        _TENANT, [str(wait.clip_id), "not-an-id"],
        service=SimpleNamespace(clip_wait=lambda tenant_id, clip_id: wait),
    )  # fmt: skip
    (item,) = read.values()
    assert item["card"]["until"] == (
        "Si no eliges antes del sábado 28 de noviembre a las 3:40 p. m., no armamos este "
        "video y te devolvemos sus vistas previas."
    )
    (row,) = item["blocks"]
    assert row["name"] == "Avatar 1 · Presentador" and row["text"] == server.BLOCK_TIMEOUT_TEXT
    assert (row["retry"], row["remove"]) == ("1", "1")
    assert (
        provider.clip_waits(
            _TENANT, [str(uuid4())], service=SimpleNamespace(clip_wait=lambda **_: None)
        )
        == {}
    )


def test_the_provider_actions_go_to_the_service() -> None:
    clip, block = uuid4(), uuid4()
    seen: list[dict[str, object]] = []
    service = SimpleNamespace(
        retry_block=lambda **kw: seen.append(kw) or kw["block_id"],
        remove_block=lambda **kw: seen.append(kw) or True,
    )
    assert provider.retry_clip_avatar(_TENANT, _USER, clip, block, service=service) == block
    assert provider.remove_clip_avatar(_TENANT, _USER, clip, block, service=service) is True
    expected = {"tenant_id": _TENANT, "user_id": _USER, "clip_id": clip, "block_id": block}
    assert seen == [expected, expected]


# -- FAILURE_INFO ----------------------------------------------------------------------------


def test_avatar_block_failed_has_its_words_and_a_way_out() -> None:
    label, action, route = FAILURE_INFO[server.AVATAR_BLOCK_FAILED]
    assert "No se cobró nada de los avatares" in label
    assert action == "Crear el video de nuevo" and route == "/create"
    failure = failure_vm(server.AVATAR_BLOCK_FAILED)
    assert failure is not None and failure.label == label
    shown = f"{failure.label} {failure.action_label}"
    assert server.AVATAR_BLOCK_FAILED not in shown  # the code never reaches the screen


@pytest.mark.parametrize(
    "code", [None, "clip_too_long", "block_not_ready", "switched_off", "timeout"]
)
def test_only_a_too_long_avatar_says_its_vista_previa_is_used(code: str | None) -> None:
    block = SimpleNamespace(state="failed", actions=("retry", "remove"), failure_code=code)
    expected = (
        "Quitarlo es gratis, pero su vista previa ya se usó. Armamos tu video con lo demás."
        if code == "clip_too_long"
        else "Gratis. Armamos tu video con lo demás."
    )
    assert vm.block_row(block, "c", 1)["remove_note"] == expected


def test_no_screen_keeps_the_previous_promise() -> None:
    for path in Path(__file__).parent.rglob("*.py"):
        if not path.name.startswith("test_"):
            assert "Si un avatar no sale" not in path.read_text(encoding="utf-8"), path.name
