import asyncio
import contextlib
import logging

import reflex as rx
from qualify_api.auth import LEGACY_SIGNUP_ROUTE, SIGNUP_ROUTE
from qualify_api.creative import media_thumbnails
from qualify_api.creative.queue_dispatch import warn_if_inline
from qualify_api.http.effect_preview_routes import router as effect_preview_router
from qualify_api.planner.embedded import calendar_worker
from qualify_api.runtime_metrics import measure_runtime

from .ad_forms_page import ad_forms_index
from .ad_forms_state import AdFormsState
from .ad_month_plan_state import AdMonthPlanState
from .ad_results_page import ad_result_detail_index, ad_results_index
from .ad_results_state import AdResultsState
from .approved_page import approved_index
from .auth_pages import (
    brand_start_index,
    choose_business_index,
    forgot_index,
    login_index,
    reset_index,
    signup_index,
    switch_business_index,
)
from .auth_state import BRAND_START_ROUTE, RESET_ROUTE, AuthState
from .avatar_proxy import avatar_api
from .brand_kit_editor import BrandEditState, brand_edit_index
from .brand_minimal import BrandMinimalState, brand_minimal_index
from .brand_style_choice_page import style_choice_index
from .brand_style_choice_state import StyleChoiceState
from .business_info_page import business_info_index
from .business_info_state import BusinessInfoState
from .business_switch import SWITCH_ROUTE
from .business_vm import CHOOSE_ROUTE, CHOOSE_TAB_TITLE
from .campaign_state import CampaignState
from .canva_pages import canva_callback_index, canva_return_index
from .canva_state import CanvaState
from .catalog_page import catalog_index
from .catalog_state import CatalogState
from .chat_settings_page import chat_settings_index
from .chat_settings_state import ChatSettingsState
from .clip_made_edit_state import ClipMadeEditState  # noqa: F401 (registers the state at start-up)
from .clip_made_editor_state import ClipMadeEditorState
from .clip_parts_wait_state import ClipPartsWaitState  # noqa: F401 (registers the state at start-up)
from .clip_wait_state import ClipWaitState  # noqa: F401 (registers the state at start-up)
from .connections_page import connections_index
from .connections_state import ConnectionsState
from .create_gallery_state import CreateGalleryState
from .creative_pages import (
    create_index,
    draft_detail_index,
    drafts_index,
)
from .creative_state import CreativeState
from .creative_wizard_pages import (
    BrandConnectState,
    BrandWizardState,
    brand_connect_index,
    brand_connect_setup_index,
    brand_manual_index,
)
from .creator_sheet_page import creator_sheet_index
from .creators_compare_page import creators_compare_index
from .creators_page import creators_index
from .creators_state import CreatorsCompareState, CreatorSheetState, CreatorsState
from .data_post_page import data_post_index
from .data_post_vm import DATA as DATA_POSTS
from .event_metrics import install as install_event_metrics
from .final_review_state import FinalReviewState
from .gallery_state import GalleryState
from .home_page import home_index
from .home_state import HomeState
from .investment_profile_page import investment_profile_index
from .investment_profile_state import InvestmentProfileState
from .monthly_post_state import MonthlyPostState
from .not_found_page import not_found_index
from .page_metadata import QualifyApp
from .piece_download import router as piece_download_router
from .pinterest_state import PinterestState
from .planner_back import WeekBackState
from .planner_page import planner_index
from .planner_state import PlannerState
from .promotion_page import promotion_index
from .promotion_state import PromotionState
from .publish_hub_state import PublishHubState
from .publishing_page import publish_index
from .publishing_state import PublishState
from .r2_media import router as r2_media_router
from .responder_page import legacy_redirect, responder_index
from .responder_state import ResponderState
from .results_page import results_index
from .results_state import ResultsState
from .seasonal_media import router as seasonal_media_router
from .seasonal_state import SeasonalState
from .settings_page import settings_index
from .signals_page import signals_index
from .stale_notice import StaleNoticeState
from .startup_gc import freeze_startup_objects
from .state_keepalive import install as install_state_keepalive
from .styleguide_page import StepsDemoState, styleguide_index, styleguide_steps
from .tab_relink import install as install_tab_relink
from .tiktok_state import TikTokConnectionsState, TikTokDraftState
from .ui.drawer_history import DRAWER_HISTORY
from .ui.layout import ASSIST_POP_HOOK
from .ui.window_focus import WINDOW_FOCUS
from .upload_route import upload_fallback
from .variations_state import VariationsState
from .voice_lab import VoiceLabState
from .whatsapp_menu_autosave_ui import LAST_LETTERS_HEAD
from .whatsapp_page import (
    whatsapp_activity_index,
    whatsapp_closed_index,
    whatsapp_index,
    whatsapp_payments_index,
    whatsapp_profile_index,
    whatsapp_promotions_index,
    whatsapp_qr_index,
    whatsapp_settings_index,
)
from .whatsapp_state import WhatsAppState

# QUA-99 latency follow-up: this app never configured Python's logging at all before
# now — `logging.getLogger(__name__).info(...)` calls anywhere in the codebase (e.g.
# `qualify_api.publishing.service`'s per-stage timing) were silently dropped, because
# the root logger's default level is WARNING and nothing had ever attached a handler.
# Verified 2026-09-10: a real, settled carousel publish left zero trace in the log
# despite the instrumentation already being in the code. `basicConfig` here is what
# turns that instrumentation into something actually visible in `reflex_*.log`/stdout.
# Third-party libraries this app depends on are explicitly quieted back down — without
# this, INFO-level app visibility comes with httpx logging every Meta request line and
# botocore/sqlalchemy adding their own noise, drowning out the one thing this exists to
# surface.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
for _noisy_logger in ("httpx", "httpcore", "botocore", "boto3", "urllib3", "sqlalchemy.engine"):
    logging.getLogger(_noisy_logger).setLevel(logging.WARNING)

# QUA-49: the Dashboard de Menciones no longer depends on the local SQLite mock
# (`db.py`/`models.py`/`seed_data.py`) — its data comes from the real `mentions` backend
# via `state.py`/`mentions_provider.py`. Those files stay on disk (still useful for a
# quick manual demo or a future fixture), just no longer wired into the app's boot path.


# m-24946266: a live tab's saved state is refreshed on disk instead of being purged an
# hour after it was last written, so a worker restart (OOM, deploy) keeps the login.
install_state_keepalive()
# m-25384399: a tab that comes back before the server noticed it left (Atrás while loading,
# a change of network) keeps its session instead of being taken for a duplicate.
install_tab_relink()
# m-25398459: time and bytes per event. Before `rx.App` is built: it keeps the socket's
# serializer it finds. Nothing is touched unless QUALIFY_RUNTIME_METRICS is on.
install_event_metrics()


# R2-only media for the draft screen (`r2_media.py`), on the same backend FastAPI app the
# avatar proxy already mounts through `api_transformer`.
avatar_api.include_router(r2_media_router)
# m-24976895: previews of the brand's seasonal stickers and videos (own token namespace)
avatar_api.include_router(seasonal_media_router)
# «Descargar todo» (m-24828908): a piece as a .zip, same backend app (`piece_download.py`).
avatar_api.include_router(piece_download_router)
# m-25120474: the effects' «Así se ve» video, read-only from R2 `platform/effects/`.
avatar_api.include_router(effect_preview_router)


# Type faces + the `--q-*` tokens (assets/qualify.css) layer on top of the Radix theme
# configured in rxconfig.py. See docs/design-system.md.
_FONTS = (
    "https://fonts.googleapis.com/css2"
    "?family=IBM+Plex+Mono:wght@400;500"
    "&family=IBM+Plex+Sans:wght@400;500;600;700"
    "&display=swap"
)
app = QualifyApp(
    # The design system (tokens, Liquid Glass bridge + Radix skin, shell, primitives)
    # first; then one sheet per domain, each owned by its migration batch (plan D10).
    stylesheets=[
        _FONTS,
        "/qualify.css",
        "/qualify-planner.css",
        "/qualify-brand.css",
        "/qualify-publish.css",
        "/qualify-inbox.css",
        "/qualify-listen.css",
        "/qualify-creative.css",
    ],
    html_lang="es",
    # Bug reported 2026-08-25, revised same day: bottom-right (Sonner's own default)
    # is the preferred position after all — the actual complaint was that it was easy
    # to miss there, not that the corner itself was wrong. Fixed two ways instead of
    # by relocating it: the "Built with Reflex" badge that used to sit in the same
    # corner is now disabled (rxconfig.py), and the toast itself gets an attention
    # cue on entrance — see `q-pop` on `[data-sonner-toast]` in assets/qualify.css.
    toaster=rx.toast.provider(position="bottom-right", close_button=True),
    # The creator-discovery cards' pictures (`avatar_proxy.py`): a FastAPI app mounted
    # on the same backend, so the browser never touches a vendor's signed URL.
    # CM-9 (m-24957283): then `/_upload/<key>` falls back to R2 for an upload that is no
    # longer on the volume (`upload_route.py`) — wrapping the whole app, so it runs first.
    api_transformer=[avatar_api, upload_fallback],
    # The Brand Kit deck's pointer drag (`assets/deck-drag.js`) and the influence
    # ranking's (`assets/rank-drag.js`): plain DOM, delegated at the document, so they
    # are loaded once here rather than per page. These go through react-helmet, which
    # only injects them on Reflex >= 0.9.9 (`defer=False`); a venv left at 0.9.7 shows
    # them missing in dev while production (lock: 0.9.12) is fine — measured
    # 2026-10-08, PR #101. The sidebar's `assets/glass-nav.js` is loaded by the rail
    # itself (`ui.layout.sidebar`, an async `<script>` React hoists), independent of
    # the Reflex version.
    head_components=[
        # inline and first: it must listen before the router does (m-25249767)
        rx.el.script(ASSIST_POP_HOOK + DRAWER_HISTORY),
        # m-25434920: a closed window gives the focus back; an opened chat takes it
        rx.el.script(WINDOW_FOCUS),
        # the last letters typed in the menu editor: before Reflex hangs up
        rx.el.script(LAST_LETTERS_HEAD),
        rx.script(src="/deck-drag.js"),
        rx.script(src="/rank-drag.js"),
        # m-25453527: around an open chat, the list shows its row and the reply tools follow
        # the keyboard
        rx.script(src="/inbox-chat.js"),
        # m-24842964 (NAV-7): Reflex's own viewport meta plus `viewport-fit=cover`, so
        # `env(safe-area-inset-*)` reports the gesture bar and the phone's bottom bar
        # sits above it (docs/design-system.md §4.4). Declaring a viewport meta here is
        # what makes Reflex skip its default one — never two in the head.
        rx.el.meta(
            name="viewport",
            content="width=device-width, initial-scale=1, viewport-fit=cover",
        ),
    ],
)


# QUA-111: with QUALIFY_CALENDAR_WORKER=embedded the calendar worker runs INSIDE the
# backend process and publishes for real; it is off unless set (m-25398449). Unless
# restricted, it serves every tenant with a connected account, discovered on each tick;
# `qualify_api.planner.embedded` documents the settings. Several backend processes, or the
# app plus a CLI worker, are safe together (claim + locks + idempotency).
@app.register_lifespan_task
@contextlib.asynccontextmanager
async def calendar_worker_lifespan():
    worker = calendar_worker()
    worker.start()
    try:
        yield
    finally:
        await asyncio.to_thread(worker.stop)


# m-24993021: with QUALIFY_CREATIVE_DISPATCHER unset or `inline`, generation runs in this
# process and the parts of a video by parts are never created (only creative-worker's
# pipeline creates them). Said once per backend process at startup, not per request.
@app.register_lifespan_task
@contextlib.asynccontextmanager
async def creative_dispatcher_lifespan():
    warn_if_inline(logging.getLogger("Qualify.creative_dispatcher"))
    yield


# m-25398455: how long work waits for a thread and how late the event loop runs. Observation
# only, and nothing at all unless QUALIFY_RUNTIME_METRICS is on (production).
@app.register_lifespan_task
@contextlib.asynccontextmanager
async def runtime_metrics_lifespan():
    async with measure_runtime(service="reflex"):
        yield


# m-25435858: on stop, drop the thumbnails still queued; only the one rendering is waited for.
@app.register_lifespan_task
@contextlib.asynccontextmanager
async def thumbnail_renderer_lifespan():
    media_thumbnails.start()
    try:
        yield
    finally:
        media_thumbnails.shutdown()


# m-25414577: full garbage collections stop walking what start-up loaded. Keep it the LAST
# lifespan registered: they are entered in that order, all of them before the first request.
# Synchronous on purpose, nothing is served yet.
@app.register_lifespan_task
@contextlib.asynccontextmanager
async def startup_gc_lifespan():
    freeze_startup_objects()
    yield


# Living style guide: static, no tenant data, so it needs no session. Not linked from
# the sidebar on purpose — it is for whoever builds screens, not for the business.
app.add_page(styleguide_index, route="/design", title="Qualify · Design system")

# m-24840374: the app's own 404, in place of Reflex's default. The route is Reflex's
# 404 slug; the client router shows it for any unknown path, and the export's
# 404.html (Caddy's `try_files` fallback) is the SPA shell that renders it. No session
# needed: the button goes to `/`, which routes every visitor on its own.
app.add_page(not_found_index, route="/404", title="Esta página no existe · Qualify")
# PASOS-2 (m-24852241): the step frame's live sample; `enter` reads `?paso=` on load and
# on the browser's «atrás», so each step has its own address.
app.add_page(
    styleguide_steps,
    route="/design/pasos",  # styleguide_page.STEPS_DEMO_ROUTE
    title="Qualify · Flujo por pasos",
    on_load=StepsDemoState.enter,
)

# Auth screens (QUA-66). An authenticated session skips them straight to the app.
# m-25419925: a tab opened before Reflex 0.12 ends in one of them at the deploy, and must load
# again before the client logs in (`reload_old_page`, removable once no tab is that old).
app.add_page(
    login_index,
    route="/login",
    on_load=[AuthState.redirect_if_authenticated, AuthState.reload_old_page],
    title="Qualify · Entrar",
)
# ADR 43 · S3 (m-24849190): a login with 2+ businesses chooses one here before any page
# opens; S4 (m-24849191): «Cambiar de negocio» lands on /cambiar in a NEW Reflex state.
app.add_page(
    choose_business_index,
    route=CHOOSE_ROUTE,
    on_load=AuthState.enter_business_choice,
    title=CHOOSE_TAB_TITLE,
)
app.add_page(
    switch_business_index,
    route=SWITCH_ROUTE,
    on_load=AuthState.enter_switch,
    title="Qualify · Cambiando de negocio",
)
# The signup lives at /registro (founder rule 2026-10-21: no English a client sees, and the
# invite link shows this path). /signup stays as an alias of the same page: invite links
# already emailed with it are valid for 7 days, and `enter_signup` reads both parameters.
for _signup_route in (SIGNUP_ROUTE, LEGACY_SIGNUP_ROUTE):
    app.add_page(
        signup_index,
        route=_signup_route,
        on_load=[AuthState.enter_signup, AuthState.reload_old_page],
        title="Qualify · Registrar negocio",
    )
# Forgotten password (2026-10-06): /forgot mails the provider's recovery link, which
# lands on /reset (that URL must be in Supabase's Redirect URLs allow list). /reset is
# NOT bounced for a logged-in session: the link may be opened in a browser that is in.
app.add_page(
    forgot_index,
    route="/forgot",
    on_load=[AuthState.redirect_if_authenticated, AuthState.reload_old_page],
    title="Qualify · Recuperar contraseña",
)
app.add_page(
    reset_index,
    route=RESET_ROUTE,
    on_load=AuthState.enter_reset,
    title="Qualify · Nueva contraseña",
)
# The Brand Kit before login (§ request 2026-10-02): its first view asks for the email
# the kit is saved to; from there the Brand Kit's pages accept that pre-login draft
# (`AuthState.require_brand_access`) and the signup with the same email adopts it.
app.add_page(
    brand_start_index,
    route=BRAND_START_ROUTE,
    on_load=[AuthState.enter_brand_start, AuthState.reload_old_page],
    title="Qualify · Crea tu marca",
)

# Every business page requires a session: `require_login` runs FIRST in each on_load
# chain and redirects to /login when there is none. The loads behind it also refuse on
# their own when no tenant is present — the guard is UX, RLS + AuthState is the wall.
# m-24842962 (NAV-4, N2): `/` is Inicio — login, a finished brand and the old storefront
# link all land here. An anonymous visitor is still sent to the Brand Kit's first view.
app.add_page(
    home_index,
    route="/",
    on_load=[AuthState.require_login_or_brand_start, HomeState.load],
    title="Qualify · Inicio",
)
# m-24843003 (RESULTADOS-5): «¿cómo me va?» in one place — Redes · WhatsApp · Tu página
# web · Quién habla de ti, each tab with its own `?tab=` (N5). `enter_page` reads the tab
# and starts only that tab's load.
app.add_page(
    results_index,
    route="/resultados",
    on_load=[AuthState.require_login, ResultsState.enter_page],
    title="Qualify · Resultados",
)


# Menciones and Tu página web became tabs of Resultados (founder decision 1, 2026-10-23).
# Their old routes stay so saved links do not break (ux-guia-navegacion §3): they only
# redirect, keeping the query string (`/menciones?sentimiento=negativas` still filters).
def _results_redirect() -> rx.Component:
    return rx.fragment()


app.add_page(
    _results_redirect,
    route="/menciones",
    on_load=ResultsState.redirect_mentions,
    title="Qualify · Resultados",
    context={"metadata_route": "/resultados"},
)
app.add_page(
    _results_redirect,
    route="/clarity",
    on_load=ResultsState.redirect_clarity,
    title="Qualify · Resultados",
    context={"metadata_route": "/resultados"},
)
app.add_page(
    connections_index,
    route="/connections",
    on_load=[
        AuthState.require_login,
        ConnectionsState.read_connect_result,
        ConnectionsState.load_connections,
        TikTokConnectionsState.read_connect_result,  # m-24921091
        TikTokConnectionsState.load,
        PinterestState.load,
        # m-25027373 (BU-A10): «Tu número › Estado» is each WhatsApp number's card here.
        WhatsAppState.enter_connections,
    ],
    title="Qualify · Tus redes",
)
# m-25027373: the number's «Actividad», reached from its card in «Tus redes». Since
# m-25143230 it lives in «Resultados › WhatsApp»: this address only redirects there.
app.add_page(
    whatsapp_activity_index,
    route="/connections/whatsapp/actividad",
    on_load=[AuthState.require_login, WhatsAppState.enter_page],
    # Where it lands: Resultados' WhatsApp tab title and description (review C3).
    title="Qualify · Resultados de WhatsApp",
    context={"metadata_route": "/resultados"},
)
# WA-12: the WhatsApp module. Since m-25027373 it draws nothing: `enter_page` loads
# nothing and the page's history handler sends every address of it to its new place.
app.add_page(
    whatsapp_index,
    route="/whatsapp",
    on_load=[AuthState.require_login, WhatsAppState.enter_page],
    title="Qualify · WhatsApp",
)
# m-25017862 (D3): «Promociones por WhatsApp», the promotions panels on their own menu
# entry next to «Anuncios». Same state and loader; `enter_page` reads `?sub=` here, and
# on `/whatsapp` redirects an old promotions address to this route.
app.add_page(
    whatsapp_promotions_index,
    route="/whatsapp/promociones",
    on_load=[AuthState.require_login, WhatsAppState.enter_page],
    title="Qualify · Promociones por WhatsApp",
)
# m-25017861 (decision D1): «Ajustes de chats», what the owner prepares once, apart from
# the messages. The hub, the same hub with an Instagram account's «Preguntas iniciales»
# open (`?cuenta=`), and «Tu menú de bienvenida» — served by `WhatsAppState`, which on
# `/whatsapp` redirects an old `?tab=respuesta` / `?tab=menu` address here.
app.add_page(
    chat_settings_index,
    route="/chats/ajustes",
    on_load=[AuthState.require_login, ChatSettingsState.enter_page],
    title="Qualify · Ajustes de chats",
)
app.add_page(
    chat_settings_index,
    route="/chats/ajustes/instagram",
    on_load=[AuthState.require_login, ChatSettingsState.enter_page],
    title="Qualify · Ajustes de chats",
)
app.add_page(
    whatsapp_settings_index,
    route="/chats/ajustes/whatsapp",
    on_load=[AuthState.require_login, WhatsAppState.enter_page],
    title="Qualify · Tu menú de bienvenida",
)
# m-25027373 (BU-A10): «Tu número»'s Perfil, Códigos QR and Formas de pago, now pages
# of «Ajustes de chats» — the same `WhatsAppState` and loader as the menu's page.
app.add_page(
    whatsapp_profile_index,
    route="/chats/ajustes/whatsapp/perfil",
    on_load=[AuthState.require_login, WhatsAppState.enter_page],
    title="Qualify · Perfil de tu WhatsApp",
)
app.add_page(
    whatsapp_qr_index,
    route="/chats/ajustes/whatsapp/codigos-qr",
    on_load=[AuthState.require_login, WhatsAppState.enter_page],
    title="Qualify · Códigos QR",
)
app.add_page(
    whatsapp_closed_index,
    route="/chats/ajustes/whatsapp/cuando-estas-cerrado",
    on_load=[AuthState.require_login, WhatsAppState.enter_page],
    title="Qualify · Cuando estás cerrado",
)
app.add_page(
    whatsapp_payments_index,
    route="/chats/ajustes/formas-de-pago",
    on_load=[AuthState.require_login, WhatsAppState.enter_page],
    title="Qualify · Formas de pago",
)
app.add_page(
    publish_index,
    route="/publish",
    # QUA-113: Publicaciones and Stories are two flows of this one page. Only the
    # Publicaciones accounts load here; `enter_publish_page` reads `?flow=`, and loads
    # the Stories accounts only when the visit starts on Stories (otherwise the first
    # switch to Stories does it).
    on_load=[
        AuthState.require_login,
        PublishState.load_active_connections,
        PublishHubState.enter_publish_page,
    ],
    title="Qualify · Publicar ahora",
)
# m-24842990 (ATENDER-1, founder decision 3): one «Por responder» with a tab per channel
# (`?tab=`). `enter_page` reads the tab and loads only its list (Comentarios, the private
# inbox, the commercial queries, the leads), plus the pending counts.
app.add_page(
    responder_index,
    route="/responder",
    on_load=[AuthState.require_login, ResponderState.enter_page],
    title="Qualify · Por responder",
)
# The old addresses of those lists stay as compatibility routes so saved links do not
# break (ux-guia-navegacion §3): each only redirects to its tab, keeping its query
# (`/conversations?consulta=<id>` lands on that card in «Quieren comprar»). Their titles
# stay while the menu (NAV lane) still names them.
app.add_page(
    legacy_redirect,
    route="/inbox",
    on_load=ResponderState.redirect_legacy,
    title="Qualify · Comentarios",
)
app.add_page(
    legacy_redirect,
    route="/conversations",
    on_load=ResponderState.redirect_legacy,
    title="Qualify · Conversaciones",
)
app.add_page(
    legacy_redirect,
    route="/leads",
    on_load=ResponderState.redirect_legacy,
    title="Qualify · Clientes interesados",
)
# The «Pronto» screen of the menu (N10, NAV-1 m-24842957): static, no load beyond the
# session gate; it says what is coming and links to something that works today.
app.add_page(
    signals_index,
    route="/signals",
    on_load=[AuthState.require_login],
    title="Qualify · Oportunidades",
)
# Creadores (Delivery 1, m-24946129 / m-24946132). A business off the switch
# (`QUALIFY_CREATORS_TENANTS`, docs/diseno-modulo-creadores.md §11) still sees «Pronto»
# here; the load only reads (the one paid call is behind a button). Comparar is
# registered before the sheet so `/creadores/comparar` never reads as a creator id.
app.add_page(
    creators_index,
    route="/creadores",
    on_load=[AuthState.require_login, CreatorsState.load],
    title="Qualify · Creadores",
)
app.add_page(
    creators_compare_index,
    route="/creadores/comparar",
    on_load=[AuthState.require_login, CreatorsCompareState.load],
    title="Qualify · Comparar creadores",
)
app.add_page(
    creator_sheet_index,
    route="/creadores/[creator_id]",
    on_load=[AuthState.require_login, CreatorSheetState.load],
    title="Qualify · Creador",
)
app.add_page(
    settings_index,
    route="/settings",
    on_load=[AuthState.require_session, AuthState.enter_settings],
    title="Qualify · Configuración",
)
# Canva round trip (§ request 2026-09-28): where Canva sends the user back after the
# OAuth consent and after "Return" in its editor. Both work in on_load and redirect to
# /create (the generator); both URLs must be registered in Canva's developer portal.
app.add_page(
    canva_callback_index,
    route="/canva/callback",
    on_load=[AuthState.require_login, CanvaState.finish_connect],
    title="Qualify · Conectando Canva",
)
app.add_page(
    canva_return_index,
    route="/canva/return",
    on_load=[AuthState.require_login, CanvaState.finish_return],
    title="Qualify · Volviendo de Canva",
)

# Brand Content Engine (design §6): /brand is the default entry when the brand is not
# ready. /create is the content generator; its BrandReadiness gate is lifted for now
# (§ request 2026-09-30) — the service still needs a kit and a voice to exist.
# The entry is now a yes/no question (¿tienes redes?, § request 2026-09-09) rather
# than a manual-vs-lookup fork — "Sí" and "No" both end up scraping a profile.
# `clear_entry` forgets a previous "No" answer, so only the answer given NOW decides
# whether the connect flow treats the walk as a fresh start.
# § 2026-10-02: this is the pre-login entry — a guest making their kit. Inside a session
# there is no "Marca": `enter_brand_home` sends a login (and a guest whose kit is
# already finished) to the editor, Negocio → Brand Kit, and a kit left halfway back
# into its wizard.
# m-24848529 (MARCA-4): /brand is «Tu marca» in five steps — the one mandatory path.
# It replaced the «¿Tienes redes?» fork (`brand_choice_index`, left unrouted). Every
# unfinished kit resumes here (`brand_finish._FLOW_ROUTES`), a draft from either old flow
# included: the loads put its data back, `BrandMinimalState.enter` picks the step (and
# sends a finished kit to the editor). The old flows stay routable for «Mejora tu marca».
app.add_page(
    brand_minimal_index,
    route="/brand",
    on_load=[
        AuthState.require_brand_access,
        CreativeState.load_brand,
        CreativeState.load_voice,
        VoiceLabState.load_clone,
        BrandWizardState.load_saved_assets,
        BrandConnectState.load_saved_details,
        BrandMinimalState.enter,
    ],
    title="Qualify · Tu marca",
)

# The "No, todavía no" answer's detour: instructions for creating an Instagram or
# TikTok account before the scraper has anything to read. Purely informational, no
# load beyond the session gate — Continuar hands off to /brand/connect itself.
app.add_page(
    brand_connect_setup_index,
    route="/brand/connect/setup",
    on_load=[AuthState.require_brand_access],
    title="Qualify · Primero, tu red social",
)

# The nine-step manual flow. No longer linked from the /brand fork (§ request
# 2026-09-09 — every kit now starts from a scraped profile), left routable directly:
# it also replaced the accordion screen in routing only (`creative_pages.brand_index`
# is left untouched in the code and simply has no route — re-adding it is one
# `app.add_page` call, no rewrite).
app.add_page(
    brand_manual_index,
    route="/brand/manual",
    # `resume` runs LAST on purpose: it decides the opening step by reading the kit, so
    # it has to see what `load_brand` just put there.
    on_load=[
        AuthState.require_brand_access,
        CreativeState.load_brand,
        CreativeState.load_voice,
        BrandWizardState.resume,
        # Tu voz: the brand's cloned voice (Seed Speech), if any
        VoiceLabState.load_clone,
        # the saved brandboard and logo brief (§ 2026-10-01)
        BrandWizardState.load_saved_assets,
    ],
    title="Qualify · Tu marca",
)

# Editing an existing kit (§ request 2026-09-30), from the sidebar's "Negocio" block:
# the wizard's views over the same state, with a cursor of its own that every visit
# puts back on the first view.
app.add_page(
    brand_edit_index,
    route="/brand/kit",
    on_load=[
        AuthState.require_brand_access,
        CreativeState.load_brand,
        # then starts the reads of the brandboard and of everything else the Brand Kit
        # saved (§ 2026-10-01): the connect flow's answers and the account with its metrics
        BrandEditState.restart,
        # Resultados e insights reads the stored referentes back (no search, no credits)
        BrandConnectState.load_saved_referentes,
        VoiceLabState.load_clone,
        # m-25029206: the rubro and its etiquetas as stored now, over a session's old copy
        BrandEditState.refresh_rubro,
        # m-25017300: the card «Datos de tu negocio»
        BusinessInfoState.load_card,
    ],
    title="Qualify · Tu marca",
)

# m-25017300: hours, address and payment methods, once for the business. The page's
# history handler reads them (`BusinessInfoState.enter_history`).
app.add_page(
    business_info_index,
    route="/brand/negocio",
    on_load=[AuthState.require_login],
    title="Qualify · Datos de tu negocio",
)

# m-25042561: publications drawn from the business's data. `DataPostState.enter_history` sends
# the load back to Crear with `QUALIFY_BRAND_STYLE` off.
for _data_route in ("/create/datos", *(f"/create/datos/{d}" for d in DATA_POSTS)):
    app.add_page(
        data_post_index,
        route=_data_route,
        on_load=[AuthState.require_login],
        title="Qualify · Crear publicación",
        context={"metadata_route": "/create/datos"},
    )

# m-25042557: the proposed styles of the brand, to compare and choose one. Behind
# `QUALIFY_BRAND_STYLE`: off, the load goes back to Tu marca.
app.add_page(
    style_choice_index,
    route="/brand/kit/estilo",
    on_load=[AuthState.require_login, StyleChoiceState.load],
    title="Qualify · ¿Cómo se vería tu marca?",
)

# The scraper flow — reached from BOTH /brand answers now. No `resume` here: its
# first four screens read a profile rather than the kit, so there is no gap to jump
# to until the analysis has run.
app.add_page(
    brand_connect_index,
    route="/brand/connect",
    on_load=[
        AuthState.require_brand_access,
        CreativeState.load_brand,
        CreativeState.load_voice,
        VoiceLabState.load_clone,
        BrandWizardState.load_saved_assets,
        # § 2026-10-02: a walk left halfway resumes — the saved answers and position,
        # and the referentes already found (read back, never bought twice)
        BrandConnectState.load_saved_details,
        BrandConnectState.load_saved_referentes,
    ],
    title="Qualify · Tu marca",
)

app.add_page(
    create_index,
    route="/create",
    on_load=[
        AuthState.require_login,
        CreativeState.load_create,
        CreativeState.load_catalog_products,
        CreativeState.enter_create_step,
        CreativeState.resume_recovery_poll,
        # m-24842973 (N4): back from «Agregar producto» in Variaciones with the product
        VariationsState.load_from_query,
        # CM-7: `?medios=` — the photos and videos chosen in Galería
        CreateGalleryState.load,
    ],
    title="Qualify · Crear publicación",
)
app.add_page(
    drafts_index,
    route="/drafts",
    on_load=[AuthState.require_login, GalleryState.load],
    title="Qualify · Por aprobar",
)
# m-24986801 (docs/ux-aprobados-y-menus.md §3): what the owner already approved —
# publications, stickers and videos — right below «Por aprobar» in the menu.
app.add_page(
    approved_index,
    route="/aprobados",
    on_load=[
        AuthState.require_login,
        # m-25040496: a «Subir historia» dialog left open never comes back open
        PlannerState.leave_story_upload,
        GalleryState.load_approved,
        SeasonalState.read_kind_filter,
    ],
    title="Qualify · Aprobados",
)
app.add_page(
    draft_detail_index,
    route="/drafts/[draft_id]",
    on_load=[
        AuthState.require_login,
        WeekBackState.read,  # m-24842987: «‹ Tu semana» when opened from there
        CreativeState.load_draft,
        ClipMadeEditorState.sync_url,  # m-25389196: `?editar=video`
        StaleNoticeState.load_piece,  # m-25042561: does it show old data?
        CampaignState.load,
        TikTokDraftState.load,  # m-24921091: «Enviar a TikTok»
        PromotionState.load_entry,
    ],
    title="Qualify · Revisar publicación",
)
app.add_page(
    promotion_index,
    route="/drafts/[draft_id]/promote",
    # m-25091387: a brand with no profile and no promotion is offered the questions first
    on_load=[AuthState.require_login, InvestmentProfileState.offer_gate, PromotionState.load],
    title="Qualify · Promocionar publicación",
)
app.add_page(
    ad_results_index,
    route="/promotions",
    on_load=[
        AuthState.require_login,
        AdResultsState.load_list,
        InvestmentProfileState.load,
        AdMonthPlanState.load,
    ],
    title="Qualify · Anuncios",
)
app.add_page(
    ad_forms_index,
    route="/promotions/forms",
    on_load=[AuthState.require_login, AdFormsState.load, AdFormsState.read_step],
    title="Qualify · Formularios",
)
# m-25091387: «¿Cuánto te conviene pagar por un cliente?»
app.add_page(
    investment_profile_index,
    route="/promotions/perfil",
    on_load=[
        AuthState.require_login,
        InvestmentProfileState.load,
        InvestmentProfileState.read_step,
    ],
    title="Qualify · Anuncios",
)
app.add_page(
    ad_result_detail_index,
    route="/promotions/[promotion_id]",
    on_load=[AuthState.require_login, AdResultsState.load_detail],
    title="Qualify · Anuncios",
)
# QUA-108 — Planificador: calendario editorial (vista semanal por horas + lista).
# Planifica qué POST sale, cuándo y en qué cuenta; no publica (eso es /publish ahora,
# o QUA-111 después).
app.add_page(
    planner_index,
    route="/planner",
    on_load=[
        AuthState.require_login,
        # m-25040496: the «Subir historia» dialog's file never reaches the drawer
        PlannerState.leave_story_upload,
        WeekBackState.read,  # m-24986801: «‹ Aprobados» when opened from there
        PlannerState.load_current_week,
        StaleNoticeState.load_week,  # m-25042561: scheduled posts with old data
        FinalReviewState.from_route,
        MonthlyPostState.load,  # m-25120704
    ],
    title="Qualify · Tu semana",
)


# QUA-106's Stories flow lives inside /publish since QUA-113 (a second flow next to
# Publicaciones, same form, same trending panel below). /stories stays as a
# compatibility route for old links and bookmarks: it only redirects.
def _stories_redirect() -> rx.Component:
    return rx.fragment()


app.add_page(
    _stories_redirect,
    route="/stories",
    on_load=rx.redirect("/publish?flow=stories", replace=True),
    title="Qualify · Historias",
)
# Catálogo de productos (plan-mvp-plantillas-remotion.md §2.1 #1): the brand's real
# products and media — what the template engine composes. Publica → Galería (m-24955912).
app.add_page(
    catalog_index,
    route="/catalog",
    # `?cortar=` (CM-4) and `?elegir=1` (CM-5) follow the browser through the popstate
    # path (`CatalogState.enter_history`), never on_load: an on_load can carry the address
    # from before a push and close what just opened (measured live, CM-5)
    on_load=[AuthState.require_login, CatalogState.load_catalog],
    title="Qualify · Galería",
)


# m-24848515: the storefront demo was removed (founder, 2026-10-23: no relation to the
# product for now). Its route stays as a compatibility route so saved links do not
# break (ux-guia-navegacion §3): it only redirects home.
def _retired_demo_redirect() -> rx.Component:
    return rx.fragment()


app.add_page(
    _retired_demo_redirect,
    route="/vitrina",
    on_load=rx.redirect("/", replace=True),
    title="Qualify",
)
