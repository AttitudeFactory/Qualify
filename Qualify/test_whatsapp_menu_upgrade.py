"""m-25362551 — «Usar mi formulario de pedido»: when it is offered, the decisions each menu
needs, what the owner reads before saving, and a save that is always a new version, never
published. No database, no Graph: the provider calls are faked."""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import re
from collections.abc import Callable
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest
import reflex as rx
from pydantic import ValidationError
from qualify_api.whatsapp.menus import MenuNeedsOrderFlow, MenuNotFound, MenuVersionConflict
from qualify_api.whatsapp.menus.edit import AiSource
from qualify_api.whatsapp.menus.order_form_upgrade import find_doors
from qualify_api.whatsapp.menus.schema import BUTTON_TITLE_MAX_LEN, MenuDefinition
from qualify_api.whatsapp.menus.starter import MenuHasGaps, StarterFacts, build_starter_menu
from sqlalchemy.exc import OperationalError

from . import whatsapp_menu_state as module
from . import whatsapp_menu_upgrade_state as upgrade_module
from . import whatsapp_menu_upgrade_vm as vm
from .test_whatsapp_menu_publish import (
    V1,
    V2,
    _fake_publish,
    _Proxy,
    _run,
    _run_plain,
    _summary,
    _version,
)
from .test_whatsapp_menu_publish import _state as _published_state
from .whatsapp_menu_provider import MenuDetail
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_state import WhatsAppState

Change = Callable[[dict[str, Any]], None]


def _menu(change: Change | None = None) -> MenuDefinition:
    data = build_starter_menu(StarterFacts(business_name="La Esquina")).model_dump(mode="json")
    del data["nodes"]["pagos"]["offers_payment_data"]  # as it was published before m-25389784
    if change is not None:
        change(data)
    return MenuDefinition.model_validate(data)


def _two_buttons(data: dict[str, Any]) -> None:
    data["nodes"]["inicio"]["options"][1] = {"id": "pedir", "label": "Pedir", "next": "productos"}


def _uses_form(data: dict[str, Any]) -> None:
    data["nodes"]["f"] = {"kind": "flow", "body": "Pide aquí.", "cta": "Pedir"}
    data["nodes"]["inicio"]["options"][0]["next"] = "f"


def _only_text(data: dict[str, Any]) -> None:
    data.clear()
    data.update(start_node="a", entry={}, nodes={"a": {"kind": "text", "body": "Hola."}})


def _no_list(data: dict[str, Any]) -> None:
    buttons = {
        "kind": "buttons",
        "title": "Saludo",
        "body": "Hola.",
        "options": [{"id": "x", "label": "Horario", "next": "b"}],
    }
    text = {"kind": "text", "title": "Horario", "body": "De 9 a 5."}
    data.clear()
    data.update(start_node="a", entry={}, nodes={"a": buttons, "b": text})


def _detail(menu: MenuDefinition, *versions: str, published: bool = False) -> MenuDetail:
    rows = [_version(v, len(versions) - i) for i, v in enumerate(versions)]
    payload = menu.model_dump(mode="json")
    return MenuDetail(
        summary=_summary(published=published),
        versions=rows,
        latest=menu,
        payloads={v: payload for v in versions},
        saved_id=versions[0] if versions else "",
        saved_version=len(versions),
    )


def _state(
    monkeypatch: pytest.MonkeyPatch,
    change: Change | None = None,
    *,
    live: bool = False,
    published: bool = False,
) -> WhatsAppMenuState:
    state = _published_state(monkeypatch)
    state._show_detail(_detail(_menu(change), V1, published=published), load_form=True)
    state.order_form_ready = True
    state.order_form_live = live
    return state


def _fake(
    monkeypatch: pytest.MonkeyPatch, *, newest: str = V1, published: bool = False
) -> list[dict[str, Any]]:
    """The provider: what another read finds, and what is saved."""
    saved: list[dict[str, Any]] = []

    def save(
        tenant_id: Any, scope: Any, menu_id: Any, payload: dict[str, Any], **_: Any
    ) -> MenuDetail:
        saved.append(copy.deepcopy(payload))
        menu = MenuDefinition.model_validate(payload)
        return _detail(menu, V2, V1, published=published)

    monkeypatch.setattr(module, "save_version", save)
    monkeypatch.setattr(upgrade_module, "menu_detail", lambda *a: _detail(_menu(), newest))

    async def publish(*a: Any, **k: Any) -> None:
        raise AssertionError("the assistant never publishes")

    monkeypatch.setattr(module, "publish_version", publish)
    return saved


def _to_review(state: WhatsAppMenuState) -> None:
    state.open_upgrade()
    while state.upgrade_step != vm.STEP_REVIEW:
        before = state.upgrade_step
        state.upgrade_next()
        assert state.upgrade_step != before


async def _save(state: WhatsAppMenuState) -> None:
    await _run(WhatsAppMenuState.save_upgrade, state)


# --- the offer ------------------------------------------------------------------------------


def test_it_is_offered_only_when_the_menu_can_start_using_the_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    assert state.offers_order_form
    state.order_form_ready = False
    assert not state.offers_order_form
    state.open_upgrade()
    assert state.upgrade_step == ""

    assert not _state(monkeypatch, _uses_form).offers_order_form

    broken = _state(monkeypatch)
    broken.set_node_field("body", "")
    assert broken.error_count and not broken.offers_order_form

    broken._reset_number_scoped()
    assert not broken.offers_order_form and not broken.takes_order_form


def test_unsaved_changes_are_neither_lost_nor_saved_for_the_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = _fake(monkeypatch)
    state = _state(monkeypatch)
    state.set_welcome("Hola, vecino.")
    state.open_upgrade()
    assert state.offers_order_form  # the offer says to save first
    assert state.upgrade_step == "" and state.dirty and state.welcome == "Hola, vecino."
    assert saved == []


# --- step 1: where --------------------------------------------------------------------------


def test_a_recognised_menu_is_not_asked_where(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch)
    state.open_upgrade()
    assert state.upgrade_steps == [vm.STEP_MODE, vm.STEP_REVIEW]
    assert state.upgrade_step == vm.STEP_MODE and state.upgrade_number == 1


def test_an_unclear_menu_makes_the_owner_choose(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch, _two_buttons)
    state.open_upgrade()
    assert state.upgrade_steps == [vm.STEP_DOORS, vm.STEP_MODE, vm.STEP_REVIEW]
    assert state.upgrade_picked == []
    state.upgrade_next()
    assert state.upgrade_step == vm.STEP_DOORS  # nothing chosen, nothing guessed
    first, second = state.upgrade_doors[:2]
    assert (first.title, second.title) == (
        "«Ver menú y pedir», en «Saludo»",
        "«Pedir», en «Saludo»",
    )
    assert state.upgrade_doors[2].title == "Cuando tu cliente escribe «menu»"

    state.toggle_upgrade_door(1)
    assert not any(d.follows for d in state.upgrade_doors)
    state.toggle_upgrade_door(0)  # no other answer opens the list: what they write follows
    assert [d.follows for d in state.upgrade_doors[:3]] == [False, False, True]
    state.toggle_upgrade_door(2)
    state.toggle_upgrade_door(99)
    state.toggle_upgrade_door(0)
    assert state.upgrade_picked == [1]

    state.upgrade_next()
    state.upgrade_next()
    assert [r.title for r in state.upgrade_rows][0] == "«Pedir», en «Saludo»"
    state.upgrade_back()
    state.upgrade_back()
    assert state.upgrade_step == vm.STEP_DOORS and state.upgrade_picked == [1]


def test_a_menu_without_buttons_says_so_and_where_to_go(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch, _only_text)
    state.open_upgrade()
    assert state.upgrade_step == vm.STEP_NO_DOORS
    state.upgrade_next()
    assert state.upgrade_step == vm.STEP_NO_DOORS
    state.upgrade_add_answer()
    assert state.upgrade_step == "" and state.guided_step == 2 and not state.dirty


# --- step 2: how ----------------------------------------------------------------------------


@pytest.mark.parametrize(("live", "mode"), [(False, vm.MODE_BOTH), (True, vm.MODE_REPLACE)])
def test_the_recommendation_depends_on_the_form(
    monkeypatch: pytest.MonkeyPatch, live: bool, mode: str
) -> None:
    state = _state(monkeypatch, live=live)
    state.open_upgrade()
    assert state.upgrade_mode == mode


def test_without_an_order_list_there_is_nothing_to_ask(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch, _no_list)
    state.open_upgrade()
    assert state.upgrade_steps == [vm.STEP_DOORS, vm.STEP_REVIEW]
    state.toggle_upgrade_door(0)
    state.set_upgrade_mode(vm.MODE_BOTH)  # not on this step
    state.upgrade_next()
    assert state.upgrade_mode == vm.MODE_REPLACE
    assert [(r.before, r.after) for r in state.upgrade_rows] == [("«Horario»", vm.AFTER_FORM)]


# --- step 3: before and after ---------------------------------------------------------------


def test_every_change_has_its_row_in_plain_words(monkeypatch: pytest.MonkeyPatch) -> None:
    def straight(data: dict[str, Any]) -> None:
        data["nodes"]["resumen"]["add_more_next"] = "inicio"

    state = _state(monkeypatch, straight, live=True)
    _to_review(state)
    rows = {r.title: r for r in state.upgrade_rows}
    assert rows["«Ver menú y pedir», en «Saludo»"].after == vm.AFTER_FORM
    assert "Cuando tu cliente escribe «pedir»" in rows
    add_more = next(r for t, r in rows.items() if t.startswith("«Agregar más»"))
    assert (
        add_more.before == "«Saludo»"
        and add_more.after == "«Ver menú y pedir», para que pueda sumar más productos"
    )
    assert rows["La respuesta «Formas de pago»"].after == vm.PAYMENT_AFTER
    assert len(rows) == 6
    ids = set(state._valid_payload["nodes"]) - {"productos", "inicio", "resumen"}
    text = " ".join(f"{r.title} {r.before} {r.after}" for r in state.upgrade_rows)
    assert not [i for i in ids if re.search(rf"«{re.escape(i)}»", text)]
    assert "-1" not in text


async def test_the_button_can_get_another_name(monkeypatch: pytest.MonkeyPatch) -> None:
    for accept in (False, True):
        saved = _fake(monkeypatch)
        state = _state(monkeypatch)
        _to_review(state)
        assert "«Ver menú y pedir»" in state.upgrade_label_text and not state.upgrade_rename
        state.set_upgrade_rename(accept)
        await _save(state)
        option = saved[0]["nodes"]["inicio"]["options"][0]
        assert option["label"] == (vm.LABEL_PROPOSAL if accept else "Ver menú y pedir")
        assert option["id"] == "ver_menu"
    assert len(vm.LABEL_PROPOSAL) <= BUTTON_TITLE_MAX_LEN


def test_no_other_name_when_it_says_nothing_new(monkeypatch: pytest.MonkeyPatch) -> None:
    replaced = _state(monkeypatch)
    replaced.open_upgrade()
    replaced.set_upgrade_mode(vm.MODE_REPLACE)
    replaced.upgrade_next()
    assert replaced.upgrade_label_text == ""

    def renamed(label: str) -> Change:
        def change(data: dict[str, Any]) -> None:
            data["nodes"]["inicio"]["options"][0]["label"] = label

        return change

    def taken(data: dict[str, Any]) -> None:
        data["nodes"]["inicio"]["options"][1]["label"] = "Hacer un pedido"

    for change in (renamed("Pedir"), taken):
        state = _state(monkeypatch, change)
        _to_review(state)
        assert state.upgrade_label_text == ""


# --- saving ---------------------------------------------------------------------------------


def test_cancel_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    saved = _fake(monkeypatch)
    state = _state(monkeypatch)
    before = copy.deepcopy(state._valid_payload)
    _to_review(state)
    state.set_upgrade_open(False)
    assert state.upgrade_step == "" and state._upgrade_base == {}
    assert state._valid_payload == before and not state.dirty
    assert state.editing_version_id == V1 and saved == []


async def test_it_saves_a_new_version_that_is_not_published(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = _fake(monkeypatch, published=True)
    state = _state(monkeypatch, published=True)
    state.guided_step = 3
    state.preview_choose("list", "ver_menu", "Ver menú y pedir")
    assert state.preview_messages
    _to_review(state)
    await _save(state)

    assert len(saved) == 1
    assert find_doors(MenuDefinition.model_validate(saved[0])).uses_form
    assert state.upgrade_step == "" and not state.saving and not state.dirty
    assert state.editing_version_id == V2 and state._valid_payload == saved[0]
    assert [v.version_id for v in state.versions] == [V2, V1]
    assert state.menu.is_published and not state.just_published
    assert state.preview_messages == [] and state._preview_payload == saved[0]
    assert state.guided_step == 3 and not state.offers_order_form
    assert state.banner == vm.SAVED.format(n="2") and state.banner_tone == "ok"


async def test_a_second_tap_saves_nothing_else(monkeypatch: pytest.MonkeyPatch) -> None:
    saved = _fake(monkeypatch)
    state = _state(monkeypatch)
    _to_review(state)
    await asyncio.gather(_save(state), _save(state))
    await _save(state)
    assert len(saved) == 1


async def test_escape_while_saving_does_not_hide_it(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch)
    _to_review(state)
    state.saving = True
    state.set_upgrade_open(False)
    state.upgrade_back()
    assert state.upgrade_step == vm.STEP_REVIEW


async def test_a_menu_changed_in_another_tab_is_not_overwritten(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    newer = str(uuid4())
    saved = _fake(monkeypatch, newest=newer)
    state = _state(monkeypatch)
    _to_review(state)
    await _save(state)
    assert saved == [] and not state.saving and state.upgrade_step == ""
    assert state.editing_version_id == newer and state.banner == vm.CHANGED_ELSEWHERE


async def test_a_menu_changed_here_meanwhile_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    saved = _fake(monkeypatch)
    state = _state(monkeypatch)
    _to_review(state)
    state.set_welcome("Un texto que llegó tarde.")  # «Escribirlo por mí» settling
    await _save(state)
    assert saved == [] and state.dirty and state.welcome == "Un texto que llegó tarde."
    assert state.banner == vm.CHANGED_HERE and state.upgrade_step == ""


@pytest.mark.parametrize(
    ("where", "error", "text"),
    [
        ("read", OperationalError("x", {}, Exception()), vm.FAILED),
        ("read", MenuNotFound(uuid4()), vm.GONE),
        ("save", OperationalError("x", {}, Exception()), vm.FAILED),
    ],
)
async def test_a_failure_is_said_inside_and_can_be_retried(
    monkeypatch: pytest.MonkeyPatch, where: str, error: Exception, text: str
) -> None:
    _fake(monkeypatch)

    def fail(*a: Any) -> None:
        raise error

    if where == "read":
        monkeypatch.setattr(upgrade_module, "menu_detail", fail)
    else:
        monkeypatch.setattr(module, "save_version", fail)
    state = _state(monkeypatch)
    _to_review(state)
    await _save(state)
    assert state.upgrade_step == vm.STEP_REVIEW and state.upgrade_error == text
    assert not state.saving and state.banner == "" and state.editing_version_id == V1
    saved = _fake(monkeypatch)
    await _save(state)
    assert len(saved) == 1 and state.upgrade_step == ""


# --- what can happen while it saves ---------------------------------------------------------


def _during(monkeypatch: pytest.MonkeyPatch, when: str, happens: Callable[[], None]) -> None:
    """`happens` while the provider is reading the menu, or while it is writing it."""
    where, name = (upgrade_module, "menu_detail") if when == "read" else (module, "save_version")
    original = getattr(where, name)

    def call(*args: Any, **kw: Any) -> MenuDetail:
        happens()
        return original(*args, **kw)

    monkeypatch.setattr(where, name, call)


@pytest.mark.parametrize("newest", [V1, V2], ids=["V1", "V2"])
async def test_an_edit_during_the_read_stops_the_save(
    monkeypatch: pytest.MonkeyPatch, newest: str
) -> None:
    saved = _fake(monkeypatch, newest=newest)
    state = _state(monkeypatch)
    _to_review(state)
    _during(monkeypatch, "read", lambda: state.set_welcome("Un texto que llegó tarde."))
    await _save(state)
    assert saved == [] and not state.saving and state.upgrade_step == ""
    assert state.dirty and state.welcome == "Un texto que llegó tarde."
    assert state.banner == vm.CHANGED_HERE and state.editing_version_id == V1


@pytest.mark.parametrize("text", ["Un texto que llegó tarde.", ""])  # "" = not valid yet
async def test_an_edit_during_the_write_stays_and_is_said(
    monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    saved = _fake(monkeypatch)
    state = _state(monkeypatch)
    _to_review(state)
    _during(monkeypatch, "write", lambda: state.set_node_field("body", text))
    await _save(state)
    assert len(saved) == 1 and not state.saving and state.upgrade_step == ""
    assert state.dirty and state.nodes[state.selected_node].body == text
    assert (
        not state._valid_payload
        or not find_doors(MenuDefinition.model_validate(state._valid_payload)).uses_form
    )
    assert [v.version_id for v in state.versions] == [V2, V1]
    assert state.banner == vm.SAVED_WITHOUT_EDIT.format(n="2") and state.banner_tone == "warn"


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.parametrize("what", ["number", "menu"])
@pytest.mark.parametrize("when", ["read", "write"])
async def test_another_number_or_menu_on_screen_is_left_alone(
    monkeypatch: pytest.MonkeyPatch, when: str, what: str, fails: bool
) -> None:
    saved = _fake(monkeypatch)
    state = _state(monkeypatch)
    _to_review(state)
    other = _detail(_menu(_no_list), str(uuid4()))
    other = replace(other, summary=replace(other.summary, menu_id=str(uuid4())))

    async def other_number(self: object) -> str:
        return str(uuid4())

    def switch() -> None:
        if what == "number":
            monkeypatch.setattr(WhatsAppMenuState, "_connection_id", other_number)
            state._reset_number_scoped()
        else:
            state._show_detail(other, load_form=True)
        state.banner = "de la otra pantalla"
        if fails:
            raise OperationalError("x", {}, Exception())

    _during(monkeypatch, when, switch)
    await _save(state)
    assert len(saved) == (1 if when == "write" and not fails else 0)
    assert not state.saving and state.banner == "de la otra pantalla"
    if what == "number":
        assert state.menus == [] and state.nodes == [] and not state.has_menu
    else:
        assert state.menu.menu_id == other.summary.menu_id
        assert state.versions == other.versions
        assert state._valid_payload == next(iter(other.payloads.values()))


async def test_a_number_switched_before_its_tab_reloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shell already shows another number; this tab still holds the old one's menu, so
    the result belongs on that editor."""
    _fake(monkeypatch)
    state = _state(monkeypatch)
    _to_review(state)

    async def other_number(self: object) -> str:
        return str(uuid4())

    _during(
        monkeypatch,
        "write",
        lambda: monkeypatch.setattr(WhatsAppMenuState, "_connection_id", other_number),
    )
    await _save(state)
    assert not state.saving and not state.dirty and state.banner == vm.SAVED.format(n="2")
    assert [v.version_id for v in state.versions] == [V2, V1]


async def test_the_plain_save_keeps_a_late_edit_and_another_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«Guardar sin publicar» of the editor goes through the same write."""
    _fake(monkeypatch)
    state = _state(monkeypatch)
    state.set_welcome("Hola, vecino.")
    _during(monkeypatch, "write", lambda: state.set_welcome("Hola, vecina."))
    await _run_plain(WhatsAppMenuState.save_current_version, state)
    assert state.dirty and state.welcome == "Hola, vecina." and not state.saving

    _fake(monkeypatch)
    _during(monkeypatch, "write", state._reset_number_scoped)
    await _run_plain(WhatsAppMenuState.save_current_version, state)
    assert not state.saving and state.menus == [] and state.banner == ""


# --- the owner left while it waited -----------------------------------------------------------


def _other_screen(
    monkeypatch: pytest.MonkeyPatch, state: WhatsAppMenuState, what: str
) -> Callable[..., None]:
    """The owner leaves (`what`), the banner marked; the returned check says the screen they
    went to was left alone."""
    other = _detail(_menu(_no_list), str(uuid4()))
    other = replace(other, summary=replace(other.summary, menu_id=str(uuid4())))
    old_version = str(uuid4())

    async def other_number(self: object) -> str:
        return str(uuid4())

    if what == "number":
        monkeypatch.setattr(WhatsAppMenuState, "_connection_id", other_number)
        state._reset_number_scoped()
    elif what == "menu":
        state._show_detail(other, load_form=True)
    elif what == "version":
        state._load_definition(_menu(_no_list), old_version)
    elif what == "deleted":
        state.menus, state._cards = [], []
        state._clear_open_menu()
    else:
        state.opening = True
    state.banner = "de la otra pantalla"

    def untouched(*, form_ready: bool = True) -> None:
        assert state.banner == "de la otra pantalla" and not state.just_published
        assert state.order_form_ready is (form_ready and what != "number")
        if what in ("number", "deleted"):
            assert state.menus == [] and not state.has_menu and state.versions == []
        elif what == "menu":
            assert state.menu == other.summary and state.versions == other.versions
            assert state.editing_version_id == other.versions[0].version_id
            assert state._valid_payload == next(iter(other.payloads.values()))
        elif what == "version":
            assert state.editing_version_id == old_version
            assert state._valid_payload == _menu(_no_list).model_dump(mode="json")

    return untouched


async def test_a_save_that_lands_after_leaving_and_coming_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake(monkeypatch)
    state = _state(monkeypatch)
    welcome = state.welcome
    state.set_welcome("Hola, vecino.")

    def leave_and_return() -> None:
        _other_screen(monkeypatch, state, "menu")
        state._show_detail(_detail(_menu(), V1), load_form=True)

    _during(monkeypatch, "write", leave_and_return)
    await _run_plain(WhatsAppMenuState.save_current_version, state)
    assert state.welcome == welcome and state.editing_version_id == V1
    assert not state.dirty and not state.saving and state.banner == "de la otra pantalla"
    assert [v.version_id for v in state.versions] == [V2, V1]


def _script(event: rx.event.EventSpec) -> str:
    return str(event.args[0][1])


def _toast(said: str, *, kind: str = "warning", ms: int = module._LEFT_TOAST_MS) -> str:
    return _script(getattr(rx.toast, kind)(said, duration=ms))


def _rereads_form(events: list[Any]) -> int:
    """How many of the events read the order form's status again (m-25434832)."""
    return sum(getattr(e, "handler", None) == WhatsAppMenuState.refresh_order_form for e in events)


def _publishable(monkeypatch: pytest.MonkeyPatch) -> WhatsAppMenuState:
    """The starter menu has gaps, which block publishing; this one has none."""
    state = _published_state(monkeypatch)
    state.order_form_ready = True
    return state


@pytest.mark.parametrize(
    "result",
    [
        "ok",
        "paused",
        "partial",
        "auth",
        OperationalError("x", {}, Exception()),
        MenuHasGaps(),
        MenuNeedsOrderFlow(uuid4()),
    ],
    ids=["ok", "paused", "partial", "auth", "database", "gaps", "no-form"],
)
@pytest.mark.parametrize("what", ["number", "menu", "version", "deleted", "opening"])
async def test_leaving_while_it_publishes(
    monkeypatch: pytest.MonkeyPatch, what: str, result: str | Exception
) -> None:
    state = _publishable(monkeypatch)
    name = state.menu.name
    checks: list[Callable[..., None]] = []
    tone = "warn" if result in ("partial", "auth") else "ok"
    fake = _fake_publish([], tone=tone, auth_error=result == "auth")

    async def publish(*args: Any, **kwargs: Any) -> Any:
        checks.append(_other_screen(monkeypatch, state, what))
        if isinstance(result, Exception):
            raise result
        outcome = await fake(*args, **kwargs)
        if result == "paused":
            summary = replace(outcome.detail.summary, is_paused=True)
            outcome = replace(outcome, detail=replace(outcome.detail, summary=summary))
        return outcome

    monkeypatch.setattr(module, "publish_version", publish)
    events = await _run(WhatsAppMenuState.publish_current, state)
    checks[0](form_ready=not isinstance(result, MenuNeedsOrderFlow))
    assert not state.publishing
    if result == "ok":
        said = module._CARD_PUBLISHED.format(n="2", name=name)
        expected = _toast(said, kind="success", ms=module._CARD_TOAST_MS)
    elif result == "paused":
        said = module._CARD_PUBLISHED_PAUSED.format(n="2", name=name)
        expected = _toast(said, ms=module._CARD_TOAST_MS)
    elif result in ("partial", "auth"):
        expected = _toast(module._LEFT_PARTIAL.format(menu=name))
    else:
        expected = _toast(module._LEFT_UNCONFIRMED.format(menu=name))
    assert _script(events[0]) == expected
    published = not isinstance(result, Exception) and what != "number"
    rereads = published or isinstance(result, MenuNeedsOrderFlow)
    assert _rereads_form(events[1:]) == rereads
    rest = events[1 : len(events) - rereads]
    assert rest == ([WhatsAppState.load_numbers] if result == "auth" else [])


def _invalid() -> ValidationError:
    try:
        MenuDefinition.model_validate({})
    except ValidationError as exc:
        return exc
    raise AssertionError("an empty menu is not valid")


@pytest.mark.parametrize(
    "error",
    [None, OperationalError("x", {}, Exception()), _invalid()],
    ids=["ok", "database", "invalid"],
)
@pytest.mark.parametrize("what", ["number", "menu", "version", "deleted"])
async def test_leaving_while_it_saves_before_publishing(
    monkeypatch: pytest.MonkeyPatch, what: str, error: Exception | None
) -> None:
    _fake(monkeypatch)  # publishing raises
    state = _publishable(monkeypatch)
    name = state.menu.name
    state.set_welcome("Hola, vecino.")
    checks: list[Callable[..., None]] = []

    def leave() -> None:
        checks.append(_other_screen(monkeypatch, state, what))
        if error:
            raise error

    _during(monkeypatch, "write", leave)
    events = await _run(WhatsAppMenuState.publish_current, state)
    checks[0]()
    assert not state.saving and not state.publishing
    said = module._LEFT_UNSAVED if error else module._LEFT_UNPUBLISHED
    assert [_script(e) for e in events] == [_toast(said.format(menu=name))]


class _Releasing(_Proxy):
    """A lock that, once armed, lets another menu load the moment it is released."""

    def __init__(self, state: WhatsAppMenuState, on_release: list[Callable[[], None]]) -> None:
        super().__init__(state)
        object.__setattr__(self, "_on_release", on_release)

    async def __aexit__(self, *exc: object) -> None:
        if self._on_release:
            self._on_release.pop()()


@pytest.mark.parametrize("when", ["before it is sent", "after it is published"])
async def test_a_menu_that_loads_as_the_lock_is_released(
    monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    state = _publishable(monkeypatch)
    name = state.menu.name
    checks: list[Callable[..., None]] = []
    armed: list[Callable[[], None]] = []
    calls: list[str] = []
    fake = _fake_publish(calls)

    def load() -> None:
        checks.append(_other_screen(monkeypatch, state, "menu"))

    async def publish(*args: Any, **kwargs: Any) -> Any:
        armed.append(load)
        return await fake(*args, **kwargs)

    monkeypatch.setattr(module, "publish_version", publish)
    if when == "before it is sent":
        armed.append(load)
    proxy = _Releasing(state, armed)
    events = [e async for e in WhatsAppMenuState.publish_current.fn(proxy)]
    # published and shown first, the other menu then covers it: its banner and its form stay
    checks[0]()
    if when == "before it is sent":
        assert calls == []
        assert [_script(e) for e in events] == [_toast(module._LEFT_NOT_SENT.format(menu=name))]
    else:
        assert _rereads_form(events) == len(events) == 1


async def test_publishing_without_leaving_ends_as_usual(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake(monkeypatch)
    calls: list[str] = []
    monkeypatch.setattr(module, "publish_version", _fake_publish(calls))
    state = _publishable(monkeypatch)
    state.set_welcome("Hola, vecino.")
    events = await _run(WhatsAppMenuState.publish_current, state)
    assert _rereads_form(events) == len(events) == 1
    assert calls == [f"publish:{V2}"] and state.just_published and state.banner == ""
    assert state.editing_version_id == V2 and not state.dirty and not state.publishing


def test_not_while_a_text_is_being_written(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch)
    state.suggest_busy = "greeting"
    state.open_upgrade()
    assert state.upgrade_step == ""


@pytest.mark.parametrize("when", ["read", "write"])
async def test_an_unexpected_error_never_locks_the_dialog(
    monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    def broken() -> None:
        raise RuntimeError("boom")

    _fake(monkeypatch)
    _during(monkeypatch, when, broken)
    state = _state(monkeypatch)
    _to_review(state)
    await _save(state)
    assert not state.saving and state.upgrade_error == vm.FAILED
    state.set_upgrade_open(False)
    assert state.upgrade_step == ""


async def test_a_plan_that_fails_leaves_nothing_saving(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch)
    _to_review(state)

    def broken(*a: Any, **k: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(vm, "make_plan", broken)
    with pytest.raises(RuntimeError):
        await _save(state)
    assert not state.saving


async def test_a_retry_finds_the_version_it_already_wrote(monkeypatch: pytest.MonkeyPatch) -> None:
    saved = _fake(monkeypatch)
    state = _state(monkeypatch)
    _to_review(state)
    write = module.save_version

    def written_but_not_read_back(*args: Any, **kw: Any) -> MenuDetail:
        write(*args, **kw)
        raise OperationalError("x", {}, Exception())

    monkeypatch.setattr(module, "save_version", written_but_not_read_back)
    await _save(state)
    assert state.upgrade_error == vm.FAILED and len(saved) == 1

    ours = _detail(MenuDefinition.model_validate(saved[0]), V2, V1)
    monkeypatch.setattr(upgrade_module, "menu_detail", lambda *a: ours)
    await _save(state)
    assert len(saved) == 1 and not state.saving and not state.dirty
    assert state.editing_version_id == V2 and state._valid_payload == saved[0]
    assert state.banner == vm.SAVED.format(n="2") and state.upgrade_step == ""
    assert state.seen_version == 2


def test_going_back_keeps_the_other_name(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch)
    _to_review(state)
    state.set_upgrade_rename(True)
    state.upgrade_back()
    state.upgrade_next()
    assert state.upgrade_rename
    state.upgrade_back()
    state.set_upgrade_mode(vm.MODE_REPLACE)  # there the name is not proposed
    state.upgrade_next()
    assert not state.upgrade_rename


# --- the words ------------------------------------------------------------------------------


def test_the_owner_never_reads_our_words() -> None:
    texts = [v for k, v in vars(vm).items() if k.isupper() and isinstance(v, str)]
    texts += [*vm.TITLES.values(), *vm.HELP.values()]
    for text in texts:
        assert not re.search(r"\b(nodo|flow|borrador|json|puerta)\b", text, re.I), text


def test_the_dialog_and_the_offer_are_on_the_screen() -> None:
    from . import whatsapp_tab_menu

    rendered = str(whatsapp_tab_menu.menu_tab())
    for name in ("offers_order_form", "upgrade_step", "save_upgrade", "set_upgrade_rename"):
        assert name in rendered, name


async def test_a_save_that_lands_between_the_read_and_the_write_is_not_overwritten(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake(monkeypatch)
    state = _state(monkeypatch)
    _to_review(state)
    newer = str(uuid4())
    reads = iter([_detail(_menu(), V1), _detail(_menu(), newer, V1)])
    monkeypatch.setattr(upgrade_module, "menu_detail", lambda *a: next(reads))

    def conflict(*a: Any, **k: Any) -> MenuDetail:
        raise MenuVersionConflict(2)

    monkeypatch.setattr(module, "save_version", conflict)
    await _save(state)
    assert not state.saving and state.upgrade_step == "" and state.conflict_latest == 0
    assert state.editing_version_id == newer and state.banner == vm.CHANGED_ELSEWHERE


async def test_a_version_that_lands_after_ours_does_not_count_as_seen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake(monkeypatch)
    state = _state(monkeypatch)
    _to_review(state)
    write = module.save_version

    def then_somebody_else(*args: Any, **kw: Any) -> MenuDetail:
        ours = write(*args, **kw)
        read = _detail(ours.latest, str(uuid4()), V2, V1)
        return dataclasses.replace(read, saved_id=V2, saved_version=2)

    monkeypatch.setattr(module, "save_version", then_somebody_else)
    await _save(state)
    assert state.editing_version_id == V2 and state.seen_version == 2
    assert state.banner == vm.SAVED.format(n="2")


@pytest.mark.parametrize("author", [None, AiSource("claude-sonnet-5-6", "v1")])
async def test_the_version_of_the_assistant_keeps_the_author_of_the_menu(
    monkeypatch: pytest.MonkeyPatch, author: AiSource | None
) -> None:
    """m-25434965: the plan starts from the version on screen, whose AI change is still in it."""
    state = _state(monkeypatch)
    detail = replace(_detail(_menu(), V1), ai={V1: author} if author else {})
    state._show_detail(detail, load_form=True)
    _fake(monkeypatch)
    write, stored = module.save_version, []

    def save(*args: Any, **told: Any) -> MenuDetail:
        stored.append(told["ai"])
        return write(*args, **told)

    monkeypatch.setattr(module, "save_version", save)
    _to_review(state)
    await _save(state)
    assert stored == [author]
