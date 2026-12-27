"""Configuración (2026-10-06): the account's own settings — who is logged in, the
business's country and currency (m-24842967), changing the password without leaving the
app, and (RESULTADOS-4, m-24843002) the «Tu página web» connection.

The country and currency are tenant data, held in `SettingsState` (reset on logout); the
account and password sections read what `AuthState` already holds for the session.
«Tu página web» borrows `ClarityState` (loaded on mount with `load_config`, which reads
the connection status only): a guided question for the owner, and the two labelled
fields the Qualify team fills, folded away. The access key is write-only — cleared from
state after the save and never read back — so no screen ever shows it."""

from __future__ import annotations

import reflex as rx

from . import clarity_vm as W
from .ask_more_ui import ask_more_block
from .auth_pages import country_select, labeled_field, password_field
from .auth_state import AuthState
from .clarity_state import NO_TENANTS, ClarityState
from .settings_state import (
    _NO_SESSION,
    LOCALE_NO_SESSION,
    MAIL_DENIED,
    MAIL_NO_SESSION,
    MAIL_SAVE_NO_SESSION,
    SettingsState,
)
from .settings_vm import PLAN_NO_SESSION
from .ui import (
    app_shell,
    button_link,
    callout,
    card,
    kv,
    page_body,
    page_header,
    retry_callout,
    section,
    signal_pill,
    skeleton_rows,
)
from .ui import tokens as T


def _error_with_exit(message: rx.Var[str], session_text: str) -> rx.Component:
    """A failed SAVE: the error, and when the session is gone the way back in («Iniciar
    sesión»). No retry button: the form is still there."""
    return rx.vstack(
        callout(message, "error"),
        rx.cond(
            message == session_text,
            button_link(
                rx.icon("log-in", size=T.ICON_MD),
                "Iniciar sesión",
                href="/login",
                variant="soft",
                size="3",
                min_height=T.TAP,
            ),
        ),
        spacing="3",
        align_items="start",
        width="100%",
    )


def _locale_card() -> rx.Component:
    """«País y moneda» (m-24842967): what the signup deduced from the country, changeable
    here. The hour follows the country; the currency is the one prices are shown in."""
    return card(
        rx.cond(
            SettingsState.locale_load_error != "",
            retry_callout(
                SettingsState.locale_load_error,
                SettingsState.load_locale,
                session_lost=SettingsState.locale_load_error == LOCALE_NO_SESSION,
            ),
            rx.cond(
                SettingsState.locale_loaded,
                _locale_form(),
                # about as tall as the form, so the sections below do not jump
                skeleton_rows(5, height="2.75rem"),
            ),
        ),
        width="min(420px, 100%)",
        on_mount=SettingsState.load_locale,
    )


def _locale_form() -> rx.Component:
    return rx.vstack(
        rx.cond(
            SettingsState.locale_error != "",
            _error_with_exit(SettingsState.locale_error, _NO_SESSION),
        ),
        rx.cond(
            SettingsState.locale_saved,
            callout("Listo, guardamos el país y la moneda.", "ok"),
        ),
        labeled_field(
            "País del negocio",
            "settings-country",
            country_select(
                "settings-country",
                value=SettingsState.country,
                on_change=SettingsState.set_country,
            ),
            hint="Tus horarios de publicación usan la hora de este país.",
        ),
        labeled_field(
            "Moneda de tus precios",
            "settings-currency",
            rx.select.root(
                rx.select.trigger(
                    placeholder="Elige la moneda",
                    id="settings-currency",
                    width="100%",
                    height=T.TAP,
                ),
                rx.select.content(
                    rx.foreach(
                        SettingsState.currency_choices,
                        lambda option: rx.select.item(option["label"], value=option["value"]),
                    )
                ),
                value=SettingsState.currency,
                on_change=SettingsState.set_currency,
                size="3",
            ),
        ),
        rx.button(
            "Guardar país y moneda",
            size="3",
            width="100%",
            height=T.TAP,
            loading=SettingsState.locale_saving,
            disabled=SettingsState.country == "",
            on_click=SettingsState.save_locale,
        ),
        spacing="3",
        width="100%",
    )


def _plan_card() -> rx.Component:
    """«Tu plan» (m-24852145): the plan's name and what it brings — the only screen where
    the owner sees it; never a price — and the one way to get more, always here
    (m-24852129: «Pedir más a Qualify», the same request as in Crear)."""
    return card(
        rx.vstack(
            rx.cond(
                SettingsState.plan_error != "",
                retry_callout(
                    SettingsState.plan_error,
                    SettingsState.load_plan,
                    session_lost=SettingsState.plan_error == PLAN_NO_SESSION,
                ),
            ),
            rx.cond(
                SettingsState.plan_text != "",
                rx.text(SettingsState.plan_text, size="3", weight="medium"),
                rx.cond(SettingsState.plan_error == "", skeleton_rows(1)),
            ),
            # an unlimited plan has nothing to ask more of
            rx.cond(~SettingsState.plan_unlimited, ask_more_block("settings")),
            spacing="3",
            align_items="start",
            width="100%",
        ),
        width="min(420px, 100%)",
        on_mount=SettingsState.load_plan,
    )


def _password_card() -> rx.Component:
    return card(
        rx.form(
            rx.vstack(
                # The account's email, hidden, so the password manager files the new
                # password under the right saved login (one per business alias, §6.1).
                rx.el.input(
                    type="email",
                    name="username",
                    auto_complete="username",
                    value=AuthState.user_email,
                    read_only=True,
                    hidden=True,
                ),
                rx.cond(
                    AuthState.auth_error != "",
                    callout(AuthState.auth_error, "error"),
                ),
                rx.cond(
                    AuthState.password_saved,
                    callout("Tu contraseña quedó actualizada.", "ok"),
                ),
                labeled_field(
                    "Contraseña actual",
                    "settings-password-current",
                    password_field("", name="current_password", id="settings-password-current"),
                ),
                labeled_field(
                    "Nueva contraseña",
                    "settings-password-new",
                    password_field("", new=True, id="settings-password-new"),
                    hint="Mínimo 8 caracteres.",
                ),
                labeled_field(
                    "Repite la nueva contraseña",
                    "settings-password-confirm",
                    password_field("", name="confirm", new=True, id="settings-password-confirm"),
                ),
                rx.button(
                    "Cambiar contraseña",
                    type="submit",
                    size="3",
                    width="100%",
                    min_height=T.TAP,
                    loading=AuthState.is_authenticating,
                ),
                spacing="3",
                width="100%",
            ),
            id="q-password-form",
            on_submit=AuthState.submit_password_change,
            width="100%",
        ),
        width="min(420px, 100%)",
    )


def _labelled(label: str, field_id: str, control: rx.Component) -> rx.Component:
    """Label above the field, tied to it with `html_for` (§5.6)."""
    return rx.vstack(
        rx.el.label(rx.text(label, as_="span", size="2", weight="medium"), html_for=field_id),
        control,
        spacing="1",
        align_items="start",
        width="100%",
    )


def _team_fields() -> rx.Component:
    """The team's two fields + «Guardar», folded: the owner never needs to open it."""
    return rx.accordion.root(
        rx.accordion.item(
            header=rx.hstack(
                rx.text(W.TEAM_FOLD, size="2", color=T.TEXT_MUTED),
                min_height=T.TAP,
                align="center",
            ),
            content=rx.vstack(
                rx.text(W.TEAM_FOLD_HINT, size="1", color=T.TEXT_MUTED),
                _labelled(
                    W.FIELD_PROJECT,
                    "q-website-project",
                    rx.input(
                        id="q-website-project",
                        value=ClarityState.form_project_id,
                        on_change=ClarityState.set_form_project_id,
                        custom_attrs={"autoComplete": "off"},
                        size="3",
                        width="100%",
                    ),
                ),
                _labelled(
                    W.FIELD_KEY,
                    "q-website-key",
                    rx.input(
                        id="q-website-key",
                        value=ClarityState.form_api_token,
                        on_change=ClarityState.set_form_api_token,
                        type="password",
                        custom_attrs={"autoComplete": "new-password"},
                        size="3",
                        width="100%",
                    ),
                ),
                rx.button(
                    W.SAVE,
                    on_click=ClarityState.save_settings,
                    loading=ClarityState.is_saving,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                ),
                spacing="3",
                align_items="start",
                width="100%",
            ),
            value="team",
        ),
        collapsible=True,
        variant="ghost",
        width="100%",
    )


def _ask_team() -> rx.Component:
    return rx.vstack(
        rx.text(W.ASK_TEAM, size="2"),
        rx.button(
            rx.icon("send", size=15),
            W.ASK_TEAM_BUTTON,
            on_click=ClarityState.request_team,
            loading=ClarityState.is_requesting_team,
            variant="soft",
            size="3",
            min_height=T.TAP,
            height="auto",
            padding_y="0.5rem",
            white_space="normal",
        ),
        spacing="2",
        align_items="start",
        width="100%",
    )


def _website_question() -> rx.Component:
    return rx.vstack(
        rx.text(W.QUESTION, size="2", weight="medium"),
        rx.hstack(
            rx.button(
                "Sí",
                on_click=ClarityState.answer_has_website,
                aria_pressed=ClarityState.website_view == "ask_team",
                variant=rx.cond(ClarityState.website_view == "ask_team", "solid", "soft"),
                size="3",
                min_height=T.TAP,
                min_width="5rem",
            ),
            rx.button(
                "No",
                on_click=ClarityState.answer_no_website,
                aria_pressed=ClarityState.website_view == "no_site",
                variant=rx.cond(ClarityState.website_view == "no_site", "solid", "soft"),
                size="3",
                min_height=T.TAP,
                min_width="5rem",
            ),
            spacing="2",
        ),
        spacing="2",
        align_items="start",
        width="100%",
    )


def _website_card() -> rx.Component:
    return card(
        rx.vstack(
            rx.cond(
                ClarityState.config_error != "",
                retry_callout(
                    ClarityState.config_error,
                    ClarityState.load_config,
                    session_lost=ClarityState.config_error == NO_TENANTS,
                ),
            ),
            rx.cond(
                ClarityState.config_loaded,
                _website_content(),
                rx.cond(ClarityState.config_error == "", skeleton_rows(2)),
            ),
            spacing="3",
            align_items="start",
            width="100%",
        ),
        width="min(420px, 100%)",
        on_mount=ClarityState.load_config,
    )


def _website_content() -> rx.Component:
    return rx.vstack(
        rx.cond(
            ClarityState.team_error != "",
            _error_with_exit(ClarityState.team_error, NO_TENANTS),
        ),
        rx.cond(
            ClarityState.team_notice != "",
            callout(ClarityState.team_notice, "ok", icon="life-buoy"),
        ),
        rx.cond(
            ClarityState.action_error != "",
            _error_with_exit(ClarityState.action_error, NO_TENANTS),
        ),
        rx.cond(
            ClarityState.action_notice != "",
            callout(ClarityState.action_notice, "ok"),
        ),
        rx.cond(
            ClarityState.website_view == "connected",
            rx.vstack(
                signal_pill("Conectada", "ok"),
                rx.text(W.CONNECTED, size="2", color=T.TEXT_MUTED),
                button_link(
                    "Ver tu página web",
                    href="/resultados?tab=web",
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                ),
                spacing="2",
                align_items="start",
            ),
            _website_question(),
        ),
        rx.cond(
            ClarityState.website_view == "no_site",
            callout(W.NO_SITE, "info"),
        ),
        # once the request is filed, only the green notice above stays
        rx.cond(
            (ClarityState.website_view == "ask_team") & (ClarityState.team_notice == ""),
            _ask_team(),
        ),
        rx.cond(ClarityState.website_view != "no_site", _team_fields()),
        spacing="3",
        align_items="start",
        width="100%",
    )


def settings_index() -> rx.Component:
    return app_shell(
        page_header("Configuración", "Tus avisos, tu cuenta, tu plan y tu página web"),
        page_body(
            section(
                "Tus correos",
                card(
                    rx.vstack(
                        rx.cond(
                            SettingsState.morning_mail_loaded,
                            rx.hstack(
                                rx.switch(
                                    id="morning-mail-preference",
                                    checked=SettingsState.morning_mail_enabled,
                                    on_change=SettingsState.save_morning_mail,
                                    disabled=SettingsState.morning_mail_saving,
                                    size="3",
                                ),
                                rx.text(
                                    "Avisarme por correo cuando mis videos estén listos",
                                    as_="label",
                                    html_for="morning-mail-preference",
                                    size="2",
                                ),
                                align="center",
                                spacing="3",
                                min_height="44px",
                            ),
                            rx.cond(
                                SettingsState.morning_mail_load_error != "",
                                retry_callout(
                                    SettingsState.morning_mail_load_error,
                                    SettingsState.load_morning_mail,
                                    session_lost=SettingsState.morning_mail_load_error
                                    == MAIL_NO_SESSION,
                                ),
                                rx.cond(
                                    SettingsState.morning_mail_denied,
                                    rx.text(MAIL_DENIED, size="2", color=T.TEXT_MUTED),
                                    skeleton_rows(1),
                                ),
                            ),
                        ),
                        rx.cond(
                            SettingsState.morning_mail_error != "",
                            _error_with_exit(
                                SettingsState.morning_mail_error, MAIL_SAVE_NO_SESSION
                            ),
                        ),
                        rx.cond(
                            ~SettingsState.morning_mail_denied,
                            rx.text(
                                "Este aviso es solo para ti y para este negocio.",
                                size="1",
                                color=T.TEXT_MUTED,
                            ),
                        ),
                        spacing="2",
                    ),
                    width="min(420px, 100%)",
                    on_mount=SettingsState.load_morning_mail,
                ),
            ),
            section(
                "Tu cuenta",
                card(
                    rx.vstack(
                        kv("Negocio", AuthState.business_name, stack=True),
                        kv("Correo de acceso", AuthState.user_email, mono=True, stack=True),
                        rx.cond(
                            AuthState.can_switch_business,
                            rx.text(
                                "¿Llevas varios negocios? Cámbiate desde el nombre de tu "
                                "negocio, en el menú.",
                                size="1",
                                color=T.TEXT_MUTED,
                            ),
                        ),
                        spacing="2",
                    ),
                    width="min(420px, 100%)",
                ),
            ),
            # anchored like «Tu página web» below (`/settings#tu-plan`, m-25419930)
            rx.box(
                section(
                    "Tu plan",
                    _plan_card(),
                    description="Lo que puedes crear cada mes.",
                ),
                id="tu-plan",
                scroll_margin_top=T.SCROLL_MARGIN_TOP,
                width="100%",
            ),
            section(
                "País y moneda",
                _locale_card(),
                description="Con esto mostramos tus horarios y tus precios.",
            ),
            section(
                "Contraseña",
                _password_card(),
                description="Te pedimos la actual para confirmar que eres tú.",
            ),
            # the id wraps the title too, and clears the sticky header (`/settings#tu-pagina-web`)
            rx.box(
                section(
                    "Tu página web",
                    _website_card(),
                    description="Para saber cuántas personas visitan tu página web.",
                ),
                id="tu-pagina-web",
                scroll_margin_top=T.SCROLL_MARGIN_TOP,
                width="100%",
            ),
        ),
    )
