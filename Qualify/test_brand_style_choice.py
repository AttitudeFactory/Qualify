"""m-25042557: «¿Cómo se vería tu marca?» — comparing the proposed styles, marking, choosing one
and asking for others. Offline: the provider is stubbed; `test_brand_style_choice_db.py` drives
the real one."""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.creative import brand_style_rounds as rounds
from qualify_api.creative.brand_style import StyleAssetGone

from . import brand_style_choice_provider as provider
from . import brand_style_choice_state as state_module
from . import brand_style_choice_vm as vm
from .auth_state import AuthState, business_state_classes
from .brand_kit_editor import _section_icon, brand_edit_index
from .brand_style_choice_page import style_choice_index
from .brand_style_choice_state import StyleChoiceState
from .catalog_vm import STYLE_RETURN_LABEL, return_label_for
from .connections_state import SUPPORT_SCREEN_BRAND_STYLE, ConnectionsState

_TENANT = UUID("a0000000-0000-4000-8000-000025042557")
_LOGIN = str(UUID(int=77))
_NAMES = ("Neón morado", "Ola clara", "Crema suave", "Retro rosa")


def _round(status: str, *, reason: str | None = None, age_s: float = 0) -> Any:
    """What the screen reads of a round."""
    since = datetime.fromtimestamp(time.time() - age_s, UTC)
    return SimpleNamespace(
        id=uuid4(),
        status=status,
        problem=reason,
        problem_text="La foto es muy pequeña." if reason else None,
        created_at=since,
    )


def _proposals(count: int = 4, *, favorite: tuple[int, ...] = ()) -> tuple[Any, ...]:
    """One round's proposals."""
    one = uuid4()
    return tuple(
        rounds.StyleProposal(
            version_id=uuid4(),
            round_id=one,
            n=n,
            name=_NAMES[n - 1],
            style_family="neon",
            favorite=n in favorite,
            samples={
                piece: f"k/{one}/{n}-{piece}.jpg"
                for piece in ("product_hero", "product_alt", "story")
            },
        )
        for n in range(1, count + 1)
    )


def _options(proposals: tuple[Any, ...] = (), **more: Any) -> rounds.StyleOptions:
    base = {"preparing": None, "failed": None, "rounds_left": 2, "paused": False}
    return rounds.StyleOptions(proposals=proposals, **{**base, **more})


def _screen(options: rounds.StyleOptions, **more: Any) -> vm.Screen:
    return vm.screen(options, link=lambda key: f"/v/{key}", **more)


# --- what is shown ---------------------------------------------------------------------------


def test_the_newest_round_and_the_marked_ones_of_before() -> None:
    old, new = _proposals(favorite=(2,)), _proposals()
    shown = _screen(_options((*new, *old)))
    assert shown.kind == vm.OPTIONS and len(shown.options) == 4
    assert [r.id for r in shown.options] == [str(p.version_id) for p in new]
    assert [r.id for r in shown.liked] == [str(old[1].version_id)]
    assert shown.options[1].open_label == "Ver en grande: Ola clara, opción 2 de 5"
    assert shown.liked[0].position == "Opción 5 de 5"
    assert shown.options[0].hero.endswith("1-product_hero.jpg") and shown.count_note == ""


@pytest.mark.parametrize(
    ("count", "note"),
    [
        (3, "Esta vez te mostramos 3: las demás no quedaron bien."),
        (1, "Esta vez te mostramos una: las demás no quedaron bien."),
        (4, ""),
    ],
)
def test_a_short_round_says_so(count: int, note: str) -> None:
    shown = _screen(_options(_proposals(count)))
    assert len(shown.options) == count and shown.count_note == note


@pytest.mark.parametrize(
    ("options", "missing", "kind"),
    [
        (_options(), ("logo", "photo"), vm.NO_LOGO),
        (_options(), ("photo",), vm.NO_PHOTO),
        (_options(), (), vm.START),
        (_options(preparing=_round("running")), (), vm.PREPARING),
        (_options(failed=_round("failed", reason=rounds.PROBLEM_OTHER)), (), vm.FAILED),
        (_options(failed=_round("failed", reason=rounds.PROBLEM_LOGO)), (), vm.FAILED_LOGO),
        (_options(failed=_round("failed", reason=rounds.PROBLEM_PHOTO)), (), vm.FAILED_PHOTO),
        (_options(failed=_round("failed", reason=rounds.PROBLEM_CAP)), (), vm.PAUSED),
        (
            _options(
                failed=_round("failed", reason=rounds.PROBLEM_LOGO), paused=True, rounds_left=0
            ),
            (),
            vm.PAUSED,
        ),
        (
            _options(failed=_round("failed", reason=rounds.PROBLEM_OTHER), rounds_left=0),
            (),
            vm.PAUSED,
        ),
    ],
)
def test_without_options_the_page_says_what_happens(
    options: rounds.StyleOptions, missing: tuple[str, ...], kind: str
) -> None:
    shown = _screen(options, missing=missing)
    assert shown.kind == kind
    assert bool(shown.photo_note) == (kind == vm.FAILED_PHOTO)


@pytest.mark.parametrize(
    ("more", "footer", "extra"),
    [
        ({}, vm.MORE, ""),
        ({"rounds_left": 0}, vm.NONE_LEFT, ""),
        ({"rounds_left": 0, "paused": True}, vm.PAUSED, ""),
        ({"preparing": _round("pending")}, "", ""),
        ({"failed": _round("failed", reason=rounds.PROBLEM_OTHER)}, vm.MORE, vm.FAILED),
        ({"failed": _round("failed", reason=rounds.PROBLEM_LOGO)}, vm.MORE, vm.FAILED_LOGO),
        ({"failed": _round("failed", reason=rounds.PROBLEM_CAP)}, vm.PAUSED, ""),
    ],
)
def test_what_follows_the_options(more: dict[str, Any], footer: str, extra: str) -> None:
    """A failed extra round leaves the earlier options on view; without rounds nothing is
    offered."""
    shown = _screen(_options(_proposals(), **more))
    assert shown.kind == vm.OPTIONS and len(shown.options) == 4
    assert (shown.footer, shown.extra) == (footer, extra)
    assert bool(shown.left_note) == (footer == vm.MORE)


def test_the_words_of_the_rounds_left() -> None:
    assert vm.left_note(2) == "Puedes pedir más 2 veces. No usa tus creaciones."
    assert vm.left_note(1) == "Puedes pedir más 1 vez. No usa tus creaciones."


def test_the_wait_is_the_age_of_the_round() -> None:
    assert vm.waiting(1000, 1000 + 239) == ""
    assert vm.waiting(1000, 1000 + 240) == vm.WAIT_SLOW
    assert vm.waiting(1000, 1000 + 900) == vm.WAIT_STOPPED


def test_the_way_back() -> None:
    assert vm.return_path({"volver": "/create?modo=foto"}) == "/create?modo=foto"
    for refused in ("https://otro.sitio/", "//otro.sitio", "/brand/kit/estilo?estilo=1", 3):
        assert vm.return_path({"volver": refused}) == ""
    assert vm.back_label("") == vm.back_label("/brand/kit") == "Tu marca"
    assert vm.back_label("/") == "Inicio"
    assert vm.back_label("/create") == "Volver a tu publicación"
    assert vm.keeps_creating("/create?modo=foto") and not vm.keeps_creating("/drafts")
    assert return_label_for("/brand/kit/estilo?volver=/create") == STYLE_RETURN_LABEL
    assert vm.logo_href() == "/brand/kit?seccion=brandboard&volver=%2Fbrand%2Fkit%2Festilo"
    assert "volver%3D" in vm.logo_href("/create")
    assert vm.style_param({"estilo": "x'); alert(1"}) == vm.style_param({}) == ""


# --- the state -------------------------------------------------------------------------------


class _World:
    """The provider over one brand kept in memory."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, options: rounds.StyleOptions) -> None:
        monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
        self.options = options
        self.active = ""
        self.own = False
        self.missing: tuple[str, ...] = ()
        self.calls: list[tuple[Any, ...]] = []
        self.reads = 0
        self.links = 0
        self.failure: Exception | None = None
        self.commits_before_failing = False
        self.unreadable = False
        self.on_call: Any = None
        self.query: dict[str, str] = {}
        self.auth = AuthState()
        self.auth.session_tenant_id = str(_TENANT)
        self.auth._auth_user_id = _LOGIN
        self.state = StyleChoiceState()

        async def get_state(_self: Any, _cls: type) -> Any:
            return self.auth

        monkeypatch.setattr(StyleChoiceState, "get_state", get_state)
        monkeypatch.setattr(StyleChoiceState, "_query", lambda _self: self.query)
        for name in ("load_screen", "choose", "ask_round", "set_favorite"):
            monkeypatch.setattr(provider, name, getattr(self, name))

    @property
    def ids(self) -> list[str]:
        return [str(p.version_id) for p in self.options.proposals]

    def load_screen(self, tenant_id: UUID) -> vm.Screen:
        assert tenant_id == _TENANT
        self.reads += 1
        if self.unreadable:
            raise RuntimeError("database")
        if self.own:
            return vm.Screen(vm.OWN, active_id=self.active)
        self.links += 1
        return vm.screen(
            self.options,
            active_id=self.active,
            missing=self.missing,
            link=lambda key, turn=self.links: f"/v{turn}/{key}",
        )

    def _called(self, *call: Any) -> None:
        self.calls.append(call)
        if self.on_call is not None:
            self.on_call()

    def choose(
        self,
        tenant_id: UUID,
        version_id: UUID,
        *,
        known_active: str,
        request_key: str,
        auth_user_id: str,
    ) -> None:
        self._called("choose", str(version_id), request_key, auth_user_id)
        if self.active and self.active not in (known_active, str(version_id)):
            raise provider.StyleChanged()
        if self.failure is None or self.commits_before_failing:
            self.active = str(version_id)
        if self.failure is not None:
            raise self.failure

    def ask_round(self, tenant_id: UUID, *, request_key: str, auth_user_id: str) -> None:
        self._called("ask", request_key, auth_user_id)
        if self.failure is None or self.commits_before_failing:
            self.options = replace(self.options, preparing=_round("pending"), failed=None)
        if self.failure is not None:
            raise self.failure

    def set_favorite(
        self, tenant_id: UUID, version_id: UUID, *, favorite: bool, auth_user_id: str
    ) -> None:
        self._called("like", str(version_id), favorite, auth_user_id)
        if self.failure is not None:
            raise self.failure

    async def run(self, name: str, *args: Any) -> list[Any]:
        """One background event of the page."""
        done = getattr(StyleChoiceState, name).fn(self.state, *args)
        if hasattr(done, "__aiter__"):
            return [event async for event in done if event is not None]
        await done
        return []

    def do(self, name: str, *args: Any) -> Any:
        return getattr(StyleChoiceState, name).fn(self.state, *args)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    return _World(monkeypatch, _options(_proposals()))


async def test_switch_off_no_query_no_card_and_the_page_goes_back(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.run("load")
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    reads = world.reads
    events = await world.run("load")
    assert "/brand/kit" in str(events) and "estilo" not in str(events)
    await world.run("load_card")
    await world.run("ask_round")
    await world.run("save_choice")
    await world.run("toggle_favorite", world.ids[0])
    assert world.reads == reads and world.calls == []
    assert world.state.card_text == "" and world.state.kind == "" and world.state.options == []


async def test_a_brand_with_its_own_style_is_offered_nothing(world: _World) -> None:
    world.own, world.active = True, str(uuid4())
    await world.run("load")
    assert world.state.kind == vm.OWN and world.state.card_text == ""
    await world.run("ask_round")
    world.do("open_ask")
    assert world.calls == [] and not world.state.ask_open


@pytest.mark.parametrize(
    ("options", "missing", "text", "button", "soft"),
    [
        (_options(), ("logo", "photo"), "falta tu logo.", "Subir logo", False),
        (_options(), ("photo",), "Solo falta una foto", "Elegir foto", False),
        (_options(preparing=_round("running")), (), "Estamos preparando", "Ver", True),
        (_options(_proposals()), (), "Tus opciones están listas.", "Ver mis opciones", False),
        # ready ones win over another round being prepared
        (
            _options(_proposals(), preparing=_round("running")),
            (),
            "Tus opciones están listas.",
            "Ver mis opciones",
            False,
        ),
        (
            _options(failed=_round("failed", reason=rounds.PROBLEM_OTHER)),
            (),
            "No pudimos preparar tus opciones.",
            "Ver qué pasó",
            False,
        ),
    ],
)
async def test_the_card_of_tu_marca(
    monkeypatch: pytest.MonkeyPatch,
    options: rounds.StyleOptions,
    missing: tuple[str, ...],
    text: str,
    button: str,
    soft: bool,
) -> None:
    world = _World(monkeypatch, options)
    world.missing = missing
    await world.run("load_card")
    assert text in world.state.card_text
    assert (world.state.card_button, world.state.card_soft) == (button, soft)
    assert world.state.card_href == (vm.logo_href() if "logo" in missing else vm.ROUTE)
    world.active = str(uuid4())  # a style in use: its own card says it
    await world.run("load_card")
    assert world.state.card_text == ""


async def test_the_first_choice_has_no_dialog(world: _World) -> None:
    await world.run("load")
    script = world.do("open_option", world.ids[1])
    assert "pushState" in str(script) and world.state.opened.name == "Ola clara"
    assert str(world.do("choose")) == str(StyleChoiceState.save_choice)
    assert not world.state.change_open
    events = await world.run("save_choice")
    assert world.calls[0][:2] == ("choose", world.ids[1]) and world.calls[0][3] == _LOGIN
    assert world.state.done and world.state.chosen.name == "Ola clara"
    assert not world.state.option_open and world.state.focus_id == state_module.PAGE_TITLE
    assert "history" in str(events)


async def test_with_a_style_in_use_it_is_asked_first(world: _World) -> None:
    world.active = world.ids[0]
    await world.run("load")
    assert [r.in_use for r in world.state.options] == [True, False, False, False]
    world.do("open_option", world.ids[0])
    assert world.do("choose") is None and not world.state.change_open  # the one in use
    world.do("move", 1)
    assert world.do("choose") is None and world.state.change_open
    world.do("set_change_open", False)
    await world.run("save_choice")
    assert world.calls == []
    world.do("choose")
    await world.run("save_choice")
    assert world.active == world.ids[1] and world.state.done


async def test_a_double_tap_is_one_activation(world: _World) -> None:
    await world.run("load")
    world.do("open_option", world.ids[1])
    await asyncio.gather(world.run("save_choice"), world.run("save_choice"))
    await world.run("save_choice")
    assert len(world.calls) == 1


async def test_a_failure_after_saving_counts_as_done(world: _World) -> None:
    world.failure, world.commits_before_failing = RuntimeError("lost"), True
    await world.run("load")
    world.do("open_option", world.ids[2])
    await world.run("save_choice")
    assert world.state.done and world.state.option_error == ""


async def test_a_choice_that_is_not_saved_says_so_and_repeats_its_key(world: _World) -> None:
    world.failure = RuntimeError("database")
    await world.run("load")
    world.do("open_option", world.ids[2])
    await world.run("save_choice")
    assert world.state.option_error == vm.CHOOSE_FAILED and world.state.option_open
    await world.run("save_choice")
    world.do("set_option_open", False)
    world.do("open_option", world.ids[1])
    await world.run("save_choice")
    keys = [call[2] for call in world.calls]
    assert keys[0] == keys[1] != keys[2] and not world.state.done


async def test_a_style_whose_image_was_removed_says_so(world: _World) -> None:
    world.failure = StyleAssetGone("asset://gone")
    await world.run("load")
    world.do("open_option", world.ids[2])
    await world.run("save_choice")
    assert world.state.option_error == vm.ASSET_GONE
    assert world.state.option_open and not world.state.busy and not world.state.done


async def test_another_tab_that_chose_first_is_not_replaced_without_asking(world: _World) -> None:
    await world.run("load")
    world.do("open_option", world.ids[1])
    world.active = world.ids[0]  # the other tab
    await world.run("save_choice")
    assert world.active == world.ids[0] and world.state.change_open and not world.state.done
    await world.run("save_choice")  # «Cambiar a este estilo»
    assert world.active == world.ids[1] and world.state.done


async def test_a_logout_while_it_is_saved_leaves_nothing(world: _World) -> None:
    await world.run("load")
    world.do("open_option", world.ids[1])
    world.on_call = lambda: setattr(world.auth, "session_tenant_id", "")
    assert await world.run("save_choice") == []
    assert world.state.options == [] and not world.state.done and not world.state.busy


async def test_the_browsers_back_closes_the_option(world: _World) -> None:
    await world.run("load")
    world.do("open_option", world.ids[0])
    # an address read before the tap (the page's own arrival) never closes what it opened
    world.do("follow_history")
    await world.run("load")
    assert world.state.option_open
    world.do("step_added")
    world.query = {"estilo": world.ids[0]}
    world.do("follow_history")
    assert world.state.option_open
    world.query = {}
    world.do("follow_history")
    assert not world.state.option_open and world.state.kind == vm.OPTIONS
    world.query = {"estilo": world.ids[3]}  # «adelante», or a shared address
    await world.run("load")
    assert world.state.opened.name == "Retro rosa" and world.state.is_last
    world.query = {"estilo": str(uuid4())}
    world.state.open_id = ""
    world.do("follow_history")
    assert not world.state.option_open


async def test_after_choosing_nothing_offers_to_choose_again(world: _World) -> None:
    world.query = {"volver": "/create?modo=foto"}
    await world.run("load")
    world.do("open_option", world.ids[0])
    await world.run("save_choice")
    world.query = {"estilo": world.ids[0]}
    world.do("follow_history")
    assert world.do("open_option", world.ids[1]) is None and not world.state.option_open
    assert world.state.next_label == "Seguir con tu publicación"
    assert "/create?modo=foto" in str(world.do("go_on", False))
    assert "/brand/kit" in str(world.do("go_on", True))
    world.do("leave")
    assert not world.state.done


async def test_moving_between_options(world: _World) -> None:
    await world.run("load")
    world.do("open_option", world.ids[0])
    assert world.state.is_first and world.do("move", -1) is None
    moved = world.do("move", 1)
    assert "replaceState" in str(moved[0]) and world.state.opened.position == "Opción 2 de 4"
    assert world.state.focus_id == state_module.OPTION_ID + world.ids[1]


async def test_asking_for_others_twice_is_one_round(world: _World) -> None:
    await world.run("load")
    assert world.state.nothing_marked
    world.do("open_ask")
    assert world.state.ask_open
    await asyncio.gather(world.run("ask_round"), world.run("ask_round"))
    await world.run("ask_round")
    assert len(world.calls) == 1 and world.calls[0][2] == _LOGIN
    assert world.state.preparing and not world.state.ask_open and world.state.footer == ""
    assert len(world.state.options) == 4  # the earlier ones stay on view


async def test_a_request_that_fails_repeats_its_key(world: _World) -> None:
    world.failure = RuntimeError("database")
    await world.run("load")
    for _ in range(2):
        world.do("open_ask")
        await world.run("ask_round")
        assert world.state.notice == vm.EXTRA_FAILED and not world.state.busy
    assert world.calls[0] == world.calls[1]


async def test_the_first_round_can_be_asked_for_here(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _World(monkeypatch, _options())
    await world.run("load")
    assert world.state.kind == vm.START
    world.failure = rounds.MissingMinimum(("photo",))
    await world.run("ask_round")
    assert world.state.kind == vm.NO_PHOTO
    world.failure = None
    await world.run("load")
    events = await world.run("ask_round")
    assert world.state.kind == vm.PREPARING and world.state.polling and events


async def test_leaving_and_coming_back_while_it_is_prepared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waiting = _options(preparing=_round("running", age_s=300))
    world = _World(monkeypatch, waiting)
    await world.run("load")
    assert (world.state.kind, world.state.wait) == (vm.PREPARING, vm.WAIT_SLOW)
    world.do("leave")
    world.state = StyleChoiceState()
    await world.run("load")
    assert (world.state.kind, world.state.wait) == (vm.PREPARING, vm.WAIT_SLOW)
    assert world.state.polling and world.calls == []
    world.options = _options(preparing=_round("running", age_s=1000))
    await world.run("tick")
    assert world.state.wait == vm.WAIT_STOPPED and not world.state.polling
    world.options = _options(_proposals(3))
    await world.run("load")  # «Actualizar»
    assert world.state.kind == vm.OPTIONS and world.state.announced == vm.READY_ANNOUNCED
    assert world.state.count_note.startswith("Esta vez te mostramos 3")


async def test_the_page_does_not_change_under_an_open_option(world: _World) -> None:
    world.options = _options(_proposals(), preparing=_round("running"))
    await world.run("load")
    world.do("open_option", world.ids[0])
    reads = world.reads
    await world.run("tick")
    assert world.reads == reads
    world.do("set_option_open", False)
    await world.run("tick")
    assert world.reads == reads + 1


async def test_the_heart_changes_at_once_and_goes_back_when_it_is_not_saved(
    world: _World,
) -> None:
    await world.run("load")
    seen: list[bool] = []
    world.on_call = lambda: seen.append(world.state.options[0].favorite)
    assert await world.run("toggle_favorite", world.ids[0]) == []
    assert seen == [True] and world.state.options[0].favorite
    world.failure = RuntimeError("database")
    events = await world.run("toggle_favorite", world.ids[0])
    assert world.state.options[0].favorite and "No pudimos guardar" in str(events)
    assert [call[2] for call in world.calls] == [True, False] and world.state._wanted == {}


async def test_quick_taps_on_the_heart_keep_the_last_one(world: _World) -> None:
    await world.run("load")
    await asyncio.gather(*(world.run("toggle_favorite", world.ids[0]) for _ in range(3)))
    assert world.state.options[0].favorite and world.calls[-1][2] is True


async def test_a_failed_reading(world: _World) -> None:
    world.unreadable = True
    await world.run("load")
    assert world.state.load_error == vm.LOAD_FAILED and not world.state.loading
    world.unreadable = False
    await world.run("load")
    assert world.state.load_error == "" and world.state.kind == vm.OPTIONS
    world.unreadable = True  # what is on view stays
    await world.run("tick")
    assert len(world.state.options) == 4 and world.state.load_error == ""


async def test_a_picture_that_fails_gets_a_new_link_once(world: _World) -> None:
    await world.run("load")
    first = world.state.options[0].hero
    await world.run("image_failed", first)
    second = world.state.options[0].hero
    assert second != first and second != ""
    reads = world.reads
    await world.run("image_failed", first)  # said twice: already known
    await world.run("image_failed", second)
    assert world.state.options[0].hero == "" and world.reads == reads
    assert world.state.options[1].hero != ""


# --- how it is drawn -------------------------------------------------------------------------


def _wired(component: Any) -> set[tuple[str, str]]:
    found = {
        (trigger, event.handler.fn.__name__)
        for trigger, chain in component.event_triggers.items()
        for event in getattr(chain, "events", [])
        if hasattr(event, "handler")
    }
    return found.union(*(_wired(child) for child in component.children))


def test_the_page_is_wired_to_its_events() -> None:
    page = style_choice_index()
    assert {
        ("on_click", "open_option"),
        ("on_click", "toggle_favorite"),
        ("on_click", "move"),
        ("on_click", "choose"),
        ("on_click", "save_choice"),
        ("on_click", "open_ask"),
        ("on_click", "ask_round"),
        ("on_click", "go_on"),
        ("on_click", "load"),
        ("on_unmount", "leave"),
        ("on_open_change", "set_option_open"),
        ("on_error", "image_failed"),
    } <= _wired(page)


def test_the_pictures_come_from_the_backend() -> None:
    # `/r2media/…` alone would be asked of the frontend
    assert "src:((String(getBackendURL(" in str(style_choice_index()).replace(" ", "")


def test_the_card_is_in_tu_marca_and_clear_of_the_header() -> None:
    page = str(brand_edit_index())
    assert page.index("opciones-estilo") < page.index("seccion-paleta")
    assert "calc(var(--q-sticky-header-height, 8rem) + 1rem)" in page
    assert "load_card" in str(_wired(brand_edit_index()))
    assert _section_icon("sparkles") is not None


def test_the_state_is_reset_with_the_business() -> None:
    assert StyleChoiceState in business_state_classes()


async def test_help_opens_with_what_the_owner_would_say(monkeypatch: pytest.MonkeyPatch) -> None:
    auth = AuthState()

    async def get_state(_self: Any, _cls: type) -> Any:
        return auth

    monkeypatch.setattr(ConnectionsState, "get_state", get_state)
    state = ConnectionsState()
    await ConnectionsState.open_support_for.fn(state, SUPPORT_SCREEN_BRAND_STYLE, vm.HELP_PAUSED)
    assert state.support_open and state.support_message == vm.HELP_PAUSED
    assert state.support_about_style and not state.support_has_guidance
    state.support_notice = "Recibido"
    assert state.brand_style_support_notice and not state.connections_support_notice
