"""The menu editor once it saves by itself and «Guardar sin publicar» is gone: «Descartar cambios»,
publishing, and the assistants that used to ask for saving first. The saver has its own tests
(`test_whatsapp_menu_autosave.py`), and so has what stays with the switch off."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from qualify_api.whatsapp.menus.edit import AiSource
from sqlalchemy.exc import OperationalError

from . import whatsapp_menu_ask_vm as ask
from . import whatsapp_menu_autosave_state as autosave
from . import whatsapp_menu_draft_vm as vm
from . import whatsapp_menu_propose_state as propose_state
from . import whatsapp_menu_propose_vm as propose
from . import whatsapp_menu_state as module
from . import whatsapp_menu_upgrade_state as upgrade_state
from . import whatsapp_menu_upgrade_vm as upgrade
from . import whatsapp_menu_vm as menu_vm
from .test_whatsapp_menu_autosave import (  # noqa: F401 — fixtures
    MENU,
    V1,
    V2,
    V3,
    _do,
    _form,
    _open,
    _Store,
    _stored,
    _welcome,
    published,
    started,
    state,
    store,
)
from .test_whatsapp_menu_publish import _Proxy, _run, _version
from .whatsapp_menu_route import CONNECT_NEEDS_STEP_ALONE
from .whatsapp_menu_state import WhatsAppMenuState as S
from .whatsapp_menu_vm import validate_form

AI = AiSource("modelo", "instruccion-1")


@pytest.fixture(autouse=True)
def _read(monkeypatch: pytest.MonkeyPatch, store: _Store) -> None:  # noqa: F811
    for part in (propose_state, upgrade_state):
        monkeypatch.setattr(part, "menu_detail", store.detail)


def _payload(welcome: str) -> dict[str, Any]:
    made = validate_form(_form(welcome)).definition
    assert made is not None
    return made.model_dump(mode="json")


def _publish_first(state: S, store: _Store) -> None:  # noqa: F811
    store.versions = [_version(V1, 1, live=True)]
    store.payloads = {V1: _payload("Publicada")}
    _open(state, store)


def _newer_unpublished(state: S, store: _Store) -> None:  # noqa: F811
    _publish_first(state, store)
    store.add_version(V2, _payload("Sin publicar"))
    _open(state, store)


# --- where it goes back to --------------------------------------------------------------------


def test_it_goes_back_to_what_customers_have_or_the_newest_published_or_saved() -> None:
    live, sent = _version(V1, 1, live=True), replace(_version(V2, 2, live=True), is_live=False)
    newest = _version(V3, 3)
    assert vm.back_to([newest, sent, live], published=True, paused=False) == (V1, vm.BACK_LIVE)
    assert vm.back_to([newest, live], published=True, paused=True) == (V1, vm.BACK_PUBLISHED)
    # Another menu answers now.
    assert vm.back_to([newest, sent, live], published=False, paused=False) == (
        V2,
        vm.BACK_PUBLISHED,
    )
    assert vm.back_to([newest], published=False, paused=False) == (V3, vm.BACK_SAVED)
    assert vm.back_to([], published=False, paused=False) == ("", "")


def test_it_says_what_is_lost_and_is_off_with_nothing_to_discard(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    assert state.discard_offered and not state.can_discard
    assert state.discard_text == "Tu menú volverá a la versión 1, la última que se guardó."
    state.set_discard_confirm_open(True)
    assert not state.discard_confirm_open

    _publish_first(state, store)
    assert not state.can_discard and not state.differs_from_live
    state.set_welcome("Mía")
    assert state.can_discard and state.differs_from_live
    assert state.discard_text == "Tu menú volverá a como lo ven tus clientes hoy."
    state.set_discard_confirm_open(True)
    assert state.discard_confirm_open
    state.set_welcome("Publicada")  # written back by hand
    assert not state.can_discard and not state.differs_from_live


def test_an_older_version_only_looked_at_has_nothing_to_discard(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    store.payloads = {V1: _payload("Uno")}
    store.add_version(V2, _payload("Dos"))
    store.add_version(V3, _payload("Tres"))
    _open(state, store)
    assert state._open_version(V1) and not state.can_discard
    state.set_welcome("Otra")
    assert state.can_discard


# --- «Descartar cambios» ------------------------------------------------------------------------


async def test_discarding_goes_back_to_what_customers_have(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    _publish_first(state, store)
    state.set_welcome("Mía")
    await _do(S.autosave, state)
    await _run(S.discard_changes, state)
    assert (state.welcome, state.dirty, _welcome(store)) == ("Publicada", False, None)
    assert state.banner == "Listo. Tu menú volvió a como lo ven tus clientes hoy."
    assert (state.save_text, state.unkept, state.opening) == ("", False, False)
    assert not state.can_discard and store.latest == 1

    state.set_welcome("Después")
    state.undo_change()
    assert state.welcome == "Publicada"
    state.undo_change()
    assert state.welcome == "Mía" and state.dirty
    await _do(S.autosave, state)
    assert _welcome(store) == "Mía"


async def test_discarding_something_to_fix(state: S, store: _Store) -> None:  # noqa: F811
    _publish_first(state, store)
    state.set_start_node("no-existe")  # not stored yet
    assert state.error_count and state.can_discard
    await _run(S.discard_changes, state)
    assert state.error_count == 0 and not state.dirty and store.drafts[MENU].form is None


async def test_with_a_newer_version_the_draft_keeps_a_copy_of_the_published_one(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    """Otherwise the menu would open in the newest one, as if nothing had been discarded."""
    _newer_unpublished(state, store)
    assert state.can_discard and not state.dirty
    await _run(S.discard_changes, state)
    assert (state.welcome, _welcome(store)) == ("Publicada", "Publicada")
    assert (state.save_text, state.differs_from_live, state.can_discard) == ("", False, False)
    _open(state, store)
    assert (state.welcome, state.save_text, state.can_discard) == ("Publicada", "", False)


async def test_the_ai_source_goes_with_the_version_and_comes_back_with_undo(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    _publish_first(state, store)
    state.set_welcome("Con IA")
    state._ai_source = AI
    await _run(S.discard_changes, state)
    assert state._ai_source is None
    state.undo_change()
    assert state._ai_source == AI


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("theirs", ["draft", "version"])
async def test_discarding_never_erases_what_another_tab_saved(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
    theirs: str,
    typed: bool,
) -> None:
    _publish_first(state, store)
    state.set_welcome("Mía")
    await _do(S.autosave, state)
    if typed:
        state.set_welcome("Mía otra vez")
    if theirs == "draft":
        store.put(_stored(_form("Suya")))
    else:
        store.drafts[MENU] = replace(store.drafts[MENU], revision=2, form=None)
        store.add_version(V3, _payload("Suya"))
    await _run(S.discard_changes, state)
    if typed:  # the card asks, as for any other save
        assert state.conflict_latest and state.welcome == "Mía otra vez"
    else:
        assert (state.welcome, state.banner) == ("Suya", vm.DISCARD_STALE)
    assert _welcome(store) == ("Suya" if theirs == "draft" else None)
    assert not state.opening


async def test_a_version_from_another_tab_without_a_draft_is_shown(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    _newer_unpublished(state, store)
    store.add_version(V3, _payload("Suya"))
    await _run(S.discard_changes, state)
    assert (state.welcome, state.banner) == ("Suya", vm.DISCARD_STALE)
    assert store.writes == []


async def test_a_save_from_another_tab_just_after_the_read_asks(
    monkeypatch: pytest.MonkeyPatch,
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    _publish_first(state, store)
    state.set_welcome("Mía")
    await _do(S.autosave, state)

    def read(*args: Any) -> Any:
        detail = store.detail(*args)
        store.put(_stored(_form("Suya")))
        return detail

    monkeypatch.setattr(autosave, "menu_detail", read)
    await _run(S.discard_changes, state)
    assert _welcome(store) == "Suya"
    monkeypatch.setattr(autosave, "menu_detail", store.detail)
    await _do(S.check_draft, state)  # started by the write that met it
    assert (state.welcome, state.banner) == ("Suya", vm.NEWER_SHOWN)


async def test_published_elsewhere_after_confirming_discards_nothing(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    _newer_unpublished(state, store)
    newest, first = store.versions
    store.versions = [
        replace(newest, is_live=True, published_at="hoy"),
        replace(first, is_live=False),
    ]
    await _run(S.discard_changes, state)
    assert (state.welcome, state.banner) == ("Sin publicar", vm.DISCARD_STALE)


@pytest.mark.parametrize("fails", ["write", "read"])
async def test_a_discard_that_fails_loses_nothing(
    monkeypatch: pytest.MonkeyPatch,
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
    fails: str,
) -> None:
    _publish_first(state, store)
    state.set_welcome("Mía")
    if fails == "write":
        store.fail = 3
    else:

        def down(*_: Any) -> Any:
            raise OperationalError("", {}, Exception())

        monkeypatch.setattr(autosave, "menu_detail", down)
    await _run(S.discard_changes, state)
    assert (state.welcome, state.dirty) == ("Mía", True)
    assert (state.banner, state.banner_tone) == (vm.DISCARD_FAILED, "error")
    assert state.can_discard


async def test_off_there_is_no_discard(
    monkeypatch: pytest.MonkeyPatch,
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    monkeypatch.setenv(vm.MENU_AUTOSAVE_SWITCH, "off")
    _open(state, store)
    state.set_welcome("Mía")
    await _run(S.discard_changes, state)
    assert state.welcome == "Mía" and not (state.discard_offered or state.can_discard)
    assert state.can_save


# --- publishing, and the draft that cannot be read ------------------------------------------------


async def test_a_publish_that_fails_says_where_the_changes_are(
    monkeypatch: pytest.MonkeyPatch,
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    async def fails(*_: Any, **__: Any) -> Any:
        raise OperationalError("", {}, Exception())

    monkeypatch.setattr(module, "publish_version", fails)
    state.set_welcome("Buenas")
    await _run(S.publish_current, state)
    assert state.banner == module._PUBLISH_FAILED_KEPT.format(n=2)
    assert (store.latest, store.saved[0]) == (2, _payload("Buenas"))
    assert state.welcome == "Buenas" and not state.unkept and state.can_publish
    _open(state, store)  # from any device
    assert state.welcome == "Buenas"
    await _run(S.publish_current, state)
    assert store.latest == 2  # the same version again
    assert state.banner == module._PUBLISH_FAILED


async def test_a_version_that_fails_leaves_the_draft(
    monkeypatch: pytest.MonkeyPatch,
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
    published: list[tuple[str, str]],  # noqa: F811
) -> None:
    def down(*_: Any, **__: Any) -> Any:
        raise OperationalError("", {}, Exception())

    monkeypatch.setattr(module, "save_version", down)
    state.set_welcome("Buenas")
    await _run(S.publish_current, state)
    assert published == [] and _welcome(store) == "Buenas"
    assert (state.banner, state.dirty) == (module._SAVE_FAILED, True)


async def test_over_a_draft_it_cannot_read_there_is_a_button(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    store.put({"nodes": 3})
    before = dict(store.drafts)
    _open(state, store)
    assert not (state.saves_alone or state.discard_offered)
    state.set_start_node("no-existe")
    assert state.save_text == vm.MANUAL_FIX and not state.can_save
    state.undo_change()
    state.set_welcome("Buenas")
    assert state.save_text == vm.MANUAL and state.can_save
    await _run(S.save_current_version, state)
    assert (store.latest, state.save_text, store.drafts) == (2, "", before)


# --- the assistants -------------------------------------------------------------------------------


def _with_proposal(state: S, welcome: str = "De la propuesta") -> None:  # noqa: F811
    state.open_proposal()
    state._proposal = {"key": ["", ""], "payload": _payload(welcome), "form": None, "checks": {}}
    state._show_propose(propose.REVIEW)


async def _replace(state: S) -> None:  # noqa: F811
    async for _event in S.save_proposal.fn(_Proxy(state), True):
        pass


async def test_a_proposal_keeps_what_was_typed_as_a_version(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    state.set_welcome("Mía")
    _with_proposal(state)
    assert state.import_phase == propose.REVIEW
    await _run(S.save_proposal, state)
    assert store.latest == 3 and store.payloads[V2] == _payload("Mía")
    assert (state.welcome, state.dirty, _welcome(store)) == ("De la propuesta", False, None)


async def test_a_proposal_over_something_to_fix_asks(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    state.set_start_node("no-existe")
    _with_proposal(state)
    await _run(S.save_proposal, state)
    assert state.import_phase == propose.UNSAVED and store.latest == 1
    state.propose_back()
    assert state.import_phase == propose.REVIEW and state._proposal
    await _run(S.save_proposal, state)
    await _replace(state)
    assert (store.latest, state.welcome, state.error_count) == (2, "De la propuesta", 0)
    assert not state.dirty and _welcome(store) is None


@pytest.mark.parametrize("over", [False, True])
async def test_a_proposal_meets_another_tab(
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
    over: bool,
) -> None:
    state.set_start_node("no-existe") if over else state.set_welcome("Mía")
    await _do(S.autosave, state)
    _with_proposal(state)
    store.add_version(V3, _payload("Suya"))
    await _run(S.save_proposal, state)
    if over:
        await _replace(state)
    assert state.conflict_latest and state.dirty and store.latest == 2


async def test_the_order_form_goes_over_what_was_typed(
    monkeypatch: pytest.MonkeyPatch,
    state: S,  # noqa: F811
    store: _Store,  # noqa: F811
) -> None:
    state.order_form_ready = True
    state.set_welcome("Mía")
    await _do(S.autosave, state)
    if not state.offers_order_form:
        pytest.skip("the demo menu has nothing to change")
    state.open_upgrade()
    assert state.upgrade_step
    while state.upgrade_step != upgrade.STEP_REVIEW:
        if state.upgrade_step == upgrade.STEP_DOORS and not state.upgrade_picked:
            state.toggle_upgrade_door(0)
        assert state.upgrade_next() is not None
    await _run(S.save_upgrade, state)
    assert store.latest == 2 and "Mía" in str(store.saved[0])
    assert store.saved[0] != _payload("Mía")
    assert not state.dirty and _welcome(store) is None


# --- the texts ------------------------------------------------------------------------------------


def test_nothing_asks_to_save_by_hand(state: S, store: _Store) -> None:  # noqa: F811
    state.set_start_node("no-existe")
    said = [
        state.publish_block_reason,
        *state.map_line,
        *state.publish_confirm_lines,
        menu_vm.PUBLISH_CONFIRM_KEEPS,
        menu_vm.CATALOG_BACK_HINT,
        menu_vm.IMPORT_REVIEW_HELP_ALONE,
        *ask.ALONE.values(),
        ask.HELP_ALONE,
        propose.REPLACE_TEXT,
        propose.REVIEW_HELP_ALONE,
        propose.EDITED_MEANWHILE_ALONE,
        propose.EDIT_KEPT_ALONE,
        upgrade.OFFER_TEXT_ALONE,
        upgrade.NO_DOORS_ALONE,
        upgrade.KEPT_ASIDE_ALONE,
        upgrade.CHANGED_HERE_ALONE,
        CONNECT_NEEDS_STEP_ALONE,
        *vm.conflict_words(vm.OVER_OWN_DRAFT, autosave=True, typed=False),
    ]
    for text in said:
        for asked in ("uárda", "sin guardar", "de guardar", "Para guardar", "Guarda ", "guarda "):
            assert asked not in text, text
    assert state.publish_block_reason.startswith("Para publicar, completa")
    state.undo_change()
    state.set_welcome("Mía")
    assert "guardado" not in " ".join(state.map_line)


def test_a_menu_without_versions_is_not_called_unsaved(state: S) -> None:  # noqa: F811
    state._rebuild_cards()
    labels = str(state.picker)
    assert menu_vm.UNSAVED_OPTION not in labels
