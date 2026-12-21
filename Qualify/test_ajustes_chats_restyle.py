"""«Ajustes de chats» in the new style (m-25249767): the hub's failed read has its own
«Reintentar» (or a single «Iniciar sesión») and is never drawn as «no WhatsApp» or «no
Instagram»; nothing of the WhatsApp number's pages is drawn as known before it was read."""

from __future__ import annotations

import json

import reflex as rx

from .chat_settings_page import _all_chats_rows, _channels, chat_settings_index
from .chat_settings_state import ChatSettingsState
from .chat_settings_vm import LOAD_FAILED, NO_INSTAGRAM, NO_SESSION, NO_WHATSAPP
from .whatsapp_page import _whatsapp_body
from .whatsapp_state import WhatsAppState
from .whatsapp_tab_payments import payments_tab


def _rendered(component: rx.Component) -> str:
    return json.dumps(component.render(), default=str, ensure_ascii=False)


def test_the_hub_retries_and_never_says_no_account_on_a_failed_read() -> None:
    channels = _rendered(_channels())
    assert "Reintentar" in channels and "/login" in channels and "session_lost" in channels
    # the error branch comes before (outside) the «no number» / «no account» lines, whose
    # way out is «Tus redes»
    assert channels.index("Reintentar") < channels.index("/connections")
    assert NO_WHATSAPP and NO_INSTAGRAM
    assert "Volver a intentar" not in _rendered(chat_settings_index())
    assert "Revisa tu conexión" not in LOAD_FAILED and "Reintentar" in LOAD_FAILED


def test_without_a_session_the_hub_shows_only_sign_in() -> None:
    state = ChatSettingsState()
    state.load_error = NO_SESSION
    assert state.session_lost
    state.load_error = LOAD_FAILED
    assert not state.session_lost
    page = _rendered(chat_settings_index())
    # the whole hub (rows, sound, channels) sits in the other branch of `session_lost`
    assert page.index("session_lost") < page.index("Mensajes guardados")


def test_whatsapp_rows_wait_for_the_read() -> None:
    rows = _rendered(_all_chats_rows())
    assert "loaded" in rows and "Formas de pago" in rows
    assert rows.index("loaded") < rows.index("Formas de pago")


def test_the_no_account_ways_out_are_soft_links_not_solid_buttons() -> None:
    channels = _rendered(_channels())
    # «Reintentar» and the two «no account» ways out («Ver cómo conectarlo», «Conectar en
    # Tus redes») are all `soft`: the page's solid is not spent on a way out
    assert channels.count('variant:\\"soft\\"') >= 3


def test_the_no_number_invitation_waits_for_the_numbers_read() -> None:
    state = WhatsAppState()
    assert not state.show_empty_state  # before the first read: never «Conecta tu WhatsApp»
    state.numbers_loaded = True
    assert state.show_empty_state
    state.load_error = "x"
    assert not state.show_empty_state
    body = _rendered(_whatsapp_body(mine=rx.Var.create(True)))
    assert "numbers_loaded" in body


def test_payment_methods_show_a_skeleton_until_read_for_the_number_on_screen() -> None:
    panel = _rendered(payments_tab(heading=False))
    assert "loaded_for" in panel and "selected_connection_id" in panel
    # the gate comes before the «no methods yet» invitation
    assert panel.index("selected_connection_id") < panel.index("LucideWallet")
