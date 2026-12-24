"""The steps of «¿Cómo se vería tu marca?» that ask for what is missing (m-25042557): is this
photo good?, or pick one and say which product it is. Part of `StyleChoiceState`, which reads the
page and asks for the round.

A photo is confirmed by the owner's tap and nothing else. The one that is picked waits outside
the catalogue until it has a product: leaving before that saves nothing, and coming back shows
the same step."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from io import BytesIO
from pathlib import Path
from typing import IO, Any
from uuid import UUID

import reflex as rx
from qualify_api.catalog.service import CatalogError, UnknownProduct

from . import brand_style_choice_provider as provider
from . import brand_style_choice_vm as vm
from .brand_style_choice_vm import CatalogPhoto, ProductChoice
from .brand_style_state import _session
from .catalog_choose_vm import ChoiceVM, ProductChoicesVM
from .catalog_vm import parse_price_input
from .fresh_mark import fresh_mark, mark_field
from .heavy_media import heavy_media_slot, run_heavy_in_thread
from .photo_upload_vm import BUSY_TEXT, progress_text
from .ui.steps import settle_step
from .upload_images import (
    PHOTO_MAX_BYTES,
    PhotoBusy,
    PhotoTooBig,
    PhotoUnreadable,
    normalize_photo_when_free,
)

logger = logging.getLogger(__name__)

UPLOAD_ID = "estilo-foto"
#: The picked photo as it is kept until it has a product: the catalogue makes its own from it.
DRAFT_MAX_BYTES = 8 * 1024 * 1024
#: An upload that stops moving never says it failed: after this long without a new byte, the
#: owner is told.
UPLOAD_STALLED_S = 20
UPLOAD_CHECK_S = 4
#: How many times a photo of the catalogue is asked for again when it does not load.
PHOTO_WAITS_S = (0, 2)


def _page_state() -> Any:
    """The state these steps are part of: its events are the ones the page can run."""
    from .brand_style_choice_state import StyleChoiceState  # noqa: PLC0415 — cycle

    return StyleChoiceState


class StylePhotoSteps(rx.State, mixin=True):
    #: `needs` were read: before that no step is drawn
    needs_known: bool = False
    photo: CatalogPhoto = CatalogPhoto()
    products: list[ProductChoice] = []
    whatsapp: bool = False
    currency: str = ""
    #: whether there is any photo in the business's Galería to choose from
    has_gallery: bool = False

    gallery_open: bool = False
    #: its photos are being read, or the chosen one is
    gallery_busy: bool = False
    gallery_error: str = ""
    gallery_products: list[ProductChoicesVM] = []
    gallery_business: list[ChoiceVM] = []

    #: a brand with a loaded style: its owner said yes to `vm.OWN_TEXT` (m-25389267)
    wants: bool = False
    #: the owner wants another photo than the one of the catalogue, or than the round had
    asking: bool = False
    #: the picked photo, still without a product (a key of the upload folder)
    draft: str = ""
    #: which product is it? Only for the photo of `_confirmed`
    naming: bool = False
    #: the photo of a round was not what it was: the one there is now is asked about
    checking: bool = False
    #: the pictures that loaded: until they do, there is nothing to say yes to
    loaded: list[str] = []
    photo_error: str = ""
    uploading: bool = False
    upload_percent: int = 0

    #: `vm.NEW`, a product's id, or "" (nothing touched: a new one)
    product_choice: str = ""
    new_name: str = ""
    new_price: str = ""
    name_error: str = ""
    price_error: str = ""
    form_error: str = ""

    #: the logo was missing when the owner started: it counts as a step already done
    _had_no_logo: bool = False
    #: the picked photo «Usar esta foto» said yes to (its key): another one has none
    _confirmed: str = ""
    #: the product created for it, out of the catalogue until it has its photo
    _made: str = ""
    #: the picked photo once it is in the catalogue, by product: trying again, or going to
    #: another product and back, does not add it twice
    _draft_media: dict[str, str] = {}
    #: one per upload: a late one never answers for another
    _upload: int = mark_field()
    _photo_tries: int = 0
    #: the page load whose address says the step, as the browser confirmed: only there can an
    #: address without it mean «atrás» (a page that is closed does not always say so)
    _step_in: str = ""

    # --- what the page reads ----------------------------------------------------------------

    @rx.var
    def photo_step(self) -> str:
        """`vm.STEP_*`, or "" when nothing is being asked for."""
        if self.loading or self.load_error or self.done or not self.needs_known:
            return ""
        if self.inviting:
            return ""
        if self.kind == vm.NO_LOGO:
            return vm.STEP_LOGO
        if self.kind not in vm.ASKS_PHOTO and not (self.kind == vm.OPTIONS and self.asking):
            return ""
        if self.naming and self._is_confirmed() and not self.uploading:
            return vm.STEP_PRODUCT
        # a photo that a round could not use is not offered again
        offered = not self.asking and self.kind != vm.FAILED_PHOTO
        if self.photo.media_id and (offered or self.checking):
            return vm.STEP_CHECK
        if not self.draft or self.uploading:
            return vm.STEP_PICK
        return vm.STEP_PICKED

    def _is_confirmed(self) -> bool:
        return self.draft != "" and self._confirmed == self.draft

    def _count(self) -> tuple[int, int]:
        return vm.step_count(
            self.photo_step, had_no_logo=self._had_no_logo, has_photo=bool(self.photo.media_id)
        )

    @rx.var
    def step_no(self) -> int:
        return self._count()[0]

    @rx.var
    def step_total(self) -> int:
        return self._count()[1]

    @rx.var
    def photo_ready(self) -> bool:
        shown = (
            [self.photo.url, self.photo.cut_url]
            if self.photo_step == vm.STEP_CHECK
            else [self.draft]
        )
        return shown[0] != "" and all(one in self.loaded for one in shown if one)

    @rx.var
    def upload_text(self) -> str:
        return progress_text(self.upload_percent) if self.uploading else ""

    @rx.var
    def is_new_product(self) -> bool:
        return self.product_choice in ("", vm.NEW)

    # --- keeping ----------------------------------------------------------------------------

    def _discard_files(self) -> None:
        """Also what a logout calls (`AuthState`): the picked photo is on disk."""
        if self.draft:
            provider.draft_path(self.draft).unlink(missing_ok=True)
        self._forget_draft()

    def _forget_draft(self) -> None:
        self.draft = self._confirmed = self._made = ""
        self._draft_media = {}

    def _clear_steps(self) -> None:
        """Over, or another business: nothing of the photo stays."""
        try:
            self._discard_files()
        except OSError as exc:  # the catalogue's cleaning takes it later
            logger.warning("style photo not deleted: %s", type(exc).__name__)
            self._forget_draft()
        self.wants = self.asking = self.naming = self.checking = self.uploading = False
        self._step_in = ""
        self.product_choice = self.new_name = self.new_price = ""
        self._close_gallery()
        self._say_nothing()

    def _close_gallery(self) -> None:
        self.gallery_open = self.gallery_busy = False
        self.gallery_error = ""
        self.gallery_products, self.gallery_business = [], []

    def _say_nothing(self) -> None:
        self.photo_error = self.name_error = self.price_error = self.form_error = ""

    def _show_needs(self, needs: vm.Needs | None) -> None:
        self.needs_known = needs is not None
        if needs is None:
            return
        if (needs.photo.media_id, needs.photo.cut_id) != (self.photo.media_id, self.photo.cut_id):
            self._photo_tries = 0
        self.photo, self.products = needs.photo, needs.products
        self.whatsapp, self.currency = needs.whatsapp, needs.currency
        self.has_gallery = needs.gallery
        if not self.is_new_product and self.product_choice not in {p.id for p in needs.products}:
            self.product_choice = ""

    async def _read_needs(self, tenant_id: UUID, *, renew: bool = False, first: str = "") -> bool:
        """False when they could not be read, or the business is another one now."""
        try:
            needs = await asyncio.to_thread(
                provider.read_needs, tenant_id, renew=renew, first=first
            )
        except Exception as exc:  # noqa: BLE001 — the caller says so
            logger.warning("style photo needs not read: %s", type(exc).__name__)
            return False
        async with self:
            if self._tenant != str(tenant_id):
                return False
            self._show_needs(needs)
        return True

    # --- the address ------------------------------------------------------------------------

    def _photo_no(self) -> int:
        return 2 if self._had_no_logo else 1

    def _address_no(self) -> int:
        """The step the address should say: 0 while it is the page's own."""
        if self.photo_step == vm.STEP_PRODUCT:
            return self._photo_no() + 1
        if self.photo_step == vm.STEP_LOGO:
            return int(self.wants)
        return self._photo_no() if (self.asking or self.wants) and self.photo_step else 0

    @staticmethod
    def _to_address(script: str) -> rx.event.EventSpec:
        return rx.call_script(script, callback=_page_state().step_addressed)

    @rx.event
    def step_addressed(self, document: str = "") -> None:
        """The browser wrote the address: from here on «atrás» goes back one step."""
        self._step_in = str(document) if self._address_no() > 0 else ""

    def _follow_steps(self, document: str) -> list[rx.event.EventSpec] | None:
        """The browser's «atrás» and «adelante» among the steps."""
        if self.busy or self.uploading or not (self.photo_step or self.inviting):
            return None
        before, at = self.photo_step, vm.step_param(self._query())
        if at == 0 and (not document or document != self._step_in):
            return None
        # with the options behind, the address is what asks for a photo; without them the page is
        if self.own and self.kind in vm.NOTHING_ASKED:
            # with what is said to a brand with a loaded style behind, any step is in the address
            self.wants, self.asking = at > 0, self.asking and at > 0
        else:
            self.asking = at >= self._photo_no()
        self.naming = at > self._photo_no()
        self._step_in = document if at > 0 else ""
        if self.photo_step != before:
            self._close_gallery()  # «atrás» with the panel open leaves both
        events = [settle_step()] if self.photo_step not in ("", before) else []
        if at > self._address_no():  # «adelante» to the product of a photo nobody said yes to
            events.append(self._to_address(vm.step_set_script(self._address_no())))
        return events or None

    def _resume(self) -> rx.event.EventSpec | None:
        """On arrival: the step the owner left, with its address."""
        if self.kind == vm.OPTIONS:
            # the options are what they came for
            self.asking = self.naming = self.checking = False
        if self.draft and not provider.draft_path(self.draft).is_file():
            self._forget_draft()
        self.naming = self.naming and self._is_confirmed()
        number = self._address_no()
        if number == vm.step_param(self._query()) == 0:
            return None
        return self._to_address(vm.step_set_script(number))

    # --- the photo --------------------------------------------------------------------------

    @rx.event
    def photo_loaded(self, address: str) -> None:
        if address and address not in self.loaded:
            self.loaded = [*self.loaded, address][-4:]

    @rx.event(background=True)
    async def photo_failed(self, address: str) -> None:
        """A picture did not load. One of the catalogue gets a new address, `PHOTO_WAITS_S`
        times; then the owner can only use another."""
        async with self:
            tenant_id, _login = await _session(self)
            if tenant_id is None or not address:
                return
            if address == self.draft:
                self.naming = False
                self._discard_files()
                self.photo_error = vm.PHOTO_UNREADABLE
                return
            if address not in (self.photo.url, self.photo.cut_url):
                return
            tried = self._photo_tries
            if tried >= len(PHOTO_WAITS_S):
                self.photo_error = vm.PHOTO_UNREADABLE
                return
            self._photo_tries, asked = tried + 1, self.photo.media_id
        await asyncio.sleep(PHOTO_WAITS_S[tried])
        await self._read_needs(tenant_id, renew=True, first=asked)
        async with self:
            # the same address again: the browser would not ask for it a second time
            if address in (self.photo.url, self.photo.cut_url):
                self.photo_error = vm.PHOTO_UNREADABLE

    @rx.event
    def want_options(self) -> list[rx.event.EventSpec] | None:
        """«Preparar otras opciones» of a brand with a loaded style: what is missing, and the
        photo. No round is asked for here."""
        if self.busy or self.loading or not (self.inviting and self.needs_known):
            return None
        self.wants, self.notice = True, ""
        self._say_nothing()
        return [self._to_address(vm.step_push_script(self._address_no())), settle_step()]

    @rx.event(background=True)
    async def ask_photo(self) -> AsyncIterator[rx.event.EventSpec | None]:
        """«Elegir foto», with the options of before behind."""
        async with self:
            tenant_id, _login = await _session(self)
            if tenant_id is None or self.busy or self.kind != vm.OPTIONS:
                return
            self.notice = ""
        read = await self._read_needs(tenant_id)
        async with self:
            if self._tenant != str(tenant_id):
                return
            if not read:
                self.notice = vm.LOAD_FAILED
                return
            self.asking, self.checking = True, False
            self._say_nothing()
            number = self._address_no()
        yield self._to_address(vm.step_push_script(number))
        yield settle_step()

    @rx.event
    def other_photo(self) -> list[rx.event.EventSpec] | None:
        """«Usar otra foto» of the catalogue's one, and «Elegir otra» of the picked one."""
        if self.busy or self.photo_step not in (vm.STEP_CHECK, vm.STEP_PICKED):
            return None
        self._say_nothing()
        self.notice = ""
        if self.photo_step == vm.STEP_PICKED:
            self._discard_files()
            return [settle_step()]
        asked, self.asking, self.checking = self.asking, True, False
        # over the options, or a brand's loaded style, the address already says this step
        if asked or self.wants:
            return [settle_step()]
        return [self._to_address(vm.step_push_script(self._address_no())), settle_step()]

    @rx.event
    def begin_upload(self) -> rx.event.EventSpec:
        self.uploading, self.upload_percent = True, 0
        self._say_nothing()
        self._upload = fresh_mark()
        return _page_state().watch_upload(self._upload)

    @rx.event
    def upload_progress(self, progress: dict[str, Any]) -> None:
        try:
            percent = int(float(progress.get("progress", 0) or 0) * 100)
        except (TypeError, ValueError, AttributeError):
            return
        if self.uploading:
            self.upload_percent = max(self.upload_percent, min(100, percent))

    @rx.event(background=True)
    async def watch_upload(self, upload: int) -> AsyncIterator[rx.event.EventSpec | None]:
        """The browser does not say when the network cuts an upload: one that stops moving did."""
        seen, since = -1, time.monotonic()
        while True:
            await asyncio.sleep(UPLOAD_CHECK_S)
            async with self:
                if not self.uploading or self._upload != upload:
                    return
                if self.upload_percent != seen:
                    seen, since = self.upload_percent, time.monotonic()
                elif time.monotonic() - since >= UPLOAD_STALLED_S:
                    self.uploading, self.photo_error = False, vm.PHOTO_NOT_SENT
                    break
        yield rx.cancel_upload(UPLOAD_ID)  # else the next one waits behind it

    @rx.event
    def photo_refused(self, rejected: list[dict[str, Any]]) -> None:
        self.uploading, self.photo_error = False, vm.refused_file(rejected)

    @rx.event
    async def take_photo(self, files: list[rx.UploadFile]) -> rx.event.EventSpec | None:
        """The picked photo, checked before anything is created. Not a background event: Reflex
        does not take uploads there."""
        try:
            tenant_id, _login = await _session(self)
            if tenant_id is None or not files or not self.photo_step or self.busy:
                return None
            self._say_nothing()
            key = ""
            try:
                key, self.photo_error = await self._checked(tenant_id, files[0])
            except Exception as exc:  # noqa: BLE001 — half a file, a full disk: not kept
                logger.warning("style photo not kept: %s", type(exc).__name__)
                self.photo_error = vm.PHOTO_NOT_SENT
            if not key:
                return None
            self._discard_files()
            self.draft, self.naming = key, False
        finally:
            self.uploading = False
        return settle_step()

    async def _checked(self, tenant_id: UUID, file: rx.UploadFile) -> tuple[str, str]:
        """(its key, what is wrong with it)."""
        name = Path(file.name or "foto").name
        if vm.is_video(name, file.content_type or ""):
            return "", vm.PHOTO_IS_VIDEO
        return await self._kept(tenant_id, file.file, name, file.size or 0)

    async def _kept(
        self, tenant_id: UUID, file: IO[bytes], name: str, size: int
    ) -> tuple[str, str]:
        """An uploaded photo or one of the Galería, with the same checks."""
        if size > PHOTO_MAX_BYTES:
            return "", vm.PHOTO_HEAVY
        try:
            file.seek(0)
            kept = await normalize_photo_when_free(file, name, jpeg_max_bytes=DRAFT_MAX_BYTES)
        except PhotoUnreadable:
            return "", vm.PHOTO_UNREADABLE
        except PhotoTooBig:
            return "", vm.PHOTO_HEAVY
        except PhotoBusy:
            return "", BUSY_TEXT
        if not vm.large_enough(kept.width, kept.height):
            return "", vm.PHOTO_SMALL
        return await asyncio.to_thread(provider.keep_draft, tenant_id, kept.data), ""

    # --- a photo of the Galería --------------------------------------------------------------

    @rx.event(background=True)
    async def open_gallery(self) -> None:
        """«Elegir una que ya subiste»."""
        async with self:
            tenant_id, _login = await _session(self)
            if tenant_id is None or self.busy or self.uploading:
                return
            if self.photo_step != vm.STEP_PICK or self.gallery_busy:
                return
            self._close_gallery()
            self.gallery_open = self.gallery_busy = True
        found = None
        try:
            found = await asyncio.to_thread(provider.gallery, tenant_id)
        except Exception as exc:  # noqa: BLE001 — the panel says so
            logger.warning("style gallery not read: %s", type(exc).__name__)
        async with self:
            if self._tenant != str(tenant_id) or not self.gallery_open:
                return
            self.gallery_busy = False
            if found is None:
                self.gallery_error = vm.GALLERY_FAILED
            else:
                self.gallery_products, self.gallery_business = found.products, found.business

    @rx.event
    def set_gallery_open(self, value: bool) -> None:
        if not value and not self.busy:
            self._close_gallery()

    @rx.event(background=True)
    async def pick_from_gallery(self, token: str) -> AsyncIterator[rx.event.EventSpec | None]:
        """One of a product goes back to «¿Se ve bien tu producto?», as a round would use it.
        One of the business is a picked photo: it still needs its product. Nothing is confirmed
        here."""
        async with self:
            tenant_id, _login = await _session(self)
            shown = vm.GalleryPhotos(self.gallery_products, self.gallery_business).tokens
            if tenant_id is None or self.busy or self.gallery_busy or token not in shown:
                return
            if self.photo_step != vm.STEP_PICK:
                return
            self.busy = self.gallery_busy = True
            self.gallery_error = ""
            self._say_nothing()
        origin, _, media_id = token.partition(":")
        key = problem = ""
        try:
            if origin == "p":
                if not await self._read_needs(tenant_id, first=media_id):
                    problem = vm.GALLERY_PHOTO_FAILED
            else:
                data = await asyncio.to_thread(provider.gallery_photo, tenant_id, media_id)
                key, problem = await self._kept(tenant_id, BytesIO(data), "foto.jpg", len(data))
        except LookupError:
            problem = vm.GALLERY_PHOTO_GONE
        except Exception as exc:  # noqa: BLE001 — the owner can try again
            logger.warning("style gallery photo not read: %s", type(exc).__name__)
            problem = vm.GALLERY_PHOTO_FAILED
        async with self:
            if self._tenant != str(tenant_id):
                if key:
                    provider.draft_path(key).unlink(missing_ok=True)
                return
            self.busy = self.gallery_busy = False
            if origin == "p" and not problem and self.photo.media_id != media_id:
                problem = vm.GALLERY_PHOTO_GONE
            if problem:
                self.gallery_error = problem
                return
            self._close_gallery()
            if key:
                self._discard_files()
                self.draft, self.naming = key, False
            else:
                self.checking = True
        yield settle_step()

    # --- the product ------------------------------------------------------------------------

    @rx.event
    def use_photo(self) -> list[rx.event.EventSpec] | None:
        """«Usar esta foto»."""
        if self.busy or self.photo_step != vm.STEP_PICKED or not self.photo_ready:
            return None
        self._say_nothing()
        self.naming, self._confirmed = True, self.draft
        return [self._to_address(vm.step_push_script(self._address_no())), settle_step()]

    @rx.event
    def back_to_photo(self) -> list[rx.event.EventSpec] | None:
        """«Atrás»: what was written stays."""
        if self.busy or self.photo_step != vm.STEP_PRODUCT:
            return None
        self.naming = False
        self.notice = ""
        return [self._to_address(vm.step_back_script(self._address_no())), settle_step()]

    @rx.event
    def set_product_choice(self, value: str) -> None:
        if self.busy or (value != vm.NEW and value not in {p.id for p in self.products}):
            return
        self.product_choice = value  # what was saved for a new one stays for when it is chosen
        self._say_nothing()

    @rx.event
    def set_new_name(self, value: str) -> None:
        self.new_name, self.name_error = value, ""

    @rx.event
    def set_new_price(self, value: str) -> None:
        self.new_price, self.price_error = value, ""

    # --- asking for the round ---------------------------------------------------------------

    @rx.event(background=True)
    async def confirm_photo(
        self, media_id: str, cut_id: str, seen: str
    ) -> AsyncIterator[rx.event.EventSpec | None]:
        """«Sí, preparar mis opciones»: yes to the photo of the page that was tapped, with the
        cutout it showed."""
        async with self:
            tenant_id, login = await _session(self)
            if tenant_id is None:
                self._clear()
                return
            if self.busy or self.photo_step != vm.STEP_CHECK or not self.photo_ready:
                return
            if (media_id, cut_id) != (self.photo.media_id, self.photo.cut_id):
                return
            self.busy, self.notice = True, ""
            self._say_nothing()
        for event in await self._ask(tenant_id, login, seen, photo=(media_id, cut_id)):
            yield event

    @rx.event(background=True)
    async def prepare_with_product(self, seen: str) -> AsyncIterator[rx.event.EventSpec | None]:
        """«Preparar mis opciones»: the product, its photo and the round, in that order. What
        was already done stays done when it is tapped again. A new product enters the catalogue
        with its photo: until then nobody sees it."""
        async with self:
            tenant_id, login = await _session(self)
            if tenant_id is None:
                self._clear()
                return
            if self.busy or self.photo_step != vm.STEP_PRODUCT:
                return
            self._say_nothing()
            name, price = " ".join(self.new_name.split()), None
            if self.is_new_product:
                if not name:
                    self.name_error = vm.NAME_MISSING
                try:
                    price = parse_price_input(self.new_price)
                except ValueError as exc:
                    self.price_error = str(exc)
                if self.name_error or self.price_error:
                    return
            self.busy, self.notice = True, ""
            new = self.is_new_product
            product_id = self._made if new else self.product_choice
            media_id, draft, currency = (
                self._draft_media.get(product_id, ""),
                self.draft,
                self.currency,
            )
        problem = ""
        try:
            if not product_id:
                product_id = await asyncio.to_thread(
                    provider.create_product,
                    tenant_id,
                    name=name,
                    price=price,
                    currency=currency,
                    auth_user_id=login,
                )
                async with self:
                    if self._tenant != str(tenant_id):
                        return
                    self._made = product_id
            if not media_id:
                async with heavy_media_slot():
                    media_id = await run_heavy_in_thread(
                        provider.add_photo, tenant_id, product_id, draft
                    )
                async with self:
                    if self._tenant != str(tenant_id):
                        return
                    self._draft_media = {**self._draft_media, product_id: media_id}
            if new:
                await asyncio.to_thread(
                    provider.show_product,
                    tenant_id,
                    product_id,
                    name=name,
                    price=price,
                    currency=currency,
                )
                async with self:
                    if self._tenant != str(tenant_id):
                        return
                    # from here on it is one of the owner's
                    self.products = [*self.products, ProductChoice(product_id, name)]
                    self.product_choice, self._made = product_id, ""
        except CatalogError as exc:
            problem = str(exc.args[0]) if exc.args else vm.PHOTO_NOT_SENT
        except UnknownProduct:
            problem = vm.PRODUCT_GONE
        except Exception as exc:  # noqa: BLE001 — the owner can try again
            logger.warning("style product not saved: %s", type(exc).__name__)
            problem = vm.PHOTO_NOT_SENT
        if problem:
            async with self:
                if self._tenant != str(tenant_id):
                    return
                self.busy, self.form_error = False, problem
                if problem == vm.PRODUCT_GONE:
                    self.products = [p for p in self.products if p.id != product_id]
                    self.product_choice = ""
                    if product_id == self._made:
                        self._made = ""
            return
        for event in await self._ask(tenant_id, login, seen, photo=(media_id, "")):
            yield event
