"""m-25112921 «+ Avatar» in «Arma tu video» (option B, `docs/contrato-avatar-primer-crear.md`
§1): the switches («Próximamente»), the script's counter, today's cap and the month's room
read from the server, at most 3 avatars, 3 s of the owner's own, only «Corte» beside an
avatar, no effect over one, «Crear» through `create_clip_with_blocks` (its `at`, its
`request_key`), the server's refusals by `code`, the Clip's wait in «Por aprobar»
(`clip_wait` in its 5 states, «Intentar de nuevo», «Quitar avatar») and `FAILURE_INFO`.

Offline and free: `ClipAvatarService` is always a double; no vendor, worker or database."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.creative import clip_avatar as server
from qualify_api.creative.clip_avatar import (
    AvatarDailyCapReached,
    BlockWait,
    ClipAvatarPlacement,
    ClipAvatarRefused,
    ClipWait,
    ClipWithBlocks,
)

from . import clip_avatar_vm as vm
from . import clip_editor_vm, clip_joins_vm
from . import clip_wait_state as wait_module
from . import creative_provider as provider
from . import creative_state as module
from . import editor_preview_contract as contract
from .clip_wait_state import ClipWaitState
from .creative_state import CreativeState
from .creative_vm import FAILURE_INFO, failure_vm
from .test_generator_campaign import _Proxy

_TENANT = UUID("a0000000-0000-4000-8000-000000000001")
_BRAND = UUID("c0000000-0000-4000-8000-000000000003")
_USER = UUID("d0000000-0000-4000-8000-000000000004")
_P1 = f"uploads/{_TENANT}/clip/uno.jpg"
_P2 = f"uploads/{_TENANT}/clip/dos.jpg"
_SCRIPT = "Hola, ven a probar el 2×1 de los martes."


@pytest.fixture
def editor_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)


@pytest.fixture
def presenter_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(server.PRESENTER_SWITCH, "1")
    monkeypatch.delenv(server.ANIMATED_SWITCH, raising=False)


def _session(monkeypatch: pytest.MonkeyPatch) -> None:
    async def session_ids(self: CreativeState) -> tuple[UUID, UUID, UUID]:
        return _TENANT, _BRAND, _USER

    async def refresh(self: CreativeState, tenant_id: UUID, brand_id: UUID) -> None:
        return None

    monkeypatch.setattr(CreativeState, "_session_ids", session_ids)
    monkeypatch.setattr(CreativeState, "_refresh_creations", refresh)
    monkeypatch.setattr(module, "brand_campaign_options", lambda *a: [])
    monkeypatch.setattr(module, "apply_post_choice", lambda *a, **k: None)


def _editor(*, used: int = 0, cap: int = 3) -> CreativeState:
    """Two of the owner's photos (2 s each), the reads before «Crear» as the server gave
    them (presenter on, `used` of `cap` today, no monthly limit)."""
    state = CreativeState()
    state.choose_category("clip")
    state.brief_topic = "Promoción de 2×1 los martes"
    state.clip_images = [
        {"key": _P1, "name": "uno.jpg", "source": "upload", "role": "product"},
        {"key": _P2, "name": "dos.jpg", "source": "upload", "role": "product"},
    ]
    state.clip_sequence = [_P1, _P2]
    state.clip_avatar_enabled = {"presenter": True, "animated": False}
    state.clip_avatar_used = used
    state.clip_avatar_cap = cap
    state.clip_avatar_counts_read = True
    return state


def _avatar(state: CreativeState, *, at: int = 1, script: str = _SCRIPT) -> str:
    """An avatar written in its tab: a presenter described, `script`, before block `at`."""
    CreativeState.open_clip_flow.fn(state, vm.FLOW)
    uid = state.clip_avatar_uid
    assert uid, state.clip_avatar_add_note
    CreativeState.set_clip_avatar_prompt.fn(state, "Una mujer sonriente con delantal")
    CreativeState.set_clip_avatar_script.fn(state, script)
    owner = vm.owner_media(state._clip_tl_media())
    state._clip_avatar_put(uid, **vm.anchor_at(owner, at))
    return uid


# -- «Próximamente» by switch -----------------------------------------------------------


def test_each_kind_off_is_proximamente_and_both_off_is_the_whole_avatar() -> None:
    rows = vm.kind_rows({"presenter": True, "animated": False}, "presenter")
    assert [(r["label"], r["off"], r["soon"]) for r in rows] == [
        ("Presentador", "", ""),
        ("Avatar animado", "1", "Próximamente"),
    ]
    rows = vm.kind_rows({"presenter": False, "animated": True}, "")
    assert [r["soon"] for r in rows] == ["Próximamente", ""]
    # both off: «Avatar» itself is «Próximamente»
    assert vm.add_reason({}, count=0, used=0, cap=3).startswith("Próximamente")
    assert vm.first_enabled({"presenter": False, "animated": True}) == "animated"


def test_both_switches_off_make_avatar_proximamente_disabled_and_open_nothing(
    editor_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(server.PRESENTER_SWITCH, raising=False)
    monkeypatch.delenv(server.ANIMATED_SWITCH, raising=False)
    state = _editor()
    state.clip_avatar_enabled = {}
    assert state.clip_avatar_all_soon
    assert state.clip_avatar_add_off  # criterion 9: disabled
    assert "Próximamente" not in state.clip_tl_add_note  # its own label says it
    labels = dict((key, text) for key, _icon, text in clip_editor_vm.ADD_OPTIONS_SOON)
    assert labels[vm.FLOW] == "Próximamente"
    assert dict((k, t) for k, _i, t in clip_editor_vm.ADD_OPTIONS)[vm.FLOW] == "Avatar"
    assert CreativeState.open_clip_flow.fn(state, vm.FLOW) == []
    assert state.clip_tl_flow == ""
    assert state.clip_avatars == [] and state.clip_avatar_current == {}


def test_the_tickets_exact_words() -> None:
    assert vm.SCRIPT_LABEL == "Escribe lo que dirá tu avatar"
    assert vm.VOICE_LABEL == "Elige la voz"
    assert vm.KIND_LABELS == {"presenter": "Presentador", "animated": "Avatar animado"}
    assert vm.block_use_line(18) == "Este bloque usa 18 segundos de tu cupo de video."
    assert vm.LEARNING_LINE == (
        "Tu avatar está aprendiendo a decirlo. Tarda unos minutos; te avisamos."
    )
    assert vm.CREATED_TOAST == vm.LEARNING_LINE
    assert vm.TOO_LONG_LINE == "El guion es muy largo: tu avatar puede hablar hasta 30 segundos."
    assert vm.SOON == "Próximamente"


def test_each_avatar_says_what_it_uses_of_the_quota(editor_on: None, presenter_on: None) -> None:
    state = _editor()
    uid = _avatar(state, script="a" * 270)
    assert state.clip_avatar_block_use == "Este bloque usa 18 segundos de tu cupo de video."
    CreativeState.done_clip_block.fn(state)
    CreativeState.select_clip_block.fn(state, vm.block_id(uid))
    assert state.clip_avatar_block_use == "Este bloque usa 18 segundos de tu cupo de video."


def test_a_kind_switched_off_cannot_be_chosen(editor_on: None, presenter_on: None) -> None:
    state = _editor()
    _avatar(state)
    CreativeState.set_clip_avatar_kind.fn(state, "animated")
    assert state.clip_avatar_current["kind"] == "presenter"


# -- the script's counter ------------------------------------------------------------------


def test_the_counter_reads_the_servers_estimate_while_it_is_written(
    editor_on: None, presenter_on: None
) -> None:
    script = "a" * 270  # 15 characters a second on the server: 18 s
    assert vm.seconds_line(server.script_seconds(script)) == "≈ 18 de 30 segundos"
    state = _editor()
    _avatar(state, script=script)
    assert state.clip_avatar_seconds_line == "≈ 18 de 30 segundos"
    assert state.clip_avatar_too_long == ""
    # the block on the timeline is that long, at ×1, with no handle
    row = next(r for r in state.clip_tl_media_rows if r["kind"] == vm.KIND)
    # Deivid (option A): numbered among the avatars, second on the track or not
    assert row["label"] == "Avatar 1" and row["secs"] == "18 s"
    assert row["handles"] == "" and row["speed_tag"] == ""
    # over 30 s: the ticket's words before «Crear» (the server's `too_long` at «Crear»)
    CreativeState.set_clip_avatar_script.fn(state, "a" * 600)
    assert state.clip_avatar_too_long == vm.TOO_LONG_LINE
    assert state.clip_edit_problem[0] == vm.TOO_LONG_LINE


def test_the_avatar_is_named_as_the_track_names_blocks() -> None:
    media = vm.with_avatars(
        [{"id": "p1", "key": "p1", "kind": "photo", "dur": 2.0}],
        [{"uid": "a", "kind": "presenter", "script": _SCRIPT, "at": "0"}],
    )
    from .ui import timeline_vm

    assert [timeline_vm.media_label(item, n) for n, item in enumerate(media, 1)] == [
        "Avatar 1",
        "Foto 2",
    ]
    assert clip_editor_vm.removed_line(vm.KIND, 1) == "Quitaste Avatar 1."


# -- today's cap, from the server ----------------------------------------------------------


def test_todays_cap_is_the_servers_never_a_three_by_hand() -> None:
    assert vm.daily_left_line(1, 3) == "Hoy puedes crear 2 avatares más."
    assert vm.daily_left_line(0, 5, planned=1) == "Hoy puedes crear 4 avatares más."
    assert vm.daily_left_line(3, 3) == (
        "Ya creaste tus 3 avatares de hoy. Mañana puedes crear más."
    )
    assert vm.add_reason({"presenter": True}, count=0, used=3, cap=3) == vm.daily_left_line(3, 3)
    # unread counts never stop «+ Avatar»: the server checks at «Crear»
    assert vm.add_reason({"presenter": True}, count=0, used=3, cap=3, read=False) == ""


def test_add_avatar_is_off_when_today_has_none_left(editor_on: None, presenter_on: None) -> None:
    state = _editor(used=3, cap=3)
    assert state.clip_avatar_add_off
    assert vm.daily_left_line(3, 3) in state.clip_tl_add_note
    assert CreativeState.open_clip_flow.fn(state, vm.FLOW) == []
    assert state.clip_avatars == []


async def test_the_reads_come_from_the_server(
    editor_on: None, presenter_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _session(monkeypatch)
    quota = server.AvatarQuota(1, 12, True, 40, 28)
    monkeypatch.setattr(
        module,
        "clip_avatar_reads",
        lambda t, b: provider.ClipAvatarReads(
            enabled={"presenter": True, "animated": False},
            used=2,
            cap=4,
            brand_ready=False,
            quota=quota,
        ),
    )
    state = CreativeState()
    await CreativeState.load_clip_avatar_reads.fn(_Proxy(state))
    assert (state.clip_avatar_used, state.clip_avatar_cap) == (2, 4)
    assert (
        state.clip_avatar_quota["free"] == 28 and state.clip_avatar_quota["pending_seconds"] == 12
    )


def test_the_provider_reads_with_a_service_double(presenter_on: None) -> None:
    service = SimpleNamespace(
        avatar_daily_left=lambda tenant_id: (1, 3),
        brand_avatar_ready=lambda tenant_id, brand_id: True,
        avatar_quota=lambda tenant_id, brand_id: None,
    )
    reads = provider.clip_avatar_reads(_TENANT, _BRAND, service=service)
    assert reads.enabled == {"presenter": True, "animated": False}
    assert (reads.used, reads.cap, reads.brand_ready, reads.quota) == (1, 3, True, None)

    def broken(**_: object) -> None:
        raise RuntimeError("db down")

    failing = SimpleNamespace(avatar_daily_left=broken)
    assert provider.clip_avatar_reads(_TENANT, _BRAND, service=failing).read is False


# -- at most 3 a video ---------------------------------------------------------------------


def test_at_most_three_avatars_a_video(editor_on: None, presenter_on: None) -> None:
    assert vm.MAX_PER_VIDEO == server.BLOCKS_PER_CREATE
    assert vm.MAX_LINE == "Puedes poner hasta 3 avatares en un video."
    state = _editor(used=0, cap=10)
    for _ in range(3):
        _avatar(state, script="Hola.")
        CreativeState.done_clip_block.fn(state)
    assert state.clip_avatar_add_off
    assert vm.MAX_LINE in state.clip_tl_add_note
    entries = [{"uid": str(n), "kind": "presenter", "script": "Hola."} for n in range(4)]
    words, _ = vm.plan_problem(entries, (), (), enabled={"presenter": True}, brand_ready=False,
                               used=0, cap=10)  # fmt: skip
    assert words == server.TOO_MANY_BLOCKS_TEXT


# -- 3 s of the owner's own ----------------------------------------------------------------


def test_the_owners_photos_and_videos_need_three_seconds_without_the_avatars(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    state.clip_images = state.clip_images[:1]  # one photo: 2 s
    state.clip_sequence = [_P1]
    _avatar(state, at=0)
    assert state.clip_edit_problem == [server.NEEDS_OWN_MEDIA_TEXT, "warn"]
    # the same video with the second photo: 4 s of their own
    state.clip_images = _editor().clip_images
    state.clip_sequence = [_P1, _P2]
    assert state.clip_edit_problem == ["", ""]


# -- only «Corte» beside an avatar -----------------------------------------------------------


def test_a_join_beside_an_avatar_is_always_a_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_joins_vm, "joins_enabled", lambda: True)
    owner = [
        {"id": "p1", "key": _P1, "kind": "photo", "dur": 3.0},
        {"id": "p2", "key": _P2, "kind": "photo", "dur": 3.0},
    ]
    media = vm.with_avatars(
        owner, [{"uid": "a", "kind": "presenter", "script": _SCRIPT, "at": "1"}]
    )
    assert [m["kind"] for m in media] == ["photo", vm.KIND, "photo"]
    joined = clip_joins_vm.apply_joins(
        media, {"p2": "fundido", vm.block_id("a"): "fundido"}, enabled=True, local=True
    )
    segments = clip_editor_vm.timeline_segments(joined)
    assert all(s.transition_in is None for s in segments)
    rows = clip_joins_vm.join_rows(joined, segments, local=True)
    assert [r["offered"] for r in rows] == ["corte", "corte"]
    assert {r["why"] for r in rows} == {clip_joins_vm.WITH_AVATAR}
    # what «Crear» sends passes the server's own rule
    owner_segments, places = vm.split_segments(segments)
    assert places == [("a", 1)]
    assert all(s.transition_in is None for s in owner_segments)
    server.refuse_avatar_joins(list(segments), [1])


# -- «Textos sí, efectos no» ---------------------------------------------------------------


def test_the_avatar_is_never_a_part_of_an_effect_and_a_crossing_one_stops_crear(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    uid = _avatar(state, at=1, script="a" * 90)  # 6 s, from 2 s to 8 s
    CreativeState.done_clip_block.fn(state)
    CreativeState.open_clip_flow.fn(state, "effect")
    ids = {row["id"] for row in state.clip_effect_part_rows}
    assert vm.block_id(uid) not in ids and len(ids) == 2
    assert vm.block_id(uid) not in state.clip_effect_parts
    CreativeState.done_clip_block.fn(state)
    # smoke over the avatar's seconds: refused before «Crear», in the server's words
    state.clip_effect_uses = [
        {"uid": "u1", "effect_id": "humo_capa", "start": 3.0, "end": 5.0, "lane": 0, "blocks": []}
    ]
    assert state.clip_edit_problem == [server.AVATAR_EFFECT_TEXT, "warn"]
    # over the owner's photo only, it stays
    state.clip_effect_uses = [
        {"uid": "u1", "effect_id": "humo_capa", "start": 8.5, "end": 9.5, "lane": 0, "blocks": []}
    ]
    assert state.clip_edit_problem == ["", ""]


# -- «Crear» with avatars --------------------------------------------------------------------


async def test_crear_sends_the_avatars_with_their_at_and_one_request_key(
    editor_on: None, presenter_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _session(monkeypatch)
    calls: list[dict[str, Any]] = []
    plain: list[object] = []
    clip_id = uuid4()

    def create(tenant_id: UUID, brand_id: UUID, user_id: UUID, **kw: Any) -> UUID:
        calls.append(kw)
        return clip_id

    monkeypatch.setattr(module, "submit_clip_with_avatars", create)
    monkeypatch.setattr(module, "submit_brief", lambda *a, **k: plain.append(k) or uuid4())
    state = _editor()
    _avatar(state, at=1)
    CreativeState.done_clip_block.fn(state)
    assert state._form_problem() == ""
    events = [e async for e in CreativeState.submit_generator_form.fn(_Proxy(state))]
    assert state.create_error == "" and plain == []
    (call,) = calls
    assert call["avatars"] == [
        {
            "block": {
                "kind": "presenter",
                "script": _SCRIPT,
                "voice_id": None,
                "avatar_prompt": "Una mujer sonriente con delantal",
            },
            "at": 1,
        }
    ]
    UUID(call["request_key"])
    # the brief carries the owner's two photos only
    keys = [s["key"] for s in call["media"]["segments"]]
    assert keys == [_P1, _P2]
    # Deivid: after «Crear», «Por aprobar»
    assert any("/drafts" in str(e) for e in events)
    assert state.clip_avatars == []


async def test_a_second_tap_after_a_refusal_sends_the_same_request_key(
    editor_on: None, presenter_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _session(monkeypatch)
    keys: list[str] = []

    def create(tenant_id: UUID, brand_id: UUID, user_id: UUID, **kw: Any) -> UUID:
        keys.append(kw["request_key"])
        raise ClipAvatarRefused("switched_off", server.FIRST_CREATE_SWITCHED_OFF_TEXT, block=0)

    monkeypatch.setattr(module, "submit_clip_with_avatars", create)
    state = _editor()
    uid = _avatar(state)
    CreativeState.done_clip_block.fn(state)
    for _ in range(2):
        [e async for e in CreativeState.submit_generator_form.fn(_Proxy(state))]
    assert len(keys) == 2 and keys[0] == keys[1]
    assert state.create_error == server.FIRST_CREATE_SWITCHED_OFF_TEXT
    assert state.clip_avatar_error_uid == uid


async def test_crear_without_avatars_is_create_draft_as_before(
    editor_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _session(monkeypatch)
    plain: list[dict[str, Any]] = []
    monkeypatch.setattr(module, "submit_brief", lambda *a, **k: plain.append(k) or uuid4())
    monkeypatch.setattr(
        module, "submit_clip_with_avatars", lambda *a, **k: pytest.fail("not with no avatar")
    )
    state = _editor()
    [e async for e in CreativeState.submit_generator_form.fn(_Proxy(state))]
    assert len(plain) == 1 and "avatars" not in plain[0]


def test_the_provider_calls_create_clip_with_blocks_with_placements() -> None:
    seen: dict[str, Any] = {}
    clip_id = uuid4()

    def create_clip_with_blocks(**kw: Any) -> ClipWithBlocks:
        seen.update(kw)
        return ClipWithBlocks(clip_id=clip_id, block_ids=(uuid4(),))

    key = str(uuid4())
    form = {
        "objective": "awareness",
        "content_type": "product",
        "topic": "2×1",
        "product_ref": "",
        "intent": "organic",
        "image_route": "",
        "source_media_key": "",
        "must_mention": "",
        "must_avoid": "",
        "kind": "clip",
        "media": {
            "clip_reference_mode": "local",
            "segments": [
                {"key": _P1, "start_s": 0, "end_s": 2, "kind": "photo"},
                {"key": _P2, "start_s": 0, "end_s": 2, "kind": "photo"},
            ],
        },
    }
    made = provider.submit_clip_with_avatars(
        _TENANT,
        _BRAND,
        _USER,
        avatars=[
            {"block": {"kind": "presenter", "script": _SCRIPT, "avatar_prompt": "x"}, "at": 2}
        ],  # fmt: skip
        request_key=key,
        service=SimpleNamespace(create_clip_with_blocks=create_clip_with_blocks),
        **form,
    )
    assert made == clip_id
    (block,) = seen["blocks"]
    assert isinstance(block, ClipAvatarPlacement) and block.at == 2
    assert block.block.script == _SCRIPT
    assert seen["request_key"] == UUID(key)
    assert len(seen["brief"].media.segments) == 2


# -- the server's refusals, by code -----------------------------------------------------------


def test_a_refusal_says_the_servers_words_and_marks_its_avatar() -> None:
    assert vm.refusal("too_long", server.TOO_LONG_TEXT, 1, ["a", "b"]) == (
        server.TOO_LONG_TEXT,
        "b",
    )
    assert vm.refusal("avatar_needs_own_media", server.NEEDS_OWN_MEDIA_TEXT, None, ["a"]) == (
        server.NEEDS_OWN_MEDIA_TEXT,
        "",
    )


async def test_todays_cap_refused_at_crear_says_how_many_are_left(
    editor_on: None, presenter_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _session(monkeypatch)
    words = server.daily_left_text(1, 2)

    def create(*a: object, **k: object) -> UUID:
        raise AvatarDailyCapReached(used=2, asking=2, owner_message=words)

    monkeypatch.setattr(module, "submit_clip_with_avatars", create)
    state = _editor(used=0, cap=3)  # read before another tab used two
    _avatar(state)
    CreativeState.done_clip_block.fn(state)
    events = [e async for e in CreativeState.submit_generator_form.fn(_Proxy(state))]
    assert (
        state.create_error
        == words
        == "Hoy solo puedes crear 1 avatar más. Quita 1 avatar para crear tu video."
    )
    assert state.clip_avatar_error_uid == ""
    assert CreativeState.load_clip_avatar_reads in events  # read again


# -- what the avatars use of the plan --------------------------------------------------------


def test_the_cost_line_says_the_plan_and_what_others_hold() -> None:
    words, short = vm.cost_line(seconds=18, blocks=1, video_in_seconds=True, left=40, free=28,
                                pending_seconds=12, pending_blocks=1)  # fmt: skip
    assert not short
    assert words == (
        "Tus avatares usan unos 18 segundos de video de este mes cuando apruebes el video. "
        "Después te quedarán 10 segundos libres. Otros 12 segundos ya están reservados para "
        "videos que aún no apruebas."
    )
    words, short = vm.cost_line(seconds=30, blocks=1, video_in_seconds=True, left=40, free=28,
                                pending_seconds=12, pending_blocks=1)  # fmt: skip
    assert short and words == (
        "Tus avatares usan unos 30 segundos de video de este mes y solo te quedan 28 segundos "
        "libres. Quita un avatar o acorta lo que dice para crear tu video. Otros 12 segundos "
        "ya están reservados para videos que aún no apruebas."
    )
    # a plan that counts videos: how many, never «unos»
    words, short = vm.cost_line(seconds=18, blocks=1, video_in_seconds=False, left=5, free=4,
                                pending_seconds=0, pending_blocks=0)  # fmt: skip
    assert words == (
        "Tus avatares usan 1 video de este mes cuando apruebes el video. Después te quedarán "
        "3 videos libres."
    )
    assert vm.cost_line(seconds=5, blocks=1, video_in_seconds=True, left=None, free=None,
                        pending_seconds=0, pending_blocks=0) == ("", False)  # fmt: skip
    # the same sum the server's quota check adds
    assert provider.avatar_plan_seconds(
        [{"kind": "presenter", "script": "a" * 270, "avatar_prompt": "x"}]
    ) == server.plan_seconds([server.AvatarBlockRequest(kind="presenter", script="a" * 270,
                                                        avatar_prompt="x")])  # fmt: skip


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
    # the server's `owner_text`, but the ticket's own words while the avatars are made
    expected = vm.LEARNING_LINE if state == "waiting_blocks" else f"words of {state}"
    assert card["text"] == expected
    assert card["attention"] == ("1" if state == "block_failed" else "")


def test_a_failed_avatar_shows_its_words_its_buttons_and_until_when(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import qualify_api.planner.composition as planner

    monkeypatch.setattr(planner, "tenant_timezone", lambda tenant_id: "America/Bogota")
    wait = _wait("block_failed", block_state="failed", actions=("retry", "remove"))
    read = provider.clip_waits(
        _TENANT, [str(wait.clip_id), "not-an-id"],
        service=SimpleNamespace(clip_wait=lambda tenant_id, clip_id: wait),
    )  # fmt: skip
    (item,) = read.values()
    assert item["card"]["until"] == (
        "Si no eliges antes del sábado 28 de noviembre a las 3:40 p. m., no armamos este "
        "video y no se cobran los avatares."
    )
    (row,) = item["blocks"]
    assert row["name"] == "Avatar 1 · Presentador"
    assert row["text"] == server.BLOCK_TIMEOUT_TEXT
    assert (row["retry"], row["remove"]) == ("1", "1")
    # a Clip with no avatar is left out
    none = provider.clip_waits(
        _TENANT, [str(uuid4())], service=SimpleNamespace(clip_wait=lambda **_: None)
    )
    assert none == {}


def test_the_poll_stops_on_block_failed_ready_and_failed() -> None:
    assert vm.polls("waiting_blocks") and vm.polls("assembling")
    for state in ("block_failed", "ready", "failed"):
        assert not vm.polls(state)
    assert wait_module.landed({"c": "assembling", "d": "block_failed"},
                              {"c": "ready", "d": "ready"}) == ["c"]  # fmt: skip
    posts = [
        SimpleNamespace(post_id="1", card_state="drafting", kind="video"),
        SimpleNamespace(post_id="2", card_state="review", kind="video"),
        SimpleNamespace(post_id="3", card_state="drafting", kind="image"),
    ]
    assert wait_module.waiting_ids(posts) == ["1"]


class _WaitProxy(_Proxy):
    async def get_state(self, cls: type) -> object:
        return SimpleNamespace(session_tenant_id=str(_TENANT))


@pytest.mark.parametrize("retry", [True, False])
async def test_retry_and_remove_run_only_what_the_card_offers(
    retry: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip, block = str(uuid4()), str(uuid4())
    done: list[tuple[str, UUID, UUID]] = []
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    monkeypatch.setattr(
        wait_module, "retry_clip_avatar", lambda t, u, c, b: done.append(("retry", c, b))
    )
    monkeypatch.setattr(
        wait_module, "remove_clip_avatar", lambda t, u, c, b: done.append(("remove", c, b))
    )
    state = ClipWaitState()
    proxy = _WaitProxy(state)
    row = {"clip_id": clip, "block_id": block, "state": "failed", "retry": "", "remove": ""}
    state.blocks = [row]
    [e async for e in ClipWaitState._act(proxy, clip, block, retry)]  # type: ignore[arg-type]
    assert done == []  # not offered: nothing runs
    state.blocks = [{**row, "retry": "1", "remove": "1"}]
    events = [e async for e in ClipWaitState._act(proxy, clip, block, retry)]  # type: ignore[arg-type]
    assert done == [("retry" if retry else "remove", UUID(clip), UUID(block))]
    assert state.announcement == (vm.RETRIED_LINE if retry else vm.REMOVED_LINE)
    assert state.busy_block == ""
    assert ClipWaitState.watch in events  # read again at once


async def test_an_action_refused_says_the_servers_words(monkeypatch: pytest.MonkeyPatch) -> None:
    clip, block = str(uuid4()), str(uuid4())
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)

    def refused(*a: object) -> None:
        raise ClipAvatarRefused("clip_not_waiting", server.CLIP_NOT_WAITING_TEXT)

    monkeypatch.setattr(wait_module, "retry_clip_avatar", refused)
    state = ClipWaitState()
    state.blocks = [{"clip_id": clip, "block_id": block, "retry": "1", "remove": "1"}]
    [e async for e in ClipWaitState._act(_WaitProxy(state), clip, block, True)]  # type: ignore[arg-type]
    assert state.announcement == server.CLIP_NOT_WAITING_TEXT
    assert vm.action_refusal_text(RuntimeError("x")) == vm.ACTION_FAILED


def test_the_provider_actions_go_to_the_service() -> None:
    clip, block = uuid4(), uuid4()
    seen: list[str] = []
    service = SimpleNamespace(
        retry_block=lambda **kw: seen.append("retry") or kw["block_id"],
        remove_block=lambda **kw: seen.append("remove") or True,
    )
    assert provider.retry_clip_avatar(_TENANT, _USER, clip, block, service=service) == block
    assert provider.remove_clip_avatar(_TENANT, _USER, clip, block, service=service) is True
    assert seen == ["retry", "remove"]


# -- FAILURE_INFO ----------------------------------------------------------------------------


def test_avatar_block_failed_has_its_words_and_a_way_out() -> None:
    label, action, route = FAILURE_INFO[server.AVATAR_BLOCK_FAILED]
    assert "No se cobró nada de los avatares" in label
    assert action == "Crear el video de nuevo" and route == "/create"
    failure = failure_vm(server.AVATAR_BLOCK_FAILED)
    assert failure is not None and not failure.label.startswith("Falló la generación (")


def test_the_editors_limits_are_the_servers() -> None:
    assert vm.MAX_SECONDS == server.AVATAR_BLOCK_MAX_SECONDS
    assert clip_joins_vm.AVATAR_KIND == vm.KIND
    segment = vm.timeline_segment({"key": vm.placeholder_key("a"), "dur": 6.0})
    assert isinstance(segment, contract.SourceSegment) and segment.speed == 1.0


# -- review round: the avatar stays beside its content -----------------------------------------

_P3 = f"uploads/{_TENANT}/clip/tres.jpg"


def _kinds(state: CreativeState) -> list[str]:
    return [
        "A" if m.get("kind") == vm.KIND else str(m["key"]).rsplit("/", 1)[-1]
        for m in state._clip_tl_media()
    ]


def test_taking_out_a_photo_before_the_avatar_keeps_it_beside_its_content(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    _avatar(state, at=1)  # uno · A · dos
    CreativeState.done_clip_block.fn(state)
    CreativeState.remove_clip_image.fn(state, _P1)
    assert _kinds(state) == ["A", "dos.jpg"]  # still right before «dos»


def test_adding_a_photo_before_the_avatar_keeps_it_beside_its_content(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    _avatar(state, at=1)
    CreativeState.done_clip_block.fn(state)
    state.clip_images = [
        {"key": _P3, "name": "tres.jpg", "source": "upload", "role": "product"},
        *state.clip_images,
    ]
    state.clip_sequence = [_P3, _P1, _P2]
    assert _kinds(state) == ["tres.jpg", "uno.jpg", "A", "dos.jpg"]


def test_cutting_the_video_before_the_avatar_keeps_it_after_both_halves() -> None:
    key = "v"
    entries = [{"uid": "a", "script": _SCRIPT, "kind": "presenter", "at": "1",
                "prev": key, "next": "p", "first": ""}]  # fmt: skip
    entries = vm.remap(entries, clip_editor_vm.cut_mapping(key, 1, 0))
    ids = [clip_editor_vm.piece_id(key, 0), clip_editor_vm.piece_id(key, 1), "p"]
    assert vm.position(entries[0], ids) == 2  # after both halves, before «p»
    # a piece taken out: the avatar keeps after what was before it
    entries = vm.remap(entries, clip_editor_vm.removed_mapping(key, 2, 1))
    assert vm.position(entries[0], [clip_editor_vm.piece_id(key, 0), "p"]) == 1


def test_a_new_avatar_is_measured_on_the_track_with_its_avatars(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    _avatar(state, at=0, script="a" * 90)  # A (6 s) · uno · dos
    CreativeState.done_clip_block.fn(state)
    state.clip_edit_playhead = 7.0  # inside «uno», which starts at 6 s
    CreativeState.open_clip_flow.fn(state, vm.FLOW)
    entry = state.clip_avatar_current
    assert (entry["at"], entry["prev"], entry["next"]) == ("1", _P1, _P2)


def test_moving_an_avatar_to_where_it_is_says_nothing(editor_on: None, presenter_on: None) -> None:
    state = _editor()
    uid = _avatar(state, at=1)
    CreativeState.done_clip_block.fn(state)
    state.clip_edit_notice = ""
    state._clip_move_media(vm.block_id(uid), 1)
    assert state.clip_edit_notice == ""
    state._clip_move_media(vm.block_id(uid), 0)
    assert _kinds(state) == ["A", "uno.jpg", "dos.jpg"]
    assert state.clip_edit_notice == "Moviste Avatar 1."


def test_avatars_written_go_with_a_notice_when_the_editor_goes(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    _avatar(state)
    state.choose_category("image")
    assert state.clip_avatars == []
    assert state.clip_edit_notice == vm.DROPPED_LINE


# -- review round: numbering (Deivid, option A) ------------------------------------------------


def test_a_lone_avatar_in_third_place_is_avatar_1_in_the_editor_and_on_the_card(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    uid = _avatar(state, at=2)  # uno · dos · A
    CreativeState.done_clip_block.fn(state)
    labels = [row["label"] for row in state.clip_tl_media_rows]
    assert labels == ["Foto 1", "Foto 2", "Avatar 1"]
    CreativeState.select_clip_block.fn(state, vm.block_id(uid))
    CreativeState.clip_block_action.fn(state, clip_editor_vm.REMOVE)
    assert state.clip_edit_notice == "Quitaste Avatar 1."
    row = vm.block_row(_wait("waiting_blocks").blocks[0], "c", 1)
    assert row["name"] == "Avatar 1 · Presentador"


# -- review round: the 3 steps -----------------------------------------------------------------


def test_the_steps_walk_and_siguiente_says_what_is_missing(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    CreativeState.open_clip_flow.fn(state, vm.FLOW)
    assert (state.clip_avatar_step, state.clip_avatar_step_label) == (1, "Paso 1 de 3")
    assert state.clip_avatar_step_title == "¿Quién habla?"
    CreativeState.next_clip_avatar_step.fn(state)
    assert state.clip_avatar_step == 1 and state.clip_avatar_step_error == vm.PROMPT_MISSING
    CreativeState.set_clip_avatar_prompt.fn(state, "Una mujer sonriente")
    CreativeState.next_clip_avatar_step.fn(state)
    assert state.clip_avatar_step == 2 and state.clip_avatar_step_error == ""
    CreativeState.next_clip_avatar_step.fn(state)
    assert state.clip_avatar_step == 2 and state.clip_avatar_step_error == vm.SCRIPT_MISSING
    CreativeState.set_clip_avatar_script.fn(state, "a" * 600)
    CreativeState.next_clip_avatar_step.fn(state)
    assert state.clip_avatar_step_error == vm.TOO_LONG_LINE
    CreativeState.set_clip_avatar_script.fn(state, _SCRIPT)
    events = CreativeState.next_clip_avatar_step.fn(state)
    assert state.clip_avatar_step == 3 and state.clip_avatar_step_title == "Elige la voz"
    assert vm.STEP_FIELD_IDS[3] in str(events)  # the focus goes to the step's field
    CreativeState.back_clip_avatar_step.fn(state)
    assert state.clip_avatar_step == 2
    # «Listo» on a NEW avatar with its script: the live line says it is in
    uid = state.clip_avatar_uid
    assert state.clip_avatar_daily_line == ""  # its script is written: no daily line
    CreativeState.done_clip_block.fn(state)
    assert state.clip_edit_notice == "Pusiste Avatar 1 en tu video."
    # «Editar avatar» comes back in at «¿Qué dice?», everything filled, editing
    CreativeState.select_clip_block.fn(state, vm.block_id(uid))
    CreativeState.clip_block_action.fn(state, vm.EDIT)
    assert state.clip_avatar_step == 2 and state.clip_avatar_current["script"] == _SCRIPT
    assert state.clip_avatar_editing
    state.clip_edit_notice = ""
    CreativeState.done_clip_block.fn(state)
    assert state.clip_edit_notice == ""  # an edit is not «Pusiste…» again
    assert not state.clip_avatar_editing


def test_closing_half_way_keeps_a_draft_that_avatar_reopens(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    CreativeState.open_clip_flow.fn(state, vm.FLOW)
    assert state.clip_avatar_daily_line == "Hoy puedes crear 3 avatares más."
    CreativeState.set_clip_avatar_prompt.fn(state, "Un chef con bigote")
    CreativeState.next_clip_avatar_step.fn(state)  # to «¿Qué dice?»
    uid = state.clip_avatar_uid
    CreativeState.done_clip_block.fn(state)
    assert state.clip_edit_notice == vm.DRAFT_KEPT_LINE
    assert [e["uid"] for e in state.clip_avatars] == [uid]
    assert not any(m.get("kind") == vm.KIND for m in state._clip_tl_media())  # no block
    CreativeState.open_clip_flow.fn(state, vm.FLOW)
    assert state.clip_avatar_uid == uid and state.clip_avatar_step == 2
    assert state.clip_avatar_current["prompt"] == "Un chef con bigote"
    # nothing written at all: it goes, said nothing
    CreativeState.set_clip_avatar_prompt.fn(state, "")
    state.clip_edit_notice = ""
    CreativeState.done_clip_block.fn(state)
    assert state.clip_avatars == [] and state.clip_edit_notice == ""


def test_a_photo_added_right_after_an_avatar_stays_after_it(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    _avatar(state, at=1, script="a" * 90)  # uno (0-2 s) · A (2-8 s) · dos
    CreativeState.done_clip_block.fn(state)
    state.clip_edit_playhead = 3.0  # the marker on the avatar
    state._clip_open_flow(clip_editor_vm.FLOW_MEDIA)
    state.clip_images = [
        *state.clip_images,
        {"key": _P3, "name": "tres.jpg", "source": "upload", "role": "product"},
    ]
    state._sync_clip_frames()
    assert _kinds(state) == ["uno.jpg", "A", "tres.jpg", "dos.jpg"]


def test_a_plan_by_parts_without_a_reel_takes_the_avatars_out_and_says_so(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    _avatar(state)
    state.parts_without_reel = True
    plan = {"mode": "reference", "seconds": 5, "description": "Una toma del local"}
    state._set_reel_plan([{"key": "k1", "plan": dict(plan)}])
    assert state.clip_avatars == []
    assert state.clip_edit_notice == vm.DROPPED_LINE


def test_a_card_unreadable_five_times_is_no_longer_read() -> None:
    state = ClipWaitState()
    card = vm.wait_card(_wait("block_failed"))
    state.cards = {"c": card}
    for _ in range(wait_module.POLL_MAX_UNREAD - 1):
        state._show({"c": {}})
        assert state._polling()
    state._show({"c": {}})
    assert not state._polling() and state.cards == {"c": card}


def test_the_dropped_words() -> None:
    assert vm.DROPPED_LINE == "Tus avatares se quitaron: solo se pueden poner en «Arma tu video»."
    assert vm.DROPPED_AT_CREATE == (
        "Tus avatares se quitaron: solo se pueden poner en «Arma tu video». Toca «Crear» de "
        "nuevo para hacer tu video sin ellos."
    )
    assert vm.DRAFT_KEPT_LINE == (
        "Guardamos lo que escribiste de tu avatar. Toca «Avatar» para seguir."
    )


def test_step_one_of_an_animated_avatar_needs_its_image_and_rights() -> None:
    on = {"animated": True}
    entry = {"kind": "animated", "brand": "", "image_key": "", "rights": ""}
    assert vm.step_problem(entry, 1, enabled=on, brand_ready=False) == vm.IMAGE_MISSING
    entry["image_key"] = "t/x/uploads/a.png"
    assert vm.step_problem(entry, 1, enabled=on, brand_ready=False) == vm.RIGHTS_MISSING
    entry["rights"] = "1"
    assert vm.step_problem(entry, 1, enabled=on, brand_ready=False) == ""
    assert vm.step_problem({"kind": "animated", "brand": "1"}, 1, enabled=on,
                           brand_ready=False) == server.NO_BRAND_AVATAR_TEXT  # fmt: skip


# -- review round: words -----------------------------------------------------------------------


def test_the_review_words() -> None:
    assert vm.VOICE_DEFAULT_NAME == "Voz recomendada"
    assert vm.daily_left_line(1, 3, planned=2) == (
        "Ya pusiste en tu video los 2 avatares que te quedan hoy."
    )
    assert vm.SCRIPT_EXAMPLE == (
        "Ej.: ¡Hola! Hoy tenemos 2×1 en combos hasta las 9 p. m. Escríbenos para pedir el tuyo."
    )
    cap = server.AVATAR_DAILY_CAP
    assert vm.retry_note(cap) == "Intentarlo de nuevo cuenta como uno de tus 3 avatares de hoy."
    assert vm.retry_spent(cap) == (
        "Ya creaste tus 3 avatares de hoy. Mañana puedes intentarlo de nuevo, o quítalo y "
        "armamos tu video con lo demás."
    )
    # the generic «no se pudo crear» is not repeated in the avatar's row
    failed = SimpleNamespace(
        block_id="b",
        kind="presenter",
        state="failed",
        owner_text=server.BLOCK_FAILED_TEXT,
        actions=("retry", "remove"),
    )
    assert vm.block_row(failed, "c", 1)["text"] == ""


def test_a_plan_that_counts_videos_shows_no_seconds_per_avatar(
    editor_on: None, presenter_on: None
) -> None:
    state = _editor()
    _avatar(state)
    assert state.clip_avatar_block_use.startswith("Este bloque usa")
    state.clip_avatar_quota = {"in_seconds": 0, "left": 5, "free": 5,
                               "pending_seconds": 0, "pending_blocks": 0}  # fmt: skip
    assert state.clip_avatar_block_use == ""


async def test_no_retry_once_todays_cap_is_spent(monkeypatch: pytest.MonkeyPatch) -> None:
    clip, block = str(uuid4()), str(uuid4())
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    monkeypatch.setattr(wait_module, "retry_clip_avatar", lambda *a: pytest.fail("no retry"))
    state = ClipWaitState()
    state.day_left = 0
    state.blocks = [{"clip_id": clip, "block_id": block, "retry": "1", "remove": "1"}]
    [e async for e in ClipWaitState._act(_WaitProxy(state), clip, block, True)]  # type: ignore[arg-type]
    assert state.retry_note == vm.retry_spent(server.AVATAR_DAILY_CAP)


def test_a_card_that_cannot_be_read_keeps_its_state_and_the_poll_goes_on() -> None:
    state = ClipWaitState()
    card = vm.wait_card(_wait("block_failed"))
    state.cards = {"c": card}
    state.blocks = [{"clip_id": "c", "block_id": "b", "state": "failed"}]
    assert not state._polling()
    state._show({"c": {}})
    assert state.cards == {"c": card} and state.blocks[0]["block_id"] == "b"
    assert state._polling()  # read again
