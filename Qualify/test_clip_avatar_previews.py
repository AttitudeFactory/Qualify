"""m-25420979 (screen): what each avatar of a Clip uses of the month's vistas previas, said
before «Crear» and beside «Intentar de nuevo», and why both are off without enough.

Offline and free: `ClipAvatarService` is always a double; no vendor, worker or database."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from qualify_api.creative.clip_avatar import (
    AvatarQuota,
    ClipAvatarPlacement,
    ClipAvatarService,
    plan_seconds,
)
from qualify_api.creative.creations import CreationsBalance, NotEnoughCreations
from qualify_api.creative.final_video import PreviewUse

from . import ai_block_vm, reel_parts_vm
from . import clip_avatar_vm as vm
from . import clip_wait_state as wait_module
from . import creative_provider as provider
from . import creative_state as state_module
from .clip_wait_state import ClipWaitState
from .creative_state import CreativeState
from .test_clip_avatar_editor import _BRAND, _TENANT, _USER, _failed_row, _WaitProxy
from .test_clip_avatar_track import _add_avatar, _state, _write, avatars_on  # noqa: F401
from .test_create_busy_button import _last_step, _press_crear, _session
from .test_generator_campaign import _Proxy

_MONTH = vm.Previews(left=12, quota=20, renews="1 de enero")
_NONE_LEFT = vm.Previews(left=0, quota=20, renews="1 de enero")
_NOT_OUT = "Si un avatar no se puede crear, te devolvemos su vista previa."


@pytest.fixture(autouse=True)
def _no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wait_module, "clip_retry_previews", lambda t: _MONTH)

    async def get_state(self: ClipWaitState, cls: type) -> object:
        return SimpleNamespace(session_tenant_id=str(_TENANT))

    monkeypatch.setattr(ClipWaitState, "get_state", get_state)


# -- the words ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("previews", "avatars", "parts", "line"),
    [
        (_MONTH, 1, 0, "Usa 1 vista previa. Te quedan 12."),
        (vm.Previews(left=1, quota=20), 1, 0, "Usa 1 vista previa. Te queda 1."),
        (
            _MONTH,
            2,
            1,
            "Ahora, al crear: 3 vistas previas, una por cada avatar y cada parte con IA. "
            "Te quedan 12.",
        ),
        (vm.Previews(left=0, quota=0, unlimited=True), 1, 0, "Usa 1 vista previa."),
        (None, 1, 0, "Usa 1 vista previa."),
        (_NONE_LEFT, 1, 0, "Usa 1 vista previa."),
        (_MONTH, 0, 2, ""),
    ],
)
def test_the_cost_before_crear(
    previews: vm.Previews | None, avatars: int, parts: int, line: str
) -> None:
    assert vm.create_cost_line(previews, avatars, parts) == line


def test_why_crear_is_off() -> None:
    assert vm.create_block(_NONE_LEFT, 1) == (
        "Ya usaste tus 20 vistas previas de este mes. Vuelven el 1 de enero. "
        "Quita el avatar para crear tu video ahora.",
        reel_parts_vm.FOOT_NO_PREVIEWS,
    )
    assert "Vuelven el próximo mes." in vm.create_block(vm.Previews(left=0, quota=20), 1)[0]
    for previews, avatars in (
        (vm.Previews(left=3, quota=20), 3),
        (vm.Previews(left=0, quota=0, unlimited=True), 3),
        (None, 3),
        (_NONE_LEFT, 0),
    ):
        assert vm.create_block(previews, avatars) == ("", "")


def test_the_retry_cost_and_why_it_is_off() -> None:
    assert vm.retry_cost(3, _MONTH) == (
        "Usa 1 vista previa (te quedan 12) y 1 de tus 3 avatares de hoy."
    )
    assert vm.retry_cost(3, vm.Previews(left=1, quota=20)) == (
        "Usa 1 vista previa (te queda 1) y 1 de tus 3 avatares de hoy."
    )
    unlimited = vm.Previews(left=0, quota=0, unlimited=True)
    assert vm.retry_cost(3, unlimited) == "Usa 1 vista previa y 1 de tus 3 avatares de hoy."
    spent = (
        "Este mes no te quedan vistas previas. Vuelven el 1 de enero. "
        "Quita el avatar y armamos tu video con lo demás."
    )
    # said before the day's cap (tomorrow would not be enough), after the queue
    assert vm.retry_off_reason(day_left=0, queue_on=True, cap=3, previews=_NONE_LEFT) == spent
    assert vm.retry_off_reason(day_left=1, queue_on=False, cap=3, previews=_NONE_LEFT) == (
        vm.queue_off_text()
    )
    assert vm.retry_off_reason(day_left=1, queue_on=True, cap=3, previews=unlimited) == ""
    short = NotEnoughCreations(previews=1, previews_left=0)
    assert vm.action_refusal_text(short, 3, "1 de enero") == spent


def test_the_72_hours_line_says_the_previews_come_back() -> None:
    assert vm.wait_until_line(datetime(2026, 11, 28, 15, 40)).endswith(
        "no armamos este video y te devolvemos sus vistas previas."
    )


_GONE = "Ya usaste tus 20 vistas previas de este mes. Vuelven el 1 de enero. "


@pytest.mark.parametrize(
    ("avatars", "parts", "own", "way"),
    [
        (2, 0, True, "Quita los avatares para crear tu video ahora."),
        (1, 1, True, "Quita el avatar y la parte con IA para crear tu video ahora."),
        (2, 2, True, "Quita los avatares y las partes con IA para crear tu video ahora."),
        (1, 2, True, "Quita el avatar y las partes con IA para crear tu video ahora."),
        (
            2,
            2,
            False,
            "Cambia los avatares y las partes con IA por fotos o videos tuyos para crear tu "
            "video ahora.",
        ),
    ],
)
def test_the_way_out_with_no_preview_left(avatars: int, parts: int, own: bool, way: str) -> None:
    body, foot = vm.create_block(_NONE_LEFT, avatars, parts, own_media=own)
    assert body == _GONE + way and foot == reel_parts_vm.FOOT_NO_PREVIEWS


@pytest.mark.parametrize(
    ("left", "avatars", "parts", "body"),
    [
        (
            2,
            2,
            1,
            "Crear tu video usa 3 vistas previas y este mes te quedan 2. Quita un avatar o "
            "una parte con IA, o espera al 1 de enero.",
        ),
        (
            1,
            2,
            1,
            "Crear tu video usa 3 vistas previas y este mes te queda 1. Quita 2 entre "
            "avatares y partes con IA, o espera al 1 de enero.",
        ),
        (
            2,
            3,
            0,
            "Crear tu video usa 3 vistas previas y este mes te quedan 2. Quita 1 avatar o "
            "espera al 1 de enero.",
        ),
        (
            1,
            3,
            0,
            "Crear tu video usa 3 vistas previas y este mes te queda 1. Quita 2 avatares o "
            "espera al 1 de enero.",
        ),
    ],
)
def test_previews_that_reach_only_some(left: int, avatars: int, parts: int, body: str) -> None:
    month = vm.Previews(left=left, quota=20, renews="1 de enero")
    assert vm.create_block(month, avatars, parts) == (body, reel_parts_vm.FOOT_SHORT)


def test_several_avatars_without_parts() -> None:
    assert vm.create_cost_line(_MONTH, 2) == (
        "Ahora, al crear: 2 vistas previas, una por cada avatar. Te quedan 12."
    )


# -- the month's video ---------------------------------------------------------------------------


def _quota(free: int | None, *, in_seconds: bool = True) -> AvatarQuota:
    return AvatarQuota(0, 0, in_seconds, free, free)


def test_why_crear_is_off_for_the_months_video() -> None:
    assert vm.seconds_block(_quota(10), 1, 18) == (
        "Tu avatar usa unos 18 s de video y este mes te quedan 10 s libres. Acorta lo que "
        "dice o quítalo para crear tu video.",
        "No te alcanzan los segundos de video.",
    )
    assert vm.seconds_block(_quota(10), 2, 18)[0] == (
        "Tus avatares usan unos 18 s de video y este mes te quedan 10 s libres. Acorta lo "
        "que dicen o quita uno para crear tu video."
    )
    assert vm.seconds_block(_quota(0), 1, 18, "1 de enero")[0] == (
        "Este mes no te quedan segundos de video libres. Vuelven el 1 de enero. Quita el "
        "avatar para crear tu video ahora."
    )
    assert "Quita los avatares" in vm.seconds_block(_quota(0), 2, 18)[0]
    for quota, seconds in ((_quota(18), 18), (_quota(None), 99), (None, 99)):
        assert vm.seconds_block(quota, 1, seconds) == ("", "")
    # a plan that counts videos: the screen has no words for it, the server checks
    assert vm.seconds_block(_quota(0, in_seconds=False), 2, 99) == ("", "")


@pytest.mark.parametrize("in_seconds", [True, False])
@pytest.mark.parametrize("unlimited", [True, False])
@pytest.mark.parametrize("video_quota", [0, 40])
@pytest.mark.parametrize("used", [0, 30, 40])
@pytest.mark.parametrize("held", [(0, 0), (1, 6), (3, 50)])
def test_the_screen_refuses_the_months_video_exactly_when_the_server_does(
    in_seconds: bool, unlimited: bool, video_quota: int, used: int, held: tuple[int, int]
) -> None:
    balance = CreationsBalance(
        quota=0,
        used=0,
        weights_version="v3",
        video_quota=video_quota,
        videos_used=used,
        unlimited=unlimited,
        video_in_seconds=in_seconds,
    )
    server = SimpleNamespace(
        _content=SimpleNamespace(creations=SimpleNamespace(balance=lambda **_k: balance)),
        _store=SimpleNamespace(pending_block_seconds=lambda **_k: held),
    )
    quota = ClipAvatarService.avatar_quota(server, tenant_id=_TENANT, brand_id=_BRAND)
    for avatars, seconds in ((1, 4), (1, 10), (2, 40), (3, 90)):
        try:
            ClipAvatarService._refuse_without_quota(
                server, _TENANT, _BRAND, seconds, blocks=avatars
            )
            refused = False
        except NotEnoughCreations:
            refused = True
        blocked = bool(vm.seconds_block(quota, avatars, seconds)[0])
        # never stricter; the same in seconds
        assert blocked is (refused and in_seconds)


@pytest.mark.usefixtures("avatars_on")
def test_crear_is_off_without_seconds_and_counts_the_servers_seconds() -> None:
    state = _state()
    block = _add_avatar(state)
    _write(state, block, "Hola, ven a probar el dos por uno de los martes en la tienda.")
    placements = [ClipAvatarPlacement.model_validate(p) for p in state._clip_avatar_placements()]
    needed = plan_seconds(placements)
    state._clip_avatar_quota = _quota(needed)
    assert state._clip_avatar_quota_block() == ("", "")
    state._clip_avatar_quota = _quota(needed - 1)
    assert state._clip_avatar_quota_block()[1] == vm.FOOT_NO_VIDEO_SECONDS
    state.clip_avatars = []
    assert state._clip_avatar_quota_block() == ("", "")


# -- «Después, al aprobar» -----------------------------------------------------------------------


def _review(entries: list[dict[str, str]], **kw: object) -> dict[str, str]:
    month = {"seconds_left": 40, "seconds_quota": 80, **kw}
    return ai_block_vm.review_cost_lines([], entries, previews_left=12, previews_quota=20, **month)


def test_the_review_says_the_avatars_seconds_too() -> None:
    one = _review([], avatar_line="x", avatars=1, avatar_seconds=18)
    assert one["later"] == (
        "Después, al aprobar: unos 18 s de video, los de tu avatar. Este mes te quedan 40 s."
    )
    two = _review([], avatar_line="x", avatars=2, avatar_seconds=18, seconds_quota=0)
    assert two["later"] == "Después, al aprobar: unos 18 s de video, los de tus avatares."
    parts = [{"seconds": "3"}, {"seconds": "5"}]
    mixed = _review(parts, avatar_line="x", avatars=2, avatar_seconds=18)
    assert mixed["later"] == (
        "Después, al aprobar: unos 27 s de video: 9 s de tus partes con IA (la de 3 s cuenta "
        "como 4) y unos 18 s de tus avatares. Este mes te quedan 40 s."
    )
    counted = _review([], avatar_line="x", avatars=2, avatar_seconds=18, in_seconds=False)
    assert counted["later"] == "Después, al aprobar: unos 18 s de video, los de tus avatares."


def _mixed_review(parts: int, adopted: int, avatars: int = 1) -> dict[str, str]:
    """`review_cost_lines` as the screen asks it: the avatars' line counts what «Crear»
    still makes; approval charges every part's seconds."""
    return ai_block_vm.review_cost_lines(
        [],
        [{"seconds": 4}] * parts,
        previews_left=12,
        previews_quota=20,
        seconds_left=60,
        seconds_quota=60,
        avatar_line=vm.create_cost_line(_MONTH, avatars, parts - adopted, tried=adopted > 0),
        avatars=avatars,
        avatar_seconds=5,
        adopted=adopted,
    )


def test_an_adopted_try_is_not_counted_again() -> None:
    mixed = _mixed_review(parts=2, adopted=1)  # one part tried, one not, one avatar
    line = (
        "Ahora, al crear: 2 vistas previas, una por cada avatar y cada parte que no probaste. "
        "Te quedan 12."
    )
    assert mixed["now"] == mixed["foot"] == line
    assert mixed["not_counted"] == f"{ai_block_vm.NOT_COUNTED_LINE} {_NOT_OUT}"
    every = _mixed_review(parts=2, adopted=2)
    assert every["now"] == every["foot"] == "Usa 1 vista previa. Te quedan 12."
    assert every["not_counted"] == _NOT_OUT
    # the seconds of a tried part are still charged at approval
    assert mixed["later"] == every["later"] == _mixed_review(parts=2, adopted=0)["later"]
    assert vm.create_block(vm.Previews(left=2, quota=20), 1, 1) == ("", "")


@pytest.mark.usefixtures("avatars_on")
def test_the_state_takes_the_tried_parts_out_of_what_crear_uses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state()
    state._clip_avatar_previews = vm.Previews(left=2, quota=20, renews="1 de enero")
    _add_avatar(state)
    new = {"parts": 2}
    monkeypatch.setattr(CreativeState, "_clip_new_ai_parts", lambda self: new["parts"])
    assert state._clip_avatar_quota_block()[0]  # three vistas previas, two left
    new["parts"] = 1  # one of the two was tried
    assert state._clip_avatar_quota_block() == ("", "")


# -- the provider -------------------------------------------------------------------------------


def test_the_provider_reads_the_servers_preview_use() -> None:
    asked: list[dict[str, object]] = []

    def use(**kw: object) -> PreviewUse:
        asked.append(kw)
        return PreviewUse(uses=1, left=12, quota=20, renews_on=date(2027, 1, 1))

    service = SimpleNamespace(create_preview_use=use)
    assert provider.clip_avatar_previews(_TENANT, _BRAND, service=service) == _MONTH
    assert asked == [{"tenant_id": _TENANT, "brand_id": _BRAND, "avatars": 1}]
    none = SimpleNamespace(create_preview_use=lambda **_k: None)
    assert provider.clip_avatar_previews(_TENANT, _BRAND, service=none) is None
    assert provider.clip_avatar_previews(_TENANT, _BRAND, service=object()) is None


# -- «Crear»: the number follows the timeline ---------------------------------------------------


@pytest.mark.usefixtures("avatars_on")
def test_the_review_follows_the_avatars_and_blocks_crear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state()
    assert not state.clip_ai_review_shown and state.clip_ai_review == {}
    state._clip_avatar_previews = _MONTH
    first = _add_avatar(state)
    assert state.clip_ai_review_shown
    assert state.clip_ai_review["now"] == "Usa 1 vista previa. Te quedan 12."
    assert state.clip_ai_review["not_counted"] == _NOT_OUT
    assert state.clip_ai_review["later"] == (
        "Después, al aprobar: unos 5 s de video, los de tu avatar."
    )
    _write(state, first, "Hola")
    second = _add_avatar(state, 3.0)
    assert state.clip_ai_review["now"].startswith("Ahora, al crear: 2 vistas previas")
    state._clip_remove_avatar(second)
    assert state.clip_ai_review["now"] == "Usa 1 vista previa. Te quedan 12."
    assert state._clip_avatar_quota_block() == ("", "")

    state._clip_avatar_previews = _NONE_LEFT
    body, foot = state._clip_avatar_quota_block()
    assert body.endswith("Quita el avatar para crear tu video ahora.")
    monkeypatch.setattr(CreativeState, "gen_is_last_view", property(lambda self: True))
    assert state.create_primary_disabled and state.create_reason == foot

    state._clip_remove_avatar(first)
    assert state._clip_avatar_quota_block() == ("", "")
    assert not state.clip_ai_review_shown


@pytest.mark.usefixtures("avatars_on")
async def test_the_mount_keeps_the_months_previews(monkeypatch: pytest.MonkeyPatch) -> None:
    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return _TENANT, _BRAND, _USER

    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    reads = provider.ClipAvatarReads(enabled={"presenter": True}, previews=_MONTH)
    monkeypatch.setattr(state_module, "clip_avatar_reads", lambda t, b: reads)
    business = {"id": str(_TENANT)}

    async def get_state(self: CreativeState, _cls: type) -> object:
        return SimpleNamespace(session_tenant_id=business["id"])

    monkeypatch.setattr(CreativeState, "get_state", get_state, raising=False)
    state = _state()
    await CreativeState.load_clip_avatar_reads.fn(_Proxy(state))
    assert state._clip_avatar_previews == _MONTH
    # another business by the time the read lands: its numbers are not written
    state._clip_avatar_previews = None
    business["id"] = str(uuid4())
    await CreativeState.load_clip_avatar_reads.fn(_Proxy(state))
    assert state._clip_avatar_previews is None


# -- «Intentar de nuevo» ------------------------------------------------------------------------


async def test_retry_says_its_cost_and_is_off_without_previews(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip, block = str(uuid4()), str(uuid4())
    done: list[object] = []
    monkeypatch.setattr(wait_module, "retry_clip_avatar", lambda *a: done.append(a))
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)
    month = {"now": _NONE_LEFT}
    monkeypatch.setattr(wait_module, "clip_retry_previews", lambda t: month["now"])
    state = ClipWaitState()
    state._previews = _NONE_LEFT
    state.blocks = [_failed_row(clip, block)]
    assert state.retry_note == state.retry_off == vm.retry_no_previews("1 de enero")
    # the tap reaches the server side of the screen, which reads the balance again
    assert not state.retry_locked
    [e async for e in ClipWaitState.retry.fn(_WaitProxy(state), clip, block)]  # type: ignore[arg-type]
    assert done == [] and state.busy_block == ""
    assert state.announcement == vm.retry_no_previews("1 de enero")  # said again
    month["now"] = _MONTH  # it was old: now there are
    [e async for e in ClipWaitState.retry.fn(_WaitProxy(state), clip, block)]  # type: ignore[arg-type]
    # that tap only reads: the cost is on screen and nothing was made
    assert done == [] and state.busy_block == "" and state.retry_off == ""
    assert state.announcement == state.retry_note == vm.retry_cost(state.day_cap, _MONTH)
    [e async for e in ClipWaitState.retry.fn(_WaitProxy(state), clip, block)]  # type: ignore[arg-type]
    assert len(done) == 1
    state.day_left = 0
    assert state.retry_locked


async def test_a_refusal_for_previews_turns_the_button_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip, block = str(uuid4()), str(uuid4())
    monkeypatch.setattr(wait_module, "acting_user_id", lambda tenant_id: _USER)

    def refused(*a: object) -> None:
        raise NotEnoughCreations(previews=1, previews_left=0)

    monkeypatch.setattr(wait_module, "retry_clip_avatar", refused)
    state = ClipWaitState()
    state._previews = _MONTH
    state.blocks = [_failed_row(clip, block)]
    [e async for e in ClipWaitState.retry.fn(_WaitProxy(state), clip, block)]  # type: ignore[arg-type]
    assert state.refusals == {} and state.retry_off == vm.retry_no_previews("1 de enero")


# -- a refusal at «Crear», and what is forgotten --------------------------------------------------


@pytest.mark.parametrize(
    ("refusal", "said"),
    [
        (NotEnoughCreations(videos=18, videos_left=0, video_quota=40), "segundos de video"),
        (NotEnoughCreations(previews=1, previews_left=0), "vistas previas"),
    ],
)
async def test_a_refusal_at_crear_says_what_ran_out(
    monkeypatch: pytest.MonkeyPatch, refusal: NotEnoughCreations, said: str
) -> None:
    _session(monkeypatch)

    def refuse(*args: object, **kwargs: object) -> None:
        raise refusal

    monkeypatch.setattr(state_module, "submit_brief", refuse)
    state = _last_step()
    await _press_crear(state)
    assert said in state.create_error
    other = {"segundos de video": "vistas previas", "vistas previas": "segundos de video"}[said]
    assert other not in state.create_error


def test_emptying_the_editor_forgets_the_months_numbers() -> None:
    state = CreativeState()
    state._clip_avatar_previews, state._clip_avatar_quota = _MONTH, _quota(3)
    state._reset_clip_editor()
    assert state._clip_avatar_previews is None and state._clip_avatar_quota is None


@pytest.mark.parametrize("same", [True, False])
async def test_the_balance_read_again_is_only_kept_for_its_business(
    monkeypatch: pytest.MonkeyPatch, same: bool
) -> None:
    async def get_state(self: CreativeState, _cls: type) -> object:
        tenant = str(_TENANT) if same else str(uuid4())
        return SimpleNamespace(session_tenant_id=tenant)

    monkeypatch.setattr(CreativeState, "get_state", get_state, raising=False)
    monkeypatch.setattr(state_module, "creations_balance", lambda t, b: None)
    monkeypatch.setattr(state_module, "clip_avatar_month", lambda t, b: (_MONTH, _quota(3)))
    monkeypatch.setattr(CreativeState, "_clip_avatar_on", lambda self: True)
    state = CreativeState()
    state.clip_avatars = [{"uid": "a1"}]
    await state._refresh_creations.__func__(_Proxy(state), _TENANT, _BRAND)
    assert (state._clip_avatar_previews == _MONTH) is same
    assert (state._clip_avatar_quota is not None) is same


# -- approval: what «Crear» accepts but could not be approved --------------------------------------


def _held_quota(left: int | None, held: int = 0) -> AvatarQuota:
    free = None if left is None else max(0, left - held)
    return AvatarQuota(1 if held else 0, held, True, left, free)


def test_the_approval_warning_words() -> None:
    assert vm.approval_warning(_held_quota(20), 27, 1) == (
        "Este video usa unos 27 s y este mes te quedan 20 s: todavía no te alcanza para "
        "aprobarlo. Quita un avatar o una parte con IA, o acorta lo que dice tu avatar."
    )
    two = vm.approval_warning(_held_quota(1), 27, 2)
    assert "te queda 1 s:" in two and two.endswith("lo que dicen tus avatares.")
    counts_videos = AvatarQuota(0, 0, False, 1, 1)
    for quota in (None, _held_quota(None), counts_videos, _held_quota(27)):
        assert vm.approval_warning(quota, 27, 1) == ""


@pytest.mark.parametrize("held", [0, 35])
@pytest.mark.parametrize("seconds", [19, 20, 21, 40])
def test_the_warning_shows_exactly_when_approval_would_refuse(held: int, seconds: int) -> None:
    balance = CreationsBalance(
        quota=0,
        used=0,
        weights_version="v3",
        video_quota=80,
        videos_used=60,
        video_in_seconds=True,
    )
    refused = balance.video_shortfall(seconds) is not None  # `_charge_videos` at approval
    quota = _held_quota(balance.videos_left, held)
    assert bool(vm.approval_warning(quota, seconds, 1)) is refused


def _mixed(monkeypatch: pytest.MonkeyPatch, quota: AvatarQuota) -> CreativeState:
    """One avatar and one AI part (its own token and entry stubbed: the numbers only)."""
    state = _state()
    _write(state, _add_avatar(state), "a" * 150)  # 10 s
    state._clip_avatar_quota = quota
    state.videos_left, state.videos_quota, state.creations_left = 40, 80, 5
    monkeypatch.setattr(CreativeState, "_clip_ai_tokens", lambda self: ["ai"])
    monkeypatch.setattr(ai_block_vm, "plans", lambda *a, **k: [{"seconds": "10"}, {"seconds": "7"}])
    monkeypatch.setattr(CreativeState, "_form_problem", lambda self: "")
    monkeypatch.setattr(CreativeState, "_clip_refs_over", lambda self: [])
    monkeypatch.setattr(CreativeState, "_on_summary", lambda self: True)
    return state


@pytest.mark.usefixtures("avatars_on")
def test_the_summary_warns_and_says_one_balance(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _mixed(monkeypatch, _held_quota(20))
    assert state.gen_creations_notice.startswith("Este video usa unos 27 s y este mes te")
    assert state._clip_avatar_quota_block() == ("", "")  # «Crear» stays on
    assert "Este mes" not in state.clip_ai_review["later"]
    state._clip_avatar_quota = _held_quota(30)
    state.videos_left = 30
    assert state.gen_creations_notice == ""
    assert state.clip_ai_review["later"].endswith("Este mes te quedan 30 s.")
    # something else keeps «Crear» off: no warning beside it
    state._clip_avatar_quota = _held_quota(20)
    monkeypatch.setattr(CreativeState, "_form_problem", lambda self: "Falta el tema.")
    assert state._clip_approval_warning() == ""


@pytest.mark.usefixtures("avatars_on")
def test_with_seconds_held_the_summary_says_the_free_ones_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state()
    block = _add_avatar(state)
    _write(state, block, "a" * 150)  # 10 s; 40 left, 35 held: 5 free
    state.videos_left, state.videos_quota, state.creations_left = 40, 80, 5
    state._clip_avatar_quota = _held_quota(40, 35)
    assert "35 s están apartados" in state._clip_avatar_quota_block()[0]
    assert "Este mes" not in state.clip_ai_review["later"]
    _write(state, block, "a" * 45)  # 3 s: fits
    assert state._clip_avatar_quota_block() == ("", "")
    assert state.clip_ai_review["later"].endswith("de tu avatar.")  # held: no balance


def test_a_plan_of_one_preview_is_said_in_singular() -> None:
    body = vm.create_block(vm.Previews(left=0, quota=1, renews="1 de enero"), 1)[0]
    assert body == (
        "Ya usaste tu vista previa de este mes. Vuelve el 1 de enero. "
        "Quita el avatar para crear tu video ahora."
    )


async def test_a_refusal_for_held_seconds_gives_no_figure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch)

    def refuse(*args: object, **kwargs: object) -> None:
        raise NotEnoughCreations(videos=45, videos_left=40, video_quota=80)

    monkeypatch.setattr(state_module, "submit_brief", refuse)
    state = _last_step()
    await _press_crear(state)
    assert state.create_error == vm.FOOT_NO_VIDEO_SECONDS


@pytest.mark.usefixtures("avatars_on")
def test_with_only_the_held_seconds_in_the_way_no_balance_and_no_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 27 s of this video: they fit the 40 left, not the 20 free
    state = _mixed(monkeypatch, _held_quota(40, 20))
    assert state.gen_creations_notice == ""
    assert state._clip_avatar_quota_block() == ("", "")
    assert state.clip_ai_review["later"].endswith("de tu avatar.")
    # even with all of it in the free seconds, what is held leaves the balance out
    state._clip_avatar_quota = _held_quota(40, 10)
    assert state.clip_ai_review["later"].endswith("de tu avatar.")
    state._clip_avatar_quota = _held_quota(40)
    assert state.clip_ai_review["later"].endswith("Este mes te quedan 40 s.")


_PANEL = "Este mes te quedan 40 s de video, pero están apartados para otros videos que "
_SHORT = (
    "Tu avatar usa unos 10 s de video. Este mes te quedan 40 s, pero 35 s están apartados "
    "para otros videos que aún no apruebas. Acorta lo que dice o quítalo para crear tu video."
)
_ALL_HELD = _PANEL + "aún no apruebas. Quita el avatar para crear tu video ahora."


@pytest.mark.parametrize(
    ("left", "held", "body"),
    [
        (40, 20, ""),
        (40, 35, _SHORT),
        (40, 40, _ALL_HELD),
        (40, 45, _ALL_HELD),
        (
            0,
            20,
            "Este mes no te quedan segundos de video libres. Vuelven el 1 de enero. Quita "
            "el avatar para crear tu video ahora.",
        ),
        (
            5,
            0,
            "Tu avatar usa unos 10 s de video y este mes te quedan 5 s libres. Acorta lo que "
            "dice o quítalo para crear tu video.",
        ),
    ],
)
def test_why_crear_is_off_with_seconds_held(left: int, held: int, body: str) -> None:
    assert vm.seconds_block(_held_quota(left, held), 1, 10, "1 de enero")[0] == body


def test_held_seconds_in_singular_and_plural() -> None:
    assert vm.seconds_block(_held_quota(40, 1), 2, 40)[0] == (
        "Tus avatares usan unos 40 s de video. Este mes te quedan 40 s, pero 1 s está "
        "apartado para otros videos que aún no apruebas. Acorta lo que dicen o quita uno "
        "para crear tu video."
    )
    assert vm.seconds_block(_held_quota(1, 1), 2, 10)[0] == (
        "Este mes te queda 1 s de video, pero está apartado para otros videos que aún no "
        "apruebas. Quita los avatares para crear tu video ahora."
    )


@pytest.mark.usefixtures("avatars_on")
@pytest.mark.parametrize("held", [0, 20])
def test_the_review_names_no_second_balance_with_seconds_held(held: int) -> None:
    state = _state()
    _write(state, _add_avatar(state), "a" * 150)  # 10 s
    state.videos_left, state.videos_quota, state.creations_left = 40, 80, 5
    state._clip_avatar_quota = _held_quota(40, held)
    assert state._clip_avatar_quota_block() == ("", "")
    assert ("Este mes" in state.clip_ai_review["later"]) is (held == 0)


@pytest.mark.parametrize(
    ("avatars", "parts", "tried", "what"),
    [
        (1, 1, False, "cada avatar y cada parte con IA"),
        (1, 1, True, "cada avatar y cada parte que no probaste"),
        (2, 2, False, "cada avatar y cada parte con IA"),
        (2, 2, True, "cada avatar y cada parte que no probaste"),
        (2, 0, True, "cada avatar"),  # every part tried: as without parts
    ],
)
def test_the_cost_names_the_parts_not_tried_only_beside_a_tried_one(
    avatars: int, parts: int, tried: bool, what: str
) -> None:
    line = vm.create_cost_line(_MONTH, avatars, parts, tried=tried)
    assert line == (
        f"Ahora, al crear: {avatars + parts} vistas previas, una por {what}. Te quedan 12."
    )


@pytest.mark.parametrize(
    ("avatars", "parts", "tried", "remove"),
    [
        (1, 1, False, "Quita un avatar o una parte con IA,"),
        (1, 1, True, "Quita un avatar o una parte que no probaste,"),
        (2, 1, False, "Quita 2 entre avatares y partes con IA,"),
        (2, 2, True, "Quita 3 entre avatares y partes que no probaste,"),
    ],
)
def test_short_of_some_names_the_parts_not_tried(
    avatars: int, parts: int, tried: bool, remove: str
) -> None:
    body, _foot = vm.create_block(vm.Previews(left=1, quota=20), avatars, parts, tried=tried)
    assert body == (
        f"Crear tu video usa {avatars + parts} vistas previas y este mes te queda 1. {remove} "
        "o espera al próximo mes."
    )


@pytest.mark.parametrize(
    ("parts", "tried", "own", "way"),
    [
        (1, False, True, "Quita el avatar y la parte con IA para"),
        (2, False, True, "Quita el avatar y las partes con IA para"),
        (1, True, True, "Quita el avatar y la parte que no probaste para"),
        (2, True, True, "Quita el avatar y las partes que no probaste para"),
        (1, False, False, "Cambia el avatar y la parte con IA por fotos o videos tuyos para"),
        (
            2,
            True,
            False,
            "Cambia el avatar y las partes que no probaste por fotos o videos tuyos para",
        ),
        (0, True, True, "Quita el avatar para"),  # every part tried: as without parts
    ],
)
def test_no_previews_names_the_parts_not_tried(
    parts: int, tried: bool, own: bool, way: str
) -> None:
    body, _foot = vm.create_block(
        vm.Previews(left=0, quota=20), 1, parts, own_media=own, tried=tried
    )
    assert body == (
        "Ya usaste tus 20 vistas previas de este mes. Vuelven el próximo mes. "
        f"{way} crear tu video ahora."
    )
