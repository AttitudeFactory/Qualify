"""m-25042557: «¿Cómo se vería tu marca?» — comparing the proposed styles, marking, choosing one
and asking for others. Offline: the provider is stubbed; `test_brand_style_choice_db.py` drives
the real one."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import numpy as np
import pytest
from qualify_api.creative import brand_style_rounds as rounds
from qualify_api.creative.brand_style import StyleAssetGone
from qualify_api.creative.brand_style_samples import MISSING_LOGO, MISSING_PHOTO

from . import brand_style_choice_provider as provider
from . import brand_style_choice_state as state_module
from . import brand_style_choice_vm as vm
from .auth_state import AuthState, business_state_classes
from .brand_kit_editor import _section_icon, brand_edit_index
from .brand_style_choice_page import style_choice_index
from .brand_style_choice_state import StyleChoiceState
from .brand_style_vm import UNCONFIRMED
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
                for piece in ("product_hero", "product_alt", "product_story")
            },
        )
        for n in range(1, count + 1)
    )


def _options(proposals: tuple[Any, ...] = (), **more: Any) -> rounds.StyleOptions:
    base = {"preparing": None, "failed": None, "rounds_left": 2, "paused": False}
    last = more.get("preparing") or more.get("failed")
    newest = last.id if last else proposals[0].round_id if proposals else None
    return rounds.StyleOptions(proposals=proposals, **{**base, "newest": newest, **more})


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
    assert shown.options[0].story.endswith("1-product_story.jpg")


@pytest.mark.parametrize(
    ("count", "note"),
    [
        (3, "Esta vez te mostramos 3: la otra no quedó bien."),
        (2, "Esta vez te mostramos 2: las demás no quedaron bien."),
        (1, "Esta vez te mostramos una: las demás no quedaron bien."),
        (4, ""),
    ],
)
def test_a_short_round_says_so(count: int, note: str) -> None:
    shown = _screen(_options(_proposals(count)))
    state = StyleChoiceState()
    state._show(shown)
    assert state.only_one == (count == 1)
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


def _over(*rounds_: tuple[Any, ...], **more: Any) -> rounds.StyleOptions:
    """No more can be asked for. The newest round goes first."""
    return _options(tuple(p for one in rounds_ for p in one), **{"rounds_left": 0, **more})


@pytest.mark.parametrize("paused", [False, True])
def test_without_rounds_the_earlier_ones_come_back(paused: bool) -> None:
    new, second, first = _proposals(), _proposals(favorite=(2,)), _proposals()
    shown = _screen(_over(new, second, first, paused=paused), active_id=str(first[0].version_id))
    assert [r.id for r in shown.liked] == [str(second[1].version_id)]
    kept = [*second[:1], *second[2:], *first]  # newest first, none of the lists above
    assert [r.id for r in shown.earlier] == [str(p.version_id) for p in kept]
    assert shown.earlier[1].position == "Opción 2 de 7" and shown.liked[0].position.endswith("de 5")
    assert [r.in_use for r in shown.earlier].index(True) == 3
    state = StyleChoiceState()
    state._show(shown)
    assert state.has_earlier and state.earlier_title == "Ver las anteriores (7)"


@pytest.mark.parametrize(
    "more", [{"rounds_left": 1}, {"preparing": _round("running")}], ids=["left", "preparing"]
)
def test_the_earlier_ones_wait_while_more_can_come(more: dict[str, Any]) -> None:
    assert _screen(_over(_proposals(), _proposals(), **more)).earlier == []
    assert _screen(_over(_proposals(), _proposals(favorite=(1, 2, 3, 4)))).earlier == []


async def test_an_earlier_one_marked_stays_where_it_is(world: _World) -> None:
    new, second, first = _proposals(), _proposals(favorite=(2,)), _proposals()
    world.options = _over(new, second, first)
    await world.run("load")
    state = world.state
    before, liked = [r.id for r in state.earlier], [r.id for r in state.liked]
    marked = before[1]
    await world.run("toggle_favorite", marked)
    await world.run("toggle_favorite", liked[0])  # and one that is unmarked stays too
    stored = {marked: True, liked[0]: False}
    world.options = replace(
        world.options,
        proposals=tuple(
            replace(p, favorite=stored.get(str(p.version_id), p.favorite))
            for p in world.options.proposals
        ),
    )
    # a choice that is not saved reads the page again
    world.do("open_option", marked)
    world.failure = RuntimeError("database")
    await world.run("save_choice")
    assert state.option_error == vm.CHOOSE_FAILED
    assert [r.id for r in state.earlier] == before and state.earlier[1].favorite
    assert [r.id for r in state.liked] == liked and not state.liked[0].favorite
    world.do("leave")
    await world.run("load")
    assert [r.id for r in state.liked] == [marked] and marked not in {r.id for r in state.earlier}
    assert liked[0] in {r.id for r in state.earlier} and len(state.earlier) == 7


async def test_an_earlier_one_is_seen_in_its_own_list_and_chosen(world: _World) -> None:
    world.options = _over(_proposals(), _proposals())
    await world.run("load")
    state = world.state
    ids = [r.id for r in state.earlier]
    world.do("open_option", ids[0])
    assert state.is_first and not state.is_last and state.opened.position == "Opción 1 de 4"
    assert world.do("move", -1) is None
    for _ in ids:
        world.do("move", 1)
    assert state.open_id == ids[-1] and state.is_last
    shown = state.opened.hero
    await world.run("image_failed", shown)
    assert state.opened.hero != shown
    await world.run("save_choice")
    assert state.done and state.chosen.id == ids[-1] == world.active
    world.do("leave")
    await world.run("load")
    assert [r.in_use for r in state.earlier] == [False, False, False, True]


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
        self.unlinked = False
        self.on_read: Any = None
        self.failure: Exception | None = None
        self.commits_before_failing = False
        self.unreadable = False
        self.on_call: Any = None
        self.query: dict[str, str] = {}
        self.needs = vm.Needs()
        self.asked_about: list[str] = []
        self.kept_photo = ""
        self.auth = AuthState()
        self.auth.session_tenant_id = str(_TENANT)
        self.auth._auth_user_id = _LOGIN
        self.state = StyleChoiceState()

        async def get_state(_self: Any, _cls: type) -> Any:
            return self.auth

        monkeypatch.setattr(StyleChoiceState, "get_state", get_state)
        monkeypatch.setattr(StyleChoiceState, "_query", lambda _self: self.query)
        monkeypatch.setattr(state_module, "PICTURE_WAITS_S", (0, 0, 0))
        for name in (
            "load_screen",
            "choose",
            "ask_round",
            "set_favorite",
            "fresh_link",
            "read_needs",
        ):
            monkeypatch.setattr(provider, name, getattr(self, name))

    @property
    def ids(self) -> list[str]:
        return [str(p.version_id) for p in self.options.proposals]

    def read_needs(self, tenant_id: UUID, *, renew: bool = False, first: str = "") -> vm.Needs:
        assert tenant_id == _TENANT
        self.asked_about.append(first)
        return self.needs

    def load_screen(
        self, tenant_id: UUID, *, card: bool = False, first: str = "", places: Any = None
    ) -> vm.Screen:
        assert tenant_id == _TENANT
        self.kept_photo = first
        self.reads += 1
        if self.unreadable:
            raise RuntimeError("database")
        shown = vm.screen(
            self.options,
            active_id=self.active,
            missing=self.missing,
            places=places,
            link=lambda key: f"/v0/{key}",  # the same one while it has life left
        )
        shown = replace(shown, own=self.own)
        if self.on_read is not None:
            self.on_read()
        asks = shown.kind == vm.NO_LOGO or shown.kind in vm.ASKS_PHOTO
        return replace(shown, needs=self.needs) if asks and not card else shown

    def fresh_link(self, tenant_id: UUID, version_id: UUID, piece: str) -> str:
        assert tenant_id == _TENANT
        self.links += 1
        if self.unlinked:
            raise RuntimeError("redis")
        one = next(p for p in self.options.proposals if p.version_id == version_id)
        return f"/v{self.links}/{one.samples[piece]}"

    def _called(self, *call: Any) -> None:
        self.calls.append(call)
        if self.on_call is not None:
            self.on_call()

    def choose(
        self, tenant_id: UUID, version_id: UUID, *, known_active: str, auth_user_id: str
    ) -> None:
        self._called("choose", str(version_id), auth_user_id)
        if self.active and self.active not in (known_active, str(version_id)):
            raise provider.StyleChanged()
        if self.failure is None or self.commits_before_failing:
            self.active = str(version_id)
        if self.failure is not None:
            raise self.failure

    def ask_round(
        self,
        tenant_id: UUID,
        *,
        seen: str,
        auth_user_id: str,
        photo: tuple[str, str] | None = None,
    ) -> None:
        self._called("ask", seen, auth_user_id, *([photo] if photo else []))
        if seen != str(self.options.newest or ""):
            raise rounds.RoundsMoved()
        if self.failure is None or self.commits_before_failing:
            asked = _round("pending")
            self.options = replace(self.options, preparing=asked, failed=None, newest=asked.id)
        if self.failure is not None:
            raise self.failure

    def set_favorite(
        self, tenant_id: UUID, version_id: UUID, *, favorite: bool, auth_user_id: str
    ) -> None:
        self._called("like", str(version_id), favorite, auth_user_id)
        if self.failure is not None:
            raise self.failure

    async def ask(self) -> list[Any]:
        """A tap on a button that asks for a round: it sends what the page shows."""
        return await self.run("ask_round", self.state.seen)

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
    await world.ask()
    await world.run("save_choice")
    await world.run("toggle_favorite", world.ids[0])
    assert world.reads == reads and world.calls == []
    assert world.state.card_text == "" and world.state.kind == "" and world.state.options == []


@pytest.mark.parametrize("missing", [("logo", "photo"), ("photo",), ()])
async def test_a_loaded_style_is_offered_nothing_in_crear_nor_in_tu_marca(
    world: _World, missing: tuple[str, ...]
) -> None:
    world.own, world.active, world.missing = True, str(uuid4()), missing
    for options in (_options(), _options(_proposals()), _options(preparing=_round("running"))):
        world.options = options
        await world.run("load_card")
        assert world.state.card_text == world.state.create_text == ""
        assert world.state.create_read and world.state.create_place == 0
    assert world.calls == []


async def test_the_options_of_a_loaded_style_are_chosen_after_asking(world: _World) -> None:
    world.own, world.active = True, str(uuid4())
    await world.run("load")
    state = world.state
    assert state.own and not state.inviting and state.kind == vm.OPTIONS
    assert not any(r.in_use for r in state.options)
    world.do("open_option", world.ids[1])
    assert world.do("choose") is None and state.change_open and world.calls == []
    world.own = False
    await world.run("save_choice")
    assert state.done and world.active == world.ids[1]
    world.do("leave")
    world.own, world.active = True, str(uuid4())  # «Volver a este», from Tu marca
    await world.run("load")
    assert not state.inviting and len(state.options) == 4


async def test_after_a_round_that_failed_a_loaded_style_can_try_again(world: _World) -> None:
    world.own, world.active = True, str(uuid4())
    world.options = _options(failed=_round("failed", reason=rounds.PROBLEM_OTHER))
    await world.run("load")
    assert world.state.kind == vm.FAILED and not world.state.inviting
    await world.ask()
    assert len(world.calls) == 1 and world.state.kind == vm.PREPARING


@pytest.mark.parametrize("read_by", ["the watch", "another page"])
async def test_a_loaded_style_is_told_outside_crear_and_once(
    world: _World, monkeypatch: pytest.MonkeyPatch, read_by: str
) -> None:
    monkeypatch.setattr(state_module, "WATCH_EVERY_S", 0.01)
    path = {"now": vm.CREATE_RETURN_PATH}
    monkeypatch.setattr(StyleChoiceState, "_path", lambda _self: path["now"])
    world.own, world.active = True, str(uuid4())
    world.options = _options(preparing=_round("running"))
    await world.run("load_card")
    watching = asyncio.create_task(world.run("watch_round"))
    world.options = _options(_proposals())
    if read_by == "another page":
        assert "watch_round" in str(await world.run("load_card"))
    await asyncio.sleep(0.08)
    reads = world.reads
    assert not watching.done() and world.state.create_text == ""
    await asyncio.sleep(0.05)
    assert world.reads == reads  # it waits without reading
    path["now"] = "/"
    assert vm.OWN_READY in str(await watching) and world.state.announced == ""
    assert await world.run("load_card") == [] == await world.run("watch_round")


async def test_what_was_held_is_not_told_after_the_owner_saw_the_options(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(state_module, "WATCH_EVERY_S", 0.01)
    path = {"now": vm.CREATE_RETURN_PATH}
    monkeypatch.setattr(StyleChoiceState, "_path", lambda _self: path["now"])
    world.own, world.active = True, str(uuid4())
    world.options = _options(preparing=_round("running"))
    await world.run("load_card")
    watching = asyncio.create_task(world.run("watch_round"))
    world.options = _options(_proposals())
    await asyncio.sleep(0.05)
    path["now"] = vm.ROUTE
    await world.run("load")
    assert await watching == []
    path["now"] = "/"  # also by a page loaded whole, where `leave` does not run
    assert await world.run("load_card") == []


async def test_what_arrived_on_its_own_page_is_not_told_again_elsewhere(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = {"now": vm.ROUTE}
    monkeypatch.setattr(StyleChoiceState, "_path", lambda _self: path["now"])
    world.own, world.active = True, str(uuid4())
    world.options = _options(preparing=_round("running"))
    await world.run("load")
    world.options = _options(_proposals())
    await world.run("tick")
    assert world.state.announced == vm.READY_ANNOUNCED  # read out there
    path["now"] = "/"  # by a page loaded whole: `leave` does not run
    assert await world.run("load_card") == []


async def _arrives_in_crear(world: _World, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    path = {"now": vm.CREATE_RETURN_PATH}
    monkeypatch.setattr(StyleChoiceState, "_path", lambda _self: path["now"])
    monkeypatch.setattr(state_module, "WATCH_EVERY_S", 0.01)
    world.active = world.active or str(uuid4())
    world.options = _options(preparing=_round("running"))
    await world.run("load_card")
    world.options = _options(_proposals())
    return path


async def test_what_is_held_waits_an_hour_and_then_for_the_next_page(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert state_module.HOLD_S == 60 * 60
    world.own = True
    path = await _arrives_in_crear(world, monkeypatch)
    monkeypatch.setattr(state_module, "HOLD_S", 0.05)
    assert await asyncio.wait_for(world.run("watch_round"), 2) == []
    assert world.state.announced == vm.READY_ANNOUNCED  # not lost
    path["now"] = "/"
    assert "watch_round" in str(await world.run("load_card"))
    monkeypatch.setattr(state_module, "HOLD_S", 60)
    assert vm.OWN_READY in str(await world.run("watch_round"))


@pytest.mark.parametrize("seen", ["on its page", "the notice"])
async def test_the_next_round_is_told_too_and_once(
    world: _World, monkeypatch: pytest.MonkeyPatch, seen: str
) -> None:
    world.own = True
    path = await _arrives_in_crear(world, monkeypatch)
    watching = asyncio.create_task(world.run("watch_round"))
    await asyncio.sleep(0.05)
    path["now"] = vm.ROUTE if seen == "on its page" else "/"
    if seen == "on its page":
        await world.run("load")
        assert await asyncio.wait_for(watching, 2) == []
    else:
        assert vm.OWN_READY in str(await asyncio.wait_for(watching, 2))
    # another one, asked for on its page; the owner goes back to «Crear»
    path["now"] = vm.ROUTE
    first = world.options.proposals
    world.options = _options(first, preparing=_round("running"))
    await world.run("load")
    path["now"] = vm.CREATE_RETURN_PATH
    watching = asyncio.create_task(world.run("watch_round"))
    world.options = _options((*_proposals(), *first))
    await asyncio.sleep(0.05)
    assert not watching.done()  # held: not in «Crear»
    path["now"] = "/"
    assert str(await asyncio.wait_for(watching, 2)).count(vm.OWN_READY) == 1
    assert await world.run("load_card") == [] == await world.run("watch_round")


async def test_only_a_brand_with_a_loaded_style_waits_to_be_told(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One that chose among the options is told at once, in «Crear» too, and not again."""
    path = await _arrives_in_crear(world, monkeypatch)
    said = str(await asyncio.wait_for(world.run("watch_round"), 2))
    assert vm.READY_ANNOUNCED in said and vm.OWN_READY not in said
    path["now"] = "/"
    assert await world.run("load_card") == []


@pytest.mark.parametrize("where", ["newest", "liked", "earlier", "waiting", "loaded", "none"])
async def test_the_page_says_a_style_goes_on_when_it_is_not_on_view(
    world: _World, where: str
) -> None:
    new, old = _proposals(), _proposals(favorite=(2,))
    in_use = {"newest": new[0], "liked": old[1], "earlier": old[0], "waiting": old[0]}.get(where)
    world.options = _over(new, old, rounds_left=int(where == "waiting"))
    world.own = where == "loaded"
    world.active = str(in_use.version_id) if in_use else str(uuid4()) if world.own else ""
    await world.run("load")
    assert world.state.in_use_elsewhere == (where in ("earlier", "waiting", "loaded"))
    assert world.state.has_more
    if where == "none":
        world.options = _options(new)
        await world.run("load")
        assert not world.state.has_more  # one list needs no title of its own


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
    assert world.calls[0][:2] == ("choose", world.ids[1]) and world.calls[0][2] == _LOGIN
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


async def test_a_choice_that_is_not_saved_says_so_and_can_be_repeated(world: _World) -> None:
    world.failure = RuntimeError("database")
    await world.run("load")
    world.do("open_option", world.ids[2])
    await world.run("save_choice")
    assert world.state.option_error == vm.CHOOSE_FAILED and world.state.option_open
    assert not world.state.done and not world.state.busy
    world.failure = None
    await world.run("save_choice")
    assert world.state.done and world.active == world.ids[2]


async def test_a_saved_choice_is_never_called_unsaved(world: _World) -> None:
    """Saved, and then the page cannot be read again."""
    await world.run("load")
    world.do("open_option", world.ids[2])
    world.on_call = lambda: setattr(world, "unreadable", True)
    await world.run("save_choice")
    assert world.state.done and world.state.chosen.id == world.ids[2] == world.state.active_id
    assert world.state.option_error == world.state.notice == ""


@pytest.mark.parametrize("stored", [True, False], ids=["saved", "not saved"])
async def test_a_choice_nobody_can_confirm_is_neither_saved_nor_failed(
    world: _World, stored: bool
) -> None:
    """The answer was lost and the page cannot be read either: «Reintentar» tells."""
    await world.run("load")
    world.do("open_option", world.ids[2])
    world.failure, world.commits_before_failing = RuntimeError("lost"), stored
    world.on_call = lambda: setattr(world, "unreadable", True)
    events = await world.run("save_choice")
    state = world.state
    assert (state.load_error, state.option_error, state.notice) == (UNCONFIRMED, "", "")
    assert not state.done and not state.busy and not state.option_open and not state.change_open
    assert "history" in str(events) and state.focus_id == state_module.PAGE_TITLE
    await world.run("load")  # «Reintentar», and it fails again
    assert state.load_error == vm.LOAD_FAILED and not state.loading
    world.unreadable = False
    await world.run("load")
    assert state.load_error == "" and [r.in_use for r in state.options] == [
        False,
        False,
        stored,
        False,
    ]


async def test_a_round_nobody_can_confirm_is_not_said_to_have_failed(world: _World) -> None:
    await world.run("load")
    world.do("open_ask")
    world.failure, world.commits_before_failing = RuntimeError("lost"), True
    world.on_call = lambda: setattr(world, "unreadable", True)
    await world.ask()
    assert world.state.notice == vm.LOAD_FAILED
    world.failure, world.unreadable, world.on_call = None, False, None
    world.do("open_ask")
    await world.ask()  # refused: the one it asked for is there
    assert world.state.preparing and world.state.notice == "" and len(world.calls) == 2


async def test_a_choice_saved_while_another_reading_starts_is_done(world: _World) -> None:
    await world.run("load")
    world.do("open_option", world.ids[2])
    # as «Actualizar» would, between the reading after saving and its result
    world.on_read = lambda: setattr(world.state, "_reading", world.state._reading + 1)
    await world.run("save_choice")
    assert world.state.done and world.state.option_error == world.state.notice == ""


async def test_leaving_while_it_is_saved_the_next_visit_starts_on_the_options(
    world: _World,
) -> None:
    await world.run("load")
    world.do("open_option", world.ids[2])
    world.on_call = lambda: world.do("leave")
    assert await world.run("save_choice") == []  # nothing is done to the page they are on now
    await world.run("load")
    assert not world.state.done and world.state.kind == vm.OPTIONS and world.state.notice == ""
    assert [r.in_use for r in world.state.options] == [False, False, True, False]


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
    assert world.state.change_note == "Ya se eligió otro estilo desde otra pantalla."
    await world.run("save_choice")  # «Cambiar a este estilo»
    assert world.active == world.ids[1] and world.state.done and world.state.change_note == ""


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
    await asyncio.gather(world.ask(), world.ask())
    await world.ask()
    assert len(world.calls) == 1 and world.calls[0][2] == _LOGIN
    assert world.state.preparing and not world.state.ask_open and world.state.footer == ""
    assert len(world.state.options) == 4  # the earlier ones stay on view


async def test_a_request_that_fails_can_be_repeated(world: _World) -> None:
    world.failure = RuntimeError("database")
    await world.run("load")
    for _ in range(2):
        world.do("open_ask")
        await world.ask()
        assert world.state.notice == vm.EXTRA_FAILED and not world.state.busy
    world.failure = None
    world.do("open_ask")
    await world.ask()
    assert world.state.preparing and world.state.notice == ""


async def test_a_round_that_failed_can_be_asked_for_again(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _World(monkeypatch, _options(failed=_round("failed", reason=rounds.PROBLEM_OTHER)))
    await world.run("load")
    world.failure = rounds.MissingMinimum(("photo",))
    await world.ask()  # its photo is not in the catalogue any more: the page asks for one
    assert (world.state.kind, world.state.photo_step) == (vm.NO_PHOTO, vm.STEP_PICK)
    world.failure = None
    await world.run("load")
    events = await world.ask()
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


async def test_a_picture_that_fails_gets_new_links_up_to_a_limit(world: _World) -> None:
    await world.run("load")
    reads, seen = world.reads, [world.state.options[0].hero]
    for _ in state_module.PICTURE_WAITS_S:
        # the grid and the open option say it, both at once
        await asyncio.gather(*(world.run("image_failed", seen[-1]) for _ in range(2)))
        seen.append(world.state.options[0].hero)
    assert "" not in seen and len(set(seen)) == len(seen) == world.links + 1
    await world.run("image_failed", seen[-1])
    assert world.state.options[0].hero == "" and world.state.options[1].hero != ""
    assert world.reads == reads  # nothing else on the page moves
    await world.run("load")  # the next visit tries again
    assert world.state.options[0].hero != ""


async def test_links_that_end_every_hour_never_leave_a_picture_out(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.run("load")
    now = time.time()
    for hour in range(6):
        monkeypatch.setattr(state_module.time, "time", lambda at=now + hour * 3600: at)
        before = world.state.options[0].hero
        await world.run("image_failed", before)
        assert world.state.options[0].hero not in ("", before)


async def test_a_new_link_that_cannot_be_asked_for_counts_as_a_try(world: _World) -> None:
    await world.run("load")
    world.unlinked = True
    await world.run("image_failed", world.state.options[0].hero)
    assert world.links == len(state_module.PICTURE_WAITS_S)
    assert world.state.options[0].hero == ""


async def test_a_new_link_stays_when_the_page_is_read_again(world: _World) -> None:
    world.options = _options(_proposals(), preparing=_round("running"))
    await world.run("load")
    old = world.state.options[0].hero
    await world.run("image_failed", old)
    new = world.state.options[0].hero
    await world.run("tick")  # another worker still hands out the old one
    assert world.state.options[0].hero == new != old


async def test_the_picture_of_the_chosen_style_gets_a_new_link(world: _World) -> None:
    await world.run("load")
    world.do("open_option", world.ids[0])
    await world.run("save_choice")
    old = world.state.chosen.hero
    await world.run("image_failed", old)
    assert world.state.chosen.hero not in ("", old)


# --- a page that is no longer up to date -----------------------------------------------------


@pytest.mark.parametrize("proposals", [(), _proposals()], ids=["first", "others"])
async def test_a_tab_left_open_asks_for_nothing_and_shows_what_there_is(
    monkeypatch: pytest.MonkeyPatch, proposals: tuple[Any, ...]
) -> None:
    failed = None if proposals else _round("failed", reason=rounds.PROBLEM_OTHER)
    world = _World(monkeypatch, _options(proposals, failed=failed))
    await world.run("load")
    world.do("open_ask")
    world.options = _options((*_proposals(), *proposals))  # another tab's round, finished
    events = await world.ask()
    assert not world.state.preparing and world.options.preparing is None
    assert [r.id for r in world.state.options] == world.ids[:4]
    assert not world.state.ask_open and not world.state.busy and world.state.notice == ""
    assert world.state.focus_id == state_module.PAGE_TITLE and bool(events) == (not proposals)
    world.do("open_ask")  # now knowing it
    await world.ask()
    assert world.state.preparing


async def test_a_request_refused_on_a_page_that_cannot_be_read_says_so(world: _World) -> None:
    await world.run("load")
    world.do("open_ask")
    world.options = _options(_proposals())
    world.unreadable = True
    await world.ask()
    assert world.state.notice == vm.LOAD_FAILED and not world.state.ask_open


async def test_the_question_closes_when_the_page_changes_behind_it(world: _World) -> None:
    await world.run("load")
    world.do("open_ask")
    await world.run("load")
    assert world.state.ask_open  # the same page
    world.options = _options(_proposals())
    await world.run("load")
    assert not world.state.ask_open


async def test_an_older_reading_never_replaces_a_newer_one(world: _World) -> None:
    await world.run("load")
    newer = _options(_proposals())
    turn = {"n": 0}

    def overtaken() -> None:
        turn["n"] += 1
        if turn["n"] == 1:  # the first reading has its answer; a second one starts and ends
            world.options = newer
            asyncio.run_coroutine_threadsafe(world.run("load"), loop).result(5)

    loop = asyncio.get_running_loop()
    world.on_read = overtaken
    await world.run("load")
    assert turn["n"] == 2
    assert [r.id for r in world.state.options] == [str(p.version_id) for p in newer.proposals]


@pytest.mark.parametrize("busy_with", ["option", "question", "saving"])
async def test_waiting_never_reads_under_what_the_owner_is_doing(
    world: _World, busy_with: str
) -> None:
    world.options = _options(_proposals(), preparing=_round("running"))
    await world.run("load")
    held = {"option": ("open_id", world.ids[0]), "question": ("ask_open", True)}
    name, value = held.get(busy_with, ("busy", True))
    before, reads = getattr(world.state, name), world.reads
    setattr(world.state, name, value)
    await world.run("tick")
    assert world.reads == reads
    setattr(world.state, name, before)
    await world.run("tick")
    assert world.reads == reads + 1


async def test_a_refresh_during_reintentar_never_leaves_the_page_loading(world: _World) -> None:
    world.options = _options(_proposals(), preparing=_round("running"))
    await world.run("load")
    world.state.load_error = vm.LOAD_FAILED
    loop, reads = asyncio.get_running_loop(), world.reads

    def refresh() -> None:
        assert world.state.loading
        world.on_read = None
        asyncio.run_coroutine_threadsafe(world.run("tick"), loop).result(5)

    world.on_read = refresh
    await world.run("load")  # «Reintentar»
    assert not world.state.loading and world.state.load_error == ""
    assert world.reads == reads + 1 and world.state.polling


async def test_nothing_is_read_once_nothing_is_being_prepared(world: _World) -> None:
    await world.run("load")
    reads = world.reads
    await world.run("tick")
    assert world.reads == reads


async def test_another_business_never_gets_what_was_being_read(world: _World) -> None:
    await world.run("load")
    world.on_read = lambda: setattr(world.auth, "session_tenant_id", str(uuid4()))
    await world.run("load")
    assert world.state.options == [] and world.state.kind == "" and world.state._tenant == ""


async def test_another_business_never_gets_a_choice_or_a_link_of_the_first(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.run("load")
    world.do("open_option", world.ids[1])
    old = world.state.options[0].hero

    def switched(*_args: Any, **_more: Any) -> str:
        world.state._clear()
        world.state._tenant = str(uuid4())
        return "/theirs"

    world.on_call = switched
    assert await world.run("save_choice") == [] and not world.state.done
    world.on_call = None
    await world.run("load")
    monkeypatch.setattr(provider, "fresh_link", switched)
    await world.run("image_failed", old)
    assert world.state.options == []


async def test_an_extra_round_that_fails_does_not_announce_options(world: _World) -> None:
    earlier = _proposals()
    world.options = _options(earlier, preparing=_round("running"))
    await world.run("load")
    world.options = _options(earlier, failed=_round("failed", reason=rounds.PROBLEM_OTHER))
    await world.run("tick")
    assert world.state.extra == vm.FAILED and world.state.announced == ""
    world.options = _options(earlier, preparing=_round("running"))
    await world.run("load")
    world.options = _options((*_proposals(3), *earlier))
    await world.run("tick")
    assert world.state.announced == vm.READY_ANNOUNCED


# --- the ways in, from Crear and from any other page -------------------------------------------


@pytest.mark.parametrize(
    ("options", "missing", "text", "button"),
    [
        (_options(), ("logo", "photo"), vm.LOGO_TEXT, "Subir logo"),
        (_options(), ("photo",), vm.CARDS[vm.NO_PHOTO][0], "Elegir foto"),
        (_options(), (), vm.CARDS[vm.START][0], "Ver cómo se vería"),
        (
            _options(preparing=_round("running")),
            (),
            "Estamos preparando opciones para tu marca. Puedes seguir creando.",
            "",
        ),
        (
            _options(_proposals(), preparing=_round("running")),
            (),
            "Elige cómo se verá tu marca antes de crear.",
            "Elegir mi estilo",
        ),
        (_options(failed=_round("failed", reason=rounds.PROBLEM_OTHER)), (), "", ""),
        (_options(failed=_round("failed", reason=rounds.PROBLEM_PHOTO)), (), "", ""),
        (_options(failed=_round("failed", reason=rounds.PROBLEM_CAP)), (), "", ""),
    ],
)
async def test_the_notice_of_crear(
    monkeypatch: pytest.MonkeyPatch,
    options: rounds.StyleOptions,
    missing: tuple[str, ...],
    text: str,
    button: str,
) -> None:
    world = _World(monkeypatch, options)
    world.missing = missing
    await world.run("load_card")
    state = world.state
    assert (state.create_text, state.create_button) == (text, button)
    assert "create" in state.create_href and ("seccion" in state.create_href) == ("logo" in missing)
    for own in (False, True):  # one of the options, and the brand's own (Bianki's)
        world.active, world.own = str(uuid4()), own
        await world.run("load_card")
        assert state.create_text == "" and state.card_text == ""


_NO = np.bool_(False)
_ORDER = ("ready", "brand", "asks", "voice", "waits")


@pytest.mark.parametrize("place", [0, vm.PLACE_READY, vm.PLACE_ASKS, vm.PLACE_WAITS])
@pytest.mark.parametrize("bits", range(32))
def test_crear_shows_one_notice_the_first_that_applies(place: int, bits: int) -> None:
    only_one, style, read, brand, voice = (np.bool_(bits >> n & 1) for n in range(5))
    shown = vm.one_notice(
        only_one=only_one, style=style, read=read, place=place, brand=brand, voice=voice
    )
    if not only_one:  # as before: both, and nothing of the styles
        assert shown == (_NO, brand, voice)
        return
    if style and not read:  # one never gives way to another on screen
        assert shown == (_NO, _NO, _NO)
        return
    says = {
        "ready": style and place == vm.PLACE_READY,
        "brand": brand,
        "asks": style and place == vm.PLACE_ASKS,
        "voice": voice,
        "waits": style and place == vm.PLACE_WAITS,
    }
    first = next((name for name in _ORDER if says[name]), "")
    assert shown == (first in ("ready", "asks", "waits"), first == "brand", first == "voice")


async def test_where_each_notice_of_crear_goes(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    kinds = {
        vm.OPTIONS: vm.PLACE_READY,
        vm.NO_LOGO: vm.PLACE_ASKS,
        vm.NO_PHOTO: vm.PLACE_ASKS,
        vm.START: vm.PLACE_ASKS,
        vm.PREPARING: vm.PLACE_WAITS,
    }
    assert {kind: vm.create_place(kind) for kind in vm.CREATE_NOTICES} == kinds
    assert vm.create_place("") == vm.create_place(vm.PAUSED) == 0
    assert not world.state.create_read
    world.unreadable = True  # the other notices still get their turn
    await world.run("load_card")
    assert world.state.create_read and world.state.create_place == 0
    world.unreadable, world.options = False, _options(_proposals())
    await world.run("load_card")
    assert world.state.create_place == vm.PLACE_READY
    world.active = str(uuid4())
    await world.run("load_card")
    assert world.state.create_read and world.state.create_place == 0


async def test_the_notice_of_crear_is_nothing_with_the_switch_off(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    await world.run("load_card")
    await world.run("watch_round")
    assert world.reads == 0 and world.state.create_text == ""


async def test_away_from_the_page_the_owner_is_told_when_they_are_ready(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(state_module, "WATCH_EVERY_S", 0)
    world.options = _options(preparing=_round("running"))
    started = await world.run("load_card")
    assert "watch_round" in str(started) and world.state.create_button == ""
    reads = world.reads

    def finish() -> None:
        if world.reads == reads + 3:
            world.options = _options(_proposals())

    world.on_read = finish
    said = str(await world.run("watch_round"))
    assert vm.READY_ANNOUNCED in said and vm.OWN_READY not in said and world.state.announced == ""
    assert world.state.create_text == vm.CREATE_NOTICES[vm.OPTIONS][0]
    assert await world.run("watch_round") == []  # once


@pytest.mark.parametrize("why", ["another watch", "another business", "too late"])
async def test_the_watch_ends_without_reading(
    world: _World, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    monkeypatch.setattr(state_module, "WATCH_EVERY_S", 0.02)
    world.options = _options(preparing=_round("running"))
    await world.run("load_card")
    reads = world.reads
    watching = asyncio.create_task(world.run("watch_round"))
    await asyncio.sleep(0)
    if why == "another watch":
        world.state._watch += 1
    elif why == "another business":
        world.state._tenant = str(uuid4())
    else:
        world.state._since -= vm.STOP_AFTER_S
    world.options = _options(_proposals())
    assert await asyncio.wait_for(watching, 2) == [] and world.reads == reads


async def test_on_its_own_page_there_is_no_second_reading_nor_a_toast(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(state_module, "WATCH_EVERY_S", 0.01)
    monkeypatch.setattr(StyleChoiceState, "_on_page", lambda _self: True)
    world.options = _options(preparing=_round("running"))
    await world.run("load")
    watching = asyncio.create_task(world.run("watch_round"))
    await asyncio.sleep(0.05)
    assert world.reads == 1
    world.options = _options(_proposals())
    await world.run("tick")
    assert await watching == [] and world.state.announced == vm.READY_ANNOUNCED


async def test_a_round_that_fails_away_from_the_page_says_nothing(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(state_module, "WATCH_EVERY_S", 0)
    world.options = _options(preparing=_round("running"))
    await world.run("load_card")
    world.options = _options(failed=_round("failed", reason=rounds.PROBLEM_OTHER))
    assert await world.run("watch_round") == []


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
        ("on_click", "want_options"),
        ("on_click", "ask_round"),
        ("on_click", "go_on"),
        ("on_click", "load"),
        ("on_unmount", "leave"),
        ("on_open_change", "set_option_open"),
        ("on_error", "image_failed"),
    } <= _wired(page)


def test_asking_for_a_round_carries_what_the_page_shows() -> None:
    page = str(style_choice_index())
    for name in ("ask_round", "confirm_photo", "prepare_with_product"):
        asked = page.split(f"style_choice_state.{name}")[1:]
        assert asked and all("seen_rx_state_" in one[:600] for one in asked)


def test_without_options_the_help_never_says_more() -> None:
    page = str(style_choice_index())
    for said in (vm.NONE_HELP_TEXT, vm.HELP_NONE_READY, vm.HELP_TEXT, vm.HELP_PAUSED):
        assert json.dumps(said) in page
    assert "más" not in vm.NONE_HELP_TEXT + vm.HELP_NONE_READY


def test_what_is_said_of_the_earlier_ones() -> None:
    page = str(style_choice_index())
    assert json.dumps(vm.NONE_LEFT_EARLIER) in page and json.dumps(vm.NONE_LEFT_TEXT) in page
    assert page.index("earlier_title") < page.index(json.dumps(vm.NONE_LEFT_EARLIER))
    assert "dejan de verse" not in vm.ASK_BODY


def test_the_style_in_use_is_named_above_the_options_that_do_not_show_it() -> None:
    page = str(style_choice_index())
    before, after = page.split(json.dumps(vm.IN_USE_ELSEWHERE), 1)
    assert "in_use_elsewhere" in before[-900:]
    assert json.dumps(vm.NEWEST_TITLE) in after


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


@pytest.mark.parametrize(
    ("brand_done", "missing", "closes"),
    [
        (True, (), True),
        (True, (MISSING_PHOTO,), True),  # the page where the photo is chosen
        (True, (MISSING_LOGO,), False),
        (False, (), False),
    ],
)
async def test_only_reaching_the_styles_answers_the_message_of_inicio(
    monkeypatch: pytest.MonkeyPatch,
    brand_done: bool,
    missing: tuple[str, ...],
    closes: bool,
) -> None:
    world = _World(monkeypatch, _options())
    world.missing = missing
    world.auth.brand_kit_complete = brand_done
    closed: list[UUID] = []
    monkeypatch.setattr(provider, "close_invite", closed.append)
    _ = [e async for e in StyleChoiceState.load.fn(world.state)]
    assert closed == ([_TENANT] if closes else [])


@pytest.mark.parametrize("from_card", [False, True])
async def test_a_read_that_fails_leaves_the_message_until_the_retry_works(
    monkeypatch: pytest.MonkeyPatch, from_card: bool
) -> None:
    world = _World(monkeypatch, _options())
    closed: list[UUID] = []
    monkeypatch.setattr(provider, "close_invite", closed.append)
    if from_card:  # the card of «Tu marca» read it; the page's own read is the one that fails
        _ = [e async for e in StyleChoiceState.load_card.fn(world.state)]
    world.unreadable = True
    _ = [e async for e in StyleChoiceState.load.fn(world.state)]
    assert world.state.load_error and closed == []
    world.unreadable = False
    _ = [e async for e in StyleChoiceState.load.fn(world.state)]  # «Reintentar»
    assert not world.state.load_error and closed == [_TENANT]
