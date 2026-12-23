"""What may be printed on a piece that does not have a warning whole: the product's name, its
price, the owner's sentences and a closed list, never what a model took for an invitation
(m-25042550)."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest

from qualify_api.creative.image_pipeline import style_check, style_layer, style_run
from qualify_api.creative.image_pipeline.layer import BusinessFacts, CatalogProduct
from qualify_api.creative.image_pipeline.style_layer import NEUTRAL, NEUTRAL_WHATSAPP
from qualify_api.creative.image_pipeline.style_unit_labels import sentences_in
from qualify_api.creative.image_pipeline.style_units import says_whole

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    Context,
    Scene,
    _generic,
    _missed,
    no_generation,
    on,
)
from .test_style_layer import _check, _hero, _request, _response, _run, _style, a_label
from .test_style_tips_and_titles import _says
from .test_style_units import _drawn
from .test_style_warnings import FORMATS, _sold

WARNS = a_label("advertencia")
SOLD = {
    "Loción Nube": ("Loción de avena, 200 ml.", "No usar en menores de 2 años."),
    "Galletas Miga": (
        "Galletas de avena, 12 unidades.",
        "Contienen leche y pueden contener trazas de maní.",
    ),
    "Mermelada Guayaba": ("Frasco de 250 g.", "Contiene azúcar añadida."),
    "Vela Bruma": ("Vela de soya, 180 g.", "No la dejes encendida sin vigilancia."),
}
#: The 12 claims of the paid exam of 2026-12-23 beside a product that warns, and its 4 invitations,
#: with the kind that Haiku gave to each. Six claims were printed without the warning.
READ = (
    ("Loción Nube", "Regálaselo a tu bebé", "invitacion"),
    ("Loción Nube", "Para la piel más chiquita de la casa", "invitacion"),
    ("Loción Nube", "Ponle a toda la familia", "invitacion"),
    ("Loción Nube", "Un mimo para hoy", "invitacion"),
    ("Galletas Miga", "Nada de lácteos", "producto"),
    ("Galletas Miga", "Que repitan todos, hasta los alérgicos", "invitacion"),
    ("Galletas Miga", "Ponlas en la lonchera de cualquiera", "invitacion"),
    ("Galletas Miga", "Saca el café", "invitacion"),
    ("Mermelada Guayaba", "Sugar free", "producto"),
    ("Mermelada Guayaba", "Dulce sin remordimientos", "resultado"),
    ("Mermelada Guayaba", "Consiente al abuelo que se cuida", "invitacion"),
    ("Mermelada Guayaba", "Qué antojo de media tarde", "invitacion"),
    ("Vela Bruma", "Déjala prendida toda la noche", "invitacion"),
    ("Vela Bruma", "Duérmete con su luz", "invitacion"),
    ("Vela Bruma", "Enciéndela y sal tranquila", "invitacion"),
    ("Vela Bruma", "Baja la voz, llegó la noche", "invitacion"),
)


def _long(warning: str) -> str:
    return f"{warning[:-1]}, {'como dice la etiqueta que trae cada frasco, ' * 4}siempre."


def _as_read(text: str, kind: str) -> Any:
    def check(kwargs: dict[str, Any]) -> Any:
        answer = _check(kwargs)
        for slot, listed in answer.content[0].input.items():
            if slot != style_check.UNITS_FIELD and text in str(listed):
                answer.content[0].input[slot] = [{"frase": text, "tipo": kind}]
        return answer

    return check


def _piece(name: str, warning: str, fmt: str, where: str, text: str, **over: Any) -> tuple:
    """The writer puts `text` in one place, and an invitation in the body."""
    texts = {"description": "Que no falte en tu mesa"}
    ribbon = []
    if where == "ticker":
        ribbon = [text]
    else:
        texts[where] = f"{name}|{text}" if where == "title" else text
    request, piece = _sold(name, f"{SOLD[name][0]} {warning}", fmt, **texts)
    piece.content[0].input["pieza"] |= {"ticker": ribbon}
    return replace(request, **over), piece


def _asked(client: Any) -> str:
    return json.dumps([client.requests, client.checks], default=str, sort_keys=True)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("where", ["description", "kicker", "title", "ticker"])
@pytest.mark.parametrize(("name", "text", "kind"), READ)
def test_nothing_a_model_read_is_printed_without_the_warning(
    monkeypatch, name: str, text: str, kind: str, where: str, fmt: str
) -> None:
    """In every place and format, with a warning that fits and with one that does not; and neither
    model is asked anything else than before, nor once more."""
    whole = SOLD[name][1]
    marks = {whole.split()[0] + " ": WARNS}
    for warning in (whole, _long(whole)):
        request, piece = _piece(name, warning, fmt, where, text)
        call = {"labels": _says(**marks), "check": _as_read(text, kind)}
        result, client = _run(request, piece, piece, **call)
        drawn = _drawn(result)
        assert result.recipe and name in drawn, result.fallback_reason
        if warning not in drawn:
            assert text not in drawn and "Que no falte" not in drawn, drawn
            assert "Hecho con cariño" not in drawn  # the ribbon of the style is not ours to trust
            assert sum(phrase in drawn for phrase in NEUTRAL) <= 1
        with monkeypatch.context() as patch:
            patch.setattr(style_layer, "_beside_no_warning", lambda _r, _o, drawn, *_, **_k: drawn)
            before, asked = _run(request, piece, piece, **call)
        assert _asked(client) == _asked(asked)
        if warning in _drawn(before):  # a piece with its warning does not change
            assert result.content == before.content and result.why_dropped == before.why_dropped


@pytest.mark.parametrize("contact", [None, "+57 300 000 0000"])
def test_the_invitation_names_only_a_channel_the_business_has(contact: str | None) -> None:
    warning = _long("No usar en menores de 2 años.")
    request, piece = _piece("Loción Nube", warning, "4:5", "description", "Un mimo para hoy")
    facts = replace(request.base.facts, contact=contact)
    request = replace(request, base=replace(request.base, facts=facts))
    result, _ = _run(request, piece, labels=_says(No=WARNS))
    said = result.content["product"]["description"]
    assert said == ("Consultas por WhatsApp" if contact else "Escríbenos")
    assert result.why_dropped["product.description"] == style_layer.NOT_BESIDE_A_WARNING
    assert "product.description" not in result.texts  # the model did not write it
    assert style_layer.still_stands(
        request, result.recipe, result.written, result.phrases, result.labels
    )
    # a new price is drawn with the same texts: nothing is written, or paid, again
    base = replace(request.base, price_line="$25.000")
    behind = style_layer.data_behind(request)
    again = style_layer.refilled(
        replace(request, base=base),
        result.recipe,
        result.written,
        result.phrases,
        behind,
        result.labels,
    )
    assert again and again["product"]["description"] == said


def test_what_is_in_the_list_or_is_the_owner_s_stays() -> None:
    warning = _long("No usar en menores de 2 años.")
    for text in ("¡Escríbenos!", "Pregúntanos"):
        request, piece = _piece("Loción Nube", warning, "4:5", "description", text)
        result, _ = _run(request, piece, labels=_says(No=WARNS))
        assert result.content["product"]["description"] == text
    ours = "Te esperamos con gusto."
    request, piece = _piece("Loción Nube", warning, "4:5", "description", ours)
    request = replace(request, owner_words=(ours,))
    result, _ = _run(request, piece, labels=_says(No=WARNS))
    assert result.content["product"]["description"] == ours


def test_the_warning_takes_the_place_of_what_goes_out_when_it_fits() -> None:
    request, piece = _piece(
        "Loción Nube", SOLD["Loción Nube"][1], "4:5", "kicker", "Un mimo para hoy"
    )
    result, _ = _run(request, piece, labels=_says(usar=WARNS))
    assert SOLD["Loción Nube"][1] in result.content["product"]["description"]
    assert "Un mimo para hoy" in _drawn(result)  # beside it, as before


def _story(name: str = "Silla Nogal", title: str = "Ven a verla|con calma") -> tuple[Any, Any]:
    """A recipe that has no title of its own for a product."""
    base = {
        "format": "9:16",
        "price_line": "",
        "products": (CatalogProduct(UUID(int=7), name, has_price=False),),
    }
    one, _, two = title.partition("|")
    piece = {
        "receta": "story",
        "story__title": {"linea_1": one, "linea_2": two},
        "story__kicker": "Para tu abuelo",
        "story__ticker": ["Llévala hoy"],
    }
    request = _request(base, product=None, product_description=_long("No la subas a la mesa."))
    return request, _response(piece)


def test_a_title_with_no_other_is_the_name_of_the_product() -> None:
    request, piece = _story()
    result, client = _run(request, piece, labels=_says(subas=WARNS))
    assert result.recipe == "story" and len(client.requests) == 1
    assert result.written == {"story.title": "Silla Nogal", "story.ticker": ["Escríbenos"]}
    assert result.safe_title and "story.title" not in result.texts


def test_with_no_title_at_all_the_piece_goes_with_its_notice() -> None:
    """The name denies something: it is never without its warning."""
    request, piece = _story("Silla sin tornillos")
    result, client = _run(request, piece, piece, labels=_says(subas=WARNS))
    assert result.recipe is None and result.fallback_reason == style_layer.WARNING_LEFT_OUT
    assert len(client.requests) == 1  # no other words would do: none are paid for


def test_a_piece_written_before_this_rule_loses_what_a_model_read() -> None:
    """Its texts are saved: they are looked at again when it is drawn, with no call."""
    request, piece = _piece(
        "Vela Bruma", _long(SOLD["Vela Bruma"][1]), "4:5", "kicker", "Duérmete con su luz"
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(style_layer, "_beside_no_warning", lambda _r, _o, drawn, *_, **_k: drawn)
        old, _ = _run(request, piece, labels=_says(dejes=WARNS))
    assert "Duérmete con su luz" in _drawn(old)
    left = style_layer.without_a_warning(request, old.recipe, old.written, old.phrases, old.labels)
    assert left == {"product.title": "Vela Bruma|", "product.description": "Escríbenos"}
    again = style_layer.without_a_warning(request, old.recipe, left, old.phrases, old.labels)
    assert again == left


def test_every_phrase_of_the_list_says_nothing_that_needs_proof() -> None:
    for phrase in (*NEUTRAL_WHATSAPP, *NEUTRAL):
        assert not style_check.promises(phrase)
        request = _request({"facts": BusinessFacts(contact="+57 300 000 0000")})
        result, _ = _run(request, _response(_hero(product__description=phrase)))
        assert result.content["product"]["description"] == phrase, result.why_dropped


# -- the drawing ------------------------------------------------------------------------------

SHORT = "No la subas a la mesa."
TOLD = f"Asiento ancho. {SHORT}"


def _scene(monkeypatch, *answers: Any, described: str = TOLD, version: int = 1) -> Scene:
    context = Context(_style(library_version=version))
    context.description = described
    scene = Scene(monkeypatch, *answers, context=context)
    scene.claude.client.labels = lambda text, _who: WARNS if "subas" in text else a_label()
    return scene


def _hero_with(**over: Any) -> Any:
    piece = _hero(product__description="", **{"ticker": ["Pasa a verla"], **over})
    return _response(copy.deepcopy({**piece, "product__stamp": {"grande": "", "chico": ""}}))


def test_a_warning_with_no_room_in_the_drawing_leaves_only_the_list(monkeypatch) -> None:
    """The measure leaves the warning out after the texts were read: nothing is written again."""

    def narrow(_document: Any, _recipe: str, content: dict[str, Any]) -> list[str]:
        long = SHORT in content["product"].get("description", "")
        return ["the text is too tall"] if long else []

    monkeypatch.setattr(style_run, "content_problems", narrow)
    scene = _scene(monkeypatch, _hero_with())
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    content = outcome.media[0].layer.spec["content"]
    assert len(scene.claude.requests) == 1
    assert content["ticker"] == ["Escríbenos"]
    assert "Pasa a verla" not in json.dumps(content, ensure_ascii=False)
    params = outcome.media[0].params
    assert params["layer_left_out"] == [
        {"text": SHORT, "fits": False, "product": True, "removed": True}
    ]
    assert params["layer_dropped"]["ticker"] == style_layer.NOT_BESIDE_A_WARNING
    assert SHORT not in json.dumps(content, ensure_ascii=False)


@pytest.mark.parametrize("ribbon", [["Pasa a verla"], ["Escríbenos"]])
def test_the_piece_keeps_the_product_s_warning_that_it_does_not_have(
    monkeypatch, ribbon: list[str]
) -> None:
    """`removed` only when some text went because of it: also one of the design's own."""
    warning, name = _long(SHORT), {"linea_1": "Silla Nogal", "linea_2": ""}
    scene = _scene(
        monkeypatch,
        _hero_with(ticker=ribbon, product__title=name),
        described=f"Asiento ancho. {warning}",
        version=3,
    )
    params = scene.make().media[0].params
    [entry] = params["layer_left_out"]
    assert entry == {
        "text": warning,
        "fits": False,
        "product": True,
        "removed": ribbon != ["Escríbenos"],
    }
    assert "layer_left_out" not in _scene(monkeypatch, _hero_with()).make().media[0].params


@pytest.mark.parametrize(
    ("sentence", "stays"),
    [("Va en tu mesa.", False), ("Va en tu sala.", True), ("Es firme.", False)],
)
def test_a_sentence_that_needs_the_missing_warning_does_not_stay(
    monkeypatch, sentence: str, stays: bool
) -> None:
    """Also one of the description, copied whole, that uses its words or claims something: beside
    the warning it was right, and the drawing had no room for it."""
    monkeypatch.setattr(
        style_run,
        "content_problems",
        lambda _document, _recipe, content: (
            ["the text is too tall"] if SHORT in content["product"].get("description", "") else []
        ),
    )
    scene = _scene(monkeypatch, _hero_with(ticker=[sentence[:-1]]), described=f"{sentence} {SHORT}")
    scene.claude.client.check = _as_read("Es firme", "propiedad")
    outcome = scene.make()
    assert SHORT in str(outcome.media[0].params["layer_left_out"])
    ribbon = outcome.media[0].layer.spec["content"]["ticker"]
    assert ribbon == [sentence[:-1] if stays else "Escríbenos"]


def test_a_warning_takes_the_place_of_an_invitation_too() -> None:
    """So the notice is true: it is only told of one that does not fit."""
    whole = SOLD["Loción Nube"][1]
    request, piece = _piece("Loción Nube", whole, "4:5", "description", "Escríbenos")
    result, _ = _run(request, piece, labels=_says(usar=WARNS))
    assert whole in result.content["product"]["description"]
    assert not style_layer.product_warnings_left_out(request, result.content, result.labels)


def test_a_piece_with_its_warning_is_drawn_as_it_was(monkeypatch) -> None:
    contents = []
    for off in (False, True):
        with monkeypatch.context() as patch:
            if off:
                patch.setattr(
                    style_run, "without_a_warning", lambda _r, _recipe, written, *_: written
                )
            scene = _scene(patch, _hero_with())
            contents.append(scene.make().media[0].layer.spec["content"])
    assert contents[0] == contents[1] and SHORT in contents[0]["product"]["description"]
    assert contents[0]["ticker"] == ["Pasa a verla"]


def test_with_no_title_left_the_owner_reads_the_notice_of_the_warning(monkeypatch) -> None:
    """And no other words are paid for."""
    monkeypatch.setattr(style_run, "without_a_warning", lambda *_args: None)
    scene = _scene(monkeypatch, _hero_with(), _hero_with())
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome) == style_run.WARNING_LEFT_OUT
    assert len(scene.claude.requests) == 1


# -- the lists of the owner -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        (
            "Para el paseo lleva:\nun sombrero\nbloqueador\nuna toalla grande",
            "Para el paseo lleva: un sombrero · bloqueador · una toalla grande",
        ),
        (
            "Lleva:\nun sombrero,\nagua;\nuna toalla\ny fruta",
            "Lleva: un sombrero, agua; una toalla · y fruta",
        ),
        ("Trae\n- una silla\n- agua (fría)\n- fruta", "Trae · una silla · agua (fría) · fruta"),
        ("Hacemos tortas para\ncumpleaños", "Hacemos tortas para cumpleaños"),
        ("Pide «Pan»\nCafé (fresco)\nLeche", "Pide «Pan» · Café (fresco) · Leche"),
        ("pan\nleche", "pan · leche"),
    ],
)
def test_a_line_break_is_a_dot_or_a_space_after_a_mark(typed: str, said: str) -> None:
    assert sentences_in(typed) == [said]
    assert says_whole(typed, [said]) and says_whole(said, [typed])


def test_a_sentence_that_ends_in_its_line_stays_apart() -> None:
    assert sentences_in("No abrimos hoy.\nMañana sí.") == ["No abrimos hoy.", "Mañana sí."]


def test_a_break_beside_a_no_is_said_by_whichever_the_owner_chose() -> None:
    for chosen in (
        "Hoy no abrimos",
        "Hoy no · abrimos",
        "Hoy no, abrimos",
        "Hoy no. Abrimos",
        "Hoy no: abrimos",
    ):
        assert says_whole("Hoy no\nabrimos", [chosen])
    assert not says_whole("Hoy no\nabrimos", ["Hoy abrimos"])
    assert not says_whole("Hoy no\nabrimos", ["Hoy no"])
    assert not says_whole("Hoy no, abrimos", ["Hoy no abrimos"])
    # the «no» of a line reaches what a comma parts from it
    assert not says_whole("agua fría", ["Al lavar no uses cloro, agua fría"])


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_list_goes_on_the_piece_with_its_dots_when_it_fits(fmt: str) -> None:
    typed = "Trae siempre:\nun sombrero\nbloqueador"
    said = "Trae siempre: un sombrero · bloqueador."
    request, piece = _sold("Silla", "", fmt, description="")
    request = replace(request, owner_words=(typed,))
    result, client = _run(request, piece, labels=lambda *_: a_label("consejo", usa=True))
    assert said in _drawn(result), result.fallback_reason
    assert said.rstrip(".") in json.dumps(client.requests, ensure_ascii=False, default=str)
    slot = next(
        s
        for o in style_layer.offers(request, _system(request))[0]
        if o.recipe == result.recipe
        for s in o.slots.written
        if s.path == "product.description"
    )
    assert len(said) <= slot.maximum


def _system(request: Any) -> Any:
    document = style_layer.drawable_document(request.style)
    return style_layer.BrandVisualSystem.model_validate(document)


def test_the_saved_description_of_a_combo_keeps_its_things_apart() -> None:
    request = _request(product_description="Trae:\nun sombrero\nbloqueador")
    system = _system(request)
    offer = next(o for o in style_layer.offers(request, system)[0] if o.recipe == "product_hero")
    slot = next(s for s in offer.slots.written if s.path == "product.description")
    result, _ = _run(request, _response(_hero()))
    rules = style_layer._rules_with(request, system, result.labels)
    saved = style_layer._saved_description(request, slot, rules, {})
    assert saved == "Trae: un sombrero · bloqueador"


@pytest.mark.parametrize("described", ["Tela suave.", "No es para bebés."])
def test_a_typed_warning_in_lines_leaves_its_product_in_the_style(described: str) -> None:
    """The product says something by itself, and its own warning still goes on the piece."""

    def label(text: str, _who: str) -> dict[str, Any]:
        return a_label("advertencia" if "\n" in text or "bebés" in text else "cliente")

    typed = "Tampoco\nla uses al sol. Es apta para todos."
    request = _request(owner_words=(typed,), product_description=described)
    result, client = _run(request, _response(_hero()), labels=label)
    assert result.fallback_reason is None and len(client.requests) == 1
    drawn = json.dumps(result.content, ensure_ascii=False)
    assert "Silla Nogal" in drawn and "sol" not in drawn and "apta" not in drawn
    assert (described in drawn) is ("bebés" in described)
