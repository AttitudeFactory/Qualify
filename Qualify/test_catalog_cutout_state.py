"""The cutout approval drawer's state and provider (m-25042551 (b)), offline: the real
`ProductCutoutService` over its in-memory repository, invented products, no R2.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.creative import product_cutouts as pc
from qualify_creative.product_cutout import ProductCut

from . import catalog_cutout_provider as provider
from . import catalog_cutout_state as module
from . import catalog_cutout_vm as vm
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
        self.repo = pc.MemoryCutoutRepository()
        self.service = pc.ProductCutoutService(self.repo, enabled=lambda _t: True)
        self.products: set[str] = set()
        self.catalog = CatalogState()

    def photo(self, name: str = "Shawarma", *, primary: bool = True) -> str:
        photo = pc.CutoutPhoto(uuid4(), TENANT, BRAND, uuid4(), name, f"k/{uuid4()}", primary)
        self.repo.photos[photo.media_id] = photo
        self.products.add(str(photo.product_id))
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
    session_tenant_id = str(TENANT)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    w = World()
    monkeypatch.setattr(provider, "_service", lambda: w.service)
    monkeypatch.setattr(provider, "enabled", lambda _t: w.on)
    monkeypatch.setattr(
        provider,
        "list_products",
        lambda _t, _b: [type("P", (), {"product_id": p})() for p in w.products],
    )
    monkeypatch.setattr(
        provider,
        "issue_seasonal_view_path",
        lambda _t, _b, key: f"/r2seasonal/{key}" if key else "",
    )
    monkeypatch.setattr(module, "default_brand_id", lambda _t: BRAND)
    monkeypatch.setattr(module, "acting_user_id", lambda _t: USER)

    async def get_state(self: Any, cls: type) -> Any:
        return w.catalog if cls is CatalogState else _Auth()

    monkeypatch.setattr(CatalogCutoutState, "get_state", get_state)
    return w


async def _run(handler: Any, state: CatalogCutoutState, *args: Any) -> list[Any]:
    return [event async for event in handler.fn(state, *args)]


def _load(state: CatalogCutoutState) -> None:
    cutout = state.shown.cutout_id
    state.original_loaded(cutout)
    state.cutout_loaded(cutout)


async def _opened(media: str) -> CatalogCutoutState:
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_one, state, media, "")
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
    await _run(CatalogCutoutState.solid_action, state, state.shown.cutout_id)
    assert not state.open and not state.saving
    assert world.view(media).state == pc.STATE_READY


# -- deciding -----------------------------------------------------------------------------


async def test_nothing_is_decided_before_both_images_load(world: World) -> None:
    media = world.ready()
    state = await _opened(media)
    cutout = state.shown.cutout_id
    state.original_loaded(cutout)
    await _run(CatalogCutoutState.solid_action, state, cutout)
    assert not state.images_loaded and world.view(media).state == pc.STATE_READY
    state.cutout_loaded(cutout)
    await _run(CatalogCutoutState.solid_action, state, cutout)
    assert world.view(media).state == pc.STATE_APPROVED
    assert state.ended == vm.END_APPROVED and state.badge_label == "Recorte aprobado"
    assert state.create_href == f"/create?producto={state.shown.product_id}"


async def test_a_double_tap_never_approves_the_next_photo(world: World) -> None:
    first, second = world.ready("Uno"), world.ready("Dos")
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_queue, state)
    assert state.shown.media_id == first and state.subtitle == "Uno · Quedan 2"
    _load(state)
    tapped = state.shown.cutout_id
    await _run(CatalogCutoutState.solid_action, state, tapped)
    assert state.shown.media_id == second and state.subtitle == "Dos · Es el último"
    await _run(CatalogCutoutState.solid_action, state, tapped)  # the second tap
    _load(state)
    await _run(CatalogCutoutState.solid_action, state, tapped)  # even once loaded
    assert world.view(second).state == pc.STATE_READY
    await _run(CatalogCutoutState.solid_action, state, state.shown.cutout_id)
    assert state.ended == vm.END_QUEUE_DONE and world.catalog.cutout_review_count == 0


async def test_an_empty_queue_says_it_is_done_or_still_cutting(world: World) -> None:
    state = CatalogCutoutState()
    await _run(CatalogCutoutState.open_queue, state)
    assert (
        state.open and state.kind == "end" and state.body == "Listo. Revisaste todos tus recortes."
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
    events = await _run(CatalogCutoutState.soft_action, state, state.shown.cutout_id)
    assert state.shown.media_id == second and CatalogCutoutState.watch in events
    world.finish(first)  # the second way is ready before the queue ends
    _load(state)
    await _run(CatalogCutoutState.solid_action, state, state.shown.cutout_id)
    assert state.shown.media_id == first and state.shown.state == pc.STATE_SECOND_READY
    assert state.body == vm.SECOND_READY and state.soft_label == vm.USE_WHOLE
    _load(state)
    await _run(CatalogCutoutState.soft_action, state, state.shown.cutout_id)
    assert world.view(first).state == pc.STATE_REJECTED and state.ended == vm.END_QUEUE_DONE


async def test_the_other_way_on_one_photo_waits_on_it(world: World) -> None:
    media = world.ready()
    state = await _opened(media)
    _load(state)
    await _run(CatalogCutoutState.soft_action, state, state.shown.cutout_id)
    assert state.kind == "working" and state.body == vm.WORKING_SECOND


async def test_dejar_de_usarlo_and_changing_their_mind(world: World) -> None:
    media = world.ready()
    cutout = world.view(media).cutout.id
    world.service.approve(TENANT, BRAND, cutout, USER)

    state = await _opened(media)
    _load(state)
    await _run(CatalogCutoutState.solid_action, state, str(cutout))  # «Seguir usándolo»
    assert not state.open and world.view(media).state == pc.STATE_APPROVED

    state = await _opened(media)
    _load(state)
    await _run(CatalogCutoutState.soft_action, state, str(cutout))  # «Dejar de usarlo»
    assert state.ended == vm.END_WHOLE and world.view(media).state == pc.STATE_REJECTED

    jobs = list(world.repo.jobs)
    state = await _opened(media)  # «Ver recorte otra vez»
    assert state.shown.cutout_id == str(cutout)
    _load(state)
    await _run(CatalogCutoutState.solid_action, state, str(cutout))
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
    await _run(CatalogCutoutState.solid_action, state, state.shown.cutout_id)
    assert state.error == "No pudimos guardar tu respuesta. Tócalo de nuevo."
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
    await CatalogCutoutState.watch.fn(state)
    assert state.kind == "pair" and state.badge_label == "Recorte por revisar"
    assert not state._watching and state.review_count == 1


async def test_nothing_worked_and_a_removed_photo(world: World) -> None:
    media = world.working()
    world.service.mark_failed(TENANT, world.pending(media), "vendor_failed")
    world.service.mark_failed(TENANT, world.pending(media), "vendor_failed")
    state = await _opened(media)
    assert state.kind == "nothing" and state.body == vm.NOTHING_WORKED
    await _run(CatalogCutoutState.move_on, state)
    assert not state.open

    ready = world.ready()
    state = await _opened(ready)
    _load(state)
    world.repo.remove_photo(UUID(ready))
    await _run(CatalogCutoutState.solid_action, state, state.shown.cutout_id)
    assert state.kind == "gone" and state.body == "Ya quitaste esta foto. No hay nada que revisar."
    await _run(CatalogCutoutState.move_on, state)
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
    world.ready()
    world.products.clear()
    assert provider.list_cutouts(TENANT, BRAND) == ()


async def test_recortar_esta_foto_opens_it_being_cut(world: World) -> None:
    media = world.photo()
    state = CatalogCutoutState()
    events = await _run(CatalogCutoutState.request_one, state, media, "p1")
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
    assert state.open_cutout("ajeno", False) is None and state.selected_id == "p1"
    assert len(state.open_cutout("m1", False)) == 1 and state.selected_id == ""

    state = _editor()
    state.set_edit_name("Otro")
    assert state.open_cutout("m1", True) is None and state.leave_open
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
    assert vm.TITLE in page and "Recortes por revisar" in page and "Recortar esta foto" in page
    assert "Ver de cerca" in str(cutout_drawer())
    assert "tu foto completa." in str(create_cutout_notice(CatalogCutoutState.create_product_id))


def test_the_money_is_never_shown() -> None:
    assert not any(isinstance(value, Decimal) for value in vars(vm.CutoutVM()).values())
