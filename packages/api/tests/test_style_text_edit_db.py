"""`db`-marked tests of «Cambiar textos» on an image drawn with the brand's style (m-25192166):
the piece's own version, cutout, photo and logo whatever the brand uses now; only texts that fit
and that the owner's data proves; the approval of what was seen. The render service and Haiku are
fakes, and no image model nor creation is ever asked."""

from __future__ import annotations

import copy
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx2
import pytest
from anthropic import Anthropic
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.slots import SlotKind, read_recipe
from qualify_creative.render.brand_still import BrandStillRefused
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import func, select, text, update

from qualify_api import claude_tools, consumption
from qualify_api.catalog.models import BrandProduct
from qualify_api.consumption.models import ConsumptionLedger
from qualify_api.creative import models as orm
from qualify_api.creative.brand_style import StyleAssetGone
from qualify_api.creative.fsm import APPROVED, GENERATED
from qualify_api.creative.image_pipeline import (
    layer,
    style_check,
    style_checked_texts,
    style_layer,
    style_notices,
    style_run,
    style_text_edit,
    text_edit,
)
from qualify_api.creative.image_pipeline.style_checked_texts import CHECKED_KEY
from qualify_api.creative.image_pipeline.style_layer import drawable_document
from qualify_api.creative.layer_store import OWNER_EDIT
from qualify_api.creative.media import MediaOutcome
from qualify_api.creative.service import ContentService
from qualify_api.creative.service import _brief_row as brief_row

from .test_image_style_run import (
    CUT_BYTES,
    LOGO_BYTES,
    Scene,
    Still,
    idea_scene,
    on,  # noqa: F401 - autouse
)
from .test_image_style_run_db import _chair, _library_style, _scene
from .test_piece_style_db import (
    _cutout,
    _draft,
    _finish,
    _layers,
    _use,
    _version,
    world,  # noqa: F401 - a fixture
)
from .test_style_layer import FakeClient, a_label
from .test_style_layer_formats import _with_library
from .test_text_edit_db import Business, _approve, _event, _seen, _shown, _state
from .test_v9_flyer_consumer import PHOTO, no_generation  # noqa: F401 - autouse

pytestmark = pytest.mark.db

LINE_1, LINE_2 = "product.title#0", "product.title#1"
#: 21 letters, one word, none of them narrow
_WIDE = "Mammothwommwmammommaw"
BODY, BIG, SMALL = "product.description#0", "product.stamp#0", "product.stamp#1"


class Piece:
    """One styled publication, generated and stored, and the service its screen talks to."""

    def __init__(self, w: Business, scene: Scene, outcome: MediaOutcome) -> None:
        self.w, self.scene = w, scene
        with tenant_session(w.tenant) as session:
            brief = brief_row(w.tenant, w.user, scene.brief)
            session.add(brief)
            session.flush()
            session.get(orm.ContentDraft, scene.draft).brief_id = brief.id
        self.variant = _finish(w, scene.draft, *outcome.media)
        self.draft = scene.draft
        self.kit = scene.kit
        self.haiku = FakeClient()
        scene.producer._text_check_client = lambda: self.haiku
        scene.producer._router = None  # an image model asked for would break here
        self.still = scene.producer._style_composer = Still()
        self.service = ContentService(
            router=None,
            pricing=None,
            credentials=None,
            voice_service=None,
            brand_service=SimpleNamespace(kit=lambda **_: self.kit),
            media=scene.producer,
        )

    @property
    def layer(self) -> orm.PieceLayer:
        return _layers(self.w, self.draft)[-1]

    def edit(self, texts: dict[str, str], layer: UUID | None = None, position: int = 0) -> Any:
        return self.service.edit_image_text(
            tenant_id=self.w.tenant,
            draft_id=self.draft,
            position=position,
            layer_id=layer or self.layer.id,
            texts=texts,
            user_id=self.w.user,
        )

    def refused(self, texts: dict[str, str]) -> str:
        """The sentence the owner reads; the publication is exactly as it was."""
        before, layers = _state(self.w, self.draft), len(_layers(self.w, self.draft))
        with pytest.raises(text_edit.TextEditRefused) as said:
            self.edit(texts)
        assert len(_layers(self.w, self.draft)) == layers
        after = _state(self.w, self.draft)
        for state in (before, after):
            state.params.pop(CHECKED_KEY, None)  # what the checker read, for the next time
        assert (after.key, after.status, after.params) == (before.key, before.status, before.params)
        return str(said.value)


@pytest.fixture(autouse=True)
def fake_jpeg(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(style_text_edit, "to_meta_jpeg", lambda data: data)
    return


@pytest.fixture
def piece(world, monkeypatch) -> Piece:  # noqa: F811
    w = world["a"]
    _library_style(w)
    _product, key = _chair(w)
    scene = _scene(monkeypatch, w, key)
    return Piece(w, scene, scene.make())


# -- what is offered -----------------------------------------------------------------------


def test_the_fields_are_the_recipe_s_with_their_limits(piece: Piece) -> None:
    [slide] = _shown(piece.service, piece.w, piece.draft)
    fields = {s.name: s for s in slide.slots}
    assert [(fields[n].label, fields[n].value) for n in (LINE_1, LINE_2, BODY, BIG, SMALL)] == [
        ("Título, línea 1", "Silla Nogal"),
        ("Título, línea 2", "para leer"),
        ("Texto", "Con asiento ancho y respaldo curvo."),
        ("Sello, texto grande", "45"),
        ("Sello, texto pequeño", "cm"),
    ]
    assert [fields[n].max_chars for n in (BIG, SMALL)] == [6, 10]
    assert all(f.max_chars >= len(f.value) and f.max_chars for f in fields.values())
    assert [n for n, f in fields.items() if f.required] == [LINE_1]
    # the price is the owner's datum: said, never a field
    assert slide.price == "product" and not any("price" in name for name in fields)
    assert slide.layer_id == piece.layer.id and not slide.one_of


def test_a_title_takes_what_the_letters_of_its_style_take(piece: Piece) -> None:
    """The estimate the writer keeps to is shorter: the owner may use the real room, and what the
    field says is what the server takes."""
    [slide] = _shown(piece.service, piece.w, piece.draft)
    first, second = (next(s for s in slide.slots if s.name == n) for n in (LINE_1, LINE_2))
    producer = piece.scene.producer
    design = style_text_edit.read_design(producer, piece.w.tenant, _slide(piece))
    [title] = design.slots.of(SlotKind.HEADLINE)
    assert first.max_chars == second.max_chars > title.maximum
    usual = style_text_edit._USUAL_WORDS[: first.max_chars].strip()
    over = piece.refused({LINE_2: "a" * (second.max_chars + 1)})
    assert over == f"Título, línea 2: admite como máximo {second.max_chars} caracteres."
    assert piece.edit({LINE_2: usual}).changed


def test_the_words_of_the_design_that_the_piece_left_out_stay_out(piece: Piece) -> None:
    """The piece does not have the product's warning: nor do they come back with another text."""
    slide = _slide(piece)

    def words(spec: dict[str, Any]) -> tuple[str, ...]:
        kept = replace(slide, spec=spec)
        design = style_text_edit.read_design(piece.scene.producer, piece.w.tenant, kept)
        assert design.slots.written == before.slots.written
        return design.slots.fixed_texts

    before = style_text_edit.read_design(piece.scene.producer, piece.w.tenant, slide)
    assert words(dict(slide.spec)) == before.slots.fixed_texts != ()
    assert words({**slide.spec, style_layer.NO_FIXED_TEXTS: True}) == ()


def test_a_style_with_its_own_font_file_keeps_the_estimate(piece: Piece) -> None:
    design = style_text_edit.read_design(piece.scene.producer, piece.w.tenant, _slide(piece))
    document = copy.deepcopy(dict(design.document))
    document["typography"]["display"]["src"] = "t/x/font.woff2"
    [title] = design.slots.of(SlotKind.HEADLINE)
    content = _slide(piece).spec["content"]
    own = replace(design, document=document)
    assert style_text_edit._limits(own, content, title) == (title.maximum,) * 2


# -- the piece's own style, never the one in use --------------------------------------------


def test_new_words_are_drawn_with_everything_the_piece_pinned(piece: Piece, monkeypatch) -> None:
    w, root, first = piece.w, piece.layer, _state(piece.w, piece.draft)
    drawn_before = copy.deepcopy(root.spec)
    # since then: another style, another logo, another price, and the switch off
    _use(w, _version(w))
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    new_logo = f"t/{w.tenant}/brand/new-logo.png"
    piece.scene.files.files[new_logo] = b"\x89PNG\r\n\x1a\n another logo"
    piece.kit = piece.kit.model_copy(update={"logo_asset_key": new_logo})
    with tenant_session(w.tenant) as session:
        session.scalar(select(BrandProduct)).price_amount = Decimal("30000")
    paid = _usage(w, piece.draft)

    [slide] = _shown(piece.service, w, piece.draft)
    result = piece.edit({LINE_1: "Tu Silla Nogal", LINE_2: "para leer"})

    assert result.changed and slide.price == "product"
    [request] = piece.still.requests
    assert UUID(request.style_version_id) == root.style_version_id
    product = request.content["product"]
    assert product["title"] == "Tu Silla Nogal|para leer" and product["price"]["amount"] == "22.000"
    expected = copy.deepcopy(drawn_before["content"])
    expected["product"]["title"] = "Tu Silla Nogal|para leer"
    assert request.content == expected
    assert sorted(piece.still.assets[0].values()) == sorted([PHOTO, LOGO_BYTES])
    edited = piece.layer
    assert (edited.source, edited.parent_layer_id, edited.created_by) == (
        OWNER_EDIT,
        root.id,
        w.user,
    )
    for pin in (
        "style_version_id",
        "recipe_variant_id",
        "recipe_library_version",
        "cutout_id",
        "version_id",
        "layout_id",
    ):
        assert getattr(edited, pin) == getattr(root, pin), pin
    assert edited.spec == {**drawn_before, "content": expected}
    now = _state(w, piece.draft)
    assert f"/{edited.id}/" in now.key  # a change never writes over another one's file
    assert now.key != first.key and piece.scene.files.files[now.key].startswith(b"styled:")
    assert first.key in piece.scene.files.files  # the version before is not touched
    assert first.params["price_product_id"]
    kept = (
        "composer",
        "catalog_price_label",
        "price_product_id",
        "price_status",
        "base_sha256",
        "printed",
    )
    assert {k: now.params[k] for k in kept} == {k: first.params[k] for k in kept}
    assert now.params["layer_source"] == OWNER_EDIT
    assert now.params["text_check"]["model_id"] == "claude-haiku-5-5"
    assert Decimal(now.params["text_check"]["cost_usd"]) < style_text_edit.CHECK_BUDGET_USD
    # no creation, no image model, and the reel of costs of the generation is as it was
    assert _usage(w, piece.draft) == paid and len(piece.scene.vendor.requests) == 1


def _usage(w: Business, draft: UUID) -> int:
    with tenant_session(w.tenant) as session:
        event = orm.CreativeUsageEvent
        return session.scalar(
            select(func.count()).select_from(event).where(event.draft_id == draft)
        )


def test_an_edit_draws_the_cutout_the_piece_was_made_with(world, monkeypatch) -> None:  # noqa: F811
    """It draws no photo at all: losing the photo behind it takes nothing from the owner."""
    w = world["a"]
    version, cutout = _library_style(w), _cutout(w)
    with tenant_session(w.tenant) as session:
        row = session.scalar(select(BrandProduct))
        row.name, row.description = "Silla Nogal", "Asiento de 45 cm, ancho, respaldo curvo."
        row.price_amount, row.price_currency = Decimal("22000"), "COP"
        key, stored = session.execute(
            text("SELECT source_object_key, object_key FROM product_media_cutouts")
        ).one()
    scene = _scene(monkeypatch, w, key)
    scene.files.files[stored] = CUT_BYTES
    piece = Piece(w, scene, scene.make())
    assert piece.layer.cutout_id == cutout
    for name in [n for n in scene.files.files if "/base/" in n or n == key]:
        del scene.files.files[name]
    with tenant_session(w.tenant) as session:  # and the owner withdrew it since
        session.execute(text("UPDATE product_media_cutouts SET status = 'retired'"))
    assert _shown(piece.service, w, piece.draft)
    assert piece.edit({LINE_2: ""}).changed
    assert sorted(piece.still.assets[0].values()) == sorted([CUT_BYTES, LOGO_BYTES])
    assert (piece.layer.cutout_id, piece.layer.style_version_id) == (cutout, version)
    assert piece.layer.spec["content"]["product"]["title"] == "Silla Nogal"


# -- what is refused, and why ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("texts", "said"),
    [
        (
            {LINE_1: "", LINE_2: ""},
            "Título: este diseño lo necesita. Escribe al menos una palabra.",
        ),
        (
            {LINE_1: "…", LINE_2: "!"},
            "Título: este diseño lo necesita. Escribe al menos una palabra.",
        ),
        ({LINE_1: "Una silla con un nombre larguísimo"}, "Título, línea 1: admite como máximo"),
        ({BODY: "Por solo $18.000."}, "Texto: no escribas precios aquí"),
        ({BODY: "Escribe al 300 123 4567."}, "Texto: no escribas teléfonos."),
        ({BODY: "Mira www.ejemplo.com hoy."}, "Texto: no uses símbolos como"),
        ({BODY: "Con [asiento] ancho."}, "Texto: no uses símbolos como"),
        ({LINE_1: "Silla|Nogal", LINE_2: "ya"}, "Título: no uses símbolos como"),
        ({LINE_2: "para|leer"}, "Título: no uses símbolos como"),
        ({BIG: "4|5"}, "Sello: no uses símbolos como"),
        ({BIG: ""}, "Sello: escribe también el texto grande, o deja los dos vacíos."),
        ({LINE_1: "¡Silla!", LINE_2: "¡Nogal!"}, "«¡…!»"),
        (
            {BODY: "Envío gratis a todo el país."},
            "no está en los datos de tu negocio. Escribe otra cosa o, si es cierto, agrégalo con "
            "esas mismas palabras a la descripción de tu producto en Galería y vuelve a guardar.",
        ),
    ],
)
def test_a_refusal_names_the_text_and_why(piece: Piece, texts: dict[str, str], said: str) -> None:
    refused = piece.refused(texts)
    assert said in refused and piece.still.requests == []
    free = "datos de tu negocio" not in said
    assert len(piece.haiku.checks) == (0 if free else 1)  # the free rules go first
    if not free:
        assert refused.startswith("Texto: «Envío gratis")


def test_the_description_is_offered_only_when_it_is_read(piece: Piece, monkeypatch) -> None:
    """Two alike products and no price: neither description is in the evidence."""
    resolve = style_text_edit.layer_run.resolve_piece_price

    def two_alike(products: Any, **kwargs: Any) -> Any:
        found, price = resolve(products, **kwargs)
        return (*found, *found), replace(price, product_id=None)

    monkeypatch.setattr(style_text_edit.layer_run, "resolve_piece_price", two_alike)
    said = piece.refused({BODY: "Envío gratis a todo el país."})
    assert said.endswith("no está en los datos de tu negocio. Escribe otra cosa.")


def test_a_text_with_no_room_in_the_design_is_refused_before_the_check(
    piece: Piece, monkeypatch
) -> None:
    """`content_problems` measures it; only the text it is about is named."""
    monkeypatch.setattr(
        style_text_edit,
        "content_problems",
        lambda _document, _recipe, content: ["too wide"] if "ancha" in str(content) else [],
    )
    refused = piece.refused({BODY: "Una silla ancha.", LINE_2: "para ti"})
    assert refused == f"Texto: {style_text_edit._TOO_LONG}"
    assert piece.haiku.checks == [] and piece.still.requests == []


def test_a_whole_name_that_does_not_fit_is_refused_before_the_check(
    piece: Piece, monkeypatch
) -> None:
    """Each line is short enough by its letters; the measure of the newest library says no."""
    read, document = style_text_edit.read_design, drawable_document(_with_library())

    def newest(*args: Any) -> style_text_edit.Design:
        system = BrandVisualSystem.model_validate(document)
        slots = read_recipe(system, "product_hero")
        return replace(read(*args), document=document, system=system, slots=slots)

    monkeypatch.setattr(style_text_edit, "read_design", newest)
    with tenant_session(piece.w.tenant) as session:
        session.scalar(select(BrandProduct)).name = f"Silla Nogal {_WIDE}"
    refused = piece.refused({LINE_1: "Silla Nogal", LINE_2: _WIDE})
    assert refused == f"Título: {style_text_edit._TOO_LONG}"
    assert piece.haiku.checks == [] and piece.still.requests == []


def test_a_name_without_its_end_is_refused_before_the_check(piece: Piece) -> None:
    """The product is called something else since: what the title says hides what it is."""
    with tenant_session(piece.w.tenant) as session:
        session.scalar(select(BrandProduct)).name = "Silla Nogal en chapilla laminada"
    assert piece.refused({LINE_2: "para ti"}) == (
        "Título: escribe completo el nombre «Silla Nogal en chapilla laminada» o no lo menciones."
    )
    assert piece.haiku.checks == [] and piece.still.requests == []


def test_a_price_of_several_products_brings_no_description(piece: Piece) -> None:
    """Two chairs with the same name and price: the description of one proves nothing."""
    with tenant_session(piece.w.tenant) as session:
        chair = session.scalar(select(BrandProduct))
        chair.description += f" {_CLAIM}"
        same = ("tenant_id", "brand_id", "name", "price_amount", "price_currency", "status")
        copied = {k: getattr(chair, k) for k in same if hasattr(chair, k)}
        other = BrandProduct(**copied, slug="otra", description="Asiento de 45 cm, de cuero.")
        session.add(other)
    data = _data(piece)
    assert "descripcion_del_producto" not in data and data["productos"] == ["Silla Nogal"]
    said = piece.refused({BODY: _CLAIM})
    assert said.endswith("no está en los datos de tu negocio. Escribe otra cosa.")


def test_only_the_texts_that_changed_are_read(piece: Piece) -> None:
    """What the piece already says is not judged again: the owner did not write it now."""
    with tenant_session(piece.w.tenant) as session:
        session.scalar(select(BrandProduct)).description = "Otra cosa."
    assert piece.edit({LINE_2: "para ti"}).changed
    [call] = piece.haiku.checks
    assert list(call["tools"][0]["input_schema"]["properties"]) == ["product__title"]


def test_the_brand_s_forbidden_words_hold(piece: Piece) -> None:
    piece.kit = piece.kit.model_copy(update={"banned_words": ("curvo",)})
    assert "Tu marca no permite decir «curvo»." in piece.refused({LINE_2: "de respaldo curvo"})


def test_without_the_check_nothing_changes(piece: Piece) -> None:
    piece.haiku.check = ConnectionError("down")
    assert piece.refused({LINE_2: "para ti"}) == style_text_edit.NOT_CHECKED_TEXT
    assert piece.still.requests == []
    piece.haiku = FakeClient()
    assert piece.edit({LINE_2: "para ti"}).changed  # «Inténtalo de nuevo» works


def test_a_text_that_does_not_fit_the_drawing_does_not_replace_the_image(piece: Piece) -> None:
    piece.still.script = [{"smallest_text_scale": 0.3}]
    assert piece.refused({LINE_2: "para ti"}) == f"Título: {style_text_edit._TOO_LONG}"
    piece.still.script = [{"smallest_text_scale": 0.3}]
    several = {LINE_2: "para ti", BODY: ""}
    assert piece.refused(several) == text_edit.DOES_NOT_FIT_TEXT
    piece.still.script = [{"price_drawn": False}]
    assert piece.refused({LINE_2: "para ti"}) == text_edit.PRICE_DOES_NOT_FIT_TEXT


@pytest.mark.parametrize(
    ("failure", "said"),
    [
        (ConnectionError("down"), text_edit.UNAVAILABLE_TEXT),
        (BrandStillRefused("invalid_parameters", 422, "no"), style_text_edit.NOT_DRAWN_TEXT),
    ],
)
def test_a_render_that_fails_leaves_the_image(piece: Piece, failure: Exception, said: str) -> None:
    piece.still.script = [failure]
    assert piece.refused({LINE_2: "para ti"}) == said


def test_a_letter_the_design_does_not_have_is_said(piece: Piece, monkeypatch) -> None:
    missing = {"missing_characters": ["Ω"]}
    real = piece.still.__call__
    piece.scene.producer._style_composer = lambda *a: replace(real(*a), report=missing)
    assert (
        piece.refused({LINE_2: "para Ω"}) == 'Tu letra no tiene el signo "Ω". Cámbialo o quítalo.'
    )


@pytest.mark.parametrize(
    ("role", "said"), [("photo", "Ya no tenemos la foto"), ("logo", "Ya no tenemos el logo")]
)
def test_a_file_that_is_gone_is_said(piece: Piece, role: str, said: str) -> None:
    [key] = [f["key"] for f in piece.layer.spec["files"].values() if f["role"] == role]
    held = piece.scene.files.files.pop(key)
    assert said in piece.refused({LINE_2: "para ti"})
    piece.scene.files.files[key] = held + b"changed"  # another file under its name
    assert said in piece.refused({LINE_2: "para ti"})


def test_a_file_the_layer_does_not_know_where_to_find_offers_nothing(
    piece: Piece, monkeypatch
) -> None:
    real = text_edit.leaf_of

    def without_a_key(session: Any, **where: Any) -> Any:
        leaf = real(session, **where)
        session.expunge(leaf)  # a layer is never rewritten
        files = copy.deepcopy(leaf.spec["files"])
        next(iter(files.values()))["key"] = None
        leaf.spec = {**leaf.spec, "files": files}
        return leaf

    monkeypatch.setattr(text_edit, "leaf_of", without_a_key)
    assert _shown(piece.service, piece.w, piece.draft) == ()
    assert piece.refused({LINE_2: "para ti"}) == text_edit.NOT_NOW_TEXT


def test_the_photos_of_the_style_are_drawn_and_said_when_gone(piece: Piece, monkeypatch) -> None:
    photo, key = str(uuid4()), "t/style/pattern.png"
    slide = _slide(piece)
    design = SimpleNamespace(document={"background": {"image": f"asset://{photo}"}})
    context = SimpleNamespace(files=lambda *_: {photo: key})
    monkeypatch.setattr(piece.scene.producer, "_style_context", context, raising=False)
    piece.scene.files.files[key] = b"\x89PNG\r\n\x1a\n a pattern"
    read = style_text_edit._files(piece.scene.producer, piece.w.tenant, slide, design)
    assert read[photo] == (piece.scene.files.files[key], "image/png")

    def gone(*_: Any) -> Any:
        raise StyleAssetGone("the style draws a medium that is gone")

    for broken in ("file", "medium"):
        if broken == "file":
            del piece.scene.files.files[key]
        else:
            context.files = gone
        with pytest.raises(text_edit.TextEditRefused, match="una de las fotos del diseño"):
            style_text_edit._files(piece.scene.producer, piece.w.tenant, slide, design)


# -- what proves a text ------------------------------------------------------------------------


def _slide(piece: Piece) -> Any:
    with tenant_session(piece.w.tenant) as session:
        return text_edit._slides(session, session.get(orm.ContentDraft, piece.draft))[0]


def _data(piece: Piece, **brief: Any) -> dict[str, Any]:
    producer, slide = piece.scene.producer, _slide(piece)
    design = style_text_edit.read_design(producer, piece.w.tenant, slide)
    said = piece.scene.brief.model_copy(update=brief)
    return style_text_edit._known(producer, piece.w.tenant, slide, design, said).evidence


def test_a_topic_proves_only_when_the_owner_typed_it(piece: Piece) -> None:
    """With a product or without it: a proposal of a model's, or a brief that does not say whose
    it is, proves nothing."""
    topic, media = "Envío gratis a todo el país", piece.scene.brief.media
    for product in (piece.scene.brief.product_ref, None):
        for typed, proves in (((topic,), True), ((), False), (None, False)):
            said = media.model_copy(update={"topic_typed": typed})
            data = _data(piece, topic=topic, media=said, product_ref=product)
            assert (topic in str(data)) is proves, (product, typed)


def test_the_price_that_proves_is_the_one_printed(piece: Piece) -> None:
    printed = _state(piece.w, piece.draft).params["catalog_price_label"]
    with tenant_session(piece.w.tenant) as session:
        session.scalar(select(BrandProduct)).price_amount = Decimal("30000")
    assert style_check.PRICE in (data := _data(piece))
    assert printed in str(data[style_check.PRICE])


def test_the_drawing_is_judged_with_the_library_the_piece_was_made_with(
    piece: Piece, monkeypatch
) -> None:
    judged: list[Any] = []
    real = style_text_edit.check_render

    def spy(*args: Any, **kwargs: Any) -> Any:
        judged.append(kwargs["library_version"])
        return real(*args, **kwargs)

    monkeypatch.setattr(style_text_edit, "check_render", spy)
    assert piece.edit({LINE_2: "para ti"}).changed
    assert judged == [piece.layer.recipe_library_version] and judged[0]


def test_the_render_service_is_asked_for_a_new_job_after_a_failed_one(monkeypatch) -> None:
    asked: list[dict[str, Any]] = []
    monkeypatch.setattr(
        style_text_edit, "compose_brand_still", lambda *_, **kwargs: asked.append(kwargs)
    )
    client = SimpleNamespace(bounded=lambda seconds: ("bounded", seconds))
    producer = SimpleNamespace(_remotion=SimpleNamespace(client=client))
    style_text_edit._composer(producer)(SimpleNamespace(), lambda _ref: None)
    assert asked[0]["renew_failed"] is True
    assert asked[0]["timeout_seconds"] == text_edit.RENDER_WAIT_SECONDS


# -- what a check costs --------------------------------------------------------------------------

_CLAIM = "Envío gratis a todo el país."


def _rows(w: Business) -> list[ConsumptionLedger]:
    with tenant_session(w.tenant) as session:
        rows = session.scalars(select(ConsumptionLedger).order_by(ConsumptionLedger.created_at))
        found = [row for row in rows if row.operation == style_checked_texts.FEATURE]
        session.expunge_all()
    return found


def _paid(w: Business, draft: UUID, times: int, *, at: datetime | None = None) -> None:
    """`times` checks of a publication, already in the ledger."""
    with tenant_session(w.tenant) as session:
        for _ in range(times):
            consumption.reserve(
                session,
                tenant_id=w.tenant,
                brand_id=w.brand,
                operation=style_checked_texts.FEATURE,
                provider=consumption.ANTHROPIC,
                model_id="m",
                idempotency_key=(key := str(uuid4())),
                metadata={"draft_id": str(draft)},
            )
            if at is not None:
                session.execute(
                    update(ConsumptionLedger)
                    .where(ConsumptionLedger.idempotency_key == key)
                    .values(created_at=at)
                )


def test_a_check_is_one_row_of_its_publication_from_before_the_call(
    piece: Piece, monkeypatch
) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", None)  # the real ledger
    asked: list[ConsumptionLedger] = []
    real = piece.haiku.check

    def answer(kwargs: Any) -> Any:
        asked.extend(_rows(piece.w))
        return real(kwargs)

    piece.haiku.check = answer
    assert piece.edit({LINE_2: "para ti"}).changed
    [before], [after] = asked, _rows(piece.w)
    assert before.id == after.id and before.cost_usd == 0 < after.cost_usd
    assert before.extra_metadata[consumption.RESERVED] is True
    assert consumption.RESERVED not in after.extra_metadata
    assert after.input_tokens > 0 and after.brand_id == piece.w.brand
    assert after.extra_metadata["draft_id"] == str(piece.draft)
    assert after.extra_metadata["prompt_version"] == style_check.CHECK_PROMPT_VERSION


def test_a_check_has_a_ceiling(piece: Piece, monkeypatch) -> None:
    monkeypatch.setattr(style_text_edit, "CHECK_BUDGET_USD", Decimal("0.000001"))
    assert piece.refused({LINE_2: "para ti"}) == style_text_edit.NOT_CHECKED_TEXT
    assert piece.haiku.checks == []


def test_the_same_words_are_read_once_and_judged_with_the_data_of_now(piece: Piece) -> None:
    for _tap in range(3):
        assert "no está en los datos de tu negocio" in piece.refused({BODY: _CLAIM})
    assert len(piece.haiku.checks) == 1
    # the owner adds it to the product, as the refusal says, and saves again: nothing more is paid
    with tenant_session(piece.w.tenant) as session:
        session.scalar(select(BrandProduct)).description += f" {_CLAIM}"
    assert piece.edit({BODY: _CLAIM}).changed and len(piece.haiku.checks) == 1
    params = _state(piece.w, piece.draft).params
    assert Decimal(params["text_check"]["cost_usd"]) == 0
    # it goes on with the image: back to the first words, and to these again
    first = "Con asiento ancho y respaldo curvo."
    assert piece.edit({BODY: first}).changed and len(piece.haiku.checks) == 2
    assert piece.edit({BODY: _CLAIM}).changed and len(piece.haiku.checks) == 2


def test_only_the_words_nobody_asked_about_are_paid(piece: Piece) -> None:
    piece.refused({BODY: _CLAIM})
    piece.refused({BODY: _CLAIM, LINE_2: "para ti"})
    assert [list(c["tools"][0]["input_schema"]["properties"]) for c in piece.haiku.checks] == [
        ["product__description"],
        ["product__title"],
    ]


def test_another_checker_reads_them_again(piece: Piece, monkeypatch) -> None:
    piece.refused({BODY: _CLAIM})
    monkeypatch.setattr(style_checked_texts, "reader", lambda: "another prompt")
    piece.refused({BODY: _CLAIM})
    assert len(piece.haiku.checks) == 2


def test_taps_at_the_same_time_pay_one_check(piece: Piece) -> None:
    said: list[str] = []
    real = piece.haiku.check

    def slow(kwargs: Any) -> Any:
        for _tap in range(2):  # while the first is being answered
            with pytest.raises(text_edit.TextEditRefused) as refused:
                piece.edit({LINE_2: "para ti"})
            said.append(str(refused.value))
        return real(kwargs)

    piece.haiku.check = slow
    assert piece.edit({LINE_2: "para ti"}).changed
    assert said == [style_text_edit.BEING_CHECKED_TEXT] * 2
    assert len(piece.haiku.checks) == len(piece.still.requests) == 1


def test_a_check_that_died_blocks_its_words_only_for_a_while(piece: Piece, monkeypatch) -> None:
    asset, texts = _slide(piece).asset_id, {"product__title": "Silla Nogal para ti"}
    assert _claim(piece.w, asset, texts, piece.draft).known == {}
    assert piece.refused({LINE_2: "para ti"}) == style_text_edit.BEING_CHECKED_TEXT
    later = datetime.now(UTC) + timedelta(seconds=61)
    monkeypatch.setattr(
        style_checked_texts,
        "datetime",
        SimpleNamespace(now=lambda _zone: later, fromisoformat=datetime.fromisoformat),
    )
    assert piece.edit({LINE_2: "para ti"}).changed


def _claim(w: Business, asset: UUID, texts: dict[str, str], draft: UUID) -> Any:
    return style_checked_texts.claim(
        w.tenant, asset, texts, draft_id=draft, brand_id=w.brand, seconds=60
    )


@pytest.mark.parametrize(
    ("paid", "elsewhere", "said"),
    [
        (20, 0, style_text_edit.PUBLICATION_LIMIT_TEXT),
        (0, 60, style_text_edit.BUSINESS_LIMIT_TEXT),
        (20, 40, style_text_edit.BUSINESS_LIMIT_TEXT),  # another publication would not help
        (19, 40, ""),
    ],
)
def test_the_paid_checks_of_a_day_are_limited(
    piece: Piece, paid: int, elsewhere: int, said: str
) -> None:
    _paid(piece.w, piece.draft, paid)
    _paid(piece.w, uuid4(), elsewhere)
    if not said:
        assert piece.edit({LINE_2: "para ti"}).changed and len(piece.haiku.checks) == 1
        return
    assert piece.refused({LINE_2: "para ti"}) == said
    assert piece.haiku.checks == [] and piece.still.requests == []
    assert len(_rows(piece.w)) == paid + elsewhere  # a refusal is not a check


def test_at_the_limit_what_costs_nothing_still_works(piece: Piece) -> None:
    piece.refused({BODY: _CLAIM})
    _paid(piece.w, piece.draft, 19)
    assert piece.refused({LINE_2: "para ti"}) == style_text_edit.PUBLICATION_LIMIT_TEXT
    assert "no está en los datos" in piece.refused({BODY: _CLAIM})  # read before
    with tenant_session(piece.w.tenant) as session:
        session.scalar(select(BrandProduct)).description += f" {_CLAIM}"
    assert piece.edit({BODY: _CLAIM}).changed
    assert piece.edit({BIG: "", SMALL: ""}).changed  # and a text that goes away
    assert len(piece.haiku.checks) == 1


def test_a_check_nobody_answered_counts(piece: Piece) -> None:
    """Or a loop over a service that is down would never end."""
    piece.haiku.check = ConnectionError("down")
    _paid(piece.w, piece.draft, 19)
    assert piece.refused({LINE_2: "para ti"}) == style_text_edit.NOT_CHECKED_TEXT
    assert piece.refused({LINE_2: "para ti"}) == style_text_edit.PUBLICATION_LIMIT_TEXT
    assert len(piece.haiku.checks) == 1


def test_without_a_key_nothing_is_reserved(piece: Piece) -> None:
    """Nothing was sent, so no check of the day is gone; what is already read is still judged."""
    piece.refused({BODY: _CLAIM})
    before = len(_rows(piece.w))

    def no_key() -> Any:
        raise RuntimeError("no key")

    piece.scene.producer._text_check_client = no_key
    assert piece.refused({LINE_2: "para ti"}) == style_text_edit.NOT_CHECKED_TEXT
    assert "no está en los datos" in piece.refused({BODY: _CLAIM})
    assert len(_rows(piece.w)) == before
    piece.scene.producer._text_check_client = lambda: piece.haiku
    assert piece.edit({LINE_2: "para ti"}).changed  # and its words wait for nobody


def test_a_failed_call_is_not_repeated_by_itself(piece: Piece, monkeypatch) -> None:
    """One attempt of the owner, one call: the real client over a service that is down."""
    sent: list[httpx2.Request] = []

    def down(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(529, json={"error": {"type": "overloaded_error", "message": "x"}})

    http = httpx2.Client(transport=httpx2.MockTransport(down))
    monkeypatch.setattr(style_text_edit, "api_key_from_env", lambda: "test")
    monkeypatch.setattr(
        style_text_edit, "default_client", lambda key: Anthropic(api_key=key, http_client=http)
    )
    piece.scene.producer._text_check_client = None
    assert piece.refused({LINE_2: "para ti"}) == style_text_edit.NOT_CHECKED_TEXT
    assert len(sent) == 1


def test_a_check_in_flight_counts(piece: Piece) -> None:
    """The last one of the day is being answered: other words wait for tomorrow."""
    _paid(piece.w, piece.draft, 19)
    said: list[str] = []
    real = piece.haiku.check

    def slow(kwargs: Any) -> Any:
        with pytest.raises(text_edit.TextEditRefused) as refused:
            piece.edit({LINE_2: "para leer hoy"})
        said.append(str(refused.value))
        return real(kwargs)

    piece.haiku.check = slow
    assert piece.edit({LINE_2: "para ti"}).changed
    assert said == [style_text_edit.PUBLICATION_LIMIT_TEXT] and len(piece.haiku.checks) == 1


def test_two_images_at_the_limit_get_one_check(piece: Piece, monkeypatch) -> None:
    """Two rows, so only the business's lock can stop the second."""
    _paid(piece.w, uuid4(), 59)
    real = style_checked_texts._paid_today

    def counted(*args: Any) -> Any:
        found = real(*args)
        time.sleep(0.5)  # both have counted before either writes, unless one waits
        return found

    monkeypatch.setattr(style_checked_texts, "_paid_today", counted)

    def tap(asset: UUID) -> str:
        try:
            _claim(piece.w, asset, {"product__title": "Silla"}, uuid4())
        except style_checked_texts.DailyLimit as limit:
            return str(limit)
        return "asked"

    with ThreadPoolExecutor(2) as pool:
        said = sorted(pool.map(tap, (_slide(piece).asset_id, uuid4())))
    assert said == ["asked", "business"] and len(_rows(piece.w)) == 60


@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Pacific/Pago_Pago", "America/Bogota"])
def test_the_day_is_the_business_s_own(piece: Piece, zone: str) -> None:
    with admin_session() as session:
        session.execute(
            text("UPDATE tenants SET timezone = :z WHERE id = :t"), {"z": zone, "t": piece.w.tenant}
        )
    midnight = datetime.now(ZoneInfo(zone)).replace(hour=0, minute=0, second=0, microsecond=0)
    _paid(piece.w, piece.draft, 20, at=midnight - timedelta(seconds=1))
    assert piece.edit({LINE_2: "para ti"}).changed  # it is tomorrow already
    _paid(piece.w, piece.draft, 19, at=midnight)
    assert piece.refused({LINE_2: "para leer hoy"}) == style_text_edit.PUBLICATION_LIMIT_TEXT


def test_the_checks_of_a_generation_do_not_count(piece: Piece, monkeypatch) -> None:
    """They are the same checker, booked under the feature of the image's texts."""
    monkeypatch.setattr(style_checked_texts, "FEATURE", layer.FEATURE)
    _paid(piece.w, piece.draft, 60)
    monkeypatch.undo()
    assert layer.FEATURE != style_checked_texts.FEATURE
    with tenant_session(piece.w.tenant) as session:
        assert style_checked_texts._paid_today(session, piece.w.tenant, piece.draft) == (0, 0)


def test_what_is_already_read_waits_for_nobody(piece: Piece, monkeypatch) -> None:
    piece.refused({BODY: _CLAIM})
    monkeypatch.setattr(style_checked_texts, "_LOCK", text("SELECT 1/0"))
    assert "no está en los datos" in piece.refused({BODY: _CLAIM})


def test_another_business_s_checks_do_not_count(piece: Piece, world) -> None:  # noqa: F811
    _paid(world["b"], piece.draft, 60)
    assert piece.edit({LINE_2: "para ti"}).changed


def test_an_image_keeps_only_its_newest_texts(piece: Piece, monkeypatch) -> None:
    monkeypatch.setattr(style_checked_texts, "_KEPT", 2)
    for words in ("para ti", "para leer hoy", "para leer"):
        assert piece.edit({LINE_2: words}).changed
    assert len(_state(piece.w, piece.draft).params[CHECKED_KEY]) == 2


# -- the approval, the calendar, the repeated tap ---------------------------------------------


def test_the_planner_says_what_the_image_missed(piece: Piece) -> None:
    from qualify_api.planner.draft_post_reader import DraftPostReader

    def note() -> str:
        found = DraftPostReader().get_many(tenant_id=piece.w.tenant, post_ids=[piece.draft])
        return " ".join(found[piece.draft].style_notes)

    assert note() == ""
    missed = style_run.StyleFallback(style_run.NO_RECIPE).params()
    with tenant_session(piece.w.tenant) as session:
        image = session.scalar(select(orm.ImageAsset).where(orm.ImageAsset.draft_id == piece.draft))
        image.params = {**image.params, **missed}
    assert note() == style_notices.NO_DESIGN_TEXT


def test_an_approved_piece_goes_back_and_keeps_its_date(piece: Piece) -> None:
    w, draft, service = piece.w, piece.draft, piece.service
    _approve(service, w, draft, piece.variant)
    event = _event(w, draft, datetime.now(UTC) + timedelta(days=2))
    seen = _seen(service, w, draft)
    result = piece.edit({LINE_2: "para ti"})
    assert result.approval_voided and result.unscheduled == 1
    assert _state(w, draft).status == GENERATED
    with pytest.raises(text_edit.ApprovalUnseen):  # a tab that still shows the old picture
        _approve(service, w, draft, piece.variant, seen=seen)
    with pytest.raises(text_edit.ApprovalUnseen):  # one that sends nothing
        service.approve(
            tenant_id=w.tenant, draft_id=draft, variant_id=piece.variant, user_id=w.user
        )
    key = _state(w, draft).key
    _approve(service, w, draft, piece.variant)
    after = _state(w, draft)
    assert after.status == APPROVED and after.events[event][0] == "scheduled"
    assert after.key == key  # what goes out is the file that was approved


def test_a_repeated_tap_draws_once(piece: Piece) -> None:
    root = piece.layer.id
    texts = {LINE_1: "  Silla   Nogal ", LINE_2: "para ti"}
    assert piece.edit(texts).changed
    assert piece.edit(texts, layer=root).changed
    assert len(piece.still.requests) == len(piece.haiku.checks) == 1
    with pytest.raises(text_edit.TextEditRefused, match="cambió mientras escribías"):
        piece.edit({LINE_2: "otra cosa"}, layer=root)
    assert not piece.edit({LINE_2: "para ti"}).changed  # the same words are no change
    assert piece.edit({BIG: "", SMALL: ""}).changed  # and a second change goes over the first
    assert "stamp" not in piece.layer.spec["content"]["product"]
    assert piece.layer.spec["content"]["product"]["title"] == "Silla Nogal|para ti"
    assert len(piece.haiku.checks) == 1  # nothing new to read in a text that goes away


def test_another_business_changes_nothing(piece: Piece, world) -> None:  # noqa: F811
    other = world["b"]
    assert _shown(piece.service, other, piece.draft) == ()
    with pytest.raises(text_edit.TextEditRefused, match=text_edit.NOT_NOW_TEXT):
        piece.service.edit_image_text(
            tenant_id=other.tenant,
            draft_id=piece.draft,
            position=0,
            layer_id=piece.layer.id,
            texts={LINE_2: "x"},
            user_id=other.user,
        )
    assert piece.still.requests == [] and len(_layers(piece.w, piece.draft)) == 1


def test_a_style_that_cannot_be_read_offers_nothing_and_breaks_nothing(
    piece: Piece, monkeypatch
) -> None:
    def broken(*args: Any) -> Any:
        raise RuntimeError("the document is damaged")

    monkeypatch.setattr(style_text_edit, "read_design", broken)
    assert _shown(piece.service, piece.w, piece.draft) == ()
    assert piece.refused({LINE_2: "para ti"}) == text_edit.UNAVAILABLE_TEXT


# -- an idea: the sentences of the owner's that the program copied ----------------------------

_TIP = "Mide el espacio antes de comprar la mesa."
_WARNS = "No pongas la madera al sol porque se abre."
_TITLE_1, _TITLE_2, _TEXT = "idea.title#0", "idea.title#1", "idea.text#0"


@pytest.fixture
def idea(world, monkeypatch) -> Piece:  # noqa: F811
    """A publication about what the owner typed, with their advice and their warning whole in it."""
    w = world["a"]
    _library_style(w, 3)
    kinds = {_TIP: a_label("consejo", usa=True), _WARNS: a_label("advertencia", "la madera")}
    scene = idea_scene(monkeypatch, f"{_TIP} {_WARNS}", lambda said, _who: kinds[said])
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    logo = f"t/{w.tenant}/brand/logo.png"
    scene.kit = scene.kit.model_copy(update={"logo_asset_key": logo})
    scene.files.files[logo] = LOGO_BYTES
    scene.brief = scene.brief.model_copy(update={"brand_id": w.brand})
    scene.producer._style_context = scene.producer._layer_context = None
    scene.tenant, scene.draft = w.tenant, _draft(w)
    return Piece(w, scene, scene.make())


def test_another_text_leaves_the_sentences_of_the_owner_s_as_they_are(idea: Piece) -> None:
    """Whole, not labelled again and not paid for again, also when the form sends every field."""
    [slide] = _shown(idea.service, idea.w, idea.draft)
    shown = {s.name: s.value for s in slide.slots}
    assert shown[_TEXT] == f"{_TIP} {_WARNS}"
    assert idea.edit({**shown, _TITLE_2: "de tu casa"}).changed
    [asked] = idea.haiku.checks
    assert list(asked["tools"][0]["input_schema"]["properties"]) == ["idea__title"]
    assert _WARNS not in str(asked["messages"]) and idea.haiku.requests == []
    assert idea.still.requests[0].content["idea"]["text"] == f"{_TIP} {_WARNS}"
    assert idea.layer.spec["content"]["idea"]["text"] == f"{_TIP} {_WARNS}"


def test_a_forbidden_word_in_the_owner_s_own_sentence_does_not_hold_another_text(
    idea: Piece,
) -> None:
    idea.kit = idea.kit.model_copy(update={"banned_words": ("espacio",)})
    assert "«espacio»" in idea.refused({_TITLE_2: "y tu espacio"})
    assert idea.edit({_TITLE_2: "de tu casa"}).changed


def test_the_owner_s_sentence_taken_out_can_come_back(idea: Piece) -> None:
    assert idea.edit({_TEXT: ""}).changed and "text" not in idea.layer.spec["content"]["idea"]
    assert idea.haiku.checks == []  # nothing to read
    assert idea.edit({_TEXT: f"{_TIP} {_WARNS}"}).changed
    assert idea.layer.spec["content"]["idea"]["text"] == f"{_TIP} {_WARNS}"


def test_the_form_has_the_warnings_the_piece_was_drawn_with(world, monkeypatch) -> None:  # noqa: F811
    w = world["a"]
    _library_style(w)
    _product, key = _chair(w)
    scene = _scene(monkeypatch, w, key)
    warns = "Mide 45 cm, asiento ancho, respaldo curvo."  # the chair's description
    scene.claude.client.labels = lambda _text, _who: a_label("advertencia", "la madera")
    piece = Piece(w, scene, scene.make())

    [slide] = _shown(piece.service, w, piece.draft)
    assert slide.warnings == ((BODY, warns),)
    # saving without it goes through, and the form goes on knowing it was there
    assert piece.edit({BODY: ""}).changed
    [after] = _shown(piece.service, w, piece.draft)
    assert after.warnings == slide.warnings


def test_a_piece_drawn_before_the_datum_has_no_warnings(piece: Piece) -> None:
    [slide] = _shown(piece.service, piece.w, piece.draft)
    assert slide.warnings == ()


def test_what_was_left_out_can_be_added_and_then_nothing_is_said(world, monkeypatch) -> None:  # noqa: F811
    """The step of the notice works: the owner's own sentence is proven by what they typed."""
    w, offer = world["a"], "Los martes la segunda silla sale gratis."
    _library_style(w)
    _product, key = _chair(w)
    scene = _scene(monkeypatch, w, key)
    media = scene.brief.media.model_copy(update={"topic_typed": (offer,)})
    scene.brief = scene.brief.model_copy(update={"topic": offer, "media": media})
    scene.claude.client.labels = lambda text, _who: a_label("app" if text == offer else "cliente")
    piece = Piece(w, scene, scene.make())
    params = _state(w, piece.draft).params
    assert params["layer_left_out"] == [{"text": offer, "fits": True}]
    assert piece.edit({BODY: "Silla de madera."}).changed
    assert _state(w, piece.draft).params["layer_left_out"] == params["layer_left_out"]
    assert piece.edit({BODY: offer}).changed
    assert "layer_left_out" not in _state(w, piece.draft).params


def test_the_note_is_gone_once_the_piece_is_published(piece: Piece) -> None:
    w = piece.w
    with tenant_session(w.tenant) as session:
        asset = session.scalar(select(orm.ImageAsset).where(orm.ImageAsset.draft_id == piece.draft))
        asset.params = {
            **asset.params,
            "layer_left_out": [{"text": "Los martes hay 2x1.", "fits": True}],
        }
    read = piece.service.get_draft(tenant_id=w.tenant, draft_id=piece.draft)
    assert "2x1" in read.notes[0] and not read.published
    _event(w, piece.draft, datetime.now(UTC), "published")
    for read in (
        piece.service.get_draft(tenant_id=w.tenant, draft_id=piece.draft),
        piece.service.get_drafts(tenant_id=w.tenant, draft_ids=[piece.draft])[piece.draft],
    ):
        assert read.published and read.notes == ()
