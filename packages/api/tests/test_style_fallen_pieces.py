"""What the paid round showed of the pieces that lose the brand's style (m-25042550): a notice that
says that nothing was found beside another one that quotes it, a part of a sentence told as
missing with the image saying it, a claim that today's design takes from the scene, and a piece
that falls only for its title."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from qualify_creative.layer_spec import LayerSpec

from qualify_api.claude_tools import BudgetExhausted
from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.layer import LAYER_BUDGET_USD, LayerError
from qualify_api.creative.image_pipeline.program_title import (
    PROGRAM_TITLE,
    PROGRAM_TITLE_PARAM,
    PROGRAM_TITLE_SUFFIX,
    program_titles,
)
from qualify_api.creative.image_pipeline.style_check import stated_words
from qualify_api.creative.image_pipeline.style_fallen import denied_words
from qualify_api.creative.image_pipeline.style_layer import (
    OwnerWords,
    data_behind,
    drawable_document,
    left_out,
    refilled,
    warnings_unsaid,
)
from qualify_api.creative.image_pipeline.style_notices import (
    LEFT_OUT_PARAM,
    NOTHING_TO_TELL_TEXT,
    STYLE_FALLBACK_PARAM,
    WHICH_PART_TEXT,
    before_the_review,
    left_out_notices,
    style_notice,
)
from qualify_api.creative.image_pipeline.style_units import not_told

from .test_image_layer import _request, _response, _slide
from .test_image_layer import _run as _run_layer
from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    JsonCheckpoints,
    Priced,
    _generic,
    _missed,
    idea_scene,
    no_generation,
    on,
)
from .test_style_layer import _run, a_label
from .test_style_lost_sentences import OFFER, TABLE, _all, _by, _written
from .test_style_units import _idea

MIXED = f"{TABLE}, y {OFFER}"
PRINTED = "Los lunes, la segunda copa va por la casa"
IN_THE_CAPTION = "agrégalo al texto de la publicación con «Editar texto»."
CHECK = (
    f"Revisa que la imagen diga lo importante de: «{MIXED}». Si falta algo para tus clientes, "
    f"{IN_THE_CAPTION}"
)


def _left(topic: str, label: Any, printed: list[str]) -> list[dict[str, Any]]:
    """What today's design leaves out of what the two models read when the style was tried."""
    _request, result, _client = _written(topic, "Ven a vernos.", label)
    words = OwnerWords(owner_words=(topic,), scene_words=True)
    return warnings_unsaid(words, [result.labels], printed)


def _notices(left: list[dict[str, Any]], *caption: str, code: str = "nothing_to_tell") -> list[str]:
    missed = {STYLE_FALLBACK_PARAM: {"code": code, "detail": ""}, LEFT_OUT_PARAM: left}
    media = [SimpleNamespace(params=missed)]
    first = style_notice(media)
    assert first
    return [first[1], *left_out_notices(media, caption)]


#: the scene for the writer, for the customer for the reader; the offer, for both
APART = _by({"Una mesa": ("escena", "cliente")})


# -- a sentence that the image says in part ----------------------------------------------------


def test_the_part_that_the_image_says_is_not_told_as_missing() -> None:
    seats = f"Una mesa con 4 sillas, y {OFFER}"  # nobody says that figure in other words
    assert _notices(_left(seats, APART, ["Una mesa para ti", PRINTED])) == [
        WHICH_PART_TEXT,
        f"Escribiste: «{seats}». De eso, la imagen solo dice: «{PRINTED}». Si el resto es para tus "
        f"clientes, {IN_THE_CAPTION}",
    ]
    # and of the rest that it may say in other words, the owner is asked to look
    left = _left(MIXED, APART, ["Una mesa para ti", PRINTED])
    assert _notices(left) == [WHICH_PART_TEXT, CHECK]


@pytest.mark.parametrize(
    "printed",
    [
        "Ven a vernos",
        "Los martes, la segunda copa va por la casa",
        "Los lunes, la segunda copa no va por la casa",
        "¿Los lunes la segunda copa va por la casa?",
        "Los lunes la segunda copa",
        TABLE,
    ],
)
def test_without_that_part_whole_the_sentence_is_told_as_always(printed: str) -> None:
    [_first, note] = _notices(_left(MIXED, APART, [printed]))
    if printed in ("Ven a vernos", TABLE, "Los lunes la segunda copa"):  # they offer nothing
        assert note.startswith(f"No pusimos en la imagen esto que escribiste: «{MIXED}».")
    else:
        assert note == CHECK


def test_the_notice_goes_only_with_the_rest_or_all_of_it() -> None:
    left = _left(MIXED, APART, [PRINTED])
    for caption in (TABLE, MIXED, f"Ven hoy. {TABLE}."):
        assert left_out_notices([SimpleNamespace(params={LEFT_OUT_PARAM: left})], [caption]) == ()
    for caption in (PRINTED, "Ven a la mesa", f"No es {TABLE[0].lower()}{TABLE[1:]}"):
        assert len(_notices(left, caption)) == 2
    # the rest alone does not say the offer
    assert _left(MIXED, APART, [TABLE]) and not _left(MIXED, APART, [TABLE, PRINTED])


def test_another_text_in_the_image_changes_what_it_says() -> None:
    [one] = _left(MIXED, APART, [PRINTED])
    left = not_told(one, ["Ven a vernos"])
    assert left and "image" not in left
    assert (not_told(left, [PRINTED]) or {})["image"] == PRINTED
    assert not_told(left, [MIXED]) is None


@pytest.mark.parametrize(
    ("topic", "label"),
    [
        # it denies or limits: it may reach from a clause to the other
        (f"{TABLE} sin reserva, y {OFFER}", APART),
        (f"{TABLE}, y {OFFER}", _by({"Una mesa": ("privado", "privado")})),
        (f"{TABLE}, y {OFFER}", _by({"Una mesa": ("escena", "advertencia")})),
    ],
)
def test_in_doubt_the_whole_sentence_is_told_as_missing(topic: str, label: Any) -> None:
    assert all("image" not in one for one in _left(topic, label, [PRINTED]))


def test_when_both_agree_on_the_scene_nothing_is_told() -> None:
    """The image says all that was for the customer (rule 48 of the exam asks for a notice here)."""
    label = _by({"Una mesa": "escena"})
    assert _left(MIXED, label, [PRINTED]) == []


def test_in_crear_it_says_where_to_add_the_rest() -> None:
    seats = f"Una mesa con 4 sillas, y {OFFER}"
    for topic, start in (
        (seats, "Si el resto es para tus clientes"),
        (MIXED, "Si falta algo para tus clientes"),
    ):
        [_first, note] = _notices(_left(topic, APART, [PRINTED]))
        said = before_the_review(note, "Revisar", "Otra versión", "Pedir", "Por aprobar")
        assert said.endswith(
            f"{start}, toca «Revisar» y agrégalo al texto de la publicación con «Editar texto»."
        )


# -- the first notice ---------------------------------------------------------------------------


def test_it_never_says_that_nothing_was_found_beside_what_it_quotes() -> None:
    tip = "Engrasa la puerta cada año."
    doubt = "Esto me lo dijo un amigo y no estoy seguro."

    def label(text: str, who: str) -> dict[str, Any]:  # one of them ties it to the tip
        return a_label("consejo") if text == tip else a_label("privado", depende=who == "writer")

    first, note = _notices(_left(f"{tip} {doubt}", label, ["Cuida tu puerta"]))
    assert first == WHICH_PART_TEXT and "La próxima vez" not in first
    assert note.startswith(f"Revisa que la imagen diga lo importante de: «{tip[:-1]}».")


def test_with_nothing_for_a_customer_the_first_notice_is_the_same() -> None:
    left = _left("Que se vea elegante.", _all("app"), ["Ven a vernos"])
    assert left == [] and _notices(left) == [NOTHING_TO_TELL_TEXT]
    # with what is quoted for its «no», that notice already says what to look for
    left = _left("No pongas flores rojas.", _all("app"), ["Ven a vernos"])
    first, note = _notices(left)
    assert first == NOTHING_TO_TELL_TEXT.replace(
        "Revisa que la imagen diga lo importante antes de usarla. ", ""
    )
    assert note.startswith("Tomamos esta frase")


def test_another_reason_is_never_changed() -> None:
    left = _left(MIXED, APART, ["Ven a vernos"])
    first, *_ = _notices(left, code="texts_refused")
    assert "esta vez no pudimos usarlo" in first


# -- a claim that today's design takes from the scene --------------------------------------------

SUGAR = "Un helado sin azúcar servido en copa, junto a una ventana con lluvia."
CLAIM = "Helado sin azúcar"


def _sugar(text: str, who: str) -> dict[str, Any]:
    """What the paid round read: the reader takes the first clause for the customer's."""
    reads = who != "writer" and text.startswith("Un helado")
    return a_label("cliente") if reads else a_label("escena", "lluvia" if "lluvia" in text else "")


class Says(Priced):
    """Today's writer with these texts in each call; an exception is raised instead."""

    def __init__(self, *answers: Any, spend: Decimal = Decimal("0.007")) -> None:
        super().__init__(spend=spend)
        self.answers = list(answers)

    def __call__(self, request: Any, *, budget: Any) -> Any:
        answer = self.answers[len(self.requests)]
        result = super().__call__(request, budget=budget)
        if isinstance(answer, Exception):
            raise answer
        specs = {
            p: LayerSpec.model_validate({**s.model_dump(mode="json"), **answer})
            for p, s in result.specs.items()
        }
        return replace(result, specs=specs)


def _fallen(monkeypatch: Any, *answers: Any, topic: str = SUGAR, label: Any = _sugar) -> Any:
    title = {"linea_1": "Helado", "linea_2": "sin azúcar"}  # the style refuses it too
    scene = idea_scene(monkeypatch, topic, label, answers=2, idea__title=title)
    scene.layer = Says(*answers)
    scene.producer._layer_writer = scene.layer
    return scene


def _texts(outcome: Any) -> tuple[Any, ...]:
    [write] = outcome.media
    return tuple(write.layer.spec[slot] for slot in ("title", "subtitle", "call_phrase"))


def test_a_title_taken_from_the_scene_is_written_again_once(monkeypatch) -> None:
    scene = _fallen(monkeypatch, {"title": CLAIM}, {"title": "Un rato con lluvia"})
    outcome = scene.make()
    assert _generic(outcome) and _missed(outcome)
    assert _texts(outcome) == ("Un rato con lluvia", None, None)
    first, again = scene.layer.requests
    assert not (first.once or first.rewrite_note) and again.once
    assert f"title: «{CLAIM}»" in again.rewrite_note
    assert replace(again, once=False, rewrite_note="") == first
    [write] = outcome.media
    assert write.layer.prompt_version == "capa-v5+reescritura"
    assert PROGRAM_TITLE_PARAM not in write.params


@pytest.mark.parametrize(
    "second",
    [
        {"title": "Tu helado, sin azúcar"},
        {"title": CLAIM, "subtitle": "Un helado sin nada de azúcar"},
        RuntimeError("no answer"),
        BudgetExhausted("no money left"),
    ],
)
def test_then_the_title_is_the_program_s(monkeypatch, second: Any) -> None:
    first = {"title": CLAIM, "subtitle": "Para la lluvia"}
    scene = _fallen(monkeypatch, first, second)
    outcome = scene.make()
    title, subtitle, _ = _texts(outcome)
    assert title == PROGRAM_TITLE and "azúcar" not in str(subtitle)
    assert len(scene.layer.requests) == 2  # never a third one
    [write] = outcome.media
    assert write.params[PROGRAM_TITLE_PARAM] is True
    assert write.layer.prompt_version.endswith(PROGRAM_TITLE_SUFFIX)
    assert write.layer.spec_sha256 == LayerSpec.model_validate(write.layer.spec).spec_sha256()


@pytest.mark.parametrize(("brand", "title"), [("Casa Roble", "Casa Roble"), ("", PROGRAM_TITLE)])
def test_a_title_with_nothing_below_is_the_business_s_name(
    monkeypatch, brand: str, title: str
) -> None:
    scene = _fallen(monkeypatch, {"title": CLAIM}, {"title": CLAIM})
    monkeypatch.setattr(scene.producer, "_brand_name", lambda *_args: brand)
    outcome = scene.make()
    assert scene.layer.requests[0].brand_name == brand
    assert _texts(outcome) == (title, None, None)
    assert outcome.media[0].params[PROGRAM_TITLE_PARAM] is True


def test_a_subtitle_taken_from_the_scene_is_left_out_and_the_title_stays(monkeypatch) -> None:
    wrong = {"title": "Un rato con lluvia", "subtitle": "Con un helado sin azúcar"}
    outcome = _fallen(monkeypatch, wrong, wrong).make()
    assert _texts(outcome) == ("Un rato con lluvia", None, None)
    assert PROGRAM_TITLE_PARAM not in outcome.media[0].params


def test_the_call_stays_inside_the_cap_of_the_style(monkeypatch) -> None:
    scene = _fallen(monkeypatch, {"title": CLAIM}, {"title": "Un rato con lluvia"})
    scene.make()
    today, again = scene.layer.budgets
    assert (today.limit_usd, again.limit_usd) == (LAYER_BUDGET_USD, style_run.STYLE_BUDGET_USD)
    # it begins from all that the piece had spent, and what it took is the piece's
    assert again.spent_usd == today.spent_usd >= 2 * scene.layer.spend


def test_a_restart_pays_for_nothing_again(monkeypatch) -> None:
    rows = JsonCheckpoints()
    scene = _fallen(monkeypatch, {"title": CLAIM}, {"title": "Un rato con lluvia"})
    first, second = scene.in_queue(rows), scene.in_queue(rows)
    assert len(scene.layer.requests) == 2 and -103 in rows.rows
    assert _texts(first) == _texts(second) == ("Un rato con lluvia", None, None)


@pytest.mark.parametrize(
    ("topic", "label"),
    [
        # both say that it is for the customer
        ("Este helado va sin azúcar.", _all("cliente")),
        # a warning is always said
        ("Este helado va sin azúcar.", _all("advertencia", "Este helado")),
        # one that asks to write it
        ("Escribe sin azúcar en grande.", _all("app", "sin azúcar")),
    ],
)
def test_what_is_for_the_customer_is_never_asked_again(monkeypatch, topic: str, label: Any) -> None:
    scene = _fallen(monkeypatch, {"title": CLAIM}, topic=topic, label=label)
    outcome = scene.make()
    assert len(scene.layer.requests) <= 1
    if _generic(outcome):
        assert _texts(outcome)[0] == CLAIM


def test_a_piece_that_was_never_to_have_a_style_is_the_same(monkeypatch) -> None:
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    scene = _fallen(monkeypatch, {"title": CLAIM})
    outcome = scene.make()
    assert _texts(outcome)[0] == CLAIM and len(scene.layer.requests) == 1
    assert scene.layer.requests[0].once is False
    assert outcome.media[0].layer.prompt_version == "capa-v5"
    assert PROGRAM_TITLE_PARAM not in outcome.media[0].params


def test_what_the_drawing_asks_to_write_again_passes_the_same_rule(monkeypatch) -> None:
    """The compositor's own rewrite is as before, and what it brings is checked with no call."""
    good, bad = {"title": "Un rato con lluvia"}, {"title": CLAIM}
    scene = _fallen(monkeypatch, bad, good, bad)
    scene.composer.script = {0: ["refuse"]}
    outcome = scene.make()
    assert _texts(outcome)[0] == PROGRAM_TITLE and len(scene.layer.requests) == 3


def test_the_product_s_name_is_the_first_title() -> None:
    assert list(program_titles("Silla  Nogal", "Casa Roble", ["Ven"])) == [
        "Silla Nogal",
        PROGRAM_TITLE,
        "Casa Roble",
    ]
    assert next(program_titles("Silla Nogal", "", ["Tu silla nogal, en casa"])) == PROGRAM_TITLE
    assert list(program_titles("", "", [])) == [PROGRAM_TITLE]


def test_when_it_is_the_only_text_the_business_s_name_goes_first() -> None:
    assert list(program_titles("", "Casa  Roble", ["", " "])) == ["Casa Roble", PROGRAM_TITLE]
    assert list(program_titles("", "Casa Roble", ["Ven"])) == [PROGRAM_TITLE, "Casa Roble"]
    assert next(program_titles("Silla Nogal", "Casa Roble", [])) == "Silla Nogal"
    # with no name saved for the business there is no other
    assert list(program_titles("", " ", [""])) == [PROGRAM_TITLE]


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("Un helado sin azúcar en copa", "azúcar"),
        ("Sin azúcar ni lactosa", "azúcar lactosa"),
        ("No lleva maní, y es de la casa", "lleva maní"),
        ("Un helado con azúcar", ""),
    ],
)
def test_what_a_text_denies(text: str, words: str) -> None:
    assert denied_words(text) == stated_words(words)


def test_one_more_call_is_one_turn(monkeypatch) -> None:
    """A broken answer is not repaired there, and no answer is not asked for again."""
    monkeypatch.setattr("qualify_api.claude_tools._consumption_sink", lambda row: None)
    result, client = _run_layer(_request(once=True), _response([_slide(titulo="x" * 200)]))
    assert result.repairs == 0
    with pytest.raises(LayerError):
        _run_layer(_request(once=True), _response(None))


# -- the owner's sentence where the model said it in other words ---------------------------------

SEWN = "Las entregamos cosidas, no pegadas."
THESIS = "Encuadernamos tesis universitarias en tapa dura."


def _said_again(
    topic: str, text: str, label: Any = None, **more: Any
) -> tuple[Any, Any, list[str]]:
    """What the image says in its text, the piece, and what is quoted to the owner."""
    request, result, client = _written(topic, text, label or _all("cliente"), **more)
    left = left_out(request, result.recipe, result.content, result.labels) if result.recipe else []
    return result.written.get("idea.text"), result, [one["text"] for one in left]


def test_a_sentence_said_in_other_words_is_printed_as_they_wrote_it() -> None:
    text, result, left = _said_again(THESIS, "Encuadernamos tus tesis del mundo entero.")
    assert text == THESIS and left == []
    assert "idea.text" not in result.why_dropped


def test_of_two_sentences_none_goes_alone() -> None:
    """The other one may be its condition, and they are never joined by us, though both fit."""
    text, _result, left = _said_again(
        f"{THESIS} {SEWN}", "Encuadernamos tesis universitarias y las entregamos cosidas."
    )
    assert text is None and left == [THESIS, SEWN]


def test_it_costs_no_other_call_and_the_requests_are_the_same() -> None:
    reworded = "Encuadernamos tus tesis del mundo entero."
    _request, result, client = _written(THESIS, reworded, _all("cliente"))
    assert result.repairs == 0 and result.written["idea.text"] == THESIS
    _request, _result, whole = _written(THESIS, THESIS, _all("cliente"))
    assert len(client.requests) == len(whole.requests)


@pytest.mark.parametrize(
    ("topic", "text", "label"),
    [
        # it does not fit whole: it is never cut
        (f"Encuadernamos tesis {'muy ' * 60}largas.", "Encuadernamos tus tesis en Marte.", None),
        # hours that they did not save
        ("Atendemos de martes a viernes.", "Atendemos siempre, de martes a viernes.", None),
        # a note, a scene and an order are not for the customer
        (THESIS, "Encuadernamos tus tesis en Marte.", _all("privado")),
        (THESIS, "Encuadernamos tus tesis en Marte.", _all("escena")),
        (THESIS, "Encuadernamos tus tesis en Marte.", _all("app")),
        # the models do not agree
        (THESIS, "Encuadernamos tus tesis en Marte.", _by({"Enc": ("cliente", "escena")})),
    ],
)
def test_what_may_not_be_printed_stays_out(topic: str, text: str, label: Any) -> None:
    _text, result, left = _said_again(topic, text, label)
    assert "idea.text" not in result.written
    if result.recipe and label is None:
        assert left


def test_a_day_goes_only_with_all_the_rest() -> None:
    day = "El viernes hay taller de origami."
    text, _result, left = _said_again(day, "Ven a hacer origami en Marte.")
    assert text == day and left == []
    text, _result, left = _said_again(f"{day} {SEWN}", "Ven a hacer origami en Marte.")
    assert text is None and left == [day, SEWN]


def test_a_text_that_can_stay_is_not_touched() -> None:
    text, _result, _left = _said_again(f"{THESIS} {SEWN}", SEWN)
    assert text == SEWN


def test_a_text_that_the_model_leaves_empty_when_asked_again_is_theirs_too() -> None:
    """The title was refused: the model is asked again, and leaves the text empty as it is told."""
    request, first = _idea(THESIS, "La mejor|del mundo", "Encuadernamos tus tesis en Marte.")
    _request, second = _idea(THESIS, "Un rato|para ti", "")
    result, _client = _run(request, first, second, labels=_all("cliente"))
    assert result.repairs == 1 and result.written["idea.text"] == THESIS


def test_it_goes_when_the_other_one_is_the_title() -> None:
    reworded, title = "Van cosidas y entregamos en Marte.", "Hacemos tesis|en tapa dura"
    text, _result, left = _said_again(f"Hacemos tesis en tapa dura. {SEWN}", reworded, title=title)
    assert text == SEWN and left == []


# -- a title of the program's, when it is all that the piece lacks --------------------------------

BAD = "La mejor|del mundo"


def _titled(topic: str, text: str, label: Any = None, title: str = BAD) -> tuple[Any, Any]:
    request, result, _client = _written(topic, text, label or _all("cliente"), title)
    return request, result


def test_the_piece_that_only_lacks_a_title_keeps_the_style() -> None:
    _request, result = _titled(THESIS, THESIS)
    assert result.written["idea.title"].replace("|", " ").strip() == PROGRAM_TITLE
    assert result.written["idea.text"] == THESIS
    assert result.program_title and not result.safe_title and result.repairs == 1


@pytest.mark.parametrize(
    ("topic", "label"),
    [
        (f"{THESIS} {SEWN}", None),  # the other is left out
        (f"{THESIS} Ponle fondo azul.", _by({"Ponle": "app"})),
        (f"{THESIS} El proveedor nos falló.", _by({"El": "privado"})),
        (f"{THESIS} Una mesa con libros.", _by({"Una": "escena"})),
        (f"{THESIS} Contiene maní.", _by({"Contiene": "advertencia"})),
        (f"{THESIS} Abrimos los lunes.", None),  # hours that they did not save
        (THESIS, _by({"Enc": ("cliente", "app")})),
    ],
)
def test_never_when_something_is_left_out_or_is_not_for_the_customer(topic, label) -> None:
    _request, result = _titled(topic, THESIS, label)
    assert not result.program_title and PROGRAM_TITLE not in str(result.written)


def test_never_when_no_sentence_is_printed() -> None:
    _request, result = _titled(THESIS, "")
    assert not result.recipe and not result.program_title


def test_it_goes_with_the_sentence_that_the_program_put() -> None:
    _request, result = _titled(THESIS, "Encuadernamos tus tesis en Marte.")
    assert result.program_title and result.written["idea.text"] == THESIS


def test_a_title_that_can_stay_is_the_model_s() -> None:
    _request, result = _titled(THESIS, THESIS, title="Un rato|para ti")
    assert not result.program_title and result.written["idea.title"] == "Un rato|para ti"


def test_the_same_piece_later_is_not_written_again() -> None:
    """New data of the business: the texts are checked again, for free, and the title is ours."""
    request, result = _titled(THESIS, THESIS)
    kept = (result.recipe, result.written, result.phrases)
    behind = data_behind(request)
    base = replace(request.base, facts=replace(request.base.facts, payment="Efectivo"))
    now = replace(request, base=base)
    assert data_behind(now) != behind
    assert refilled(now, *kept, behind, result.labels) == result.content
    without = {p: t for p, t in result.written.items() if p != "idea.text"}
    assert refilled(now, result.recipe, without, result.phrases, behind, result.labels) is None


def test_when_their_sentence_has_no_room_the_title_does_not_go_alone(monkeypatch) -> None:
    request, result = _titled(THESIS, THESIS)

    def problems(_document: Any, _recipe: str, content: Any) -> list[str]:
        return ["no room"] if content["idea"].get("text") else []

    monkeypatch.setattr(style_run, "content_problems", problems)
    plan = SimpleNamespace(document=drawable_document(request.style), request=request)
    texts = {k: getattr(result, k) for k in ("recipe", "written", "phrases", "labels")}
    texts["program_title"] = True
    _content, broken, no_room = style_run._fitted(plan, texts, dict(result.content))
    assert broken and "idea.text" in no_room


def test_the_piece_says_that_the_title_is_the_program_s(monkeypatch) -> None:
    title = {"linea_1": "La mejor", "linea_2": "del mundo"}
    texts = {"idea__title": title, "idea__text": THESIS}
    scene = idea_scene(monkeypatch, THESIS, _all("cliente"), answers=2, **texts)
    [write] = scene.make().media
    assert write.params[PROGRAM_TITLE_PARAM] is True and not write.params["layer_safe_title"]
    scene = idea_scene(monkeypatch, THESIS, _all("cliente"), idea__text=THESIS)
    [write] = scene.make().media
    if not _generic(SimpleNamespace(media=(write,))):
        assert PROGRAM_TITLE_PARAM not in write.params
