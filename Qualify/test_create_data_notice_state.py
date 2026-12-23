"""The notice's state: it reads the business only when the words ask for it, and only for
Imagen and Carrusel with the text on the image."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from . import create_data_notice as module
from . import create_data_notice_vm as vm
from .create_data_notice import CreateDataNoticeState

_T = "a0000000-0000-4000-8000-000000000001"
_B = "b0000000-0000-4000-8000-000000000001"


def _create(kind: str = "carousel") -> SimpleNamespace:
    return SimpleNamespace(
        brief_kind=kind,
        brief_topic="Abrimos hasta las 11",
        ad_scene_prompt="Ven al local",
        create_step_n=2,
        _create_loaded_identity=(_T, _B, "s"),
    )


def _wire(
    monkeypatch: pytest.MonkeyPatch, create: SimpleNamespace, *, offered: bool = True
) -> list[tuple[UUID, UUID]]:
    reads: list[tuple[UUID, UUID]] = []

    async def get_state(_self: Any, _cls: type) -> SimpleNamespace:
        return create

    def facts(tenant: UUID, brand: UUID) -> SimpleNamespace:
        reads.append((tenant, brand))
        return SimpleNamespace(hours=None, location="Calle 1", payment=None)

    async def enter(self: Any) -> Any:
        return self

    async def leave(self: Any, *_: Any) -> None:
        return None

    monkeypatch.setattr(CreateDataNoticeState, "get_state", get_state)
    monkeypatch.setattr(CreateDataNoticeState, "__aenter__", enter, raising=False)
    monkeypatch.setattr(CreateDataNoticeState, "__aexit__", leave, raising=False)
    monkeypatch.setattr(module, "load_business_facts", facts)
    monkeypatch.setattr(module, "_image_layer_offered", lambda _t: offered)
    return reads


def _new() -> CreateDataNoticeState:
    return CreateDataNoticeState(_reflex_internal_init=True)


async def test_the_step_checks_the_text_of_its_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    create = _create()
    reads = _wire(monkeypatch, create)
    state = _new()
    await CreateDataNoticeState.check_current.fn(state)
    assert [n.text for n in state.notices] == [vm.MISSING_HOURS]
    assert reads == [(UUID(_T), UUID(_B))]
    create.brief_kind = "static_flyer"
    await CreateDataNoticeState.check_current.fn(state)
    assert [n.text for n in state.notices] == ["Tu dirección guardada: Calle 1"]


@pytest.mark.parametrize("kind", ["clip", "avatar_video", "creator_script", "template"])
async def test_not_in_video_script_or_template(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    reads = _wire(monkeypatch, _create(kind))
    state = _new()
    await CreateDataNoticeState.check.fn(state, "Abrimos hoy")
    assert state.notices == [] and reads == []


async def test_nothing_is_read_without_the_words_or_the_text_on_the_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads = _wire(monkeypatch, _create())
    state = _new()
    await CreateDataNoticeState.check.fn(state, "24 horas de sabor, 2 x 1")
    _wire(monkeypatch, _create(), offered=False)
    await CreateDataNoticeState.check.fn(state, "Abrimos hoy")
    assert state.notices == [] and reads == []


async def test_going_to_the_data_keeps_the_step(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire(monkeypatch, _create())
    event = await CreateDataNoticeState.go.fn(_new(), "horario")
    assert "/brand/negocio?dato=horario&volver=%2Fcreate%3Fpaso%3D2" in str(event)


async def test_both_missing_asks_for_one_after_the_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _wire(monkeypatch, _create())
    event = await CreateDataNoticeState.go.fn(_new(), "")
    assert "/brand/negocio?volver=%2Fcreate%3Fpaso%3D2&ambos=1" in str(event).replace(
        "\\u0026", "&"
    )
