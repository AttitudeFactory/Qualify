"""«Diseño libre» in a generation: when it is used, one paid call per pass, what is never paid
twice, the money it may spend, and what the owner gets when it fails. Offline: Claude, the render
service and the image vendor are fakes; the queue's steps go through JSON, as in Postgres."""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image
from qualify_creative.enums import AdImageMode, ContentFormat, ContentKind
from qualify_creative.photo.normalize import to_meta_jpeg
from qualify_creative.render.client import RenderPending, RenderServiceError
from qualify_creative.render.free_still import (
    FreeStill,
    FreeStillFailed,
    FreeStillRefused,
    FreeStillRequest,
)
from qualify_creative.router import BudgetContext

from qualify_api.business_info.stale import outdated_kinds, printed_price
from qualify_api.claude_tools import worst_turn_usd
from qualify_api.creative import media, pipeline
from qualify_api.creative.free_design_switch import FREE_DESIGN, FREE_DESIGN_SWITCH_ENV
from qualify_api.creative.image_pipeline import compose, compose_run, free_run
from qualify_api.creative.image_pipeline.compose_run import RenderUnavailable, RenderWait
from qualify_api.creative.image_pipeline.free_checks import CHECK_USD
from qualify_api.creative.image_pipeline.free_prompt import MAX_TOKENS, MODEL, PIECE_USD
from qualify_api.creative.image_pipeline.free_scope import (
    describes_a_scene,
    takes_free_design,
    why_not_free,
)
from qualify_api.creative.image_pipeline.free_steps import (
    DECISION_STEP,
    FreeWait,
    claims_step,
    design_step,
    draw_step,
)
from qualify_api.creative.image_pipeline.style_notices import (
    FREE_AGAIN_TEXT,
    FREE_CAUSE,
    FREE_FALLBACK_PARAM,
    FREE_NOTE_PARAM,
    FREE_PATH_PARAM,
    KEPT_AGAIN_STEP,
    free_design_notice,
    kept_step,
)
from qualify_api.creative.media import COMPOSE_MODEL
from qualify_api.creative.queue_dispatch import WorkerStopping

from .test_creative_media_byteplus import TENANT_ID
from .test_image_layer_run import JsonCheckpoints
from .test_image_style_run import (  # noqa: F401 - `on` is autouse
    CHAIR,
    FACTS,
    KEY,
    LOGO,
    Context,
    Scene,
    _my_photo,
    _style,
    flyer,
    on,
)
from .test_style_layer import _check

OTHER = UUID("c0000000-0000-4000-8000-000025042599")
EXAMPLE = f"t/{TENANT_ID}/style/example.png"

GOOD = '<div><h1>{{producto}}</h1><p>{{precio}}</p><img src="asset:foto"><p>Pídela ya</p></div>'
BAD = '<div><h1>{{producto}}</h1><p>$ 22.000</p><img src="asset:foto"></div>'
YES = "APPROVED"


def _png(color: tuple[int, int, int] = (200, 30, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (108, 135), color).save(out, "PNG")
    return out.getvalue()


def _html(document: str) -> str:
    return f"```html\n{document}\n```"


def _answer(text: str, *, tokens: int = 5_000, stop: str = "end_turn") -> Any:
    usage = SimpleNamespace(
        input_tokens=4_000,
        output_tokens=tokens,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )
    block = SimpleNamespace(type="text", text=text)
    return SimpleNamespace(
        id="m", usage=usage, model=MODEL.model_id, stop_reason=stop, content=[block]
    )


#: what `_answer` costs: 4,000 in and 5,000 out at US$4 and US$20 per million
ANSWER_USD = Decimal("0.116")


def _failure(status: int) -> Exception:
    import anthropic

    response = httpx.Response(status, request=httpx.Request("POST", "https://api.invalid"))
    return anthropic.APIStatusError("no", response=response, body=None)


def _ran(code: str) -> FreeStillFailed:
    return FreeStillFailed(code, 500, "no")


class Designer:
    """The Claude client: Opus answers from the script, Haiku reads well."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.asked: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.check: Callable[[dict[str, Any]], Any] = _check
        self.example = ["El sabor que nos une"]
        self.messages = SimpleNamespace(
            count_tokens=lambda **_: SimpleNamespace(input_tokens=4_000), create=self.create
        )

    def create(self, **kwargs: Any) -> Any:
        if kwargs["model"] != MODEL.model_id:
            self.checks.append(kwargs)
            if kwargs["tools"][0]["name"] == "transcribir":
                block = SimpleNamespace(
                    type="tool_use", name="transcribir", input={"lineas": self.example}, id="e"
                )
                return SimpleNamespace(**{**vars(_answer("", tokens=50)), "content": [block]})
            return self.check(kwargs)
        self.asked.append(kwargs)
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return _answer(step) if isinstance(step, str) else step

    def said(self, i: int) -> str:
        parts = self.asked[i]["messages"][0]["content"]
        return "\n".join(p["text"] for p in parts if p["type"] == "text")

    def pictures(self, i: int) -> int:
        return sum(p["type"] == "image" for p in self.asked[i]["messages"][0]["content"])


class Drawer:
    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.requests: list[FreeStillRequest] = []

    def __call__(self, request: FreeStillRequest) -> FreeStill:
        self.requests.append(request)
        step = self.script.pop(0) if self.script else ()
        if isinstance(step, BaseException):
            raise step
        return FreeStill(request.job_id(), _png(), tuple(step))


class FreeContext(Context):
    """`DbStyleContext` with what the free design asks too."""

    free = False

    def style_in_use(self, tenant: UUID, brand: UUID) -> Any:
        self.asked.append("style_in_use")
        return self.style

    def shows_free_design(self, tenant: UUID, draft: UUID) -> bool:
        return self.free


class Piece(Scene):
    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *script: Any,
        drawer: Drawer | None = None,
        brief: Any = None,
        context: Any = None,
        products: Any = (CHAIR,),
    ) -> None:
        context = context or FreeContext(None)
        super().__init__(monkeypatch, brief=brief, context=context, products=products)
        self.files.files |= {KEY: _png((9, 90, 9)), LOGO: _png((1, 1, 200)), EXAMPLE: _png()}
        self.designer, self.drawer = Designer(*script), drawer or Drawer()
        self.producer._free_client = self.designer
        self.producer._free_composer = self.drawer
        self.now = datetime(2026, 1, 1, tzinfo=UTC)
        self.producer._compose_clock = lambda: self.now

    def passes(self, rows: JsonCheckpoints, revision: int = 1, limit: int = 30) -> Any:
        """Passes of the worker until the piece is made; each one opens the queue again."""
        self.count = 0
        for _ in range(limit):
            self.count += 1
            try:
                return self.in_queue(rows, revision)
            except RenderWait:
                self.now += timedelta(minutes=1)
        raise AssertionError("the piece never ended")


@pytest.fixture(autouse=True)
def switched_on(on: None, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """The switch, and today's path over bytes that are no pictures."""
    for module in (media, compose, compose_run):
        monkeypatch.setattr(module, "to_meta_jpeg", lambda data: data)
    monkeypatch.setattr(media, "to_reference_jpeg", lambda data: data)
    monkeypatch.setattr(compose, "render_ad_slides", lambda **kwargs: kwargs["scenes"])
    monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, str(TENANT_ID))


def _spent(outcome: Any) -> Decimal:
    return sum((u.cost_usd for u in outcome.usage if u.model_id == MODEL.model_id), Decimal(0))


def _fallback(outcome: Any) -> dict[str, Any]:
    assert outcome.failure is None and len(outcome.media) == 1
    assert outcome.media[0].params["composer"] != FREE_DESIGN
    return outcome.media[0].params[FREE_FALLBACK_PARAM]


# -- the piece ------------------------------------------------------------------------------


@pytest.mark.parametrize("queue", [True, False])
def test_the_piece_is_the_page_claude_designed(monkeypatch, queue: bool) -> None:
    piece = Piece(monkeypatch, _html(GOOD), YES)
    outcome = piece.passes(JsonCheckpoints()) if queue else piece.make()
    assert outcome.failure is None
    [write] = outcome.media
    assert write.params["composer"] == FREE_DESIGN and FREE_FALLBACK_PARAM not in write.params
    assert (write.provider, write.model_id, write.ai_generated) == ("qualify", COMPOSE_MODEL, False)
    assert (write.width, write.height, write.position) == (1080, 1350, 0)
    assert piece.files.files[write.object_key] == to_meta_jpeg(_png())
    # neither the image vendor nor today's writer nor the brand's style was asked
    assert piece.vendor.requests == [] and piece.layer.requests == []
    assert piece.claude.requests == [] and "style_of" not in piece.context.asked

    layer, spec = write.layer, write.layer.spec
    assert (layer.layout_id, layer.model_id) == ("diseno_libre", "claude-opus-5-6")
    assert layer.style_version_id is None
    assert "{{precio}}" in spec["html"] and "22.000" not in spec["html"]
    assert spec["facts"] == {"producto": "Silla Nogal", "precio": "$22.000"}
    assert spec["price_ref"] == {"product_id": str(CHAIR.product_id)}
    assert {(f["role"], f["key"]) for f in spec["files"]} == {("photo", KEY), ("logo", LOGO)}
    assert all(len(f["sha256"]) == 64 for f in spec["files"])
    assert (spec["effort"], spec["round"], spec["approved_round"]) == ("medium", 0, 0)
    assert spec["pipeline_version"] and spec["pricing_table_version"] == "v13"
    assert [c["kind"] for c in spec["calls"]] == ["design", "claims", "design"]
    assert all(Decimal(c["usd"]) > 0 for c in spec["calls"])
    assert Decimal(spec["usd"]) == round(sum(Decimal(c["usd"]) for c in spec["calls"]), 6)
    assert _spent(outcome) == 2 * ANSWER_USD
    # what was drawn has the price whole, and it was asked to be measured
    [drawn] = piece.drawer.requests
    assert "$22.000" in drawn.html and drawn.price == "$22.000" and set(drawn.images) == {"foto"}


WARNS = "\n\n**Por confirmar con el cliente:** el pedido dice roble, pero la foto muestra nogal."


@pytest.mark.parametrize("queue", [True, False])
@pytest.mark.parametrize(
    "script", [(_html(GOOD) + WARNS, YES), (_html(GOOD), WARNS + "\n\n" + YES)]
)
def test_what_claude_left_to_confirm_goes_with_the_piece(monkeypatch, queue: bool, script) -> None:
    piece, rows = Piece(monkeypatch, *script), JsonCheckpoints()
    [write] = (piece.passes(rows) if queue else piece.make()).media
    said = "el pedido dice roble, pero la foto muestra nogal."
    assert write.params["composer"] == FREE_DESIGN and write.params[FREE_NOTE_PARAM] == said
    if queue:  # read again from the saved answers, with nobody to ask
        [again] = piece.passes(rows).media
        assert again.params == write.params and len(piece.designer.asked) == 2


@pytest.mark.parametrize("queue", [True, False])
@pytest.mark.parametrize(
    ("script", "final"),
    [
        # of a later design that was discarded
        ((_html(GOOD), _html(BAD) + WARNS, _html(BAD), _html(BAD)), 0),
        # of an earlier one, before the design that was kept
        ((_html(GOOD) + WARNS, _html(GOOD + "<p>Ven hoy</p>"), YES), 1),
        # of a yes to a page with problems, which is not the piece
        ((_html(GOOD), _html(BAD), WARNS + "\n\n" + YES), 0),
    ],
)
def test_a_warning_about_another_design_is_not_of_this_piece(
    monkeypatch, queue: bool, script, final: int
) -> None:
    piece = Piece(monkeypatch, *script)
    [write] = (piece.passes(JsonCheckpoints()) if queue else piece.make()).media
    assert write.params["composer"] == FREE_DESIGN and write.layer.spec["round"] == final
    assert FREE_NOTE_PARAM not in write.params


def test_a_warning_that_cannot_be_shown_is_told(monkeypatch) -> None:
    warns = "\n\n**Por confirmar con el cliente:** envíame otra foto."
    [write] = Piece(monkeypatch, _html(GOOD) + warns, YES).make().media
    assert write.params[FREE_NOTE_PARAM] is True


def test_with_nothing_to_confirm_there_is_no_note(monkeypatch) -> None:
    [write] = (
        Piece(monkeypatch, "Qué falla:\n- **Precio:** chico.\n" + _html(GOOD), YES).make().media
    )
    assert write.params["composer"] == FREE_DESIGN and FREE_NOTE_PARAM not in write.params


def test_the_model_sees_the_drawing_and_its_problems_and_fixes_them(monkeypatch) -> None:
    drawer = Drawer(["El precio queda tapado."], [])
    piece = Piece(monkeypatch, _html(GOOD), _html(GOOD + "<p>Ven hoy</p>"), YES, drawer=drawer)
    outcome = piece.passes(JsonCheckpoints())
    assert "El precio queda tapado." in piece.designer.said(1)
    assert piece.designer.pictures(1) == piece.designer.pictures(0) + 1
    spec = outcome.media[0].layer.spec
    assert (spec["round"], spec["approved_round"]) == (1, 1) and "Ven hoy" in spec["html"]


def test_a_yes_to_a_page_with_problems_does_not_count(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(BAD), YES, _html(GOOD), YES)
    outcome = piece.passes(JsonCheckpoints())
    assert len(piece.designer.asked) == 4
    assert outcome.media[0].layer.spec["round"] == 2


def test_the_last_good_drawing_is_used_when_the_next_ones_are_worse(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), _html(BAD), _html(BAD), _html(BAD))
    spec = piece.passes(JsonCheckpoints()).media[0].layer.spec
    assert (spec["round"], spec["approved_round"]) == (0, None)


def test_with_no_good_drawing_after_three_reviews_it_is_today_s_piece(monkeypatch) -> None:
    piece = Piece(monkeypatch, *[_html(BAD)] * 4)
    outcome = piece.passes(JsonCheckpoints())
    missed = _fallback(outcome)
    assert missed["code"] == "no_design" and len(piece.designer.asked) == 4
    assert Decimal(missed["usd"]) >= 4 * ANSWER_USD
    assert _spent(outcome) == 4 * ANSWER_USD  # and it is the piece's cost
    assert free_design_notice(outcome.media) == (FREE_CAUSE + "no_design", FREE_AGAIN_TEXT)


def test_an_unsafe_page_is_never_sent_to_the_render_service(monkeypatch) -> None:
    bad = "<style>div{background:url(file:///etc/x.png)}</style><div>{{producto}}</div>"
    piece = Piece(monkeypatch, _html(bad), _html(GOOD), YES)
    assert piece.passes(JsonCheckpoints()).media[0].layer.spec["round"] == 1
    assert len(piece.drawer.requests) == 1 and "file:" not in piece.drawer.requests[0].html


@pytest.mark.parametrize("words", ["Solo diez mil pesos", "Dos por uno", "El sabor que nos une"])
def test_words_without_proof_and_the_ones_of_the_example_never_pass(monkeypatch, words) -> None:
    brief = flyer(product_keys=(KEY, EXAMPLE), product_image_roles=("product", "composition"))
    piece = Piece(monkeypatch, _html(f"{GOOD}<p>{words}</p>"), _html(GOOD), YES, brief=brief)
    spec = piece.passes(JsonCheckpoints()).media[0].layer.spec
    assert spec["round"] == 1 and spec["example_source"] == "request"


def test_a_claim_the_small_model_finds_goes_back_as_a_problem(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(f"{GOOD}<p>Hecha a mano</p>"), _html(GOOD), YES)
    piece.designer.check = lambda asked: _check(asked, ("Hecha a mano",))
    assert piece.passes(JsonCheckpoints()).media[0].layer.spec["round"] == 1
    assert "Hecha a mano" in piece.designer.said(1)


def test_a_page_whose_claims_were_not_read_is_never_the_piece(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), YES, YES, YES)

    def down(_asked: Any) -> Any:
        raise _failure(400)

    piece.designer.check = down
    assert _fallback(piece.passes(JsonCheckpoints()))["code"] == "no_design"


def test_without_a_price_asked_none_is_measured_nor_told(monkeypatch) -> None:
    page = '<div><h1>{{producto}}</h1><img src="asset:foto"></div>'
    piece = Piece(monkeypatch, _html(page), YES, brief=flyer(price_line=""))
    write = piece.passes(JsonCheckpoints()).media[0]
    assert piece.drawer.requests[0].price is None and write.layer.spec["price_ref"] is None
    assert write.params["printed"]["price"] is False


# -- its example --------------------------------------------------------------------------------


def test_the_brand_s_example_is_its_style_s_first_medium(monkeypatch) -> None:
    from qualify_creative.render.brand_still import asset_ids

    from qualify_api.creative.image_pipeline.style_layer import drawable_document

    style = _style()
    monkeypatch.setattr(
        "qualify_api.creative.image_pipeline.free_order.asset_ids", lambda _doc: ["pattern"]
    )
    assert asset_ids(drawable_document(style)) is not None
    context = FreeContext(style)
    context.files = lambda tenant, brand, ids: dict.fromkeys(ids, EXAMPLE)  # type: ignore[method-assign]
    piece = Piece(monkeypatch, _html(GOOD), YES, context=context)
    spec = piece.passes(JsonCheckpoints()).media[0].layer.spec
    assert spec["example_source"] == "style"
    assert spec["style_version_id"] == str(style.version_id)
    assert spec["calls"][0]["kind"] == "example"
    # the example is shown, and it is not one of the files that may be placed
    assert piece.designer.pictures(0) == 3 and set(piece.drawer.requests[0].images) == {"foto"}


# -- the switch and the scope ---------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "off", "true", str(OTHER)])
def test_switched_off_nothing_changes(monkeypatch, value: str | None) -> None:
    def made(free: str | None) -> tuple[Any, Piece, JsonCheckpoints]:
        monkeypatch.delenv(FREE_DESIGN_SWITCH_ENV, raising=False)
        if free is not None:
            monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, free)
        piece, rows = Piece(monkeypatch), JsonCheckpoints()
        piece.draft = UUID(int=7)
        return piece.in_queue(rows), piece, rows

    outcome, piece, rows = made(value)
    before, _, rows_before = made(None)
    assert piece.designer.asked == piece.drawer.requests == []
    assert not [s for s in rows.rows if -500 < s <= -400] and set(rows.rows) == set(
        rows_before.rows
    )
    assert "style_in_use" not in piece.context.asked
    assert [m.params for m in outcome.media] == [m.params for m in before.media]
    assert outcome.media[0].layer.spec == before.media[0].layer.spec


def test_it_also_needs_the_text_layer(monkeypatch) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "off")
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER_TENANTS", "")
    assert not free_run.free_design_on(TENANT_ID)


def test_switched_off_midway_it_is_today_s_piece_and_what_was_paid_is_counted(monkeypatch) -> None:
    piece, rows = Piece(monkeypatch, _html(GOOD)), JsonCheckpoints()
    with pytest.raises(FreeWait):
        piece.in_queue(rows)
    monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, "off")
    outcome = piece.in_queue(rows)
    assert outcome.media[0].params["composer"] == "layer_still"
    assert FREE_FALLBACK_PARAM not in outcome.media[0].params  # our doing: nothing is said
    assert _spent(outcome) == ANSWER_USD
    # and turning it on again does not bring that design back
    monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, "on")
    assert piece.in_queue(rows).media[0].params["composer"] == "layer_still"
    assert len(piece.designer.asked) == 1


def test_turned_on_with_today_s_piece_half_made_it_finishes_as_it_began(monkeypatch) -> None:
    monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, "off")
    piece, rows = Piece(monkeypatch), JsonCheckpoints()
    piece.in_queue(rows)
    monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, "on")
    params = piece.in_queue(rows).media[0].params
    assert (params["composer"], params[FREE_PATH_PARAM]) == ("layer_still", "began_before")
    assert piece.designer.asked == []


BIANKI = (
    "Shawarma de pollo con su precio, jugoso y recién hecho, que dé ganas de pedirlo hoy.",
    "Shawarma de carne con su precio, para el que llega con mucha hambre.",
    "Combo de carne con su precio, la comida completa para esta noche.",
    "Combo de pollo con papas y Coca-Cola, con su precio, para pedir sin pensarlo.",
    "Combo mixto con papas y Coca-Cola, con su precio, para el que quiere probar las dos carnes.",
    "Papas familiares con su precio, para compartir en la mesa.",
    "Salchipapa con su precio, el antojo rápido de la noche.",
    "Nuestros horarios: qué días abrimos y a qué hora.",
    "Dónde estamos: nuestra dirección, para que lleguen fácil.",
    "Hoy abrimos, te esperamos esta noche.",
)
#: ordinary words of an order that are not a scene
ORDERS = (
    "Foto del shawarma con su precio",
    "Quiero una imagen con el shawarma y la promo del viernes",
    "Shawarma mixto en un plato, con el precio grande",
    "Lleva dos amigos y paga uno",
    "Una foto de la hamburguesa y el horario",
    "Dos personas comen por el precio de una",
)


@pytest.mark.parametrize("asked", BIANKI + ORDERS)
def test_the_requests_of_the_blind_test_are_in_scope(asked: str) -> None:
    assert not describes_a_scene(asked)
    assert takes_free_design(flyer(scene_prompt=asked))


@pytest.mark.parametrize(
    "asked",
    [
        "Un shawarma sobre una mesa de madera",
        "Fondo oscuro con humo",
        "Una familia comiendo en la playa",
        "Primer plano con luz cálida",
        "Manos sosteniendo una hamburguesa",
        "Una mano sosteniendo el shawarma",
        "El shawarma con fondo de playa",
        "Shawarma sobre un plato de barro",
        "Dos amigos comiendo shawarma",
        "Foto de una pareja compartiendo papas",
        "Imagen con luz cálida, el shawarma en una mesa rústica",
        "Ilustración de un shawarma",
    ],
)
def test_a_request_for_a_photo_keeps_today_s_path(asked: str) -> None:
    assert describes_a_scene(asked) and not takes_free_design(flyer(scene_prompt=asked))


def test_what_else_is_out_of_scope() -> None:
    assert takes_free_design(flyer()) and takes_free_design(flyer(ContentFormat.STORY_9_16))
    assert takes_free_design(_my_photo())
    assert not takes_free_design(flyer(ContentFormat.FEED_1_1))
    assert not takes_free_design(flyer(ContentFormat.REELS_9_16))
    assert not takes_free_design(flyer(ad_mode=AdImageMode.BACKGROUND, background_key="b.jpg"))
    carousel = flyer().model_copy(update={"kind": ContentKind.CAROUSEL})
    assert not takes_free_design(carousel)


# -- the owner's own photo and the other size -----------------------------------------------------


def test_the_owner_s_photo_is_designed_too(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), YES, brief=_my_photo(ContentFormat.STORY_9_16))
    [write] = piece.passes(JsonCheckpoints()).media
    assert write.params["composer"] == FREE_DESIGN and (write.width, write.height) == (1080, 1920)
    assert piece.drawer.requests[0].format == "9:16"


def test_the_owner_s_photo_falls_back_to_today_s_with_its_notice(monkeypatch) -> None:
    piece = Piece(monkeypatch, "no", brief=_my_photo())
    assert _fallback(piece.passes(JsonCheckpoints()))["code"] == "no_design"


# -- one call per pass, and never the same one twice ----------------------------------------------


def test_a_pass_makes_one_call_or_one_drawing(monkeypatch) -> None:
    piece, rows = Piece(monkeypatch, _html(GOOD), YES), JsonCheckpoints()
    made = []
    for _ in range(4):
        with pytest.raises(FreeWait):
            piece.in_queue(rows)
        made.append([len(piece.designer.asked), len(piece.drawer.requests)])
        made[-1].append(len(piece.designer.checks))
    # each pass adds ONE thing: a call, a drawing, the reading of its texts, a call
    assert made == [[1, 0, 0], [1, 1, 0], [1, 1, 1], [2, 1, 1]]
    assert piece.in_queue(rows).media[0].params["composer"] == FREE_DESIGN
    assert len(piece.drawer.requests) == 1  # drawn once, too
    # every pass counted everything spent so far; the last one says it all
    row = rows.rows[design_step(0, 0)]
    assert row["result"]["usd"] == str(ANSWER_USD) and row["result"]["usage"]["output_tokens"]


class Killed(BaseException):
    """The process died."""


def test_dying_between_the_answer_and_its_save_keeps_the_hold_and_never_pays_again(
    monkeypatch,
) -> None:
    piece, rows = Piece(monkeypatch, _html(GOOD), _html(GOOD), YES), JsonCheckpoints()
    save = rows.complete_step
    monkeypatch.setattr(rows, "complete_step", lambda *a, **k: (_ for _ in ()).throw(Killed()))
    with pytest.raises(Killed):
        piece.in_queue(rows)
    monkeypatch.setattr(rows, "complete_step", save)
    outcome = piece.passes(rows)
    missed = _fallback(outcome)
    assert len(piece.designer.asked) == 1  # not sent again, and nothing to go on with
    assert Decimal(missed["unconfirmed_usd"]) > 0 and missed["usd"] == "0"
    assert missed["detail"] == "call_unknown" and _spent(outcome) == 0


def test_an_unknown_answer_of_a_review_leaves_the_good_drawing(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), TimeoutError("no reply"), YES)
    spec = piece.passes(JsonCheckpoints()).media[0].layer.spec
    assert len(piece.designer.asked) == 2
    assert spec["stopped"] == "call_unknown" and Decimal(spec["unconfirmed_usd"]) > 0
    assert Decimal(spec["usd"]) < Decimal("0.13")


def test_dying_before_the_call_sends_it_then(monkeypatch) -> None:
    piece, rows = Piece(monkeypatch, _html(GOOD), YES), JsonCheckpoints()
    intent = rows.intent
    monkeypatch.setattr(rows, "intent", lambda *a: (_ for _ in ()).throw(Killed()))
    with pytest.raises(Killed):
        piece.in_queue(rows)
    monkeypatch.setattr(rows, "intent", intent)
    assert piece.designer.asked == []
    assert piece.passes(rows).media[0].params["composer"] == FREE_DESIGN


def test_dying_while_drawing_draws_again_and_pays_nothing(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), YES, drawer=Drawer(Killed()))
    rows = JsonCheckpoints()
    with pytest.raises(FreeWait):
        piece.in_queue(rows)
    with pytest.raises(Killed):
        piece.in_queue(rows)
    assert piece.passes(rows).media[0].params["composer"] == FREE_DESIGN
    assert len(piece.designer.asked) == 2 and len(piece.drawer.requests) == 2


def test_a_worker_told_to_stop_sends_nothing(monkeypatch) -> None:
    piece, rows = Piece(monkeypatch, _html(GOOD)), JsonCheckpoints()

    def stopping(_run: Any) -> None:
        raise WorkerStopping("deploy")

    with monkeypatch.context() as patched:
        patched.setattr(pipeline, "refuse_if_stopping", stopping)
        with pytest.raises(WorkerStopping):
            piece.in_queue(rows)
    assert piece.designer.asked == [] and rows.rows[design_step(0, 0)]["error"] is None


def test_a_refusal_of_the_service_is_tried_again_later(monkeypatch) -> None:
    piece = Piece(monkeypatch, _failure(529), _failure(429), _html(GOOD), YES)
    rows = JsonCheckpoints()
    outcome = piece.passes(rows)
    assert outcome.media[0].params["composer"] == FREE_DESIGN
    assert outcome.media[0].layer.spec["unconfirmed_usd"] == "0"
    assert len(piece.designer.asked) == 4


def test_three_refusals_end_the_design_with_nothing_spent(monkeypatch) -> None:
    piece = Piece(monkeypatch, *[_failure(529)] * 3)
    missed = _fallback(piece.passes(JsonCheckpoints()))
    assert (missed["detail"], missed["usd"], missed["unconfirmed_usd"]) == (
        "call_refused",
        "0",
        "0",
    )


def test_it_waits_between_two_refusals(monkeypatch) -> None:
    piece, rows = Piece(monkeypatch, _failure(529), _html(GOOD), YES), JsonCheckpoints()
    for _ in range(3):  # the clock does not move
        with pytest.raises(FreeWait):
            piece.in_queue(rows)
    assert len(piece.designer.asked) == 1


# -- the money ------------------------------------------------------------------------------------


def test_the_cap_is_never_passed_and_the_last_good_drawing_is_used(monkeypatch) -> None:
    """Every answer fills what it was allowed: the next one is not sent."""
    held: list[int] = []

    class Long(Designer):
        def create(self, **kwargs: Any) -> Any:
            if kwargs["model"] == MODEL.model_id:
                held.append(kwargs["max_tokens"])
                tokens = min(kwargs["max_tokens"], 10_000 if len(held) == 2 else 16_000)
                self.script[0] = _answer(self.script[0], tokens=tokens)
            return super().create(**kwargs)

    piece = Piece(monkeypatch)
    piece.designer = Long(*[_html(GOOD + f"<p>Ven {w}</p>") for w in ("hoy", "ya", "aquí", "acá")])
    piece.producer._free_client = piece.designer
    spec = piece.passes(JsonCheckpoints()).media[0].layer.spec
    assert spec["stopped"] == "piece_cap" and held[:2] == [16_000, 16_000]
    assert 6_000 <= held[2] < 16_000
    assert Decimal(spec["usd"]) + Decimal(spec["unconfirmed_usd"]) <= PIECE_USD
    assert len(held) == 3


def test_a_call_and_its_save_fit_in_the_stop_of_the_worker() -> None:
    compose_file = Path(__file__).parents[3] / "deploy/docker-compose.prod.yml"
    worker = compose_file.read_text().split("\n  creative-worker:\n    <<:")[1]
    grace = int(re.search(r"stop_grace_period: (\d+)s", worker)[1])  # type: ignore[index]
    waits = free_run.call_timeout()
    call = waits.connect + waits.write + waits.read + waits.pool  # type: ignore[operator]
    assert call <= grace - 20  # what is left saves the answer
    # a worst answer held whole, and then the reading of the page, are still of the cap
    assert worst_turn_usd(MODEL.model_id, 20_000, MAX_TOKENS) + CHECK_USD <= PIECE_USD


def _real_client(monkeypatch, answer: Callable[[Any], Any]) -> Any:
    """The client the product makes for itself, over a network that is not there."""
    import anthropic
    import httpx2  # the SDK's own HTTP stack

    made = anthropic.Anthropic

    def offline(**kwargs: Any) -> Any:
        transport = httpx2.MockTransport(answer)
        return made(**kwargs, http_client=anthropic.DefaultHttpxClient(transport=transport))

    monkeypatch.setattr(anthropic, "Anthropic", offline)
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test")
    piece = free_run._Piece(SimpleNamespace(), None, None, None, None)  # type: ignore[arg-type]
    return piece.client


def test_the_real_client_takes_that_time_and_sends_a_call(monkeypatch) -> None:
    """A fake client takes any timeout; the SDK refuses one that is not of its own HTTP stack."""
    import httpx2

    sent: list[Any] = []

    def answer(request: Any) -> Any:
        sent.append(request)
        if request.url.path.endswith("/count_tokens"):
            return httpx2.Response(200, json={"input_tokens": 7})
        block = {"type": "text", "text": "hola"}
        usage = {"input_tokens": 7, "output_tokens": 1}
        return httpx2.Response(
            200,
            json={
                "id": "m",
                "type": "message",
                "role": "assistant",
                "model": MODEL.model_id,
                "content": [block],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": usage,
            },
        )

    client = _real_client(monkeypatch, answer)
    asked = {"model": MODEL.model_id, "messages": [{"role": "user", "content": "hola"}]}
    counted = client.messages.count_tokens(**asked, timeout=free_run.COUNT_SECONDS)
    said = client.messages.create(**asked, max_tokens=MAX_TOKENS)
    assert (counted.input_tokens, said.content[0].text) == (7, "hola")
    assert client.max_retries == 0
    waits = [request.extensions["timeout"] for request in sent]
    assert waits[1] == {"connect": 10, "read": 240, "write": 20, "pool": 10}
    assert set(waits[0].values()) == {free_run.COUNT_SECONDS}


@pytest.mark.parametrize(
    ("error", "said"),
    [("ReadTimeout", "APITimeoutError"), ("ConnectError", "APIConnectionError")],
)
def test_an_error_of_the_network_is_a_call_nobody_can_account_for(monkeypatch, error, said) -> None:
    import httpx2

    def answer(request: Any) -> Any:
        raise getattr(httpx2, error)("no", request=request)

    client = _real_client(monkeypatch, answer)
    with pytest.raises(Exception) as caught:  # noqa: PT011 - its name is what is checked
        client.messages.create(model=MODEL.model_id, max_tokens=9, messages=[])
    steps = free_run.Steps(clock=lambda: datetime.now(UTC), book=lambda _: None)
    assert steps._failure(caught.value) == {"status": "unknown", "detail": said}


def test_a_month_with_no_room_goes_straight_to_today_s_piece(monkeypatch) -> None:
    piece = Piece(monkeypatch)
    outcome = free_run.draw_freely(
        piece.producer,
        tenant_id=TENANT_ID,
        draft_id=uuid4(),
        brief=piece.brief,
        copy=None,  # type: ignore[arg-type]
        kit=piece.kit,
        brand_name="",
        logo_key=None,
        save=None,  # type: ignore[arg-type]
        usage=[],
        budget=BudgetContext(remaining_usd=Decimal("1.40"), hard_stop=True),
    )
    assert outcome == free_run.FreeOutcome(params={FREE_PATH_PARAM: "no_month_room"})
    assert piece.designer.asked == []


# -- the render service ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "failure",
    [_ran("timeout"), _ran("internal_error"), FreeStillRefused("invalid_parameters", 400, "no")],
)
def test_a_page_too_heavy_is_told_to_the_model_and_not_drawn_again(monkeypatch, failure) -> None:
    piece = Piece(monkeypatch, _html(GOOD), _html(GOOD + "<p>Ven hoy</p>"), YES)
    piece.drawer.script = [failure]
    assert piece.passes(JsonCheckpoints()).media[0].layer.spec["round"] == 1
    assert free_run.NOT_DRAWN in piece.designer.said(1) and len(piece.drawer.requests) == 2


def test_a_file_that_did_not_load_is_drawn_once_more(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), YES)
    piece.drawer.script = [_ran("dependency_failed")]
    rows = JsonCheckpoints()
    assert piece.passes(rows).media[0].layer.spec["round"] == 0
    assert rows.rows[draw_step(0, 0)]["result"]["status"] == "again"
    assert [r.attempt for r in piece.drawer.requests] == [0, 1]


def test_the_piece_waits_for_a_service_that_does_not_answer(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), YES)
    piece.drawer.script = [RenderUnavailable("down")] * 3
    assert piece.passes(JsonCheckpoints()).media[0].params["composer"] == FREE_DESIGN
    assert len(piece.designer.asked) == 2


def test_a_busy_service_is_not_a_bad_design(monkeypatch) -> None:
    """The job is in line behind others: the same one is asked for again, with no new round."""
    piece = Piece(monkeypatch, _html(GOOD), YES)
    piece.drawer.script = [RenderPending("pending", 503, "in line")] * 4
    write = piece.passes(JsonCheckpoints()).media[0]
    assert write.params["composer"] == FREE_DESIGN and write.layer.spec["round"] == 0
    assert len(piece.designer.asked) == 2
    assert len({request.job_id() for request in piece.drawer.requests}) == 1


def test_two_short_outages_far_apart_never_lose_the_piece(monkeypatch) -> None:
    down = RenderUnavailable("down")
    piece = Piece(monkeypatch, _html(GOOD), _html(GOOD + "<p>Ven hoy</p>"), YES)
    piece.drawer.script = [*[down] * 6, (), *[down] * 6, ()]
    rows = JsonCheckpoints()
    spec = piece.passes(rows, limit=40).media[0].layer.spec
    assert (spec["round"], spec["approved_round"]) == (1, 1) and piece.count > 12
    # the clock of today's pictures was never started
    assert compose_run.FIRST_FAILURE_STEP not in rows.rows


def test_while_it_is_down_it_is_tried_once_in_each_backoff(monkeypatch) -> None:
    piece, rows = Piece(monkeypatch, _html(GOOD), YES), JsonCheckpoints()
    piece.drawer.script = [RenderUnavailable("down")] * 2
    for _ in range(5):  # the clock does not move
        with pytest.raises(FreeWait):
            piece.in_queue(rows)
    assert len(piece.drawer.requests) == 1
    piece.now += compose_run.OUTAGE_BACKOFF
    for _ in range(3):
        with pytest.raises(FreeWait):
            piece.in_queue(rows)
    assert len(piece.drawer.requests) == 2


@pytest.mark.parametrize("queue", [True, False])
def test_an_outage_with_no_end_is_today_s_piece_and_not_a_failure(monkeypatch, queue: bool) -> None:
    piece = Piece(monkeypatch, _html(GOOD))
    piece.drawer.script = [RenderUnavailable("down")] * 30
    missed = _fallback(piece.passes(JsonCheckpoints()) if queue else piece.make())
    assert missed["code"] == "render_down" and len(piece.designer.asked) == 1
    assert (10 <= len(piece.drawer.requests) <= 14) is queue


def test_an_outage_with_no_end_in_a_review_leaves_the_good_drawing(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), _html(GOOD + "<p>Ven hoy</p>"))
    piece.drawer.script = [(), *[RenderUnavailable("down")] * 30]
    spec = piece.passes(JsonCheckpoints()).media[0].layer.spec
    assert (spec["round"], spec["stopped"]) == (0, "render_down")


def _http_500() -> RenderServiceError:
    return RenderServiceError("internal_error", 500, "the service broke")


def test_a_500_of_the_service_is_waited_and_not_paid_for(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), YES)
    piece.drawer.script = [_http_500()] * 3
    spec = piece.passes(JsonCheckpoints()).media[0].layer.spec
    assert (spec["round"], spec["approved_round"]) == (0, 0)
    assert len(piece.designer.asked) == 2 and len(piece.drawer.requests) == 4


def test_a_page_that_always_gives_500_ends_by_the_clock(monkeypatch) -> None:
    start = Piece(monkeypatch, _html(GOOD))
    start.drawer.script = [_http_500()] * 60
    began = start.now
    missed = _fallback(start.passes(JsonCheckpoints()))
    assert missed["code"] == "render_down" and len(start.designer.asked) == 1
    assert compose_run.OUTAGE_WINDOW <= start.now - began <= timedelta(minutes=15)

    review = Piece(monkeypatch, _html(GOOD), _html(GOOD + "<p>Ven hoy</p>"))
    review.drawer.script = [(), *[_http_500()] * 60]
    spec = review.passes(JsonCheckpoints()).media[0].layer.spec
    assert (spec["round"], spec["stopped"]) == (0, "render_down")
    assert len(review.designer.asked) == 2


# -- which way each piece went --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"scene_prompt": "Un shawarma sobre una mesa de madera"}, "scene"),
        ({"brand_element_keys": (KEY,)}, "brand_element"),
        ({"background_key": KEY}, "background"),
        ({"scene_prompt": "Shawarma con su precio"}, None),
    ],
)
def test_why_a_piece_cannot_be_designed_freely(change: dict[str, Any], why: str | None) -> None:
    assert why_not_free(flyer(**change)) == why


def test_every_piece_says_which_way_it_went(monkeypatch, caplog) -> None:
    caplog.set_level("INFO", logger=free_run.__name__)

    def path(piece: Piece, rows: JsonCheckpoints | None = None) -> str:
        caplog.clear()
        params = piece.passes(rows or JsonCheckpoints()).media[0].params
        lines = [r.getMessage() for r in caplog.records if "free_design.path" in r.getMessage()]
        assert len(lines) == 1 and f"path={params[FREE_PATH_PARAM]} " in lines[0]
        return params[FREE_PATH_PARAM]

    assert path(Piece(monkeypatch, _html(GOOD), YES)) == FREE_DESIGN
    assert path(Piece(monkeypatch, *[_html(BAD)] * 4)) == "no_design"
    scene = Piece(monkeypatch, brief=flyer(scene_prompt="Un shawarma sobre una mesa de madera"))
    write = scene.passes(JsonCheckpoints()).media[0]
    assert write.params[FREE_PATH_PARAM] == "scene"
    assert FREE_FALLBACK_PARAM not in write.params and free_design_notice([write]) is None


# -- another version ------------------------------------------------------------------------------


def test_another_version_that_fails_keeps_the_free_design_they_see(monkeypatch) -> None:
    piece = Piece(monkeypatch, *[_html(BAD)] * 4)
    piece.context.free = True
    outcome = piece.passes(JsonCheckpoints(), revision=2)
    assert outcome.failure is not None and outcome.media == ()
    assert outcome.cause == FREE_CAUSE + "no_design" and kept_step(outcome.cause) == KEPT_AGAIN_STEP
    assert _spent(outcome) == 4 * ANSWER_USD


def test_another_version_of_today_s_piece_falls_back_to_today_s(monkeypatch) -> None:
    piece = Piece(monkeypatch, *[_html(BAD)] * 4)
    assert _fallback(piece.passes(JsonCheckpoints(), revision=2))["code"] == "no_design"


# -- two businesses, and data that changes --------------------------------------------------------


def test_only_the_business_with_the_switch_and_with_its_own_data(monkeypatch) -> None:
    piece = Piece(monkeypatch, _html(GOOD), YES)
    assert free_run.free_design_on(TENANT_ID) and not free_run.free_design_on(OTHER)
    booked: list[Any] = []
    monkeypatch.setattr("qualify_api.claude_tools._consumption_sink", booked.append)
    piece.passes(JsonCheckpoints())
    assert booked and {str(row.attribution.tenant_id) for row in booked} == {str(TENANT_ID)}


def test_the_photo_changed_midway_ends_the_design(monkeypatch) -> None:
    piece, rows = Piece(monkeypatch, _html(GOOD)), JsonCheckpoints()
    with pytest.raises(FreeWait):
        piece.in_queue(rows)
    piece.files.files[KEY] = _png((0, 0, 0))
    assert _fallback(piece.passes(rows))["code"] == "file_changed"


def test_every_pass_designs_with_the_data_of_the_first(monkeypatch) -> None:
    piece, rows = Piece(monkeypatch, _html(GOOD), YES), JsonCheckpoints()
    with pytest.raises(FreeWait):
        piece.in_queue(rows)
    piece.products = (replace(CHAIR, price_text="$30.000"),)
    spec = piece.passes(rows).media[0].layer.spec
    assert spec["facts"]["precio"] == "$22.000"
    assert rows.rows[DECISION_STEP]["request"]["facts"]["precio"] == "$22.000"
    assert rows.rows[claims_step(0, 0)]["result"]["status"] == "answered"


def test_the_notice_of_old_data_reads_a_free_design(monkeypatch) -> None:
    page = "<div><p>{{horario}}</p><p>{{direccion}}</p><p>{{precio}}</p></div>"
    piece = Piece(monkeypatch, _html(page), YES)
    [write] = piece.passes(JsonCheckpoints()).media
    spec = write.layer.spec
    assert outdated_kinds([spec], hours=FACTS.hours, location=FACTS.location) == set()
    assert outdated_kinds([spec], hours="otro", location=FACTS.location) == {"hours"}
    assert outdated_kinds([spec], hours=FACTS.hours, location=None) == {"location"}
    assert printed_price(write.params, spec, styled=False) == (CHAIR.product_id, "$22.000")
