"""m-25042557, asking for what is missing: is this photo good?, picking one, and which product it
is. Offline: the provider is stubbed (`test_brand_style_choice._World`), the photos are real
files; `test_brand_style_choice_db.py` drives the real provider."""

from __future__ import annotations

import asyncio
import io
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image
from qualify_api.catalog.service import CatalogError, UnknownProduct
from qualify_api.creative import brand_style_rounds as rounds
from qualify_api.creative import brand_style_samples as samples

from . import brand_style_choice_provider as provider
from . import brand_style_choice_vm as vm
from . import brand_style_photo_state as photo_module
from .brand_style_choice_page import style_choice_index
from .catalog_choose_vm import ChoiceVM, ProductChoicesVM
from .test_brand_style_choice import _TENANT, _options, _proposals, _round, _wired, _World

_PHOTO = vm.CatalogPhoto(str(uuid4()), "Shawarma mixto", url="/v/photo")
_CUT = vm.CatalogPhoto(
    _PHOTO.media_id, _PHOTO.name, url="/v/photo", cut_url="/v/cut", cut_id=str(uuid4())
)
_VISIT = {"visit": "this load:3"}
_PRODUCT = vm.ProductChoice(str(uuid4()), "Jugo de mora")


def _file(pixels: tuple[int, int] = (900, 1200), name: str = "foto.jpg", **more: Any) -> Any:
    buffer = io.BytesIO()
    Image.new("RGB", pixels, (200, 80, 40)).save(buffer, format="JPEG")
    data = more.pop("data", buffer.getvalue())
    base = {"name": name, "content_type": "image/jpeg", "size": len(data), "file": io.BytesIO(data)}
    return SimpleNamespace(**{**base, **more})


class _Photos(_World):
    """A business that never had a round, with a catalogue kept in memory."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, folder: Path, options: Any) -> None:
        super().__init__(monkeypatch, options)
        self.missing = ("photo",)
        self.saved: list[tuple[Any, ...]] = []
        self.save_failure: Exception | None = None
        self.show_failure: Exception | None = None
        self.on_save: Any = None
        self.folder = folder
        monkeypatch.setattr(photo_module, "PHOTO_WAITS_S", (0, 0))
        for name in ("keep_draft", "draft_path", "create_product", "add_photo", "show_product"):
            monkeypatch.setattr(provider, name, getattr(self, name))

    def keep_draft(self, tenant_id: UUID, data: bytes) -> str:
        assert tenant_id == _TENANT
        key = f"{uuid4().hex}.jpg"
        (self.folder / key).write_bytes(data)
        return key

    def draft_path(self, key: str) -> Path:
        return self.folder / key

    def create_product(self, tenant_id: UUID, **product: Any) -> str:
        self.saved.append(("product", product["name"], product["price"], product["currency"]))
        if self.on_save is not None:
            self.on_save()
        return str(UUID(int=len(self.saved)))

    def add_photo(self, tenant_id: UUID, product_id: str, draft: str) -> str:
        assert (self.folder / draft).is_file()
        self.saved.append(("photo", product_id))
        if self.save_failure is not None:
            raise self.save_failure
        return str(UUID(int=900 + len(self.saved)))

    def show_product(self, tenant_id: UUID, product_id: str, **product: Any) -> None:
        if self.show_failure is not None:
            raise self.show_failure
        self.saved.append(("shown", product_id, product["name"], product["price"]))
        made = vm.ProductChoice(product_id, product["name"])
        self.needs = replace(self.needs, products=[*self.needs.products, made])

    @property
    def step(self) -> str:
        return self.state.photo_step

    async def pick(self, file: Any | None = None) -> Any:
        self.do("begin_upload")
        return await self.do("take_photo", [file or _file()])

    async def to_product(self) -> None:
        await self.run("load")
        await self.pick()
        self.do("photo_loaded", self.state.draft)
        self.do("use_photo")
        assert self.step == vm.STEP_PRODUCT

    async def confirm(self) -> list[Any]:
        shown = self.state.photo
        return await self.run("confirm_photo", shown.media_id, shown.cut_id, self.state.seen)

    async def prepare(self) -> list[Any]:
        return await self.run("prepare_with_product", self.state.seen)

    @property
    def asked(self) -> list[Any]:
        return [call for call in self.calls if call[0] == "ask"]


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Photos:
    return _Photos(monkeypatch, tmp_path, _options())


def _count(world: _Photos) -> tuple[int, int]:
    return world.state.step_no, world.state.step_total


# --- which step, and how many ----------------------------------------------------------------


async def test_the_logo_goes_first_and_the_photo_after_it(world: _Photos) -> None:
    world.missing = ("logo", "photo")
    await world.run("load")
    assert world.step == vm.STEP_LOGO and _count(world) == (1, 3)
    world.do("leave")
    world.missing = ("photo",)  # the owner comes back with the logo
    await world.run("load")
    assert world.step == vm.STEP_PICK and _count(world) == (2, 3)
    world.needs = vm.Needs(photo=_PHOTO)
    await world.run("load")
    assert world.step == vm.STEP_CHECK and _count(world) == (2, 2)


async def test_one_step_alone_has_no_counter(world: _Photos) -> None:
    world.needs = vm.Needs(photo=_PHOTO)
    await world.run("load")
    assert world.step == vm.STEP_CHECK and _count(world) == (1, 1)
    world.do("other_photo")
    assert world.step == vm.STEP_PICK and _count(world) == (1, 2)


async def test_the_card_of_tu_marca_never_leaves_the_page_without_its_photo(
    world: _Photos,
) -> None:
    world.needs = vm.Needs(photo=_PHOTO)
    await world.run("load_card")
    assert world.state.kind == vm.NO_PHOTO and world.step == ""
    seen: list[tuple[bool, str]] = []
    world.on_read = lambda: seen.append((world.state.loading, world.step))
    await world.run("load")
    assert seen == [(True, "")] and world.step == vm.STEP_CHECK


# --- a brand whose style was loaded (m-25389267) ----------------------------------------------


def _loaded(world: _Photos) -> _Photos:
    world.own, world.active = True, str(uuid4())
    return world


async def test_a_loaded_style_is_asked_first_and_only_the_photo_starts_a_round(
    world: _Photos,
) -> None:
    _loaded(world).missing = ("logo", "photo")
    await world.run("load")
    assert world.state.inviting and world.step == ""
    await world.ask()
    world.do("open_ask")
    world.do("want_options")
    assert world.step == vm.STEP_LOGO and _count(world) == (1, 3)
    world.do("leave")
    world.missing, world.needs = (), vm.Needs(photo=_PHOTO)  # back with the logo
    await world.run("load")
    assert world.step == vm.STEP_CHECK and _count(world) == (2, 2) and world.calls == []
    world.do("photo_loaded", _PHOTO.url)
    await world.confirm()
    assert len(world.asked) == 1 and world.state.kind == vm.PREPARING
    assert world.state.own and world.state.active_id == world.active


async def test_the_browsers_back_leaves_the_steps_of_a_loaded_style(world: _Photos) -> None:
    _loaded(world).missing, world.needs = (), vm.Needs(photo=_PHOTO)
    await world.run("load")
    assert "'1'" in str(world.do("want_options"))
    world.do("step_addressed", "this load")
    assert world.step == vm.STEP_CHECK
    assert len(world.do("other_photo")) == 1  # the same step of the address
    world.query = {}
    world.do("follow_history", _VISIT)
    assert world.state.inviting and world.step == ""
    world.query = {"paso": "1"}  # «adelante»
    world.do("follow_history", _VISIT)
    assert world.step == vm.STEP_CHECK and world.calls == []


async def test_a_refused_photo_of_a_loaded_style_stays_on_its_step(world: _Photos) -> None:
    _loaded(world).missing, world.needs = (), vm.Needs(photo=_PHOTO)
    await world.run("load")
    world.do("want_options")
    world.do("photo_loaded", _PHOTO.url)
    world.needs, world.failure = vm.Needs(photo=_CUT), rounds.PhotoChanged()
    await world.confirm()
    assert world.step == vm.STEP_CHECK and world.state.photo == _CUT
    world.failure = rounds.MissingMinimum((samples.MISSING_LOGO,))
    world.do("photo_loaded", _CUT.cut_url)
    await world.confirm()
    assert world.step == vm.STEP_LOGO and not world.state.inviting


# --- the photo of the catalogue --------------------------------------------------------------


@pytest.mark.parametrize("missing", [("photo",), ()], ids=["never looked at", "cut out"])
async def test_the_first_round_starts_with_the_tap_on_the_photo(
    world: _Photos, missing: tuple[str, ...]
) -> None:
    world.missing, world.needs = missing, vm.Needs(photo=_CUT)
    await world.run("load")
    assert world.step == vm.STEP_CHECK and world.calls == []
    await world.ask()  # no other event starts it
    await world.confirm()  # nor a tap before the pictures are there
    world.do("photo_loaded", _CUT.url)
    assert not world.state.photo_ready
    await world.confirm()
    assert world.calls == []
    world.do("photo_loaded", _CUT.cut_url)
    assert world.state.photo_ready
    await asyncio.gather(world.confirm(), world.confirm())
    assert [call[3] for call in world.asked] == [(_CUT.media_id, _CUT.cut_id)]
    assert world.state.kind == vm.PREPARING and world.step == ""


async def test_a_photo_that_changed_is_shown_again_before_anything_starts(world: _Photos) -> None:
    world.needs = vm.Needs(photo=_PHOTO)
    await world.run("load")
    world.do("photo_loaded", _PHOTO.url)
    world.needs, world.failure = vm.Needs(photo=_CUT), rounds.PhotoChanged()
    await world.confirm()
    assert world.step == vm.STEP_CHECK and world.state.photo == _CUT
    assert world.state.photo_error == rounds.PhotoChanged.message
    assert not world.state.photo_ready and not world.state.busy
    world.failure = None
    world.do("photo_loaded", _CUT.cut_url)
    # a tap of the page as it was before
    await world.run("confirm_photo", _PHOTO.media_id, "", world.state.seen)
    assert len(world.asked) == 1
    await world.confirm()
    assert world.asked[-1][3] == (_CUT.media_id, _CUT.cut_id) and world.state.preparing


async def test_a_photo_that_does_not_load_can_only_be_replaced(world: _Photos) -> None:
    world.needs = vm.Needs(photo=_PHOTO)
    await world.run("load")
    for turn in range(2):
        world.needs = vm.Needs(photo=replace(_PHOTO, url=f"/v{turn}/photo"))
        await world.run("photo_failed", world.state.photo.url)
        assert world.state.photo.url == f"/v{turn}/photo" and world.state.photo_error == ""
    await world.run("photo_failed", world.state.photo.url)
    assert world.state.photo_error == vm.PHOTO_UNREADABLE and not world.state.photo_ready
    world.do("other_photo")
    assert world.step == vm.STEP_PICK and world.state.photo_error == ""


# --- picking one -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("file", "text"),
    [
        (_file((500, 500)), vm.PHOTO_SMALL),
        (_file((2400, 1000)), vm.PHOTO_SMALL),  # 450 px high once in the catalogue
        (_file(data=b"nothing"), vm.PHOTO_UNREADABLE),
        (_file(size=60 * 1024 * 1024), vm.PHOTO_HEAVY),
        (_file(name="clip.MOV"), vm.PHOTO_IS_VIDEO),
        (_file(content_type="video/mp4"), vm.PHOTO_IS_VIDEO),
    ],
)
async def test_a_photo_that_does_not_serve_says_why_and_creates_nothing(
    world: _Photos, file: Any, text: str
) -> None:
    await world.run("load")
    file.file.seek(0)
    await world.pick(file)
    assert world.state.photo_error == text and world.step == vm.STEP_PICK
    assert not world.state.uploading and world.state.draft == ""
    assert world.saved == [] and world.calls == [] and list(world.folder.iterdir()) == []
    await world.pick()  # the zone is still there
    assert world.step == vm.STEP_PICKED and world.state.photo_error == ""


async def test_an_iphone_photo_serves(world: _Photos) -> None:
    heif = pytest.importorskip("pillow_heif")
    buffer = io.BytesIO()
    heif.from_pillow(Image.new("RGB", (900, 1200), (200, 80, 40))).save(buffer)
    await world.run("load")
    await world.pick(_file(data=buffer.getvalue(), name="IMG_1.HEIC", content_type="image/heic"))
    assert world.step == vm.STEP_PICKED and world.state.photo_error == ""
    assert Image.open(world.folder / world.state.draft).format == "JPEG"


async def test_an_upload_that_is_not_kept_or_stops_says_so(
    world: _Photos, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.run("load")

    def full(*_args: Any) -> str:
        raise OSError("disk")

    monkeypatch.setattr(provider, "keep_draft", full)
    await world.pick()
    assert world.state.photo_error == vm.PHOTO_NOT_SENT and not world.state.uploading

    monkeypatch.setattr(photo_module, "UPLOAD_CHECK_S", 0)
    monkeypatch.setattr(photo_module, "UPLOAD_STALLED_S", 0)
    world.do("begin_upload")
    assert world.state.photo_error == "" and world.step == vm.STEP_PICK
    world.do("upload_progress", {"progress": 0.4})
    assert world.state.upload_text.endswith("40 %")
    await world.run("watch_upload", world.state._upload - 1)  # an older one says nothing
    assert world.state.uploading
    events = await world.run("watch_upload", world.state._upload)
    assert world.state.photo_error == vm.PHOTO_NOT_SENT and not world.state.uploading
    assert "estilo-foto" in str(events)


def test_what_the_drop_zone_refuses() -> None:
    def refused(code: str, **file: str) -> str:
        return vm.refused_file([{"file": file, "errors": [{"code": code}]}])

    assert refused("file-too-large", name="a.jpg") == vm.PHOTO_HEAVY
    assert refused("file-invalid-type", name="a.mp4") == vm.PHOTO_IS_VIDEO
    assert refused("file-invalid-type", path="./a", type="video/quicktime") == vm.PHOTO_IS_VIDEO
    assert refused("file-invalid-type", name="a.pdf") == vm.PHOTO_UNREADABLE
    assert "menos" in refused("too-many-files", name="a.jpg")
    assert vm.refused_file(None) == vm.refused_file(["?"]) == vm.PHOTO_UNREADABLE


def test_how_large_a_photo_has_to_be() -> None:
    assert vm.large_enough(600, 600) and vm.large_enough(1920, 1080)
    assert not vm.large_enough(599, 2000) and not vm.large_enough(2000, 700)
    assert not vm.large_enough(0, 0)


# --- the product -----------------------------------------------------------------------------


async def test_a_new_product_its_photo_and_the_round_once(world: _Photos) -> None:
    world.needs = vm.Needs(currency="COP")
    await world.to_product()
    await world.prepare()
    assert world.state.name_error == vm.NAME_MISSING and world.saved == []
    world.do("set_new_name", "  Shawarma   mixto ")
    world.do("set_new_price", "barato")
    await world.prepare()
    assert world.state.price_error and world.saved == [] and not world.state.busy
    world.do("set_new_price", "18.000")
    draft = world.folder / world.state.draft
    await asyncio.gather(world.prepare(), world.prepare())
    assert world.saved == [
        ("product", "Shawarma mixto", Decimal(18000), "COP"),
        ("photo", str(UUID(int=1))),
        ("shown", str(UUID(int=1)), "Shawarma mixto", Decimal(18000)),
    ]
    assert [call[3] for call in world.asked] == [(str(UUID(int=902)), "")]
    assert world.state.kind == vm.PREPARING and not draft.exists()
    assert (world.state.draft, world.state.new_name, world.step) == ("", "", "")


async def test_trying_again_uses_the_product_that_was_created(world: _Photos) -> None:
    await world.to_product()
    world.do("set_new_name", "Shawarma mixto")
    world.save_failure = RuntimeError("bucket")
    await world.prepare()
    assert world.state.form_error == vm.PHOTO_NOT_SENT and world.asked == []
    # leaving now leaves nothing on sale: it is not in the catalogue without its photo
    assert world.needs.products == [] and world.state.is_new_product
    world.do("leave")
    await world.run("load")
    world.save_failure, world.show_failure = None, RuntimeError("database")
    await world.prepare()
    assert world.state.form_error == vm.PHOTO_NOT_SENT and world.asked == []
    world.do("set_new_name", "Shawarma de pollo")  # the last name is the one it gets
    world.show_failure, world.failure = None, RuntimeError("database")
    await world.prepare()
    assert world.step == vm.STEP_PRODUCT and world.state.notice == vm.FIRST_NOT_ASKED
    world.failure = None
    await world.prepare()
    assert [one[0] for one in world.saved] == ["product", "photo", "photo", "shown"]
    assert world.saved[-1][2] == "Shawarma de pollo"
    assert {one[1] for one in world.saved[1:]} == {str(UUID(int=1))}
    assert len({call[3] for call in world.asked}) == 1 and world.state.preparing


@pytest.mark.parametrize("between", [False, True], ids=["new again", "another and back"])
async def test_the_new_product_that_was_not_saved_is_used_when_it_is_chosen_again(
    world: _Photos, between: bool
) -> None:
    world.needs = vm.Needs(products=[_PRODUCT])
    await world.to_product()
    world.do("set_new_name", "Shawarma mixto")
    world.show_failure = RuntimeError("database")
    await world.prepare()
    made = str(UUID(int=1))
    assert world.saved[1:] == [("photo", made)] and world.state.form_error
    if between:
        world.do("set_product_choice", _PRODUCT.id)
        world.failure = RuntimeError("database")
        await world.prepare()
        assert world.saved[2:] == [("photo", _PRODUCT.id)]  # its own copy, not the other's
        assert world.asked[-1][3] == (str(UUID(int=903)), "")
    world.do("set_product_choice", vm.NEW)
    world.show_failure = world.failure = None
    await world.prepare()
    assert [one[0] for one in world.saved].count("product") == 1
    assert [one for one in world.saved if one == ("photo", made)] == [("photo", made)]
    assert world.saved[-1][:2] == ("shown", made)
    assert world.asked[-1][3] == (str(UUID(int=902)), "") and world.state.preparing


async def test_a_product_of_the_owner_gets_the_photo(world: _Photos) -> None:
    world.needs = vm.Needs(products=[_PRODUCT], whatsapp=True)
    await world.to_product()
    world.do("set_product_choice", "someone-elses")
    assert world.state.is_new_product
    world.do("set_product_choice", _PRODUCT.id)
    assert not world.state.is_new_product
    world.save_failure = CatalogError("Cada producto puede tener hasta 12 fotos o videos.")
    await world.prepare()
    assert "12 fotos" in world.state.form_error and world.state.product_choice == _PRODUCT.id
    world.save_failure = UnknownProduct(_PRODUCT.id)
    await world.prepare()
    assert world.state.form_error == vm.PRODUCT_GONE and world.state.is_new_product
    assert world.state.products == [] and world.asked == []


# --- leaving and coming back -----------------------------------------------------------------


async def test_leaving_halfway_the_same_step_is_there(world: _Photos) -> None:
    await world.to_product()
    world.do("set_new_name", "Shawarma")
    world.do("leave")
    events = await world.run("load")
    assert world.step == vm.STEP_PRODUCT and world.state.new_name == "Shawarma"
    assert "'paso', '2'" in str(events) and world.saved == []
    world.do("leave")
    (world.folder / world.state.draft).unlink()  # a day later its file is gone
    await world.run("load")
    assert world.step == vm.STEP_PICK and world.state.draft == ""


async def test_the_browsers_back_goes_one_step(world: _Photos) -> None:
    world.needs = vm.Needs(photo=_PHOTO)
    await world.run("load")
    world.do("follow_history", _VISIT)
    world.do("other_photo")
    world.do("follow_history", _VISIT)  # an address read before the tap
    assert world.step == vm.STEP_PICK
    world.do("step_addressed", "this load")
    await world.pick()
    world.do("photo_loaded", world.state.draft)
    world.do("use_photo")
    world.do("step_addressed", "this load")
    # the page loaded again without the step in its address is not «atrás»
    world.do("follow_history", {"visit": "another load:1"})
    assert world.step == vm.STEP_PRODUCT
    world.query = {"paso": "1"}
    world.do("follow_history", _VISIT)
    assert world.step == vm.STEP_PICKED
    world.query = {"paso": "2"}  # «adelante», to the photo the owner said yes to
    world.do("follow_history", _VISIT)
    assert world.step == vm.STEP_PRODUCT
    world.do("back_to_photo")
    assert world.step == vm.STEP_PICKED
    world.query = {}
    world.do("follow_history", _VISIT)
    assert world.step == vm.STEP_CHECK


async def test_forward_never_takes_a_photo_nobody_said_yes_to(world: _Photos) -> None:
    await world.to_product()
    world.do("step_addressed", "this load")
    world.do("set_new_name", "Shawarma mixto")
    world.do("back_to_photo")
    world.do("other_photo")  # «Elegir otra»
    world.query = {"paso": "2"}
    world.do("follow_history", _VISIT)
    assert world.step == vm.STEP_PICK  # nothing picked
    await world.pick()
    events = world.do("follow_history", _VISIT)
    assert world.step == vm.STEP_PICKED and "'paso', '1'" in str(events)
    await world.prepare()
    assert world.saved == [] and world.asked == []
    world.do("use_photo")  # it has not been seen yet
    assert world.step == vm.STEP_PICKED
    world.do("photo_loaded", world.state.draft)
    world.do("use_photo")
    assert world.step == vm.STEP_PRODUCT
    await world.pick()  # over the one that was good: another image, another yes
    assert world.step == vm.STEP_PICKED


async def test_a_photo_that_arrives_while_it_is_prepared_changes_nothing(world: _Photos) -> None:
    await world.to_product()
    world.do("set_new_name", "Shawarma mixto")
    kept = world.state.draft
    world.state.busy = True
    await world.do("take_photo", [_file()])
    assert world.state.draft == kept and len(list(world.folder.iterdir())) == 1
    assert world.step == vm.STEP_PRODUCT and not world.state.uploading


async def test_a_business_switch_while_the_product_is_saved_stops_there(world: _Photos) -> None:
    await world.to_product()
    world.do("set_new_name", "Shawarma mixto")

    def switch() -> None:
        world.state._clear()
        world.state._tenant = str(uuid4())

    world.on_save = switch
    await world.prepare()
    assert [one[0] for one in world.saved] == ["product"] and world.asked == []
    assert world.state._made == "" and world.state.products == []


async def test_another_business_never_gets_the_photo(world: _Photos) -> None:
    await world.to_product()
    kept = world.folder / world.state.draft
    world.auth.session_tenant_id = ""
    await world.prepare()
    assert not kept.exists() and world.state.draft == "" and world.saved == []
    assert not world.state.needs_known and world.step == ""


# --- a photo that a round could not use ------------------------------------------------------


async def test_after_a_round_failed_for_its_photo_another_is_asked_for(world: _Photos) -> None:
    world.options = _options(failed=_round("failed", reason=rounds.PROBLEM_PHOTO))
    world.needs = vm.Needs(photo=_PHOTO)
    await world.run("load")
    assert world.step == vm.STEP_PICK and world.state.photo_note


async def test_more_options_after_a_photo_failed_ask_for_another_photo(world: _Photos) -> None:
    """Without the question about the rounds, and never a round with the photo that failed."""
    world.options = _options(_proposals(), failed=_round("failed", reason=rounds.PROBLEM_PHOTO))
    await world.run("load")
    assert str(world.do("open_ask")) == str(photo_module._page_state().ask_photo)
    assert not world.state.ask_open and world.asked == []


async def test_a_refusal_for_a_photo_that_failed_goes_to_the_photo_step(world: _Photos) -> None:
    """The last round failed for something else, but the only photos there are failed before."""
    world.options = _options(_proposals(), failed=_round("failed", reason=rounds.PROBLEM_OTHER))
    await world.run("load")
    world.do("open_ask")
    world.failure = rounds.MissingMinimum(("photo",), choose_photo=True)
    world.needs = vm.Needs(photo=_PHOTO)
    events = await world.ask()
    assert world.step == vm.STEP_PICK and not world.state.preparing
    assert world.state.photo_note == vm.PHOTO_MISSING and "'paso', '1'" in str(events)
    world.do("step_addressed", "this load")
    world.do("follow_history", _VISIT)  # «atrás»: the options
    assert world.step == "" and world.state.kind == vm.OPTIONS


async def test_with_options_the_photo_is_asked_for_over_them(world: _Photos) -> None:
    world.options = _options(_proposals(), failed=_round("failed", reason=rounds.PROBLEM_PHOTO))
    await world.run("load")
    assert world.step == "" and world.state.extra == vm.FAILED_PHOTO
    events = await world.run("ask_photo")
    assert world.step == vm.STEP_PICK and "pushState" in str(events)
    world.do("step_addressed", "this load")
    world.do("follow_history", _VISIT)  # «atrás»
    assert world.step == "" and world.state.kind == vm.OPTIONS
    await world.run("ask_photo")
    await world.pick()
    world.do("photo_loaded", world.state.draft)
    world.do("use_photo")
    world.do("set_new_name", "Shawarma")
    world.failure = RuntimeError("database")
    await world.prepare()
    assert world.step == vm.STEP_PRODUCT and world.state.notice == vm.EXTRA_FAILED
    world.failure = None
    await world.prepare()
    assert world.step == "" and world.state.preparing and len(world.state.options) == 4


@pytest.mark.parametrize("options", [False, True], ids=["none yet", "with options"])
async def test_a_retry_whose_photo_changed_asks_about_it_again(
    world: _Photos, options: bool
) -> None:
    """The server refuses the image nobody saw: the owner looks at it, and only then it starts."""
    failed = _round("failed", reason=rounds.PROBLEM_OTHER)
    world.options = _options(_proposals() if options else (), failed=failed)
    await world.run("load")
    assert world.step == "" and world.asked == []
    if options:
        world.do("open_ask")
    world.needs, world.failure = vm.Needs(photo=_CUT), rounds.PhotoChanged(_CUT.media_id)
    events = await world.ask()
    assert world.asked_about[-1] == _CUT.media_id  # that one, whatever others there are
    assert world.step == vm.STEP_CHECK and world.state.photo == _CUT and not world.state.ask_open
    assert world.state.photo_error == rounds.PhotoChanged.message and not world.state.preparing
    assert ("pushState" in str(events)) is options
    world.do("other_photo")
    assert world.step == vm.STEP_PICK
    if options:
        world.do("step_addressed", "this load")
        world.do("follow_history", _VISIT)  # «atrás»: the options
        assert world.step == "" and world.state.kind == vm.OPTIONS
        world.do("open_ask")
    else:
        await world.run("load")
    await world.ask()
    world.failure = None
    for address in (_CUT.url, _CUT.cut_url):
        world.do("photo_loaded", address)
    await world.confirm()
    assert world.asked[-1][3] == (_CUT.media_id, _CUT.cut_id) and world.state.preparing


async def test_a_retry_whose_photo_is_gone_asks_for_another(world: _Photos) -> None:
    world.options = _options(failed=_round("failed", reason=rounds.PROBLEM_OTHER))
    await world.run("load")
    world.failure = rounds.PhotoRefused(gone=True)
    await world.ask()
    assert world.step == vm.STEP_PICK and "Elige otra" in world.state.photo_error


@pytest.mark.parametrize("reason", [None, rounds.PROBLEM_PHOTO], ids=["first", "photo failed"])
async def test_a_photo_that_changed_once_saved_never_makes_the_product_twice(
    world: _Photos, reason: str | None
) -> None:
    if reason:
        world.options = _options(failed=_round("failed", reason=reason))
    await world.to_product()
    world.do("set_new_name", "Shawarma mixto")
    world.failure = RuntimeError("database")
    await world.prepare()
    media = world.asked[-1][3][0]
    now = replace(_CUT, media_id=media)  # its cutout was approved in another tab
    world.needs, world.failure = replace(world.needs, photo=now), rounds.PhotoChanged(media)
    await world.prepare()
    assert world.step == vm.STEP_CHECK and world.state.photo == now
    assert world.asked_about[-1] == media and world.state.new_name == ""
    world.failure = None
    for address in (now.url, now.cut_url):
        world.do("photo_loaded", address)
    await world.confirm()
    assert world.asked[-1][3] == (media, now.cut_id) and world.state.preparing
    assert [one[0] for one in world.saved] == ["product", "photo", "shown"]


# --- the page --------------------------------------------------------------------------------


# --- a photo of the Galería --------------------------------------------------------------------


def _choice(origin: str) -> ChoiceVM:
    return ChoiceVM(f"{origin}:{uuid4()}", "image", "k.jpg", "", "", "Foto", spoken="Foto")


class _Gallery:
    """The Galería of the business: one photo of a product and one of the business."""

    def __init__(self, world: _Photos, monkeypatch: pytest.MonkeyPatch) -> None:
        self.product, self.own = _choice("p"), _choice("n")
        self.file: Any = _file().file.getvalue()
        world.needs = vm.Needs(gallery=True)
        found = vm.GalleryPhotos([ProductChoicesVM(_PRODUCT.name, (self.product,))], [self.own])
        monkeypatch.setattr(provider, "gallery", lambda tenant: found, raising=True)
        monkeypatch.setattr(provider, "gallery_photo", self.read)

    def read(self, tenant_id: UUID, media_id: str) -> bytes:
        assert tenant_id == _TENANT and media_id == self.own.token[2:]
        if isinstance(self.file, Exception):
            raise self.file
        return self.file


@pytest.fixture
def gallery(world: _Photos, monkeypatch: pytest.MonkeyPatch) -> _Gallery:
    return _Gallery(world, monkeypatch)


async def test_a_photo_of_the_business_is_looked_at_and_then_gets_its_product(
    world: _Photos, gallery: _Gallery
) -> None:
    await world.run("load")
    assert world.step == vm.STEP_PICK and world.state.has_gallery
    await world.run("open_gallery")
    assert world.state.gallery_open and world.state.gallery_business == [gallery.own]
    await world.run("pick_from_gallery", gallery.own.token)
    assert world.step == vm.STEP_PICKED and not world.state.gallery_open
    assert world.asked == [] and world.saved == []  # nothing is confirmed by choosing it
    world.do("use_photo")
    assert world.step == vm.STEP_PICKED  # not before it was seen
    world.do("photo_loaded", world.state.draft)
    world.do("use_photo")
    world.do("set_new_name", "Shawarma")
    await world.prepare()
    assert [one[0] for one in world.saved] == ["product", "photo", "shown"] and world.asked


async def test_a_photo_of_a_product_is_confirmed_as_a_round_would_use_it(
    world: _Photos, gallery: _Gallery
) -> None:
    await world.run("load")
    await world.run("open_gallery")
    chosen = replace(_CUT, media_id=gallery.product.token[2:])
    world.needs = vm.Needs(photo=chosen, gallery=True)
    await world.run("pick_from_gallery", gallery.product.token)
    assert world.asked_about[-1] == chosen.media_id
    assert world.step == vm.STEP_CHECK and world.state.photo == chosen
    await world.confirm()
    assert world.asked == []  # its two images were not seen yet
    world.do("leave")
    await world.run("load")  # coming back: the same photo
    assert world.kept_photo == chosen.media_id and world.step == vm.STEP_CHECK
    for address in (chosen.url, chosen.cut_url):
        world.do("photo_loaded", address)
    await world.confirm()
    assert world.asked[-1][3] == (chosen.media_id, chosen.cut_id) and world.saved == []


@pytest.mark.parametrize(
    ("file", "said"),
    [
        (_file((500, 900)).file.getvalue(), vm.PHOTO_SMALL),
        (b"not an image", vm.PHOTO_UNREADABLE),
        (LookupError(), vm.GALLERY_PHOTO_GONE),
        (OSError(), vm.GALLERY_PHOTO_FAILED),
    ],
)
async def test_a_photo_of_the_gallery_passes_the_checks_of_an_uploaded_one(
    world: _Photos, gallery: _Gallery, file: Any, said: str
) -> None:
    await world.run("load")
    await world.run("open_gallery")
    gallery.file = file
    await world.run("pick_from_gallery", gallery.own.token)
    assert world.state.gallery_open and world.state.gallery_error == said
    assert world.step == vm.STEP_PICK and list(world.folder.iterdir()) == []
    assert not world.state.busy and not world.state.gallery_busy


async def test_only_what_the_gallery_showed_is_read(world: _Photos, gallery: _Gallery) -> None:
    await world.run("load")
    await world.run("pick_from_gallery", gallery.own.token)  # it was never opened
    await world.run("open_gallery")
    await world.run("pick_from_gallery", f"n:{uuid4()}")
    assert world.step == vm.STEP_PICK and world.state.gallery_open
    await world.run("open_gallery")
    world.needs = vm.Needs(photo=_PHOTO, gallery=True)  # it left the catalogue meanwhile
    await world.run("pick_from_gallery", gallery.product.token)
    assert world.state.gallery_error == vm.GALLERY_PHOTO_GONE and world.step != vm.STEP_PICKED


async def test_a_tap_on_a_panel_of_a_step_already_left_reads_nothing(
    world: _Photos, gallery: _Gallery
) -> None:
    await world.run("load")
    await world.run("open_gallery")
    world.state.photo, world.state.asking = _PHOTO, False  # the catalogue got one meanwhile
    assert world.step == vm.STEP_CHECK
    reads = len(world.asked_about)
    for token in (gallery.own.token, gallery.product.token):
        assert await world.run("pick_from_gallery", token) == []
    assert world.step == vm.STEP_CHECK and world.state.draft == ""
    assert len(world.asked_about) == reads and list(world.folder.iterdir()) == []


async def test_a_photo_read_for_another_business_is_thrown_away(
    world: _Photos, gallery: _Gallery, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.run("load")
    await world.run("open_gallery")

    def read(tenant_id: UUID, media_id: str) -> bytes:
        world.do("leave")
        world.state._tenant = str(uuid4())  # the owner changed business during the reading
        return gallery.file

    monkeypatch.setattr(provider, "gallery_photo", read)
    assert await world.run("pick_from_gallery", gallery.own.token) == []
    assert world.state.draft == "" and list(world.folder.iterdir()) == []


async def test_the_panel_never_opens_on_its_own(world: _Photos, gallery: _Gallery) -> None:
    world.needs = vm.Needs(photo=_PHOTO, gallery=True)
    await world.run("load")

    async def opened() -> None:
        world.do("other_photo")
        world.do("step_addressed", "this load")
        await world.run("open_gallery")
        assert world.state.gallery_open and world.state.gallery_business

    def closed() -> bool:
        state = world.state
        return not state.gallery_open and not state.gallery_business and not state.gallery_busy

    await opened()
    world.do("follow_history", _VISIT)  # «atrás»
    assert world.step == vm.STEP_CHECK and closed()
    await opened()
    world.do("leave")
    assert closed()
    await world.run("load")
    assert closed()
    await opened()
    await world.run("load")  # the tab was closed or loaded again: nobody said goodbye
    assert closed()


def test_the_steps_are_wired_and_say_what_the_owner_reads() -> None:
    component = style_choice_index()
    assert {
        ("on_click", "confirm_photo"),
        ("on_click", "other_photo"),
        ("on_click", "use_photo"),
        ("on_click", "back_to_photo"),
        ("on_click", "prepare_with_product"),
        ("on_click", "ask_photo"),
        ("on_click", "open_gallery"),
        ("on_click", "pick_from_gallery"),
        ("on_load", "photo_loaded"),
        ("on_error", "photo_failed"),
        ("on_change", "set_product_choice"),
    } <= _wired(component)
    page = str(component)
    for said in (vm.CHECK_TITLE, vm.PICK_ZONE, vm.PRODUCT_TITLE, vm.PRICE_HINT, *vm.CHECKS):
        assert said in page or json.dumps(said) in page
    assert json.dumps("Seguir después") in page
