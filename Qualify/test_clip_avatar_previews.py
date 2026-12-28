"""m-25420979 (screen): what each avatar of a Clip uses of the month's vistas previas, said
before «Crear» and beside «Intentar de nuevo», and why both are off without enough.

Offline and free: `ClipAvatarService` is always a double; no vendor, worker or database."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.final_video import PreviewUse

from . import clip_avatar_vm as vm
from . import clip_wait_state as wait_module
from . import creative_provider as provider
from . import creative_state as state_module
from . import reel_parts_vm
from .clip_wait_state import ClipWaitState
from .creative_state import CreativeState
from .test_clip_avatar_editor import _BRAND, _TENANT, _USER, _failed_row, _WaitProxy
from .test_clip_avatar_track import _add_avatar, _state, _write, avatars_on  # noqa: F401
from .test_generator_campaign import _Proxy

_MONTH = vm.Previews(left=12, quota=20, renews="1 de enero")
_NONE_LEFT = vm.Previews(left=0, quota=20, renews="1 de enero")
_NOT_OUT = "Si un avatar no sale, te devolvemos su vista previa."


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
    # taking the avatar out would not be enough with AI parts: the month's plain words
    assert vm.create_block(_NONE_LEFT, 1, 1)[0] == (
        "Ya usaste tus 20 vistas previas de este mes. Vuelven el 1 de enero."
    )
    assert vm.create_block(vm.Previews(left=2, quota=20), 2, 1) == (
        reel_parts_vm.FOOT_SHORT,
        reel_parts_vm.FOOT_SHORT,
    )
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
    assert state.clip_ai_review["later"] == ""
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
    state = _state()
    await CreativeState.load_clip_avatar_reads.fn(_Proxy(state))
    assert state._clip_avatar_previews == _MONTH


# -- «Intentar de nuevo» ------------------------------------------------------------------------


async def test_retry_says_its_cost_and_is_off_without_previews(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip, block = str(uuid4()), str(uuid4())
    done: list[object] = []
    monkeypatch.setattr(wait_module, "retry_clip_avatar", lambda *a: done.append(a))
    state = ClipWaitState()
    state._previews = _NONE_LEFT
    state.blocks = [_failed_row(clip, block)]
    assert state.retry_note == state.retry_off == vm.retry_no_previews("1 de enero")
    [e async for e in ClipWaitState.retry.fn(_WaitProxy(state), clip, block)]  # type: ignore[arg-type]
    assert done == []
    state._previews = _MONTH
    assert "(te quedan 12)" in state.retry_note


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
