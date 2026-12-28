"""m-25195038: the logo proposed from the social profile picture. Nothing is saved as logo
or palette before the owner says yes. Offline: the avatar proxy, the R2 upload and the
editor's save are stubbed."""

from __future__ import annotations

import io
import json
from typing import Any
from uuid import UUID

import pytest
from PIL import Image, ImageDraw
from qualify_api.creative.brand_kit_store import BrandKitDetails

from . import brand_finish
from . import brand_logo_card as card_module
from . import brand_logo_vm as vm
from . import creative_wizard_pages as wiz
from .brand_logo_card import LogoCardState
from .brand_minimal import BrandMinimalState, brand_minimal_index
from .creative_state import CreativeState

_TENANT = UUID("a0000000-0000-4000-8000-0000000000c9")


def _png(side: int) -> bytes:
    image = Image.new("RGB", (side, side), "white")
    ImageDraw.Draw(image).rectangle((side // 8, side // 8, side * 7 // 8, side * 7 // 8), "#be123c")
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


class _World:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        auth = wiz.AuthState()
        auth.session_tenant_id = str(_TENANT)
        self.creative = CreativeState()
        self.wizard = wiz.BrandWizardState()
        self.creative._kit_draft_loaded = self.wizard._assets_loaded = True
        self.connect = wiz.BrandConnectState()
        self.card = LogoCardState()
        self.minimal = BrandMinimalState()
        self.connect.network = "instagram"
        self.connect.username = self.connect.profile_username = "marca.demo"
        self.connect.profile_pic = "https://scontent.cdninstagram.com/pic.jpg"
        self.connect.profile_pic_is_real = True
        self.picture: bytes | None = _png(vm.MIN_LOGO_PHOTO_SIDE)
        self.uploads: list[tuple[str, str]] = []
        self.saves = 0
        self.save_ok = True
        by_class: dict[type, Any] = {
            wiz.AuthState: auth,
            CreativeState: self.creative,
            wiz.BrandWizardState: self.wizard,
            wiz.BrandConnectState: self.connect,
            LogoCardState: self.card,
            BrandMinimalState: self.minimal,
        }

        async def get_state(_self: Any, cls: type) -> Any:
            return by_class[cls]

        for cls in (LogoCardState, wiz.BrandWizardState, BrandMinimalState):
            monkeypatch.setattr(cls, "get_state", get_state)

        async def resolve_avatar(*_a: Any, **kwargs: Any) -> Any:
            assert "refresh" not in kwargs  # never the paid read
            return None if self.picture is None else (self.picture, "image/png")

        async def save_upload_bytes(tenant: UUID, _data: bytes, name: str, *, folder: str) -> str:
            self.uploads.append((name, folder))
            return f"t/{tenant}/uploads/{folder}/{name}"

        async def save_brand_kit(_state: Any) -> bool:
            self.saves += 1
            return self.save_ok

        monkeypatch.setattr(card_module.avatar_proxy, "resolve_avatar", resolve_avatar)
        monkeypatch.setattr(wiz, "save_upload_bytes", save_upload_bytes)
        monkeypatch.setattr(card_module, "save_brand_kit", save_brand_kit)

    def nothing_saved(self) -> bool:
        return (
            self.uploads == []
            and self.saves == 0
            and self.wizard.logo_versions == {}
            and self.wizard.photo_logo_key == ""
            and self.creative.kit_palette in ("", "#000000")
            and not self.connect.logo_from_profile
        )


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    return _World(monkeypatch)


async def test_opening_the_card_saves_nothing(world: _World) -> None:
    await BrandMinimalState.answer_logo.fn(world.minimal, wiz.HAS_LOGO_PROFILE)
    assert world.wizard.has_logo == wiz.HAS_LOGO_PROFILE and world.card.problem == ""
    assert world.nothing_saved()


async def test_yes_saves_the_logo_and_only_the_next_yes_its_colours(world: _World) -> None:
    world.creative.kit_palette = "#000000"
    await LogoCardState.confirm.fn(world.card, False)
    assert world.uploads == [("foto-de-perfil.png", "logo/imagotipo")]
    assert list(world.wizard.logo_versions) == ["imagotipo"]
    assert world.wizard.photo_logo_key and world.connect.logo_from_profile
    assert world.card.colours == ["#be123c"]
    assert world.creative.kit_palette == "#000000"  # shown, not taken yet

    await LogoCardState.use_colours.fn(world.card, False)
    assert world.creative.kit_palette == "#000000,#be123c"  # the hand-picked one stays
    assert world.card.colours == [] and world.saves == 0  # the wizard saves as it walks


async def test_choosing_other_colours_takes_none_from_the_picture(world: _World) -> None:
    await LogoCardState.confirm.fn(world.card, False)
    events = [e async for e in LogoCardState.choose_colours.fn(world.card, False)]
    assert world.creative.kit_palette == "" and world.card.colours == []
    assert "next_step" in str(events[-1])


async def test_another_logo_opens_the_upload_and_forgets_the_picture(world: _World) -> None:
    await LogoCardState.confirm.fn(world.card, False)
    await LogoCardState.use_colours.fn(world.card, False)
    _ = [e async for e in LogoCardState.upload_other.fn(world.card, False)]
    assert world.wizard.has_logo == "si" and world.wizard.logo_versions == {}
    assert world.creative.kit_palette == "" and not world.connect.logo_from_profile
    assert world.card.declined == vm.photo_id("instagram", "marca.demo")
    # not offered again in this session
    world.wizard.has_logo = ""
    await BrandMinimalState.answer_logo.fn(world.minimal, wiz.HAS_LOGO_PROFILE)
    assert world.wizard.has_logo == ""


async def test_saying_no_before_anything_leaves_nothing(world: _World) -> None:
    await BrandMinimalState.answer_logo.fn(world.minimal, wiz.HAS_LOGO_PROFILE)
    _ = [e async for e in LogoCardState.upload_other.fn(world.card, False)]
    assert world.nothing_saved()


@pytest.mark.parametrize("in_editor", [False, True])
async def test_a_small_picture_is_never_taken(world: _World, in_editor: bool) -> None:
    world.picture = _png(vm.MIN_LOGO_PHOTO_SIDE - 1)
    await LogoCardState.confirm.fn(world.card, in_editor)
    assert world.card.problem == vm.PROBLEM_SMALL and world.card.busy is False
    assert world.nothing_saved()


@pytest.mark.parametrize(
    ("handle", "username", "network", "problem"),
    [
        ("", "", "", vm.PROBLEM_NONE),  # no network
        ("", "marca.demo", "instagram", vm.PROBLEM_UNSEEN),  # private or not found
        ("marca.demo", "marca.demo", "facebook", vm.PROBLEM_NONE),  # never Facebook
        ("marca.demo", "marca.demo", "tiktok", ""),
    ],
)
async def test_the_editor_card_says_what_it_can_offer(
    world: _World, handle: str, username: str, network: str, problem: str
) -> None:
    world.connect.network, world.connect.username = network, username
    world.connect.profile_username = handle
    await LogoCardState.check_editor.fn(world.card)
    assert world.card.offered and world.card.problem == problem
    assert world.nothing_saved()


async def test_a_picture_that_cannot_be_had_is_not_offered(world: _World) -> None:
    world.picture = None
    await LogoCardState.confirm.fn(world.card, False)
    assert world.card.problem == vm.PROBLEM_UNSEEN
    assert world.nothing_saved()


async def test_a_brand_with_an_uploaded_logo_gets_no_editor_card(world: _World) -> None:
    world.wizard.logo_versions = {"isotipo": "t/x/own.png"}
    await LogoCardState.check_editor.fn(world.card)
    assert not world.card.offered


async def test_the_editor_saves_after_each_yes(world: _World) -> None:
    await LogoCardState.confirm.fn(world.card, True)
    assert world.saves == 1 and world.creative.kit_palette == ""
    await LogoCardState.use_colours.fn(world.card, True)
    assert world.saves == 2 and world.creative.kit_palette == "#be123c"


def _toasts(result: Any) -> int:
    events = result if isinstance(result, list) else [result]
    words = (vm.DONE_TEXT, json.dumps(vm.DONE_TEXT)[1:-1])
    return sum(any(word in str(event) for word in words) for event in events if event)


@pytest.mark.parametrize("save_ok", [True, False])
async def test_the_editor_says_done_once_and_only_after_a_save(
    world: _World, save_ok: bool
) -> None:
    world.save_ok = save_ok
    assert _toasts(await LogoCardState.confirm.fn(world.card, True)) == 0  # colours follow
    assert _toasts(await LogoCardState.use_colours.fn(world.card, True)) == int(save_ok)


@pytest.mark.parametrize("save_ok", [True, False])
async def test_a_picture_without_colours_says_done_on_the_yes(
    world: _World, monkeypatch: pytest.MonkeyPatch, save_ok: bool
) -> None:
    monkeypatch.setattr(card_module.logo_palette, "extract_palette", lambda _data: [])
    world.save_ok = save_ok
    result = await LogoCardState.confirm.fn(world.card, True)
    assert _toasts(result) == int(save_ok)
    assert ("load_card" in str(result)) is save_ok


async def test_a_failed_save_keeps_the_card_and_can_be_retried(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.save_ok = False
    await LogoCardState.confirm.fn(world.card, True)
    await LogoCardState.use_colours.fn(world.card, True)
    assert world.card.colours == ["#be123c"] and world.wizard.photo_logo_key
    assert "#be123c" not in world.creative.kit_palette and world.wizard.logo_colors == []
    world.save_ok = True
    assert _toasts(await LogoCardState.use_colours.fn(world.card, True)) == 1
    assert world.card.colours == []

    await world.wizard.drop_photo_logo()
    monkeypatch.setattr(card_module.logo_palette, "extract_palette", lambda _data: [])
    world.save_ok = False
    await LogoCardState.confirm.fn(world.card, True)
    assert world.wizard.logo_versions == {} and not world.connect.logo_from_profile


@pytest.mark.parametrize("save_ok", [True, False])
async def test_other_colours_says_done_only_if_the_logo_was_saved(
    world: _World, save_ok: bool
) -> None:
    world.save_ok = save_ok
    await LogoCardState.confirm.fn(world.card, True)
    events = [e async for e in LogoCardState.choose_colours.fn(world.card, True)]
    assert _toasts(events) == int(save_ok)
    assert "open_and_show" in str(events[-1])


async def test_the_card_replaces_the_pages_own_saved_notice(world: _World) -> None:
    world.creative.kit_notice = "Guardado"
    await LogoCardState.confirm.fn(world.card, True)
    assert world.creative.kit_notice == ""


async def test_the_wizard_gives_no_toast(world: _World) -> None:
    assert _toasts(await LogoCardState.confirm.fn(world.card, False)) == 0
    assert _toasts(await LogoCardState.use_colours.fn(world.card, False)) == 0


@pytest.mark.parametrize(
    ("offered", "closed", "missing", "from_photo", "pending", "extras", "card", "section"),
    [
        pytest.param(1, 1, 1, 0, 0, 0, True, False, id="no-logo"),
        pytest.param(1, 0, 1, 0, 0, 0, False, True, id="another-section-open"),
        pytest.param(1, 1, 1, 0, 0, 1, True, True, id="no-logo-with-extras"),
        pytest.param(1, 1, 0, 1, 1, 0, True, False, id="colours-pending"),
        pytest.param(1, 1, 0, 1, 0, 0, False, True, id="colours-decided"),
        pytest.param(1, 1, 0, 0, 0, 0, False, True, id="logo-uploaded"),
        pytest.param(0, 1, 1, 0, 0, 0, False, True, id="not-offered"),
    ],
)
def test_when_the_card_stands_in_for_the_logo_section(
    offered: int,
    closed: int,
    missing: int,
    from_photo: int,
    pending: int,
    extras: int,
    card: bool,
    section: bool,
) -> None:
    shown = vm.editor_card_shown(
        offered=bool(offered),
        closed=bool(closed),
        missing=bool(missing),
        from_photo=bool(from_photo),
        waiting=bool(pending),
    )
    assert shown is card
    assert (not vm.logo_section_hidden(card_shown=shown, no_extras=not extras)) is section


def test_both_pages_carry_the_cards_copy() -> None:
    from .brand_kit_editor import brand_edit_index

    for page in (brand_minimal_index(), brand_edit_index()):
        rendered = str(page)

        def shown(text: str) -> bool:  # the compiled page escapes non-ASCII characters
            return text in rendered or json.dumps(text)[1:-1] in rendered

        for text in (
            vm.YES_LABEL,
            vm.OTHER_LABEL,
            vm.USE_COLOURS_LABEL,
            vm.COLOURS_TEXT,
            vm.DONE_TEXT,
            vm.SMALL_TEXT,
            vm.NO_PICTURE_TEXT,
        ):
            assert shown(text), text


@pytest.mark.parametrize("unread", ["kit", "assets"])
async def test_nothing_is_offered_or_applied_before_the_brand_is_loaded(
    world: _World, unread: str
) -> None:
    """A save from a half-loaded session would delete stored files or blank the kit."""
    if unread == "kit":
        world.creative._kit_draft_loaded = False
    else:
        world.wizard._assets_loaded = False
    await LogoCardState.check_editor.fn(world.card)
    assert not world.card.offered
    await LogoCardState.confirm.fn(world.card, True)
    assert world.wizard.logo_error == vm.NOT_LOADED_TEXT
    world.card.colours = ["#be123c"]
    await LogoCardState.use_colours.fn(world.card, True)
    assert world.nothing_saved() and world.card.busy is False


@pytest.mark.parametrize("slot", ["imagotipo", "isotipo"])
async def test_the_picture_never_replaces_an_uploaded_logo(world: _World, slot: str) -> None:
    world.wizard.logo_versions = {slot: "t/x/own.png"}
    world.wizard.has_logo = "si"
    # «Cambiar mi respuesta» → «Usar mi foto de perfil» → «Sí»
    await BrandMinimalState.answer_logo.fn(world.minimal, wiz.HAS_LOGO_PROFILE)
    assert world.wizard.has_logo == "si"
    await LogoCardState.confirm.fn(world.card, False)
    await BrandMinimalState.answer_logo.fn(world.minimal, "no")
    assert world.wizard.logo_versions == {slot: "t/x/own.png"}
    assert world.uploads == [] and not world.connect.logo_from_profile


async def test_a_stored_logo_read_later_wins_over_the_confirmed_picture(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Alta stages the picture before the brandboard is read."""
    stored = brand_finish.StagedFile(
        kind="logo_version", slot="imagotipo", key="t/x/own.png", name="own.png"
    )

    async def session_ids(_state: Any) -> tuple[UUID, UUID, UUID]:
        return _TENANT, _TENANT, _TENANT

    monkeypatch.setattr(brand_finish, "session_ids", session_ids)
    monkeypatch.setattr(
        brand_finish,
        "load_saved",
        lambda *_a: brand_finish.SavedBrandKit(files=[stored], views={}, details=BrandKitDetails()),
    )
    await LogoCardState.confirm.fn(world.card, False)
    world.wizard.has_logo = wiz.HAS_LOGO_PROFILE
    await wiz.BrandWizardState.load_saved_assets.fn(world.wizard)
    assert world.wizard.logo_versions == {"imagotipo": "t/x/own.png"}
    assert world.wizard.photo_logo_key == "" and world.wizard.has_logo == "si"
    assert not world.connect.logo_from_profile
