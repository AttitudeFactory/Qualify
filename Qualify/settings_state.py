"""Configuración › «País y moneda» (m-24842967, MARCA-3): the business's country — its
timezone follows — and the currency prices are shown in. The signup only asks for the
country; this is where the owner changes either one afterwards.

Configuración › «Tu plan» (m-24852145): the plan's name and what it brings a month.
Read-only: the owner never changes a plan, never sees a price. «Pedir más a Qualify»
next to it is `AskMoreState` (m-24852129), shared with Crear.

Tenant data, so `AuthState.logout` resets this state with the others."""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID

import reflex as rx
from sqlalchemy.exc import SQLAlchemyError

from .auth_state import AuthState
from .settings_provider import LocaleInvalid, read_locale, read_plan, save_locale
from .settings_vm import (
    PLAN_FAILED,
    PLAN_NO_SESSION,
    currency_after_country_change,
    currency_options,
    plan_label,
)
from .tenant import tenant_uuid

logger = logging.getLogger(__name__)

_LOAD_FAILED = (
    "No pudimos cargar el país y la moneda de tu negocio. Toca «Reintentar» en un momento."
)
LOCALE_NO_SESSION = "Tu sesión terminó. Vuelve a entrar para ver el país y la moneda de tu negocio."
MAIL_LOAD_FAILED = "No pudimos cargar tu aviso por correo. Toca «Reintentar» en un momento."
MAIL_DENIED = "Este aviso les llega solo al dueño y a los administradores del negocio."
MAIL_NO_SESSION = "Tu sesión terminó. Vuelve a entrar para ver tu aviso por correo."
MAIL_SAVE_NO_SESSION = "Tu sesión terminó. Vuelve a entrar para cambiar tu aviso por correo."
MAIL_SAVE_FAILED = (
    "No pudimos guardar tu aviso por correo. Revisa tu conexión y vuelve a intentarlo."
)
_SAVE_FAILED = "No pudimos guardar el cambio. Revisa tu conexión y vuelve a intentarlo."
_NO_SESSION = "Tu sesión terminó. Vuelve a entrar para cambiar el país o la moneda."


class SettingsState(rx.State):
    country: str = ""
    currency: str = ""
    # Whether the form reflects the database yet; a failed READ has its own error, apart
    # from `locale_error` (a failed save), so it never reads as a blank form.
    locale_loaded: bool = False
    locale_load_error: str = ""
    locale_saving: bool = False
    locale_saved: bool = False
    locale_error: str = ""
    # «Tu plan» (m-24852145)
    plan_text: str = ""
    plan_code: str = ""
    #: An unlimited plan (`ilimitado`): there is nothing to ask more of.
    plan_unlimited: bool = False
    plan_error: str = ""
    morning_mail_enabled: bool = True
    # The switch defaults to ON: it is drawn only once the preference was really read.
    morning_mail_loaded: bool = False
    morning_mail_load_error: str = ""
    # Only owners and admins get this mail: for the rest a retry could never work.
    morning_mail_denied: bool = False
    morning_mail_saving: bool = False
    morning_mail_error: str = ""

    async def _mail_identity(self) -> tuple[UUID, UUID] | None:
        async with self:
            auth = await self.get_state(AuthState)
            tenant = tenant_uuid(auth.session_tenant_id)
            user = tenant_uuid(getattr(auth, "_session_user_id", ""))
        return (tenant, user) if tenant is not None and user is not None else None

    @rx.event(background=True)
    async def load_morning_mail(self):
        from qualify_api.mail.final_summary import preference

        async with self:
            self.morning_mail_loaded = False
            self.morning_mail_denied = False
            self.morning_mail_load_error = ""
            self.morning_mail_error = ""
        identity = await self._mail_identity()
        if identity is None:
            async with self:
                self.morning_mail_load_error = MAIL_NO_SESSION
            return
        try:
            enabled, _ = await asyncio.to_thread(preference, *identity)
        except LookupError:
            async with self:
                self.morning_mail_denied = True
            return
        except SQLAlchemyError:
            async with self:
                self.morning_mail_load_error = MAIL_LOAD_FAILED
            return
        async with self:
            self.morning_mail_enabled = enabled
            self.morning_mail_loaded = True
            self.morning_mail_error = ""

    @rx.event(background=True)
    async def save_morning_mail(self, enabled: bool):
        from qualify_api.mail.final_summary import preference

        identity = await self._mail_identity()
        if identity is None:
            async with self:
                self.morning_mail_error = MAIL_SAVE_NO_SESSION
            return
        async with self:
            self.morning_mail_saving = True
        try:
            value, _ = await asyncio.to_thread(preference, *identity, enabled=enabled)
        except (SQLAlchemyError, LookupError):
            async with self:
                self.morning_mail_error = MAIL_SAVE_FAILED
        else:
            async with self:
                self.morning_mail_enabled = value
                self.morning_mail_error = ""
        finally:
            async with self:
                self.morning_mail_saving = False

    @rx.var
    def currency_choices(self) -> list[dict[str, str]]:
        return currency_options(self.country)

    @rx.event
    def set_country(self, value: str) -> None:
        self.country = value
        self.currency = currency_after_country_change(value, self.currency)
        self.locale_saved = False
        self.locale_error = ""

    @rx.event
    def set_currency(self, value: str) -> None:
        self.currency = value
        self.locale_saved = False
        self.locale_error = ""

    async def _tenant(self) -> UUID | None:
        async with self:
            auth = await self.get_state(AuthState)
            return tenant_uuid(auth.session_tenant_id)

    @rx.event(background=True)
    async def load_locale(self):
        async with self:
            # back to the skeleton: a form edited during the read would be overwritten by it
            self.locale_loaded = False
            self.locale_saved = False
            self.locale_error = ""
            self.locale_load_error = ""
        tenant_id = await self._tenant()
        if tenant_id is None:
            async with self:
                self.locale_load_error = LOCALE_NO_SESSION
            return
        try:
            locale = await asyncio.to_thread(read_locale, tenant_id)
        except SQLAlchemyError as exc:
            logger.error("business locale unreadable: %s", type(exc).__name__)
            locale = None
        async with self:
            if locale is None:
                self.locale_load_error = _LOAD_FAILED
                return
            self.country = locale.country
            self.currency = locale.currency
            self.locale_loaded = True

    @rx.event(background=True)
    async def save_locale(self):
        async with self:
            country, currency = self.country, self.currency
            self.locale_saving = True
            self.locale_saved = False
            self.locale_error = ""
        tenant_id = await self._tenant()
        if tenant_id is None:
            async with self:
                self.locale_saving = False
                self.locale_error = _NO_SESSION
            return
        try:
            locale = await asyncio.to_thread(
                save_locale, tenant_id, country=country, currency=currency
            )
        except LocaleInvalid as exc:
            async with self:
                self.locale_saving = False
                self.locale_error = exc.message
            return
        except (SQLAlchemyError, LookupError) as exc:
            logger.error("business locale not saved: %s", type(exc).__name__)
            async with self:
                self.locale_saving = False
                self.locale_error = _SAVE_FAILED
            return
        async with self:
            self.locale_saving = False
            self.country = locale.country
            self.currency = locale.currency
            self.locale_saved = True

    @rx.event(background=True)
    async def load_plan(self):
        async with self:
            self.plan_error = ""
        tenant_id = await self._tenant()
        if tenant_id is None:
            async with self:
                self.plan_error = PLAN_NO_SESSION
            return
        try:
            plan = await asyncio.to_thread(read_plan, tenant_id)
        except SQLAlchemyError as exc:
            logger.error("business plan unreadable: %s", type(exc).__name__)
            async with self:
                self.plan_error = PLAN_FAILED
            return
        async with self:
            self.plan_text = plan_label(plan)
            self.plan_code = plan.code
            self.plan_unlimited = plan.unlimited
