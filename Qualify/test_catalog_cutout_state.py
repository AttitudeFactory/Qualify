"""The cutout approval drawer's state and provider (m-25042551 (b)), offline: the real
`ProductCutoutService` over its in-memory repository, invented products, no R2.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.creative import product_cutouts as pc
from qualify_creative.product_cutout import ProductCut

from . import catalog_cutout_provider as provider
from . import catalog_cutout_state as module
from . import catalog_cutout_vm as vm
from .brand_style_choice_vm import STARTED_BY_PHOTO
from .catalog_cutout_state import CatalogCutoutState
from .catalog_state import CatalogState
from .catalog_vm import ProductMediaVM, ProductVM

TENANT, BRAND, USER, OTHER = uuid4(), uuid4(), uuid4(), uuid4()
CUT = ProductCut(
    data=b"w", width=10, height=10, coverage=0.5, bbox=(0.1, 0.1, 0.9, 0.9), key_left=0.0
)


class World:
    def __init__(self) -> None:
        self.on = True
        self.tenant = str(TENANT)  # "" once signed out
        self.views = 0
        self.repo = pc.MemoryCutoutRepository()
        self.service = pc.ProductCutoutService(self.repo, enabled=lambda _t: True)
        self.catalog = CatalogState()

    def photo(self, name: str = "Shawarma", *, primary: bool = True) -> str:
        photo = pc.CutoutPhoto(uuid4(), TENANT, BRAND, uuid4(), name, f"k/{uuid4()}", primary)
        self.repo.photos[photo.media_id] = photo
        return str(photo.media_id)

    def working(self, name: str = "Shawarma", **kw: Any) -> str:
        media = self.photo(name, **kw)
        self.service.request_cutout(TENANT, BRAND, UUID(media), USER)
        return media

    def pending(self, media: str) -> UUID:
        return next(
            c.id
            for c in self.repo.cutouts.values()
            if str(c.source_media_id) == media and c.status == pc.PENDING
        )

    def finish(self, media: str) -> None:
        cutout = self.pending(media)
        self.service.mark_ready(
            TENANT, cutout, object_key=f"cut/{cutout}", raw_object_key=None, cut=CUT
        )

    def ready(self, name: str = "Shawarma", **kw: Any) -> str:
        media = self.working(name, **kw)
        self.finish(media)
        return media

    def view(self, media: str) -> pc.PhotoCutout:
        return self.service.photo(TENANT, BRAND, UUID(media))


class _Auth:
    def __init__(self, world: World) -> None:
        self.session_tenant_id = world.tenant


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    w = World()
    monkeypatch.setattr(provider, "_service", lambda: w.service)
    monkeypatch.setattr(provider, "enabled", lambda _t: w.on)

    def view_path(_t: UUID, _b: UUID, key: str) -> str:
        w.views += 1
        return f"/r2seasonal/{w.views}/{key}" if key else ""

    monkeypatch.setattr(provider, "issue_seasonal_view_path", view_path)
    monkeypatch.setattr(module, "default_brand_id", lambda _t: BRAND)
    monkeypatch.setattr(module, "acting_user_id", lambda _t: USER)

    async def get_state(self: Any, cls: type) -> Any:
        return w.catalog if cls is CatalogState else _Auth(w)

    monkeypatch.setattr(CatalogCutoutState, "get_state", get_state)
    return w


async def _run(handler: Any, state: CatalogCutoutState, **payload: Any) -> list[Any]:
    """As Reflex calls a handler: the payload by name."""
    return [event async for event in handler.fn(state, **payload)]


def _call(handler: Any, state: CatalogCutoutState, **payload: Any) -> Any:
    return handler.fn(state, **payload)


def _load(state: CatalogCutoutState) -> None:
    _call(CatalogCutoutState.original_loaded, state, shot=state.shot)
    _call(CatalogCutoutState.cutout_loaded, state, shot=state.shot)


async def _decide(handler: Any, state: CatalogCutoutState) -> list[Any]:
    return await _run(handler, state, cutout_id=state.shown.cutout_id)


async def _opened(media: str) -> CatalogCutoutState:
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_one, state, media_id=media, origin="")
    return state


# -- the switch ---------------------------------------------------------------------------


async def test_with_the_switch_off_nothing_opens_and_every_call_refuses(world: World) -> None:
    media = world.ready()
    cutout = str(world.view(media).cutout.id)
    world.on = False
    for call in (
        lambda: provider.list_cutouts(TENANT, BRAND),
        lambda: provider.read_cutout(TENANT, BRAND, media),
        lambda: provider.request_cutout(TENANT, BRAND, USER, media),
        lambda: provider.approve(TENANT, BRAND, USER, cutout),
        lambda: provider.reject(TENANT, BRAND, USER, cutout),
        lambda: provider.stop_using(TENANT, BRAND, USER, cutout),
    ):
        with pytest.raises(provider.CutoutsOff):
            call()
    state = await _opened(media)
    assert await _run(CatalogCutoutState.open_queue, state) == []
    assert not state.open and not state.on and state.tiles == {} and state.review_count == 0
    assert world.view(media).state == pc.STATE_READY


async def test_the_switch_turned_off_with_the_drawer_open_saves_nothing(world: World) -> None:
    media = world.ready()
    state = await _opened(media)
    _load(state)
    world.on = False
    await _decide(CatalogCutoutState.solid_action, state)
    assert not state.open and not state.saving
    assert world.view(media).state == pc.STATE_READY


# -- deciding -----------------------------------------------------------------------------


async def test_nothing_is_decided_before_both_images_load(world: World) -> None:
    media = world.ready()
    state = await _opened(media)
    cutout = state.shown.cutout_id
    _call(CatalogCutoutState.original_loaded, state, shot=state.shot)
    await _run(CatalogCutoutState.solid_action, state, cutout_id=cutout)
    assert not state.images_loaded and world.view(media).state == pc.STATE_READY
    _call(CatalogCutoutState.cutout_loaded, state, shot=state.shot)
    await _run(CatalogCutoutState.solid_action, state, cutout_id=cutout)
    assert world.view(media).state == pc.STATE_APPROVED
    assert state.ended == vm.END_APPROVED and state.badge_label == "Con foto sin fondo"
    assert state.create_href == f"/create?producto={state.shown.product_id}"


async def test_an_approval_that_starts_the_styles_says_so(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """m-25042552."""
    asked: list[tuple[UUID, UUID]] = []
    answer = [True, False]
    monkeypatch.setattr(
        provider, "start_style_round", lambda t, b: asked.append((t, b)) or answer.pop(0)
    )
    for name, said in (("Uno", True), ("Dos", False)):
        state = await _opened(world.ready(name))
        _load(state)
        events = await _decide(CatalogCutoutState.solid_action, state)
        assert state.ended == vm.END_APPROVED
        assert (STARTED_BY_PHOTO in str(events)) is said
    assert asked == [(TENANT, BRAND)] * 2


async def test_a_double_tap_never_approves_the_next_photo(world: World) -> None:
    first, second = world.ready("Uno"), world.ready("Dos")
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_queue, state)
    assert state.shown.media_id == first and state.subtitle == "Uno · Quedan 2"
    _load(state)
    tapped = state.shown.cutout_id
    await _run(CatalogCutoutState.solid_action, state, cutout_id=tapped)
    assert state.shown.media_id == second and state.subtitle == "Dos · Es la última"
    await _run(CatalogCutoutState.solid_action, state, cutout_id=tapped)  # the second tap
    _load(state)
    await _run(CatalogCutoutState.solid_action, state, cutout_id=tapped)  # even once loaded
    assert world.view(second).state == pc.STATE_READY
    await _decide(CatalogCutoutState.solid_action, state)
    assert state.ended == vm.END_QUEUE_DONE and world.catalog.cutout_review_count == 0


async def test_an_empty_queue_says_it_is_done_or_still_cutting(world: World) -> None:
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_queue, state)
    assert (
        state.open
        and state.kind == "end"
        and state.body == "Listo. Revisaste todas tus fotos sin fondo."
    )
    world.working()
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_queue, state)
    assert state.ended == vm.END_QUEUE_WAITING


async def test_the_other_way_from_the_queue_moves_on_and_comes_back(world: World) -> None:
    first, second = world.ready("Uno"), world.ready("Dos")
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_queue, state)
    _load(state)
    assert state.soft_label == vm.TRY_OTHER
    events = await _decide(CatalogCutoutState.soft_action, state)
    assert state.shown.media_id == second and CatalogCutoutState.watch in events
    world.finish(first)  # the second way is ready before the queue ends
    _load(state)
    await _decide(CatalogCutoutState.solid_action, state)
    assert state.shown.media_id == first and state.shown.state == pc.STATE_READY
    assert state.body == vm.COMPARE and state.soft_label == vm.USE_WHOLE
    _load(state)
    await _decide(CatalogCutoutState.soft_action, state)
    assert world.view(first).state == pc.STATE_REJECTED and state.ended == vm.END_QUEUE_DONE


async def test_the_other_way_on_one_photo_waits_on_it(world: World) -> None:
    media = world.ready()
    state = await _opened(media)
    _load(state)
    await _decide(CatalogCutoutState.soft_action, state)
    assert state.kind == "working" and state.body == vm.WORKING_ONE


async def test_a_failed_other_way_stays_on_screen_and_says_so(world: World) -> None:
    media = world.ready()
    state = await _opened(media)
    assert state.body == vm.COMPARE
    _load(state)
    await _decide(CatalogCutoutState.soft_action, state)
    world.service.mark_failed(TENANT, world.pending(media), "no_key")
    state = await _opened(media)
    assert state.body == vm.OTHER_WAY_FAILED and state.soft_label == vm.USE_WHOLE
    _load(state)
    await _decide(CatalogCutoutState.soft_action, state)
    assert state.ended == vm.END_WHOLE and state.body != vm.OTHER_WAY_FAILED
    assert world.view(media).state == pc.STATE_REJECTED


async def test_a_failed_other_way_returns_to_the_queue_before_it_closes(world: World) -> None:
    first, second = world.ready("Uno"), world.ready("Dos")
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_queue, state)
    _load(state)
    await _decide(CatalogCutoutState.soft_action, state)  # «Probar de otra forma»
    world.service.mark_failed(TENANT, world.pending(first), "no_key")
    assert state.shown.media_id == second
    _load(state)
    await _decide(CatalogCutoutState.solid_action, state)
    assert state.shown.media_id == first and not state.ended
    assert state.body == vm.OTHER_WAY_FAILED
    _load(state)
    await _decide(CatalogCutoutState.soft_action, state)
    assert state.ended == vm.END_QUEUE_DONE


async def test_dejar_de_usarlo_and_changing_their_mind(world: World) -> None:
    media = world.ready()
    cutout = world.view(media).cutout.id
    world.service.approve(TENANT, BRAND, cutout, USER)

    state = await _opened(media)
    _load(state)
    await _run(CatalogCutoutState.solid_action, state, cutout_id=str(cutout))  # «Seguir usándolo»
    assert not state.open and world.view(media).state == pc.STATE_APPROVED

    state = await _opened(media)
    _load(state)
    await _run(CatalogCutoutState.soft_action, state, cutout_id=str(cutout))  # «Dejar de usarlo»
    assert state.ended == vm.END_WHOLE and world.view(media).state == pc.STATE_REJECTED

    jobs = list(world.repo.jobs)
    state = await _opened(media)  # «Ver recorte otra vez»
    assert state.shown.cutout_id == str(cutout)
    _load(state)
    await _run(CatalogCutoutState.solid_action, state, cutout_id=str(cutout))
    assert world.view(media).state == pc.STATE_APPROVED and world.repo.jobs == jobs


async def test_a_failed_save_says_so_and_keeps_the_photo(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = world.ready()
    state = await _opened(media)
    _load(state)

    def boom(*_a: Any) -> None:
        raise RuntimeError("db")

    monkeypatch.setattr(provider, "approve", boom)
    await _decide(CatalogCutoutState.solid_action, state)
    assert state.error == "No pudimos guardar tu respuesta. Inténtalo de nuevo."
    assert state.open and not state.saving and state.images_loaded and state.kind == "pair"


# -- the other states ---------------------------------------------------------------------


async def test_working_turns_into_ready_by_itself(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = world.working()
    state = await _opened(media)
    assert state.kind == "working" and state.body == vm.WORKING_ONE

    async def finish(_seconds: float) -> None:
        world.finish(media)

    monkeypatch.setattr(module.asyncio, "sleep", finish)
    await _call(CatalogCutoutState.watch, state)
    assert state.kind == "pair" and state.badge_label == "Foto por revisar"
    assert not state._watching and state.review_count == 1


async def test_nothing_worked_and_a_removed_photo(world: World) -> None:
    media = world.working()
    world.service.mark_failed(TENANT, world.pending(media), "vendor_failed")
    state = await _opened(media)
    assert state.kind == "nothing" and state.body == vm.NOTHING_WORKED
    await _run(CatalogCutoutState.move_on, state, media_id=state.shown.media_id)
    assert not state.open

    ready = world.ready()
    state = await _opened(ready)
    _load(state)
    world.repo.remove_photo(UUID(ready))
    await _decide(CatalogCutoutState.solid_action, state)
    assert (
        state.kind == "gone"
        and state.body == "Esta foto ya no está en tu catálogo. No hay nada que revisar."
    )
    await _run(CatalogCutoutState.move_on, state, media_id=state.shown.media_id)
    assert not state.open


async def test_another_business_ids_are_refused(world: World) -> None:
    media = world.ready()
    cutout = str(world.view(media).cutout.id)
    with pytest.raises(provider.PhotoGone):
        provider.read_cutout(OTHER, BRAND, media)
    with pytest.raises(provider.CutoutNotFound):
        provider.approve(OTHER, BRAND, USER, cutout)
    with pytest.raises(provider.CutoutNotFound):
        provider.approve(TENANT, BRAND, USER, "not-a-uuid")
    assert world.view(media).state == pc.STATE_READY


async def test_a_deleted_product_leaves_the_queue_and_the_counts(world: World) -> None:
    media = world.ready()
    world.repo.removed_products.add(world.repo.photos[UUID(media)].product_id)
    assert provider.list_cutouts(TENANT, BRAND) == ()


async def test_recortar_esta_foto_opens_it_being_cut(world: World) -> None:
    media = world.photo()
    state = CatalogCutoutState()
    events = await _run(CatalogCutoutState.request_one, state, media_id=media, origin="p1")
    assert state.open and state.kind == "working" and state.back_label == vm.BACK_TO_PRODUCT
    assert CatalogCutoutState.watch in events and state.tiles[media] == vm.TILE_WORKING


async def test_the_address_opens_and_closes_the_drawer(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = world.ready()
    query: dict[str, str] = {vm.ONE_PARAM: media}
    monkeypatch.setattr(CatalogCutoutState, "_query", lambda self: query)
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.sync_url, state)
    assert state.open and state.shown.media_id == media
    query.clear()  # «atrás»
    await _run(CatalogCutoutState.sync_url, state)
    assert not state.open
    world.on = False
    query[vm.QUEUE_PARAM] = "1"
    await _run(CatalogCutoutState.sync_url, state)
    assert not state.open


# -- the entry points in Galería ----------------------------------------------------------


def _editor() -> CatalogState:
    media = ProductMediaVM("m1", "image", "k", "a.jpg", True, 0, "")
    product = ProductVM(
        product_id="p1",
        name="Shawarma",
        slug="s",
        description="",
        price_label="",
        price_amount="",
        price_currency="",
        category="",
        primary_photo_key="k",
        photo_count=1,
        video_count=0,
        counts_label="1 foto",
        media=(media,),
    )
    state = CatalogState()
    state.products = [product]
    state.select_product("p1")
    return state


def test_a_tile_closes_the_editor_first_and_asks_with_unsaved_changes() -> None:
    state = _editor()
    assert (
        _call(CatalogState.open_cutout, state, media_id="ajeno", request=False) is None
        and state.selected_id == "p1"
    )
    assert (
        len(_call(CatalogState.open_cutout, state, media_id="m1", request=False)) == 1
        and state.selected_id == ""
    )

    state = _editor()
    state.set_edit_name("Otro")
    assert (
        _call(CatalogState.open_cutout, state, media_id="m1", request=True) is None
        and state.leave_open
    )
    assert len(state.discard_and_leave()) == 1 and state.selected_id == ""


def test_the_panel_counts_the_cutouts_to_review() -> None:
    state = CatalogState()
    assert state.assist_count == ""
    state.cutout_review_count = 22
    assert state.assist_count == "1"


def test_the_screens_build_with_their_entry_points() -> None:
    from .catalog_cutout_page import create_cutout_notice, cutout_drawer
    from .catalog_page import catalog_index

    page = str(catalog_index())
    assert vm.TITLE in page and "Fotos sin fondo por revisar" in page and "Quitar el fondo" in page
    assert "Ver de cerca" in str(cutout_drawer())
    assert "tu foto completa." in str(create_cutout_notice(CatalogCutoutState.create_product_id))


def test_the_money_is_never_shown() -> None:
    assert not any(isinstance(value, Decimal) for value in vars(vm.CutoutVM()).values())


# -- what happens while something is being read or saved ----------------------------------


def _meanwhile(monkeypatch: pytest.MonkeyPatch, name: str, action: Any) -> None:
    """Run `action` once, right after the first threaded call of `name` and before the
    handler that awaited it goes on."""
    done: list[bool] = []

    async def to_thread(func: Any, *args: Any) -> Any:
        try:
            return func(*args)
        finally:
            if getattr(func, "__name__", "") == name and not done:
                done.append(True)
                await action()

    monkeypatch.setattr(module.asyncio, "to_thread", to_thread)


async def test_a_save_that_ends_on_another_photo_changes_nothing_of_it(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = world.ready("Uno"), world.ready("Dos")
    state = await _opened(first)
    _load(state)

    async def open_the_other() -> None:
        _call(CatalogCutoutState.set_open, state, value=False)  # the phone's «atrás»
        await _run(CatalogCutoutState.open_one, state, media_id=second, origin="")

    _meanwhile(monkeypatch, "approve", open_the_other)
    await _decide(CatalogCutoutState.solid_action, state)
    assert world.view(first).state == pc.STATE_APPROVED
    assert world.view(second).state == pc.STATE_READY
    assert state.open and state.shown.media_id == second and state.kind == "pair"
    assert not state.ended and state.badge_label == "Foto por revisar" and not state.saving


async def test_after_a_reload_both_images_must_load_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = world.ready()
    monkeypatch.setattr(CatalogCutoutState, "_query", lambda self: {vm.ONE_PARAM: media})
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.sync_url, state)
    _load(state)
    old_shot, old_src = state.shot, state.shown.cutout_src
    await _run(CatalogCutoutState.sync_url, state)  # the tab is reloaded
    assert state.shot != old_shot and state.shown.cutout_src != old_src
    _call(CatalogCutoutState.original_loaded, state, shot=old_shot)
    _call(CatalogCutoutState.cutout_loaded, state, shot=old_shot)
    await _decide(CatalogCutoutState.solid_action, state)
    assert not state.images_loaded and world.view(media).state == pc.STATE_READY


@pytest.mark.parametrize(
    "handler, payload, during",
    [
        ("open_one", {"origin": ""}, "read_cutout"),
        ("open_one", {"origin": ""}, "list_cutouts"),
        ("request_one", {"origin": ""}, "request_cutout"),
        ("open_queue", {}, "read_cutout"),
        ("open_queue", {}, "default_brand_id"),
    ],
)
async def test_signing_out_mid_read_leaves_nothing_behind(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    handler: str,
    payload: dict[str, str],
    during: str,
) -> None:
    media = world.photo() if handler == "request_one" else world.ready()
    state = CatalogCutoutState()

    async def sign_out() -> None:
        world.tenant = ""
        state.reset()

    if during == "default_brand_id":

        def default_brand_id(_t: UUID) -> UUID:
            return BRAND

        monkeypatch.setattr(module, "default_brand_id", default_brand_id)
    _meanwhile(monkeypatch, during, sign_out)
    args = {"media_id": media, **payload} if handler != "open_queue" else {}
    await _run(getattr(CatalogCutoutState, handler), state, **args)
    assert not state.open and not state.on and state.tiles == {}
    assert state.shown == vm.CutoutVM() and state.review_count == 0


async def test_the_watch_stops_when_another_business_signs_in(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.working()
    state = CatalogCutoutState()
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        world.tenant = str(OTHER)
        state.reset()

    monkeypatch.setattr(module.asyncio, "sleep", sleep)
    await _call(CatalogCutoutState.watch, state)
    assert len(sleeps) == 1 and state.tiles == {} and not state._watching


async def test_a_database_error_while_saving_never_leaves_the_buttons_dead(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = world.ready()
    state = await _opened(media)
    _load(state)

    def boom(_t: UUID) -> UUID:
        raise RuntimeError("db")

    monkeypatch.setattr(module, "default_brand_id", boom)
    await _decide(CatalogCutoutState.solid_action, state)
    assert not state.saving and state.error == vm.SAVE_FAILED and state.open


async def test_opening_the_queue_never_says_a_photo_was_removed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.ready()
    state = CatalogCutoutState()
    seen: list[tuple[str, str]] = []

    async def look() -> None:
        seen.append((state.kind, state.body))

    _meanwhile(monkeypatch, "read_cutout", look)
    await _run(CatalogCutoutState.open_queue, state)
    assert seen == [("loading", "")] and state.kind == "pair"


@pytest.mark.parametrize("broken", ["list_cutouts", "read_cutout"])
async def test_a_queue_that_cannot_be_read_closes_and_says_so(
    world: World, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    world.ready()

    def boom(*_a: Any) -> None:
        raise RuntimeError("db")

    monkeypatch.setattr(provider, broken, boom)
    state = CatalogCutoutState()
    events = await _run(CatalogCutoutState.open_queue, state)
    assert not state.open and "Algo falló" in str(events)


async def test_flags_left_by_an_old_process_are_cleared(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = world.working()
    state = CatalogCutoutState()
    state._watching, state._process = True, "before-the-deploy"

    async def finish(_seconds: float) -> None:
        world.finish(media)

    monkeypatch.setattr(module.asyncio, "sleep", finish)
    await _call(CatalogCutoutState.watch, state)
    assert state.review_count == 1 and not state._watching

    state.saving, state._process = True, "before-the-deploy"
    await _run(CatalogCutoutState.sync_url, state)
    assert not state.saving


# -- an image that does not load ----------------------------------------------------------


async def test_a_broken_image_approves_nothing_and_blocks_nothing(world: World) -> None:
    first, second = world.ready("Uno"), world.ready("Dos")
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_queue, state)
    _call(CatalogCutoutState.original_loaded, state, shot=state.shot)
    _call(CatalogCutoutState.image_failed, state, shot=state.shot)
    assert state.image_broken and not state.images_loaded
    assert (state.soft_label, state.solid_label) == (vm.USE_WHOLE, vm.NEXT)
    await _decide(CatalogCutoutState.solid_action, state)  # «Seguir»
    assert state.shown.media_id == second and not state.image_broken
    assert world.view(first).state == pc.STATE_READY
    _call(CatalogCutoutState.image_failed, state, shot=state.shot)
    await _decide(CatalogCutoutState.soft_action, state)  # «Usar mi foto completa»
    assert world.view(second).state == pc.STATE_REJECTED
    # only the skipped one is left: nothing true to say at the end, the drawer closes
    assert not state.open and state.review_count == 1


# -- the switch, the day's cap, the tiles -------------------------------------------------


class _Catalog:
    """What `sync_after_catalog_change` needs of a background `CatalogState`."""

    def __init__(self, cutouts: CatalogCutoutState, world: World) -> None:
        self.cutouts, self.world = cutouts, world
        self.cutouts_on = False
        self.cutout_review_count = 0

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def get_state(self, cls: type) -> Any:
        return self.cutouts if cls is CatalogCutoutState else _Auth(self.world)


async def test_the_switch_turned_off_takes_badges_and_card_away(world: World) -> None:
    world.ready()
    cutouts = CatalogCutoutState()
    catalog: Any = _Catalog(cutouts, world)
    await module.sync_after_catalog_change(catalog, TENANT, BRAND)
    assert cutouts.on and catalog.cutout_review_count == 1
    world.on = False
    await module.sync_after_catalog_change(catalog, TENANT, BRAND)
    assert not cutouts.on and cutouts.tiles == {} and cutouts.review_count == 0
    assert catalog.cutout_review_count == 0 and not catalog.cutouts_on


async def test_at_the_daily_cap_the_editor_comes_back(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_a: Any) -> None:
        raise pc.DailyCapReached

    monkeypatch.setattr(provider, "request_cutout", refuse)
    world.catalog = _editor()
    handler = _call(CatalogState.open_cutout, world.catalog, media_id="m1", request=True)
    assert handler and world.catalog.selected_id == ""
    state = CatalogCutoutState()
    events = await _run(CatalogCutoutState.request_one, state, media_id="m1", origin="p1")
    assert world.catalog.selected_id == "p1" and not state.open and len(events) == 1


# -- the wiring ---------------------------------------------------------------------------


def _nodes(component: Any) -> Any:
    yield component
    for child in getattr(component, "children", []):
        yield from _nodes(child)


def test_the_drawer_is_wired_to_its_handlers() -> None:
    from .catalog_cutout_page import cutout_drawer

    page = str(cutout_drawer())
    for trigger, handler in (
        ("onLoad", "original_loaded"),
        ("onLoad", "cutout_loaded"),
        ("onError", "image_failed"),
        ("onClick", "solid_action"),
        ("onClick", "soft_action"),
        ("onClick", "move_on"),
        ("onClick", "show_close"),
    ):
        assert re.search(rf'{trigger}:[^;]*?catalog_cutout_state\.{handler}"', page), handler
    # the cutout is served by the backend: a bare path 404s on the frontend's origin
    assert len(re.findall(r"getBackendURL[^;]*?cutout_src", page)) >= 2
    assert page.count("disabled:") == 3 and page.count("images_loaded") >= 2


def test_the_page_is_wired_to_the_drawer() -> None:
    from .catalog_cutout_page import done_step_cutout
    from .catalog_page import catalog_index

    assert "watch" in str(done_step_cutout().event_triggers["on_mount"])
    unmount = " ".join(
        str(node.event_triggers.get("on_unmount", "")) for node in _nodes(catalog_index())
    )
    assert "CatalogCutoutState.page_left" in unmount
    lease = {"id": "l", "path": "/catalog"}
    events = _call(CatalogState.enter_history, CatalogState(), lease=lease)
    assert CatalogCutoutState.sync_url in events


def test_a_tile_that_stays_whole_says_why() -> None:
    from .catalog_cutout_page import tile_cutout

    tile = str(tile_cutout(CatalogCutoutState.create_product_id))
    assert "tu foto completa, con el marco de tu marca." in tile


# -- the second review ---------------------------------------------------------------------


@pytest.mark.parametrize("handler", ["open_one", "request_one", "open_queue"])
async def test_a_session_that_cannot_be_read_says_so(
    world: World, monkeypatch: pytest.MonkeyPatch, handler: str
) -> None:
    def boom(_t: UUID) -> UUID:
        raise RuntimeError("db")

    monkeypatch.setattr(module, "default_brand_id", boom)
    world.catalog = _editor()
    _call(CatalogState.open_cutout, world.catalog, media_id="m1", request=False)
    state = CatalogCutoutState()
    args = {} if handler == "open_queue" else {"media_id": "m1", "origin": "p1"}
    events = await _run(getattr(CatalogCutoutState, handler), state, **args)
    assert "Algo falló" in str(events) and not state.open
    if handler != "open_queue":
        assert world.catalog.selected_id == "p1"


async def test_a_late_second_seguir_skips_nothing(world: World) -> None:
    first, second = world.ready("Uno"), world.ready("Dos")
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_queue, state)
    world.repo.remove_photo(UUID(first))
    _load(state)
    await _decide(CatalogCutoutState.solid_action, state)
    assert state.kind == "gone"
    await _run(CatalogCutoutState.move_on, state, media_id=first)
    assert state.shown.media_id == second
    await _run(CatalogCutoutState.move_on, state, media_id=first)  # the late tap
    assert state.shown.media_id == second and not state.ended
    assert world.view(second).state == pc.STATE_READY


async def test_a_slow_reread_never_brings_back_a_decided_photo(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = world.ready("Uno"), world.ready("Dos")
    monkeypatch.setattr(CatalogCutoutState, "_query", lambda self: {vm.QUEUE_PARAM: "1"})
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.sync_url, state)

    async def decide() -> None:  # the images load again before the re-read answers
        _load(state)
        await _decide(CatalogCutoutState.solid_action, state)

    _meanwhile(monkeypatch, "read_cutout", decide)
    await _run(CatalogCutoutState.sync_url, state)
    assert world.view(first).state == pc.STATE_APPROVED
    assert state.shown.media_id == second


async def test_a_broken_image_stays_locked_and_cannot_be_enlarged(world: World) -> None:
    state = await _opened(world.ready())
    _load(state)
    _call(CatalogCutoutState.show_close, state, tab=vm.TAB_CUTOUT)
    _call(CatalogCutoutState.image_failed, state, shot=state.shot)
    assert not state.images_loaded and not state.close_up
    _call(CatalogCutoutState.show_close, state, tab=vm.TAB_CUTOUT)
    assert not state.close_up


def test_every_entry_point_is_on_its_screen() -> None:
    from .catalog_page import catalog_index
    from .content_generator import _product_chip

    page = str(catalog_index())
    for handler in (
        "catalog_state.open_cutout",  # a photo's tile
        "catalog_cutout_state.open_queue",  # the card of «Qualify te sugiere»
        "catalog_state.review_created_cutout",  # «Listo»
    ):
        assert f'{handler}"' in page, handler
    chip = str(_product_chip())
    mounts = " ".join(str(n.event_triggers.get("on_mount", "")) for n in _nodes(_product_chip()))
    assert "CatalogCutoutState.arrive_create" in mounts and "tu foto completa." in chip


def test_the_new_words_and_the_locked_close_button() -> None:
    from .catalog_cutout_page import cutout_drawer, tile_cutout

    tile = str(tile_cutout(CatalogCutoutState.create_product_id))
    assert "Quitar el fondo" in tile and "Intentar de nuevo" in tile and "Recortar" not in tile
    assert vm.COMPARE.startswith("Quitamos el fondo para mostrar solo tu producto.")
    page = str(cutout_drawer())
    assert re.search(r'"aria-label":"Cerrar"[^}]*disabled:[^,}]*saving', page) or re.search(
        r'disabled:[^,}]*saving[^}]*"aria-label":"Cerrar"', page
    )
    at = page.index(json.dumps(vm.TAB_NAME))
    selector = page[at - 300 : at + 300]
    assert "var(--q-tap)" in selector


def test_the_tile_says_what_each_button_does() -> None:
    from .catalog_cutout_page import tile_cutout
    from .catalog_page import _media_tile

    tile = str(tile_cutout(CatalogCutoutState.create_product_id))
    assert "Ver c\\u00f3mo va" in tile or "Ver cómo va" in tile
    item = str(_media_tile(CatalogState.products[0].media[0]))
    assert "Quitar foto" in item and "catalog_cutout_state.on" in item


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("read", ["default_brand_id", "acting_user_id"])
async def test_create_loads_when_the_session_cannot_be_read(
    world: World, monkeypatch: pytest.MonkeyPatch, on: bool, read: str
) -> None:
    def boom(_t: UUID) -> UUID:
        raise RuntimeError("db")

    world.ready()
    world.on = on
    monkeypatch.setattr(module, read, boom)
    state = CatalogCutoutState()
    assert await _call(CatalogCutoutState.arrive_create, state) is None
    assert state.create_warn_ids == [] and not state.open


@pytest.mark.parametrize("handler", ["soft_action", "solid_action"])
async def test_a_decision_on_a_cutout_no_longer_on_screen_does_nothing(
    world: World, handler: str
) -> None:
    first, second = world.ready("Uno"), world.ready("Dos")
    stale = str(world.view(first).cutout.id)
    state = await _opened(second)
    _load(state)
    await _run(getattr(CatalogCutoutState, handler), state, cutout_id=stale)
    assert world.view(first).state == world.view(second).state == pc.STATE_READY
    assert not state.saving and not state.ended and state.shown.media_id == second
