"""Reflex state for the WhatsApp number's pages (WA-12): the shell (numbers, selector,
panels) and the Conexión / Perfil / QR panels. Since m-25027373 (BU-A10) `/whatsapp`
draws nothing: Estado is the number's card in «Tus redes» (which reads the numbers from
here, with `verify_number` / `request_review` per card), Actividad a page under it, and
Perfil, Códigos QR and Formas de pago pages of «Ajustes de chats» (`PAGE_PANELS`).

Holds only the frozen VMs of `whatsapp_vm.py` — never an ORM row, never a Graph client,
never a token — so nothing credential-bearing can be serialized to the browser. The
tenant comes from `AuthState` (set only by a real login, QUA-66).

Every Postgres or Graph call runs in a background event: SQLAlchemy is synchronous (the
provider wraps it in `asyncio.to_thread`) and a Graph round trip can take seconds, and a
foreground handler would hold this session's state lock for all of it.

**Tab loading.** The page renders the active tab only, inside a box keyed by
`selected_connection_id`, so a tab's root `on_mount` fires on tab entry and on every
number switch. Perfil and QR load there (`ensure_profile_loaded` / `ensure_qr_loaded`),
guarded by `*_loaded_for`/`*_loading_for` so a double mount (React dev mode) or a revisit
of an already-loaded tab costs no second Graph call. WA-11/WA-16 use the same hook from
their own files without touching this one.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
from collections.abc import AsyncIterator, Mapping
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import reflex as rx
from qualify_api.connections.credential_reader import CredentialNotFound
from qualify_api.connections.token_health import TokenHealthError
from qualify_api.support import InvalidSupportRequest
from qualify_api.whatsapp.client import (
    PROFILE_PICTURE_TYPES,
    ProfilePictureUploadNotConfigured,
    WhatsAppApiError,
)
from sqlalchemy.exc import SQLAlchemyError

from .auth_state import AuthState
from .connections_provider import request_support
from .nav_url import (
    flow_param,
    push_url_script,
    replace_url_keep_hash_script,
    scalar_param,
    uuid_param,
    whatsapp_chats_href,
)
from .tenant import tenant_uuid
from .ui.route_history import (
    history_ack_value,
    route_history_ready,
    visit_document,
    visit_opening,
)
from .whatsapp_provider import (
    UnknownWhatsAppNumber,
    create_qr_code,
    delete_qr_code,
    list_qr_codes,
    load_profile,
    numbers_for,
    save_profile,
    set_profile_picture,
    verify_number,
)
from .whatsapp_vm import (
    ACTIVITY_ROUTE,
    CONNECT_REQUEST_FAILED,
    CONNECT_REQUEST_MESSAGE,
    CONNECT_REQUEST_NO_EMAIL,
    CONNECT_REQUEST_SAVED,
    CONNECT_REQUEST_SENT,
    CONNECT_REVIEW_MESSAGE,
    EMPTY_NUMBER,
    EMPTY_PROFILE,
    GRAPH_UNAVAILABLE,
    MAX_QR_MESSAGE_CHARS,
    PAGE_PANELS,
    PROMOTIONS_ROUTE,
    QR_DEFAULT_CHANNEL,
    RESULTS_PATH,
    SUB_PARAM,
    TAB_KEYS,
    WHATSAPP_ROUTE,
    BusinessProfileVM,
    ProfileForm,
    QrCodeVM,
    WhatsAppNumberVM,
    activity_url,
    compose_qr_message,
    graph_error_notice,
    legacy_activity_target,
    legacy_panel_target,
    needs_help,
    panel_route,
    panel_section,
    panel_sub,
    promotions_panel,
    resolve_tab,
    sub_panel,
    tab_url,
    validate_profile_form,
)

logger = logging.getLogger(__name__)

_NO_SESSION = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."
_LOAD_FAILED = "No pudimos cargar tus números de WhatsApp. Toca «Reintentar» en un momento."
_NOT_FOUND = "Ese número ya no está conectado. Actualizamos la lista con el estado real."
_VERIFY_OK = "Verificado con WhatsApp. Los datos del número están al día."
_VERIFY_DEGRADED = (
    "Tu WhatsApp está desconectado. Tus mensajes guardados siguen aquí. "
    "Este arreglo lo hace el equipo de Qualify."
)
_VERIFY_FAILED = "No se pudo verificar el número con WhatsApp. Vuelve a intentarlo en un momento."
_PROFILE_SAVED = "Perfil guardado en WhatsApp."
_PHOTO_SAVED = "Foto de perfil actualizada en WhatsApp."
_PHOTO_INVALID = "Sube una foto JPG o PNG de hasta 5 MB."
_PHOTO_NOT_CONFIGURED = (
    "Este servidor todavía no puede subir fotos de perfil a WhatsApp. "
    "Pide al equipo de Qualify que lo active."
)
_QR_CREATED = "Código QR creado."
_QR_DELETED = "Código QR eliminado."
_QR_EMPTY = "Elige un canal o escribe el mensaje con el que llega el cliente."
_QR_TOO_LONG = f"El mensaje admite hasta {MAX_QR_MESSAGE_CHARS} caracteres."

# Profile photo: what Meta accepts for a WhatsApp business profile picture — the
# client's own list, so the UI refuses exactly what the upload would.
_PHOTO_TYPES = frozenset(PROFILE_PICTURE_TYPES)
_PHOTO_MAX_BYTES = 5 * 1024 * 1024

_PROFILE_FIELDS = frozenset(
    {"about", "address", "description", "email", "website_1", "website_2", "vertical"}
)

# Failures that are infrastructure, not a verdict from Meta. Only the TYPE is logged.
_INFRA_ERRORS = (CredentialNotFound, TokenHealthError, httpx.HTTPError, SQLAlchemyError)


def _is_auth(exc: BaseException) -> bool:
    """Meta rejected the token: the provider already degraded the connection, so the
    numbers on screen (status, banner) are stale and must be re-read."""
    return isinstance(exc, WhatsAppApiError) and exc.is_auth_error


def _graph_banner(exc: Exception) -> tuple[str, str]:
    """Any failure of a Graph-backed action → (message, tone). Never Meta's text."""
    if isinstance(exc, WhatsAppApiError):
        return graph_error_notice(
            code=exc.code, is_auth_error=exc.is_auth_error, is_transport=exc.is_transport
        )
    if isinstance(exc, UnknownWhatsAppNumber):
        return _NOT_FOUND, "warn"
    return GRAPH_UNAVAILABLE, "error"


class WhatsAppState(rx.State):
    """State for `/whatsapp`."""

    history_ack: str = ""

    # -- shell ---------------------------------------------------------------------------
    numbers: list[WhatsAppNumberVM] = []
    selected_connection_id: str = ""
    active_tab: str = resolve_tab("")
    is_loading: bool = False
    load_error: str = ""
    # m-24842998: «Pedir que conecten mi WhatsApp» from the no-number state (N8).
    connect_request_sending: bool = False
    connect_request_notice: str = ""
    connect_request_error: str = ""

    # -- Conexión ------------------------------------------------------------------------
    verifying: bool = False
    connection_banner: str = ""
    connection_banner_tone: str = "info"

    # -- Perfil --------------------------------------------------------------------------
    profile: BusinessProfileVM = EMPTY_PROFILE
    form_about: str = ""
    form_address: str = ""
    form_description: str = ""
    form_email: str = ""
    form_website_1: str = ""
    form_website_2: str = ""
    form_vertical: str = ""
    profile_loaded_for: str = ""
    profile_loading_for: str = ""
    profile_saving: bool = False
    photo_uploading: bool = False
    profile_banner: str = ""
    profile_banner_tone: str = "info"
    #: The profile READ failed (its own message; the banner keeps the results of actions).
    profile_load_error: str = ""
    # Backend-only (underscore): the dropped photo waits here for the background upload,
    # so the bytes never travel to the browser and back as an event argument.
    _pending_photo: tuple[bytes, str] | None = None

    # -- QR ------------------------------------------------------------------------------
    qr_codes: list[QrCodeVM] = []
    qr_loaded_for: str = ""
    qr_loading_for: str = ""
    qr_channel: str = QR_DEFAULT_CHANNEL
    qr_text: str = ""
    qr_creating: bool = False
    qr_deleting_code: str = ""
    qr_banner: str = ""
    qr_banner_tone: str = "info"
    #: The QR list READ failed (its own message; the banner keeps the results of actions).
    qr_load_error: str = ""
    # Backend-only: Meta returns a code's PNG on create only; keep it for this session.
    _qr_images: dict[str, str] = {}

    # -- m-25027373: what the page on screen asked for -----------------------------------
    # Backend-only. The number its address names (`?cuenta=`, a canonical UUID), read from
    # the browser's own address by `enter_history` (the router data of an event can still
    # be the previous page's), and whether the page is one of this state's panel pages:
    # «Tus redes» only reads the numbers, never a panel's leftover loads.
    _requested_number: str = ""
    _panel_page: bool = False
    #: m-25143230: the page on screen is «Resultados › WhatsApp», which draws the
    #: number's activity: the number selector writes that page's address, not a panel's.
    _on_results: bool = False
    #: The numbers were read at least once for this session (U1: «Tus redes» offers to
    #: connect WhatsApp only once it KNOWS there is no number, never while loading).
    numbers_loaded: bool = False

    # ==================================================================================
    # Computed vars
    # ==================================================================================

    @rx.var
    def has_numbers(self) -> bool:
        return len(self.numbers) > 0

    @rx.var
    def has_many_numbers(self) -> bool:
        return len(self.numbers) > 1

    @rx.var
    def number_ids(self) -> list[str]:
        """m-25027373 (review C5): the numbers read, so a «Tus redes» card without its
        number (the read failed) keeps the card's own check instead of losing it."""
        return [n.connection_id for n in self.numbers]

    @rx.var
    def show_connect_invite(self) -> bool:
        """U1: «Tus redes» offers to connect WhatsApp once the numbers were read and
        there is none (never while loading, never after a failed read)."""
        return (
            self.numbers_loaded
            and not self.is_loading
            and not self.load_error
            and len(self.numbers) == 0
        )

    @rx.var
    def show_empty_state(self) -> bool:
        # m-25249767: only once the numbers were read — before, «Conecta tu WhatsApp»
        # would flash on every page of the number while its first read is on its way.
        return (
            self.numbers_loaded
            and not self.is_loading
            and not self.load_error
            and len(self.numbers) == 0
        )

    # m-24842998: the strips show the SECTION (top tab) and the SUB of the panel on
    # screen; `active_tab` stays the panel, so in-app jumps keep using panel keys.
    @rx.var
    def active_section(self) -> str:
        return panel_section(self.active_tab)

    @rx.var
    def active_sub(self) -> str:
        return panel_sub(self.active_tab)

    @rx.var
    def selected_number(self) -> WhatsAppNumberVM:
        for number in self.numbers:
            if number.connection_id == self.selected_connection_id:
                return number
        return EMPTY_NUMBER

    @rx.var
    def number_needs_help(self) -> bool:
        """Revoked, degraded or paused by Meta: «Pedir que revisen mi WhatsApp» (N8)."""
        return needs_help(self.selected_number.health_label)

    # Perfil/QR content renders ONLY once it was read for the number on screen. An
    # empty form after a failed read would let «Guardar» wipe the real profile on Meta
    # with blanks, and an empty QR list would claim "no codes" when the read failed.
    # So each tab is tri-state: ready (content) / failed (banner + retry) / else
    # skeleton (loading, or about to be — `on_mount` has not landed yet). A forced
    # re-read of a number already on screen stays "ready": no skeleton flash.
    @rx.var
    def profile_ready(self) -> bool:
        return self.profile_loaded_for != "" and (
            self.profile_loaded_for == self.selected_connection_id
        )

    @rx.var
    def profile_failed(self) -> bool:
        return (
            self.profile_loaded_for != self.selected_connection_id
            and self.profile_loading_for == ""
            and self.profile_load_error != ""
        )

    @rx.var
    def qr_ready(self) -> bool:
        return self.qr_loaded_for != "" and self.qr_loaded_for == self.selected_connection_id

    @rx.var
    def qr_failed(self) -> bool:
        return (
            self.qr_loaded_for != self.selected_connection_id
            and self.qr_loading_for == ""
            and self.qr_load_error != ""
        )

    @rx.var
    def qr_preview(self) -> str:
        return compose_qr_message(self.qr_channel, self.qr_text)

    @rx.var
    def qr_preview_count(self) -> str:
        return f"{len(compose_qr_message(self.qr_channel, self.qr_text))}/{MAX_QR_MESSAGE_CHARS}"

    # ==================================================================================
    # Shell
    # ==================================================================================

    def _address(self, href: str = "") -> tuple[str, Mapping[str, object]]:
        """(path, query) of the page on screen. `href` is the browser's own
        `location.href` (the route history's lease): after a client-side navigation the
        router data an event carries can still be the PREVIOUS page's, and since
        m-25027373 a wrong path would send the owner away. Only a same-origin path is
        read from it; anything else falls back to the router."""
        parts = urlsplit(href) if isinstance(href, str) and href else None
        if parts is not None and parts.path.startswith("/") and not parts.path.startswith("//"):
            query: dict[str, object] = {
                key: values[0] if len(values) == 1 else values
                for key, values in parse_qs(parts.query, keep_blank_values=True).items()
            }
            return parts.path.rstrip("/"), query
        url = self.router.url
        return url.path.rstrip("/"), url.query_parameters

    def _read_address(self, href: str = "") -> str | None:
        """Set the panel from the address, or return where an old address now lives.

        `/whatsapp/promociones` (m-25017862) shows a promotions panel from `?sub=`; each
        page of `PAGE_PANELS` its one panel — the menu (m-25017861), and «Tu número»'s
        Perfil, Códigos QR, Formas de pago and Actividad (m-25027373). `/whatsapp` draws
        nothing since m-25027373: every address of it is answered with its new place
        (the caller redirects, nothing is set). Any other path (not one of these pages)
        changes nothing and sends nowhere."""
        path, params = self._address(href)
        if path == PROMOTIONS_ROUTE:
            self.active_tab = promotions_panel(str(params.get(SUB_PARAM, "") or ""))
            self._enter_panel_page(params)
            return None
        panel = PAGE_PANELS.get(path)
        if panel is not None:
            self.active_tab = panel
            self._enter_panel_page(params)
            return None
        if path == WHATSAPP_ROUTE:
            return legacy_panel_target(params)
        if path == ACTIVITY_ROUTE:
            # m-25143230: Actividad left this page for «Resultados › WhatsApp».
            return legacy_activity_target(params)
        return None

    def _enter_panel_page(self, params: Mapping[str, object]) -> None:
        self._panel_page = True
        self._on_results = False
        self._requested_number = uuid_param(params, "cuenta")

    @rx.event
    def enter_results(self, lease: dict) -> rx.event.EventHandler | None:
        """m-25143230: the mount of «Resultados › WhatsApp», which draws the number's
        activity. Reads `?cuenta=` from the browser's own address (`lease["href"]`, as
        `enter_history`: an event's router data can still be the previous page's) and
        loads the numbers — our own table only, nothing from Meta; the load takes the
        number only if it is this business's. No panel's flow or list is restored here."""
        href = lease.get("href", "") if isinstance(lease, dict) else ""
        path, params = self._address(href if isinstance(href, str) else "")
        if path != RESULTS_PATH:
            return None
        self._panel_page = False
        self._on_results = True
        self._requested_number = uuid_param(params, "cuenta")
        # Until the load lands, the block waits (it never mounts on a stale number).
        self.numbers_loaded = False
        return WhatsAppState.load_numbers

    @rx.event
    def enter_connections(self) -> rx.event.EventHandler:
        """m-25027373: on_load of «Tus redes», where each number has its card: read the
        numbers only — no panel's flow or list is restored there."""
        self._panel_page = False
        self._on_results = False
        self._requested_number = ""
        return WhatsAppState.load_numbers

    @rx.event
    def enter_page(self) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        """on_load of `/whatsapp`, `/whatsapp/promociones` and every page of
        `PAGE_PANELS`: pick the panel from the address and load the numbers. Also runs
        on «atrás» (a real navigation), so the previous tab comes back."""
        if self._read_address() is not None:
            # An old address of a panel that moved (promotions, the menu, the chats of
            # m-25029799). `enter_history` (the page's mount, and every «atrás») is the
            # ONE place that redirects it, so the two handlers never both send the
            # browser away; nothing is loaded meanwhile.
            return []
        return [WhatsAppState.prepare_flow_address, WhatsAppState.load_numbers]

    @rx.event
    async def prepare_flow_address(self) -> rx.event.EventSpec | None:
        """Close stale views before reads begin, never after a user has opened a new form."""
        from .whatsapp_campaigns_state import WhatsAppCampaignsState
        from .whatsapp_chats_state import WhatsAppChatsState
        from .whatsapp_form_state import WhatsAppFormState
        from .whatsapp_menu_state import WhatsAppMenuState
        from .whatsapp_templates_state import WhatsAppTemplatesState

        params = self.router.url.query_parameters
        flow = scalar_param(params, "flujo")
        for cls in (
            WhatsAppCampaignsState,
            WhatsAppChatsState,
            WhatsAppMenuState,
            WhatsAppTemplatesState,
        ):
            (await self.get_state(cls)).flow_ready = False
        if flow != "promocion":
            state = await self.get_state(WhatsAppCampaignsState)
            state.wizard_open = False
            state.flow_ready = False
        if flow != "mensaje-aprobado":
            state = await self.get_state(WhatsAppTemplatesState)
            state.form_open = False
            state.flow_ready = False
        if flow != "mensaje-chat":
            state = await self.get_state(WhatsAppChatsState)
            state.tpl_open = False
            state.flow_ready = False
        if flow != "menu":
            (await self.get_state(WhatsAppMenuState)).flow_ready = False
        number = uuid_param(params, "cuenta") or self.selected_connection_id
        closed = (await self.get_state(WhatsAppFormState)).follow_address(params, number)
        return WhatsAppMenuState.refresh_order_form() if closed else None

    @rx.event
    async def enter_history(self, lease: dict) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        href = lease.get("href", "") if isinstance(lease, dict) else ""
        moved = self._read_address(href if isinstance(href, str) else "")
        if moved is not None:
            # m-25017862: «Promociones» left this screen; a bookmark lands on its page —
            # once signed in. Without a session `require_login` sends the visitor to log
            # in (it does not bring them back to this address afterwards); a redirect
            # now would only bounce through the new address on the way there.
            signed_in = bool((await self.get_state(AuthState)).session_tenant_id)
            return [rx.redirect(moved, replace=True)] if signed_in else []
        after = await self.prepare_flow_address()
        before = visit_document({"visit": self.history_ack})
        if self.active_tab == "menu":
            from .whatsapp_menu_state import WhatsAppMenuState

            menu = await self.get_state(WhatsAppMenuState)
            menu._visit_began(
                visit_opening(lease), bool(before) and before != visit_document(lease)
            )
        self.history_ack = history_ack_value(lease)
        return [
            WhatsAppState.load_numbers,
            route_history_ready(panel_route(self.active_tab), lease),
            *([after] if after else []),
        ]

    @rx.event
    def pop_page(self) -> rx.event.EventSpec:
        """Explicit POP restoration also covers the router's initial history entry."""
        return WhatsAppState.enter_page

    @rx.event
    async def leave_page_flows(self) -> None:
        from .whatsapp_campaigns_state import WhatsAppCampaignsState
        from .whatsapp_chats_state import WhatsAppChatsState
        from .whatsapp_form_state import WhatsAppFormState
        from .whatsapp_menu_state import WhatsAppMenuState
        from .whatsapp_templates_state import WhatsAppTemplatesState

        for cls in (
            WhatsAppCampaignsState,
            WhatsAppChatsState,
            WhatsAppMenuState,
            WhatsAppTemplatesState,
        ):
            state = await self.get_state(cls)
            state.flow_ready = False
        (await self.get_state(WhatsAppCampaignsState)).wizard_open = False
        (await self.get_state(WhatsAppChatsState)).tpl_open = False
        (await self.get_state(WhatsAppTemplatesState)).form_open = False
        form = await self.get_state(WhatsAppFormState)
        form.is_open = form.switching = False
        menu = await self.get_state(WhatsAppMenuState)
        menu._form_from = {}
        menu._leave_page()

    def _show_panel(self, panel: str) -> rx.event.EventSpec | None:
        if panel == self.active_tab:
            return None
        if panel_route(panel) != panel_route(self.active_tab):
            # m-25017862: from «Promociones por WhatsApp» to «Tu número» (or back) is a
            # change of page, so a real navigation: the menu lights the right entry, and
            # the arriving page's `enter_page` sets the panel (no flash of it here).
            return rx.redirect(self._panel_address(panel))
        self.active_tab = panel
        # N5: a new history step, so «atrás» returns to the previous tab and reloading
        # keeps this one; `enter_page` reads it back on either.
        return rx.call_script(push_url_script(self._panel_address(panel)))

    def _panel_address(self, panel: str) -> str:
        address = tab_url(panel)
        joint = "&" if "?" in address else "?"
        connection = uuid_param({"cuenta": self.selected_connection_id}, "cuenta")
        address += joint + "cuenta=" + connection if connection else ""
        return address

    @rx.event
    def select_tab(self, tab: str | list[str]) -> rx.event.EventSpec | None:
        """Open a panel by its key: the in-app jumps (`select_tab(TAB_QR)`)."""
        if not isinstance(tab, str) or tab not in TAB_KEYS:
            return None
        return self._show_panel(resolve_tab(tab))

    @rx.event
    def open_chats(self) -> rx.event.EventSpec:
        """m-25029799: «Ir a Por responder» / «Ver respuestas en Por responder» from a
        promotions panel — WhatsApp's chats are attended only in «Por responder», on the
        number on screen (the list keeps it only if it is this business's)."""
        return rx.redirect(whatsapp_chats_href(self.selected_connection_id))

    @rx.event
    def select_sub(self, sub: str | list[str]) -> rx.event.EventSpec | None:
        """A sub-tab of the section on screen."""
        if not isinstance(sub, str):
            return None
        panel = sub_panel(panel_section(self.active_tab), sub)
        return self._show_panel(panel) if panel else None

    @rx.event(background=True)
    async def request_connection(self) -> None:
        """«Pedir que conecten mi WhatsApp» (N8): one tap files a support request
        (QUA-202, topic `connect_accounts`) with the session's email; the team answers
        there. Nothing is connected or sent to the customer's phone from here."""
        async with self:
            if self.connect_request_sending:
                return  # a double tap must not file two requests
            auth = await self.get_state(AuthState)
            email = (auth.user_email or "").strip()
            session_tenant_id = auth.session_tenant_id
            message = CONNECT_REVIEW_MESSAGE if self.number_needs_help else CONNECT_REQUEST_MESSAGE
            self.connect_request_error = ""
            if "@" not in email:
                self.connect_request_error = CONNECT_REQUEST_NO_EMAIL
                return
            self.connect_request_sending = True
        tenant_id = tenant_uuid(session_tenant_id) if session_tenant_id else None
        if tenant_id is None:
            async with self:
                self.connect_request_sending = False
                self.connect_request_error = _NO_SESSION
            return
        try:
            ticket = await asyncio.to_thread(
                request_support,
                tenant_id,
                contact_email=email,
                contact_whatsapp="",
                message=message,
                context={"screen": "whatsapp"},
            )
        except (InvalidSupportRequest, SQLAlchemyError) as exc:
            logger.error("whatsapp connect request failed: %s", type(exc).__name__)
            async with self:
                self.connect_request_sending = False
                self.connect_request_error = CONNECT_REQUEST_FAILED
            return
        template = CONNECT_REQUEST_SENT if ticket.notified else CONNECT_REQUEST_SAVED
        async with self:
            self.connect_request_sending = False
            self.connect_request_notice = template.format(reference=ticket.reference, email=email)

    @rx.event
    def select_connection(self, connection_id: str) -> rx.event.EventSpec | None:
        """The number selector. The tab body is keyed by the selection, so its `on_mount`
        loads the new number's data; everything tied to the old one is dropped here."""
        if connection_id == self.selected_connection_id:
            return
        if connection_id not in {n.connection_id for n in self.numbers}:
            return  # arrived over the wire; refuse an id the list does not hold
        self.selected_connection_id = connection_id
        self._requested_number = connection_id  # a later re-read keeps the owner's pick
        self._reset_number_scoped()
        if self._on_results:
            # m-25143230: «Resultados › WhatsApp» keeps the number in its address, so a
            # reload stays on it. Replaced, not pushed: Resultados restores no number
            # on «atrás», so a history step would change the address and not the screen.
            return rx.call_script(replace_url_keep_hash_script(activity_url(connection_id)))
        return rx.call_script(push_url_script(self._panel_address(self.active_tab)))

    def _pick_number(self, connection_id: object) -> bool:
        """m-25027373: «Tus redes» shows one card per number, each with its own buttons;
        a tap there acts on THAT number. Only an id the business's list holds is taken
        (it arrived over the wire); the address is not touched (one page, many cards)."""
        if not isinstance(connection_id, str):
            return False
        if connection_id not in {n.connection_id for n in self.numbers}:
            return False
        if connection_id != self.selected_connection_id:
            self.selected_connection_id = connection_id
            self._requested_number = connection_id
            self._reset_number_scoped()
            self.connect_request_notice = ""
            self.connect_request_error = ""
        return True

    @rx.event
    def verify_number(self, connection_id: str) -> rx.event.EventHandler | None:
        """«Verificar ahora» on a number's card in «Tus redes» (m-25027373)."""
        return WhatsAppState.verify_now if self._pick_number(connection_id) else None

    @rx.event
    def request_review(self, connection_id: str) -> rx.event.EventHandler | None:
        """«Avisar al equipo de Qualify» on a number's card in «Tus redes» (m-25027373):
        the same support request as before, for that number."""
        return WhatsAppState.request_connection if self._pick_number(connection_id) else None

    def _reset_number_scoped(self) -> None:
        self.connection_banner = ""
        self.profile = EMPTY_PROFILE
        self._fill_form(EMPTY_PROFILE)
        self.profile_loaded_for = ""
        self.profile_loading_for = ""
        self.profile_banner = ""
        self.profile_load_error = ""
        self.qr_codes = []
        self.qr_loaded_for = ""
        self.qr_loading_for = ""
        self.qr_banner = ""
        self.qr_load_error = ""
        self._qr_images = {}

    async def _session_tenant(self) -> tuple[str, UUID | None]:
        auth = await self.get_state(AuthState)
        session_tenant_id = auth.session_tenant_id
        return session_tenant_id, tenant_uuid(session_tenant_id) if session_tenant_id else None

    @rx.event(background=True)
    async def load_numbers(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.is_loading:
                return
            self.is_loading = True
            # Re-read for whoever is in session now (a business switch keeps this
            # state): until it lands, «Tus redes» offers nothing (review N1).
            self.numbers_loaded = False
            self.load_error = ""
            session_tenant_id, tenant_id = await self._session_tenant()
        if tenant_id is None:
            async with self:
                self.is_loading = False
                self.load_error = _NO_SESSION
            return
        try:
            data = await asyncio.to_thread(numbers_for, tenant_id)
        except Exception as exc:  # noqa: BLE001 — any failure shows «Reintentar», never a stuck skeleton
            logger.error("whatsapp numbers load failed: %s", type(exc).__name__)
            async with self:
                self.is_loading = False
                self.load_error = _LOAD_FAILED
            return
        async with self:
            auth = await self.get_state(AuthState)
            raced = session_tenant_id != auth.session_tenant_id
            if raced:
                # a logout/login raced this load; free the guard so the next one runs
                self.is_loading = False
            else:
                self.numbers = data
                self.is_loading = False
                self.numbers_loaded = True
                ids = {n.connection_id for n in data}
                # m-25027373: what the page asked for (`_enter_panel_page`), never the
                # router data of this event, which can still be the previous page's.
                requested = self._requested_number
                if requested in ids and requested != self.selected_connection_id:
                    self.selected_connection_id = requested
                    self._reset_number_scoped()
                if self.selected_connection_id not in ids:
                    self.selected_connection_id = data[0].connection_id if data else ""
                    self._reset_number_scoped()
                # m-25143230 (review C4): «Resultados › WhatsApp» opened without a number
                # of this business in its address, and there is a choice: write the one
                # shown, so a reload or a shared link stays on it.
                name_it = self._on_results and len(data) > 1 and requested not in ids
                if name_it:
                    self._requested_number = self.selected_connection_id
                shown = self.selected_connection_id
        if raced:
            # m-25143230 (review C2): and run it now, for whoever is in session — a page
            # that waits for `numbers_loaded` («Resultados › WhatsApp») would otherwise
            # wait forever (its `enter_results` cleared the flag for THIS load).
            yield WhatsAppState.load_numbers
            return
        if name_it:
            yield rx.call_script(replace_url_keep_hash_script(activity_url(shown)))

        # m-25029798: Chats is only the number's list here; a chat (and its drawers)
        # opens in «Por responder» — an old chat address was redirected there already.
        # m-25027373: only on a panel page — «Tus redes» reads the numbers alone.
        if not self._panel_page:
            return
        if self.active_tab == "menu":
            from .whatsapp_menu_state import WhatsAppMenuState

            yield WhatsAppMenuState.restore_flow
        elif self.active_tab == "campanas":
            from .whatsapp_campaigns_state import WhatsAppCampaignsState

            yield WhatsAppCampaignsState.ensure_loaded
            if flow_param(self.router.url.query_parameters, "promocion", 3):
                yield WhatsAppCampaignsState.restore_flow
        elif self.active_tab == "plantillas":
            from .whatsapp_templates_state import WhatsAppTemplatesState

            yield WhatsAppTemplatesState.ensure_loaded
            if flow_param(self.router.url.query_parameters, "mensaje-aprobado", 4):
                yield WhatsAppTemplatesState.restore_flow

    # ==================================================================================
    # Conexión
    # ==================================================================================

    @rx.event(background=True)
    async def verify_now(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Verificar ahora»: `/debug_token` + `GET /{PHONE_NUMBER_ID}`, then reload the
        numbers so the card shows what Meta said. Manual only — no timer calls this."""
        async with self:
            if self.verifying or not self.selected_connection_id:
                return
            self.verifying = True
            self.connection_banner = ""
            connection_id = self.selected_connection_id
            _session, tenant_id = await self._session_tenant()
        if tenant_id is None:
            async with self:
                self.verifying = False
                self.connection_banner, self.connection_banner_tone = _NO_SESSION, "error"
            return
        try:
            healthy = await verify_number(tenant_id, UUID(connection_id))
        except (WhatsAppApiError, UnknownWhatsAppNumber) as exc:
            message, tone = _graph_banner(exc)
            async with self:
                self.verifying = False
                self.connection_banner, self.connection_banner_tone = message, tone
            yield WhatsAppState.load_numbers
            yield WhatsAppState.refresh_connection_cards
            return
        except _INFRA_ERRORS as exc:
            logger.error("whatsapp verify failed: %s", type(exc).__name__)
            async with self:
                self.verifying = False
                self.connection_banner, self.connection_banner_tone = _VERIFY_FAILED, "error"
            return
        async with self:
            self.verifying = False
            if healthy:
                self.connection_banner, self.connection_banner_tone = _VERIFY_OK, "ok"
            else:
                self.connection_banner, self.connection_banner_tone = _VERIFY_DEGRADED, "warn"
        yield WhatsAppState.load_numbers
        yield WhatsAppState.refresh_connection_cards

    @rx.event
    def refresh_connection_cards(self) -> rx.event.EventHandler:
        """m-25027373 (review C1): «Verificar ahora» on a card of «Tus redes» can degrade
        the connection; the card's own badge, notice and «Última comprobación» come from
        `ConnectionsState`, so re-read them too (a no-op cost elsewhere: one query)."""
        from .connections_state import ConnectionsState  # noqa: PLC0415 — import cycle

        return ConnectionsState.load_connections

    # ==================================================================================
    # Perfil
    # ==================================================================================

    def _fill_form(self, profile: BusinessProfileVM) -> None:
        self.form_about = profile.about
        self.form_address = profile.address
        self.form_description = profile.description
        self.form_email = profile.email
        self.form_website_1 = profile.website_1
        self.form_website_2 = profile.website_2
        self.form_vertical = profile.vertical

    @rx.event
    def set_profile_field(self, field: str, value: str) -> None:
        """One setter for the seven form fields; anything outside the whitelist is junk."""
        if field in _PROFILE_FIELDS and isinstance(value, str):
            setattr(self, f"form_{field}", value)

    @rx.event
    def reset_profile_form(self) -> None:
        self._fill_form(self.profile)
        self.profile_banner = ""

    @rx.event(background=True)
    async def ensure_profile_loaded(self) -> AsyncIterator[rx.event.EventSpec]:
        if await self._load_profile(force=False):
            yield WhatsAppState.load_numbers

    @rx.event(background=True)
    async def reload_profile(self) -> AsyncIterator[rx.event.EventSpec]:
        if await self._load_profile(force=True):
            yield WhatsAppState.load_numbers

    async def _load_profile(self, *, force: bool) -> bool:
        """Returns True when Meta rejected the token (the number got degraded)."""
        async with self:
            connection_id = self.selected_connection_id
            if not connection_id or self.profile_loading_for == connection_id:
                return False
            if not force and self.profile_loaded_for == connection_id:
                return False
            self.profile_loading_for = connection_id
            self.profile_load_error = ""
            _session, tenant_id = await self._session_tenant()
        if tenant_id is None:
            async with self:
                self.profile_loading_for = ""
                self.profile_load_error = _NO_SESSION
            return False
        try:
            profile = await load_profile(tenant_id, UUID(connection_id))
        except (WhatsAppApiError, UnknownWhatsAppNumber, *_INFRA_ERRORS) as exc:
            if not isinstance(exc, (WhatsAppApiError, UnknownWhatsAppNumber)):
                logger.error("whatsapp profile load failed: %s", type(exc).__name__)
            message, _tone = _graph_banner(exc)
            async with self:
                if self.selected_connection_id == connection_id:
                    self.profile_loading_for = ""
                    self.profile_load_error = message
            return _is_auth(exc)
        async with self:
            if self.selected_connection_id != connection_id:
                return False  # the operator switched numbers while Meta answered
            self.profile = profile
            self._fill_form(profile)
            self.profile_loaded_for = connection_id
            self.profile_loading_for = ""
        return False

    @rx.event(background=True)
    async def save_profile_form(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.profile_saving or not self.selected_connection_id:
                return
            form = ProfileForm(
                about=self.form_about,
                address=self.form_address,
                description=self.form_description,
                email=self.form_email,
                website_1=self.form_website_1,
                website_2=self.form_website_2,
                vertical=self.form_vertical,
            )
            problem = validate_profile_form(form)
            if problem:
                self.profile_banner, self.profile_banner_tone = problem, "warn"
                return
            self.profile_saving = True
            self.profile_banner = ""
            connection_id = self.selected_connection_id
            _session, tenant_id = await self._session_tenant()
        if tenant_id is None:
            async with self:
                self.profile_saving = False
                self.profile_banner, self.profile_banner_tone = _NO_SESSION, "error"
            return
        try:
            await save_profile(tenant_id, UUID(connection_id), form)
        except ValueError:
            # The client's own limit check — `validate_profile_form` should have caught
            # it first; the English message is for engineers and is not shown.
            async with self:
                self.profile_saving = False
                self.profile_banner = (
                    "Revisa los datos del perfil: alguno supera lo que WhatsApp admite."
                )
                self.profile_banner_tone = "warn"
            return
        except (WhatsAppApiError, UnknownWhatsAppNumber, *_INFRA_ERRORS) as exc:
            if not isinstance(exc, (WhatsAppApiError, UnknownWhatsAppNumber)):
                logger.error("whatsapp profile save failed: %s", type(exc).__name__)
            message, tone = _graph_banner(exc)
            async with self:
                self.profile_saving = False
                self.profile_banner, self.profile_banner_tone = message, tone
            if _is_auth(exc):
                yield WhatsAppState.load_numbers
            return
        # m-24945889: «Cómo llegar» sends this same address (and the business's name)
        await self._sync_directions_address(tenant_id, connection_id, form.address)
        async with self:
            self.profile_saving = False
            self.profile_banner, self.profile_banner_tone = _PROFILE_SAVED, "ok"
        if await self._load_profile(force=True):
            yield WhatsAppState.load_numbers

    async def _sync_directions_address(
        self, tenant_id: UUID, connection_id: str, address: str
    ) -> None:
        """Keep the number's copy of the address current (`DirectionsService.set_address`).
        A failure only costs «Cómo llegar» a stale address: logged, the save stands."""
        from .whatsapp_location_provider import sync_address  # noqa: PLC0415
        from .whatsapp_vm import NO_VERIFIED_NAME  # noqa: PLC0415

        async with self:
            verified = self.selected_number.verified_name
        name = verified if verified and verified != NO_VERIFIED_NAME else None
        try:
            await asyncio.to_thread(sync_address, tenant_id, UUID(connection_id), address, name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("whatsapp directions address sync failed: %s", type(exc).__name__)

    @rx.event
    async def handle_photo_upload(self, files: list[rx.UploadFile]) -> rx.event.EventSpec | None:
        """Foreground (it receives the files), parks the bytes backend-side and chains
        the background upload."""
        if not files or not self.selected_connection_id or self.photo_uploading:
            return None
        upload = files[0]
        try:
            data = await upload.read()
        except Exception:
            self.profile_banner, self.profile_banner_tone = _PHOTO_INVALID, "warn"
            return None
        name = upload.name or "perfil.jpg"
        content_type = (getattr(upload, "content_type", None) or "").lower()
        if content_type not in _PHOTO_TYPES:
            content_type = (mimetypes.guess_type(name)[0] or "").lower()
        if content_type not in _PHOTO_TYPES or not data or len(data) > _PHOTO_MAX_BYTES:
            self.profile_banner, self.profile_banner_tone = _PHOTO_INVALID, "warn"
            return None
        self._pending_photo = (data, content_type)
        return WhatsAppState.upload_pending_photo

    @rx.event(background=True)
    async def upload_pending_photo(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            pending = self._pending_photo
            self._pending_photo = None
            if pending is None or self.photo_uploading or not self.selected_connection_id:
                return
            self.photo_uploading = True
            self.profile_banner = ""
            connection_id = self.selected_connection_id
            _session, tenant_id = await self._session_tenant()
        if tenant_id is None:
            async with self:
                self.photo_uploading = False
                self.profile_banner, self.profile_banner_tone = _NO_SESSION, "error"
            return
        data, content_type = pending
        try:
            await set_profile_picture(tenant_id, UUID(connection_id), data, content_type)
        except ProfilePictureUploadNotConfigured:
            logger.error("whatsapp photo upload is not configured (app id / upload client)")
            async with self:
                self.photo_uploading = False
                self.profile_banner, self.profile_banner_tone = _PHOTO_NOT_CONFIGURED, "warn"
            return
        except ValueError:
            async with self:
                self.photo_uploading = False
                self.profile_banner, self.profile_banner_tone = _PHOTO_INVALID, "warn"
            return
        except (WhatsAppApiError, UnknownWhatsAppNumber, *_INFRA_ERRORS) as exc:
            if not isinstance(exc, (WhatsAppApiError, UnknownWhatsAppNumber)):
                logger.error("whatsapp photo upload failed: %s", type(exc).__name__)
            message, tone = _graph_banner(exc)
            async with self:
                self.photo_uploading = False
                self.profile_banner, self.profile_banner_tone = message, tone
            if _is_auth(exc):
                yield WhatsAppState.load_numbers
            return
        async with self:
            self.photo_uploading = False
            self.profile_banner, self.profile_banner_tone = _PHOTO_SAVED, "ok"
        if await self._load_profile(force=True):
            yield WhatsAppState.load_numbers

    # ==================================================================================
    # QR
    # ==================================================================================

    @rx.event
    def set_qr_channel(self, channel: str | list[str]) -> None:
        if isinstance(channel, str):
            self.qr_channel = channel

    @rx.event
    def set_qr_text(self, value: str) -> None:
        self.qr_text = value

    def _with_images(self, codes: list[QrCodeVM]) -> list[QrCodeVM]:
        """Re-attach the PNG Meta returned at create time to codes the list omits it for."""
        merged: list[QrCodeVM] = []
        for qr in codes:
            image = qr.image_url or self._qr_images.get(qr.code, "")
            merged.append(
                qr
                if image == qr.image_url
                else QrCodeVM(
                    code=qr.code,
                    prefilled_message=qr.prefilled_message,
                    deep_link_url=qr.deep_link_url,
                    image_url=image,
                    channel_label=qr.channel_label,
                )
            )
        return merged

    @rx.event(background=True)
    async def ensure_qr_loaded(self) -> AsyncIterator[rx.event.EventSpec]:
        if await self._load_qr(force=False):
            yield WhatsAppState.load_numbers

    @rx.event(background=True)
    async def reload_qr(self) -> AsyncIterator[rx.event.EventSpec]:
        if await self._load_qr(force=True):
            yield WhatsAppState.load_numbers

    async def _load_qr(self, *, force: bool) -> bool:
        """Returns True when Meta rejected the token (the number got degraded)."""
        async with self:
            connection_id = self.selected_connection_id
            if not connection_id or self.qr_loading_for == connection_id:
                return False
            if not force and self.qr_loaded_for == connection_id:
                return False
            self.qr_loading_for = connection_id
            self.qr_load_error = ""
            _session, tenant_id = await self._session_tenant()
        if tenant_id is None:
            async with self:
                self.qr_loading_for = ""
                self.qr_load_error = _NO_SESSION
            return False
        try:
            codes = await list_qr_codes(tenant_id, UUID(connection_id))
        except (WhatsAppApiError, UnknownWhatsAppNumber, *_INFRA_ERRORS) as exc:
            if not isinstance(exc, (WhatsAppApiError, UnknownWhatsAppNumber)):
                logger.error("whatsapp qr list failed: %s", type(exc).__name__)
            message, _tone = _graph_banner(exc)
            async with self:
                if self.selected_connection_id == connection_id:
                    self.qr_loading_for = ""
                    self.qr_load_error = message
            return _is_auth(exc)
        async with self:
            if self.selected_connection_id != connection_id:
                return False
            self.qr_codes = self._with_images(codes)
            self.qr_loaded_for = connection_id
            self.qr_loading_for = ""
        return False

    @rx.event(background=True)
    async def create_qr(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.qr_creating or not self.selected_connection_id:
                return
            message = compose_qr_message(self.qr_channel, self.qr_text)
            if not message:
                self.qr_banner, self.qr_banner_tone = _QR_EMPTY, "warn"
                return
            if len(message) > MAX_QR_MESSAGE_CHARS:
                self.qr_banner, self.qr_banner_tone = _QR_TOO_LONG, "warn"
                return
            self.qr_creating = True
            self.qr_banner = ""
            connection_id = self.selected_connection_id
            _session, tenant_id = await self._session_tenant()
        if tenant_id is None:
            async with self:
                self.qr_creating = False
                self.qr_banner, self.qr_banner_tone = _NO_SESSION, "error"
            return
        try:
            qr = await create_qr_code(tenant_id, UUID(connection_id), message)
        except (WhatsAppApiError, UnknownWhatsAppNumber, ValueError, *_INFRA_ERRORS) as exc:
            if isinstance(exc, ValueError):
                notice = (_QR_TOO_LONG, "warn")
            else:
                if not isinstance(exc, (WhatsAppApiError, UnknownWhatsAppNumber)):
                    logger.error("whatsapp qr create failed: %s", type(exc).__name__)
                notice = _graph_banner(exc)
            async with self:
                self.qr_creating = False
                self.qr_banner, self.qr_banner_tone = notice
            if _is_auth(exc):
                yield WhatsAppState.load_numbers
            return
        async with self:
            self.qr_creating = False
            if qr.image_url:
                self._qr_images = {**self._qr_images, qr.code: qr.image_url}
            if self.selected_connection_id == connection_id:
                self.qr_codes = [qr, *[c for c in self.qr_codes if c.code != qr.code]]
            self.qr_text = ""
            self.qr_banner, self.qr_banner_tone = _QR_CREATED, "ok"

    @rx.event(background=True)
    async def delete_qr(self, code: str) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.qr_deleting_code or not self.selected_connection_id:
                return
            if code not in {c.code for c in self.qr_codes}:
                return  # arrived over the wire; only codes on screen can be deleted
            self.qr_deleting_code = code
            self.qr_banner = ""
            connection_id = self.selected_connection_id
            _session, tenant_id = await self._session_tenant()
        if tenant_id is None:
            async with self:
                self.qr_deleting_code = ""
                self.qr_banner, self.qr_banner_tone = _NO_SESSION, "error"
            return
        try:
            await delete_qr_code(tenant_id, UUID(connection_id), code)
        except (WhatsAppApiError, UnknownWhatsAppNumber, *_INFRA_ERRORS) as exc:
            if not isinstance(exc, (WhatsAppApiError, UnknownWhatsAppNumber)):
                logger.error("whatsapp qr delete failed: %s", type(exc).__name__)
            message, tone = _graph_banner(exc)
            async with self:
                self.qr_deleting_code = ""
                self.qr_banner, self.qr_banner_tone = message, tone
            if _is_auth(exc):
                yield WhatsAppState.load_numbers
            return
        async with self:
            self.qr_deleting_code = ""
            self.qr_codes = [c for c in self.qr_codes if c.code != code]
            self._qr_images = {k: v for k, v in self._qr_images.items() if k != code}
            self.qr_banner, self.qr_banner_tone = _QR_DELETED, "ok"
