"""Reflex state for /catalog — the product catalog (plan-mvp-plantillas-remotion.md §2.1
#1, Fase 1 "Mié 7": the founder uploads the real products of Bianki and Polette).

Custody rules inherited from `creative_state.py`:

- Holds only `catalog_vm` dataclasses (plain strings/ints), never `ProductRecord`s.
- The active tenant comes from `AuthState.session_tenant_id`, parsed through
  `tenant.tenant_uuid` right before it reaches the provider; the brand is the tenant's
  one brand (`creative_provider.default_brand_id`).
- Every provider call blocks (SQLAlchemy, Pillow, ffmpeg), so background handlers run
  them with `asyncio.to_thread`.
- Uploads arrive in a FOREGROUND handler (Reflex forbids `background=True` on a handler
  that receives `list[rx.UploadFile]`). It only parks the bytes in a staging folder of
  the upload dir and chains `ingest_pending`, the background handler that normalizes
  and stores them one by one — so a 6-photo drop shows "Procesando 2 de 6" instead of
  freezing the screen while ffmpeg works.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.catalog.service import MAX_PHOTO_BYTES, MAX_VIDEO_BYTES, StockChanged
from qualify_api.creative import media_refs
from sqlalchemy.exc import SQLAlchemyError

from .auth_state import AuthState
from .catalog_cutout_vm import cutout_href
from .catalog_group_vm import is_uncategorized, notice_count, notice_text
from .catalog_provider import (
    CatalogError,
    MediaInUse,
    add_media,
    business_currency,
    create_product,
    deactivate_product,
    list_products,
    reactivate_product,
    remove_media,
    reorder_media,
    uncategorized_notice,
    update_product,
)
from .catalog_vm import (
    NEW_PRODUCT_STEP_TITLES,
    NEW_PRODUCT_STEPS,
    PRODUCT_QUERY,
    PRODUCTS_ID,
    RETIRED_FILTER_ID,
    RETURN_PARAM,
    STEP_DONE,
    STEP_NAME,
    STEP_PHOTO,
    ProductMediaVM,
    ProductVM,
    business_default_currency,
    create_with_product_href,
    currency_from_choice,
    editor_is_dirty,
    leave_description,
    missing_photo_filter_label,
    missing_photo_suggestion_text,
    opens_new_product_form,
    parse_price_input,
    parse_stock_input,
    product_count_label,
    products_to_show,
    rejection_message,
    remove_media_description,
    remove_media_title,
    return_path_from_query,
    return_with_product_href,
    step_counter,
    steps_done,
    too_much_at_once,
    too_much_text,
)
from .creative_provider import acting_user_id, default_brand_id
from .heavy_media import heavy_media_slot, run_heavy_in_thread
from .media_in_use import (
    DISCARD_FAILED_TEXT,
    NOT_DISCARDABLE_TEXT,
    NotDiscardable,
    discard_confirm_text,
    discard_draft,
    discard_label,
    in_use_rows,
    shown_rows,
)
from .nav_url import close_flow_script, close_flow_then_go_script, flow_param
from .tenant import tenant_uuid
from .ui.route_history import history_ack_value, route_history_ready

logger = logging.getLogger(__name__)

_NO_SESSION = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."
_NO_BRAND = "Primero completa tu marca (logo y colores) y vuelve a subir tus productos."
_DB_ERROR = "Algo falló de nuestro lado. Inténtalo otra vez en un minuto."
_NAME_REQUIRED = "El producto necesita un nombre."
_UPLOAD_UNREADABLE = "No se pudo leer uno de los archivos. Intenta con otro."
_UPLOAD_CHUNK_BYTES = 1024 * 1024
_PRODUCT_GONE = "Ese producto ya no está en tus productos. Vuelve a la lista."
_OFFER_GONE = "Ese producto ya no está en tu Galería."
#: The delay outlives the drawer's close, which hands focus back to what is now gone.
#: The filter button is only drawn on the retired view (m-25418627), else «Productos».
#: Also used when entering or leaving that view: the tapped control is gone.
_FOCUS_AFTER_RETIRE = (
    "setTimeout(() => {"
    f" const s = document.getElementById('{PRODUCTS_ID}');"
    f" const t = document.getElementById('{RETIRED_FILTER_ID}') || s;"
    " if (!t) return; if (t === s) t.tabIndex = -1; t.focus({preventScroll: true}); }, 350)"
)
#: This server process: a restore left half done by a previous one is released.
_PROCESS = uuid4().hex
_LINK_GONE = "Ese producto ya no está en tus productos. Aquí tienes los que sí están."
_SAVED = "Cambios guardados."
_ORDER_SAVED = "Orden guardado: la primera foto es la principal."
#: How long a confirmation stays in the corner.
_TOAST_MS = 4000
#: The list's own address: where closing an editor opened from a link goes (N5).
_CATALOG_PATH = "/catalog"
#: `_leave_target` values that lead to a photo's cutout instead of a product.
_CUTOUT_OPEN = "recorte:"
_CUTOUT_REQUEST = "recortar:"
#: Closing an editor the owner opened from the list steps back in the browser's history
#: instead of adding a new entry: the list comes back where it was (React Router's
#: scroll restoration answers a «back», never a fresh visit) and «atrás» stays honest.
_HISTORY_BACK = "window.history.back()"

#: Where a dropped file waits between the foreground upload handler and the background
#: ingest: under the upload dir, per tenant, never served to anyone (nothing links it).
_STAGING = "catalog_staging"
#: The two product drop zones (`catalog_page`): the «Agregar producto» form's and the
#: editor's. Their ids are also the keys of the browser's upload controllers.
NEW_MEDIA_UPLOAD_ID = "catalog_new_media"
MEDIA_UPLOAD_ID = "catalog_media"
#: A parked file older than this was orphaned (a closed tab, a crashed ingest): the next
#: `load_catalog` deletes it. A day, not hours: closing «Agregar producto» halfway keeps
#: the photos already chosen (N6), so a reload must not sweep them from under the form.
_STAGING_TTL_S = 24 * 60 * 60


class CatalogState(rx.State):
    """State for /catalog: the list, the "Agregar producto" form, and one product's
    editor (fields + media) at a time."""

    history_ack: str = ""

    products: list[ProductVM] = []
    #: m-25420210: «Ya no se ofrecen», apart so `products` stays active-only for everyone.
    retired_products: list[ProductVM] = []
    only_retired: bool = False
    #: The product «Volver a ofrecer» is writing ("" = none): guards a second tap.
    restoring_id: str = ""
    _process: str = ""
    loading: bool = False
    error: str = ""
    _brand_id: str = ""

    # -- the "Agregar producto" form ------------------------------------------------------
    form_open: bool = False
    flow_ready: bool = False
    new_name: str = ""
    new_description: str = ""
    new_category: str = ""
    #: m-24803289 — the price came back as an OPTIONAL field. Empty means the product
    #: has no price, and its pieces then print none instead of an invented one.
    new_price: str = ""
    new_currency: str = ""
    form_error: str = ""
    saving: bool = False
    #: Photos and videos dropped in the form before the product exists (§ request
    #: 2026-10-19: «no me deja poner la imagen de una vez»): their names, shown as chips;
    #: parked in staging and ingested as soon as the product is created.
    new_files: list[str] = []
    #: The same files as the form shows them (request 2026-10-22: a thumbnail, not a
    #: name): `{"name", "key", "kind"}` — `key` is the staged file under the upload dir,
    #: so `rx.get_upload_url` previews it; `kind` is image / video / file (HEIC and the
    #: like, which a browser cannot draw before the ingest converts them).
    new_previews: list[dict[str, str]] = []
    _new_pending: list[list[str]] = []
    #: m-24842974 — «Agregar producto» is three steps in a drawer: the photo
    #: (`STEP_PHOTO`), the name and price (`STEP_NAME`), and «Listo» (`STEP_DONE`).
    #: Going back never clears what was typed: the fields live here, not in the step.
    new_step: int = STEP_PHOTO
    #: «Más detalles» (category and description) unfolded in the name step.
    new_details_open: bool = False
    #: A file the photo step refused, in the owner's words (formats only appear here).
    new_media_error: str = ""
    #: The product the «Listo» step talks about.
    created_product_id: str = ""
    created_name: str = ""
    created_has_media: bool = False
    #: The business's own currency (`tenants.currency`): what a new product starts with.
    _business_currency: str = ""

    # -- the selected product's editor -------------------------------------------------
    selected_id: str = ""
    edit_name: str = ""
    edit_description: str = ""
    edit_category: str = ""
    edit_price: str = ""
    edit_currency: str = ""
    edit_stock: str = ""
    #: What «Disponibles» showed when the editor was filled: untouched, it is not saved.
    _stock_shown: str = ""
    #: Shown under «Disponibles» itself, not in the editor's general notice.
    edit_stock_error: str = ""
    edit_error: str = ""
    edit_saving: bool = False
    #: «Dejar de ofrecer» (m-25420210): the dialog is open while this names it.
    retire_product_name: str = ""
    #: m-24842976 — «¿Salir sin guardar?»: open while the owner decides what happens to
    #: the changes; `_leave_target` is where they were going ("" = back to the list, a
    #: product id = that product's editor).
    leave_open: bool = False
    _leave_target: str = ""
    #: The editor was opened from the list in this tab (a history entry of the bare list
    #: sits behind it), so closing it can step back instead of navigating forward.
    _opened_in_app: bool = False

    # -- «Volver a tu publicación» (m-24842973, N4) -------------------------------------
    #: The app route the owner came from to add a product (`?volver=`, made safe by
    #: `catalog_vm.safe_return_path`); "" when they came from the menu.
    return_to: str = ""

    # -- media uploads ----------------------------------------------------------------
    uploading: bool = False
    upload_done: int = 0
    upload_total: int = 0
    upload_current: str = ""
    upload_error: str = ""
    #: (staging path, original filename, product id) of the files waiting for the
    #: ingest — each carries its own product, so a file never lands on whichever product
    #: is selected when its turn comes.
    _pending: list[list[str]] = []
    media_busy: bool = False
    #: m-25017286 (ADR 49 6a): the publications that keep «Quitar» from removing a photo
    #: (`media_in_use.in_use_rows`), the draft the owner is about to discard to remove it,
    #: and the medium that discard is for.
    in_use_pieces: list[dict[str, str]] = []
    in_use_video: bool = False
    discard_draft_id: str = ""
    discard_draft_title: str = ""
    _in_use_media_id: str = ""
    #: the refusal the rows came with: they show only while it is the error on screen
    _in_use_text: str = ""
    #: The tile lifted by `assets/rank-drag.js` (`media_pick`), until `media_drop`.
    media_dragging: str = ""
    #: The order a drop (or «Hacer principal») asked for, waiting for `sync_media_order`.
    _media_order: list[str] = []
    #: m-24842977 — «Quitar» asks first: the photo or clip waiting for «Sí, quitar»
    #: ("" = no dialog open).
    remove_media_id: str = ""
    #: m-24842977 — the list narrowed to the products with no photo yet.
    only_missing_photo: bool = False
    #: m-24955838 — the products the owner left in «Otros» («Dejar el resto en
    #: «Otros»»): the notice stays hidden until one more appears. Session only (reset
    #: on logout and on a business switch, like this whole state): no table holds it.
    dismissed_uncategorized: list[str] = []
    #: The backend's verdict on that notice (`uncategorized_notice`), read with the list.
    notice_show: bool = False

    # -- the WhatsApp catalog layer (m-25017357, `catalog_whatsapp_state`) --------------
    #: That layer has read once: from then on every re-read of the list refreshes it too.
    wa_ready: bool = False
    #: «Ver los {m} con problemas»: the products WhatsApp cannot show yet (written by
    #: `CatalogWhatsAppState`), and whether the grid is narrowed to them.
    wa_problem_ids: list[str] = []
    only_wa_problems: bool = False
    #: The problems filter already covers every product without a photo (§3): the
    #: «sin foto» one steps aside.
    wa_hides_photo_filter: bool = False
    #: «Guardar y subir a WhatsApp»: the product to send once `save_product` lands.
    _wa_after_save: str = ""
    #: m-25042551: photos whose cutout waits for the owner (`CatalogCutoutState` writes it).
    cutout_review_count: int = 0
    #: Something of the cutouts is on screen, to take down if the switch goes off.
    cutouts_on: bool = False

    # -- derived ------------------------------------------------------------------------

    @rx.var
    def selected(self) -> ProductVM | None:
        return next((p for p in self.products if p.product_id == self.selected_id), None)

    @rx.var
    def editor_open(self) -> bool:
        return self.selected is not None

    @rx.var
    def edit_dirty(self) -> bool:
        """The editor holds a change the product does not have yet (m-24842976)."""
        return editor_is_dirty(
            self.selected,
            name=self.edit_name,
            description=self.edit_description,
            category=self.edit_category,
            price=self.edit_price,
            currency=self.edit_currency,
            stock=self.edit_stock,
        )

    @rx.var
    def edit_title(self) -> str:
        """The editor drawer's title: the product's stored name, so it does not change
        under the owner's fingers while they retype it."""
        product = self.selected
        return product.name if product is not None else "Editar producto"

    @rx.var
    def leave_text(self) -> str:
        product = self.selected
        return leave_description(product.name if product is not None else self.edit_name)

    @rx.var
    def uncategorized_ids(self) -> list[str]:
        """The products without a category (m-24955838)."""
        return [p.product_id for p in self.products if is_uncategorized(p.category)]

    @rx.var
    def group_notice_count(self) -> int:
        """«Tienes N productos sin categoría…» — 0 hides it: the backend says not now,
        or the owner left them all in «Otros» in this session."""
        return notice_count(
            self.uncategorized_ids, self.dismissed_uncategorized, show=self.notice_show
        )

    @rx.var
    def group_notice_text(self) -> str:
        return notice_text(self.group_notice_count)

    @rx.var
    def has_products(self) -> bool:
        return len(self.products) > 0

    @rx.var
    def has_retired(self) -> bool:
        return len(self.retired_products) > 0

    @rx.var
    def retired_on(self) -> bool:
        """«Ya no se ofrecen» is on screen instead of the products."""
        return self.only_retired and len(self.retired_products) > 0

    @rx.var
    def retired_filter_label(self) -> str:
        if self.only_retired and self.retired_products:
            return "Ver todos los productos"
        return f"Ya no se ofrecen ({len(self.retired_products)})"

    @rx.var
    def has_product_media(self) -> bool:
        """CM-5: some product has a photo or video to choose for a publication."""
        return any(p.media for p in self.products)

    @rx.var
    def needs_brand(self) -> bool:
        """The load stopped because the business has no brand yet: the page shows the way
        to it («Completar mi marca») under the error."""
        return self.error == _NO_BRAND

    @rx.var
    def missing_photo_count(self) -> int:
        return sum(1 for p in self.products if p.photo_count == 0)

    @rx.var
    def product_count_label(self) -> str:
        """«3 productos · 1 sin foto» (m-24842977)."""
        return product_count_label(len(self.products), self.missing_photo_count)

    @rx.var
    def missing_filter_on(self) -> bool:
        """The filter only narrows while some product still lacks a photo: once the last
        one gets it, the whole list comes back on its own."""
        return self.only_missing_photo and self.missing_photo_count > 0

    @rx.var
    def wa_filter_on(self) -> bool:
        """«Ver los {m} con problemas» narrows only while some problem is left."""
        return self.only_wa_problems and len(self.wa_problem_ids) > 0

    @rx.var
    def visible_products(self) -> list[ProductVM]:
        if self.only_wa_problems and self.wa_problem_ids:
            wanted = set(self.wa_problem_ids)
            return [p for p in self.products if p.product_id in wanted]
        return products_to_show(self.products, only_missing_photo=self.missing_filter_on)

    @rx.var
    def missing_filter_label(self) -> str:
        return missing_photo_filter_label(self.missing_photo_count, active=self.missing_filter_on)

    @rx.var
    def show_missing_filter(self) -> bool:
        """While it is on, or while some products lack a photo and others have one
        (narrowing everything to everything would mean nothing)."""
        if self.wa_hides_photo_filter and not self.missing_filter_on:
            return False
        n = self.missing_photo_count
        return self.missing_filter_on or 0 < n < len(self.products)

    @rx.var
    def missing_photo_text(self) -> str:
        return missing_photo_suggestion_text(self.missing_photo_count)

    # -- «Qualify te sugiere» (m-25249767, docs/design-system.md §11.12-f) -----------

    @rx.var
    def assist_count(self) -> str:
        """Cards in the panel: the missing photos (even when the filter is not offered) and
        the grouping notice ("" when none, so no badge shows)."""
        count = (
            int(self.cutout_review_count > 0)
            + int(self.missing_photo_count > 0)
            + int(self.group_notice_count > 0)
        )
        return str(count) if count else ""

    @rx.var
    def assist_idle(self) -> bool:
        """Nothing to suggest: the desktop column starts closed (§11.12-c). Never during
        the first load: it would open late and shove the list."""
        if self.loading and not self.products:
            return False
        return self.assist_count == ""

    @rx.var
    def remove_media_open(self) -> bool:
        return _media_in(self.selected, self.remove_media_id) is not None

    @rx.var
    def remove_media_title_text(self) -> str:
        item = _media_in(self.selected, self.remove_media_id)
        return remove_media_title(item.media_type if item is not None else "image")

    @rx.var
    def remove_media_text(self) -> str:
        item = _media_in(self.selected, self.remove_media_id)
        if item is None:
            return remove_media_description("image", is_primary=False)
        has_other_photo = self.selected is not None and any(
            m.media_type == "image" and m.media_id != item.media_id for m in self.selected.media
        )
        return remove_media_description(
            item.media_type, is_primary=item.is_primary, has_other_photo=has_other_photo
        )

    @rx.var
    def new_step_counter(self) -> str:
        return step_counter(self.new_step)

    @rx.var
    def new_step_title(self) -> str:
        return NEW_PRODUCT_STEP_TITLES[min(max(self.new_step, 0), len(NEW_PRODUCT_STEPS) - 1)]

    @rx.var
    def new_steps_done(self) -> list[bool]:
        return steps_done(self.new_step)

    @rx.var
    def created_href(self) -> str:
        """Where «Crear publicación» goes: Crear with this product already chosen — or,
        when the owner came from a publication, back there with it (m-24842973, N4)."""
        return self._with_product_href(self.created_product_id)

    @rx.var
    def selected_create_href(self) -> str:
        """The editor's «Crear publicación con este producto» (m-24842972):
        `/create?producto=<id>` — or back to the publication the owner came from, with
        this product (m-24842973, N4)."""
        return self._with_product_href(self.selected_id)

    @rx.var
    def returning(self) -> bool:
        """The owner came here from a publication to add a product (`?volver=`)."""
        return self.return_to != ""

    def _with_product_href(self, product_id: str) -> str:
        if not product_id:
            return ""
        if self.return_to:
            back = return_with_product_href(self.return_to, product_id)
            if back:
                return back
        return create_with_product_href(product_id)

    @rx.var
    def created_ready(self) -> bool:
        """«Crear publicación» is live only once the new product's photos are in: saved
        with files, nothing still uploading or queued, and no upload failure."""
        return (
            self.created_has_media
            and not self.uploading
            and self.upload_total == 0
            and self.upload_error == ""
        )

    @rx.var
    def created_preparing(self) -> bool:
        """The new product's photos are still on their way: «Preparando tu foto…»."""
        return self.created_has_media and (self.uploading or self.upload_total > 0)

    @rx.var
    def upload_progress(self) -> int:
        if not self.upload_total:
            return 0
        return min(100, round(100 * self.upload_done / self.upload_total))

    @rx.var
    def upload_label(self) -> str:
        if not self.upload_total:
            return "Procesando…"
        return f"Procesando {min(self.upload_done + 1, self.upload_total)} de {self.upload_total}"

    # -- session --------------------------------------------------------------------------

    async def _session_ids(self) -> tuple[UUID, UUID, UUID | None] | None:
        """(tenant, brand, acting user) or None with the reason already in `error`."""
        async with self:
            auth = await self.get_state(AuthState)
            session_tenant_id = auth.session_tenant_id
            cached_brand_id = self._brand_id
        tenant_id = tenant_uuid(session_tenant_id) if session_tenant_id else None
        if tenant_id is None:
            async with self:
                self.error = _NO_SESSION
            return None
        brand_id: UUID | None
        if cached_brand_id:
            brand_id = UUID(cached_brand_id)
        else:
            brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
            if brand_id is not None:
                async with self:
                    self._brand_id = str(brand_id)
        if brand_id is None:
            async with self:
                self.error = _NO_BRAND
            return None
        user_id = await asyncio.to_thread(acting_user_id, tenant_id)
        return tenant_id, brand_id, user_id

    # -- load -----------------------------------------------------------------------------

    @rx.event(background=True)
    async def load_catalog(self) -> AsyncIterator[rx.event.EventSpec]:
        """on_load — also on every change of `?producto=` (N5): a link opens that
        product's editor, the phone's «atrás» closes it. Only the very first load shows
        the skeleton: swapping a filled grid for it would collapse the page under the
        scroll position «atrás» is restoring."""
        async with self:
            self.loading = not (self.products or self.retired_products)
            if self._process != _PROCESS:
                self.restoring_id = ""
                self._process = _PROCESS
            self.error = ""
            arrival = self._read_return_query()
            self.restore_flow()
            self.flow_ready = False
            if self.products:
                self._sync_url(final=False)
        for event in arrival:  # the address loses `?nuevo=1`
            yield event
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.loading = False
            return
        tenant_id, brand_id, _ = ids
        await asyncio.to_thread(_sweep_staging, tenant_id)
        try:
            products = await asyncio.to_thread(list_products, tenant_id, brand_id, True)
            currency = await asyncio.to_thread(business_currency, tenant_id)
            notice_show = await asyncio.to_thread(_notice_show_for, tenant_id, brand_id)
        except SQLAlchemyError as exc:
            logger.error("catalog load failed: %s", type(exc).__name__)
            async with self:
                self.loading = False
                self.error = _DB_ERROR
            return
        async with self:
            self._set_products(products)
            self.notice_show = notice_show
            self.loading = False
            self._business_currency = business_default_currency(currency)
            if not self.form_open and not self.new_price:
                self.new_currency = self._business_currency
            if self.selected_id and self.selected is None:
                self.selected_id = ""
            follow = self._sync_url(final=True)
        for event in follow:
            yield event
        await self._sync_whatsapp(tenant_id, brand_id)
        if await self._sync_cutouts(tenant_id, brand_id):
            from .catalog_cutout_state import CatalogCutoutState  # noqa: PLC0415 — cycle

            yield CatalogCutoutState.watch
        async with self:
            if flow_param(self.router.url.query_parameters, "producto", 3):
                self.restore_flow()
            elif opens_new_product_form(self.router.url.query_parameters):
                self.flow_ready = self.form_open

    def _read_return_query(self) -> list[rx.event.EventSpec]:
        """«Agregar producto» from Crear or Variaciones (m-24842973, N4) lands here as
        `/catalog?nuevo=1&volver=<ruta>`: the form opens and «Listo» offers «Volver a
        tu publicación». Only one of the app's own routes is kept as the way back
        (`safe_return_path`). Moving to a product's editor (`?producto=`, N5) keeps it;
        a visit from the menu (neither) forgets it. `?nuevo=1` comes off the address
        once the form is open, so «atrás» from an editor does not reopen it."""
        try:
            params = self.router.url.query_parameters
        except Exception:  # noqa: BLE001 — no router outside a request (tests)
            params = {}
        back = return_path_from_query(params)
        if back:
            self.return_to = back
        elif not self._url_product():
            self.return_to = ""
        if not (back and opens_new_product_form(params)):
            return []
        if not self.form_open:
            self.selected_id = ""
            self.open_form()
        query = urlencode({RETURN_PARAM: back, "flujo": "producto", "paso": str(self.new_step + 1)})
        return [rx.redirect(f"{_CATALOG_PATH}?{query}", replace=True)]

    def _set_products(self, products: tuple[ProductVM, ...]) -> None:
        self.products = [p for p in products if p.is_active]
        self.retired_products = [p for p in products if not p.is_active]
        if not self.retired_products:
            self.only_retired = False

    async def _refresh(self, tenant_id: UUID, brand_id: UUID) -> bool:
        """Re-read the list after a write (the service is the source of truth for
        slugs, positions and the primary photo — never patched client-side). True while
        some photo's cutout is being made."""
        try:
            products = await asyncio.to_thread(list_products, tenant_id, brand_id, True)
        except SQLAlchemyError as exc:
            logger.error("catalog refresh failed: %s", type(exc).__name__)
            async with self:
                self.error = _DB_ERROR
            return False
        async with self:
            # A photo change refreshes the list too: never overwrite a name or price the
            # owner is still correcting (m-24842976 UX review).
            keep = self.edit_dirty
            self._set_products(products)
            if self.selected_id and self.selected is not None and not keep:
                self._fill_editor(self.selected)
        await self._sync_whatsapp(tenant_id, brand_id)
        return await self._sync_cutouts(tenant_id, brand_id)

    async def _sync_cutouts(self, tenant_id: UUID, brand_id: UUID) -> bool:
        """The cutout badges follow a re-read of the list (m-25042551): nothing with the
        switch off. True while some photo is being cut."""
        from .catalog_cutout_state import sync_after_catalog_change  # noqa: PLC0415 — cycle

        return await sync_after_catalog_change(self, tenant_id, brand_id)

    async def _sync_whatsapp(self, tenant_id: UUID, brand_id: UUID) -> None:
        """The WhatsApp badges follow a re-read of the list (m-25017357) — once that
        layer has read at all, so a page without it never pays for the query."""
        async with self:
            ready = self.wa_ready
        if not ready:
            return
        from .catalog_whatsapp_state import sync_after_catalog_change  # noqa: PLC0415 — cycle

        await sync_after_catalog_change(self, tenant_id, brand_id)

    # -- the new-product form ---------------------------------------------------------------

    @rx.event
    def enter_history(self, lease: dict) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        self.restore_flow()
        self.history_ack = history_ack_value(lease)
        # the cutter's `?cortar=` follows «atrás» / «adelante» too (CM-4 follow-up, N5)
        from .catalog_choose_state import CatalogChooseState  # noqa: PLC0415
        from .catalog_cut_state import CatalogCutState  # noqa: PLC0415 — page-level cycle
        from .catalog_cutout_state import CatalogCutoutState  # noqa: PLC0415 — cycle

        return [
            CatalogState.load_catalog,
            CatalogCutState.sync_url,
            CatalogChooseState.sync_url,
            CatalogCutoutState.sync_url,
            route_history_ready("/catalog", lease),
        ]

    @rx.event
    def restore_flow(self) -> None:
        params = self.router.url.query_parameters
        requested = flow_param(params, "producto", 3)
        if not requested:
            if not opens_new_product_form(params):
                self.form_open = False
                self.flow_ready = False
            return
        self.form_open = True
        target = requested - 1
        if target == STEP_DONE and self._find(self.created_product_id) is None:
            target = STEP_NAME
        self.new_step = target
        self.flow_ready = True

    @rx.event
    def leave_flow(self) -> None:
        self.flow_ready = False
        self.form_open = False

    @rx.event
    def open_form(self) -> None:
        self.form_open = True
        self.flow_ready = True
        self.form_error = ""
        self.new_media_error = ""
        if self.new_step == STEP_DONE:
            self._reset_new_form()
        if not self.new_price and not self.new_currency:
            self.new_currency = self._business_currency

    @rx.event
    def close_form(self) -> rx.event.EventSpec:
        self.form_open = False
        self.form_error = ""
        self.new_media_error = ""
        if self.new_step == STEP_DONE:
            self._drop_new_files()
            self._reset_new_form()
        else:
            # N6: what was typed AND the photos already chosen stay for the next time
            # the form opens (the photos are the hardest part to repeat); the step does not
            pass  # the session draft keeps both its answers and its step
        self.flow_ready = False
        return rx.call_script(close_flow_script("producto"))

    @rx.event
    def upload_photo_for_created(self) -> list[rx.event.EventSpec] | None:
        """«Subirle una foto» from «Listo»: close the drawer and open the new product's
        editor, where its photos go (on a phone the list is hidden behind the drawer)."""
        product = self._find(self.created_product_id)
        self.close_form()
        if product is None:
            return None
        return self._go_to(product)

    @rx.event
    def set_form_open(self, value: bool) -> rx.event.EventSpec | None:
        """The drawer's own close (Esc, the ×, the backdrop)."""
        if value:
            self.open_form()
        else:
            return self.close_form()
        return None

    def _reset_new_form(self) -> None:
        self.new_step = STEP_PHOTO
        self.new_details_open = False
        self.new_name = ""
        self.new_description = ""
        self.new_category = ""
        self.new_price = ""
        self.new_currency = self._business_currency
        self.form_error = ""
        self.new_media_error = ""
        self.created_product_id = ""
        self.created_name = ""
        self.created_has_media = False

    @rx.event
    def add_another_product(self) -> None:
        """«Agregar otro producto» from the «Listo» step: a clean first step."""
        self._drop_new_files()
        self._reset_new_form()
        self.form_open = True

    @rx.event
    def go_to_new_step(self, index: int) -> None:
        """The stepper: back to the photo or forward to the name — never away from
        «Listo» once the product exists, and never to «Listo» before it does."""
        index = int(index)
        if self.new_step == STEP_DONE or index not in (STEP_PHOTO, STEP_NAME):
            return
        self.new_step = index
        self.form_error = ""

    @rx.event
    def next_new_step(self) -> None:
        """«Siguiente» and «Sin foto por ahora»: the photo step is never a gate."""
        if self.new_step == STEP_PHOTO:
            self.new_step = STEP_NAME
            self.new_media_error = ""

    @rx.event
    def back_new_step(self) -> None:
        """«Atrás» (N6): back to the photo with every typed field kept."""
        if self.new_step == STEP_NAME:
            self.new_step = STEP_PHOTO
            self.form_error = ""

    @rx.event
    def toggle_new_details(self) -> None:
        self.new_details_open = not self.new_details_open

    @rx.event
    def new_media_rejected(self, rejected: list[dict[str, Any]]) -> None:
        self.new_media_error = " · ".join(
            filter(None, [self.new_media_error, rejection_message(rejected)])
        )

    @rx.event
    def media_rejected(self, rejected: list[dict[str, Any]]) -> None:
        self.upload_error = " · ".join(
            filter(None, [self.upload_error, rejection_message(rejected)])
        )

    @rx.event
    def dismiss_new_media_error(self) -> None:
        self.new_media_error = ""

    @rx.event
    def dismiss_upload_error(self) -> None:
        self.upload_error = ""
        self._forget_in_use()

    def _forget_in_use(self) -> None:
        """The refusal's links and offer go with the product (or notice) they were for."""
        self.in_use_pieces, self._in_use_media_id, self._in_use_text = [], "", ""
        self.discard_draft_id = self.discard_draft_title = ""

    @rx.var
    def in_use_shown(self) -> list[dict[str, str]]:
        return shown_rows(self.in_use_pieces, self.upload_error, self._in_use_text)

    @rx.var
    def discard_open(self) -> bool:
        return self.discard_draft_id != ""

    @rx.var
    def discard_text(self) -> str:
        return discard_confirm_text(self.discard_draft_title, video=self.in_use_video)

    @rx.var
    def discard_label_text(self) -> str:
        return discard_label(video=self.in_use_video)

    @rx.event
    def ask_discard_holder(self, draft_id: str, title: str) -> None:
        """«Descartar borrador y quitar la foto» opens its confirmation first."""
        if self.media_busy or str(draft_id) not in {
            r["id"] for r in self.in_use_shown if r["discard"]
        }:
            return
        self.discard_draft_id, self.discard_draft_title = str(draft_id), str(title)

    @rx.event
    def set_discard_open(self, value: bool) -> None:
        if not value:
            self.discard_draft_id = self.discard_draft_title = ""

    @rx.event(background=True)
    async def confirm_discard_holder(self) -> None:
        """The draft is discarded (the generator's «Descartar»), then the photo removed."""
        async with self:
            draft_id, media_id = self.discard_draft_id, self._in_use_media_id
            self.discard_draft_id = self.discard_draft_title = ""
            if not draft_id or not media_id or self.media_busy:
                return
        ids = await self._session_ids()
        if ids is None:
            return
        tenant_id = ids[0]
        try:
            await asyncio.to_thread(
                lambda: discard_draft(
                    tenant_id,
                    UUID(draft_id),
                    kind=media_refs.PRODUCT,
                    media_id=UUID(media_id),
                )
            )
        except NotDiscardable:
            async with self:
                self.upload_error = NOT_DISCARDABLE_TEXT
                self.in_use_pieces, self._in_use_media_id, self._in_use_text = [], "", ""
            return
        except Exception as exc:  # noqa: BLE001 - the owner reads one sentence, never a trace
            logger.warning("discard to remove media failed: %s", type(exc).__name__)
            async with self:
                self.upload_error = DISCARD_FAILED_TEXT
            return
        await self._media_action(media_id, remove_media)

    @rx.event
    def check_upload_size(
        self, picked: list[dict[str, Any]], upload_id: str
    ) -> rx.event.EventSpec | None:
        """Sent by the drop zone right BEFORE the upload request, with the names and
        sizes of what was chosen. One drop is one request, and Caddy refuses any request
        over 520 MB (`catalog_vm.MAX_UPLOAD_REQUEST_BYTES`) before any handler sees it:
        such a choice is refused here in the owner's words and the browser's request is
        aborted (`rx.cancel_upload`). Even if the abort arrives late, Caddy's 413 means
        nothing was saved and the sentence is already on screen."""
        if not too_much_at_once(picked):
            return None
        text = too_much_text(picked)
        if upload_id == NEW_MEDIA_UPLOAD_ID:
            self.new_media_error = " · ".join(filter(None, [self.new_media_error, text]))
        else:
            self.upload_error = " · ".join(filter(None, [self.upload_error, text]))
        return rx.cancel_upload(upload_id)

    def _drop_new_files(self) -> None:
        for path_str, _ in self._new_pending:
            try:
                Path(path_str).unlink(missing_ok=True)
            except OSError:
                pass
        self._new_pending = []
        self.new_files = []
        self.new_previews = []

    def _sync_new_files(self) -> None:
        self.new_files = [name for _, name in self._new_pending]
        self.new_previews = [_preview_row(path, name) for path, name in self._new_pending]

    @rx.event
    async def handle_new_media(self, files: list[rx.UploadFile]) -> None:
        """The form's own drop zone: the files wait (FOREGROUND, parked like the
        editor's) until «Crear producto», then go through the same ingest."""
        parked, errors = await self._park(files)
        self.new_media_error = " · ".join(filter(None, [self.new_media_error, *errors]))
        if parked:
            self._new_pending = [*self._new_pending, *parked]
            self._sync_new_files()

    @rx.event
    def remove_new_file(self, index: int) -> None:
        index = int(index)
        if not 0 <= index < len(self._new_pending):
            return
        path_str, _ = self._new_pending[index]
        try:
            Path(path_str).unlink(missing_ok=True)
        except OSError:
            pass
        self._new_pending = [p for i, p in enumerate(self._new_pending) if i != index]
        self._sync_new_files()

    @rx.event
    def set_new_name(self, value: str) -> None:
        self.new_name = value

    @rx.event
    def set_new_description(self, value: str) -> None:
        self.new_description = value

    @rx.event
    def set_new_category(self, value: str) -> None:
        self.new_category = value

    @rx.event
    def set_new_price(self, value: str) -> None:
        self.new_price = value
        self.form_error = ""

    @rx.event
    def set_new_currency(self, value: str) -> None:
        self.new_currency = currency_from_choice(value)

    @rx.event(background=True)
    async def submit_new_product(self) -> AsyncIterator[rx.event.EventSpec]:
        """Create the product; the files dropped in the form follow it straight away
        (`ingest_pending`, with its progress in the editor that opens)."""
        async with self:
            if self.saving:
                return
            if not self.new_name.strip():
                self.form_error = _NAME_REQUIRED
                return
            try:
                price = parse_price_input(self.new_price)
            except ValueError as exc:
                self.form_error = str(exc)
                return
            self.saving = True
            self.form_error = ""
            form = (self.new_name, self.new_description, self.new_category)
            currency = self.new_currency
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.saving = False
            return
        tenant_id, brand_id, user_id = ids
        name, description, category = form
        try:
            product_id = await asyncio.to_thread(
                lambda: create_product(
                    tenant_id,
                    brand_id,
                    user_id,
                    name=name,
                    description=description,
                    category=category,
                    price_amount=price,
                    price_currency=currency,
                )
            )
        except CatalogError as exc:
            async with self:
                self.saving = False
                self.form_error = str(exc.args[0]) if exc.args else _NAME_REQUIRED
            return
        except SQLAlchemyError as exc:
            logger.error("product create failed: %s", type(exc).__name__)
            async with self:
                self.saving = False
                self.form_error = _DB_ERROR
            return
        await self._refresh(tenant_id, brand_id)
        async with self:
            self.saving = False
            # m-24842974: the drawer stays open on «Listo», which says what happened and
            # offers the two next moves; the typed fields are spent.
            self.new_step = STEP_DONE
            self.only_retired = False  # the new one is among the offered
            self.created_product_id = str(product_id)
            self.created_name = name.strip()
            self.new_details_open = False
            self.new_name = ""
            self.new_description = ""
            self.new_category = ""
            self.new_price = ""
            self.new_currency = self._business_currency
            files = self._new_pending
            self.created_has_media = bool(files)
            self.new_previews = []
            # The editor does NOT open on the new product (request 2026-10-22): only its
            # card shows, and a tap on the card opens the editor. The files dropped in
            # the form still follow it — their progress shows in «Listo».
            self.selected_id = ""
            self._new_pending = []
            self.new_files = []
            if files:
                self._pending = [
                    *self._pending,
                    *([path, name, str(product_id)] for path, name in files),
                ]
                self.upload_done = 0
                self.upload_total = len(self._pending)
                self.upload_error = ""
        if files:
            yield CatalogState.ingest_pending

    # -- the editor -----------------------------------------------------------------------

    def _fill_editor(self, product: ProductVM) -> None:
        self.edit_name = product.name
        self.edit_description = product.description
        self.edit_category = product.category
        self.edit_price = product.price_amount
        self.edit_currency = product.price_currency
        self.edit_stock = self._stock_shown = product.stock_qty
        self.edit_stock_error = ""

    def _find(self, product_id: str) -> ProductVM | None:
        return next((p for p in self.products if p.product_id == product_id), None)

    def _url_product(self) -> str:
        """The product the address names (`/catalog?producto=<id>`), "" for the list."""
        try:
            return str(self.router.url.query_parameters.get(PRODUCT_QUERY, "") or "")
        except Exception:  # noqa: BLE001 — no router outside a page (tests)
            return ""

    @staticmethod
    def _product_href(product_id: str) -> str:
        return f"{_CATALOG_PATH}?{PRODUCT_QUERY}={product_id}"

    def _open(self, product: ProductVM) -> None:
        self.selected_id = product.product_id
        self.edit_error = ""
        self.upload_error = ""
        self._forget_in_use()
        self._fill_editor(product)

    def _go_to(self, product: ProductVM) -> list[rx.event.EventSpec]:
        """Open `product`'s editor and give it its address: a new history entry when
        coming from the list (so «atrás» closes it), the same entry when the address
        already names a product."""
        self._open(product)
        href = self._product_href(product.product_id)
        if self._url_product():
            return [rx.redirect(href, replace=True)]
        self._opened_in_app = True
        return [rx.redirect(href)]

    def _close_nav(self) -> list[rx.event.EventSpec]:
        """Take `?producto=` off the address once the editor is closed."""
        if not self._url_product():
            return []  # «atrás» already did
        if self._opened_in_app:
            self._opened_in_app = False
            return [rx.call_script(_HISTORY_BACK)]
        return [rx.redirect(_CATALOG_PATH, replace=True)]

    def _restore_url(self) -> list[rx.event.EventSpec]:
        """The owner chose to stay after «atrás» had already dropped the product from
        the address: put it back, so the next «atrás» works again."""
        if self.selected_id and not self._url_product():
            self._opened_in_app = True
            return [rx.redirect(self._product_href(self.selected_id))]
        return []

    def _leave(self, target: str) -> list[rx.event.EventSpec]:
        """Close the editor (target "") or move to another product's, changes dropped."""
        self.leave_open = False
        self._leave_target = ""
        if target.startswith((_CUTOUT_OPEN, _CUTOUT_REQUEST)):
            return self._to_cutout(target)
        product = self._find(target) if target else None
        if product is not None:
            return self._go_to(product)
        self.selected_id = ""
        self.edit_error = ""
        self.upload_error = ""
        self._forget_in_use()
        return self._close_nav()

    def reopen_editor(self, product_id: str) -> None:
        """The editor that closed for a cutout nobody could ask for (the day's cap)."""
        product = self._find(product_id)
        if product is not None and not self.selected_id:
            self._open(product)

    def _to_cutout(self, target: str) -> list[rx.event.EventSpec]:
        """Close the editor and open the cutout drawer (never nested): its address goes
        on top of the product's, so finishing comes back here."""
        from .catalog_cutout_state import CatalogCutoutState  # noqa: PLC0415 — cycle

        origin, self.selected_id = self.selected_id, ""
        self.edit_error = ""
        self.upload_error = ""
        self._forget_in_use()
        kind, media_id = target.split(":", 1)
        handler = (
            CatalogCutoutState.request_one
            if f"{kind}:" == _CUTOUT_REQUEST
            else CatalogCutoutState.open_one
        )
        return [handler(media_id, origin)]

    @rx.event
    def open_cutout(self, media_id: str, request: bool) -> list[rx.event.EventSpec] | None:
        """A photo tile's «Revisar recorte» / «Quitar el fondo» (m-25042551): with
        unsaved changes, «¿Salir sin guardar?» comes first."""
        if _media_in(self.selected, str(media_id)) is None:
            return None
        target = f"{_CUTOUT_REQUEST if request else _CUTOUT_OPEN}{media_id}"
        if self.edit_dirty:
            self._ask_leave(target)
            return None
        return self._to_cutout(target)

    @rx.event
    async def review_created_cutout(self) -> rx.event.EventSpec | None:
        """«Revisar recorte» on «Listo»: the form closes first, then the drawer opens (the
        history is stepped back before the new address, `close_flow_then_go_script`)."""
        from .catalog_cutout_state import CatalogCutoutState  # noqa: PLC0415 — cycle

        cutouts = await self.get_state(CatalogCutoutState)
        media_id = cutouts.first_to_review(self.created_product_id)
        if not media_id:
            return None
        self.close_form()
        href = cutout_href(self.router.url.query_parameters, media_id=media_id)
        return rx.call_script(close_flow_then_go_script("producto", href))

    def _ask_leave(self, target: str) -> None:
        self._leave_target = target
        self.leave_open = True

    def _sync_url(self, *, final: bool) -> list[rx.event.EventSpec]:
        """Make the editor follow the address after a navigation (N5). Unsaved changes
        are never dropped by it: the owner is asked first."""
        wanted = self._url_product()
        if wanted == self.selected_id:
            return []
        if not wanted:  # the phone's «atrás», or a link to the bare list
            if self.selected_id:
                if self.edit_dirty:
                    if not self.leave_open:
                        self._ask_leave("")
                else:
                    self.selected_id = ""
                    self.edit_error = ""
                    self.upload_error = ""
                    self._opened_in_app = False
            return []
        product = self._find(wanted)
        if product is None:
            # another business's product, a deleted one, a typo: the list, with a word why
            if final and not self.selected_id:
                return [
                    rx.redirect(_CATALOG_PATH, replace=True),
                    rx.toast.info(_LINK_GONE, duration=_TOAST_MS),
                ]
            return []
        if self.selected_id and self.edit_dirty:
            if not self.leave_open:
                self._ask_leave(wanted)
            return []
        self._open(product)
        return []

    @rx.event
    def select_product(self, product_id: str) -> list[rx.event.EventSpec] | None:
        """A card's «Editar»: open that product's editor (m-24842976: never a toggle —
        tapping the open product keeps it open). With unsaved changes in another
        product, «¿Salir sin guardar?» comes first."""
        product = self._find(str(product_id))
        if product is None or product.product_id == self.selected_id:
            return None
        if self.selected_id and self.edit_dirty:
            self._ask_leave(product.product_id)
            return None
        return self._go_to(product)

    @rx.event
    def request_close(self) -> list[rx.event.EventSpec] | None:
        """«Cerrar», the drawer's ×, Esc or the backdrop."""
        if not self.selected_id or self.leave_open or self.retire_product_name:
            return None  # a dialog on top already owns the answer
        if self.edit_dirty:
            self._ask_leave("")
            return None
        return self._leave("")

    @rx.event
    def set_editor_open(self, value: bool) -> list[rx.event.EventSpec] | None:
        return None if value else self.request_close()

    @rx.event
    def stay_in_editor(self) -> list[rx.event.EventSpec]:
        """«Seguir editando»: back to the editor, every change still there."""
        self.leave_open = False
        self._leave_target = ""
        return self._restore_url()

    @rx.event
    def set_leave_open(self, value: bool) -> list[rx.event.EventSpec] | None:
        """The dialog's own close (Esc) is «Seguir editando»: the safe answer."""
        return None if value else self.stay_in_editor()

    @rx.event
    def discard_and_leave(self) -> list[rx.event.EventSpec]:
        """«Salir sin guardar»: the changes go, the owner goes where they were going."""
        return self._leave(self._leave_target)

    @rx.event
    def save_and_leave(self) -> rx.event.EventSpec:
        """«Guardar y salir»: the save leaves to `_leave_target` once it lands; a refused
        save keeps the editor open with its reason."""
        self.leave_open = False
        return CatalogState.save_product

    @rx.event
    def ask_retire_product(self) -> None:
        product = self.selected
        if product is not None:
            self.retire_product_name = product.name

    @rx.event
    def set_retire_product_open(self, value: bool) -> None:
        if not value:
            self.retire_product_name = ""

    @rx.event(background=True)
    async def confirm_retire_product(self) -> AsyncIterator[rx.event.EventSpec]:
        """The open product leaves the catalog; the editor closes on its card's absence.
        A refused write re-reads the list, so the screen shows what is really stored."""
        async with self:
            self.retire_product_name = ""
            if self.media_busy or self.edit_saving or not self.selected_id:
                return
            self.edit_saving = True
            self.error = ""
            product_id = UUID(self.selected_id)
            name = self.selected.name if self.selected is not None else ""
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.edit_saving = False
            return
        tenant_id, brand_id, _ = ids
        failed = ""
        try:
            await asyncio.to_thread(deactivate_product, tenant_id, product_id)
        except KeyError:
            failed = _PRODUCT_GONE
        except CatalogError as exc:  # the service's own sentence, in Spanish
            failed = str(exc.args[0]) if exc.args else _DB_ERROR
        except SQLAlchemyError as exc:
            logger.error("product retire failed: %s", type(exc).__name__)
            failed = _DB_ERROR
        follow: list[rx.event.EventSpec] = []
        if not failed:
            async with self:
                # another product may be open by now: its editor and typing stay
                if self.selected_id == str(product_id):
                    self.selected_id = ""
                    self.edit_error = ""
                    self.leave_open = False
                    self._leave_target = ""
                    follow = self._close_nav()
        await self._refresh(tenant_id, brand_id)
        async with self:
            self.edit_saving = False
            here = self.selected_id == str(product_id)
            if failed and here and self.selected is not None:
                self.edit_error = failed
            elif failed and here:  # gone from the list: the editor closed, say it on the page
                self.selected_id = ""
                self.error = failed
                follow = self._close_nav()
            closed = not self.selected_id
        if not failed:
            yield rx.toast.success(
                f"«{name}» ya no se ofrece. Lo encuentras en «Más opciones», «Ya no se ofrecen».",
                duration=_TOAST_MS,
            )
        elif not here:
            yield rx.toast.error(failed, duration=_TOAST_MS)
        for event in follow:
            yield event
        if not failed and closed:
            yield rx.call_script(_FOCUS_AFTER_RETIRE)

    @rx.event
    def toggle_retired(self) -> rx.event.EventSpec:
        """«Ya no se ofrecen (N)» / «Ver todos los productos». The focus goes to the way
        back, or to «Productos» on leaving."""
        self.only_retired = not self.only_retired
        if self.only_retired:
            self.only_missing_photo = False
            self.only_wa_problems = False
        return rx.call_script(_FOCUS_AFTER_RETIRE)

    @rx.event
    def show_offered(self) -> None:
        self.only_retired = False

    @rx.event(background=True)
    async def offer_again(self, product_id: str) -> AsyncIterator[rx.event.EventSpec]:
        """«Volver a ofrecer»: one tap, no dialog (nothing is lost either way)."""
        async with self:
            product = next((p for p in self.retired_products if p.product_id == product_id), None)
            if self.restoring_id or product is None:
                return
            self.restoring_id = product_id
            self._process = _PROCESS
        failed = ""
        cutting = ask_update = False
        try:
            ids = await self._session_ids()
            if ids is None:
                return
            tenant_id, brand_id, _ = ids
            try:
                await asyncio.to_thread(reactivate_product, tenant_id, UUID(product_id))
            except KeyError:
                failed = _OFFER_GONE
            except (CatalogError, SQLAlchemyError) as exc:
                logger.error("product restore failed: %s", type(exc).__name__)
                failed = (
                    f"No pudimos volver a ofrecer «{product.name}». "
                    "Inténtalo otra vez en un minuto."
                )
            cutting = await self._refresh(tenant_id, brand_id)
        finally:
            async with self:
                self.restoring_id = ""
        if failed:  # a toast: the owner tapped a card far below the page's callout
            yield rx.toast.error(failed, duration=_TOAST_MS)
        else:
            async with self:
                if self.wa_ready:
                    from . import catalog_whatsapp_vm as wa_vm  # noqa: PLC0415 — cycle
                    from .catalog_whatsapp_state import (  # noqa: PLC0415 — cycle
                        CatalogWhatsAppState,
                    )

                    wa = await self.get_state(CatalogWhatsAppState)
                    # already there, or on its way: nothing to ask of them
                    ask_update = wa.connected and wa.card_kind.get(product_id) not in (
                        wa_vm.CARD_SYNCED,
                        wa_vm.CARD_UPLOADING,
                    )
            text = f"«{product.name}» ya está otra vez en tu Galería."
            if ask_update:
                text += " Para que salga en tu catálogo de WhatsApp, actualízalo."
            yield rx.toast.success(text, duration=_TOAST_MS)
            yield rx.call_script(_FOCUS_AFTER_RETIRE)
        if cutting:
            from .catalog_cutout_state import CatalogCutoutState  # noqa: PLC0415 — cycle

            yield CatalogCutoutState.watch

    @rx.event
    def set_edit_name(self, value: str) -> None:
        self.edit_name = value

    @rx.event
    def set_edit_description(self, value: str) -> None:
        self.edit_description = value

    @rx.event
    def set_edit_category(self, value: str) -> None:
        self.edit_category = value

    @rx.event
    def set_edit_price(self, value: str) -> None:
        self.edit_price = value
        self.edit_error = ""

    @rx.event
    def set_edit_currency(self, value: str) -> None:
        self.edit_currency = currency_from_choice(value)

    @rx.event
    def set_edit_stock(self, value: str) -> None:
        self.edit_stock = value
        self.edit_stock_error = ""

    @rx.event(background=True)
    async def save_product(self) -> AsyncIterator[rx.event.EventSpec]:
        stay: list[rx.event.EventSpec] | None = None
        async with self:
            if self.edit_saving or not self.selected_id:
                return
            price = None
            self.edit_error = ""
            if not self.edit_name.strip():
                self.edit_error = _NAME_REQUIRED
                stay = self._stay_after_refusal()
            else:
                try:
                    price = parse_price_input(self.edit_price)
                except ValueError as exc:
                    self.edit_error = str(exc)
                    stay = self._stay_after_refusal()
                try:
                    stock = parse_stock_input(self.edit_stock)
                    self.edit_stock_error = ""
                except ValueError as exc:
                    self.edit_stock_error = str(exc)
                    stay = stay if stay is not None else self._stay_after_refusal()
            if stay is None:
                self.edit_saving = True
                self.edit_error = ""
                product_id = UUID(self.selected_id)
                form = (self.edit_name, self.edit_description, self.edit_category)
                currency = self.edit_currency
                # untouched «Disponibles» is not written back over a newer count
                changed = self.edit_stock.strip() != self._stock_shown
                stock_change = (parse_stock_input(self._stock_shown), stock) if changed else None
        if stay is not None:
            for event in stay:
                yield event
            return
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.edit_saving = False
                self._leave_target = ""
                self._wa_after_save = ""
            return
        tenant_id, brand_id, _ = ids
        name, description, category = form
        try:
            await asyncio.to_thread(
                lambda: update_product(
                    tenant_id,
                    product_id,
                    name=name,
                    description=description,
                    category=category,
                    price_amount=price,
                    price_currency=currency,
                    stock_change=stock_change,
                )
            )
        except StockChanged as exc:
            now = "" if exc.stock is None else str(exc.stock)
            async with self:
                self.edit_saving = False
                self.products = [
                    dataclasses.replace(p, stock_qty=now) if p.product_id == str(product_id) else p
                    for p in self.products
                ]
                if self.selected_id == str(product_id):
                    self.edit_stock_error = str(exc)
                    # what they typed stays; the next save is compared with the count of now
                    self._stock_shown = now
                    stay = self._stay_after_refusal()
                else:  # another product is open now: only say it
                    self._wa_after_save = ""
                    stay = [rx.toast.error(str(exc), duration=_TOAST_MS)]
            for event in stay:
                yield event
            return
        except CatalogError as exc:
            async with self:
                self.edit_saving = False
                self.edit_error = str(exc.args[0]) if exc.args else _NAME_REQUIRED
                stay = self._stay_after_refusal()
            for event in stay:
                yield event
            return
        except KeyError:  # UnknownProduct: the row vanished under us
            async with self:
                self.edit_saving = False
                self.edit_error = _PRODUCT_GONE
                stay = self._stay_after_refusal()
            for event in stay:
                yield event
            return
        except SQLAlchemyError as exc:
            logger.error("product update failed: %s", type(exc).__name__)
            async with self:
                self.edit_saving = False
                self.edit_error = _DB_ERROR
                stay = self._stay_after_refusal()
            for event in stay:
                yield event
            return
        await self._refresh(tenant_id, brand_id)
        async with self:
            # Saving closes the editor (request 2026-10-22): the card is what is left,
            # with the saved name and price on it — or, from «Guardar y salir» on the way
            # to another product, that product's editor (m-24842976).
            self.edit_saving = False
            self.edit_error = ""
            follow = self._leave(self._leave_target)
            send, self._wa_after_save = self._wa_after_save, ""
        yield rx.toast.success(_SAVED, duration=_TOAST_MS)
        for event in follow:
            yield event
        if send and send == str(product_id):
            # «Guardar y subir a WhatsApp»: saved, now the owner's upload (m-25017357)
            from .catalog_whatsapp_state import CatalogWhatsAppState  # noqa: PLC0415 — cycle

            yield CatalogWhatsAppState.send_one(send)

    def _stay_after_refusal(self) -> list[rx.event.EventSpec]:
        """A save that did not land keeps the editor open, and forgets where
        «Guardar y salir» was going. On the phone the reason under the fields may be
        out of view, so it is said as a toast too."""
        self._leave_target = ""
        self._wa_after_save = ""
        reason = self.edit_error or self.edit_stock_error
        return [*self._restore_url(), rx.toast.error(reason, duration=_TOAST_MS)]

    # -- media --------------------------------------------------------------------------

    @rx.event
    async def handle_media_upload(self, files: list[rx.UploadFile]) -> rx.event.EventSpec | None:
        """Park the dropped files (FOREGROUND, see the module docstring) and chain the
        background ingest that normalizes and stores them one at a time."""
        if not files or not self.selected_id:
            return None
        parked, errors = await self._park(files)
        self.upload_error = " · ".join(filter(None, [self.upload_error, *errors]))
        if not parked:
            return None
        self._pending = [
            *self._pending,
            *([path, name, self.selected_id] for path, name in parked),
        ]
        self.upload_total = len(self._pending) + self.upload_done
        if self.uploading:
            return None  # the running ingest picks the new files up
        self.upload_done = 0
        self.upload_total = len(self._pending)
        return CatalogState.ingest_pending

    async def _park(self, files: list[rx.UploadFile]) -> tuple[list[list[str]], list[str]]:
        """Stage uploads in bounded chunks and report each failure alongside successes."""
        auth = await self.get_state(AuthState)
        tenant_id = tenant_uuid(auth.session_tenant_id)
        if tenant_id is None:
            return [], [_NO_SESSION]
        staging = _staging_dir(tenant_id)
        try:
            await asyncio.to_thread(staging.mkdir, parents=True, exist_ok=True)
        except OSError:
            return [], [_UPLOAD_UNREADABLE]
        parked: list[list[str]] = []
        errors: list[str] = []
        for upload in files:
            name = upload.name or "archivo"
            video = Path(name).suffix.lower() in {".mp4", ".m4v", ".mov"}
            limit = MAX_VIDEO_BYTES if video else MAX_PHOTO_BYTES
            path = staging / f"{uuid4().hex}_{Path(name).name}"
            try:
                with path.open("xb") as target:
                    size = 0
                    while chunk := await upload.read(_UPLOAD_CHUNK_BYTES):
                        size += len(chunk)
                        if size > limit:
                            raise ValueError("upload too large")
                        await asyncio.to_thread(target.write, chunk)
            except Exception as exc:  # noqa: BLE001 — reject one file, keep the others
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                if isinstance(exc, ValueError) and str(exc) == "upload too large":
                    subject = "el video supera 100 MB" if video else "la foto supera 25 MB"
                    errors.append(f"{name}: {subject}. Elige otro archivo.")
                else:
                    errors.append(f"{name}: {_UPLOAD_UNREADABLE}")
                continue
            parked.append([str(path), name])
        return parked, errors

    @rx.event(background=True)
    async def ingest_pending(self) -> AsyncIterator[None]:
        """Normalize + store every parked file through the service, reporting progress
        per file; errors are collected (a bad clip does not stop the photos)."""
        async with self:
            if self.uploading or not self._pending:
                return
            self.uploading = True
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.uploading = False
                self._pending = []
            return
        tenant_id, brand_id, _ = ids
        failures: list[str] = []
        while True:
            async with self:
                if not self._pending:
                    break
                path_str, name, product_str = self._pending[0]
                self._pending = self._pending[1:]
                self.upload_current = name
            yield
            path = Path(path_str)
            try:
                product_id = UUID(product_str)
                data = await asyncio.to_thread(path.read_bytes)
                # m-25017273: Pillow or the ffmpeg transcode, one heavy job at a time in
                # this process (shared with «Subir»'s photos); it waits, never fails
                async with heavy_media_slot():
                    await run_heavy_in_thread(
                        lambda: add_media(tenant_id, product_id, data=data, filename=name)
                    )
            except CatalogError as exc:
                failures.append(f"{name}: {exc.args[0] if exc.args else 'no se pudo procesar'}")
            except (KeyError, ValueError):
                failures.append(f"{name}: {_PRODUCT_GONE}")
            except SQLAlchemyError as exc:
                logger.error("media add failed: %s", type(exc).__name__)
                failures.append(f"{name}: {_DB_ERROR}")
            except OSError:
                failures.append(f"{name}: {_UPLOAD_UNREADABLE}")
            finally:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            async with self:
                self.upload_done += 1
            yield
        cutting = await self._refresh(tenant_id, brand_id)
        async with self:
            self.uploading = False
            self.upload_current = ""
            self.upload_done = 0
            self.upload_total = 0
            self.upload_error = " · ".join(filter(None, [self.upload_error, *failures]))
        if cutting:
            from .catalog_cutout_state import CatalogCutoutState  # noqa: PLC0415 — cycle

            yield CatalogCutoutState.watch

    # -- the order of the media: the first photo is the primary (request 2026-10-22) ----

    @rx.event
    def media_pick(self, media_id: str) -> None:
        """A tile was lifted (`assets/rank-drag.js` fires `dragstart` on it); `media_drop`
        on the tile it is released over does the move."""
        self.media_dragging = media_id

    @rx.event
    def media_drop(self, target_id: str) -> rx.event.EventSpec | None:
        source, self.media_dragging = self.media_dragging, ""
        if not source or source == target_id:
            return None
        return self._place(source, target_id)

    @rx.event
    def make_primary(self, media_id: str) -> rx.event.EventSpec | None:
        """«Hacer principal» = put it first: the order IS the choice."""
        return self._place(media_id, None)

    def _place(self, media_id: str, before: str | None) -> rx.event.EventSpec | None:
        """`media_id` takes `before`'s slot as the grid showed it (the front when None):
        the same remove-then-insert `rank-drag.js` animates, so the screen never snaps
        back. The new order waits in `_media_order` for `sync_media_order`."""
        product = self.selected
        if product is None:
            return None
        ids = [m.media_id for m in product.media]
        if media_id not in ids or (before is not None and before not in ids):
            return None
        target = ids.index(before) if before is not None else 0
        ids.remove(media_id)
        ids.insert(target, media_id)
        self._media_order = ids
        return CatalogState.sync_media_order

    @rx.event(background=True)
    async def sync_media_order(self) -> AsyncIterator[rx.event.EventSpec]:
        async with self:
            if self.media_busy or not self.selected_id or not self._media_order:
                return
            self.media_busy = True
            self.upload_error = ""
            product_id = UUID(self.selected_id)
            order = list(self._media_order)
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.media_busy = False
            return
        tenant_id, brand_id, _ = ids
        failed = False
        try:
            await asyncio.to_thread(reorder_media, tenant_id, product_id, order)
        except KeyError:  # UnknownProduct: the media changed under us
            failed = True
            async with self:
                self.upload_error = _PRODUCT_GONE
        except SQLAlchemyError as exc:
            failed = True
            logger.error("media reorder failed: %s", type(exc).__name__)
            async with self:
                self.upload_error = _DB_ERROR
        await self._refresh(tenant_id, brand_id)
        async with self:
            self.media_busy = False
            self._media_order = []
        if not failed:
            yield rx.toast.success(_ORDER_SAVED, duration=_TOAST_MS)

    @rx.event
    def toggle_missing_photo(self) -> None:
        """«Ver los 2 sin foto» / «Ver todos los productos» (m-24842977)."""
        self.only_missing_photo = not self.only_missing_photo
        if self.only_missing_photo:
            self.only_wa_problems = False
            self.only_retired = False

    @rx.event
    def ask_remove_media(self, media_id: str) -> None:
        """«Quitar» opens «¿Quitar esta foto?» first (m-24842977): nothing is removed
        until «Sí, quitar»."""
        if self.media_busy:
            return
        self.remove_media_id = media_id

    @rx.event
    def set_remove_media_open(self, value: bool) -> None:
        if not value:
            self.remove_media_id = ""

    @rx.event
    def confirm_remove_media(self) -> rx.event.EventSpec | None:
        media_id, self.remove_media_id = self.remove_media_id, ""
        if not media_id:
            return None
        return CatalogState.delete_media(media_id)

    @rx.event(background=True)
    async def delete_media(self, media_id: str) -> None:
        await self._media_action(media_id, remove_media)

    async def _media_action(self, media_id: str, action: object) -> None:
        async with self:
            if self.media_busy or not self.selected_id:
                return
            self.media_busy = True
            self.upload_error = ""
            product_id = UUID(self.selected_id)
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.media_busy = False
            return
        tenant_id, brand_id, _ = ids
        try:
            try:
                await asyncio.to_thread(action, tenant_id, product_id, UUID(media_id))  # type: ignore[arg-type]
                async with self:
                    self._forget_in_use()
            except MediaInUse as exc:  # m-25017286: a publication uses it — say which
                async with self:
                    self.upload_error = str(exc.args[0]) if exc.args else _DB_ERROR
                    self.in_use_pieces = in_use_rows(exc.holders)
                    self._in_use_text = self.upload_error
                    self.in_use_video = exc.video
                    self._in_use_media_id = media_id
            except KeyError:
                async with self:
                    self.upload_error = _PRODUCT_GONE
            except CatalogError as exc:  # the service's own sentence, in Spanish
                async with self:
                    self.upload_error = str(exc.args[0]) if exc.args else _DB_ERROR
            except SQLAlchemyError as exc:
                logger.error("media action failed: %s", type(exc).__name__)
                async with self:
                    self.upload_error = _DB_ERROR
            await self._refresh(tenant_id, brand_id)
        finally:
            async with self:
                self.media_busy = False


_BROWSER_IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_VIDEOS = {".mp4", ".mov", ".m4v", ".webm"}


def _notice_show_for(tenant_id: UUID, brand_id: UUID) -> bool:
    """Blocking: whether «N productos sin categoría» shows now (m-24955838). A failed
    read hides it — a suggestion never breaks the list."""
    try:
        return uncategorized_notice(tenant_id, brand_id)[1]
    except Exception as exc:  # noqa: BLE001
        logger.warning("uncategorized notice read failed: %s", type(exc).__name__)
        return False


def _media_in(product: ProductVM | None, media_id: str) -> ProductMediaVM | None:
    """The photo or clip `media_id` of the open product, if it is still there."""
    if product is None or not media_id:
        return None
    return next((m for m in product.media if m.media_id == media_id), None)


def _preview_row(path_str: str, name: str) -> dict[str, str]:
    """How the form draws one staged file: its key under the upload dir (what
    `rx.get_upload_url` serves) and whether a browser can show it as a picture."""
    suffix = Path(name).suffix.lower()
    kind = "image" if suffix in _BROWSER_IMAGES else ("video" if suffix in _VIDEOS else "file")
    try:
        key = Path(path_str).resolve().relative_to(rx.get_upload_dir().resolve()).as_posix()
    except ValueError:  # parked somewhere else (tests): nothing to preview
        key = ""
        kind = "file"
    return {"name": name, "key": key, "kind": kind}


def _staging_dir(tenant_id: UUID) -> Path:
    return rx.get_upload_dir() / "uploads" / str(tenant_id) / _STAGING


def _sweep_staging(tenant_id: UUID, *, now: float | None = None) -> None:
    """Delete the tenant's parked files older than `_STAGING_TTL_S`: the ingest unlinks
    what it consumes, but a closed tab or a crash leaves the rest behind for good."""
    cutoff = (time.time() if now is None else now) - _STAGING_TTL_S
    try:
        entries = list(_staging_dir(tenant_id).iterdir())
    except OSError:
        return
    for entry in entries:
        try:
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                entry.unlink(missing_ok=True)
        except OSError:
            pass
