"""Reflex state of the cutout approval drawer over Galería (m-25042551 (b)).

The drawer has its own address (`/catalog?recorte=<media_id>`, or `?recortes=1` for the
queue), so the phone's «atrás» closes it. A decision only counts when it names the cutout
on screen and both of its images have loaded: a second tap can never decide a photo the
owner has not seen. An image that does not load never lets a cutout be approved; the owner
keeps the whole photo or moves on.

Every read and write takes time, and the owner may close, open another photo or sign out
meanwhile: what comes back is applied only to the same business and, for the drawer, the
same visit (`_current`). While something is being cut, `watch` reads again every few
seconds.
Nothing here decides a rule: `catalog_cutout_provider` → `ProductCutoutService`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from enum import Enum
from typing import TYPE_CHECKING, Any
from uuid import UUID

import reflex as rx

from . import catalog_cutout_provider as provider
from . import catalog_cutout_vm as vm
from .auth_state import AuthState
from .brand_style_choice_vm import STARTED_BY_PHOTO
from .catalog_cutout_vm import CutoutVM
from .creative_provider import acting_user_id, default_brand_id
from .fresh_mark import fresh_mark, mark_field
from .process_token import PROCESS
from .tenant import tenant_uuid
from .ui.steps import settle_step

if TYPE_CHECKING:
    from .catalog_state import CatalogState

logger = logging.getLogger(__name__)

_TOAST_MS = 5000
#: Long enough to read where the options will be.
_STARTED_MS = 8000
_HISTORY_BACK = "window.history.back()"
#: How often, and how long at most, the drawer reads again while something is cut.
_POLL_S = 3.0
_POLL_LIMIT = 200
#: This process: a flag another process wrote (before a deploy) belongs to work that died.
_PROCESS = PROCESS
#: The answers that may be given about a cutout the owner could not see.
_UNSEEN_OK = frozenset({vm.USE_WHOLE, vm.STOP_USING})


class _NoIds(Enum):
    """Why `_ids` has none to give."""

    #: No session or the switch off: nothing to do and nothing to say.
    OFF = "off"
    #: They could not be read: a tap must say so (`_unreadable`).
    UNREADABLE = "unreadable"


def _try_other_way(
    tenant_id: UUID, brand_id: UUID, user_id: UUID | None, cutout_id: str
) -> CutoutVM:
    return provider.reject(tenant_id, brand_id, user_id, cutout_id, try_other_way=True)


class CatalogCutoutState(rx.State):
    """The business's cutouts as the screens show them, and the open drawer."""

    #: The business's switch: off, nothing of this is drawn and every event refuses.
    on: bool = False
    #: Per photo (media id) what its tile shows (`vm.TILE_*`).
    tiles: dict[str, str] = {}
    review_count: int = 0
    #: Product ids with a photo waiting for the owner / being cut / being cut for too long.
    review_product_ids: list[str] = []
    working_product_ids: list[str] = []
    slow_product_ids: list[str] = []
    working_total: int = 0
    #: Product ids whose MAIN photo waits for the owner (the notice on /create).
    create_warn_ids: list[str] = []

    open: bool = False
    queue_mode: bool = False
    #: How many photos the queue had when it opened (one photo says only its name).
    queue_total: int = 0
    remaining: int = 0
    shown: CutoutVM = CutoutVM()
    #: The closing screen (`vm.END_*`); "" while a photo is on screen.
    ended: str = ""
    error: str = ""
    saving: bool = False
    close_up: bool = False
    tab: str = vm.TAB_ORIGINAL
    zoom_original: bool = False
    zoom_cutout: bool = False
    #: Names the pair of images on screen (cutout and mount); they are remounted per value.
    shot: str = ""
    #: The `shot` whose original / cutout the browser has loaded, or could not load.
    loaded_original: str = ""
    loaded_cutout: str = ""
    broken: str = ""
    #: The product whose editor the drawer was opened from ("" = from the list).
    origin_product: str = ""
    #: Where «Crear publicación» goes from the closing screen.
    create_product_id: str = ""

    _photos: list[CutoutVM] = []
    #: Photos sent to the other way from the queue: they come back at its end.
    _deferred: list[str] = []
    #: Photos skipped with «Seguir» because an image did not load.
    _skipped: list[str] = []
    _opened_in_app: bool = False
    _watching: bool = False
    _left: bool = False
    _epoch: int = 0
    #: Moves with every opening and closing: a read that started before is thrown away.
    _visit: int = mark_field()
    #: The process that set `saving` / `_watching`.
    _process: str = ""

    # -- derived ------------------------------------------------------------------------

    @rx.var
    def images_loaded(self) -> bool:
        wanted = self.shot
        return (
            wanted != ""
            and self.broken != wanted
            and self.loaded_original == wanted
            and self.loaded_cutout == wanted
        )

    @rx.var
    def image_broken(self) -> bool:
        """One of the two cannot be shown: nothing of this cutout may be approved."""
        if self.ended or self.shown.state not in vm.DECIDE_STATES or not self.shot:
            return False
        return self.broken == self.shot or not self.shown.cutout_src or not self.shown.original_key

    @rx.var
    def kind(self) -> str:
        """Which screen: "end", "loading", "gone", "working", "nothing" or "pair"."""
        if self.ended:
            return "end"
        if self.shown.state in vm.WORKING_STATES:
            return "working"
        if self.shown.state in vm.DECIDE_STATES:
            return "pair"
        if self.shown.state == "nothing_worked":
            return "nothing"
        return "gone" if self.shown.state == "gone" else "loading"

    @rx.var
    def body(self) -> str:
        if self.kind == "gone":
            return vm.GONE
        return vm.body_text(self.shown, ended=self.ended, several=self.working_total > 1)

    @rx.var
    def badge_label(self) -> str:
        return vm.badge_of(self.shown, ended=self.ended)[0]

    @rx.var
    def badge_tone(self) -> str:
        return vm.badge_of(self.shown, ended=self.ended)[1]

    @rx.var
    def subtitle(self) -> str:
        if self.ended in (vm.END_QUEUE_DONE, vm.END_QUEUE_WAITING):
            return ""
        return vm.subtitle(
            self.shown.product_name,
            queue_total=self.queue_total if self.queue_mode else 1,
            remaining=self.remaining,
        )

    @rx.var
    def soft_label(self) -> str:
        return vm.button_labels(self.shown, broken=self.image_broken)[0]

    @rx.var
    def solid_label(self) -> str:
        return vm.button_labels(self.shown, broken=self.image_broken)[1]

    @rx.var
    def original_alt(self) -> str:
        return vm.original_alt(self.shown.product_name)

    @rx.var
    def cutout_alt(self) -> str:
        return vm.cutout_alt(self.shown.product_name, self.shown.state)

    @rx.var
    def back_label(self) -> str:
        return vm.BACK_TO_PRODUCT if self.origin_product else vm.BACK_TO_GALLERY

    @rx.var
    def create_href(self) -> str:
        if not self.create_product_id:
            return "/create"
        return f"/create?producto={self.create_product_id}"

    @rx.var
    def card_text(self) -> str:
        return vm.card_text(self.review_count)

    def first_to_review(self, product_id: str) -> str:
        """The product's first photo waiting for the owner (the main one first)."""
        return next(
            (p.media_id for p in vm.to_review(self._photos) if p.product_id == product_id), ""
        )

    # -- session and reads ----------------------------------------------------------------

    async def _current(self, tenant_id: UUID, visit: int | None = None) -> bool:
        """Still the same business signed in and, with `visit`, the same drawer. Called
        inside `async with self`, after anything that was awaited."""
        auth = await self.get_state(AuthState)
        if tenant_uuid(auth.session_tenant_id or "") != tenant_id:
            return False
        return visit is None or visit == self._visit

    async def _ids(self) -> tuple[UUID, UUID, UUID | None] | _NoIds:
        """(tenant, brand, acting user), or why there are none. Never raises."""
        async with self:
            auth = await self.get_state(AuthState)
            session_tenant_id = auth.session_tenant_id
        tenant_id = tenant_uuid(session_tenant_id) if session_tenant_id else None
        if tenant_id is None or not provider.enabled(tenant_id):
            from .catalog_state import CatalogState  # noqa: PLC0415 — cycle

            async with self:
                self._clear()
                catalog = await self.get_state(CatalogState)
                catalog.cutout_review_count = 0
                catalog.cutouts_on = False
            return _NoIds.OFF
        try:
            brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
            if brand_id is None:
                return _NoIds.UNREADABLE
            user_id = await asyncio.to_thread(acting_user_id, tenant_id)
        except Exception as exc:  # noqa: BLE001 — the caller says so to the owner
            logger.warning("cutout session read failed: %s", type(exc).__name__)
            return _NoIds.UNREADABLE
        async with self:
            if not await self._current(tenant_id):
                return _NoIds.OFF
            self.on = True
        return tenant_id, brand_id, user_id

    async def _unreadable(
        self, visit: int, *, origin: str = "", close: bool = True
    ) -> list[rx.event.EventSpec]:
        """The session could not be read: say so, and give back the editor the tap closed."""
        from .catalog_state import CatalogState  # noqa: PLC0415 — cycle

        async with self:
            if visit != self._visit:
                return []
            events = self._leave() if close and self.open else []
            if origin:
                catalog = await self.get_state(CatalogState)
                catalog.reopen_editor(origin)
        return [*events, rx.toast.error(vm.LOAD_FAILED, duration=_TOAST_MS)]

    def _clear(self) -> None:
        """The switch is off: nothing stays on screen."""
        self._visit = fresh_mark()
        self.on = self.open = self.saving = False
        self.tiles = {}
        self.review_count = self.working_total = 0
        self.review_product_ids, self.working_product_ids = [], []
        self.slow_product_ids, self.create_warn_ids = [], []
        self.shown, self.shot = CutoutVM(), ""
        self._photos = []

    def apply(self, photos: tuple[CutoutVM, ...]) -> None:
        """The tiles, badges and counts from one reading of the business's photos."""
        self._photos = list(photos)
        self.on = True
        self.tiles = {p.media_id: vm.tile_kind(p) for p in photos}
        waiting = vm.to_review(photos)
        working = [p for p in photos if p.state in vm.WORKING_STATES]
        self.review_count = len(waiting)
        self.working_total = len(working)
        self.review_product_ids = sorted({p.product_id for p in waiting})
        self.working_product_ids = sorted({p.product_id for p in working})
        self.slow_product_ids = sorted({p.product_id for p in working if p.slow})
        self.create_warn_ids = sorted({p.product_id for p in waiting if p.is_primary})

    async def _reload(self, tenant_id: UUID, brand_id: UUID) -> bool:
        """Read again and tell Galería's counter; False when it could not be read or the
        session changed meanwhile."""
        try:
            photos = await asyncio.to_thread(provider.list_cutouts, tenant_id, brand_id)
        except Exception as exc:  # noqa: BLE001 — badges never break the screen
            logger.warning("cutouts read failed: %s", type(exc).__name__)
            return False
        from .catalog_state import CatalogState  # noqa: PLC0415 — cycle

        async with self:
            if not await self._current(tenant_id):
                return False
            self.apply(photos)
            catalog = await self.get_state(CatalogState)
            catalog.cutout_review_count = self.review_count
            catalog.cutouts_on = True
        return True

    @rx.event(background=True)
    async def arrive_create(self) -> None:
        """/create: which products still have their main photo's cutout to review."""
        ids = await self._ids()
        if not isinstance(ids, _NoIds):  # a notice only: /create never fails for it
            await self._reload(ids[0], ids[1])

    # -- open and close -------------------------------------------------------------------

    def _query(self) -> dict[str, Any]:
        try:
            return dict(self.router.url.query_parameters)
        except Exception:  # noqa: BLE001 — no router outside a page (tests)
            return {}

    def _url_names(self) -> bool:
        params = self._query()
        return bool(params.get(vm.ONE_PARAM) or params.get(vm.QUEUE_PARAM))

    def _push(self) -> rx.event.EventSpec | None:
        """Give the open drawer its address, unless the address already names it."""
        if self._url_names():
            return None
        self._opened_in_app = True
        return rx.redirect(
            vm.cutout_href(self._query(), media_id=self.shown.media_id, queue=self.queue_mode)
        )

    def _close(self) -> None:
        self._visit = fresh_mark()
        self.open = self.queue_mode = self.saving = self.close_up = False
        self.shown, self.shot = CutoutVM(), ""
        self.ended = self.error = self.origin_product = ""
        self._deferred, self._skipped = [], []

    def _leave(self) -> list[rx.event.EventSpec]:
        """Close and take the parameter off the address: back through the entry we pushed
        (to the product's editor, or the list), else in place."""
        named, in_app = self._url_names(), self._opened_in_app
        self._opened_in_app = False
        self._close()
        if not named:
            return []  # «atrás» already took it off
        if in_app:
            return [rx.call_script(_HISTORY_BACK)]
        return [rx.redirect(vm.cutout_href(self._query()), replace=True)]

    def _renew(self) -> None:
        """New images on screen: they are mounted again and must load again."""
        self._epoch += 1
        self.loaded_original = self.loaded_cutout = self.broken = ""
        self.shot = f"{self.shown.cutout_id}:{self._epoch}" if self.shown.cutout_id else ""

    def _show(self, photo: CutoutVM) -> None:
        """Put `photo` on screen. A different cutout starts with nothing loaded."""
        other = photo.cutout_id != self.shown.cutout_id
        self.shown = photo
        self.create_product_id = "" if self.queue_mode else photo.product_id
        if other:
            self.close_up = self.zoom_original = self.zoom_cutout = False
            self.tab = vm.TAB_ORIGINAL
            self._renew()

    def _start(self, *, queue: bool, origin: str = "") -> None:
        self._close()
        self.open = True
        self._left = False
        self._process = _PROCESS
        self.queue_mode = queue
        self.origin_product = origin

    async def _load_failed(self, tenant_id: UUID, visit: int) -> list[rx.event.EventSpec]:
        """A read failed with the drawer waiting for it: out, with a word why."""
        async with self:
            if not await self._current(tenant_id, visit):
                return []
            events = self._leave() if self.open else []
        return [*events, rx.toast.error(vm.LOAD_FAILED, duration=_TOAST_MS)]

    async def _next_in_queue(
        self, tenant_id: UUID, brand_id: UUID, visit: int
    ) -> list[rx.event.EventSpec]:
        """The next photo to review, or the closing screen."""
        while True:
            async with self:
                if not await self._current(tenant_id, visit):
                    return []
                waiting = [
                    p
                    for p in vm.to_review(self._photos, self._deferred)
                    if p.media_id not in self._skipped
                ]
                self.remaining = len(waiting)
                if not waiting:
                    if self._skipped:  # no closing sentence is true: they are still pending
                        return self._leave()
                    self.shown, self.shot = CutoutVM(), ""
                    self.create_product_id = ""
                    self.ended = vm.END_QUEUE_WAITING if self.working_total else vm.END_QUEUE_DONE
                    return []
                first = waiting[0].media_id
            try:
                photo = await asyncio.to_thread(provider.read_cutout, tenant_id, brand_id, first)
            except provider.PhotoGone:
                async with self:
                    self._photos = [p for p in self._photos if p.media_id != first]
                continue
            except Exception as exc:  # noqa: BLE001
                logger.warning("cutout read failed: %s", type(exc).__name__)
                return await self._load_failed(tenant_id, visit)
            async with self:
                if await self._current(tenant_id, visit):
                    self.ended = ""
                    self._show(photo)
            return []

    async def _ticket(self) -> int:
        """A new intention to open the drawer: it replaces the ones still reading."""
        async with self:
            self._visit = fresh_mark()
            return self._visit

    async def _open_one(
        self, tenant_id: UUID, brand_id: UUID, media_id: str, origin: str, visit: int
    ) -> list[rx.event.EventSpec]:
        try:
            photo = await asyncio.to_thread(provider.read_cutout, tenant_id, brand_id, media_id)
        except provider.PhotoGone:
            photo = CutoutVM(media_id=media_id, state="gone")
        except Exception as exc:  # noqa: BLE001
            logger.warning("cutout open failed: %s", type(exc).__name__)
            return await self._load_failed(tenant_id, visit)
        async with self:
            if not await self._current(tenant_id, visit):
                return []
            if photo.state == "none":  # nothing was ever cut: there is nothing to open
                return self._leave()
            self._start(queue=False, origin=origin)
            self._show(photo)
            pushed = self._push()
            working = photo.state in vm.WORKING_STATES
        events = [pushed] if pushed is not None else []
        return [*events, CatalogCutoutState.watch] if working else events

    async def _open_queue(
        self, tenant_id: UUID, brand_id: UUID, visit: int
    ) -> list[rx.event.EventSpec]:
        async with self:
            if not await self._current(tenant_id, visit):
                return []
            self._start(queue=True)
            self.queue_total = len(vm.to_review(self._photos))
            visit = self._visit
        events = await self._next_in_queue(tenant_id, brand_id, visit)
        async with self:
            if not await self._current(tenant_id, visit):
                return events
            pushed = self._push()
        return events if pushed is None else [*events, pushed]

    @rx.event(background=True)
    async def open_one(self, media_id: str, origin: str = "") -> AsyncIterator[Any]:
        visit = await self._ticket()
        ids = await self._ids()
        if isinstance(ids, _NoIds):
            if ids is _NoIds.UNREADABLE:
                for event in await self._unreadable(visit, origin=str(origin)):
                    yield event
            return
        await self._reload(ids[0], ids[1])
        for event in await self._open_one(ids[0], ids[1], str(media_id), str(origin), visit):
            yield event

    async def _back_to_editor(self, tenant_id: UUID, product_id: str) -> None:
        """The cutout was not asked for: the editor it was asked from comes back."""
        from .catalog_state import CatalogState  # noqa: PLC0415 — cycle

        async with self:
            if not product_id or not await self._current(tenant_id):
                return
            catalog = await self.get_state(CatalogState)
            catalog.reopen_editor(product_id)

    @rx.event(background=True)
    async def request_one(self, media_id: str, origin: str = "") -> AsyncIterator[Any]:
        """«Quitar el fondo»: ask for it, then show it being cut."""
        visit = await self._ticket()
        ids = await self._ids()
        if isinstance(ids, _NoIds):
            if ids is _NoIds.UNREADABLE:
                for event in await self._unreadable(visit, origin=str(origin)):
                    yield event
            return
        tenant_id, brand_id, user_id = ids
        refused = ""
        try:
            await asyncio.to_thread(
                provider.request_cutout, tenant_id, brand_id, user_id, str(media_id)
            )
        except provider.ProductCutoutError as exc:  # the day's cap, the photo gone
            refused = exc.message
        except Exception as exc:  # noqa: BLE001
            logger.error("cutout request failed: %s", type(exc).__name__)
            refused = vm.SAVE_FAILED
        if refused:
            await self._back_to_editor(tenant_id, str(origin))
            yield rx.toast.error(refused, duration=_TOAST_MS)
            return
        await self._reload(tenant_id, brand_id)
        events = await self._open_one(tenant_id, brand_id, str(media_id), str(origin), visit)
        if CatalogCutoutState.watch not in events:  # closed meanwhile: it is still being cut
            events = [*events, CatalogCutoutState.watch]
        for event in events:
            yield event

    @rx.event(background=True)
    async def open_queue(self) -> AsyncIterator[Any]:
        visit = await self._ticket()
        ids = await self._ids()
        if isinstance(ids, _NoIds):
            if ids is _NoIds.UNREADABLE:
                for event in await self._unreadable(visit):
                    yield event
            return
        if not await self._reload(ids[0], ids[1]):
            for event in await self._load_failed(ids[0], visit):
                yield event
            return
        for event in await self._open_queue(ids[0], ids[1], visit):
            yield event

    @rx.event(background=True)
    async def sync_url(self) -> AsyncIterator[Any]:
        """Galería's mount and the browser's back/forward: the address leads. With the
        switch off the parameters are ignored. An open drawer that stays is read again:
        after a reload nothing of it has loaded and its preview address may have expired."""
        async with self:
            params = self._query()
            media_id = str(params.get(vm.ONE_PARAM, "") or "")
            queue = not media_id and bool(params.get(vm.QUEUE_PARAM))
            self._left = False
            if self._process != _PROCESS:
                self.saving = self._watching = False
                self._process = _PROCESS
            if not media_id and not queue:
                if self.open:
                    self._opened_in_app = False
                    self._close()
                else:
                    self._visit = fresh_mark()  # «atrás» while it was still reading
                return
            same = self.open and (
                (queue and self.queue_mode)
                or (not self.queue_mode and self.shown.media_id == media_id)
            )
            if same:
                if self.saving or self.ended or not self.shown.media_id:
                    return
                self.loaded_original = self.loaded_cutout = ""  # locked until read again
                shown_media = self.shown.media_id
            visit = self._visit if same else fresh_mark()
            self._visit = visit
        ids = await self._ids()
        if ids is _NoIds.UNREADABLE:
            for event in await self._unreadable(visit):
                yield event
            return
        if isinstance(ids, _NoIds) or not await self._reload(ids[0], ids[1]):
            return
        if same:
            events = await self._reread(ids[0], ids[1], shown_media, visit)
        elif queue:
            events = await self._open_queue(ids[0], ids[1], visit)
        else:
            events = await self._open_one(ids[0], ids[1], media_id, "", visit)
        for event in events:
            yield event

    async def _reread(
        self, tenant_id: UUID, brand_id: UUID, media_id: str, visit: int
    ) -> list[rx.event.EventSpec]:
        try:
            photo = await asyncio.to_thread(provider.read_cutout, tenant_id, brand_id, media_id)
        except provider.PhotoGone:
            photo = CutoutVM(media_id=media_id, state="gone")
        except Exception as exc:  # noqa: BLE001
            logger.warning("cutout read failed: %s", type(exc).__name__)
            return await self._load_failed(tenant_id, visit)
        async with self:
            if not await self._current(tenant_id, visit):
                return []
            # decided or moved on while this was reading: it must not come back
            if self.shown.media_id != media_id or self.saving or self.ended:
                return []
            other = photo.cutout_id != self.shown.cutout_id
            self._show(photo)
            if not other:
                self._renew()
        return [CatalogCutoutState.watch] if photo.state in vm.WORKING_STATES else []

    @rx.event
    def page_left(self) -> None:
        self._left = True
        self._opened_in_app = False
        self._close()

    @rx.event
    def request_close(self) -> list[rx.event.EventSpec] | None:
        """The ×, Esc, the backdrop, «Seguir usándolo» or «Volver a …»: what was not
        decided stays pending."""
        if self.saving:
            return None
        return self._leave()

    @rx.event
    def set_open(self, value: bool) -> list[rx.event.EventSpec] | None:
        return None if value else self.request_close()

    # -- the two images -------------------------------------------------------------------

    @rx.event
    def original_loaded(self, shot: str) -> None:
        self.loaded_original = str(shot)

    @rx.event
    def cutout_loaded(self, shot: str) -> None:
        self.loaded_cutout = str(shot)

    @rx.event
    def image_failed(self, shot: str) -> None:
        self.broken = str(shot)
        if self.broken == self.shot:
            self.close_up = False

    @rx.event
    def show_close(self, tab: str) -> None:
        if self.image_broken:
            return
        self.close_up = True
        self.tab = vm.TAB_CUTOUT if tab == vm.TAB_CUTOUT else vm.TAB_ORIGINAL

    @rx.event
    def set_tab(self, value: str | list[str]) -> None:
        self.tab = vm.TAB_CUTOUT if value == vm.TAB_CUTOUT else vm.TAB_ORIGINAL

    @rx.event
    def show_pair(self) -> None:
        self.close_up = False

    @rx.event
    def toggle_zoom(self) -> None:
        if self.tab == vm.TAB_CUTOUT:
            self.zoom_cutout = not self.zoom_cutout
        else:
            self.zoom_original = not self.zoom_original

    # -- the owner's word -----------------------------------------------------------------

    @rx.event(background=True)
    async def soft_action(self, cutout_id: str) -> AsyncIterator[Any]:
        """«Probar de otra forma», «Usar mi foto completa» or «Dejar de usarlo»."""
        async with self:
            state = self.shown.state
            label = vm.button_labels(self.shown, broken=self.image_broken)[0]
        call: Callable[..., CutoutVM] | None
        if label == vm.TRY_OTHER:
            call = _try_other_way
        elif label == vm.STOP_USING:
            call = provider.stop_using
        elif label == vm.USE_WHOLE:
            # one rejected or retired before is already not used: nothing to write
            call = None if state == "rejected" else provider.reject
        else:
            return
        async for event in self._decide(cutout_id, label, call):
            yield event

    @rx.event(background=True)
    async def solid_action(self, cutout_id: str) -> AsyncIterator[Any]:
        """«Usar este recorte»; «Seguir usándolo» and «Seguir» change nothing."""
        async with self:
            label = vm.button_labels(self.shown, broken=self.image_broken)[1]
            if cutout_id != self.shown.cutout_id:
                return
            if label == vm.NEXT:  # an image did not load: it stays pending
                self._skipped = [*self._skipped, self.shown.media_id]
            media_id = self.shown.media_id
        if label == vm.NEXT:
            async for event in self._move_on(media_id):
                yield event
        elif label == vm.KEEP_USING:
            async with self:
                events = self._leave()
            for event in events:
                yield event
        elif label == vm.USE:
            async for event in self._decide(cutout_id, label, provider.approve):
                yield event

    async def _decide(
        self, cutout_id: str, label: str, call: Callable[..., CutoutVM] | None
    ) -> AsyncIterator[Any]:
        """One answer about the cutout on screen, saved, then the next screen."""
        async with self:
            seen = self.images_loaded or (self.image_broken and label in _UNSEEN_OK)
            if (
                not self.open
                or self.saving
                or self.ended
                or not cutout_id
                or cutout_id != self.shown.cutout_id
                or not seen
            ):
                return
            self.saving, self.error = True, ""
            self._process = _PROCESS
            media_id, visit = self.shown.media_id, self._visit
        ids = await self._ids()
        if isinstance(ids, _NoIds):
            async with self:
                if self.open and self._visit == visit:
                    self.saving, self.error = False, vm.SAVE_FAILED
            return
        tenant_id, brand_id, user_id = ids
        result: CutoutVM | None = None
        gone, error = False, ""
        if call is not None:
            try:
                result = await asyncio.to_thread(call, tenant_id, brand_id, user_id, cutout_id)
            except provider.PhotoGone:
                gone = True
            except provider.ProductCutoutError as exc:
                error = exc.message
            except Exception as exc:  # noqa: BLE001 — never stuck saving
                logger.error("cutout decision failed: %s", type(exc).__name__)
                error = vm.SAVE_FAILED
        started = False
        if label == vm.USE and result is not None:
            started = await asyncio.to_thread(provider.start_style_round, tenant_id, brand_id)
        if not error:
            await self._reload(tenant_id, brand_id)
        watch, queue, stale = False, False, False
        async with self:
            if not await self._current(tenant_id):
                return
            if self._visit != visit:  # another drawer, or none: nothing of it changes
                stale = True
            elif error:
                self.saving, self.error = False, error
                return
            else:
                self.saving = False
                queue = self.queue_mode
                if gone:
                    self.shown = replace(self.shown, state="gone", cutout_id="")
                    self.shot = ""
                elif queue:
                    if label == vm.TRY_OTHER:
                        self._deferred = [*self._deferred, media_id]
                        watch = True
                elif label == vm.TRY_OTHER and result is not None:
                    self._show(result)
                    watch = True
                else:
                    self.ended = vm.END_APPROVED if label == vm.USE else vm.END_WHOLE
        if started:
            # on top: below, it would cover the buttons of the next photo
            yield rx.toast.success(STARTED_BY_PHOTO, duration=_STARTED_MS, position="top-center")
        if stale:
            if error:  # the owner left believing it was saved
                yield rx.toast.error(vm.SAVE_FAILED, duration=_TOAST_MS)
            return
        if queue and not gone:
            for event in await self._next_in_queue(tenant_id, brand_id, visit):
                yield event
        yield settle_step("drawer")
        if watch:
            yield CatalogCutoutState.watch

    @rx.event(background=True)
    async def move_on(self, media_id: str) -> AsyncIterator[Any]:
        """«Entendido» (nothing worked) and «Seguir» (the photo was removed)."""
        async for event in self._move_on(media_id):
            yield event

    async def _move_on(self, media_id: str) -> AsyncIterator[Any]:
        """On from `media_id`; a late tap, with another photo on screen, does nothing."""
        async with self:
            if not self.open or self.saving or self.ended or media_id != self.shown.media_id:
                return
            queue, visit = self.queue_mode, self._visit
            events = [] if queue else self._leave()
        if not queue:
            for event in events:
                yield event
            return
        ids = await self._ids()
        if isinstance(ids, _NoIds):
            if ids is _NoIds.UNREADABLE:
                for event in await self._unreadable(visit, close=False):
                    yield event
            return
        await self._reload(ids[0], ids[1])
        async with self:
            if not await self._current(ids[0], visit):
                return
            if media_id not in self._skipped:
                self._photos = [p for p in self._photos if p.media_id != media_id]
        for event in await self._next_in_queue(ids[0], ids[1], visit):
            yield event
        yield settle_step("drawer")

    # -- while something is being cut -----------------------------------------------------

    async def _waiting(self, catalog_cls: type[CatalogState]) -> bool:
        """Something on screen may still change by itself."""
        async with self:
            if self._left:
                return False
            if self.open and self.shown.state in vm.WORKING_STATES:
                return True
            catalog = await self.get_state(catalog_cls)
            uploading = catalog.form_open and (catalog.uploading or catalog.upload_total > 0)
            return self.working_total > 0 or uploading

    @rx.event(background=True)
    async def watch(self) -> None:
        """Read again every few seconds while a photo is being cut. One loop at a time."""
        async with self:
            if self._watching and self._process == _PROCESS:
                return
            self._watching = True
            self._process = _PROCESS
            self._left = False
        try:
            ids = await self._ids()
            if isinstance(ids, _NoIds):
                return
            tenant_id, brand_id, _ = ids
            from .catalog_state import CatalogState  # noqa: PLC0415 — cycle

            for _ in range(_POLL_LIMIT):
                # False too when another business (or nobody) is signed in by now
                if not await self._reload(tenant_id, brand_id):
                    return
                await self._follow_shown(tenant_id, brand_id)
                if not await self._waiting(CatalogState):
                    return
                await asyncio.sleep(_POLL_S)
        finally:
            async with self:
                self._watching = False

    async def _follow_shown(self, tenant_id: UUID, brand_id: UUID) -> None:
        """The photo being cut on screen changes by itself; no focus moves for that."""
        async with self:
            if not self.open or self.ended or self.shown.state not in vm.WORKING_STATES:
                return
            media_id, visit = self.shown.media_id, self._visit
        try:
            photo = await asyncio.to_thread(provider.read_cutout, tenant_id, brand_id, media_id)
        except provider.PhotoGone:
            photo = CutoutVM(media_id=media_id, state="gone")
        except Exception as exc:  # noqa: BLE001
            logger.warning("cutout follow failed: %s", type(exc).__name__)
            return
        async with self:
            if await self._current(tenant_id, visit):
                self._show(photo)


async def sync_after_catalog_change(catalog: CatalogState, tenant_id: UUID, brand_id: UUID) -> bool:
    """Called by `CatalogState` after it reads the products (a background handler of its):
    badges and counts follow. With the switch off nothing is read, and what an open
    session still shows is taken down. Never fatal. True while some photo is being cut."""
    if not provider.enabled(tenant_id):
        if catalog.cutouts_on:
            async with catalog:
                (await catalog.get_state(CatalogCutoutState))._clear()
                catalog.cutout_review_count = 0
                catalog.cutouts_on = False
        return False
    try:
        photos = await asyncio.to_thread(provider.list_cutouts, tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001 — badges never break the list
        logger.warning("cutouts read failed: %s", type(exc).__name__)
        return False
    async with catalog:
        auth = await catalog.get_state(AuthState)
        if tenant_uuid(auth.session_tenant_id or "") != tenant_id:
            return False
        state = await catalog.get_state(CatalogCutoutState)
        state.apply(photos)
        catalog.cutout_review_count = state.review_count
        catalog.cutouts_on = True
        return state.working_total > 0
