"""The logo → palette wiring of the Brand Kit wizard (§ request 2026-09-16): colours from
an uploaded file and from the scraped profile picture go through ONE path
(`BrandWizardState.apply_logo_colours`), replace each other, and never touch a colour
picked by hand. Offline: `get_state` is answered by plain state instances and the
profile picture comes from a stubbed `avatar_proxy.resolve_avatar` — no network, no
credits."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from PIL import Image, ImageDraw
from qualify_api.creative import brand_prefill

from . import creative_wizard_pages as wiz
from .creative_state import CreativeState
from .creative_wizard_pages import BrandConnectState, BrandWizardState

_TENANT = UUID("a0000000-0000-4000-8000-0000000000c1")
_BRAND = UUID("b0000000-0000-4000-8000-0000000000c1")


def _png(*fills: str) -> bytes:
    image = Image.new("RGB", (100 * len(fills), 100), "white")
    draw = ImageDraw.Draw(image)
    for i, fill in enumerate(fills):
        draw.rectangle((i * 100 + 10, 10, i * 100 + 90, 90), fill=fill)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


class _OwnClaims:
    """Every account is this brand's (the claim is `db`-tested in packages/api)."""

    def claim(self, *_a: Any) -> bool:
        return True

    def release(self, *_a: Any) -> None:
        return None

    def keep_only(self, *_a: Any) -> None:
        return None


class _NoCache:
    """Nothing cached yet, nothing kept."""

    def get(self, *_a: Any) -> None:
        return None

    def put(self, *_a: Any) -> None:
        return None


class _Session:
    """The three states one wizard session touches, wired to answer `get_state`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.creative = CreativeState()
        self.wizard = BrandWizardState()
        self.connect = BrandConnectState()
        self.connect.network = "instagram"
        self.connect.profile_username = "marca.demo"
        self.connect.profile_pic = "https://scontent.cdninstagram.com/pic.jpg"
        self.connect.profile_followers_count = 12_000
        self.connect.profile_pic_is_real = True
        auth = wiz.AuthState()
        auth.session_tenant_id = str(_TENANT)
        by_class: dict[type, Any] = {
            CreativeState: self.creative,
            BrandWizardState: self.wizard,
            BrandConnectState: self.connect,
            wiz.AuthState: auth,
        }

        async def get_state(_self: Any, state_cls: type) -> Any:
            return by_class[state_cls]

        monkeypatch.setattr(BrandWizardState, "get_state", get_state)
        monkeypatch.setattr(BrandConnectState, "get_state", get_state)
        # `analyze` claims the account and reads through the tenant's cache: both are the
        # database, stubbed here — the account is this brand's, nothing is cached yet
        # (`brand_prefill.prefill_brand_kit`, the ports `_prefill_ports` hands it)
        monkeypatch.setattr(wiz, "default_brand_id", lambda _t: _BRAND)
        monkeypatch.setattr(
            wiz,
            "_prefill_ports",
            lambda: brand_prefill.PrefillPorts(claims=_OwnClaims(), cache=_NoCache()),
        )
        monkeypatch.setattr(wiz.growth_provider, "record_profile_read", lambda *_a: 0)
        self.picture: bytes | None = _png("#be123c")
        self.fetches: list[tuple[str, str, str]] = []

        async def resolve_avatar(network: str, handle: str, url: str = "") -> Any:
            self.fetches.append((network, handle, url))
            return None if self.picture is None else (self.picture, "image/png")

        monkeypatch.setattr(wiz.avatar_proxy, "resolve_avatar", resolve_avatar)

    async def answer(self, value: str) -> None:
        self.connect.step = wiz._LOGO_QUESTION_STEP
        await BrandConnectState.answer_has_logo.fn(self.connect, value)


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> _Session:
    return _Session(monkeypatch)


async def test_an_uploaded_logo_adds_its_colours_next_to_the_hand_picked_ones(
    session: _Session,
) -> None:
    session.creative.kit_palette = "#000000"
    await session.wizard.apply_logo_colours(_png("#0f766e", "#f97316"), wiz.LOGO_SOURCE_UPLOAD)
    assert session.creative.kit_palette == "#000000,#0f766e,#f97316"
    assert session.wizard.logo_source == wiz.LOGO_SOURCE_UPLOAD


async def test_removing_the_uploaded_logo_takes_only_its_colours(session: _Session) -> None:
    session.creative.kit_palette = "#000000"
    await session.wizard.apply_logo_colours(_png("#0f766e"), wiz.LOGO_SOURCE_UPLOAD)
    session.wizard.logo_key = "uploads/t/logo/x.png"
    await BrandWizardState.clear_logo.fn(session.wizard)
    assert session.creative.kit_palette == "#000000"
    assert session.wizard.logo_source == "" and session.wizard.logo_colors == []


async def test_removing_an_upload_does_not_touch_profile_colours(session: _Session) -> None:
    await session.wizard.use_logo_colours(["#be123c"], wiz.LOGO_SOURCE_PROFILE)
    await BrandWizardState.clear_logo.fn(session.wizard)
    assert session.creative.kit_palette == "#be123c"


def test_the_brandboard_question_no_longer_offers_the_profile_picture() -> None:
    rendered = str(wiz._connect_step_has_logo())
    assert "Mi foto de perfil es mi logo" not in rendered  # removed 2026-09-29


async def test_the_connect_flow_never_takes_the_profile_picture_as_an_answer(
    session: _Session,
) -> None:
    """m-25195038: only the card on «Tu marca» can make it the logo."""
    await session.answer(wiz.HAS_LOGO_PROFILE)
    assert session.fetches == []
    assert session.wizard.has_logo == "" and session.creative.kit_palette == ""
    assert session.connect.step == wiz._LOGO_QUESTION_STEP


#: The real default avatars live with `logo_palette`'s tests since m-24852195.
_API_FIXTURES = Path(__file__).resolve().parents[1] / "packages" / "api" / "tests" / "fixtures"
DEFAULT_INSTAGRAM = _API_FIXTURES / "instagram_default_avatar.jpg"


async def test_the_picture_check_tells_a_real_picture_from_the_default_one(
    session: _Session,
) -> None:
    check = session.connect._picture_is_real
    url = "https://scontent.cdninstagram.com/pic.jpg"

    assert await check("instagram", "marca.demo", url) is True  # a real picture

    session.picture = DEFAULT_INSTAGRAM.read_bytes()
    assert await check("instagram", "sin.foto", url) is False  # the grey silhouette

    session.picture = None
    assert await check("instagram", "caida", url) is False  # cannot be fetched

    calls = len(session.fetches)
    assert await check("instagram", "sin.url", "") is False  # no picture at all
    assert len(session.fetches) == calls  # and nothing was fetched for it


def test_a_new_profile_read_forgets_the_previous_choice() -> None:
    state = BrandConnectState()
    state.logo_from_profile = True
    state.profile_pic_is_real = True
    BrandConnectState._reset_fields(state)
    assert state.logo_from_profile is False
    assert state.profile_pic_is_real is False


# --------------------------------------------------------------------------------------
# A new read takes back what the previous one's picture put in
# --------------------------------------------------------------------------------------


async def test_a_new_read_takes_back_what_the_previous_picture_put_in(
    session: _Session,
) -> None:
    session.creative.kit_palette = "#000000"
    session.wizard.logo_versions = {"imagotipo": "t/x/photo.jpg", "isotipo": "t/x/own.png"}
    session.wizard.photo_logo_key = "t/x/photo.jpg"
    await session.wizard.use_logo_colours(["#be123c"], wiz.LOGO_SOURCE_PROFILE)
    assert session.creative.kit_palette == "#000000,#be123c"

    await session.connect._forget_profile_picture_logo()
    assert session.creative.kit_palette == "#000000"  # the hand-picked colour stays
    assert session.wizard.logo_versions == {"isotipo": "t/x/own.png"}  # the upload stays
    assert session.wizard.photo_logo_key == session.wizard.logo_source == ""


async def test_forgetting_leaves_an_uploaded_logo_alone(session: _Session) -> None:
    await session.wizard.apply_logo_colours(_png("#1e3a8a"), wiz.LOGO_SOURCE_UPLOAD)
    session.wizard.has_logo = "si"
    await session.connect._forget_profile_picture_logo()
    assert session.wizard.has_logo == "si"
    assert session.wizard.logo_source == wiz.LOGO_SOURCE_UPLOAD
    assert session.creative.kit_palette == "#1e3a8a"


async def test_analyze_detects_a_real_picture_but_no_longer_preanswers_the_question(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = {
        "username": "marca.demo",
        "fullName": "Marca Demo",
        "bio": "",
        "category": "",
        "followers": 12_000,
        "profilePicUrl": "https://scontent.cdninstagram.com/pic.jpg",
    }
    monkeypatch.setattr(
        wiz.scrapecreators_client, "fetch_profile_and_posts", lambda *_a, **_k: profile
    )
    monkeypatch.setattr(
        wiz.discovery_seed,
        "seed_from_profile",
        lambda _profile: wiz.discovery_seed.DiscoverySeed(handle="marca.demo", niches=()),
    )
    state = session.connect
    state.profile_pic_is_real = False
    state.username = "marca.demo"

    async for _ in BrandConnectState.analyze.fn(state):
        pass

    assert state.profile_pic_is_real is True
    assert state.logo_from_profile is False  # no pre-answer since 2026-09-29
    assert session.wizard.has_logo == ""
    assert session.creative.kit_palette == ""  # the picture seeds no colours
    # a brand meets the question unanswered
    state.account_kind = "marca"
    state.step = wiz._IDENTITY_STEP
    BrandConnectState.next_step.fn(state)
    assert state.step == wiz._LOGO_QUESTION_STEP


async def test_analyze_asks_the_question_when_the_picture_is_only_the_default_one(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    session.picture = DEFAULT_INSTAGRAM.read_bytes()
    profile = {
        "username": "marca.demo",
        "followers": 12_000,
        "profilePicUrl": "https://scontent.cdninstagram.com/default.jpg",
    }
    monkeypatch.setattr(
        wiz.scrapecreators_client, "fetch_profile_and_posts", lambda *_a, **_k: profile
    )
    monkeypatch.setattr(
        wiz.discovery_seed,
        "seed_from_profile",
        lambda _profile: wiz.discovery_seed.DiscoverySeed(handle="marca.demo", niches=()),
    )
    state = session.connect
    state.username = "marca.demo"

    async for _ in BrandConnectState.analyze.fn(state):
        pass

    assert state.profile_pic_is_real is False
    assert state.logo_from_profile is False
    assert session.wizard.has_logo == ""
    state.step = wiz._IDENTITY_STEP
    BrandConnectState.next_step.fn(state)
    assert state.step == wiz._LOGO_QUESTION_STEP


async def test_analyze_asks_the_question_when_the_profile_has_no_picture(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = {"username": "marca.demo", "followers": 12_000, "profilePicUrl": ""}
    monkeypatch.setattr(
        wiz.scrapecreators_client, "fetch_profile_and_posts", lambda *_a, **_k: profile
    )
    monkeypatch.setattr(
        wiz.discovery_seed,
        "seed_from_profile",
        lambda _profile: wiz.discovery_seed.DiscoverySeed(handle="marca.demo", niches=()),
    )
    state = session.connect
    state.username = "marca.demo"

    async for _ in BrandConnectState.analyze.fn(state):
        pass

    assert state.logo_from_profile is False
    assert session.fetches == []  # nothing to fetch for a profile without a picture
    state.step = wiz._IDENTITY_STEP
    BrandConnectState.next_step.fn(state)
    assert state.step == wiz._LOGO_QUESTION_STEP


async def _analyze_as(
    session: _Session, monkeypatch: pytest.MonkeyPatch, *, kind: str, picture_url: str
) -> BrandConnectState:
    profile = {"username": "creador.demo", "followers": 12_000, "profilePicUrl": picture_url}
    monkeypatch.setattr(
        wiz.scrapecreators_client, "fetch_profile_and_posts", lambda *_a, **_k: profile
    )
    monkeypatch.setattr(
        wiz.discovery_seed,
        "seed_from_profile",
        lambda _profile: wiz.discovery_seed.DiscoverySeed(handle="creador.demo", niches=()),
    )
    state = session.connect
    state.account_kind = kind
    state.username = "creador.demo"
    async for _ in BrandConnectState.analyze.fn(state):
        pass
    state.step = wiz._IDENTITY_STEP
    BrandConnectState.next_step.fn(state)
    return state


async def test_analyze_does_not_ask_an_influencer_with_a_real_picture(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = await _analyze_as(
        session, monkeypatch, kind="influencer", picture_url="https://cdn.example/real.jpg"
    )
    assert state.logo_from_profile is False
    assert state.step == wiz._CONNECT_CONFIRM_STEP


async def test_analyze_skips_an_influencer_whose_picture_is_the_default_one(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    session.picture = DEFAULT_INSTAGRAM.read_bytes()
    state = await _analyze_as(
        session, monkeypatch, kind="influencer", picture_url="https://cdn.example/default.jpg"
    )
    assert state.logo_from_profile is False
    assert state.step == wiz._CONNECT_CONFIRM_STEP


async def test_analyze_skips_an_influencer_with_no_picture_at_all(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = await _analyze_as(session, monkeypatch, kind="influencer", picture_url="")
    assert state.logo_from_profile is False
    assert state.step == wiz._CONNECT_CONFIRM_STEP


DEFAULT_TIKTOK = _API_FIXTURES / "tiktok_default_avatar.jpg"


async def test_the_picture_check_knows_tiktoks_default_by_its_url_without_downloading(
    session: _Session,
) -> None:
    url = (
        "https://p16-common-sign.tiktokcdn-us.com/musically-maliva-obj/1594805258216454"
        "~tplv-tiktokx-cropcenter:100:100.jpeg?x-signature=y"
    )
    calls = len(session.fetches)
    assert await session.connect._picture_is_real("tiktok", "nuevo.usuario", url) is False
    assert len(session.fetches) == calls  # decided from the URL alone


async def test_the_picture_check_knows_tiktoks_default_by_its_pixels_too(
    session: _Session,
) -> None:
    """A default image served from an object the URL list does not know yet (TikTok
    rotates its CDN objects) is still caught by what it looks like."""
    session.picture = DEFAULT_TIKTOK.read_bytes()
    url = "https://p16-common-sign.tiktokcdn-us.com/some-new-default-object/abc~x.jpeg"
    assert await session.connect._picture_is_real("tiktok", "otro.usuario", url) is False


async def test_analyze_skips_an_influencer_whose_tiktok_picture_is_the_default_one(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    session.connect.network = "tiktok"
    url = "https://p16-common-sign.tiktokcdn-us.com/musically-maliva-obj/1594805258216454~x.jpeg"
    state = await _analyze_as(session, monkeypatch, kind="influencer", picture_url=url)
    assert state.profile_pic_is_real is False
    assert state.logo_from_profile is False
    assert state.step == wiz._CONNECT_CONFIRM_STEP


# -- the logo versions colour the palette (§ fix 2026-10-01) -----------------------------


class _Upload:
    def __init__(self, name: str, data: bytes) -> None:
        self.name = name
        self._data = data

    async def read(self, size: int = -1) -> bytes:
        # like `rx.UploadFile.read`: the stager reads at most one byte past its cap
        return self._data if size < 0 else self._data[:size]


@pytest.fixture
def staged(session: _Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Session:
    """Uploads land in a temp upload dir, under a session with a tenant."""
    monkeypatch.setattr(wiz.rx, "get_upload_dir", lambda: tmp_path)

    class _Auth:
        session_tenant_id = "a0000000-0000-4000-8000-0000000000c1"

    original = BrandWizardState.get_state

    async def get_state(self: Any, state_cls: type) -> Any:
        if state_cls is wiz.AuthState:
            return _Auth()
        return await original(self, state_cls)

    monkeypatch.setattr(BrandWizardState, "get_state", get_state)
    return session


async def test_uploading_a_logo_version_colours_the_palette(staged: _Session) -> None:
    staged.creative.kit_palette = "#000000"  # hand-picked: always stays
    await BrandWizardState.handle_logo_version_upload.fn(
        staged.wizard, [_Upload("iso.png", _png("#0f766e"))], "isotipo"
    )
    assert staged.creative.kit_palette == "#000000,#0f766e"
    # a fuller mark arrives: its colours replace the isotipo's
    await BrandWizardState.handle_logo_version_upload.fn(
        staged.wizard, [_Upload("imago.png", _png("#f97316"))], "imagotipo"
    )
    assert staged.creative.kit_palette == "#000000,#f97316"
    # a lesser one does not take over the palette
    await BrandWizardState.handle_logo_version_upload.fn(
        staged.wizard, [_Upload("logo.png", _png("#7c3aed"))], "isologo"
    )
    assert staged.creative.kit_palette == "#000000,#f97316"


async def test_removing_the_colouring_version_hands_the_palette_to_the_next(
    staged: _Session,
) -> None:
    staged.creative.kit_palette = "#000000"
    await BrandWizardState.handle_logo_version_upload.fn(
        staged.wizard, [_Upload("iso.png", _png("#0f766e"))], "isotipo"
    )
    await BrandWizardState.handle_logo_version_upload.fn(
        staged.wizard, [_Upload("imago.png", _png("#f97316"))], "imagotipo"
    )
    await BrandWizardState.clear_logo_version.fn(staged.wizard, "imagotipo")
    assert staged.creative.kit_palette == "#000000,#0f766e"
    await BrandWizardState.clear_logo_version.fn(staged.wizard, "isotipo")
    assert staged.creative.kit_palette == "#000000"
    assert staged.wizard.logo_colors == []
