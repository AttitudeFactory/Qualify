"""Whatever leaves a piece without the brand's style, a warning that its image does not say is in
its notice (m-25042550). One place decides it, once the image is drawn (`style_missed`)."""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_creative.enums import ContentFormat
from qualify_creative.layer_spec import LayerSpec
from qualify_creative.render.brand_still import BrandStillRefused

from qualify_api.creative.image_pipeline import style_layer, style_run
from qualify_api.creative.image_pipeline.compose_run import RenderWait
from qualify_api.creative.image_pipeline.layer import CatalogProduct
from qualify_api.creative.image_pipeline.style_notices import (
    LEFT_OUT_PARAM,
    before_the_review,
    left_out_notices,
    style_notice,
)
from qualify_api.creative.image_pipeline.style_units import is_told

from .test_image_layer_run import JsonCheckpoints
from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    CHAIR,
    HERO,
    LOGO,
    Context,
    Scene,
    Still,
    _generic,
    _missed,
    _my_photo,
    _style,
    _typed,
    flyer,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import _response, _run, a_label
from .test_style_warnings import FORMATS, _sold

TYPED = "No la dejes al sol."
OF_IT = "No usar en menores de 2 años."
PLAIN = "Con respaldo curvo."
BOTH = {TYPED, OF_IT}


def _labels(text: str, _who: str) -> dict[str, Any]:
    return a_label("advertencia" if text in BOTH else "cliente", "")


def _why(outcome: Any) -> str:
    return (style_notice(outcome.media) or ("", ""))[1]


def _notes(outcome: Any, caption: str = "") -> tuple[str, ...]:
    return left_out_notices(outcome.media, [caption])


def _told_one_by_one(outcome: Any) -> str:
    """All that the notices quote while the owner adds to the publication what each one says."""
    entries = outcome.media[0].params.get(LEFT_OUT_PARAM) or ()
    caption, said = "", []
    for _ in range(len(entries) + 1):
        notes = " ".join(_notes(outcome, caption))
        said.append(notes)
        caption = " ".join(e["text"] for e in entries if e["text"].rstrip(".") in " ".join(said))
    assert not _notes(outcome, caption)  # it goes once the publication says it
    return " ".join(said)


def _scene(monkeypatch: pytest.MonkeyPatch, *answers: Any, own_photo: bool, **over: Any) -> Scene:
    brief = _typed(TYPED)
    if own_photo:
        brief = _my_photo()
        media = brief.media.model_copy(update={"topic_typed": (TYPED,)})
        brief = brief.model_copy(update={"topic": TYPED, "media": media})
    scene = Scene(monkeypatch, *answers, brief=brief, **over)
    scene.context.description = f"{PLAIN} {OF_IT}"
    scene.context.alike = (scene.context.description,) * 3
    scene.claude.client.labels = _labels
    return scene


def _raise(error: Exception) -> Callable[..., Any]:
    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    return broken


# -- every way out ---------------------------------------------------------------------------


def _square(scene: Scene, patch: Any) -> None:
    scene.brief = scene.brief.model_copy(update={"format": ContentFormat.FEED_1_1})


def _price(scene: Scene, patch: Any) -> None:
    scene.products = (replace(CHAIR, price_text="$1.122.000.000.000"),)


def _named(name: str) -> Callable[[Scene, Any], None]:
    def named(scene: Scene, patch: Any) -> None:
        scene.products = (replace(CHAIR, name=name),)

    return named


def _logo(scene: Scene, patch: Any) -> None:
    del scene.files.files[LOGO]


def _photo(scene: Scene, patch: Any) -> None:
    scene.context.gone = True
    doc = copy.deepcopy(scene.context.style.doc)
    doc["background"] = {"variant": "pattern", "image": f"asset://{UUID(int=9)}"}
    scene.context.style = replace(scene.context.style, doc=doc)


def _unreadable(scene: Scene, patch: Any) -> None:
    patch.setattr(scene.context, "facts", None)


def _writer(*answers: Any) -> Callable[[Scene, Any], None]:
    def answered(scene: Scene, patch: Any) -> None:
        scene.claude.client.responses = list(answers)

    return answered


def _reader_down(scene: Scene, patch: Any) -> None:
    scene.claude.client.check = TimeoutError("the check took too long")


def _reader_labels_nothing(scene: Scene, patch: Any) -> None:
    scene.claude.client.labels = lambda text, who: _labels(text, who) if who == "writer" else {}


def _writer_down(scene: Scene, patch: Any) -> None:
    patch.setattr(scene.producer, "_style_writer", _raise(RuntimeError("no answer")))


def _drawing(*script: Any) -> Callable[[Scene, Any], None]:
    def drawn(scene: Scene, patch: Any) -> None:
        scene.still.script = list(script)

    return drawn


def _broken(scene: Scene, patch: Any) -> None:
    patch.setattr(style_run, "_fitted", None)


def _off(scene: Scene, patch: Any) -> None:
    scene.context.shows = True
    patch.setenv("QUALIFY_BRAND_STYLE", "off")


EXITS: dict[str, tuple[str, Callable[[Scene, Any], None]]] = {
    "no recipe": ("no_recipe", _square),
    "price does not fit": ("does_not_fit", _price),
    "name too long": ("name_too_long", _named("Silla " + "con respaldo curvo tapizado " * 4)),
    "name with a symbol": ("name_has_symbol", _named("Torta #1")),
    "name with a link": ("name_has_link", _named("Torta tienda.com")),
    "name not a title": ("name_not_a_title", _named("Envío gratis")),
    "logo gone": ("file_missing", _logo),
    "photo of the style gone": ("file_missing", _photo),
    "style unreadable": ("style_unreadable", _unreadable),
    "writer gives nothing": ("texts_refused", _writer(_response(None), _response(None))),
    "model error": ("texts_refused", _writer(RuntimeError("529 overloaded"))),
    "model timeout": ("texts_refused", _writer(TimeoutError("too long"))),
    "writer fails": ("", _writer_down),
    "reader timeout": ("texts_refused", _reader_down),
    "reader labels nothing": ("texts_refused", _reader_labels_nothing),
    "drawing refused": ("drawing_refused", _drawing({"price_drawn": False})),
    "render refused": (
        "render_failed",
        _drawing(BrandStillRefused("invalid_parameters", 422, "no")),
    ),
    "unknown error": ("failed", _broken),
    "switched off": ("switched_off", _off),
}


@pytest.mark.parametrize("own_photo", [False, True])
@pytest.mark.parametrize("way", EXITS)
def test_every_way_out_tells_the_warnings_that_the_image_lacks(
    monkeypatch: pytest.MonkeyPatch, way: str, own_photo: bool
) -> None:
    code, leave = EXITS[way]
    answers = [_response(copy.deepcopy(HERO)) for _ in range(3)]
    scene = _scene(monkeypatch, *answers, own_photo=own_photo)
    leave(scene, monkeypatch)
    outcome = scene.make(revision=2 if code == "switched_off" else 1)
    assert outcome.failure is None and _generic(outcome)
    assert _missed(outcome) in ({code} if code else {"texts_refused", "failed"})
    said = _told_one_by_one(outcome)
    assert all(text.rstrip(".") in said for text in BOTH), said
    assert "Puedes usarla así" not in _why(outcome)
    first = " ".join(_notes(outcome))
    assert any(text.rstrip(".") in first for text in BOTH) and "Editar texto" in first


@pytest.mark.parametrize("way", ["no recipe", "model error", "render refused", "switched off"])
def test_a_warning_that_today_s_image_says_gives_no_notice(monkeypatch, way: str) -> None:
    code, leave = EXITS[way]
    answers = [_response(copy.deepcopy(HERO)) for _ in range(3)]
    scene = _scene(monkeypatch, *answers, own_photo=False)
    scene.context.description, scene.context.alike = "", ("", "", "")
    leave(scene, monkeypatch)
    written = scene.layer.__class__.__call__

    def with_it(self: Any, request: Any, *, budget: Any) -> Any:
        result = written(self, request, budget=budget)
        specs = {
            p: LayerSpec.model_validate({**s.model_dump(mode="json"), "subtitle": TYPED})
            for p, s in result.specs.items()
        }
        return replace(result, specs=specs)

    monkeypatch.setattr(scene.layer.__class__, "__call__", with_it)
    outcome = scene.make(revision=2 if code == "switched_off" else 1)
    assert _generic(outcome) and _missed(outcome) == code
    assert outcome.media[0].layer.spec["subtitle"] == TYPED
    assert LEFT_OUT_PARAM not in outcome.media[0].params and _notes(outcome) == ()


def test_a_call_that_never_answered_tells_them_too(monkeypatch) -> None:
    rows = JsonCheckpoints()
    rows.rows[style_run.STYLE_TEXT_STEPS[0]] = {
        "request": {},
        "job_id": None,
        "result": None,
        "error": "in_flight",
    }
    outcome = _scene(monkeypatch, own_photo=False).in_queue(rows)
    assert _missed(outcome) == "texts_refused"
    said = _told_one_by_one(outcome)
    assert all(text.rstrip(".") in said for text in BOTH)


def test_off_in_the_middle_knows_what_the_models_read(monkeypatch) -> None:
    rows = JsonCheckpoints()
    context = Context(_style(), shows=True)
    scene = _scene(
        monkeypatch, own_photo=False, context=context, still=Still(ConnectionError("down"))
    )
    piece = {**copy.deepcopy(HERO), "product__description": f"{TYPED} {OF_IT}"}
    scene.claude.client.responses = [_response(piece) for _ in range(3)]
    try:
        scene.in_queue(rows, revision=2)
    except RenderWait:
        pass
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    outcome = scene.in_queue(rows, revision=2)
    assert _generic(outcome)
    said = _told_one_by_one(outcome)
    assert all(text.rstrip(".") in said for text in BOTH) and PLAIN.rstrip(".") not in said


@pytest.mark.parametrize(
    ("topic", "labels", "code"),
    [
        (f"{TYPED[:-1]}, {'y también se mancha con el agua, ' * 4}siempre.", None, None),
        ("Una mesa con flores, evítala si eres alérgico al polen", "mixed", None),
        ("No la dejes\nal sol", None, "sentence_in_lines"),
    ],
)
def test_an_idea_without_a_theme_tells_it_too(monkeypatch, topic, labels, code) -> None:
    def said_of(text: str, _who: str) -> dict[str, Any]:
        if labels == "mixed":
            return a_label("escena" if "evítala" not in text else "advertencia", "")
        return a_label("advertencia", "")

    outcome = idea_scene(monkeypatch, topic, said_of, answers=2).make()
    assert _generic(outcome) and code in (None, _missed(outcome))
    shown = " ".join([_why(outcome), *_notes(outcome)])
    assert " / ".join(topic.rstrip(".").splitlines())[:20] in shown, shown


# -- what the notices say --------------------------------------------------------------------


def test_only_the_sentences_that_nobody_read_are_a_doubt(monkeypatch) -> None:
    """With the labels of both models it is a warning, and a plain sentence is not quoted."""
    scene = _scene(monkeypatch, own_photo=False)
    piece = {**copy.deepcopy(HERO), "product__description": f"{TYPED} {OF_IT}"}
    scene.claude.client.responses = [_response(piece) for _ in range(3)]
    scene.still.script = [BrandStillRefused("invalid_parameters", 422, "no")]
    [note] = _notes(scene.make())
    assert note == (
        "A la imagen le faltan 2 advertencias. La primera: «No la dejes al sol». Cuando la "
        "agregues, verás la siguiente. Agrégala al texto de la publicación con «Editar texto»."
    )
    before = _scene(monkeypatch, own_photo=False)
    _square(before, monkeypatch)
    [doubt] = _notes(before.make())
    assert doubt == (
        "No pudimos revisar si falta una advertencia. La imagen no dice esto que escribiste: «No "
        "la dejes al sol». Tampoco dice esto de la descripción de tu producto: «No usar en menores "
        "de 2 años», «Con respaldo curvo». Si alguna es una advertencia, agrégala al "
        "texto de la publicación con «Editar texto»."
    )
    crear = before_the_review(
        doubt, "Revisar y aprobar", "Pedir otra versión", "Regenerar", "Por aprobar"
    )
    assert crear.endswith(
        "Si alguna es una advertencia, toca «Revisar y aprobar» y agrégala al texto de la "
        "publicación con «Editar texto»."
    )


def test_what_nobody_read_of_the_description_is_not_told_as_typed() -> None:
    def told(*entries: dict[str, Any]) -> str:
        unread = [{"fits": False, "todays": True, "unread": True, **one} for one in entries]
        [note] = left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: unread})])
        return note

    family = {"text": "Para compartir en familia", "product": True}
    home = {"text": "Hecho en casa", "product": True}
    typed = {"text": "Trae tu taza", "warning": True}
    assert told(family, home) == (
        "No pudimos revisar si falta una advertencia. De la descripción de tu producto, la imagen "
        "no dice: «Para compartir en familia», «Hecho en casa». Si alguna es una advertencia, "
        "agrégala al texto de la publicación con «Editar texto»."
    )
    assert "De la descripción de tu producto, la imagen no dice: «Hecho en casa»." in told(home)
    assert "advertencia. La imagen no dice: «Trae tu taza»." in told(typed)
    today = {"text": "Lista para hoy", "warning": True}
    assert told(home, today) == (
        "No pudimos revisar si falta una advertencia. La imagen no dice esto que escribiste: "
        "«Lista para hoy». Tampoco dice esto de la descripción de tu producto: «Hecho en casa». Si "
        "alguna es una advertencia, agrégala al texto de la publicación con «Editar texto»."
    )


BABY = CatalogProduct(UUID(int=6), "Silla bebé", has_price=True, price_text="$90.000")


@pytest.mark.parametrize(("line", "known"), [("$22.000", True), ("$15.000", False), ("", False)])
def test_only_the_product_of_the_piece_is_quoted(monkeypatch, line: str, known: bool) -> None:
    """«Silla», and the price tells that it is «Silla Nogal»: nothing of «Silla bebé»."""
    brief = flyer(ContentFormat.FEED_1_1, price_line=line)
    scene = Scene(
        monkeypatch,
        brief=brief.model_copy(update={"product_ref": "Silla"}),
        products=(CHAIR, BABY),
    )
    of_each = {CHAIR.product_id: PLAIN, BABY.product_id: "Solo hasta 15 kilos."}
    scene.context.descriptions = lambda _tenant, _brand, ids: {i: of_each[i] for i in ids}
    outcome = scene.make()
    assert _missed(outcome) == "no_recipe"
    [note] = _notes(outcome)
    assert "15 kilos" not in note and ("respaldo curvo" in note) is known
    assert known or note == (
        "Tienes varios productos con un nombre parecido. Revisa si la descripción del que va en "
        "esta publicación tiene una advertencia. Si la tiene, agrégala al texto de la "
        "publicación con «Editar texto»."
    )
    scene.context.descriptions = lambda *_args: {}
    [unread] = _notes(scene.make())
    assert unread.startswith("No pudimos leer la descripción de tu producto: puede tener")


@pytest.mark.parametrize(
    ("code", "alone", "beside"),
    [
        (
            "warning_left_out",
            "Revisa que la publicación la diga antes de usarla. También puedes crear otra con la "
            "advertencia más corta.",
            "y no quisimos cortarla. Puedes crear otra con la advertencia más corta.",
        ),
        (
            "warning_in_scene",
            "Revisa que la publicación la diga antes de usarla, o crea otra con la advertencia en "
            "una frase aparte.",
            "y no pudimos separarla. Puedes crear otra con la advertencia en una frase aparte.",
        ),
    ],
)
def test_the_reason_and_the_warning_say_each_thing_once(code: str, alone: str, beside: str) -> None:
    why = {"brand_style_fallback": {"code": code, "detail": "", "text": ""}}
    entry = {"text": COOKIES, "mixed": "contienen maní", "fits": False, "warning": True}
    entry |= {"todays": True}
    said = SimpleNamespace(media=[SimpleNamespace(params=why)])
    assert _why(said).endswith(alone) and _notes(said) == ()
    missing = SimpleNamespace(media=[SimpleNamespace(params=why | {LEFT_OUT_PARAM: [entry]})])
    assert _why(missing).endswith(beside)
    [note] = _notes(missing)
    assert ("no pudimos separarla" in note) is (code != "warning_in_scene")
    assert f"«{COOKIES}»" in note and note.endswith(
        "Agrega la parte para tus clientes al texto de la publicación con «Editar texto»."
    )


def test_a_description_that_cannot_be_read_never_costs_the_piece(monkeypatch) -> None:
    scene = _scene(monkeypatch, own_photo=False)
    _unreadable(scene, monkeypatch)
    scene.context.alike = RuntimeError("the database does not answer")
    outcome = scene.make()
    assert outcome.failure is None and _generic(outcome)
    notes = " ".join(_notes(outcome))
    assert "No la dejes al sol" in notes
    assert "No pudimos leer la descripción de tu producto" in notes


def test_a_piece_with_nothing_to_warn_of_says_only_why(monkeypatch) -> None:
    scene = Scene(monkeypatch)
    scene.context.description, scene.context.alike = "", ("", "", "")
    scene.brief = scene.brief.model_copy(update={"format": ContentFormat.FEED_1_1})
    outcome = scene.make()
    assert _missed(outcome) == "no_recipe" and LEFT_OUT_PARAM not in outcome.media[0].params
    assert "Puedes usarla así." in _why(outcome) and _notes(outcome) == ()


def test_several_images_never_say_it_twice() -> None:
    params = {
        "brand_style_fallback": {"code": "no_recipe", "detail": "", "text": ""},
        LEFT_OUT_PARAM: [{"text": TYPED, "fits": False, "warning": True, "todays": True}],
    }
    media = [SimpleNamespace(params=params, position=i) for i in range(2)]
    assert len(left_out_notices(media)) == 1


# -- the case of the review ------------------------------------------------------------------

COOKIES = "Unas galletas en la mesa, contienen maní"


def _cookie(text: str, _who: str) -> dict[str, Any]:
    return a_label("escena", "galletas") if "contienen" not in text else a_label("advertencia")


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("title", ["Para la tarde", "Las que más se piden", "Contienen maní"])
def test_a_product_beside_it_takes_its_name_and_no_third_call(title: str, fmt: str) -> None:
    request, piece = _sold("Dulce Miga", "", fmt, title=f"{title}|")
    request = replace(request, owner_words=(COOKIES,), scene_words=True)
    result, client = _run(request, piece, copy.deepcopy(piece), labels=_cookie)
    assert result.fallback_reason is None and len(client.requests) <= 2 >= len(client.checks)
    assert "Dulce Miga" in str(result.content).replace("|", " ")


def test_without_a_product_the_reason_is_never_the_generic_one(monkeypatch) -> None:
    """Not even when no title of the server's can take the place of the writer's."""
    monkeypatch.setattr(style_layer, "_own_titles", lambda *_args: [])
    bad = {"idea__title": {"linea_1": "Las que más se piden", "linea_2": ""}}
    outcome = idea_scene(monkeypatch, COOKIES, _cookie, answers=2, **bad).make()
    assert _generic(outcome) and _missed(outcome) == "warning_in_scene"
    assert "contienen maní" in " ".join([_why(outcome), *_notes(outcome)])


# -- a denial after the fact -----------------------------------------------------------------

NUTS = {"text": "Una torta en la mesa, con trazas de nuez", "mixed": "con trazas de nuez"}
PEANUT = {"text": "Una mesa con galletas, contienen maní", "mixed": "contienen maní"}


@pytest.mark.parametrize(
    ("entry", "caption"),
    [
        (PEANUT, "¿Contienen maní? No"),
        (PEANUT, "¿Contienen maní? No, nunca."),
        (PEANUT, "¿Contienen maní?"),
        (PEANUT, "Contienen maní. No es cierto."),
        (NUTS, "Con trazas de nuez, jamás"),
        (NUTS, "Con trazas de nuez, nunca."),
        (NUTS, "Con trazas de nuez no."),
        (NUTS, "Con trazas de nuez? Para nada."),
        (NUTS, "Sin trazas de nuez"),
        ({"text": "Contienen maní."}, "¿Contienen maní? No"),
        ({"text": "Contienen maní."}, "Contienen maní? Jamás."),
        *(
            (entry, f"{fact}{end}")
            for entry, fact in (
                (NUTS, "Con trazas de nuez"),
                (PEANUT, "Contienen maní"),
                ({"text": "Contienen maní."}, "Contienen maní"),
            )
            for end in (
                ": falso",
                ", falso.",
                ": es falso",
                ": mentira",
                " (mentira)",
                ", no es cierto",
                ", eso no es verdad",
                ", ya no",
                " ya no.",
                ": no",
            )
        ),
        (NUTS, "Es falso: con trazas de nuez"),
        ({"text": "Contienen maní."}, "Mentira: contienen maní"),
        ({"text": "Contienen maní."}, "Ya no contienen maní"),
    ],
)
def test_a_denial_on_any_side_of_it_keeps_the_notice(entry: Any, caption: str) -> None:
    assert not is_told(entry, [caption])


@pytest.mark.parametrize(
    ("entry", "caption"),
    [
        (PEANUT, "Contienen maní."),
        (PEANUT, "Galletas de la casa. Contienen maní. Pídelas hoy."),
        (PEANUT, "¿Contienen maní? Contienen maní."),
        (NUTS, "Con trazas de nuez"),
        # their next warning, added after it, does not deny it
        (PEANUT, "Contienen maní. No las dejes al sol."),
        (NUTS, "Con trazas de nuez. No apta para menores de un año."),
        (
            {"text": "No apta para menores de un año."},
            "Miel clara. No apta para menores de un año.",
        ),
        ({"text": "Contienen maní."}, "¡CONTIENEN MANÍ!"),
        ({"text": "Contienen maní."}, "Ojo: contienen maní, no las dejes al sol"),
        ({"text": "Ya no usar después de abierta."}, "Miel. Ya no usar después de abierta."),
    ],
)
def test_said_plainly_it_goes(entry: Any, caption: str) -> None:
    assert is_told(entry, [caption])
