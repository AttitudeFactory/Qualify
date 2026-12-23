"""m-25042545: «El estilo de tu marca» in Tu marca — the previous styles and going back to
one. Offline: the provider is stubbed; `test_brand_style_db.py` drives the real one."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from qualify_api.creative.brand_style import StyleActivation, StyleAssetGone

from . import brand_style_provider as provider
from . import brand_style_state as state_module
from . import brand_style_vm as vm
from .auth_state import AuthState, business_state_classes
from .brand_kit_editor import _section_icon, brand_edit_index
from .brand_style_state import BrandStyleState
from .brand_style_ui import brand_style_section
from .catalog_gallery_vm import StyleImageVM

_TENANT = UUID("a0000000-0000-4000-8000-000025042545")
_A, _B, _C = (UUID(int=n) for n in (1, 2, 3))
_COLORS = {"background": "#0b1f3a", "surface": "#fff6e0", "accent": "#ffd200"}
_NAMES = {_A: "Azul horno", _B: "Noche morada", _C: "Verde huerta"}


def _line(version: UUID, day: int) -> StyleActivation:
    when = datetime(2026, 12, day, 2, 0, tzinfo=UTC)
    return StyleActivation(uuid4(), version, _NAMES[version], "choose", when, _COLORS)


def test_each_previous_style_is_listed_once_and_never_the_one_in_use() -> None:
    history = [_line(_A, 18), _line(_B, 10), _line(_A, 5), _line(_B, 3), _line(_C, 2)]
    current, previous = vm.style_rows(history, ZoneInfo("UTC"), date(2026, 12, 22))
    assert current["name"] == "Azul horno" and current["date"] == "Desde el 18 de diciembre"
    assert [row["name"] for row in previous] == ["Noche morada", "Verde huerta"]
    assert previous[0]["date"] == "Usado desde el 10 de diciembre"
    assert previous[0]["label"] == (
        "Volver a este estilo: Noche morada, usado desde el 10 de diciembre"
    )


def test_dates_are_the_business_s_own_and_an_empty_history_has_no_style() -> None:
    current, _ = vm.style_rows([_line(_A, 18)], ZoneInfo("America/Bogota"), date(2027, 1, 2))
    assert current["date"] == "Desde el 17 de diciembre de 2026"
    assert vm.style_rows([], ZoneInfo("UTC"), date(2026, 12, 22)) == ({}, [])


class _World:
    """The provider as a list of activations, newest first."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *history: UUID) -> None:
        monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
        self.history = list(history)
        self.reads = 0
        self.writes: list[tuple[UUID, str, str]] = []
        self.auth: Any = None
        self.on_read: Any = None
        self.unreadable = False
        self.failure: Exception | None = None
        self.commits_before_failing = False
        auth = AuthState()
        auth.session_tenant_id = str(_TENANT)
        auth._auth_user_id = str(_C)
        self.auth = auth
        self.state = BrandStyleState()

        async def get_state(_self: Any, _cls: type) -> Any:
            return auth

        monkeypatch.setattr(BrandStyleState, "get_state", get_state)
        monkeypatch.setattr(provider, "load_styles", self.load_styles)
        monkeypatch.setattr(provider, "go_back", self.go_back)
        #: version id -> how many images it draws; None = they cannot be read
        self.images: dict[UUID, int] | None = {}
        monkeypatch.setattr(provider, "load_style_images", self.load_style_images)

    def load_styles(self, tenant_id: UUID) -> tuple[dict[str, str], list[dict[str, str]]]:
        assert tenant_id == _TENANT
        self.reads += 1
        if self.on_read is not None:
            self.on_read()
        if self.unreadable:
            raise RuntimeError("database")
        lines = [_line(v, 20 - i) for i, v in enumerate(self.history)]
        return vm.style_rows(lines, ZoneInfo("UTC"), date(2026, 12, 22))

    def load_style_images(self, tenant_id: UUID, version_id: UUID) -> list[StyleImageVM]:
        assert tenant_id == _TENANT
        if self.images is None:
            raise RuntimeError("database")
        return [StyleImageVM(src="", label=str(n)) for n in range(self.images.get(version_id, 0))]

    def go_back(
        self, tenant_id: UUID, version_id: UUID, *, request_key: str, auth_user_id: str
    ) -> None:
        assert tenant_id == _TENANT
        self.writes.append((version_id, request_key, auth_user_id))
        if self.failure is not None:
            if self.commits_before_failing:
                self.history.insert(0, version_id)
            raise self.failure
        if self.history[0] != version_id:
            self.history.insert(0, version_id)

    async def load(self) -> None:
        await BrandStyleState.load.fn(self.state)

    async def ask(self, version: UUID) -> None:
        await BrandStyleState.ask.fn(self.state, str(version))

    async def confirm(self) -> list[Any]:
        return [event async for event in BrandStyleState.confirm.fn(self.state)]


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    return _World(monkeypatch, _A, _B)


async def test_switch_off_reads_and_writes_nothing(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.load()
    await world.ask(_B)
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    assert await world.confirm() == []
    assert world.writes == [] and not world.state.enabled and not world.state.dialog_open
    reads = world.reads
    await world.load()
    await world.ask(_B)
    assert world.reads == reads and not world.state.enabled and world.state.current == {}
    assert not world.state.loading and not world.state.dialog_open


async def test_the_images_are_those_of_the_style_in_use(world: _World) -> None:
    world.images = {_A: 6, _B: 1}
    await world.load()
    assert len(world.state.images) == 6
    assert world.state.images_title == "Ver las imágenes de este estilo (6)"
    await world.ask(_B)
    await world.confirm()
    assert world.state.images_title == "Ver la imagen de este estilo"
    world.images = {}
    await world.load()
    assert world.state.images == [] and world.state.current["id"] == str(_B)


async def test_unreadable_images_leave_the_card_as_it_was(world: _World) -> None:
    world.images = None
    await world.load()
    assert world.state.images == [] and world.state.load_error == ""
    assert world.state.current["name"] == "Azul horno" and world.state.previous


async def test_one_style_has_no_previous_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _World(monkeypatch, _A)
    await world.load()
    assert world.state.current["name"] == "Azul horno"
    assert world.state.previous == [] and world.state.more == []


async def test_going_back_moves_the_style_in_use(world: _World) -> None:
    await world.load()
    await world.ask(_B)
    assert world.state.dialog_open and world.state.chosen_name == "Noche morada"
    assert world.state.focus_id == f"{state_module.BACK_ID}{_B}"
    events = await world.confirm()
    assert len(events) == 1 and "Listo, tus im" in str(events[0])
    assert world.writes[0][0] == _B and world.writes[0][2] == str(_C)
    assert world.state.current["name"] == "Noche morada"
    assert [row["name"] for row in world.state.previous] == ["Azul horno"]
    assert world.state.focus_id == state_module.HEADING_ID
    assert not world.state.busy and not world.state.dialog_open


async def test_a_double_tap_is_one_change(world: _World) -> None:
    await world.load()
    await world.ask(_B)
    await world.confirm()
    assert await world.confirm() == []
    assert len(world.writes) == 1
    world.state.dialog_open = world.state.busy = True
    assert await world.confirm() == []  # the first tap is still being saved
    BrandStyleState.set_dialog_open.fn(world.state, False)
    assert world.state.dialog_open and len(world.writes) == 1


async def test_a_retry_of_the_same_style_keeps_its_key(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _World(monkeypatch, _A, _B, _C)
    world.failure = RuntimeError("database")
    await world.load()
    for version in (_B, _B, _C):
        await world.ask(version)
        await world.confirm()
    keys = [key for _version, key, _login in world.writes]
    assert keys[0] == keys[1] != keys[2]
    assert world.state.warning == vm.FAILED and world.state.focus_id == state_module.WARNING_ID
    assert world.state.current["name"] == "Azul horno"


async def test_a_style_whose_image_was_removed_says_so(world: _World) -> None:
    world.failure = StyleAssetGone("asset://gone")
    await world.load()
    await world.ask(_B)
    assert await world.confirm() == []
    assert world.state.warning == vm.asset_gone("Noche morada")
    assert not world.state.dialog_open and world.state.current["name"] == "Azul horno"


async def test_a_failure_after_the_commit_counts_as_done(world: _World) -> None:
    world.failure, world.commits_before_failing = RuntimeError("connection lost"), True
    await world.load()
    await world.ask(_B)
    assert len(await world.confirm()) == 1
    assert world.state.warning == "" and world.state.current["name"] == "Noche morada"


async def test_a_style_that_is_not_listed_cannot_be_asked_for(world: _World) -> None:
    await world.load()
    await world.ask(uuid4())
    assert not world.state.dialog_open


async def test_a_failed_load_offers_to_retry(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_tenant: UUID) -> Any:
        raise RuntimeError("database")

    monkeypatch.setattr(provider, "load_styles", broken)
    await world.load()
    assert world.state.load_error == vm.LOAD_FAILED and not world.state.loading


async def test_a_style_another_tab_already_chose_is_done(world: _World) -> None:
    await world.load()
    await world.ask(_B)
    world.history.insert(0, _B)
    assert len(await world.confirm()) == 1
    assert world.state.current["name"] == "Noche morada" and world.state.warning == ""
    assert world.state.focus_id == state_module.HEADING_ID


async def test_no_listo_when_the_change_cannot_be_confirmed(world: _World) -> None:
    await world.load()
    await world.ask(_B)
    world.unreadable = True
    assert await world.confirm() == []
    assert world.state.load_error == vm.UNCONFIRMED
    assert not world.state.busy and not world.state.dialog_open


async def test_a_replayed_key_is_not_listo_and_is_renewed(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys: list[str] = []

    def replay(_t: UUID, _v: UUID, *, request_key: str, auth_user_id: str) -> None:
        keys.append(request_key)  # returns, and the style in use is still the other one

    monkeypatch.setattr(provider, "go_back", replay)
    await world.load()
    for _ in range(2):
        await world.ask(_B)
        assert await world.confirm() == []
    assert world.state.warning == vm.FAILED and keys[0] != keys[1]


async def test_a_logout_during_the_read_writes_nothing(world: _World) -> None:
    def log_out() -> None:
        world.auth.session_tenant_id = ""

    world.on_read = log_out
    await world.load()
    assert world.state.current == {} and world.state.previous == []
    assert not world.state.enabled and not world.state.loading and world.state.load_error == ""


def _wired(component: Any) -> set[tuple[str, str]]:
    """Every (trigger, handler) of the tree: ("on_click", "ask")."""
    found = {
        (trigger, event.handler.fn.__name__)
        for trigger, chain in component.event_triggers.items()
        for event in getattr(chain, "events", [])
    }
    return found.union(*(_wired(child) for child in component.children))


def test_the_section_is_wired_to_its_events() -> None:
    wired = _wired(brand_style_section(_section_icon("sparkles")))
    assert {
        ("on_mount", "load"),
        ("on_click", "load"),  # «Reintentar»
        ("on_click", "ask"),
        ("on_click", "confirm"),
        ("on_open_change", "set_dialog_open"),
    } <= wired


def test_the_state_is_reset_with_the_business() -> None:
    assert BrandStyleState in business_state_classes()


def test_the_card_sits_after_the_colours() -> None:
    page = str(brand_edit_index())
    assert page.index("seccion-paleta") < page.index("seccion-estilo") < page.index("seccion-voz")
    card = str(brand_style_section(_section_icon("sparkles")))
    for text in ("El estilo de tu marca", "Volver a este", "Estilos anteriores", "Cancelar"):
        assert text in card
