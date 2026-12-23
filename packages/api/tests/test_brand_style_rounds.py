"""The rounds of brand styles end to end, offline (m-25042555): who may ask for one, the one
paid call, the checks of each candidate, what a crash leaves and the money. Claude, R2 and the
render are stubs; the validator, the words, the render gate and the compiler are the real ones."""

from __future__ import annotations

import copy
import io
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import numpy as np
import pytest
from PIL import Image
from qualify_creative.adapters.byteplus_ark import VendorBusy
from qualify_creative.brand_system.library import LIBRARY_VERSION, load_library
from qualify_creative.brand_system.proposals import DRAWN_PIECES
from qualify_creative.brand_system.render_gate import PieceLayout, PieceReport, TextLayout
from qualify_creative.pricing import JsonPricingTable
from qualify_creative.render.brand_still import BrandStillJobFailed, BrandStillRefused
from qualify_creative.render.client import RenderServiceError, RenderTimeout

from qualify_api import claude_tools
from qualify_api.creative import brand_style, brand_style_switch
from qualify_api.creative import brand_style_round_ai as ai
from qualify_api.creative import brand_style_rounds as br
from qualify_api.creative import brand_style_samples as samples
from qualify_api.creative.brand_style_fit import FIT_TOOL, NO_OBJECTION
from qualify_api.creative.brand_style_samples import Material, PhotoCut, SamplePhoto
from qualify_api.creative.image_pipeline import style_check
from qualify_api.creative.image_pipeline.style_check import CHECK_TOOL, INVITATION, stated_words
from qualify_api.creative.job_queue import KIND_BRAND_STYLE_ROUND, SEEDREAM_PRO_POOL
from qualify_api.creative.product_sticker_ai import Budget, PriceGuardRefused, SubmissionAborted
from qualify_api.creative.worker import runner
from qualify_api.creative.worker.executor import SUCCEEDED, JobContext, RetryLater

TENANT, BRAND, USER = uuid4(), uuid4(), uuid4()
NOW = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)
LOGO_KEY = f"t/{TENANT}/uploads/logo.png"
FACE = {"family": "Archivo", "weight": 600}

PROPOSAL: dict[str, Any] = {
    "id": "sample-navy",
    "name": "Azul de la casa",
    "style_family": "clásico cálido",
    "rationale": "Un azul profundo que deja ver bien el pan y el precio.",
    "colors": {
        "background": "#0b1f3a",
        "background_alt": "#10294a",
        "surface": "#fff6e0",
        "on_surface": "#0b1f3a",
        "ink": "#ffffff",
        "accent": "#ffd200",
        "on_accent": "#1a1a1a",
        "shadow": "#000000",
        "pop": "#2b5c99",
    },
    "typography": {"display": FACE, "body": FACE, "label": FACE},
    "background": {"variant": "rays"},
    "components": {
        "tag": {"variant": "tilted_block"},
        "headline": {"variant": "two_tone_stacked"},
        "price": {"variant": "flag"},
        "stamp": {"variant": "circle_ring", "ink": "on_surface"},
        "ticker": {"ink": "on_accent"},
        "product_frame": {"variant": "disc"},
        "logo": {"variant": "on_badge", "badge": "surface"},
    },
    "tone": {
        "voice": "Cercano y sencillo, como en el mostrador.",
        "tags": {"product_hero": "Date un gusto", "story": "Ven a probar"},
        "ticker": ["Pide el tuyo", "Mira de cerca"],
    },
    "recipes": {
        "product_hero": "product_hero.side",
        "product_alt": "product_hero.center",
        "story": "story.full_photo",
    },
}


#: Names that only say how a style looks.
LOOKS = ["Azul de noche", "Azul y blanco", "Azul con rayos", "Luna azul", "Cielo oscuro"]


def proposal(n: int, **changes: Any) -> dict[str, Any]:
    made = copy.deepcopy(PROPOSAL)
    made.update(id=f"estilo-{n}", name=LOOKS[(n - 1) % len(LOOKS)])
    for path, value in changes.items():
        node = made
        *parents, last = path.split("__")
        for key in parents:
            node = node[key]
        node[last] = value
    return made


def picture(side: int, *, clear: bool = False) -> bytes:
    pixels = np.zeros((side, side, 4), dtype=np.uint8) + np.array([120, 30, 40, 255], np.uint8)
    if clear:
        pixels[: side // 4, :, 3] = 0
    buffer = io.BytesIO()
    Image.fromarray(pixels, "RGBA").save(buffer, format="PNG")
    return buffer.getvalue()


PHOTO, STILL = picture(1200), picture(64)


def photo(name: str = "Pan de queso", **changes: Any) -> SamplePhoto:
    media = str(uuid4())
    base = SamplePhoto(
        product_id=str(uuid4()),
        media_id=media,
        object_key=f"t/{TENANT}/uploads/catalog/{media}.jpg",
        name=name,
        description="Pan suave relleno de queso costeño.",
        price="$ 5.000 COP",
        currency="COP",
        width=1200,
        height=1200,
    )
    return base.model_copy(update=changes)


class Claude:
    def __init__(self) -> None:
        self.answer: Any = [proposal(n) for n in range(1, 5)]
        self.calls: list[dict[str, Any]] = []
        self.stop_reason = "end_turn"

    @property
    def messages(self) -> Claude:
        return self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.answer, Exception):
            raise self.answer
        text = self.answer
        if not isinstance(text, str):
            text = json.dumps({"proposals": self.answer}, ensure_ascii=False)
        return SimpleNamespace(
            id=f"msg-{len(self.calls)}",
            model="claude-opus-5-5",
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(
                input_tokens=7000,
                output_tokens=10_000,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            ),
        )


class Checker:
    """The two questions to Haiku: every text is one invitation, except the ones in `finds`, and
    suits the business, except the ones in `objects`."""

    def __init__(self) -> None:
        self.finds: set[str] = set()
        #: text -> its objection; None: the answer leaves it out
        self.objects: dict[str, str | None] = {}
        #: what the second question was asked, and what it raises, one each
        self.fits: list[dict[str, Any]] = []
        self.fit_errors: list[BaseException] = []
        self.calls: list[dict[str, str]] = []
        self.requests: list[str] = []
        #: raised by the next calls, one each
        self.errors: list[BaseException] = []
        self.stop_reason = "tool_use"
        #: what each answer says it read
        self.input_tokens = 1000
        #: of each text, only its first word is read
        self.reads_in_part = False
        #: run while the first question is answered
        self.meanwhile: Callable[[], None] = lambda: None

    @property
    def messages(self) -> Checker:
        return self

    def create(self, **kwargs: Any) -> Any:
        content = kwargs["messages"][0]["content"]
        texts = json.loads(content.split("<textos>\n")[1].split("\n</textos>")[0])
        if kwargs["tools"][0]["name"] == FIT_TOOL:
            business = json.loads(content.split("<negocio>\n")[1].split("\n</negocio>")[0])
            self.fits.append({"business": business, "texts": texts})
            if self.fit_errors:
                raise self.fit_errors.pop(0)
            said = {slot: self.objects.get(text, NO_OBJECTION) for slot, text in texts.items()}
            return self._answer(FIT_TOOL, {k: v for k, v in said.items() if v}, output=200)
        self.calls.append(texts)
        self.requests.append(content)
        if self.errors:
            raise self.errors.pop(0)
        phrases = {
            slot: [
                {
                    "frase": text.split()[0] if self.reads_in_part else text,
                    "tipo": "producto" if text in self.finds else INVITATION,
                }
            ]
            for slot, text in texts.items()
        }
        self.meanwhile()
        return self._answer(CHECK_TOOL, phrases, output=600)

    def _answer(self, name: str, given: dict[str, Any], *, output: int) -> Any:
        tool = SimpleNamespace(type="tool_use", name=name, input=given, id="t")
        return SimpleNamespace(
            id=f"chk-{len(self.calls)}-{len(self.fits)}",
            model="claude-haiku-5-5",
            stop_reason=self.stop_reason,
            content=[tool],
            usage=SimpleNamespace(
                input_tokens=self.input_tokens,
                output_tokens=output,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            ),
        )


#: 1,000 x US$0.10 + 600 x US$0.50 a million, and 200 x US$0.50 for the second question
READ_USD = Decimal("0.0004")
CHECK_USD = READ_USD + Decimal("0.0002")
CALL_USD = Decimal("0.228000")


class ApiError(Exception):
    def __init__(self, status: int | None) -> None:
        super().__init__("no")
        if status is not None:
            self.status_code = status


class Objects:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.broken_puts = 0
        self.landed_but_failed = 0

    def open_object(self, tenant_id: UUID, object_key: str) -> io.BytesIO:
        assert object_key.startswith(f"t/{tenant_id}/")
        return io.BytesIO(self.files[object_key])

    def put_media(self, tenant_id: UUID, key: str, f: Any, content_type: str) -> None:
        assert key.startswith(f"t/{tenant_id}/")
        if self.broken_puts:
            self.broken_puts -= 1
            raise OSError("R2 is slow")
        assert key not in self.files, "the bucket lock refuses an overwrite"
        self.files[key] = f.read()
        if self.landed_but_failed:
            self.landed_but_failed -= 1
            raise OSError("timeout after landing")


@dataclass
class Ledger:
    booked: dict[UUID, tuple[Decimal, bool]] = field(default_factory=dict)
    checks: dict[tuple[UUID, int], tuple[Decimal, bool]] = field(default_factory=dict)
    #: how many of the next writes the database refuses
    down: int = 0

    def record(self, one: br.StyleRound, *, cost_usd: Decimal, answer: Any, **_: Any) -> bool:
        if self.down:
            self.down -= 1
            raise OSError("the database is down")
        if one.id in self.booked:
            return False
        self.booked[one.id] = (cost_usd, answer is not None)
        return True

    def hold_check(self, one: br.StyleRound, n: int, **_: Any) -> bool:
        if (one.id, n) in self.checks:
            return False
        self.checks[one.id, n] = (ai.CHECK_CAP_USD, False)
        return True

    def settle_check(self, one: br.StyleRound, n: int, check: Any) -> None:
        assert (one.id, n) in self.checks
        self.checks[one.id, n] = (Decimal(check["cost_usd"]), check["answered"])


def measured(
    piece: str, *, scale: float = 1, price: bool = True, hidden: float | None = None, **title: Any
) -> PieceReport:
    """What the render says of a piece it drew well; `title` changes its headline, `hidden` is
    how much of a cut-out product is not seen."""
    base = {"on_logo": 0, "on_product": 0, "crossed": 0, "px": 90, "box": (80, 600, 500, 200)}
    base["cut"] = 0
    cutout = None if hidden is None else {"box": (80, 600, 500, 500), "hidden": hidden}
    return PieceReport(
        piece=piece,
        price_drawn=price,
        smallest_text_scale=scale,
        format="9:16" if piece in ("product_story", "story") else "4:5",
        layout=PieceLayout(
            logo=(80, 300, 200, 200),
            product=None,
            cutout=cutout,
            photo=None,
            smallest_text_px=32,
            texts=[TextLayout.model_validate({"item": "headline", **base, **title})],
            overlaps=[],
            ornaments=[],
        ),
    )


class Render:
    """Draws everything well; `fail` may raise or change a report."""

    def __init__(self) -> None:
        self.requests: list[Any] = []
        self.fail: Any = lambda request: None

    def __call__(self, request: Any, read_asset: Any) -> Any:
        from qualify_creative.render.brand_still import asset_ids

        for asset in asset_ids(request.document, request.content):
            data, kind = read_asset(asset)
            assert data and kind.startswith("image/")
        self.requests.append(request)
        report = self.fail(request) or measured(request.recipe)
        return SimpleNamespace(piece_report=report, png=STILL)


class World:
    def __init__(self) -> None:
        self.on, self.now, self.render_up, self.styled = True, NOW, True, False
        self.budget: Budget | None = None
        self.material = Material(
            business_name="Panadería El Trigal",
            sector="panadería",
            country="Colombia",
            city="Pereira",
            logo_key=LOGO_KEY,
            palette=("#0B1F3A", "#FFD200"),
            photos=[photo(), photo("Torta de zanahoria", price="")],
            product_names=["Pan de queso", "Torta de zanahoria"],
            owner_words=["Pan suave relleno de queso costeño."],
        )
        self.repo = br.MemoryRoundRepository()
        self.service = br.BrandStyleRounds(
            self.repo,
            read_material=lambda _t, _b: self.material,
            enabled=lambda _t: self.on,
            has_style=lambda _t, _b: self.styled,
            book_dead=lambda one: self.executor.charge_if_paid(one),
            clock=lambda: self.now,
        )
        self.claude, self.objects, self.checker = Claude(), Objects(), Checker()
        self.ledger, self.render = Ledger(), Render()
        self.docs: dict[str, UUID] = {}
        self.saved: list[brand_style.NewStyleVersion] = []
        self.objects.files[LOGO_KEY] = picture(500, clear=True)
        for one in self.material.photos:
            self.objects.files[one.object_key] = PHOTO
        self.stop = threading.Event()
        self.executor = ai.BrandStyleRoundExecutor(
            stop=self.stop,
            repo=self.repo,
            objects=self.objects,
            ledger=self.ledger,
            budget=lambda _t, _b: self.budget,
            claude_client=lambda _key: self.claude,
            check_client=lambda _key: self.checker,
            draw=self.render,
            render_ready=lambda: self.render_up,
            save_version=self.save,
            claude_key=lambda: "test",
            enabled=lambda _t: self.on,
            has_style=lambda _t, _b: self.styled,
            clock=lambda: self.now,
            sleep=lambda _s: None,
        )

    def save(self, *, tenant_id: UUID, brand_id: UUID, version: Any) -> UUID:
        """`brand_style.save_version` with its real checks and an in-memory table."""
        assert (tenant_id, brand_id, version.origin) == (TENANT, BRAND, "ai_proposal")
        sha = brand_style.check_version(version)
        self.saved.append(version)
        if sha not in self.docs:
            self.docs[sha] = uuid4()
            names = (version.doc["name"], version.doc["style_family"])
            self.repo.versions[self.docs[sha]] = (version.round_id, *names)
        return self.docs[sha]

    def ask(self, key: str = "tap-1", *photos: SamplePhoto) -> br.StyleRound:
        """With the photos the owner confirms: all of them unless told."""
        ids = [UUID(p.media_id) for p in photos or self.material.photos]
        return self.service.request_more(
            TENANT, BRAND, request_key=key, user_id=USER, photo_ids=ids
        )

    def more(self, key: str) -> br.StyleRound:
        """A tap that says nothing about the photos."""
        return self.service.request_more(TENANT, BRAND, request_key=key, user_id=USER)

    def add_photo(self, **changes: Any) -> SamplePhoto:
        added = photo("Galletas", **changes)
        self.objects.files[added.object_key] = PHOTO
        self.material = replace(self.material, photos=[*self.material.photos, added])
        return added

    def job(self, round_id: UUID) -> JobContext:
        return JobContext(
            job_id=uuid4(),
            tenant_id=TENANT,
            draft_id=None,
            kind=KIND_BRAND_STYLE_ROUND,
            revision=1,
            position=0,
            vendor_model=SEEDREAM_PRO_POOL,
            lane="immediate",
            vendor_priority=0,
            deadline=None,
            claim_token=1,
            brand_style_round_id=round_id,
        )

    def work(self) -> br.StyleRound:
        """What the runner does with the next job."""
        round_id = self.repo.jobs.pop(0)
        job = self.job(round_id)
        try:
            task = self.executor.submit(job)
        except VendorBusy:
            self.repo.jobs.insert(0, round_id)
            raise
        except Exception:
            self.executor.finish(job, None, "failed")
            raise
        self.draw(job, task)
        return self.repo.rounds[round_id]

    def settle_one(self, job: JobContext, task: str) -> None:
        """The polls of one candidate: its words, then its drawing."""
        self.executor.poll(job, task)
        self.executor.poll(job, task)

    def draw(self, job: JobContext, task: str) -> None:
        while not (poll := self.executor.poll(job, task)).terminal:
            pass
        self.executor.finish(job, task, poll.status)


@pytest.fixture
def world() -> World:
    return World()


# --- the photos the owner confirmed --------------------------------------------------------


def replace_photo(world: World, cut: PhotoCut | None) -> SamplePhoto:
    """The first photo of the business, with this approved cutout from now on."""
    first, *others = world.material.photos
    now = first.model_copy(update={"cut": cut})
    world.material = replace(world.material, photos=[now, *others])
    return now


def _used(one: br.StyleRound) -> list[str]:
    return [p.media_id for p in one.inputs.photos.values()]


def test_the_confirmed_photos_are_the_only_ones_used_and_the_first_is_the_main(
    world: World,
) -> None:
    # it would win every sample if the code chose: a cutout, a price, and the tallest
    cut = PhotoCut(cutout_id=str(uuid4()), object_key=f"t/{TENANT}/cut.png")
    world.add_photo(cut=cut, height=2000)
    bread, cake = world.material.photos[:2]
    one = world.ask("a", cake, bread)
    assert _used(one)[:2] == [cake.media_id, bread.media_id]
    assert set(_used(one)) == {cake.media_id, bread.media_id}
    world.work()
    images = [b for b in world.claude.calls[0]["messages"][0]["content"] if b["type"] == "image"]
    assert len(images) == 3  # the logo and the two confirmed photos


def test_one_confirmed_photo_serves_the_three_samples(world: World) -> None:
    cake = world.material.photos[1]
    assert set(_used(world.ask("a", cake, cake))) == {cake.media_id}


def test_a_retry_with_the_same_key_gives_the_round_and_its_photos(world: World) -> None:
    bread, cake = world.material.photos
    first = world.ask("a", cake)
    world.work()
    assert world.ask("a", cake).id == first.id
    assert world.ask("a", bread).id == first.id and len(world.repo.rounds) == 1
    assert first.inputs.confirmed == [cake.media_id]
    assert first.input_fingerprint != world.ask("b", bread).input_fingerprint


def test_a_photo_that_is_not_an_active_product_of_the_business_is_refused(world: World) -> None:
    with pytest.raises(br.PhotoRefused) as refused:
        world.ask("a", world.material.photos[0], photo("De otro negocio"))
    assert refused.value.gone and "Elige otra" in refused.value.message
    with pytest.raises(br.PhotoRefused) as refused:
        world.ask("a", world.add_photo(width=500))
    assert not refused.value.gone and "pequeña" in refused.value.message
    assert not world.repo.rounds


def test_a_photo_whose_cutout_is_not_the_one_the_owner_saw_is_refused(world: World) -> None:
    one = world.material.photos[0]
    now = one.cut.cutout_id if one.cut else ""

    def tap(key: str, saw: str) -> br.StyleRound:
        return world.service.request_more(
            TENANT,
            BRAND,
            request_key=key,
            user_id=USER,
            photo_ids=[UUID(one.media_id)],
            shown_cuts=[saw],
        )

    with pytest.raises(br.PhotoChanged):
        tap("a", "another one")
    assert world.repo.rounds == {} and world.repo.jobs == []
    assert tap("b", now).inputs.confirmed == [one.media_id]


def test_more_options_keep_the_photos_somebody_looked_at(world: World) -> None:
    cake = world.material.photos[1]
    world.ask("a", cake)
    world.work()
    assert set(_used(world.more("b"))) == {cake.media_id}
    world.work()
    world.material = replace(world.material, photos=world.material.photos[:1])  # it was removed
    # nor is one with an approved cutout: the owner never saw it here
    world.add_photo(cut=PhotoCut(cutout_id=str(uuid4()), object_key=f"t/{TENANT}/c.png"))
    opened = len(world.repo.rounds)
    with pytest.raises(br.PhotoRefused) as refused:
        world.more("c")
    assert refused.value.gone and len(world.repo.rounds) == opened and not world.repo.jobs


@pytest.mark.parametrize("automatic", [False, True])
@pytest.mark.parametrize(("before", "after"), [(None, "new"), ("old", "new"), ("old", None)])
def test_a_retry_never_uses_a_cutout_nobody_saw(
    world: World, automatic: bool, before: str | None, after: str | None
) -> None:
    def cut(name: str | None) -> PhotoCut | None:
        return PhotoCut(cutout_id=name, object_key=f"t/{TENANT}/{name}.png") if name else None

    bread = replace_photo(world, cut(before))
    if automatic:
        world.service.request_automatic(TENANT, BRAND, reviewed_photos=[UUID(bread.media_id)])
    else:
        world.ask("a", bread)
    first = world.repo.jobs.pop()
    world.repo.settle(TENANT, first, status="failed", reason=br.UNCERTAIN, at=NOW)
    replace_photo(world, cut(after))
    with pytest.raises(br.PhotoChanged) as refused:
        world.more("b")
    assert refused.value.photo_id == bread.media_id
    assert list(world.repo.rounds) == [first] and not world.repo.jobs and not world.claude.calls
    replace_photo(world, cut(before))  # as it was looked at
    again = world.more("b")
    assert again.inputs.hero.cut == cut(before) and set(_used(again)) == {bread.media_id}


def test_a_photo_a_round_failed_for_never_starts_another_round(world: World) -> None:
    """The owner confirmed it, but it did not serve: they choose another one."""
    bad, good = world.add_photo(), world.add_photo()
    failed = world.ask("a", bad)
    world.repo.settle(TENANT, failed.id, status="failed", reason=br.PHOTO_TOO_SMALL, at=world.now)
    with pytest.raises(br.MissingMinimum) as refused:
        world.more("b")
    assert refused.value.choose_photo and len(world.repo.rounds) == 1
    again = world.ask("c", good)
    assert again.inputs.confirmed == [good.media_id]


def test_with_no_photo_anybody_looked_at_the_owner_chooses(world: World) -> None:
    world.add_photo(cut=PhotoCut(cutout_id=str(uuid4()), object_key=f"t/{TENANT}/c.png"))
    with pytest.raises(br.MissingMinimum) as refused:
        world.more("a")
    assert refused.value.missing == ("photo",) and refused.value.choose_photo
    assert "que elijas la foto de un producto" in refused.value.message
    assert not world.repo.rounds


def test_more_options_after_the_automatic_round_keep_its_reviewed_photos(world: World) -> None:
    cake = world.material.photos[1]
    world.service.request_automatic(TENANT, BRAND, reviewed_photos=[UUID(cake.media_id)])
    world.work()
    assert set(_used(world.more("b"))) == {cake.media_id}


# --- who may ask --------------------------------------------------------------------------


def test_everything_refuses_with_the_switch_off(world: World) -> None:
    world.on = False
    with pytest.raises(br.StylesOff):
        world.ask()
    with pytest.raises(br.StylesOff):
        world.service.request_automatic(TENANT, BRAND)
    with pytest.raises(br.StylesOff):
        world.service.options(TENANT, BRAND)
    assert not world.repo.rounds


def test_the_default_switch_is_the_one_of_the_epic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(brand_style_switch.BRAND_STYLE_SWITCH_ENV, raising=False)
    with pytest.raises(br.StylesOff):
        br.BrandStyleRounds(br.MemoryRoundRepository()).options(TENANT, BRAND)


@pytest.mark.parametrize(
    ("changes", "missing", "says"),
    [
        ({"logo_key": ""}, ("logo",), "falta: tu logo."),
        ({"photos": []}, ("photo",), "falta: una foto de un producto."),
        ({"logo_key": "", "photos": []}, ("logo", "photo"), "tu logo y una foto de un producto."),
        ({"photos": [photo(width=500, height=2000)]}, ("photo",), "la foto de un producto."),
    ],
)
def test_the_minimum_is_named_and_nothing_is_queued(
    world: World, changes: dict[str, Any], missing: tuple[str, ...], says: str
) -> None:
    world.material = replace(world.material, **changes)
    with pytest.raises(br.MissingMinimum) as refused:
        (world.more if "photos" in changes else world.ask)("tap-1")
    assert refused.value.missing == missing and says in refused.value.message
    assert not world.repo.rounds and not world.claude.calls


def test_the_automatic_round_needs_a_photo_somebody_looked_at(world: World) -> None:
    with pytest.raises(br.MissingMinimum) as refused:
        world.service.request_automatic(TENANT, BRAND)
    assert refused.value.missing == ("photo",) == world.service.missing(TENANT, BRAND)
    seen = [UUID(world.material.photos[1].media_id)]
    assert world.service.missing(TENANT, BRAND, reviewed_photos=seen) == ()
    one = world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
    assert one.trigger == "auto_minimum_data" and one.created_by is None
    assert {p.media_id for p in one.inputs.photos.values()} == {str(seen[0])}
    assert world.service.request_automatic(TENANT, BRAND).id == one.id  # once, whatever changes


def test_a_business_without_any_cutout_gets_its_proposals_with_whole_photos(world: World) -> None:
    assert not any(p.cut for p in world.material.photos)
    world.ask()
    assert len(world.work().accepted) == 4
    text = world.claude.calls[0]["messages"][0]["content"][-1]["text"]
    assert "Las fotos se usan con su fondo" in text and "cutout_glow" not in text
    drawn = [r.content["product"] for r in world.render.requests if r.recipe != "story"]
    assert len(drawn) == 12 and all(p["cutout"] is False for p in drawn)


def test_the_story_s_own_product_brings_its_cutout_and_its_price(world: World) -> None:
    """The third product, whose photo fills the story best, is only drawn there."""

    def cut(name: str) -> PhotoCut:
        return PhotoCut(cutout_id=str(uuid4()), object_key=f"t/{TENANT}/{name}.png")

    wide = photo("Rosca", height=990, price="$ 10.000.000", cut=cut("rosca"))
    world.material = replace(
        world.material, photos=[photo(cut=cut("pan")), photo("Torta", cut=cut("torta")), wide]
    )
    world.objects.files |= {p.object_key: PHOTO for p in world.material.photos}
    clear = picture(1200, clear=True)
    world.objects.files |= {p.cut.object_key: clear for p in world.material.photos if p.cut}
    frame = {"variant": "cutout_glow"}
    world.claude.answer = [proposal(1, components__product_frame=frame)]
    one = world.ask()
    assert (one.inputs.story, one.inputs.hero.name) == (wide, "Pan de queso")
    assert len(world.work().accepted) == 1
    drawn = world.render.requests[2].content["product"]
    assert wide.cut is not None and drawn["photo"] == f"asset://{wide.cut.cutout_id}"
    assert (drawn["cutout"], drawn["price"]["amount"]) == (True, "10.000.000")
    text = world.claude.calls[0]["messages"][0]["content"][-1]["text"]
    assert "El precio más largo de este negocio tiene 10." in text
    assert text.count('"precio": "sí, lo pone el motor"') == 3


def test_an_approved_cutout_counts_as_looked_at(world: World) -> None:
    cut = PhotoCut(cutout_id=str(uuid4()), object_key=f"t/{TENANT}/cut.webp")
    world.material = replace(world.material, photos=[photo(), photo("Torta", cut=cut)])
    assert world.service.request_automatic(TENANT, BRAND).inputs.hero.cut == cut


def test_a_tap_on_a_queued_automatic_round_is_that_round_and_costs_nothing_more(
    world: World,
) -> None:
    seen = [UUID(p.media_id) for p in world.material.photos]
    first = world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
    assert world.repo.nightly == {first.id}
    assert world.ask("tap-1").id == first.id == world.more("tap-2").id
    assert not world.repo.nightly and world.repo.jobs == [first.id]
    assert world.work().status == br.READY
    assert len(world.claude.calls) == 1 == len(world.ledger.booked)
    # the owner still has the two rounds that follow the automatic one
    assert world.service.options(TENANT, BRAND).rounds_left == br.FREE_ROUNDS - 1 == 2


def test_an_automatic_round_that_was_answered_is_never_repeated(world: World) -> None:
    seen = [UUID(p.media_id) for p in world.material.photos]
    first = world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
    world.claude.answer = "Lo siento."
    assert world.work().fail_reason == br.NONE_VALID
    assert world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen).id == first.id
    assert len(world.claude.calls) == 1


def test_an_automatic_round_whose_answer_was_lost_opens_again_once(world: World) -> None:
    seen = [UUID(p.media_id) for p in world.material.photos]
    ids = []
    world.claude.answer = ApiError(None)  # a deploy, a timeout: it may have been billed
    for _ in range(2):
        ids.append(world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen).id)
        with pytest.raises(ApiError):
            world.work()
    assert world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen).id == ids[1]
    assert ids[0] != ids[1] and len(world.claude.calls) == 2
    options = world.service.options(TENANT, BRAND)
    assert options.failed is not None and options.rounds_left == 3 and not options.paused
    assert "Pídelas otra vez" in options.failed.problem_text
    world.claude.answer = [proposal(n) for n in range(1, 5)]
    world.more("the owner asks")
    assert world.work().status == "ready"


def test_an_automatic_round_that_never_paid_opens_again_three_times(world: World) -> None:
    seen = [UUID(p.media_id) for p in world.material.photos]
    ids = set()
    world.claude.answer = ApiError(400)
    for _ in range(3):
        ids.add(world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen).id)
        with pytest.raises(ApiError):
            world.work()
    assert len(ids) == 3
    assert world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen).id in ids
    assert not world.repo.jobs and not world.ledger.booked


def test_an_automatic_round_never_takes_a_photo_that_failed(world: World) -> None:
    """m-25042552: after A could not be used, approving B's cutout draws with B."""
    bad, good = world.material.photos
    first = world.service.request_automatic(TENANT, BRAND, reviewed_photos=[UUID(bad.media_id)])
    world.repo.settle(TENANT, first.id, status=br.FAILED, reason=br.PHOTO_UNREADABLE, at=NOW)
    with pytest.raises(br.MissingMinimum):
        world.service.request_automatic(TENANT, BRAND, reviewed_photos=[UUID(bad.media_id)])
    seen = [UUID(p.media_id) for p in world.material.photos]
    again = world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
    assert {p.media_id for p in again.inputs.photos.values()} == {good.media_id}


@pytest.mark.parametrize("broken", [0, 1], ids=["main", "other"])
def test_a_pair_with_one_bad_photo_does_not_lose_the_good_one(world: World, broken: int) -> None:
    """m-25389259: the record does not say which failed, so the automatic round tries them
    apart, never the same pair, and the owner may pick either."""
    seen = [UUID(p.media_id) for p in world.material.photos]
    bad, good = world.material.photos[broken], world.material.photos[1 - broken]
    world.objects.files[bad.object_key] = b"not an image"
    asked: list[set[str]] = []
    for _ in range(br.AUTOMATIC_TRIES):
        one = world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
        asked.append({p.media_id for p in one.inputs.photos.values()})
        try:
            if world.work().status == br.READY:
                break
        except ValueError:
            assert world.service.failed_photos(TENANT, BRAND) <= {bad.media_id}
    assert asked[0] == {bad.media_id, good.media_id} and asked[-1] == {good.media_id}
    assert len(asked) == len({frozenset(a) for a in asked})
    assert len(world.claude.calls) == 1  # only the round without the bad photo was paid


def test_after_a_pair_failed_the_owner_chooses_and_paid_rounds_stay_bounded(
    world: World,
) -> None:
    seen = [UUID(p.media_id) for p in world.material.photos]
    first = world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
    world.repo.settle(TENANT, first.id, status=br.FAILED, reason=br.PHOTO_UNREADABLE, at=NOW)
    world.repo.jobs.clear()
    assert world.service.failed_photos(TENANT, BRAND) == frozenset()
    with pytest.raises(br.MissingMinimum) as again:
        world.more("same pair")
    assert again.value.choose_photo
    world.claude.answer = ApiError(500)
    paid = 0
    for n in range(br.MAX_PAID_ROUNDS + 3):
        try:
            world.service.request_more(
                TENANT, BRAND, request_key=f"tap-{n}", user_id=None, photo_ids=[seen[n % 2]]
            )
        except br.RoundsPaused:
            continue
        with pytest.raises(ApiError):
            world.work()
        paid = sum(1 for r in world.repo.rounds.values() if r.paid)
    assert paid == br.MAX_PAID_ROUNDS == len(world.claude.calls)


@pytest.mark.parametrize(("count", "broken"), [(n, i) for n in (2, 3, 4, 6) for i in range(n)])
def test_one_bad_photo_never_keeps_the_automatic_round_from_the_good_ones(
    world: World, count: int, broken: int
) -> None:
    """The last photo is the tallest, the one the story takes."""
    world.material = replace(world.material, photos=[])
    for n in range(count):
        world.add_photo(height=1600 if n == count - 1 else 1200)
    photos = world.material.photos
    seen = [UUID(p.media_id) for p in photos]
    bad = photos[broken]
    world.objects.files[bad.object_key] = b"not an image"
    asked: list[set[str]] = []
    for _ in range(br.AUTOMATIC_TRIES):
        one = world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
        asked.append({p.media_id for p in one.inputs.photos.values()})
        try:
            if world.work().status == br.READY:
                break
        except ValueError:
            pass
    assert bad.media_id not in asked[-1]
    assert world.repo.rounds[one.id].status == br.READY and len(world.claude.calls) == 1


def test_after_a_pair_failed_an_unreviewed_third_photo_does_not_stop_the_automatic_round(
    world: World,
) -> None:
    """The only untried photo has no approved cutout and nobody looked at it."""
    pair = [UUID(p.media_id) for p in world.material.photos]
    first = world.service.request_automatic(TENANT, BRAND, reviewed_photos=pair)
    world.repo.settle(TENANT, first.id, status=br.FAILED, reason=br.PHOTO_UNREADABLE, at=NOW)
    world.add_photo()
    again = world.service.request_automatic(TENANT, BRAND, reviewed_photos=pair)
    taken = {p.media_id for p in again.inputs.photos.values()}
    assert len(taken) == 1 and taken <= {str(i) for i in pair}


def test_a_photo_known_to_fail_is_not_taken_again_from_an_earlier_round(world: World) -> None:
    """Not the same photos as the round that failed, but one of them is known to be bad."""
    bad, good = world.material.photos
    for key, photos, reason in (
        ("alone", (bad,), br.PHOTO_UNREADABLE),
        ("both", (bad, good), br.NOT_STARTED),
    ):
        one = world.ask(key, *photos)
        world.repo.settle(TENANT, one.id, status=br.FAILED, reason=reason, at=NOW)
    with pytest.raises(br.MissingMinimum) as again:
        world.more("same")
    assert again.value.choose_photo


def test_a_brand_with_a_style_never_gets_an_automatic_round(world: World) -> None:
    world.styled = True
    seen = [UUID(p.media_id) for p in world.material.photos]
    with pytest.raises(br.AlreadyStyled):
        world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
    assert not world.repo.rounds
    world.ask()  # the owner may still ask
    assert world.work().status == "ready"


def test_an_automatic_round_of_a_brand_that_got_its_style_meanwhile_is_not_paid(
    world: World,
) -> None:
    seen = [UUID(p.media_id) for p in world.material.photos]
    one = world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
    world.styled = True
    with pytest.raises(ai.StyledMeanwhile):
        world.work()
    settled = world.repo.rounds[one.id]
    assert (settled.fail_reason, settled.problem_text) == (br.ALREADY_STYLED, "")
    assert world.service.options(TENANT, BRAND).failed is None
    assert not world.claude.calls and not world.ledger.booked


def test_two_taps_give_one_round(world: World) -> None:
    first = world.ask("tap-1")
    assert world.ask("tap-1").id == first.id == world.ask("tap-2").id
    assert world.repo.jobs == [first.id] and first.problem is None
    world.work()
    assert world.ask("tap-1").id == first.id  # a late retry of the same tap


def test_the_fourth_round_is_refused_and_takes_no_creation(world: World) -> None:
    for n in range(3):
        world.claude.answer = [proposal(10 * n + i) for i in range(1, 5)]
        world.ask(f"tap-{n}")
        assert world.work().status == "ready"
        assert world.service.options(TENANT, BRAND).rounds_left == 2 - n
    with pytest.raises(br.NoRoundsLeft):
        world.ask("tap-4")
    assert not world.service.options(TENANT, BRAND).paused
    assert len(world.service.options(TENANT, BRAND).proposals) == 12


def test_a_brand_whose_rounds_are_paid_for_nothing_stops(world: World) -> None:
    world.claude.answer = "Lo siento."
    for n in range(br.MAX_PAID_ROUNDS):
        assert not world.service.options(TENANT, BRAND).paused
        world.ask(f"tap-{n}")
        assert world.work().fail_reason == br.NONE_VALID
    with pytest.raises(br.RoundsPaused):
        world.ask("one-more")
    options = world.service.options(TENANT, BRAND)
    assert (options.rounds_left, options.paused) == (0, True)


def test_a_brand_without_a_monthly_cap_has_one_for_life(world: World) -> None:
    """Every kind of paid round there is, each one lost at its quote."""
    assert world.budget is None  # no row in `creative_engine_config`
    seen = [UUID(p.media_id) for p in world.material.photos]
    world.claude.answer = ApiError(None)
    for n in range(20):
        try:
            world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
            if not world.repo.jobs:
                world.ask(f"tap-{n}")
        except br.RoundsPaused:
            break
        with pytest.raises(ApiError):
            world.work()
    assert len(world.claude.calls) == br.MAX_PAID_ROUNDS == 5
    spent = sum(cost for cost, _ in world.ledger.booked.values())
    assert spent <= 5 * br.round_cap_usd() == Decimal("2.50")


def test_the_budget_must_hold_the_checks_too(world: World) -> None:
    world.ask("a")
    world.work()
    call = next(iter(world.repo.rounds.values())).quoted_usd
    worst = call + 4 * ai.CHECK_CAP_USD
    world.budget = Budget(remaining_usd=worst - Decimal("0.000001"))
    short = world.ask("b")
    with pytest.raises(PriceGuardRefused):
        world.work()
    assert world.repo.rounds[short.id].fail_reason == br.BUDGET_CAP and len(world.claude.calls) == 1
    world.budget = Budget(remaining_usd=worst)
    world.claude.answer = [proposal(n) for n in range(5, 9)]
    world.ask("c")
    assert world.work().status == "ready"


def test_a_round_that_reserves_its_whole_cap_still_starts(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With enough input the call is quoted at all the checks leave: US$0.46 + US$0.04."""
    cap, build = br.round_cap_usd(), ai.round_messages
    left = cap - 4 * ai.CHECK_CAP_USD

    def heavy(*args: Any, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        messages, _ = build(*args, **kwargs)
        sizes = (12_000_000 + 750 * more for more in range(5))
        return messages, next(n for n in sizes if ai.quote(messages, n, left).quote_usd == left)

    monkeypatch.setattr(ai, "round_messages", heavy)
    world.budget = Budget(remaining_usd=cap - Decimal("0.000001"))
    short = world.ask("a")
    with pytest.raises(PriceGuardRefused):
        world.work()
    assert world.repo.rounds[short.id].fail_reason == br.BUDGET_CAP and not world.claude.calls
    world.budget = Budget(remaining_usd=cap)
    world.ask("b")
    done = world.work()
    assert (done.status, len(done.accepted)) == ("ready", 4)
    assert done.quoted_usd + 4 * ai.CHECK_CAP_USD == cap == Decimal("0.50")
    assert world.claude.calls[0]["max_tokens"] < ai.MAX_OUTPUT_TOKENS


# --- the call -----------------------------------------------------------------------------


def test_a_round_is_one_metered_call_and_four_stored_styles(world: World) -> None:
    claude_consumption: list[claude_tools.ClaudeConsumption] = []
    claude_tools.configure_consumption_sink(claude_consumption.append)
    asked = world.ask()
    done = world.work()
    assert (done.status, done.fail_reason, len(done.accepted)) == ("ready", None, 4)
    (call,) = world.claude.calls
    assert call["model"] == "claude-opus-5-5" and call["output_config"] == {"effort": "high"}
    kinds = [b["type"] for b in call["messages"][0]["content"]]
    assert kinds == ["image", "image", "image", "text"]  # the logo and each photo once
    booked, *checks = claude_consumption
    assert [c.attribution.feature for c in checks] == [ai.CHECK_FEATURE] * 8  # two each
    assert booked.attribution.tenant_id == TENANT and booked.attribution.brand_id == BRAND
    assert booked.attribution.feature == ai.FEATURE
    # 7,000 x US$4 + 10,000 x US$20 a million
    assert world.ledger.booked == {asked.id: (Decimal("0.228000"), True)}
    assert done.cost_usd == CALL_USD + 4 * CHECK_USD and done.cost_usd < done.quoted_usd
    assert done.quoted_usd + 4 * ai.CHECK_CAP_USD <= br.round_cap_usd() == Decimal("0.50")
    assert set(world.ledger.checks.values()) == {(CHECK_USD, True)}
    options = world.service.options(TENANT, BRAND)
    assert [p.n for p in options.proposals] == [1, 2, 3, 4] and options.preparing is None
    for shown in options.proposals:
        assert set(shown.samples) == {"product_hero", "product_alt", "product_story", "story"}
        assert all(key in world.objects.files for key in shown.samples.values())


def test_the_request_carries_the_business_and_not_its_facts_as_new(world: World) -> None:
    world.ask()
    world.work()
    text = world.claude.calls[0]["messages"][0]["content"][-1]["text"]
    assert "Panadería El Trigal" in text and "sí, lo pone el motor" in text
    assert "5.000" not in text  # the price is never the model's to write


def test_a_second_round_knows_what_was_shown(world: World) -> None:
    world.material = replace(world.material, seen=[{"nombre": "Azul de la casa"}])
    world.ask()
    world.work()
    assert "Azul de la casa" in world.claude.calls[0]["messages"][0]["content"][-1]["text"]


def test_the_quote_never_passes_the_cap() -> None:
    message = [{"role": "user", "content": [{"type": "text", "text": "a" * 20_000}]}]
    call = ai.quote(message, 3_000_000, Decimal("0.50"))
    assert ai.MIN_OUTPUT_TOKENS <= call.max_tokens < ai.MAX_OUTPUT_TOKENS
    assert Decimal("0.4999") < call.quote_usd <= Decimal("0.50")
    with pytest.raises(PriceGuardRefused):
        ai.quote(message, 3_000_000, Decimal("0.30"))


def test_the_code_and_the_table_have_the_same_prices() -> None:
    table = JsonPricingTable(br.ROUND_PRICING_VERSION)
    per_in, per_out = claude_tools.PRICES[br.ROUND_MODEL_ID]
    assert float(table.unit_price(model_id=br.ROUND_MODEL_ID, unit="per_mtok_in")) == per_in
    assert float(table.unit_price(model_id=br.ROUND_MODEL_ID, unit="per_mtok_out")) == per_out


def test_the_switch_and_the_budget_are_asked_again_before_paying(world: World) -> None:
    world.ask("a")
    world.on = False
    with pytest.raises(ai.SwitchedOff):
        world.work()
    world.on, world.budget = True, Budget(remaining_usd=Decimal("0.10"))
    world.ask("b")
    with pytest.raises(PriceGuardRefused):
        world.work()
    assert [r.fail_reason for r in world.repo.rounds.values()] == ["switched_off", "budget_cap"]
    off, capped = world.repo.rounds.values()
    assert (off.problem, capped.problem) == (br.PROBLEM_OTHER, br.PROBLEM_CAP)
    assert "minutos" not in capped.problem_text and "Escríbenos" in capped.problem_text
    assert not world.claude.calls and not world.ledger.booked


@pytest.mark.parametrize(
    ("which", "data", "reason"),
    [
        ("logo", b"not an image", br.LOGO_UNREADABLE),
        ("logo", None, br.LOGO_UNREADABLE),
        ("photo", b"not an image", br.PHOTO_UNREADABLE),
        ("photo", None, br.PHOTO_UNREADABLE),
        ("photo", picture(400), br.PHOTO_TOO_SMALL),
    ],
)
def test_a_file_that_cannot_be_used_costs_nothing(
    world: World, which: str, data: bytes | None, reason: str
) -> None:
    key = LOGO_KEY if which == "logo" else world.material.photos[0].object_key
    if data is None:
        del world.objects.files[key]
    else:
        world.objects.files[key] = data
    one = world.ask()
    with pytest.raises(ValueError, match=reason):
        world.work()
    failed = world.service.options(TENANT, BRAND).failed
    assert failed is not None and (failed.id, failed.fail_reason) == (one.id, reason)
    assert failed.problem == which and failed.problem_text != br._TRY_AGAIN
    assert not world.claude.calls and not world.ledger.booked


@pytest.mark.parametrize("status", [429, 529])
def test_a_busy_service_waits_and_then_gives_up_for_free(world: World, status: int) -> None:
    one = world.ask()
    world.claude.answer = ApiError(status)
    with pytest.raises(VendorBusy):
        world.work()
    assert world.repo.rounds[one.id].status == "pending" and not world.ledger.booked
    world.now += ai.BUSY_WINDOW
    with pytest.raises(ApiError):
        world.work()
    assert world.repo.rounds[one.id].fail_reason == br.VENDOR_BUSY
    assert not world.ledger.booked


def test_nothing_is_paid_while_the_render_is_down(world: World) -> None:
    one = world.ask()
    world.render_up = False
    with pytest.raises(VendorBusy):
        world.work()
    world.now += ai.BUSY_WINDOW
    with pytest.raises(ValueError, match=br.RENDER_DOWN):
        world.work()
    assert world.repo.rounds[one.id].fail_reason == br.RENDER_DOWN
    assert not world.claude.calls and not world.ledger.booked


def test_the_production_check_of_the_render_never_raises() -> None:
    assert ai._render_ready("http://127.0.0.1:9")() is False


def test_a_refused_request_is_free_and_a_lost_answer_is_booked(world: World) -> None:
    world.ask("a")
    world.claude.answer = ApiError(400)
    with pytest.raises(ApiError):
        world.work()
    assert not world.ledger.booked
    lost = world.ask("b")
    world.claude.answer = ApiError(None)  # a timeout: it may have been billed
    with pytest.raises(ApiError):
        world.work()
    after = world.repo.rounds[lost.id]
    assert (after.status, after.fail_reason) == ("failed", br.UNCERTAIN)
    assert world.ledger.booked == {lost.id: (after.quoted_usd, False)}


def test_a_server_error_may_have_been_billed(world: World) -> None:
    assert not any(ai._nothing_created(ApiError(status)) for status in (None, 500, 502, 503, 504))
    assert all(ai._nothing_created(ApiError(status)) for status in (400, 413, 429, 529))
    one = world.ask()
    world.claude.answer = ApiError(500)
    with pytest.raises(ApiError):
        world.work()
    after = world.repo.rounds[one.id]
    assert after.fail_reason == br.UNCERTAIN and after.cost_usd == after.quoted_usd > 0
    assert world.ledger.booked == {one.id: (after.quoted_usd, False)}


@pytest.mark.parametrize(
    ("make", "seconds"),
    [(ai._claude, ai.CALL_TIMEOUT_SECONDS), (ai._check_claude, ai.CHECK_TIMEOUT_SECONDS)],
)
def test_the_sdk_never_tries_again_by_itself(make: Any, seconds: float) -> None:
    client = make("test-key")
    assert client.max_retries == 0 and client.timeout == seconds


# --- a crash ------------------------------------------------------------------------------


@pytest.mark.parametrize("where", ["ledger", "round"])
def test_a_database_error_after_paying_never_loses_the_answer(world: World, where: str) -> None:
    one = world.ask()
    job = world.job(one.id)
    noted = world.repo.note_paid
    if where == "ledger":
        world.ledger.down = 1
    else:
        world.repo.note_paid = lambda *_a, **_k: 1 / 0  # type: ignore[method-assign]
    with pytest.raises(RetryLater):  # the runner leaves the job claimed for the next claim
        world.executor.submit(job)
    world.repo.note_paid = noted  # type: ignore[method-assign]
    assert world.repo.rounds[one.id].is_open
    world.draw(job, world.executor.submit(job))
    done = world.repo.rounds[one.id]
    assert done.status == "ready" and len(done.accepted) == 4 and len(world.claude.calls) == 1
    assert world.ledger.booked == {one.id: (CALL_USD, True)}
    assert done.cost_usd == CALL_USD + 4 * CHECK_USD


def test_a_database_that_never_comes_back_still_books_the_paid_call(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    world.ledger.down = 2
    with pytest.raises(RetryLater):
        world.executor.submit(job)
    with pytest.raises(OSError):  # the runner's last try: it leaves the job for another claim
        world.executor.finish(job, None, "failed")
    assert world.repo.rounds[one.id].is_open
    world.executor.finish(job, None, "failed")
    after = world.repo.rounds[one.id]
    assert (after.fail_reason, after.cost_usd) == (br.UNCERTAIN, CALL_USD)
    assert world.ledger.booked == {one.id: (CALL_USD, True)}


def test_an_answer_that_cannot_be_read_is_booked_at_its_quote(world: World) -> None:
    one = world.ask()
    world.claude.create = lambda **_k: SimpleNamespace(  # type: ignore[method-assign]
        id="m", model="m", stop_reason="end_turn", content=[], usage=None
    )
    with pytest.raises(AttributeError):
        world.work()
    after = world.repo.rounds[one.id]
    assert after.fail_reason == br.UNCERTAIN and after.cost_usd == after.quoted_usd
    assert world.ledger.booked == {one.id: (after.quoted_usd, False)}


def test_a_job_cancelled_after_its_answer_was_stored_keeps_it_and_books_its_cost(
    world: World,
) -> None:
    one = world.ask()
    world.ledger.down = 1
    with pytest.raises(RetryLater):  # back in the queue, with the answer stored
        world.executor.submit(world.job(one.id))
    world.repo.over.add(one.id)
    failed = world.service.options(TENANT, BRAND).failed
    assert failed is not None and (failed.fail_reason, failed.cost_usd) == (br.UNCERTAIN, CALL_USD)
    assert failed.raw_response_key in world.objects.files
    assert world.ledger.booked == {one.id: (CALL_USD, True)}


def test_a_dead_round_is_booked_by_the_production_executor(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai, "production_round_executor", lambda: world.executor)
    service = br.BrandStyleRounds(world.repo, enabled=lambda _t: True, clock=lambda: world.now)
    one = world.ask()
    world.repo.start_request(TENANT, one.id, at=world.now, quoted_usd=Decimal("0.44"))
    world.repo.over.add(one.id)
    assert service.options(TENANT, BRAND).failed is not None
    assert world.ledger.booked == {one.id: (Decimal("0.44"), False)}


@pytest.mark.parametrize("where", ["ledger", "answer", "round"])
def test_an_error_while_booking_never_breaks_the_screen(
    world: World, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    one = world.ask()
    world.repo.start_request(TENANT, one.id, at=world.now, quoted_usd=Decimal("0.44"))
    world.repo.over.add(one.id)
    with monkeypatch.context() as broken:
        if where == "ledger":
            world.ledger.down = 1
        elif where == "answer":
            broken.setattr(world.objects, "open_object", lambda *_a: 1 / 0)
        else:
            broken.setattr(world.repo, "settle", lambda *_a, **_k: 1 / 0)
        options = world.service.options(TENANT, BRAND)
        assert options.preparing is not None and options.failed is None
    assert world.ledger.booked == ({one.id: (Decimal("0.44"), False)} if where == "round" else {})
    after = world.service.options(TENANT, BRAND)  # the next reading closes it, booked once
    assert after.preparing is None and after.failed is not None
    assert after.failed.cost_usd == Decimal("0.44")
    assert world.ledger.booked == {one.id: (Decimal("0.44"), False)}


@pytest.mark.parametrize("paid", [False, True])
def test_a_job_that_is_over_releases_its_round(world: World, paid: bool) -> None:
    one = world.ask()
    if paid:
        world.repo.start_request(TENANT, one.id, at=world.now, quoted_usd=Decimal("0.44"))
    assert world.service.options(TENANT, BRAND).preparing is not None
    world.repo.over.add(one.id)  # cancelled, or the worker could not settle it
    options = world.service.options(TENANT, BRAND)
    assert options.preparing is None and options.failed is not None and options.rounds_left == 3
    assert options.failed.fail_reason == (br.UNCERTAIN if paid else br.NOT_STARTED)
    assert world.ledger.booked == ({one.id: (Decimal("0.44"), False)} if paid else {})
    assert options.failed.cost_usd == (Decimal("0.44") if paid else 0)
    assert world.ask("again").id != one.id


def test_a_released_round_keeps_the_styles_it_already_has(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    world.settle_one(job, world.executor.submit(job))
    world.repo.over.add(one.id)
    options = world.service.options(TENANT, BRAND)
    assert len(options.proposals) == 1 and options.failed is None and options.rounds_left == 2
    assert world.ledger.booked == {one.id: (CALL_USD, True)}


def test_a_crash_after_the_answer_was_kept_does_not_pay_again(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    world.settle_one(job, task)  # one candidate settled, then the worker dies
    assert world.executor.submit(job) == task  # claimed again before its task was written
    world.draw(job, task)
    done = world.repo.rounds[one.id]
    assert len(world.claude.calls) == 1 and len(done.accepted) == 4
    assert len(world.checker.calls) == 4 and done.cost_usd == CALL_USD + 4 * CHECK_USD
    assert len(world.render.requests) == 16  # nothing drawn twice
    assert len(world.ledger.booked) == 1


def test_a_crash_with_no_answer_kept_is_booked_and_never_asked_again(world: World) -> None:
    one = world.ask()
    world.repo.start_request(TENANT, one.id, at=world.now, quoted_usd=Decimal("0.44"))
    with pytest.raises(VendorBusy):  # another worker may still be waiting for it
        world.executor.submit(world.job(one.id))
    world.now += ai.CALL_WINDOW
    with pytest.raises(SubmissionAborted):
        world.work()
    after = world.repo.rounds[one.id]
    assert (after.status, after.fail_reason) == ("failed", br.UNCERTAIN)
    assert world.ledger.booked == {one.id: (Decimal("0.44"), False)}
    assert not world.claude.calls


def test_a_crash_between_storing_a_version_and_noting_it(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    noted, world.repo.note_accepted = world.repo.note_accepted, lambda *_a: 1 / 0
    with pytest.raises(ZeroDivisionError):
        world.settle_one(job, task)
    world.repo.note_accepted = noted
    world.draw(job, task)
    assert len(world.repo.rounds[one.id].accepted) == 4 == len(world.docs)


def test_r2_is_tried_again_and_never_written_over(world: World) -> None:
    world.ask("a")
    world.objects.broken_puts, world.objects.landed_but_failed = 2, 1
    assert world.work().status == "ready"
    world.objects.broken_puts = 3
    lost = world.ask("b")
    with pytest.raises(OSError):
        world.work()
    after = world.repo.rounds[lost.id]
    assert after.fail_reason == br.UNCERTAIN and after.cost_usd == CALL_USD
    assert world.ledger.booked[lost.id] == (CALL_USD, True)


# --- what the words claim -----------------------------------------------------------------


def drawn_words(world: World, n: int) -> list[str]:
    """Every phrase of the candidate `n` that a sample received or its recipe carries."""
    out: list[str | None] = []
    for request in world.render.requests:
        if request.style_version_id.endswith(f":{n}"):
            recipe = request.document["recipes"][request.recipe]
            items = [item for block in recipe["blocks"] for item in block.get("items") or []]
            out += [item.get("text") for item in items]
            piece = request.content.get("product") or request.content["story"]
            out += [piece["kicker"], *(request.content.get("ticker") or piece.get("ticker") or [])]
    return [text for text in out if text]


@pytest.mark.parametrize(
    "changes",
    [
        {"tone__ticker": ["Todo es fruta", "Pide el tuyo", "Mira de cerca"]},
        {"tone__tags__story": "Apto para celíacos"},
        {"tone__ticker": ["Compra uno, lleva otro", "Pide el tuyo", "Mira de cerca"]},
        {"tone__tags__product_hero": "Bien crujientes"},
    ],
)
def test_a_claim_the_owner_did_not_make_is_removed_and_the_candidate_stays(
    world: World, changes: dict[str, Any]
) -> None:
    ((path, value),) = changes.items()
    words = value if isinstance(value, str) else value[0]
    world.claude.answer = [proposal(1), proposal(2, **changes), proposal(3), proposal(4)]
    world.checker.finds = {words}
    world.ask()
    done = world.work()
    assert [a.n for a in done.accepted] == [1, 2, 3, 4] and not done.discarded
    assert done.cost_usd == CALL_USD + 4 * CHECK_USD and len(world.claude.calls) == 1
    kept = json.dumps(world.saved[1].doc, ensure_ascii=False)
    assert words not in kept and words not in drawn_words(world, 2) and drawn_words(world, 2)
    if path == "tone__ticker":
        assert world.saved[1].doc["tone"]["ticker"] == ["Pide el tuyo", "Mira de cerca"]


def test_what_the_owner_did_say_is_drawn(world: World) -> None:
    proven = "Relleno de queso costeño"  # the owner wrote it
    world.claude.answer = [proposal(1, tone__ticker=[proven, "Pide el tuyo"])]
    world.checker.finds = {proven}
    world.ask()
    world.work()
    assert world.saved[0].doc["tone"]["ticker"] == [proven, "Pide el tuyo"]


def test_a_ribbon_left_with_one_phrase_is_not_drawn(world: World) -> None:
    world.claude.answer = [proposal(1, tone__ticker=["Todo es fruta", "Pide el tuyo"])]
    world.checker.finds = {"Todo es fruta"}
    world.ask()
    assert world.work().status == "ready"
    doc = world.saved[0].doc
    assert doc["tone"]["ticker"] == []
    assert doc["components"]["ticker"] == PROPOSAL["components"]["ticker"]  # for later pieces
    assert "Pide el tuyo" not in drawn_words(world, 1)


def test_a_candidate_with_no_text_left_is_drawn_and_pays_no_check(world: World) -> None:
    world.claude.answer = [proposal(1, name="Quince mil", tone__tags={}, tone__ticker=[])]
    world.ask()
    done = world.work()
    assert done.status == "ready" and not world.checker.calls and not world.ledger.checks
    assert done.cost_usd == CALL_USD and drawn_words(world, 1) == []


@pytest.mark.parametrize("tags", [None, {"product_hero": "", "story": None}, {"combo": "Hola"}])
def test_no_tag_is_a_valid_answer_however_it_is_written(world: World, tags: Any) -> None:
    world.claude.answer = [proposal(1, tone__tags=tags, tone__ticker=None)]
    world.ask()
    assert world.work().status == "ready"
    tone = world.saved[0].doc["tone"]
    assert (tone["tags"], tone["ticker"]) == ({}, [])


def test_a_tag_its_recipe_does_not_hold_is_removed(world: World) -> None:
    wide = {"family": "Unbounded", "weight": 900, "uppercase": True, "letter_spacing_em": 0.2}
    tag = "Mmmmmmmmmmmmmmmmmmmmmmmmm"
    world.claude.answer = [proposal(1, typography__label=wide, tone__tags__product_hero=tag)]
    world.ask()
    done = world.work()
    assert done.status == "ready" and "product_hero" not in world.saved[0].doc["tone"]["tags"]


BAD_NAMES = ["Lleva dos paga uno", "Quince mil", "Rojo Corona", "Apto para celíacos"]


def names_of(world: World) -> list[str]:
    return [version.doc["name"] for version in world.saved]


@pytest.mark.parametrize("found", [True, False])
def test_a_name_that_fails_is_changed_and_the_style_stays(world: World, found: bool) -> None:
    world.claude.answer = [proposal(n, name=name) for n, name in enumerate(BAD_NAMES, 1)]
    world.checker.finds = set(BAD_NAMES) if found else set()  # whatever the check calls it
    world.ask()
    done = world.work()
    assert [a.n for a in done.accepted] == [1, 2, 3, 4] and not done.discarded
    # taken from the proposal, and four alike are still called four different things
    assert names_of(world) == [
        "Noche azul",
        "Azul moderno",
        "Azul con rayos",
        "Azul oscuro y amarillo",
    ]
    assert done.cost_usd == CALL_USD + 4 * CHECK_USD and len(world.claude.calls) == 1


def test_a_name_nobody_could_check_is_changed(world: World) -> None:
    world.claude.answer = [proposal(1, name="Azul y blanco")]
    world.checker.errors = [ApiError(500)]
    world.ask()
    assert world.work().status == "ready"
    assert names_of(world) == ["Noche azul"]


NOT_NAMES = [None, "", "Un nombre mucho más largo de lo que cabe aquí", "Pan de queso", "El Trigal"]


@pytest.mark.parametrize("name", NOT_NAMES)  # the owner's own words are not a style's name either
def test_a_name_that_is_not_one_is_changed(world: World, name: str | None) -> None:
    world.claude.answer = [proposal(1, name=name)]
    world.ask()
    assert world.work().status == "ready" and names_of(world) == ["Noche azul"]


def test_two_styles_of_a_round_are_never_called_the_same(world: World) -> None:
    world.material = replace(world.material, seen=[{"nombre": "Azul moderno"}])
    names = ["Noche azul", "noche azul", "Azul oscuro y amarillo", "Quince mil"]
    world.claude.answer = [proposal(n, name=name) for n, name in enumerate(names, 1)]
    world.ask()
    world.work()
    assert names_of(world) == [
        "Noche azul",
        "Azul oscuro con rayos",  # not the name of the first one, nor one already shown
        "Azul oscuro y amarillo",
        "Azul oscuro y amarillo con rayos",
    ]


def test_a_retry_gives_the_same_name(world: World) -> None:
    world.claude.answer = [proposal(n, name="Quince mil") for n in (1, 2)]
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    world.settle_one(job, task)
    first = names_of(world)
    world.repo.rounds[one.id] = replace(world.repo.rounds[one.id], accepted=())
    world.draw(job, task)  # again from the first one
    assert names_of(world)[1:] == [*first, "Azul moderno"]


@pytest.mark.parametrize("seen", [True, False])
@pytest.mark.parametrize("said", ["Pan hecho a mano cada mañana.", "Pan de cada mañana."])
def test_only_the_owners_words_prove_a_fact_whatever_the_check_calls_it(
    world: World, seen: bool, said: str
) -> None:
    world.material = replace(world.material, owner_words=[said])
    world.checker.finds = {"Hecho a mano"} if seen else set()  # or an invitation, by mistake
    world.claude.answer = [proposal(1, tone__tags__story="Hecho a mano")]
    world.ask()
    world.work()
    assert ("Hecho a mano" in drawn_words(world, 1)) is ("hecho a mano" in said)


def test_nothing_claude_wrote_is_ever_proof(world: World) -> None:
    world.material = replace(world.material, seen=[{"nombre": "Todo es fruta"}])
    world.claude.answer = [proposal(1, tone__tags__story="Todo es fruta")]
    world.checker.finds = {"Todo es fruta"}  # as in a style the business was shown
    facts = ai.known_facts(world.ask().inputs)
    world.work()
    assert "Todo es fruta" not in drawn_words(world, 1)
    assert facts == {
        "negocio": "Panadería El Trigal",
        "a_que_se_dedica": "panadería",
        "lugar": ["Pereira", "Colombia"],
        "productos": ["Pan de queso", "Torta de zanahoria"],
        "lo_que_escribio_el_dueno": world.material.owner_words,
    }


def test_the_check_reads_the_name_and_every_drawn_phrase_but_not_the_data(world: World) -> None:
    world.ask()
    world.work()
    assert world.checker.calls[0] == {
        "etiqueta_product_hero": "Date un gusto",
        "etiqueta_story": "Ven a probar",
        "cinta_1": "Pide el tuyo",
        "cinta_2": "Mira de cerca",
        "nombre": "Azul de noche",
    }
    assert not any(words in world.checker.requests[0] for words in ("costeño", "Trigal"))


def _out_of_place(world: World, sector: str, owner_words: list[str], text: str) -> None:
    world.material = replace(world.material, sector=sector, owner_words=owner_words)
    tags = {"product_hero": text, "story": text}
    world.claude.answer = [proposal(1, tone__tags=tags, tone__ticker=[text, "Pide el tuyo"])]


OUT_OF_PLACE = [
    ("Bolsos y mochilas", ["Ideal para llevar tus cosas"], "Para tu almuerzo", "no_encaja"),
    ("Tortas y postres", ["Tortas para llevar"], "Tu almuerzo para llevar", "no_encaja"),
    ("Té para sanar", [], "Tu té mientras sanas", "salud"),
    ("Ferretería: tornillos y pinturas", [], "Para la merienda", "no_encaja"),
    ("Barbería", [], "Para la caída del cabello", "salud"),
    ("Mueblería", [], "Madera maciza", "dato"),  # the first question took it for an invitation
]


@pytest.mark.parametrize(("sector", "owner_words", "text", "objection"), OUT_OF_PLACE)
def test_an_objection_of_who_knows_the_trade_is_final(
    world: World, sector: str, owner_words: list[str], text: str, objection: str
) -> None:
    """The first question, which is not told whose they are, calls each of them an invitation."""
    _out_of_place(world, sector, owner_words, text)
    world.checker.objects = {text: objection}
    world.ask()
    assert world.work().status == "ready"
    assert text not in json.dumps(world.saved[0].doc, ensure_ascii=False)
    assert text not in drawn_words(world, 1)
    asked = world.checker.fits[0]
    assert text in asked["texts"].values() and asked["business"]["a_que_se_dedica"] == sector


@pytest.mark.parametrize(
    ("sector", "owner_words", "text"),
    [
        ("Restaurante de comida casera", ["Todo para llevar"], "Tu almuerzo para llevar"),
        ("Té y galletas", [], "Tu té para la merienda"),
        ("Panadería", [], "Para la merienda"),
    ],
)
@pytest.mark.parametrize("answered", [True, False])
def test_an_ordinary_moment_needs_its_answer(
    world: World, sector: str, owner_words: list[str], text: str, answered: bool
) -> None:
    _out_of_place(world, sector, owner_words, text)
    if not answered:
        world.checker.objects = {text: None}
    world.ask()
    assert world.work().status == "ready"
    assert (text in drawn_words(world, 1)) is answered


@pytest.mark.parametrize("error", [ApiError(500), TimeoutError()])
def test_without_the_second_question_no_phrase_stays(world: World, error: Exception) -> None:
    world.claude.answer = [proposal(1)]
    world.checker.fit_errors = [error]
    one = world.ask()
    assert world.work().status == "ready" and drawn_words(world, 1) == []
    spent, _ = world.ledger.checks[one.id, 1]
    assert READ_USD < spent <= ai.CHECK_CAP_USD and len(world.checker.fits) == 1


def test_with_the_cap_spent_the_second_question_is_not_asked(world: World) -> None:
    world.claude.answer = [proposal(1)]
    world.checker.input_tokens = int(ai.CHECK_CAP_USD * 10_000_000)  # the first one takes it all
    one = world.ask()
    assert world.work().status == "ready" and drawn_words(world, 1) == []
    assert len(world.checker.calls) == 1 and world.checker.fits == []
    assert world.ledger.checks[one.id, 1][0] >= ai.CHECK_CAP_USD


def test_a_phrase_read_in_part_does_not_pass_and_is_not_asked_again(world: World) -> None:
    world.claude.answer = [proposal(1)]
    world.checker.reads_in_part = True
    world.ask()
    assert world.work().status == "ready"
    drawn = [text for text in drawn_words(world, 1) if text != "Pan de queso"]
    asked = [text for fit in world.checker.fits for text in fit["texts"].values()]
    # all that reaches it was read whole: what was left out of each says nothing
    assert not any(stated_words(" ".join(text.split()[1:])) for text in [*asked, *drawn])
    assert len(world.checker.calls) == 1


def test_a_worker_told_to_stop_does_not_start_the_second_question(world: World) -> None:
    world.claude.answer = [proposal(1)]
    world.checker.meanwhile = world.stop.set
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    world.executor.poll(job, task)
    assert len(world.checker.calls) == 1 and world.checker.fits == []


def test_a_name_that_says_how_it_looks_is_never_a_reason(world: World) -> None:
    names = ["Rojo y blanco", "Sol amarillo", "Noche morada", "Blanco con lunares"]
    world.claude.answer = [proposal(n, name=name) for n, name in enumerate(names, 1)]
    world.checker.finds = set(names)
    world.ask()
    assert [a.n for a in world.work().accepted] == [1, 2, 3, 4] and names_of(world) == names


@pytest.mark.parametrize(
    ("text", "sector"),
    [
        ("Un detalle para alguien", "Floristería"),
        ("Para la reunión de la tarde", "Ropa"),
        ("Hora de jugar", "Mascotas"),
        ("Tu próximo corte", "Barbería"),
        ("Para mirar lejos", "Óptica"),
    ],
)
@pytest.mark.parametrize("second", ["", "no_encaja", None])
def test_both_questions_must_agree_whatever_the_trade(
    world: World, text: str, sector: str, second: str | None
) -> None:
    """No list of ours has these words: the phrase stays when the two agree, and only then."""
    _out_of_place(world, sector, [], text)
    if second != "":
        world.checker.objects = {text: second}
    world.ask()
    assert world.work().status == "ready"
    assert (text in drawn_words(world, 1)) is (second == "")


def test_what_only_seems_a_promise_is_not_drawn(world: World) -> None:
    words = "Siempre contigo"  # an invitation for the check
    world.claude.answer = [proposal(1, tone__tags__story=words)]
    world.ask()
    assert world.work().status == "ready" and words not in drawn_words(world, 1)


LONG_NAME = (
    "Arepa de maíz pelado con queso costeño, chicharrón, aguacate, hogao de la casa, tajadas de "
    "plátano maduro y huevo"
)


@pytest.mark.parametrize("changes", [{"price": "$ 125.000.000 COP"}, {"name": LONG_NAME}])
def test_a_recipe_that_cannot_hold_the_products_name_or_price_gives_way_to_one_that_does(
    world: World, changes: dict[str, Any]
) -> None:
    world.material = replace(world.material, photos=[photo(**changes), photo("Torta", price="")])
    world.objects.files |= {p.object_key: PHOTO for p in world.material.photos}
    world.claude.answer = [proposal(1, recipes__product_hero="product_hero.side")]
    world.ask()
    assert world.work().status == "ready"
    assert world.saved[0].doc["recipes"]["product_hero"] != "product_hero.side"


def test_a_price_no_recipe_holds_drops_the_candidate_before_the_check(world: World) -> None:
    price = "$ 125.000.000.000.000.000.000 COP"
    world.material = replace(world.material, photos=[photo(price=price)])
    world.objects.files[world.material.photos[0].object_key] = PHOTO
    world.ask()
    done = world.work()
    assert done.status == "failed" and not world.checker.calls and not world.render.requests
    assert done.discarded[0].reasons[0].startswith("fit: product_hero: product.price has")


NO_RECIPE_HOLDS = "Arepa de maíz pelado con queso costeño, " * 6


def test_a_product_whose_name_no_recipe_holds_is_left_out_of_the_samples(world: World) -> None:
    long = photo(NO_RECIPE_HOLDS)  # the main one, and the story's
    world.material = replace(world.material, photos=[long, photo("Torta", price="")])
    world.objects.files |= {p.object_key: PHOTO for p in world.material.photos}
    world.ask()
    assert len(world.work().accepted) == 4
    hero, alt, story = (r.content for r in world.render.requests[:3])
    assert [hero["product"]["title"], alt["product"]["title"]] == ["Torta", "Torta"]
    assert story["product"]["title"] == "Torta" and long.media_id not in str([hero, alt, story])
    assert "price" not in hero["product"]  # the other product has none, and none is missed
    assert hero["product"]["kicker"] == story["product"]["kicker"] == ""  # it was the first one's


def test_a_business_with_only_that_product_gets_samples_without_its_name(world: World) -> None:
    world.material = replace(world.material, photos=[photo(NO_RECIPE_HOLDS)])
    world.objects.files |= {p.object_key: PHOTO for p in world.material.photos}
    world.ask()
    assert len(world.work().accepted) == 4
    hero, _, story = (r.content for r in world.render.requests[:3])
    assert hero["product"]["title"] == story["product"]["title"] == ""
    assert hero["product"]["price"]["amount"] == "5.000"


def test_a_name_that_fits_is_drawn_whole_whatever_the_estimate_of_its_line(world: World) -> None:
    name = "Leche de inicio para bebés prematuros solo con receta"
    world.material = replace(world.material, photos=[photo(name), photo("Torta", price="")])
    world.objects.files |= {p.object_key: PHOTO for p in world.material.photos}
    world.claude.answer = [proposal(1, recipes__product_hero="product_hero.center")]
    world.ask()
    assert len(world.work().accepted) == 1
    drawn = world.render.requests[0].content["product"]["title"]
    assert drawn.replace("|", " ") == name


@pytest.mark.parametrize(
    "description",
    [
        "Envío gratis a toda la ciudad de Pereira. Aplica para compras de más de $ 80.000 en la "
        "semana, de lunes a jueves y sin otras promociones.",
        "Apto para celíacos, siempre que lo pidas aparte y nos avises el día anterior para "
        "hornearlo solo, porque en el local usamos harina de trigo.",
    ],
)
def test_a_description_that_does_not_fit_is_left_out_with_its_condition(
    world: World, description: str
) -> None:
    long = photo("Pan de queso", description=description)
    world.material = replace(world.material, photos=[long, photo("Torta", price="")])
    world.objects.files |= {p.object_key: PHOTO for p in world.material.photos}
    world.ask()
    assert len(world.work().accepted) == 4
    drawn = [r.content["product"] for r in world.render.requests if r.recipe == "product_hero"]
    assert [p["description"] for p in drawn] == [""] * 4


@pytest.mark.parametrize(("price", "refused"), [("$ 5.000 COP", False), ("$ 10.000.000", True)])
def test_the_request_says_which_recipes_hold_the_business_s_longest_price(
    world: World, price: str, refused: bool
) -> None:
    photos = [photo(price="$ 900"), photo("Torta", price=price)]
    world.material = replace(world.material, photos=photos)
    world.objects.files |= {p.object_key: PHOTO for p in photos}
    world.ask()
    world.work()
    text = str(world.claude.calls[0]["messages"][0]["content"][-1]["text"])
    amount = price.split()[1]
    assert f"El precio más largo de este negocio tiene {len(amount)}." in text
    assert ("No uses product_hero.side en" in text) is refused
    assert amount not in text  # only its length: the model is told no price


@pytest.mark.parametrize(
    ("error", "cost"), [(None, READ_USD), (ApiError(500), None), (ApiError(400), Decimal(0))]
)
def test_phrases_nobody_could_check_are_not_drawn_nor_asked_again(
    world: World, error: Exception | None, cost: Decimal | None
) -> None:
    world.claude.answer = [proposal(1)]
    if error is None:
        world.checker.stop_reason = "max_tokens"  # answered, and incomplete
    else:
        world.checker.errors = [error]
    one = world.ask()
    done = world.work()
    assert done.status == "ready" and drawn_words(world, 1) == []
    assert len(world.checker.calls) == 1  # never asked for twice
    spent, answered = world.ledger.checks[one.id, 1]
    assert answered is (error is None)
    assert spent == cost if cost is not None else 0 < spent <= ai.CHECK_CAP_USD
    assert done.cost_usd == CALL_USD + spent


def test_a_busy_check_is_asked_for_again_and_costs_nothing_meanwhile(world: World) -> None:
    world.claude.answer = [proposal(1)]
    world.checker.errors = [ApiError(529), ApiError(429)]
    one = world.ask()
    assert world.work().status == "ready" and len(world.checker.calls) == 3
    assert world.ledger.checks == {(one.id, 1): (CHECK_USD, True)}


def test_a_check_cut_in_the_middle_is_never_asked_for_again(world: World) -> None:
    world.claude.answer = [proposal(1), proposal(2)]
    world.checker.errors = [KeyboardInterrupt()]  # the worker dies waiting for it
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    with pytest.raises(KeyboardInterrupt):
        world.executor.poll(job, task)
    world.draw(job, task)
    done = world.repo.rounds[one.id]
    assert [a.n for a in done.accepted] == [1, 2] and len(world.checker.calls) == 2
    assert drawn_words(world, 1) == [] and drawn_words(world, 2)
    assert world.ledger.checks[one.id, 1] == (ai.CHECK_CAP_USD, False)


def test_the_checks_fit_under_the_guard_whatever_the_owner_wrote(world: World) -> None:
    world.material = replace(
        world.material,
        owner_words=["ñ" * samples._DESCRIPTION_MAX] * samples._WORDS_MAX,
        product_names=[f"{n:03}" + "ñ" * (samples._NAME_MAX - 3) for n in range(200)],
    )
    one = world.ask()
    assert world.work().status == "ready"
    assert len(world.checker.calls) == 4 and world.ledger.checks[one.id, 1][1]


# --- the candidates -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"colors__ink": "#0b1f3a"}, "contrast"),
        ({"recipes__story": "story.inventada"}, "recipe"),
        ({"components__product_frame": {"variant": "cutout_glow"}}, "cutout"),
        ({"typography__display": {"family": "Anton", "weight": 400}}, "digits"),
    ],
)
def test_a_bad_candidate_is_dropped_with_its_reason(
    world: World, changes: dict[str, Any], why: str
) -> None:
    world.claude.answer = [proposal(1), proposal(2, **changes), proposal(3), proposal(4)]
    world.ask()
    done = world.work()
    assert done.status == "ready" and [a.n for a in done.accepted] == [1, 3, 4]
    (dropped,) = done.discarded
    assert dropped.n == 2 and why in " ".join(dropped.reasons)


@pytest.mark.parametrize(
    "phrase",
    ["Cien por ciento fruta", "Hecho a mano", "Solo trigo", "Con domicilio", "Panadería El Trigal"]
    + ["Desde $5.000", "Una frase demasiado larga para la cinta"],
)
def test_a_phrase_that_breaks_our_rules_is_removed_without_asking(
    world: World, phrase: str
) -> None:
    ribbon = ["Pide el tuyo", phrase, "Mira de cerca"]
    world.claude.answer = [proposal(1, tone__ticker=ribbon, tone__tags__story=phrase)]
    world.ask()
    assert world.work().status == "ready"
    tone = world.saved[0].doc["tone"]
    assert tone["ticker"] == ["Pide el tuyo", "Mira de cerca"] and "story" not in tone["tags"]
    assert phrase not in world.checker.calls[0].values()


TAGS = {
    "product_hero": "Date un gusto",
    "product_alt": "Pide la tuya",
    "story": "Ven a probar",
}


@pytest.mark.parametrize(
    ("hero", "alt", "drawn"),
    [
        ("center", "side", {"product_alt"}),  # its story has no tag either
        ("side", "center", {"product_hero", "story"}),
        ("side", "title_top", set(TAGS)),
    ],
)
def test_a_tag_no_sample_draws_is_neither_checked_nor_kept(
    world: World, hero: str, alt: str, drawn: set[str]
) -> None:
    recipes = {
        "recipes__product_hero": f"product_hero.{hero}",
        "recipes__product_alt": f"product_hero.{alt}",
    }
    world.claude.answer = [proposal(1, tone__tags=TAGS, **recipes)]
    world.ask()
    assert world.work().status == "ready"
    kept = {piece: TAGS[piece] for piece in drawn}
    assert world.saved[0].doc["tone"]["tags"] == kept
    (asked,) = world.checker.calls
    assert {k: v for k, v in asked.items() if k.startswith("etiqueta_")} == {
        f"etiqueta_{piece}": text for piece, text in kept.items()
    }


def test_the_tag_of_a_product_another_one_stands_in_for_is_not_checked(world: World) -> None:
    long = photo(LONG_NAME * 2)
    world.material = replace(world.material, photos=[long, photo("Torta", price="")])
    world.objects.files |= {p.object_key: PHOTO for p in world.material.photos}
    world.claude.answer = [proposal(1, tone__tags={"product_hero": "Date un gusto"})]
    world.ask()
    assert world.work().status == "ready"
    assert world.render.requests[0].content["product"]["title"] == "Torta"
    assert world.saved[0].doc["tone"]["tags"] == {}
    assert "etiqueta_product_hero" not in world.checker.calls[0]


def test_a_ribbon_the_style_does_not_draw_is_not_checked(world: World) -> None:
    world.claude.answer = [proposal(1, components__ticker__enabled=False)]
    world.ask()
    assert world.work().status == "ready"
    assert world.saved[0].doc["tone"]["ticker"] == []
    assert not any(slot.startswith("cinta_") for slot in world.checker.calls[0])


def test_the_longest_check_fits_whole_under_its_cap() -> None:
    """Its reasoning is billed as output: `CHECK_MAX_TOKENS` holds both, never lowered."""
    slots = ["nombre", *(f"etiqueta_{p}" for p in TAGS), "cinta_1", "cinta_2", "cinta_3"]
    texts = json.dumps(dict.fromkeys(slots, "ñ" * 32), ensure_ascii=False)
    asked = [{"role": "user", "content": texts + "x" * 200}]
    tokens, _ = claude_tools.turn_input_ceiling(
        style_check.SYSTEM, asked, [style_check._tool(slots)], None
    )
    model, most = style_check.CHECK_MODEL.model_id, style_check.CHECK_MAX_TOKENS
    worst = claude_tools.worst_turn_usd(model, tokens, most)
    assert worst is not None and worst < Decimal("0.002") < ai.CHECK_CAP_USD


def test_the_pieces_of_a_candidate_are_drawn_before_the_lease_ends() -> None:
    assert len(DRAWN_PIECES) * ai.STILL_TIMEOUT_SECONDS < runner.LEASE.total_seconds() - 30


# --- the composition ----------------------------------------------------------------------


def compositions(world: World) -> list[tuple[str, str, str]]:
    order = ("product_hero", "product_alt", "story")
    return [tuple(v.doc["recipes"][piece] for piece in order) for v in world.saved]  # type: ignore[misc]


def test_four_alike_become_four_different_compositions(world: World) -> None:
    world.ask()  # the four answers chose the very same recipes
    assert len(world.work().accepted) == 4
    made = compositions(world)
    heroes = [hero for hero, _, _ in made]
    assert made[0] == ("product_hero.side", "product_hero.center", "story.full_photo")
    assert len(set(heroes[:3])) == 3 and len({(h, a) for h, a, _ in made}) == 4
    assert all(hero != alt for hero, alt, _ in made)


def test_a_round_that_is_already_varied_keeps_what_it_chose(world: World) -> None:
    chosen = [
        ("side", "center", "full_photo"),
        ("title_top", "side", "half_photo"),
        ("center", "title_top", "framed_photo"),
        ("side", "title_top", "half_photo"),
    ]
    world.claude.answer = [
        proposal(
            n,
            recipes__product_hero=f"product_hero.{hero}",
            recipes__product_alt=f"product_hero.{alt}",
            recipes__story=f"story.{story}",
        )
        for n, (hero, alt, story) in enumerate(chosen, 1)
    ]
    world.ask()
    world.work()
    assert [tuple(r.split(".")[1] for r in made) for made in compositions(world)] == chosen


def test_the_fourth_repeats_the_composition_of_the_one_it_looks_least_like(world: World) -> None:
    script = {**FACE, "family": "Pacifico", "weight": 400, "uppercase": False}
    first = proposal(1, typography__display=script)
    other = proposal(4, typography__display=script, recipes__product_hero="product_hero.side")
    world.claude.answer = [first, proposal(2), proposal(3), other]
    world.ask()
    assert len(world.work().accepted) == 4
    heroes = [hero for hero, _, _ in compositions(world)]
    assert heroes[0] == "product_hero.side" != heroes[3]  # though it asked for the same one


def test_a_dropped_proposal_takes_no_composition(world: World) -> None:
    world.claude.answer = [proposal(1, colors__ink="#0b1f3a"), proposal(2)]
    world.ask()
    assert [a.n for a in world.work().accepted] == [2]
    assert compositions(world)[0][0] == "product_hero.side"


def test_the_third_sample_is_the_story_of_a_product_with_its_price_and_its_tag(
    world: World,
) -> None:
    world.claude.answer = [proposal(1, recipes__product_hero="product_hero.title_top")]
    world.ask()
    world.work()
    hero, _, story, _ = world.render.requests
    assert (story.recipe, set(story.content)) == ("product_story", {"brand", "ticker", "product"})
    drawn = story.content["product"]
    assert drawn["title"].replace("|", " ") == "Pan de queso" and drawn["price"]["code"] == "COP"
    assert (drawn["kicker"], hero.content["product"]["kicker"]) == ("Ven a probar", "Date un gusto")
    boxes = [
        next(b["box"] for b in r["blocks"] if b["type"] == "product")
        for r in (story.document["recipes"]["product_story"], *_stories("title_top"))
    ]
    assert boxes[0] == boxes[1]  # the layout that comes with the recipe of the first piece
    assert world.saved[0].render.priced["product_story"] is True


def _stories(family: str) -> list[dict[str, Any]]:
    found = load_library(LIBRARY_VERSION).companions
    return [c.recipe for c in found if c.id == f"product_story.{family}"]


def test_a_price_the_story_lost_drops_the_candidate(world: World) -> None:
    def lost(request: Any) -> PieceReport | None:
        return measured("product_story", price=False) if request.recipe == "product_story" else None

    world.render.fail = lost
    world.ask()
    done = world.work()
    assert not done.accepted
    assert done.discarded[0].reasons == ("render: product_story: the price was not drawn",)


def test_the_story_led_by_a_photo_is_drawn_before_the_style_is_kept(world: World) -> None:
    """The owner is not shown it, so nobody else would see that it cannot be read."""
    world.claude.answer = [proposal(1), proposal(2, recipes__story="story.half_photo")]

    def crossed(request: Any) -> PieceReport | None:
        second = request.style_version_id.endswith(":2") and request.recipe == "story"
        return measured("story", crossed=0.5, on_product=0.5) if second else None

    world.render.fail = crossed
    world.ask()
    done = world.work()
    assert [a.n for a in done.accepted] == [1]
    assert done.discarded[0].reasons[0].startswith("render: story: ")
    drawn = next(r for r in world.render.requests if r.recipe == "story")
    story, inputs = drawn.content["story"], world.repo.rounds[done.id].inputs
    assert story["photo"] == f"asset://{inputs.story.media_id}"
    assert (story["kicker"], story["place"]) == ("Ven a probar", "Pereira")
    assert story["title"].replace("|", " ") == inputs.story.name
    assert story["ticker"] == proposal(1)["tone"]["ticker"] and "price" not in story


def test_a_place_the_story_cannot_hold_is_left_out(world: World) -> None:
    world.material = replace(world.material, city="Villa" + "w" * 40)
    world.ask()
    assert len(world.work().accepted) == 4
    drawn = [r.content["story"] for r in world.render.requests if r.recipe == "story"]
    assert len(drawn) == 4 and all(story["place"] == "" and story["title"] for story in drawn)


def test_the_request_knows_when_the_photo_takes_the_place_of_the_texts(world: World) -> None:
    world.ask()
    world.work()
    world.material = replace(world.material, photos=[photo(price="", description="")])
    world.objects.files |= {p.object_key: PHOTO for p in world.material.photos}
    world.claude.answer = [proposal(n) for n in range(5, 9)]
    world.ask("bare")
    world.work()
    said, bare = (c["messages"][0]["content"][-1]["text"] for c in world.claude.calls)
    assert "product_hero.side, 864x701" in said and "product_hero.side, 950x1075" in bare


def test_a_style_is_not_kept_with_a_piece_nobody_drew(world: World) -> None:
    world.ask()
    world.work()
    version = world.saved[0]
    assert brand_style.check_version(version)

    def drawn(pieces: set[str], **changes: Any) -> brand_style.NewStyleVersion:
        priced = {p: version.render.priced.get(p, False) for p in pieces}
        reports = [measured(p) for p in pieces]
        gate = replace(version.render, priced=priced, reports=reports)
        return replace(version, render=gate, **changes)

    def refusal(pieces: set[str]) -> list[str]:
        with pytest.raises(brand_style.StyleRefused) as refused:
            brand_style.check_version(drawn(pieces))
        return refused.value.reasons

    shown = {"product_hero", "product_alt", "product_story"}
    assert refusal(shown) == ["render: story: not drawn"]
    assert refusal({*shown, "story"} - {"product_alt"}) == ["render: product_alt: not drawn"]
    assert refusal({*shown, "story", "combo"}) == ["render: combo: not a piece of this document"]
    # the library adds this one, so the document does not name it: only the generator must draw it
    chosen = {"product_hero", "product_alt", "story"}
    assert refusal(chosen) == ["render: product_story: not drawn"]
    assert brand_style.check_version(drawn(chosen, origin="adjustment"))


def test_a_name_only_one_family_holds_everywhere_is_drawn_whole_in_that_one(world: World) -> None:
    """The story has the family of the first piece, so its name may ask for another one."""
    name = "Arepa de maíz pelado con queso costeño, chicharrón, aguacate y hogao de la casa"
    face = {"family": "Unbounded", "weight": 800}
    one = photo(name)
    world.material = replace(world.material, photos=[one])
    world.objects.files[one.object_key] = PHOTO
    world.claude.answer = [proposal(1, typography__display=face)]
    world.ask()
    world.work()
    shown = [r.content["product"] for r in world.render.requests if r.recipe != "story"]
    assert [p["title"].replace("|", " ") for p in shown] == [name] * 3
    assert world.saved[0].doc["recipes"]["product_hero"] == "product_hero.center"


# --- the shutdown -------------------------------------------------------------------------


def test_a_worker_told_to_stop_starts_no_paid_call(world: World) -> None:
    one = world.ask()
    world.stop.set()
    with pytest.raises(VendorBusy):
        world.executor.submit(world.job(one.id))
    waiting = world.repo.rounds[one.id]
    assert waiting.is_open and not waiting.paid and not world.claude.calls
    world.stop.clear()  # the next worker
    assert len(world.work().accepted) == 4 and len(world.claude.calls) == 1


def test_a_worker_told_to_stop_leaves_the_next_check_to_another_one(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    world.settle_one(job, task)
    world.stop.set()  # between two candidates
    assert not world.executor.poll(job, task).terminal
    assert len(world.checker.calls) == 1 and len(world.ledger.checks) == 1
    world.stop.clear()
    world.draw(job, task)
    done = world.repo.rounds[one.id]
    assert len(done.accepted) == 4 and drawn_words(world, 2)  # its phrases were not lost
    assert len(world.checker.calls) == 4 and done.cost_usd == CALL_USD + 4 * CHECK_USD


def test_an_opaque_logo_needs_its_badge(world: World) -> None:
    world.objects.files[LOGO_KEY] = _wide()
    plain = {"components__logo": {"variant": "plain"}}
    world.claude.answer = [proposal(1, **plain), proposal(2)]
    world.ask()
    done = world.work()
    assert [a.n for a in done.accepted] == [2]
    assert "without its badge" in done.discarded[0].reasons[0]


def _wide() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (600, 200), (120, 30, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_fewer_than_four_is_a_ready_round_and_none_is_a_failed_one(world: World) -> None:
    world.claude.answer = [proposal(1), "no es un objeto"]
    world.ask("a")
    done = world.work()
    assert (done.status, len(done.accepted)) == ("ready", 1)
    assert [d.n for d in done.discarded] == [2, 3, 4]
    world.claude.answer = "Lo siento, no puedo."
    world.ask("b")
    done = world.work()
    assert (done.status, done.fail_reason) == ("failed", br.NONE_VALID)
    assert len(world.claude.calls) == 2  # never a second call to complete a round


def test_a_style_the_business_already_has_is_not_a_new_one(world: World) -> None:
    world.claude.answer = [proposal(1), proposal(1), proposal(2)]
    world.ask("a")
    assert [a.n for a in world.work().accepted] == [1, 3]
    world.claude.answer = [proposal(1), proposal(3)]
    world.ask("b")
    done = world.work()
    assert [a.n for a in done.accepted] == [2]
    assert "repeated" in done.discarded[0].reasons[0]


def test_another_round_leaves_the_favourites_where_they_are(world: World) -> None:
    world.ask("a")
    kept = world.work().accepted[2].version_id
    world.repo.favorites.add(kept)
    world.claude.answer = [proposal(n) for n in range(5, 9)]
    world.ask("b")
    world.work()
    shown = world.service.options(TENANT, BRAND).proposals
    assert len(shown) == 8 and [p.version_id for p in shown if p.favorite] == [kept]


# --- the drawing --------------------------------------------------------------------------


def test_the_samples_carry_the_owners_data_and_the_whole_price(world: World) -> None:
    world.ask()
    world.work()
    hero, alt, story = (r.content for r in world.render.requests[:3])
    assert hero["product"]["title"].replace("|", " ") == "Pan de queso"
    assert hero["product"]["price"]["amount"] == "5.000" and hero["product"]["price"]["code"]
    assert "price" not in alt["product"]  # that product has none
    assert "hours" not in story and "place" not in story["product"]


def test_a_lost_price_or_a_shrunk_text_drops_the_candidate(world: World) -> None:
    def lost(request: Any) -> PieceReport | None:
        if request.recipe != "product_hero" or not request.style_version_id.endswith(":2"):
            return None
        return measured("product_hero", price=False, scale=0.2)

    world.render.fail = lost
    world.ask()
    done = world.work()
    assert [d.n for d in done.discarded] == [2] and len(done.discarded[0].reasons) == 2


@pytest.mark.parametrize(
    "crossing",
    [
        {"on_logo": 0.2},
        {"on_product": 0.1},
        {"crossed": 0.3},
        {"box": (80, 1500, 9, 99)},
        {"cut": 0.01},
        {"hidden": 0.02},
    ],
)
def test_a_covered_text_cut_letters_or_a_hidden_product_drop_the_candidate(
    world: World, crossing: dict[str, Any]
) -> None:
    def crossed(request: Any) -> PieceReport | None:
        if request.style_version_id.endswith(":3") and request.recipe == "product_story":
            return measured("product_story", **crossing)
        return None

    world.render.fail = crossed
    world.ask()
    done = world.work()
    assert [a.n for a in done.accepted] == [1, 2, 4] and done.status == "ready"
    assert done.discarded[0].n == 3 and done.discarded[0].reasons[0].startswith(
        "render: product_story"
    )


def test_a_proposal_is_drawn_and_kept_with_the_library_of_new_proposals(world: World) -> None:
    world.ask()
    world.work()
    assert {v.library_version for v in world.saved} == {LIBRARY_VERSION}
    assert all(r.document["legibility"] for r in world.render.requests)


def test_the_render_refusing_or_failing_a_piece_drops_only_that_candidate(world: World) -> None:
    def fail(request: Any) -> None:
        if request.style_version_id.endswith(":1"):
            raise BrandStillRefused("invalid_parameters", 422, "system.colors")
        if request.style_version_id.endswith(":3"):
            raise BrandStillJobFailed("render_error", 500, "boom")

    world.render.fail = fail
    world.ask()
    done = world.work()
    assert [a.n for a in done.accepted] == [2, 4]
    tries = {r.attempt for r in world.render.requests if r.style_version_id.endswith(":3")}
    assert tries == {0, 1, 2}


def test_the_render_being_down_waits_and_never_blames_the_candidate(world: World) -> None:
    down = [True]

    def fail(_request: Any) -> None:
        if down[0]:
            raise RenderServiceError("internal_error", 503, "restarting")

    world.render.fail = fail
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    world.executor.poll(job, task)  # its words
    for _ in range(3):
        with pytest.raises(RenderServiceError):
            world.executor.poll(job, task)
    assert not world.repo.rounds[one.id].done
    down[0] = False
    world.draw(job, task)
    assert len(world.repo.rounds[one.id].accepted) == 4 and len(world.claude.calls) == 1
    assert len(world.checker.calls) == 4  # once each, however many times it was drawn


def test_a_try_that_ran_out_of_time_gets_a_new_job(world: World) -> None:
    cancelled: set[int] = set()

    def fail(request: Any) -> None:
        if request.attempt in cancelled:
            raise BrandStillJobFailed("cancelled", 500, "cancelled")
        if len(cancelled) < 5:
            cancelled.add(request.attempt)
            raise RenderTimeout("timeout", 504, "a long video is being drawn")

    world.render.fail = fail
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    world.executor.poll(job, task)  # its words
    for _ in range(5):
        with pytest.raises(RenderTimeout):
            world.executor.poll(job, task)
    world.draw(job, task)
    assert len(world.repo.rounds[one.id].accepted) == 4


def test_after_an_hour_the_round_ends_with_what_it_has(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    world.settle_one(job, task)
    world.now += ai.DRAW_WINDOW + timedelta(seconds=1)
    world.draw(job, task)
    done = world.repo.rounds[one.id]
    assert done.status == "ready" and [a.n for a in done.accepted] == [1]
    assert {d.reasons for d in done.discarded} == {("render: it was not drawn in time",)}


@pytest.mark.parametrize("data", [None, b"not an image", picture(300, clear=True)[:900]])
def test_a_cutout_that_does_not_open_ends_the_round_before_paying(
    world: World, data: bytes | None
) -> None:
    cut = PhotoCut(cutout_id=str(uuid4()), object_key=f"t/{TENANT}/cut.png")
    added = world.add_photo(cut=cut)
    if data is not None:
        world.objects.files[cut.object_key] = data
    one = world.ask("a", added)
    with pytest.raises(ValueError, match=br.PHOTO_UNREADABLE):
        world.work()
    after = world.repo.rounds[one.id]
    assert after.status == "failed" and after.problem == br.PROBLEM_PHOTO
    assert not world.claude.calls and not world.ledger.booked


def test_a_cutout_lost_after_paying_ends_the_round_at_once(world: World) -> None:
    cut = PhotoCut(cutout_id=str(uuid4()), object_key=f"t/{TENANT}/cut.png")
    added = world.add_photo(cut=cut)
    world.objects.files[cut.object_key] = picture(300, clear=True)
    cutouts = {"components__product_frame": {"variant": "cutout_glow"}}
    world.claude.answer = [proposal(n, **cutouts) for n in range(1, 5)]
    one = world.ask("a", added)
    job = world.job(one.id)
    task = world.executor.submit(job)
    del world.objects.files[cut.object_key]
    for _ in range(4):
        assert not world.executor.poll(job, task).terminal  # an answer, never an error
    world.draw(job, task)
    assert world.repo.rounds[one.id].fail_reason == br.NONE_VALID


def test_a_photo_removed_after_paying_ends_the_round(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    del world.objects.files[world.material.photos[0].object_key]
    world.draw(job, task)
    done = world.repo.rounds[one.id]
    assert (done.status, done.fail_reason) == ("failed", br.NONE_VALID)
    assert done.discarded[0].reasons == ("assets: photo_unreadable",)


def test_giving_up_never_leaves_a_round_open(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    world.settle_one(job, world.executor.submit(job))
    world.executor.give_up(job)
    assert world.repo.rounds[one.id].status == "ready"
    assert world.executor.poll(job, "x").status == SUCCEEDED  # settled: nothing moves


# --- the data -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "line", "drawn"),
    [
        ("Pan de queso", 12, "Pan de|queso"),
        ("Café", 12, "Café"),
        ("Torta de zanahoria sin azúcar", 14, "Torta de zanahoria sin azúcar"),
        ("Combo <b>2</b> [x]", 20, "Combo b|2 /b x"),
    ],
)
def test_a_title_is_always_whole(name: str, line: int, drawn: str) -> None:
    assert samples.fit_title(name, line) == drawn


def test_a_description_is_whole_or_nothing() -> None:
    text = "Pan suave. Relleno de queso costeño y mantequilla."
    assert samples.fit_text(text, 50) == text
    assert samples.fit_text(text, 49) == ""


def test_the_product_with_a_cutout_and_then_the_one_with_a_price_go_first() -> None:
    cut = PhotoCut(cutout_id=str(uuid4()), object_key="k")
    no_price, plain, clean = photo("A", price=""), photo("B"), photo("C", price="", cut=cut)
    chosen = samples.choose_inputs(
        Material("N", logo_key="k", photos=[no_price, plain, clean]),
        automatic=False,
        reviewed=[UUID(no_price.media_id), UUID(plain.media_id)],
    )
    assert (chosen.hero.name, chosen.alt.name) == ("C", "B")
    alone = samples.choose_inputs(
        Material("N", logo_key="k", photos=[plain]),
        automatic=False,
        confirmed=[UUID(plain.media_id)],
    )
    assert alone.hero == alone.alt == alone.story


def test_the_story_takes_the_photo_it_draws_largest_whole() -> None:
    tall, wide = photo("T", height=2000), photo("W")
    chosen = samples.choose_inputs(
        Material("N", logo_key="k", photos=[tall, wide]),
        automatic=False,
        confirmed=[UUID(tall.media_id), UUID(wide.media_id)],
    )
    assert (chosen.hero, chosen.story) == (tall, wide)
    # with nothing to write under it the photo has a taller room
    said = {"price": "", "description": ""}
    bare = [tall.model_copy(update={**said, "height": 1500}), wide.model_copy(update=said)]
    chosen = samples.choose_inputs(
        Material("N", logo_key="k", photos=bare),
        automatic=False,
        confirmed=[UUID(p.media_id) for p in bare],
    )
    assert chosen.story.name == "T"
