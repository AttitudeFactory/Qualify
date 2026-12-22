"""The rounds of brand styles end to end, offline (m-25042555): who may ask for one, the one
paid call, the checks of each candidate, what a crash leaves and the money. Claude, R2 and the
render are stubs; the validator, the words, the render gate and the compiler are the real ones."""

from __future__ import annotations

import copy
import io
import json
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
from qualify_creative.brand_system.library import LIBRARY_VERSION
from qualify_creative.brand_system.render_gate import PieceLayout, PieceReport, TextLayout
from qualify_creative.pricing import JsonPricingTable
from qualify_creative.render.brand_still import BrandStillJobFailed, BrandStillRefused
from qualify_creative.render.client import RenderServiceError, RenderTimeout

from qualify_api import claude_tools
from qualify_api.creative import brand_style, brand_style_switch
from qualify_api.creative import brand_style_round_ai as ai
from qualify_api.creative import brand_style_rounds as br
from qualify_api.creative import brand_style_samples as samples
from qualify_api.creative.brand_style_samples import Material, PhotoCut, SamplePhoto
from qualify_api.creative.job_queue import KIND_BRAND_STYLE_ROUND, SEEDREAM_PRO_POOL
from qualify_api.creative.product_sticker_ai import Budget, PriceGuardRefused, SubmissionAborted
from qualify_api.creative.worker.executor import SUCCEEDED, JobContext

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
        "ticker": ["Pide el tuyo"],
    },
    "recipes": {
        "product_hero": "product_hero.side",
        "product_alt": "product_hero.center",
        "story": "story.full_photo",
    },
}


def proposal(n: int, **changes: Any) -> dict[str, Any]:
    made = copy.deepcopy(PROPOSAL)
    made.update(id=f"estilo-{n}", name=f"Estilo {n}")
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

    def record(self, one: br.StyleRound, *, cost_usd: Decimal, usage: Any, **_: Any) -> bool:
        if one.id in self.booked:
            return False
        self.booked[one.id] = (cost_usd, usage is not None)
        return True


def measured(piece: str, *, scale: float = 1, price: bool = True, **title: Any) -> PieceReport:
    """What the render says of a piece it drew well; `title` changes its headline."""
    base = {"on_logo": 0, "on_product": 0, "crossed": 0, "px": 90, "box": (80, 600, 500, 200)}
    return PieceReport(
        piece=piece,
        price_drawn=price,
        smallest_text_scale=scale,
        format="9:16" if piece == "story" else "4:5",
        layout=PieceLayout(
            logo=(80, 300, 200, 200),
            product=None,
            photo=None,
            smallest_text_px=32,
            texts=[TextLayout.model_validate({"item": "headline", **base, **title})],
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
            clock=lambda: self.now,
        )
        self.claude, self.objects = Claude(), Objects()
        self.ledger, self.render = Ledger(), Render()
        self.docs: dict[str, UUID] = {}
        self.saved: list[brand_style.NewStyleVersion] = []
        self.objects.files[LOGO_KEY] = picture(500, clear=True)
        for one in self.material.photos:
            self.objects.files[one.object_key] = PHOTO
        self.executor = ai.BrandStyleRoundExecutor(
            repo=self.repo,
            objects=self.objects,
            ledger=self.ledger,
            budget=lambda _t, _b: self.budget,
            claude_client=lambda _key: self.claude,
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
        ids = [UUID(p.media_id) for p in photos]
        return self.service.request_more(
            TENANT, BRAND, request_key=key, user_id=USER, photo_ids=ids
        )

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

    def draw(self, job: JobContext, task: str) -> None:
        while not (poll := self.executor.poll(job, task)).terminal:
            pass
        self.executor.finish(job, task, poll.status)


@pytest.fixture
def world() -> World:
    return World()


# --- the photos the owner confirmed --------------------------------------------------------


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


def test_more_options_keep_the_photos_somebody_looked_at(world: World) -> None:
    cake = world.material.photos[1]
    world.ask("a", cake)
    world.work()
    assert set(_used(world.ask("b"))) == {cake.media_id}
    world.work()
    world.material = replace(world.material, photos=world.material.photos[:1])  # it was removed
    assert set(_used(world.ask("c"))) == {world.material.photos[0].media_id}


def test_more_options_after_the_automatic_round_keep_its_reviewed_photos(world: World) -> None:
    cake = world.material.photos[1]
    world.service.request_automatic(TENANT, BRAND, reviewed_photos=[UUID(cake.media_id)])
    world.work()
    assert set(_used(world.ask("b"))) == {cake.media_id}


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
        ({"photos": [photo(width=500, height=2000)]}, ("photo",), "una foto de un producto."),
    ],
)
def test_the_minimum_is_named_and_nothing_is_queued(
    world: World, changes: dict[str, Any], missing: tuple[str, ...], says: str
) -> None:
    world.material = replace(world.material, **changes)
    with pytest.raises(br.MissingMinimum) as refused:
        world.ask()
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


def test_an_approved_cutout_counts_as_looked_at(world: World) -> None:
    cut = PhotoCut(cutout_id=str(uuid4()), object_key=f"t/{TENANT}/cut.webp")
    world.material = replace(world.material, photos=[photo(), photo("Torta", cut=cut)])
    assert world.service.request_automatic(TENANT, BRAND).inputs.hero.cut == cut


def test_an_automatic_round_that_was_paid_is_never_repeated(world: World) -> None:
    seen = [UUID(p.media_id) for p in world.material.photos]
    first = world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen)
    world.claude.answer = ApiError(None)
    with pytest.raises(ApiError):
        world.work()
    assert world.service.request_automatic(TENANT, BRAND, reviewed_photos=seen).id == first.id
    assert len(world.claude.calls) == 1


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
    (booked,) = claude_consumption
    assert booked.attribution.tenant_id == TENANT and booked.attribution.brand_id == BRAND
    assert booked.attribution.feature == ai.FEATURE
    # 7,000 x US$4 + 10,000 x US$20 a million
    assert world.ledger.booked == {asked.id: (Decimal("0.228000"), True)}
    assert done.cost_usd == Decimal("0.228000") and done.cost_usd < done.quoted_usd
    assert done.quoted_usd <= br.round_cap_usd() == Decimal("0.50")
    options = world.service.options(TENANT, BRAND)
    assert [p.n for p in options.proposals] == [1, 2, 3, 4] and options.preparing is None
    for shown in options.proposals:
        assert set(shown.samples) == {"product_hero", "product_alt", "story"}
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


# --- a crash ------------------------------------------------------------------------------


def test_a_crash_after_the_answer_was_kept_does_not_pay_again(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    world.executor.poll(job, task)  # one candidate settled, then the worker dies
    assert world.executor.submit(job) == task  # claimed again before its task was written
    world.draw(job, task)
    done = world.repo.rounds[one.id]
    assert len(world.claude.calls) == 1 and len(done.accepted) == 4
    assert len(world.render.requests) == 12  # nothing drawn twice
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
        world.executor.poll(job, task)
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
    assert after.fail_reason == br.UNCERTAIN and after.cost_usd == Decimal("0.228000")
    assert world.ledger.booked[lost.id] == (Decimal("0.228000"), True)


# --- the candidates -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"tone__ticker": ["Cien por ciento fruta"]}, "that the owner did not"),
        ({"tone__tags__story": "Hecho a mano"}, "that the owner did not"),
        ({"tone__tags__product_hero": "Solo trigo"}, "that the owner did not"),
        ({"tone__ticker": ["Con domicilio"]}, "copy"),
        ({"tone__ticker": ["Panadería El Trigal"]}, "copy"),
        ({"colors__ink": "#0b1f3a"}, "contrast"),
        ({"recipes__story": "story.inventada"}, "recipe"),
        ({"components__product_frame": {"variant": "cutout_glow"}}, "cutout"),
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
    assert "hours" not in story["story"] and story["story"]["place"] == "Pereira"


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
    [{"on_logo": 0.2}, {"on_product": 0.1}, {"crossed": 0.3}, {"box": (80, 1500, 9, 99)}],
)
def test_a_title_over_the_logo_the_product_or_the_story_s_edge_drops_the_candidate(
    world: World, crossing: dict[str, Any]
) -> None:
    def crossed(request: Any) -> PieceReport | None:
        if request.style_version_id.endswith(":3") and request.recipe == "story":
            return measured("story", **crossing)
        return None

    world.render.fail = crossed
    world.ask()
    done = world.work()
    assert [a.n for a in done.accepted] == [1, 2, 4] and done.status == "ready"
    assert done.discarded[0].n == 3 and done.discarded[0].reasons[0].startswith("render: story")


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
    for _ in range(3):
        with pytest.raises(RenderServiceError):
            world.executor.poll(job, task)
    assert not world.repo.rounds[one.id].done
    down[0] = False
    world.draw(job, task)
    assert len(world.repo.rounds[one.id].accepted) == 4 and len(world.claude.calls) == 1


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
    for _ in range(5):
        with pytest.raises(RenderTimeout):
            world.executor.poll(job, task)
    world.draw(job, task)
    assert len(world.repo.rounds[one.id].accepted) == 4


def test_after_an_hour_the_round_ends_with_what_it_has(world: World) -> None:
    one = world.ask()
    job = world.job(one.id)
    task = world.executor.submit(job)
    world.executor.poll(job, task)
    world.now += ai.DRAW_WINDOW + timedelta(seconds=1)
    world.draw(job, task)
    done = world.repo.rounds[one.id]
    assert done.status == "ready" and [a.n for a in done.accepted] == [1]
    assert {d.reasons for d in done.discarded} == {("render: it was not drawn in time",)}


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
    world.executor.poll(job, world.executor.submit(job))
    world.executor.give_up(job)
    assert world.repo.rounds[one.id].status == "ready"
    assert world.executor.poll(job, "x").status == SUCCEEDED  # settled: nothing moves


# --- the data -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "line", "drawn"),
    [
        ("Pan de queso", 12, "Pan de|queso"),
        ("Café", 12, "Café"),
        ("Torta de zanahoria con crema de la casa", 14, "Torta de|zanahoria"),
        ("Combo <b>2</b> [x]", 20, "Combo b|2 /b x"),
    ],
)
def test_a_title_is_cut_at_a_word(name: str, line: int, drawn: str) -> None:
    assert samples.fit_title(name, line) == drawn


def test_a_description_is_whole_or_a_whole_part_of_it() -> None:
    text = "Pan suave. Relleno de queso costeño y mantequilla."
    assert samples.fit_text(text, 200) == text
    assert samples.fit_text(text, 20) == "Pan suave."
    assert samples.fit_text("Relleno de queso costeño y mantequilla", 26) == (
        "Relleno de queso costeño"
    )


def test_a_description_is_not_cut_in_the_middle_of_a_clause() -> None:
    text = "Tres bolsas para probar y escoger la favorita, con guía de preparación y tarjeta"
    assert samples.fit_text(text, 60) == "Tres bolsas para probar y escoger la favorita"
    assert samples.fit_text(text, 34) == "Tres bolsas para probar"


def test_the_product_with_a_cutout_and_then_the_one_with_a_price_go_first() -> None:
    cut = PhotoCut(cutout_id=str(uuid4()), object_key="k")
    no_price, plain, clean = photo("A", price=""), photo("B"), photo("C", price="", cut=cut)
    chosen = samples.choose_inputs(
        Material("N", logo_key="k", photos=[no_price, plain, clean]), automatic=False
    )
    assert (chosen.hero.name, chosen.alt.name) == ("C", "B")
    alone = samples.choose_inputs(Material("N", logo_key="k", photos=[plain]), automatic=False)
    assert alone.hero == alone.alt == alone.story


def test_the_story_takes_the_tallest_photo() -> None:
    tall, wide = photo("T", height=2000), photo("W")
    chosen = samples.choose_inputs(
        Material("N", logo_key="k", photos=[wide, tall]), automatic=False
    )
    assert chosen.story == tall
