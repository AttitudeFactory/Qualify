"""m-24842995: publishing the WhatsApp menu is ONE main action. «Publicar en mi WhatsApp»
saves the editor's changes as a new version and publishes it in the same tap (after the
confirmation); «Guardar sin publicar» is the secondary; after publishing the owner sees
«listo» and the next step (the QR). No database, no Graph: the provider calls are faked.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from qualify_api.auth import NotAMember
from qualify_api.tenancy.acting import current_acting_login
from qualify_api.whatsapp.menus import MenuNotFound, MenuVersionConflict
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from sqlalchemy.exc import SQLAlchemyError

from . import whatsapp_menu_state as module
from .whatsapp_menu_provider import MenuDetail, PublishOutcome
from .whatsapp_menu_state import BANNER_ID, CONFLICT_ID, MENUS_HEADING_ID, WhatsAppMenuState
from .whatsapp_menu_vm import (
    NEXT_STEP_QR,
    PUBLISH_BUTTON,
    PUBLISH_CHOOSE_FIRST,
    PUBLISH_CONFIRM,
    PUBLISH_OK,
    PUBLISH_PARTIAL,
    PUBLISHED_BUT_PAUSED,
    RESUME_BUTTON,
    SAVE_ONLY_BUTTON,
    MenuSummaryVM,
    MenuVersionVM,
    can_publish,
    publish_confirm_lines,
)
from .whatsapp_state import WhatsAppState

TENANT = uuid4()
CONNECTION = str(uuid4())
MENU_ID = str(uuid4())
V1, V2 = str(uuid4()), str(uuid4())
LOGIN = uuid4()


class _Proxy:
    """Reflex's StateProxy in a test: `async with self` is a no-op lock."""

    def __init__(self, state: WhatsAppMenuState) -> None:
        object.__setattr__(self, "_state", state)

    async def __aenter__(self) -> _Proxy:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def __getattr__(self, name: str) -> object:
        return getattr(self._state, name)

    def __setattr__(self, name: str, value: object) -> None:
        setattr(self._state, name, value)


def _summary(*, published: bool) -> MenuSummaryVM:
    return MenuSummaryVM(
        menu_id=MENU_ID,
        name="Menú principal",
        published_label="Publicado: v2" if published else "Sin publicar",
        is_published=published,
        is_paused=False,
        status_label="Activo en tu WhatsApp" if published else "Sin publicar",
        status_tone="ok" if published else "neutral",
        updated_at="hoy",
    )


def _version(version_id: str, n: int, *, live: bool = False) -> MenuVersionVM:
    return MenuVersionVM(
        version_id=version_id,
        label=f"Versión {n}",
        created_at="hoy",
        published_at="hoy" if live else "",
        is_live=live,
    )


def _detail(versions: list[MenuVersionVM], *, published: bool) -> MenuDetail:
    payload = BIANKI_DEMO_MENU.model_dump(mode="json")
    return MenuDetail(
        summary=_summary(published=published),
        versions=versions,
        latest=BIANKI_DEMO_MENU,
        payloads={v.version_id: payload for v in versions},
        saved_id=versions[0].version_id,
        saved_version=int(versions[0].label.split()[-1]),
    )


def _state(monkeypatch: pytest.MonkeyPatch) -> WhatsAppMenuState:
    async def session(self: object) -> tuple[str, UUID | None, str]:
        return str(TENANT), TENANT, "duena@example.com"

    async def login(self: object) -> str:
        return str(LOGIN)

    async def connection_id(self: object) -> str:
        return CONNECTION

    monkeypatch.setattr(WhatsAppMenuState, "_session", session)
    monkeypatch.setattr(WhatsAppMenuState, "_connection_id", connection_id)
    monkeypatch.setattr(WhatsAppMenuState, "_login", login)
    monkeypatch.setattr(module, "user_id_for", lambda *a: None)
    state = WhatsAppMenuState()
    state._scope = {
        "phone_row_id": str(uuid4()),
        "brand_id": "",
        "brand_name": "Bianki",
        "tenant_id": str(TENANT),
    }
    state.menus = [_summary(published=False)]
    state._show_detail(_detail([_version(V1, 1)], published=False), load_form=True)
    return state


def _fake_publish(calls: list[str], *, tone: str = "ok", auth_error: bool = False) -> object:
    async def publish(
        tenant_id: UUID,
        connection_id: UUID,
        scope: object,
        menu_id: UUID,
        version_id: UUID,
        **kw: object,
    ) -> PublishOutcome:
        calls.append(f"publish:{version_id}")
        versions = [_version(str(version_id), 2, live=True), _version(V1, 1)]
        return PublishOutcome(
            detail=_detail(versions, published=True),
            notice=PUBLISH_OK if tone == "ok" else PUBLISH_PARTIAL,
            tone=tone,
            graph_ok=tone == "ok",
            auth_error=auth_error,
        )

    return publish


def _fake_save(calls: list[str]) -> object:
    def save(
        tenant_id: UUID, scope: object, menu_id: UUID, payload: dict, **_: object
    ) -> MenuDetail:
        calls.append("save")
        return _detail([_version(V2, 2), _version(V1, 1)], published=False)

    return save


async def _run(handler: object, state: WhatsAppMenuState) -> list[object]:
    return [event async for event in handler.fn(_Proxy(state))]  # type: ignore[attr-defined]


# --- the rule -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"dirty": True, "editing_version_id": ""}, True),  # changes → saved, then published
        ({"dirty": False, "editing_version_id": V1}, True),  # the saved version on screen
        ({"dirty": False, "editing_version_id": ""}, False),  # nothing to publish yet
        ({"dirty": True, "editing_version_id": V1, "error_count": 2}, False),
        ({"dirty": True, "editing_version_id": V1, "busy": True}, False),
        ({"dirty": True, "editing_version_id": V1, "has_menu": False}, False),
    ],
)
def test_can_publish(kwargs: dict, expected: bool) -> None:
    args = {"has_menu": True, "error_count": 0, "busy": False, **kwargs}
    assert can_publish(**args) is expected


# --- one tap: save + publish --------------------------------------------------------------


async def test_publicar_saves_the_changes_and_publishes_the_new_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    calls: list[str] = []
    monkeypatch.setattr(module, "save_version", _fake_save(calls))
    monkeypatch.setattr(module, "publish_version", _fake_publish(calls))
    state.set_welcome("¡Hola! Bienvenido a Bianki.")
    assert state.dirty and state.can_publish

    await _run(WhatsAppMenuState.publish_current, state)

    # the edited version is the one that goes live — never the older saved one
    assert calls == ["save", f"publish:{V2}"]
    assert not state.dirty and not state.saving and not state.publishing
    assert state.editing_version_id == V2
    assert state.menu.is_published
    # «listo» + the QR next step, where the owner tapped; no duplicate banner up top
    assert state.just_published and state.banner == ""


async def test_publicar_without_changes_publishes_the_version_on_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    calls: list[str] = []
    monkeypatch.setattr(module, "save_version", _fake_save(calls))
    monkeypatch.setattr(module, "publish_version", _fake_publish(calls))
    assert not state.dirty and state.editing_version_id == V1

    await _run(WhatsAppMenuState.publish_current, state)

    assert calls == [f"publish:{V1}"]
    assert state.just_published


async def test_the_editor_publishes_its_newest_version_the_card_publishes_older_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """m-24955645: «Ver versiones anteriores» is gone — the editor always starts from the
    newest saved version (the draft), and going back to an older one is the card's
    «Versión» + «Publicar esta versión» (`test_whatsapp_menu_cards.py`)."""
    state = _state(monkeypatch)
    state._show_detail(_detail([_version(V2, 2), _version(V1, 1)], published=False), load_form=True)
    assert state.editing_version_id == V2
    assert not hasattr(WhatsAppMenuState, "open_version")
    calls: list[str] = []
    monkeypatch.setattr(module, "publish_version", _fake_publish(calls))

    await _run(WhatsAppMenuState.publish_current, state)

    assert calls == [f"publish:{V2}"]


async def test_a_failed_save_publishes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import OperationalError

    state = _state(monkeypatch)
    calls: list[str] = []

    def broken_save(*a: object, **kw: object) -> MenuDetail:
        raise OperationalError("insert", {}, Exception("down"))

    monkeypatch.setattr(module, "save_version", broken_save)
    monkeypatch.setattr(module, "publish_version", _fake_publish(calls))
    state.set_welcome("¡Hola!")

    await _run(WhatsAppMenuState.publish_current, state)

    assert calls == []
    assert state.dirty  # the owner's edits are still there to retry
    assert not state.saving and not state.publishing and not state.just_published
    assert state.banner_tone == "error" and "Vuelve a intentarlo" in state.banner


async def test_a_partial_failure_shows_only_its_banner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    calls: list[str] = []
    monkeypatch.setattr(module, "publish_version", _fake_publish(calls, tone="warn"))

    await _run(WhatsAppMenuState.publish_current, state)

    assert state.banner_tone == "warn" and state.banner.startswith(PUBLISH_PARTIAL)
    assert not state.just_published  # no green «Listo» next to what has to be fixed


async def test_an_auth_error_asks_to_reconnect_instead_of_the_qr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    calls: list[str] = []
    monkeypatch.setattr(
        module, "publish_version", _fake_publish(calls, tone="error", auth_error=True)
    )

    events = await _run(WhatsAppMenuState.publish_current, state)

    assert not state.just_published and state.banner_tone == "error"
    assert events == [WhatsAppState.load_numbers]


async def test_guardar_sin_publicar_saves_only_and_says_how_to_publish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    calls: list[str] = []
    monkeypatch.setattr(module, "save_version", _fake_save(calls))
    monkeypatch.setattr(module, "publish_version", _fake_publish(calls))
    state.set_welcome("¡Hola!")

    await _run_plain(WhatsAppMenuState.save_current_version, state)

    assert calls == ["save"]
    assert state.editing_version_id == V2 and not state.dirty
    assert "sin publicar" in state.banner and PUBLISH_BUTTON in state.banner
    assert not state.just_published


async def _run_plain(handler: object, state: WhatsAppMenuState) -> None:
    await _run(handler, state)


def test_an_edit_after_publishing_hides_the_next_step(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch)
    state.just_published = True
    state.set_welcome("Otra bienvenida")
    assert not state.just_published
    state.just_published = True
    state.dismiss_next_step()
    assert not state.just_published


# --- the copy (guide N13: assisted, never autonomous) ------------------------------------


def test_the_copy_says_the_owner_wrote_the_menu_and_takes_the_chat() -> None:
    assert PUBLISH_BUTTON == "Publicar en mi WhatsApp"
    assert SAVE_ONLY_BUTTON == "Guardar sin publicar"
    assert PUBLISH_CONFIRM == (
        "Al publicar, tu menú de bienvenida queda activo en WhatsApp con los mensajes que tú "
        "escribiste, nada más. Puedes atender tú cualquier chat desde Chats."
    )
    assert NEXT_STEP_QR == "Haz que te escriban: crea tu código QR para tu local o tus redes"
    source = (Path(__file__).parent / "whatsapp_tab_menu.py").read_text()
    state_source = (Path(__file__).parent / "whatsapp_menu_state.py").read_text()
    # m-25017861 (decision vi): nothing says the menu or WhatsApp answers by itself.
    assert "le muestra al cliente lo que tú escribiste" in source
    for text in (source, state_source):
        assert "responde solo" not in text and "Qualify responde" not in text
        assert "Tu WhatsApp responde" not in text and "ya responde" not in text
    # The editor has one publish path; «Publicar esta versión» is the VM's, shown only
    # for a published version that customers do not get (m-24955645, m-25142807).
    assert "Publicar esta versión" not in source


def test_the_tab_renders_the_single_publish_bar() -> None:
    from . import whatsapp_tab_menu

    rendered = str(whatsapp_tab_menu.menu_tab().render())

    def present(text: str) -> bool:
        escaped = json.dumps(text)[1:-1].replace("\\", "\\\\")
        return text in rendered or escaped in rendered

    for text in (
        PUBLISH_BUTTON,
        SAVE_ONLY_BUTTON,
        "Probar el menú",
        NEXT_STEP_QR,
        "Crear mi código QR",
        whatsapp_tab_menu.PREVIEW_ELEMENT_ID,
    ):
        assert present(text), text


# --- the confirmation, case by case -------------------------------------------------------


def test_confirm_lines_when_there_are_changes() -> None:
    assert publish_confirm_lines(
        dirty=True, version=_version(V1, 1, live=True), other_published_menu=""
    ) == ["Primero guardamos tus cambios como una versión nueva."]


def test_confirm_lines_for_an_older_version_and_for_the_live_one() -> None:
    older = MenuVersionVM(V1, "Versión 1", "ayer", "ayer", is_live=False)
    assert publish_confirm_lines(dirty=False, version=older, other_published_menu="") == [
        "Vuelve a estar activa la versión 1 de tu menú."
    ]
    never = _version(V2, 4)
    assert publish_confirm_lines(dirty=False, version=never, other_published_menu="") == [
        "Queda activa la versión 4 de tu menú."
    ]
    live = _version(V2, 2, live=True)
    assert publish_confirm_lines(dirty=False, version=live, other_published_menu="") == [
        "Este menú ya está activo. Volvemos a enviar a WhatsApp la bienvenida, las "
        "preguntas iniciales y los comandos."
    ]


def test_confirm_lines_name_the_menu_it_replaces_only_when_there_is_one() -> None:
    lines = publish_confirm_lines(dirty=True, version=None, other_published_menu="Almuerzos")
    assert lines[-1] == "Tu menú «Almuerzos» deja de estar activo y este toma su lugar."
    assert all(
        "deja de estar activo" not in line
        for line in publish_confirm_lines(dirty=True, version=None, other_published_menu="")
    )


def test_the_state_feeds_the_confirmation_from_the_number_s_menus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    other = MenuSummaryVM(
        menu_id=str(uuid4()),
        name="Almuerzos",
        published_label="Publicado: versión 3",
        is_published=True,
        is_paused=False,
        status_label="Activo en tu WhatsApp",
        status_tone="ok",
        updated_at="hoy",
    )
    state.menus = [*state.menus, other]
    assert state.publish_confirm_lines == [
        "Queda activa la versión 1 de tu menú.",
        "Tu menú «Almuerzos» deja de estar activo y este toma su lugar.",
    ]


# --- publishing a paused menu (the pause stays: «listo» would be false) -------------------


def _paused(detail: MenuDetail, *, paused: bool = True) -> MenuDetail:
    return dataclasses.replace(
        detail,
        summary=dataclasses.replace(
            detail.summary,
            is_paused=paused,
            status_label="En pausa" if paused else "Activo en tu WhatsApp",
            status_tone="warn" if paused else "ok",
        ),
    )


async def test_publishing_a_paused_menu_offers_to_resume_instead_of_listo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    calls: list[str] = []
    clean = _fake_publish(calls)

    async def publish_paused(*args: object, **kw: object) -> PublishOutcome:
        outcome = await clean(*args, **kw)  # type: ignore[operator]
        return dataclasses.replace(outcome, detail=_paused(outcome.detail))

    monkeypatch.setattr(module, "publish_version", publish_paused)

    await _run(WhatsAppMenuState.publish_current, state)

    # the toolbar shows the paused box (view: just_published & menu.is_paused)
    assert state.just_published and state.menu.is_paused

    # «Reanudar el menú» is the existing pause handler; once resumed, the «listo» + QR
    # step is true and takes its place
    resumed = []

    def set_paused(tenant_id: UUID, scope: object, menu_id: UUID, paused: bool) -> MenuDetail:
        resumed.append(paused)
        return _paused(_detail([_version(V1, 1, live=True)], published=True), paused=paused)

    monkeypatch.setattr(module, "set_paused", set_paused)
    await WhatsAppMenuState.toggle_pause.fn(_Proxy(state), False)
    assert resumed == [False]
    assert state.just_published and not state.menu.is_paused


def test_the_confirmation_warns_when_the_menu_is_paused(monkeypatch: pytest.MonkeyPatch) -> None:
    paused_line = (
        "Tu menú está en pausa: después de publicar, toca «Reanudar el menú» para que vuelva "
        "a estar activo."
    )
    live = _version(V1, 1, live=True)
    assert publish_confirm_lines(
        dirty=False, version=live, other_published_menu="", paused=True
    ) == [paused_line]  # never «ya está activo» for a paused menu
    assert paused_line not in publish_confirm_lines(
        dirty=False, version=live, other_published_menu=""
    )
    state = _state(monkeypatch)
    state.menu = dataclasses.replace(state.menu, is_paused=True)
    assert state.publish_confirm_lines[-1] == paused_line


def test_the_paused_box_and_its_resume_button_render() -> None:
    from . import whatsapp_tab_menu

    rendered = str(whatsapp_tab_menu.menu_tab().render())
    for text in (PUBLISHED_BUT_PAUSED, RESUME_BUTTON):
        escaped = json.dumps(text)[1:-1].replace("\\", "\\\\")
        assert text in rendered or escaped in rendered, text
    assert PUBLISHED_BUT_PAUSED == (
        "Publicamos el menú, pero está en pausa: no estará activo hasta que lo reanudes."
    )


# --- saved somewhere else (m-25434820) ----------------------------------------------------


def _conflicting_save(expected_seen: list[int], *, latest: int = 2) -> object:
    def save(
        tenant_id: UUID,
        scope: object,
        menu_id: UUID,
        payload: dict,
        *,
        expected_latest: int,
        ai: object = None,
        draft_revision: int | None = None,
    ) -> MenuDetail:
        expected_seen.append(expected_latest)
        if expected_latest < latest:
            raise MenuVersionConflict(latest)
        return _detail([_version(V2, latest + 1), _version(V1, 1)], published=False)

    return save


@pytest.mark.parametrize("handler", ["save_current_version", "publish_current"])
async def test_a_menu_saved_elsewhere_stops_until_the_owner_chooses(
    monkeypatch: pytest.MonkeyPatch, handler: str
) -> None:
    state = _state(monkeypatch)
    calls: list[str] = []
    seen: list[int] = []
    monkeypatch.setattr(module, "save_version", _conflicting_save(seen))
    monkeypatch.setattr(module, "publish_version", _fake_publish(calls))
    state.set_welcome("Lo mío")

    state.open_answer_panel(0)
    events = await _run(getattr(WhatsAppMenuState, handler), state)
    # the notice takes the focus, and nothing covers it
    assert CONFLICT_ID in str(events[0]) and state.answer_open == -1

    assert state.conflict_latest == 2 and state.dirty and state.welcome == "Lo mío"
    assert not state.can_save and not state.can_publish
    assert not state.saving and not state.publishing
    assert state.publish_block_reason == PUBLISH_CHOOSE_FIRST
    # every exit that saves first: nothing saved or opened, the owner is taken to the choice
    monkeypatch.setattr(module, "picker_target", lambda *a: (MENU_ID, V1))
    for exit_name in (
        "save_current_version",
        "save_and_open_catalog",
        "save_and_open_payments",
        "save_and_open_group",
        "save_and_open_order",
        "save_and_open_brand",
        "save_and_switch",
    ):
        state.answer_open = 0
        state.publish_confirm_open = True
        state.switch_to = "otro"
        events = await _run(getattr(WhatsAppMenuState, exit_name), state)
        assert [CONFLICT_ID in str(e) for e in events] == [True], exit_name
        assert state.answer_open == -1 and not state.publish_confirm_open
    assert seen == [1] and calls == []

    events = await _run(WhatsAppMenuState.keep_mine, state)
    assert BANNER_ID in str(events[0]) and MENUS_HEADING_ID in str(events[0])

    # compared against the version the notice was about, saved, and never published
    assert seen == [1, 2] and calls == []
    assert state.conflict_latest == 0 and not state.dirty and state.seen_version == 3


async def test_usar_lo_que_se_guardo_drops_the_typing(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch)
    monkeypatch.setattr(module, "save_version", _conflicting_save([]))
    theirs = _detail([_version(V2, 2), _version(V1, 1)], published=False)
    monkeypatch.setattr(module, "menu_detail", lambda *a: theirs)
    state.set_welcome("Lo mío")
    await _run(WhatsAppMenuState.save_current_version, state)

    events = await _run(WhatsAppMenuState.use_theirs, state)

    assert BANNER_ID in str(events[0]) and MENUS_HEADING_ID in str(events[0])
    assert state.banner == "Listo. Ahora ves la versión 2, la que se guardó."
    assert state.banner_tone == "ok"
    assert state.conflict_latest == 0 and not state.dirty and state.welcome != "Lo mío"
    assert state.editing_version_id == V2 and state.seen_version == 2


async def test_opening_an_older_version_is_not_a_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    state._show_detail(_detail([_version(V2, 2), _version(V1, 1)], published=False), load_form=True)
    seen: list[int] = []
    monkeypatch.setattr(module, "save_version", _conflicting_save(seen))
    assert state._open_version(V1)
    state.set_welcome("Vuelvo a la primera")

    await _run(WhatsAppMenuState.save_current_version, state)

    assert seen == [2] and state.conflict_latest == 0 and not state.dirty


async def test_a_save_that_lands_after_ours_is_never_published(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    theirs, calls, seen = str(uuid4()), [], []

    def save(*a: object, **_: object) -> MenuDetail:
        read = _detail([_version(theirs, 3), _version(V2, 2)], published=False)
        return dataclasses.replace(read, saved_id=V2, saved_version=2)

    monkeypatch.setattr(module, "save_version", save)
    monkeypatch.setattr(module, "publish_version", _fake_publish(calls))
    state.set_welcome("Lo mío")
    await _run(WhatsAppMenuState.publish_current, state)

    assert calls == [f"publish:{V2}"]
    assert state.editing_version_id == V2 and state.seen_version == 2
    monkeypatch.setattr(module, "save_version", _conflicting_save(seen, latest=3))
    state.set_welcome("Otro cambio")
    await _run(WhatsAppMenuState.save_current_version, state)
    assert seen == [2] and state.conflict_latest == 3


@pytest.mark.parametrize(
    ("failure", "banner"),
    [(SQLAlchemyError(), module._CANT_OPEN), (MenuNotFound(), ""), (None, module._NO_SESSION)],
)
async def test_usar_lo_que_se_guardo_that_fails_says_which_way(
    monkeypatch: pytest.MonkeyPatch, failure: Exception | None, banner: str
) -> None:
    state = _state(monkeypatch)
    monkeypatch.setattr(module, "save_version", _conflicting_save([]))
    state.set_welcome("Lo mío")
    await _run(WhatsAppMenuState.save_current_version, state)

    def detail(*a: object) -> MenuDetail:
        raise failure

    async def no_session(self: object) -> tuple[str, None, str]:
        return "", None, ""

    monkeypatch.setattr(module, "menu_detail", detail)
    if failure is None:
        monkeypatch.setattr(WhatsAppMenuState, "_session", no_session)
    events = await _run(WhatsAppMenuState.use_theirs, state)

    # what is typed and the choice stay
    assert state.welcome == "Lo mío" and state.dirty and state.conflict_latest == 2
    assert state.banner == banner and not state.opening
    if isinstance(failure, MenuNotFound):  # said, and the list is really read again
        assert module._MENU_GONE in str(events[0].args) and "reload" in str(events[1])
    else:  # the focus goes to what it says
        assert [BANNER_ID in str(e) for e in events] == [True]


def test_the_conflict_notice_takes_the_focus_back_from_what_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«⋯» and the dialogs return the focus to their trigger after closing."""
    script = str(_state(monkeypatch)._show_conflict())
    assert CONFLICT_ID in script and "[role=dialog]" in script and "[role=menu]" in script
    assert "!el.contains(document.activeElement)" in script
    assert "setTimeout(wait,50);})();" in script  # the second try, once Radix let go


async def test_a_menu_that_left_the_list_takes_its_pending_choice_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch)
    state.conflict_latest, state.seen_version = 2, 1
    scope = SimpleNamespace(phone_row_id=uuid4(), brand_id=None, brand_name="", business_name="")
    for name, value in (
        ("number_scope", scope),
        ("menu_overview", ([], [])),
        ("preview_catalog", []),
        ("_notice_show_for", False),
        ("_payment_options", []),
        ("has_order_flow", False),
        ("list_order_forms", []),
        ("live_form_notice", None),
        ("business_currency", "COP"),
    ):
        if hasattr(module, name):
            monkeypatch.setattr(module, name, lambda *a, _v=value: _v)
    monkeypatch.setattr(module.inbox_provider, "tenant_zone", lambda *a: None)

    await _run(WhatsAppMenuState.reload, state)

    assert not state.has_menu and state.conflict_latest == 0 and state.seen_version == 0


async def test_a_new_menu_waits_for_the_pending_choice(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(monkeypatch)
    monkeypatch.setattr(module, "create_menu", lambda *a, **k: pytest.fail("created"))
    state.set_welcome("Lo mío")
    state.conflict_latest = 2
    state.set_new_open(True)
    state.set_new_name("Otro")

    events = await _run(WhatsAppMenuState.create_new_menu, state)

    assert [CONFLICT_ID in str(e) for e in events] == [True] and not state.new_open
    assert state.welcome == "Lo mío" and state.dirty and state.conflict_latest == 2


@pytest.mark.parametrize(
    ("failure", "banner"),
    [(MenuNotFound(), module._MENU_GONE_UNSAVED), (SQLAlchemyError(), module._SAVE_FAILED)],
)
async def test_quedarme_con_lo_mio_that_cannot_write_keeps_the_draft(
    monkeypatch: pytest.MonkeyPatch, failure: Exception, banner: str
) -> None:
    state = _state(monkeypatch)

    def save(*a: object, **_: object) -> MenuDetail:
        raise failure

    monkeypatch.setattr(module, "save_version", save)
    state.set_welcome("Lo mío")
    state.conflict_latest = 2

    await _run(WhatsAppMenuState.keep_mine, state)

    assert state.banner == banner
    assert state.welcome == "Lo mío" and state.dirty and not state.saving


# --- m-25435800: publishing runs with the session's login marked as acting ----------


@pytest.mark.parametrize("left", [False, True])
async def test_publicar_marks_the_login_and_shows_the_refusal(
    monkeypatch: pytest.MonkeyPatch, left: bool
) -> None:
    state = _state(monkeypatch)
    acting: list[UUID | None] = []

    async def refuse(*_: object, **__: object) -> None:
        acting.append(current_acting_login())
        if left:
            state._editor_mark += 1  # another menu took the editor meanwhile
        raise NotAMember()

    monkeypatch.setattr(module, "publish_version", refuse)
    events = await _run(WhatsAppMenuState.publish_current, state)

    assert acting == [LOGIN]
    assert not state.publishing and not state.saving and not state.just_published
    if left:
        assert len(events) == 1 and NotAMember.message in str(events[0])
    else:
        assert events == []
        assert state.banner == NotAMember.message and state.banner_tone == "error"
