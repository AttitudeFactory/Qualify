"""«Horario, menú y más» (m-25042561): the rules, the state over a fake provider (no DB, no
render, no bucket) and the page's words. Background handlers run through `.fn(state)`."""

from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.business_info.stale import StaleCounts, StalePieces
from qualify_api.creative.data_template_piece import TemplatePiece
from qualify_api.creative.data_templates import ContactChoice, Template, Unavailable

from . import data_post_page
from . import data_post_state as module
from . import data_post_vm as vm
from .connections_vm import safe_return_path
from .data_post_page import data_post_index
from .data_post_state import DataPostState

_T = UUID("a0000000-0000-4000-8000-000000000001")
_OTHER = UUID("a0000000-0000-4000-8000-000000000002")
_PHONE, _SECOND, _IG = (str(uuid4()) for _ in range(3))


def _product(category: str, name: str, price: str | None = "10000") -> vm.Product:
    return vm.Product(category, name, Decimal(price) if price else None, "COP")


def _snap(**changes: Any) -> vm.Snapshot:
    base = vm.Snapshot(
        styled=True,
        food=True,
        hours="Lun a vie 9 a. m. a 6 p. m.",
        hours_lines=("Lunes a viernes: 9\u00a0a.\u00a0m. a 6 p. m.",),
        address="Calle 1 # 2-3",
        has_payments=True,
        offered=(vm.Method("Efectivo", "", False),),
        home_currency="COP",
        phones=((_PHONE, "+57 300 000 0000"),),
        accounts=((_IG, "negocio"),),
        website="minegocio.com",
        products=(
            _product("Platos", "Uno"),
            _product("Bebidas", "Jugo", None),
            _product("Bebidas", "Agua", None),
        ),
        has_products=True,
    )
    return replace(base, **changes)


class _Fake:
    def __init__(self) -> None:
        self.snaps = {_T: _snap()}
        self.tenant = _T
        self.made: list[tuple] = []
        self.result: Unavailable | None = None
        self.error: BaseException | None = None
        self.more = 0

    def load(self, tenant: UUID) -> vm.Snapshot:
        return self.snaps[tenant]

    def create(self, tenant: UUID, *args: Any) -> TemplatePiece | Unavailable:
        self.made.append((tenant, *args))
        if self.error:
            raise self.error
        if self.result:
            return self.result
        return TemplatePiece(uuid4(), created=True, more=tuple(uuid4() for _ in range(self.more)))

    @property
    def keys(self) -> list[UUID]:
        return [call[3] for call in self.made]


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> _Fake:
    fake = _Fake()
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    monkeypatch.setattr(module, "load", fake.load)
    monkeypatch.setattr(module, "create", fake.create)
    monkeypatch.setattr(module, "load_stale", lambda _t: StalePieces())

    async def tenant(_self: Any) -> UUID:
        return fake.tenant

    monkeypatch.setattr(DataPostState, "_tenant", tenant)
    monkeypatch.setattr(DataPostState, "_held_tenant", tenant)
    monkeypatch.setattr(module, "brand_of", lambda tenant: tenant)
    return fake


def _new() -> DataPostState:
    return DataPostState(_reflex_internal_init=True)


async def _run(events: Any) -> list[Any]:
    if hasattr(events, "__aiter__"):
        return [e async for e in events]
    await events
    return []


async def _enter(state: DataPostState, path: str = "", document: str = "d") -> list[Any]:
    lease = {"visit": f"{document}:1", "href": f"http://x/create/datos{path}"}
    return await _run(DataPostState.enter_history.fn(state, lease))


async def _create(state: DataPostState) -> list[Any]:
    """A press on «Crear» made once step 2 takes presses."""
    DataPostState.arm_create.fn(state)
    return await _run(DataPostState.submit.fn(state))


# -- the switch ----------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["", "/horario", "/menu", "/contacto?paso=2"])
async def test_with_the_style_off_the_address_leads_to_crear(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    monkeypatch.setattr(module, "load", lambda _t: pytest.fail("nothing is read"))
    state = _new()
    events = await _enter(state, path)
    assert not state.allowed and '"/create"' in str(events)
    await _create(state)
    assert fake.made == []


async def test_without_a_chosen_style_nothing_is_made(fake: _Fake) -> None:
    fake.snaps[_T] = vm.Snapshot(styled=False, options=2)
    state = _new()
    await _enter(state, "/horario")
    assert not state.styled and state.style_text.startswith("Ya tienes 2 opciones listas.")
    await _create(state)
    assert fake.made == []


# -- the list ------------------------------------------------------------------------------


def test_the_list_says_each_datum_and_what_is_missing() -> None:
    rows = vm.rows(_snap(), StalePieces())
    assert [r.title for r in rows] == [
        "Horario",
        "Ubicación",
        "Formas de pago",
        "Contacto",
        "Menú",
    ]
    assert rows[3].line == "WhatsApp · Instagram · Página web" and rows[4].line == "3 productos"
    assert rows[0].href == "/create/datos/horario"
    empty = vm.rows(vm.Snapshot(styled=True, whatsapp_address="Calle 9"), StalePieces())
    assert [r.line for r in empty] == [
        "Falta. Agrégalo aquí.",
        "Revisa la de tu WhatsApp.",
        "Faltan. Agrégalas aquí.",
        "Falta. Agrégalo aquí.",
        "Faltan. Agrégalos aquí.",
    ]
    assert empty[0].href == "/create/datos/horario?falta=1" and empty[4].title == "Tus productos"
    assert empty[4].href == "/catalog?nuevo=1&volver=%2Fcreate%2Fdatos%2Fmenu"
    off = vm.rows(vm.Snapshot(styled=True, has_payments=True, has_products=True), StalePieces())
    assert off[2].line == "Están apagadas. Actívalas aquí."
    assert off[4].line == "No hay productos disponibles."


def test_old_posts_are_said_under_their_row() -> None:
    stale = StalePieces(hours=StaleCounts(week=1, pending=1), products=StaleCounts(approved=1))
    rows = vm.rows(_snap(), stale)
    assert rows[0].stale.text == (
        "2 publicaciones sin publicar muestran tu horario anterior. Revísalas antes de que "
        "salgan. Crear una nueva no quita la anterior."
    )
    assert [link.label for link in rows[0].stale.links] == ["1 en Tu semana", "1 en Por aprobar"]
    assert rows[4].stale.text.startswith(
        "1 publicación sin publicar muestra nombres o precios que ya cambiaste."
    )
    assert rows[1].stale.text == ""


async def test_a_missing_datum_asked_from_the_list_goes_to_add_it(fake: _Fake) -> None:
    fake.snaps[_T] = _snap(hours="", hours_lines=())
    state = _new()
    events = await _enter(state, "/horario?falta=1")
    assert "replaceState" in str(events[0])
    assert "dato=horario&volver=%2Fcreate%2Fdatos%2Fhorario" in str(events[1])
    await _enter(state, "/horario", "e")  # its own address: what is missing, never a form
    assert state.missing == "no_hours" and state.missing_actions[0].label == "Agregar mi horario"


@pytest.mark.parametrize("datum", vm.DATA)
def test_the_ways_back_are_known_to_the_editors(datum: str) -> None:
    assert safe_return_path(vm.screen_path(datum)) == vm.screen_path(datum)


# -- the key -------------------------------------------------------------------------------


async def test_a_retry_keeps_the_key_and_every_change_or_success_renews_it(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "/horario")
    fake.error = RuntimeError("cut")
    await _create(state)
    assert state.error_text == "No pudimos crear la publicación. Inténtalo de nuevo."
    assert state.error_actions[0].label == "Intentar de nuevo"
    assert DataPostState.error_event.fn(state, "retry") is DataPostState.submit
    fake.error = None
    events = await _create(state)
    assert fake.keys[0] == fake.keys[1] and "/drafts/" in str(events)
    await _create(state)
    assert fake.keys[2] != fake.keys[1]
    fake.error = RuntimeError("cut")
    await _create(state)
    DataPostState.set_format.fn(state, "9:16")
    await _create(state)
    assert fake.keys[4] != fake.keys[3] and fake.made[4][2] == "9:16"


async def test_removing_a_category_is_another_publication(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "/menu")
    assert state.categories == ["Platos", "Bebidas"] and state.two_steps
    fake.error = RuntimeError("cut")
    DataPostState.next_step.fn(state)
    await _create(state)
    DataPostState.back_step.fn(state)
    DataPostState.toggle_category.fn(state, "Bebidas")
    DataPostState.next_step.fn(state)
    await _create(state)
    assert fake.keys[0] != fake.keys[1]
    assert fake.made[1][1] == Template.MENU and fake.made[1][4] == ["Platos"]


async def test_nothing_is_made_twice_at_once(fake: _Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _new()
    await _enter(state, "/horario")
    state.creating = True
    await _create(state)
    assert fake.made == []


# -- the choices ---------------------------------------------------------------------------


async def test_two_numbers_wait_for_the_choice_and_only_the_marked_is_sent(fake: _Fake) -> None:
    fake.snaps[_T] = _snap(phones=((_PHONE, "+57 300 1"), (_SECOND, "+57 311 2")))
    state = _new()
    await _enter(state, "/contacto")
    assert state.whatsapp == "" and state.instagram == _IG and state.website
    assert state.reason == "Elige qué número mostrar."
    assert DataPostState.next_step.fn(state) is None
    DataPostState.pick_whatsapp.fn(state, _SECOND)
    DataPostState.toggle_instagram.fn(state, _IG)
    DataPostState.toggle_website.fn(state)
    assert DataPostState.next_step.fn(state) and state.step == 2
    assert state.summary == ["WhatsApp: +57 311 2"]
    await _create(state)
    assert fake.made[0][5] == ContactChoice(UUID(_SECOND), None, False)


async def test_a_single_datum_is_marked_and_can_be_unmarked(fake: _Fake) -> None:
    fake.snaps[_T] = _snap(accounts=(), website="")
    state = _new()
    await _enter(state, "/contacto")
    assert state.whatsapp == _PHONE and state.reason == ""
    DataPostState.toggle_whatsapp.fn(state, _PHONE)
    assert state.reason == "Marca al menos uno."


async def test_a_reload_keeps_the_marks_and_the_list_starts_them_over(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "/contacto")
    DataPostState.toggle_website.fn(state)
    DataPostState.next_step.fn(state)
    await _enter(state, "/contacto?paso=2", "reload")
    assert state.step == 2 and not state.website
    await _enter(state)
    await _enter(state, "/contacto")
    assert state.website and state.step == 1


async def test_menu_counts_only_the_chosen_categories(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "/menu")
    assert state.unpriced == "2 productos no tienen precio: salen solo con su nombre."
    DataPostState.toggle_category.fn(state, "Bebidas")
    assert state.unpriced == "" and state.total_text == "1 producto"
    DataPostState.clear_all.fn(state)
    assert state.reason == "Marca al menos una categoría."
    assert vm.unpriced_notice([_product("A", "x", None)]) == (
        "1 producto no tiene precio: sale solo con su nombre."
    )


async def test_one_category_is_one_screen_and_too_many_waits(fake: _Fake) -> None:
    fake.snaps[_T] = _snap(products=tuple(_product("Otros", f"P{n}") for n in range(130)))
    state = _new()
    await _enter(state, "/menu")
    assert not state.two_steps and state.one_category_too_long and state.several_pages
    await _create(state)
    assert fake.made == []


async def test_a_long_menu_goes_back_to_the_categories(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "/menu")
    DataPostState.next_step.fn(state)
    fake.result = Unavailable("menu_too_long")
    await _create(state)
    assert state.step == 1 and state.categories == ["Platos", "Bebidas"]
    # the categories are on screen: the message, and no button that would do nothing
    assert state.error_text == vm.MENU_TOO_LONG and state.error_actions == []


async def test_several_stories_are_offered_in_order(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "/horario")
    DataPostState.set_format.fn(state, "9:16")
    fake.more = 2
    await _create(state)
    assert state.stories_title == "Listo: creamos 3 historias"
    assert [label for _, label in state.other_stories] == ["Historia 2", "Historia 3"]


# -- another business ----------------------------------------------------------------------


async def test_another_business_never_gets_the_first_ones_data(fake: _Fake) -> None:
    fake.snaps[_OTHER] = vm.Snapshot(styled=True, address="Carrera 9")
    state = _new()
    await _enter(state, "/contacto")
    fake.tenant = _OTHER
    await _create(state)  # the screen still shows the first business
    assert fake.made == []
    await _enter(state, "/contacto", "switched")
    assert state.phones == [] and state.web_address == "" and state.whatsapp == ""


# -- the words -----------------------------------------------------------------------------


def test_the_page_in_its_literal_words() -> None:
    page = str(data_post_index())
    for words in (
        "Horario, menú y más",
        "Elige qué quieres mostrar. No usa creaciones.",
        "Primero, el estilo de tu marca",
        "Ver cómo se vería mi marca",
        "Esto sale en la imagen",
        "Salen solo los nombres, nunca tus números ni tus cuentas.",
        "Queda en tu perfil.",
        "Se ve durante 24 horas.",
        "Lo que marques lo verá todo el mundo.",
        "Todavía no hay cómo contactarte",
        "Salen los productos disponibles, con su precio.",
        "Estamos creando tu publicación.",
        "Sigue en marcha. Un menú largo tarda un poco más.",
        "No usa creaciones. La revisas antes de publicarla.",
        "Apruébalas una por una, en orden.",
        "Revisar la historia 1",
    ):
        assert json.dumps(words)[1:-1] in page, words  # the page escapes non-ASCII


# -- the owner's answer ----------------------------------------------------------------------


async def test_a_chosen_number_that_goes_away_is_never_replaced(fake: _Fake) -> None:
    both = ((_PHONE, "+57 300 1"), (_SECOND, "+57 311 2"))
    fake.snaps[_T] = _snap(phones=both)
    state = _new()
    await _enter(state, "/contacto")
    DataPostState.pick_whatsapp.fn(state, _PHONE)
    DataPostState.next_step.fn(state)
    fake.snaps[_T] = _snap(phones=both[1:])
    fake.result = Unavailable("contact_gone")
    await _create(state)
    assert state.step == 1 and state.whatsapp == ""
    assert state.reason == "Elige qué número mostrar."
    assert DataPostState.next_step.fn(state) is None
    await _create(state)
    assert len(fake.made) == 1
    await _enter(state, "/contacto?paso=2", "reload")
    assert state.step == 1 and state.whatsapp == ""
    DataPostState.pick_whatsapp.fn(state, _SECOND)
    assert state.reason == ""


async def test_none_stays_none(fake: _Fake) -> None:
    fake.snaps[_T] = _snap(phones=((_PHONE, "+57 300 1"), (_SECOND, "+57 311 2")))
    state = _new()
    await _enter(state, "/contacto")
    DataPostState.pick_whatsapp.fn(state, vm.NONE)
    fake.snaps[_T] = _snap(phones=((_SECOND, "+57 311 2"),))
    await _enter(state, "/contacto", "reload")
    assert state.whatsapp == vm.NONE and state.reason == ""


async def test_retry_opens_the_first_step_of_the_datum_on_screen(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "/contacto")
    DataPostState.next_step.fn(state)
    snap = fake.snaps.pop(_T)
    with pytest.raises(KeyError):
        fake.load(_T)
    await _enter(state, "/menu")
    assert state.load_error == vm.LOAD_FAILED
    fake.snaps[_T] = snap
    await _run(DataPostState.retry_load.fn(state))
    assert state.datum == "menu" and state.step == 1 and state.loaded


# -- a result that arrives late ------------------------------------------------------------


@pytest.mark.parametrize("logged_out", [True, False])
@pytest.mark.parametrize("failed", [True, False])
async def test_a_late_publication_never_reaches_another_session(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, logged_out: bool, failed: bool
) -> None:
    fake.snaps[_OTHER] = _snap(address="Carrera 9")
    state = _new()
    await _enter(state, "/horario")

    async def moved_while_drawing(call: Any, *args: Any) -> Any:
        if call != fake.create:
            return call(*args)
        fake.tenant = _OTHER
        if logged_out:
            state.reset()
            monkeypatch.setattr(module.asyncio, "to_thread", _now)
            await _enter(state, "/horario", "next")
        if failed:
            return Unavailable("no_hours")
        return TemplatePiece(uuid4(), created=True)

    monkeypatch.setattr(module.asyncio, "to_thread", moved_while_drawing)
    events = await _create(state)
    assert "/drafts/" not in str(events) and state.error_code == "" and state.stories == []


@pytest.mark.parametrize("call", ["load", "load_stale"])
async def test_a_late_read_is_dropped(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, call: str
) -> None:
    stale = StalePieces(hours=StaleCounts(week=1))
    state = _new()

    def late(_tenant: UUID) -> Any:
        fake.tenant = _OTHER
        return fake.snaps[_T] if call == "load" else stale

    monkeypatch.setattr(module, call, late)
    await _enter(state)
    if call == "load":
        assert not state.loaded and state.rows == []
    else:
        assert state.rows[0].stale.text == ""


async def _now(call: Any, *args: Any) -> Any:
    return call(*args)


# -- step 1 says what happened -------------------------------------------------------------


def test_step_one_of_contact_shows_the_messages() -> None:
    page = str(data_post_page._contact_step())
    assert "error_text" in page and json.dumps(vm.WEBSITE_CHANGED)[1:-1] in page


@pytest.mark.parametrize("from_editor", [True, False])
async def test_a_changed_website_is_unmarked_and_said(fake: _Fake, from_editor: bool) -> None:
    fake.snaps[_T] = _snap(website="uno.example")
    state = _new()
    await _enter(state, "/contacto")
    DataPostState.next_step.fn(state)
    fake.snaps[_T] = _snap(website="dos.example")
    if from_editor:
        DataPostState.leave_page.fn(state)
        await _enter(state, "/contacto?paso=2", "back")
    else:
        fake.result = Unavailable("contact_gone")
        await _create(state)
        assert state.error_code == "contact_gone"
    assert state.step == 1 and not state.website and state.web_changed
    DataPostState.toggle_website.fn(state)
    assert state.website and not state.web_changed


async def test_a_vanished_website_goes_back_with_the_message(fake: _Fake) -> None:
    fake.snaps[_T] = _snap(website="uno.example")
    state = _new()
    await _enter(state, "/contacto")
    DataPostState.next_step.fn(state)
    fake.snaps[_T] = _snap(website="")
    fake.result = Unavailable("contact_gone")
    await _create(state)
    assert state.step == 1 and state.error_text and not state.web_changed


# -- step 2 by its address -----------------------------------------------------------------


async def test_step_two_opens_only_over_the_owners_answers(fake: _Fake) -> None:
    fake.snaps[_T] = _snap(website="uno.example")
    state = _new()
    await _enter(state, "/contacto?paso=2")
    assert state.step == 1
    DataPostState.toggle_website.fn(state)  # one answer, the rest are still defaults
    await _enter(state, "/contacto?paso=2", "reload")
    assert state.step == 1
    DataPostState.next_step.fn(state)
    await _enter(state, "/contacto?paso=2", "again")
    assert state.step == 2


async def test_the_menus_second_step_follows_the_same_rule(fake: _Fake) -> None:
    fake.snaps[_T] = _snap(
        products=(
            vm.Product("A", "Uno", 1000, "COP"),
            vm.Product("B", "Dos", 1000, "COP"),
        )
    )
    state = _new()
    await _enter(state, "/menu?paso=2")
    assert state.two_steps and state.step == 1
    DataPostState.toggle_category.fn(state, "B")
    fake.snaps[_T] = _snap(
        products=(*fake.snaps[_T].products, vm.Product("C", "Tres", 1000, "COP"))
    )
    await _enter(state, "/menu?paso=2", "reload")
    assert state.step == 2 and state.categories == ["A"]


# -- the brand is not read ------------------------------------------------------------------


def _no_brand(monkeypatch: pytest.MonkeyPatch, *, after: int) -> None:
    calls = []

    def brand_of(tenant: UUID) -> UUID:
        calls.append(tenant)
        if len(calls) > after:
            raise RuntimeError("down")
        return tenant

    monkeypatch.setattr(module, "brand_of", brand_of)


@pytest.mark.parametrize("after", [0, 1])
async def test_a_brand_not_read_ends_the_loading_in_an_error(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, after: int
) -> None:
    _no_brand(monkeypatch, after=after)
    state = _new()
    await _enter(state, "/contacto")
    assert state.load_error == vm.LOAD_FAILED and not state.loaded
    monkeypatch.setattr(module, "brand_of", lambda tenant: tenant)
    await _run(DataPostState.retry_load.fn(state))
    assert state.loaded and not state.load_error


@pytest.mark.parametrize("after", [0, 1])
async def test_a_brand_not_read_ends_creating_in_an_error(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, after: int
) -> None:
    state = _new()
    await _enter(state, "/horario")
    _no_brand(monkeypatch, after=after)
    events = await _create(state)
    assert not state.creating and state.error_code == vm.NOT_DRAWN
    assert "/drafts/" not in str(events)
    assert [a.event for a in state.error_actions] == ["retry"]


@pytest.mark.parametrize("code", ["menu_category_symbol", "menu_name", "menu_symbol"])
def test_a_menu_refusal_names_what_to_fix_in_the_gallery(code: str) -> None:
    assert "«Uno»" in vm.error_text(code, "Uno")
    assert [a.label for a in vm.error_actions(code, vm.MENU)] == [vm.GO_TO_GALLERY]


# -- every datum, step and happening -------------------------------------------------------

_TWO_STEPS = ("contact", "menu")
_DATA = ("hours", "location", "payments", "contact", "menu", "menu1")  # menu1: one category
_HAPPENINGS = (
    "created",
    "double_press",  # «Siguiente» twice, quickly
    "grown",  # the only marked category no longer fits
    "refused",
    "crashed",
    "vanished",
    "renamed_after_error",  # refused, fixed in its editor, back to the screen
    "changed",
    "read_failed",
    "reload",
    "back",
    "typed",
)
_BOTH = ((_PHONE, "+57 300 1"), (_SECOND, "+57 311 2"))
_REFUSED = {
    "hours": "hours_too_long",
    "location": "too_long",
    "payments": "payments_too_long",
    "contact": "contact_too_long",
    "menu": "menu_too_long",
    "menu1": "menu_name",
}
_GONE = {
    "hours": ("no_hours", {"hours": "", "hours_lines": ()}),
    "location": ("no_address", {"address": ""}),
    "payments": ("no_payments", {"offered": (), "has_payments": False}),
    "contact": ("contact_gone", {"phones": _BOTH[1:]}),
    "menu": ("no_products", {"products": (_product("Fuertes", "Uno"), _product("Bebidas", "A"))}),
    "menu1": ("no_products", {"products": (_product("Fuertes", "Uno"),)}),
}
_CHANGED = {
    "hours": {"hours_lines": ("Sábado: 9 a 12",)},
    "location": {"address": "Calle 9"},
    "payments": {"offered": (vm.Method("Nequi", "", False),)},
    "contact": {"website": "otra.com"},
    "menu": {"products": (_product("Platos", "Uno"), _product("Nueva", "Dos"))},
    "menu1": {"products": (_product("Platos", "Uno"), _product("Platos", "Dos"))},
}


async def _follow(state: DataPostState, path: str, events: list[Any]) -> None:
    """The «popstate» of the program's own «back», as the page sends it: same load."""
    if "history.back" in str(events):
        await _enter(state, path)


async def _press_create(state: DataPostState, path: str) -> None:
    if state.two_steps and state.step == 1:
        DataPostState.next_step.fn(state)
    await _follow(state, path, await _create(state))


def _check(state: DataPostState, datum: str, *, wrong: bool, answered: bool) -> None:
    assert not state.creating and not state.slow, "a wait stays open"
    if state.load_error:
        return  # the message, and its «Reintentar»
    assert state.loaded, "loading stays"
    if state.missing:
        assert state.missing_text and state.missing_actions
        return
    message = state.error_text or state.web_changed or state.reason
    assert message or not wrong, "no message"
    on_step_one = state.two_steps and state.step == 1
    if not on_step_one:  # no place for a reason there: «Crear» is open
        assert state.reason == "", "«Crear» is off"
    assert not (on_step_one and any(a.event == "choose" for a in state.error_actions)), (
        "a button that does nothing"
    )
    if datum == "menu1":
        assert state.categories == vm.categories_of(state._snap.products), "one is marked"
    elif answered and datum == "menu":
        assert set(state.categories) <= {"Platos"}, "marked for the owner"
    elif answered and datum == "contact":
        assert state.whatsapp in (_PHONE, ""), "marked for the owner"
        assert state.instagram == vm.NONE and not state.website, "marked for the owner"


async def _retry_works(state: DataPostState, fake: _Fake) -> None:
    if state.load_error or state.missing or state.reason:
        return
    if not any(a.event == "retry" for a in state.error_actions):
        return
    fake.result = fake.error = None
    made = len(fake.made)
    events = DataPostState.error_event.fn(state, "retry")
    assert "submit" in str(events)
    await _create(state)
    assert len(fake.made) == made + 1, "«Reintentar» does nothing"


@pytest.mark.parametrize(
    ("datum", "step", "happening"),
    [
        (datum, step, happening)
        for datum in _DATA
        for step in ((1, 2) if datum in _TWO_STEPS else (1,))
        for happening in _HAPPENINGS
        if (happening != "double_press" or (datum in _TWO_STEPS and step == 1))
        and (happening != "grown" or datum == "menu")
    ],
)
async def test_every_datum_step_and_happening(
    fake: _Fake, datum: str, step: int, happening: str
) -> None:
    if datum == "contact":
        fake.snaps[_T] = _snap(phones=_BOTH)
    if datum == "menu1":
        fake.snaps[_T] = _snap(products=(_product("Platos", "Uno"),))
    screens = {"hours": vm.HOURS, "location": vm.LOCATION, "payments": vm.PAYMENTS}
    screens |= {"contact": vm.CONTACT, "menu": vm.MENU, "menu1": vm.MENU}
    path = f"/{screens[datum]}"
    address = f"{path}?paso=2" if step == 2 else path
    state = _new()
    answered = not (happening == "typed" and step == 1)
    await _enter(state, path)
    if answered and datum == "contact":
        DataPostState.pick_whatsapp.fn(state, _PHONE)
        DataPostState.toggle_instagram.fn(state, _IG)
        DataPostState.toggle_website.fn(state)
    if answered and datum == "menu":
        DataPostState.toggle_category.fn(state, "Bebidas")
    if step == 2:
        DataPostState.next_step.fn(state)
        assert state.step == 2
    wrong = False

    if happening == "created":
        await _press_create(state, path)
        assert len(fake.made) == 1 and not state.error_text
    elif happening == "double_press":
        DataPostState.next_step.fn(state)
        await _run(DataPostState.submit.fn(state))  # the second press lands on «Crear»
        assert fake.made == [] and state.arming
        await _create(state)
        assert len(fake.made) == 1
    elif happening == "grown":
        wrong = True
        if step == 1:
            DataPostState.next_step.fn(state)
        many = tuple(_product("Platos", f"Plato {n}") for n in range(30))
        fake.snaps[_T] = _snap(products=(*many, _product("Bebidas", "Jugo")))
        fake.result = Unavailable("menu_too_long")
        await _press_create(state, path)
        assert state.step == 1 and state.total_text == "30 productos"
        assert state.error_text == vm.TOO_MANY_IN_ONE
        assert [a.label for a in state.error_actions] == [vm.GO_TO_GALLERY]
    elif happening in ("refused", "crashed"):
        wrong = True
        if happening == "refused":
            fake.result = Unavailable(_REFUSED[datum], name="Uno")
        else:
            fake.error = RuntimeError("down")
        await _press_create(state, path)
        if step == 1 and datum in _TWO_STEPS:  # «back» on the phone, to step 1
            await _enter(state, path)
            assert state.step == 1
        assert state.error_text, "the message is gone"
    elif happening == "vanished":
        wrong = datum != "menu1"
        code, changes = _GONE[datum]
        fake.snaps[_T] = replace(fake.snaps[_T], **changes)
        if step == 2 or datum not in _TWO_STEPS:
            wrong, fake.result = True, Unavailable(code)
            await _press_create(state, path)
            assert state._snap == fake.snaps[_T], "the screen shows what is gone"
        else:
            await _enter(state, address, "d2")
    elif happening == "renamed_after_error":
        fake.result = Unavailable(_REFUSED[datum], name="Uno")
        await _press_create(state, path)
        DataPostState.leave_page.fn(state)
        fake.result = None
        fake.snaps[_T] = replace(fake.snaps[_T], **_GONE[datum][1])
        await _enter(state, path, "d2")
        wrong = datum in ("hours", "location", "payments", "contact", "menu")
    elif happening == "changed":
        fake.snaps[_T] = replace(fake.snaps[_T], **_CHANGED[datum])
        await _enter(state, address, "d2")
    elif happening == "read_failed":
        snap = fake.snaps.pop(_T)
        await _enter(state, address, "d2")
        assert state.load_error == vm.LOAD_FAILED
        _check(state, datum, wrong=True, answered=answered)
        fake.snaps[_T] = snap
        await _run(DataPostState.retry_load.fn(state))
        assert state.loaded and state.step == 1
    elif happening == "reload":
        await _enter(state, address, "d2")
        assert state.step == step
    elif happening == "back":
        if step == 2:
            await _enter(state, path)
        else:
            DataPostState.leave_page.fn(state)
            await _enter(state, path)
        assert state.step == 1
    elif happening == "typed":
        await _enter(state, f"{path}?paso=2", "d2")
        assert state.step == (2 if step == 2 else 1)

    _check(state, datum, wrong=wrong, answered=answered)
    await _retry_works(state, fake)


async def test_one_marked_category_past_the_screens_own_limit_leads_to_galeria(
    fake: _Fake,
) -> None:
    many = tuple(_product("Platos", f"Plato {n}") for n in range(500))
    fake.snaps[_T] = _snap(products=(*many, _product("Bebidas", "Jugo")))
    state = _new()
    await _enter(state, "/menu")
    DataPostState.toggle_category.fn(state, "Bebidas")
    assert state.reason == vm.TOO_MANY_IN_ONE and state.gallery_needed


def test_crear_waits_before_it_takes_a_press() -> None:
    page = str(data_post_page._two_steps())
    assert "arming" in page


# -- a long creation -----------------------------------------------------------------------


@pytest.mark.parametrize("how", ["reload", "left_and_back"])
async def test_a_long_creation_holds_over_a_reload_and_is_made_once(
    fake: _Fake, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    state = _new()
    await _enter(state, "/menu")
    DataPostState.next_step.fn(state)

    async def meanwhile(call: Any, *args: Any) -> Any:
        if call == fake.create:
            monkeypatch.setattr(module.asyncio, "to_thread", _now)
            if how == "left_and_back":
                DataPostState.leave_page.fn(state)
            await _enter(state, "/menu?paso=2", "d2")
            assert state.creating and state.step == 2
            await _create(state)  # a second press
            assert fake.made == []
        return call(*args)

    monkeypatch.setattr(module.asyncio, "to_thread", meanwhile)
    events = await _create(state)
    assert len(fake.made) == 1 and not state.creating
    assert "/drafts/" in str(events)


async def test_a_creation_that_never_answered_stops_holding_the_button(fake: _Fake) -> None:
    state = _new()
    await _enter(state, "/horario")
    state._making = {f"{_T}/{vm.HOURS}": 0.0}
    await _enter(state, "/horario", "d2")
    assert not state.creating
    await _create(state)
    assert len(fake.made) == 1


def test_the_waiting_words_promise_no_time() -> None:
    words = f"{vm.CREATING} {vm.CREATING_TEXT} {vm.CREATING_SLOW}"
    assert not any(c.isdigit() for c in words) and "segundo" not in words


# -- what the screen says while and after ----------------------------------------------------


def _rendered(words: str) -> str:
    return json.dumps(words)[1:-1]


def test_a_menu_too_long_is_said_above_the_format() -> None:
    page = str(data_post_page._single_menu())
    question = _rendered(vm.FORMAT_QUESTION)
    assert page.index("error_text") < page.rindex(question)
    assert page.index(_rendered(vm.MENU_TOO_LONG_ONE)) < page.rindex(question)
    step_one = str(data_post_page._menu_step())
    assert step_one.index("error_text") < step_one.index(_rendered(vm.AVAILABLE_NOTE))


def test_only_a_menu_is_said_to_be_long() -> None:
    page = str(data_post_page._progress())
    menu = page.index(_rendered("Sigue en marcha. Un menú largo tarda un poco más."))
    other = page.index(_rendered("Sigue en marcha. Espera un momento más."))
    assert page.index('"menu"') < menu < other  # «datum is menu» ? the menu's : the rest's


@pytest.mark.parametrize("path", ["/contacto", "/menu"])
async def test_going_back_while_it_creates_still_says_creating(fake: _Fake, path: str) -> None:
    state = _new()
    await _enter(state, path)
    assert state.primary_label == vm.NEXT
    DataPostState.next_step.fn(state)
    state.creating = True
    await _enter(state, path)  # «back»
    assert state.step == 1 and state.primary_label == vm.CREATING
    step = data_post_page._contact_step if path == "/contacto" else data_post_page._menu_step
    assert _rendered(vm.CREATING_TEXT) in str(step())
