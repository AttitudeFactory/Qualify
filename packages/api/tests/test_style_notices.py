"""What the owner reads when a publication missed the brand's style (m-25192166)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_notices as notices
from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.image_pipeline.style_units import FACT_LOST_ALONE
from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX, DraftDetail, DraftWarning

CODES = (
    style_run.NO_RECIPE,
    style_run.DOES_NOT_FIT,
    style_run.FILE_MISSING,
    style_run.STYLE_UNREADABLE,
    style_run.TEXTS_REFUSED,
    style_run.DRAWING_REFUSED,
    style_run.RENDER_FAILED,
    style_run.FAILED,
    style_run.SWITCHED_OFF,
)


def _params(code: str, detail: str = "") -> dict[str, Any]:
    return style_run.StyleFallback(code, detail).params()


@pytest.mark.parametrize(
    ("code", "detail", "text"),
    [
        (style_run.NO_RECIPE, "square: no recipe", notices.NO_DESIGN_TEXT),
        (
            style_run.NAME_TOO_LONG,
            "product_hero: too wide",
            "Esta publicación salió sin el estilo de tu marca: el nombre del producto es muy largo "
            "para ese diseño. Puedes usarla así.",
        ),
        (style_run.DOES_NOT_FIT, "price", notices.DOES_NOT_FIT_TEXT),
        (style_run.FILE_MISSING, "the brand's logo: FileNotFoundError", notices.LOGO_GONE_TEXT),
        (style_run.FILE_MISSING, "the brand's logo", notices.LOGO_GONE_TEXT),  # an empty file
        (style_run.FILE_MISSING, "the brand's logo: TimeoutError", notices.AGAIN_TEXT),
        (style_run.FILE_MISSING, "the product's cutout: ObjectNotFound", notices.CUTOUT_GONE_TEXT),
        (style_run.FILE_MISSING, "a photo of the style: ObjectNotFound", notices.PHOTO_GONE_TEXT),
        (style_run.FILE_MISSING, "a photo of the style: ReadTimeout", notices.AGAIN_TEXT),
        (style_run.FILE_MISSING, "the style draws a medium that is gone", notices.PHOTO_GONE_TEXT),
        *((code, "x", notices.AGAIN_TEXT) for code in CODES[3:-1]),
        (style_run.SWITCHED_OFF, "", notices.SWITCHED_OFF_TEXT),
        ("a code of tomorrow", "", notices.AGAIN_TEXT),
    ],
)
def test_each_reason_has_its_sentence(code: str, detail: str, text: str) -> None:
    assert notices.fallback_text(_params(code, detail)) == text


def test_nothing_is_said_of_a_piece_that_missed_nothing() -> None:
    assert notices.fallback_text(None) == notices.fallback_text({}) == ""
    assert notices.style_notice([SimpleNamespace(params={"composer": "brand_still"})]) is None


def test_every_sentence_says_what_happened_first_and_one_next_step() -> None:
    texts = [v for k, v in vars(notices).items() if k.endswith("_TEXT")]
    names = [notices.fallback_text(_params(code)) for code in notices.NAME_REASONS]
    assert len(texts) == 15
    assert len(set(names)) == 4 and all("el nombre del producto" in text for text in names)
    for text in texts + names:
        assert text.startswith(
            ("Esta publicación salió sin el estilo de tu marca: ", "Esta versión salió sin el ")
        )
        two = ("NOTHING_TO_TELL", "NAME_AND_WARNING", "WARNING_LEFT_OUT")
        steps = 2 if text in [getattr(notices, f"{name}_TEXT") for name in two] else 1
        assert text.count(". ") == steps and text.endswith(".") and len(text) < 270


def test_a_piece_whose_warning_is_not_there_asks_to_check_it() -> None:
    start = "Esta publicación salió sin el estilo de tu marca: "
    assert start + (
        "escribiste la advertencia junto con lo que se ve en la foto y no pudimos separarla. "
        "Revisa que la publicación la diga antes de usarla, o crea otra con la advertencia en una "
        "frase aparte."
    ) == notices.fallback_text(_params(style_run.WARNING_IN_SCENE))
    assert start + (
        "tu advertencia no cabe completa en ese diseño y no quisimos cortarla. Revisa que la "
        "publicación la diga antes de usarla. También puedes crear otra con la advertencia más "
        "corta."
    ) == notices.fallback_text(_params(style_run.WARNING_LEFT_OUT))
    assert start + (
        "una frase tuya está escrita en varios renglones y no sabemos cómo unirla sin cambiar lo "
        "que dice. Revisa la publicación antes de usarla, o crea otra con esa frase en un solo "
        "renglón."
    ) == notices.fallback_text(_params(style_run.SENTENCE_IN_LINES))
    quoted = _params(style_run.SENTENCE_IN_LINES)
    quoted[notices.STYLE_FALLBACK_PARAM]["text"] = "Hoy no\nabrimos"
    assert notices.fallback_text(quoted).startswith(
        start + "tu frase «Hoy no / abrimos» está escrita en varios renglones y no sabemos cómo"
    )
    assert notices.kept_reason(style_run.SENTENCE_IN_LINES, "", "Hoy no\nabrimos") == (
        "tu frase «Hoy no / abrimos» está escrita en varios renglones y no sabemos cómo unirla sin "
        "cambiar lo que dice"
    )
    for code in (style_run.NOTHING_TO_TELL, style_run.NAME_AND_WARNING):
        text = notices.fallback_text(_params(code))
        assert ". Revisa la publicación antes de usarla. " in text and "Revísala" not in text


def _detail(*media: dict[str, Any] | None, **over: Any) -> DraftDetail:
    fields: dict[str, Any] = {
        name: None for name in DraftDetail.__dataclass_fields__ if name != "media"
    }
    rows = tuple(SimpleNamespace(params=p, position=i) for i, p in enumerate(media))
    return DraftDetail(**{**fields, "media": rows, **over})


def _note(detail: DraftDetail) -> str:
    """The only notice of what is not said, "" without one."""
    [note] = detail.notes or ("",)
    return note


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (style_run.WARNING_LEFT_OUT, notices.WARNING_LEFT_OUT_TEXT),
        (style_run.WARNING_IN_SCENE, notices.WARNING_IN_SCENE_TEXT),
        (style_run.SENTENCE_IN_LINES, notices.SENTENCE_IN_LINES_TEXT),
        (style_run.NOTHING_TO_TELL, notices.NOTHING_TO_TELL_TEXT),
    ],
)
def test_the_owner_s_words_are_why(code: str, text: str) -> None:
    """Not «inténtalo de nuevo»: the same words would end the same."""
    assert notices.fallback_text(_params(code)) == text
    assert _detail(_params(code)).warnings == (DraftWarning(f"brand_style:{code}", text),)
    assert notices.kept_step(notices.kept_cause(code, "x")) == "Puedes seguir con ella."


def test_a_piece_with_nothing_of_theirs_says_why() -> None:
    """Never of a piece that is kept: another version of a styled one keeps the style."""
    code, text = style_run.FACT_IN_SCENE, notices.FACT_IN_SCENE_TEXT
    assert notices.fallback_text(_params(code)) == text
    assert _detail(_params(code)).warnings == (DraftWarning(f"brand_style:{code}", text),)


def test_the_piece_says_it_once_beside_its_other_notices() -> None:
    price = {"composition_warnings": [{"code": "price", "detail": "El precio no cupo."}]}
    missed = _params(style_run.NO_RECIPE)
    detail = _detail({**price, **missed}, missed)
    assert detail.warnings == (
        DraftWarning("price", "El precio no cupo."),
        DraftWarning("brand_style:no_recipe", notices.NO_DESIGN_TEXT),
    )
    assert _detail({}, None).warnings == ()


@pytest.mark.parametrize(
    ("code", "detail", "step"),
    [
        ("no_recipe", "", notices.KEPT_NO_DESIGN_STEP),
        ("name_too_long", "product_hero: too wide", notices.KEPT_NO_DESIGN_STEP),
        ("does_not_fit", "price", notices.KEPT_NO_DESIGN_STEP),
        ("name_has_symbol", "product_hero: hashtag", notices.KEPT_NO_DESIGN_STEP),
        ("render_failed", "x", notices.KEPT_AGAIN_STEP),
        # it is gone: the same would happen again, so trying again is not offered
        ("file_missing", "the brand's logo: ObjectNotFound", notices.KEPT_LOGO_STEP),
        ("file_missing", "the product's cutout: FileNotFoundError", notices.KEPT_CUTOUT_STEP),
        ("file_missing", "a photo of the style: ObjectNotFound", notices.KEPT_PHOTO_STEP),
        ("file_missing", "the style draws a medium that is gone", notices.KEPT_PHOTO_STEP),
        # it only did not answer
        ("file_missing", "the brand's logo: ReadTimeout", notices.KEPT_AGAIN_STEP),
        ("file_missing", "a photo of the style: ReadTimeout", notices.KEPT_AGAIN_STEP),
    ],
)
def test_a_piece_that_stays_says_what_to_do(code: str, detail: str, step: str) -> None:
    cause = notices.kept_cause(code, detail)
    assert cause.startswith(f"brand_style:{code}")
    assert notices.kept_step(cause) == step


@pytest.mark.parametrize(
    ("code", "detail", "reason"),
    [
        (
            "warning_left_out",
            "",
            "tu advertencia no cabe completa en ese diseño y no quisimos cortarla",
        ),
        (
            "nothing_to_tell",
            "",
            "no encontramos en lo que escribiste nada para contarles a tus clientes",
        ),
        (
            "name_and_warning",
            "",
            "el nombre del producto habla de lo mismo que su advertencia y no caben juntos en "
            "ese diseño",
        ),
        ("file_missing", "the brand's logo: ObjectNotFound", "no encontramos tu logo"),
        (
            "file_missing",
            "the product's cutout: FileNotFoundError",
            "no encontramos la foto sin fondo de tu producto",
        ),
        (
            "file_missing",
            "a photo of the style: ObjectNotFound",
            "falta una de las fotos de ese estilo",
        ),
        # it may well work next time: the passing failure's sentence
        ("file_missing", "the brand's logo: ReadTimeout", ""),
        ("render_failed", "x", ""),
    ],
)
def test_why_a_piece_stayed(code: str, detail: str, reason: str) -> None:
    assert notices.kept_reason(code, detail) == reason


def test_a_name_and_its_warning_have_their_own_words() -> None:
    code = style_run.NAME_AND_WARNING
    assert notices.fallback_text(_params(code)) == (
        "Esta publicación salió sin el estilo de tu marca: el nombre del producto habla de lo "
        "mismo que su advertencia y no caben juntos en ese diseño. Revisa la publicación "
        "antes de usarla. En Galería puedes acortar la advertencia o cambiar el nombre, y crear "
        "otra."
    )
    assert notices.kept_step(notices.kept_cause(code, "x")) == (
        "En Galería acorta la advertencia o cambia el nombre, y pide otra versión."
    )


@pytest.mark.parametrize("cause", ["render_error", ""])
def test_another_cause_has_no_step_of_the_style(cause: str) -> None:
    assert notices.kept_step(cause) == ""


def test_the_planner_says_it_beside_its_approve_button() -> None:
    from qualify_api.planner.draft_post_reader import _style_notes

    kept = f"{KEPT_PREVIOUS_PREFIX} esta vez no pudimos usar el estilo de tu marca."
    image = SimpleNamespace(params=_params(style_run.FAILED))
    plain = SimpleNamespace(params={"composer": "layer_still"})
    assert _style_notes(SimpleNamespace(failure_detail=None, status="generated"), [image]) == (
        notices.AGAIN_TEXT,
    )
    assert _style_notes(SimpleNamespace(failure_detail=kept, status="generated"), [plain]) == (
        kept,
    )
    assert (
        _style_notes(SimpleNamespace(failure_detail="otra cosa", status="generated"), [plain]) == ()
    )


def test_the_kits_letter_and_colours_are_not_missed_on_a_styled_piece() -> None:
    kit = {
        "composition_warnings": [
            {"code": "brand_font_default", "detail": "letra"},
            {"code": "brand_colors_default", "detail": "colores"},
            {"code": "price_not_printed", "detail": "precio"},
        ]
    }
    style, today = {"composer": "brand_still"}, {"composer": "layer_still"}
    assert [w.detail for w in _detail({**kit, **style}, style).warnings] == ["precio"]
    # one image with today's look is enough for them to be true
    for media in (({**kit, **style}, today), ({**kit, **today},), (kit,)):
        assert [w.detail for w in _detail(*media).warnings] == ["letra", "colores", "precio"]


# -- what the owner typed and the image does not say -------------------------------------------


def _left(*entries: tuple[str, bool]) -> dict[str, Any]:
    return {"layer_left_out": [{"text": text, "fits": fits} for text, fits in entries]}


@pytest.mark.parametrize(
    ("entries", "text"),
    [
        (
            [("Los martes hay 2x1.", True)],
            "No pusimos en la imagen esto que escribiste: «Los martes hay 2x1». Si es para tus "
            "clientes, agrégalo con «Cambiar el texto de la imagen».",
        ),
        (
            [("Los martes hay 2x1.", True), ("Solo adultos.", True), ("Abrimos hoy.", True)],
            "No pusimos en la imagen 3 frases que escribiste. La primera: «Los martes hay 2x1». "
            "Cuando la agregues, verás la siguiente. Si es para tus clientes, agrégala con "
            "«Cambiar el texto de la imagen».",
        ),
        (
            [("Los martes hay 2x1.", False)],
            "En este diseño no cabe esto que escribiste: «Los martes hay 2x1». Si es para tus "
            "clientes, agrégalo al texto de la publicación con «Editar texto».",
        ),
        (
            [("Los martes hay 2x1.", True), ("Solo adultos.", False)],
            "No pusimos en la imagen 2 frases que escribiste. La primera: «Los martes hay 2x1». "
            "Cuando la agregues, verás la siguiente. Si es para tus clientes, agrégala al "
            "texto de la publicación con «Editar texto».",
        ),
        (
            [("Una mesa de madera.", False), ("Los martes hay 2x1.", False)],  # a fact goes first
            "En este diseño no caben 2 frases que escribiste. La primera: «Los martes hay 2x1». "
            "Cuando la agregues, verás la siguiente. Si es para tus clientes, agrégala al "
            "texto de la publicación con «Editar texto».",
        ),
    ],
)
def test_the_owner_reads_what_the_image_does_not_say(entries: Any, text: str) -> None:
    detail = _detail(_left(*entries))
    assert detail.notes == (text,) and detail.warnings == ()


def test_a_long_sentence_is_cut_between_words() -> None:
    text = "Una mesa con copas, y los martes la segunda ronda va por nosotros."
    assert f"«{text[:-1]}»" in _note(_detail(_left((text, True))))  # whole while it fits
    text = f"Una mesa con copas y frutas cortadas, {'velas, ' * 11}y los martes la segunda ronda."
    note = _note(_detail(_left((text, True))))
    quote = note.split("«")[1].split("»")[0]
    assert quote.endswith(" y los martes la segunda…") and text.startswith(quote[:-1])
    assert len(quote) <= notices.QUOTE_MAX == 140
    assert "«" + "a" * 139 + "…»" in _note(_detail(_left(("a" * 180, True))))


def test_a_piece_without_the_style_says_only_that() -> None:
    detail = _detail(_params(style_run.NO_RECIPE), _left(("Solo adultos.", True)))
    assert detail.notes == () and len(detail.warnings) == 1
    assert _detail({}, None).notes == ()


def test_the_planner_says_it_after_the_other_notices() -> None:
    from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX
    from qualify_api.planner.draft_post_reader import _style_notes

    kept = SimpleNamespace(failure_detail=f"{KEPT_PREVIOUS_PREFIX} x", status="generated")
    images = [SimpleNamespace(params=_left(("Solo adultos.", True)))]
    said = _style_notes(kept, images)  # type: ignore[arg-type]
    assert said[0] == f"{KEPT_PREVIOUS_PREFIX} x" and len(said) == 2
    assert said[1].startswith("No pusimos en la imagen")


def test_the_buttons_it_names_are_on_the_screens() -> None:
    root = Path(__file__).resolve().parents[3] / "Qualify"
    pages = "".join(p.read_text(encoding="utf-8") for p in root.glob("creative_*.py"))
    assert '"Editar texto",' in pages and '"Cambiar el texto de la imagen"' in pages


@pytest.mark.parametrize("field", ["hook", "caption", "cta"])
def test_what_the_caption_already_says_is_not_told_again(field: str) -> None:
    media = _left(("Solo adultos.", True))
    variant = SimpleNamespace(id=1, copy={field: "Antes. ¡SOLO ADULTOS!"}, edited_copy=None)
    assert _detail(media, variants=(variant,), selected_variant_id=1).notes == ()
    other = SimpleNamespace(id=1, copy={field: "Solo para adultos"}, edited_copy=None)
    assert _note(_detail(media, variants=(other,), selected_variant_id=1))


def test_the_caption_that_counts_is_the_one_the_owner_edited_and_chose() -> None:
    media = _left(("Solo adultos.", True))
    said = SimpleNamespace(id=1, copy={"caption": "Solo adultos"}, edited_copy={"caption": "x"})
    other = SimpleNamespace(id=2, copy={"caption": "Solo adultos"}, edited_copy=None)
    assert _note(_detail(media, variants=(said, other), selected_variant_id=1))
    assert _detail(media, variants=(said, other), selected_variant_id=2).notes == ()


@pytest.mark.parametrize("over", [{"published": True}, {"status": "published"}])
def test_a_published_piece_says_nothing_of_it(over: dict[str, Any]) -> None:
    assert _detail(_left(("Solo adultos.", True)), **over).notes == ()


def test_the_planner_drops_it_once_said_or_published() -> None:
    from qualify_api.planner.draft_post_reader import _style_notes

    draft = SimpleNamespace(failure_detail=None, status="approved")
    images = [SimpleNamespace(params=_left(("Solo adultos.", True)))]
    said = SimpleNamespace(copy={"caption": "Solo adultos."}, edited_copy=None)
    assert _style_notes(draft, images)
    assert _style_notes(draft, images, said) == ()
    assert _style_notes(draft, images, published=True) == ()


# -- the warning of the product, that the owner did not type (m-25042550) ----------------------

WARNING = "No usar en menores de 2 años."
TOLD = (
    "La advertencia de tu producto no cabe en esta imagen: «No usar en menores de 2 años». Tus "
    "clientes no la verán ahí. Por eso quitamos otras frases. Agrégala al texto de la publicación "
    "con «Editar texto», o acórtala en la descripción del producto, en Galería, y pide otra "
    "versión."
)


def _warning(
    *texts: str, removed: bool = True, typed: tuple[tuple[str, bool], ...] = ()
) -> dict[str, Any]:
    entries = [{"text": t, "fits": False, "product": True, "removed": removed} for t in texts]
    return {"layer_left_out": [*_left(*typed)["layer_left_out"], *entries]}


def test_the_owner_reads_that_the_product_s_warning_is_missing() -> None:
    assert _note(_detail(_warning(WARNING))) == TOLD
    plain = _note(_detail(_warning(WARNING, removed=False)))
    assert plain == TOLD.replace("Por eso quitamos otras frases. ", "")
    long = _note(_detail(_warning(f"{WARNING[:-1]}, {'como dice la etiqueta, ' * 5}nunca.")))
    assert f"«{WARNING[:-1]}, {'como dice la etiqueta, ' * 5}nunca»" in long  # never cut


def test_the_warning_goes_first_and_in_its_own_notice() -> None:
    """Two boxes, not a paragraph, wherever they are; the owner's phrases are counted without it."""
    from qualify_api.planner.draft_post_reader import _style_notes

    typed = (("Los martes hay 2x1.", True),)
    media = _warning(WARNING, typed=typed)
    alone = _note(_detail(_left(*typed)))
    theirs = alone.replace("No pusimos", "Tampoco pusimos").replace(" que escribiste", "")
    assert _detail(media).notes == (TOLD, theirs) and "imagen esto: «Los martes" in theirs
    draft = SimpleNamespace(failure_detail=None, status="generated")
    images = [SimpleNamespace(params=media)]
    assert _style_notes(draft, images) == (TOLD, theirs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "quoted"),
    [
        ("Los sábados hasta las 2 p. m.", "Los sábados hasta las 2 p. m."),
        ("Los sábados hasta las 12 m.", "Los sábados hasta las 12 m."),
        ("Los sábados abrimos a las 9 a.m.", "Los sábados abrimos a las 9 a.m."),
        ("Atendemos los sábados de 9 a 2.", "Atendemos los sábados de 9 a 2"),
    ],
)
def test_an_hour_goes_in_the_caption_and_is_quoted_as_they_wrote_it(text: str, quoted: str) -> None:
    """m-25397970: the box that changes the image's words takes no hour."""
    note = _note(_detail(_left((text, True))))
    assert note == (
        f"No pusimos en la imagen esto que escribiste: «{quoted}». Si es para tus clientes, "
        "agrégalo al texto de la publicación con «Editar texto»."
    )
    lines = _note(_detail(_left(("Hoy no\nabrimos hasta las 2 p. m.", True))))
    assert lines.endswith("en el texto de la publicación, con «Editar texto».")
    # with no time of the day, as always
    for other in ("Llega en 2 horas.", "Los martes hay 2x1."):
        assert "«Cambiar el texto de la imagen»" in _note(_detail(_left((other, True))))


UNJOINED = "Está en varios renglones y al unirla podría decir otra cosa."


@pytest.mark.parametrize(
    ("fits", "where"),
    [
        (True, "con «Cambiar el texto de la imagen»."),
        (False, "en el texto de la publicación, con «Editar texto»."),
    ],
)
def test_a_sentence_in_lines_says_how_to_solve_it(fits: bool, where: str) -> None:
    note = _note(_detail(_left(("Hoy no\nabrimos", fits))))
    said = f"No pusimos en la imagen esta frase tuya: «Hoy no / abrimos». {UNJOINED} "
    step = f"escríbela en uno solo, con comas o puntos, {where}"
    assert note == f"{said}Si es para tus clientes, {step}"
    assert _before(note) == f"{said}Si es para tus clientes, toca «Revisar y aprobar» y {step}"


IN_DOUBT = {"text": "", "fits": False, "product": True, "todays": True, "which": True}
WHICH = (
    "Tienes varios productos con un nombre parecido. Revisa si la descripción del que va en esta "
    "publicación tiene una advertencia. "
)


def _boxes(*entries: dict[str, Any]) -> tuple[str, ...]:
    return notices.left_out_notices([SimpleNamespace(params={"layer_left_out": list(entries)})])


@pytest.mark.parametrize("removed", [True, False])
@pytest.mark.parametrize("many", [1, 2])
def test_a_warning_and_the_product_in_doubt_have_each_its_box(removed: bool, many: int) -> None:
    """«Agrégala» is of the warning that is quoted; of the other nobody knows whether it is."""
    more = {"warning": True, "todays": True, "fits": False, "removed": removed}
    typed = [{"text": text, **more} for text in ("Contiene maní.", "Contiene soya.")[:many]]
    quoted, doubt = _boxes(IN_DOUBT | {"removed": removed}, *typed)
    assert (quoted,) == _boxes(*typed) and "«Contiene maní»" in quoted
    assert quoted.endswith("Agrégala al texto de la publicación con «Editar texto».")
    assert ("Por eso quitamos otras frases." in quoted) is removed
    assert doubt == f"{WHICH}Si la tiene, agrégala al texto de la publicación con «Editar texto»."
    assert _before(quoted).endswith(
        "Toca «Revisar y aprobar» y agrégala al texto de la publicación con «Editar texto»."
    )
    assert _before(doubt) == (
        f"{WHICH}Si la tiene, toca «Revisar y aprobar» y agrégala al texto de la publicación con "
        "«Editar texto»."
    )


FIRST = {"text": "Contiene maní.", "warning": True, "todays": True, "fits": False}
MONDAY = {"text": "Los lunes hay 2x1.", "fits": True}
TUESDAY = {"text": "Los martes hay pan.", "fits": True}
LINES = {"text": "Hoy no\nabrimos", "fits": True}
MORE_LINES = {"text": "Pan sin\ngluten", "fits": True}
ORDER = {"text": "Hazlo alegre\nno pongas flores", "fits": True, "order": True}
DOUBTFUL = {"text": "Avisar del maní.", "warning": True, "perhaps": True, "fits": False}
DOUBTFUL_TOO = {**DOUBTFUL, "text": "Avisar de la soya."}


@pytest.mark.parametrize(
    ("entries", "said", "step"),
    [
        ([MONDAY], "esto: «Los lunes hay 2x1». ", "agrégalo con «Cambiar"),
        (
            [MONDAY, TUESDAY],
            "2 frases más. La primera: «Los lunes hay 2x1». Cuando la agregues, verás la "
            "siguiente. ",
            "agrégala con «Cambiar",
        ),
        ([{**MONDAY, "fits": False}], "esto: «Los lunes hay 2x1». ", "agrégalo al texto"),
        (
            [LINES],
            "esto: «Hoy no / abrimos». Está en varios renglones y al unirlo podría decir otra "
            "cosa. ",
            "escríbelo en uno solo",
        ),
        ([{**LINES, "fits": False}], "esto: «Hoy no / abrimos». ", "escríbelo en uno solo"),
        (
            [LINES, MORE_LINES],
            f"2 frases más. La primera: «Hoy no / abrimos». {UNJOINED} Cuando la agregues, ",
            "escríbela en uno solo",
        ),
        ([DOUBTFUL], "esto: «Avisar del maní». ", "agrégala al texto"),
        (
            [DOUBTFUL, DOUBTFUL_TOO],
            "2 frases más: «Avisar del maní», «Avisar de la soya». ",
            "agrégala al texto",
        ),
    ],
)
def test_the_last_box_goes_on_from_the_one_before(entries: Any, said: str, step: str) -> None:
    [alone] = _boxes(*entries)
    assert "Tampoco" not in alone
    _, last = _boxes(FIRST, *entries)
    assert last.startswith(f"Tampoco pusimos en la imagen {said}") and step in last
    assert " que escribiste" not in last
    crear = _before(last)
    assert f"toca «Revisar y aprobar» y {step}" in crear and crear.startswith(last.split(" Si ")[0])


def test_only_the_last_box_goes_on_from_another() -> None:
    first, second, last = _boxes(FIRST, MONDAY, LINES)
    assert first.startswith("No pusimos") and second == _boxes(MONDAY)[0]
    assert last.startswith("Tampoco pusimos en la imagen esto: «Hoy no / abrimos».")
    assert _boxes(MONDAY, ORDER)[1] == (
        "Tampoco pusimos en la imagen esto: «Hazlo alegre / no pongas flores». Lo leímos como un "
        "pedido para nosotros. Revisa que la publicación lo cumpla."
    )
    # that nobody knows which product it is says nothing of the image
    assert _boxes(IN_DOUBT, MONDAY)[1] == _boxes(MONDAY)[0]
    assert _boxes(FIRST, IN_DOUBT, MONDAY)[2].startswith("Tampoco")


@pytest.mark.parametrize("removed", [True, False])
def test_that_of_the_product_is_edited_in_galeria(removed: bool) -> None:
    note = _note(_detail(_warning("No contiene gluten\nLeche entera", removed=removed)))
    said = (
        "No pusimos en la imagen esta frase de tu producto: «No contiene gluten / Leche entera». "
        f"{UNJOINED} Escríbela en uno solo, con comas o puntos, en su descripción, en Galería"
    )
    assert note == f"{said}, y pide otra versión."
    assert _before(note) == f"{said}. Después toca «Revisar y aprobar» y pide otra versión."


def test_a_long_one_in_lines_is_quoted_whole() -> None:
    text = "No contiene gluten\nLeche entera, huevo, maní y otros " + "ingredientes, " * 9
    for media in (_left((text, True)), _warning(text)):
        quote = _note(_detail(media)).split("«")[1].split("»")[0]
        assert quote == text.strip().replace("\n", " / ") and len(quote) > notices.QUOTE_MAX


def test_each_kind_of_notice_has_its_box_and_the_product_s_goes_first() -> None:
    typed = (("Hoy no\nabrimos", True), ("Los martes hay 2x1.", True))
    first, second, third = _detail(_warning(WARNING, typed=typed)).notes
    assert first == TOLD and "2x1" in second and "Hoy no / abrimos" in third
    assert "esto que escribiste" in second  # counted without the other one


def test_it_goes_when_the_text_of_the_publication_says_it_or_it_is_out() -> None:
    media = _warning(WARNING, "Lleva maní.")
    said = SimpleNamespace(id=1, copy={"caption": "x"}, edited_copy={"caption": f"Hola. {WARNING}"})
    note = _note(_detail(media, variants=(said,), selected_variant_id=1))
    assert "«Lleva maní»" in note and "menores" not in note  # and then the next one
    both = SimpleNamespace(id=1, copy={"caption": f"{WARNING} Lleva maní."}, edited_copy=None)
    assert _detail(media, variants=(both,), selected_variant_id=1).notes == ()
    half = SimpleNamespace(id=1, copy={"caption": "No usar en menores"}, edited_copy=None)
    assert _note(_detail(_warning(WARNING), variants=(half,), selected_variant_id=1)) == TOLD
    assert _detail(media, published=True).notes == ()
    assert _detail(_params(style_run.NO_RECIPE), media).notes == ()


def test_it_goes_when_the_image_says_it() -> None:
    from qualify_api.creative.image_pipeline.style_layer import still_missing

    entries = _warning(WARNING)["layer_left_out"]
    assert still_missing(entries, {"product": {"description": "Otra cosa"}}) == entries
    assert still_missing(entries, {"product": {"description": f"Es de avena. {WARNING}"}}) == []


def test_on_crear_it_names_first_the_button_that_leads_to_the_others() -> None:
    step = (
        "Toca «Revisar y aprobar»: ahí puedes agregarla al texto de la publicación con «Editar "
        "texto» o, si la acortas en la descripción del producto, en Galería, pedir otra versión."
    )
    alone = _before(TOLD)
    assert alone.endswith(f"Por eso quitamos otras frases. {step}")


def test_a_description_that_was_not_read_has_its_own_words_on_crear() -> None:
    entry = {"text": "", "fits": False, "product": True, "removed": False}
    note = _note(_detail({notices.LEFT_OUT_PARAM: [entry]}))
    assert note == (
        "Varios productos tienen este nombre y no pudimos leer la descripción de todos: alguno "
        "puede tener una advertencia. Si la tiene, agrégala al texto de la publicación con "
        "«Editar texto»."
    )
    assert _before(note).endswith(
        "Si la tiene, toca «Revisar y aprobar» y agrégala al texto de la publicación con «Editar "
        "texto»."
    )


def test_a_product_s_description_is_edited_in_galeria() -> None:
    root = Path(__file__).resolve().parents[3] / "Qualify"
    page = (root / "catalog_page.py").read_text(encoding="utf-8")
    assert '"Galería",' in page and '"Descripción",' in page


def _before(notice: str) -> str:
    return notices.before_the_review(
        notice, "Revisar y aprobar", "Pedir otra versión", "Regenerar", "Por aprobar"
    )


@pytest.mark.parametrize(
    ("entries", "end"),
    [
        (
            [("Solo adultos.", True)],
            "Si es para tus clientes, toca «Revisar y aprobar» y agrégalo con «Cambiar el texto "
            "de la imagen».",
        ),
        (
            [("Solo adultos.", True), ("Abrimos hoy.", True)],
            "Si es para tus clientes, toca «Revisar y aprobar» y agrégala con «Cambiar el texto "
            "de la imagen».",
        ),
        (
            [("Solo adultos.", False)],
            "Si es para tus clientes, toca «Revisar y aprobar» y agrégalo al texto de la "
            "publicación con «Editar texto».",
        ),
        (
            [("Solo adultos.", False), ("Abrimos hoy.", True)],
            "Si es para tus clientes, toca «Revisar y aprobar» y agrégala al texto de la "
            "publicación con «Editar texto».",
        ),
    ],
)
def test_on_crear_the_note_leads_to_the_review_first(entries: Any, end: str) -> None:
    note = _note(_detail(_left(*entries)))
    said = _before(note)
    assert said.endswith(end) and said.split(" Si ")[0] == note.split(" Si ")[0]


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (
            notices.AGAIN_TEXT,
            "esta vez no pudimos usarlo. En «Revisar y aprobar» puedes usarla así o pedir otra "
            "versión.",
        ),
        (
            notices.SWITCHED_OFF_TEXT,
            "porque ahora no está disponible. En «Revisar y aprobar» puedes usarla así o volver a "
            "la versión anterior.",
        ),
        (
            notices.LOGO_GONE_TEXT,
            "Súbelo de nuevo en «Tu marca». Después abre esta publicación en «Por aprobar» y, en "
            "«Pedir otra versión», toca «Regenerar».",
        ),
        (
            notices.CUTOUT_GONE_TEXT,
            "luego «Dejar de usarla». Después abre esta publicación en «Por aprobar» y, en «Pedir "
            "otra versión», toca «Regenerar».",
        ),
    ],
)
def test_on_crear_no_notice_names_a_button_that_is_not_there(text: str, said: str) -> None:
    shown = _before(text)
    assert shown.endswith(said) and shown[:50] == text[:50]


def test_on_crear_the_other_notices_are_as_they_are() -> None:
    for text in (notices.NO_DESIGN_TEXT, notices.WARNING_LEFT_OUT_TEXT, ""):
        assert _before(text) == text


TABLES = "Una mesa con manteles de lino" + ", unas flores en agua" * 6
OFFER = "los lunes la segunda copa va por la casa"


@pytest.mark.parametrize(
    ("text", "fact", "quoted"),
    [
        (f"Una mesa, {OFFER}.", OFFER, f"Una mesa, {OFFER}"),  # it fits
        (f"{TABLES}, y {OFFER}.", OFFER, f"…, {OFFER}"),
        (f"{TABLES} · {OFFER}.", OFFER, f"… · {OFFER}"),
        (f"{OFFER}, {TABLES}.", OFFER, f"{OFFER}…"),
        (f"{TABLES} y {OFFER}.", "", f"{TABLES} y {OFFER}"),  # nobody knows which part it is
        (f"Una mesa, {OFFER * 4}.", OFFER * 4, f"…, {OFFER * 4}"),
    ],
)
@pytest.mark.parametrize("warning", [False, True])
def test_the_quote_of_a_scene_never_loses_the_fact(text, fact, quoted, warning) -> None:
    entry = {"text": text, "fits": True, "mixed": fact} | ({"warning": True} if warning else {})
    media = [SimpleNamespace(params={notices.LEFT_OUT_PARAM: [entry]})]
    [said] = notices.left_out_notices(media)
    assert said.split("«")[1].split("»")[0] == quoted
    assert "diseño de siempre" not in said and "sin el estilo" not in said
    here = notices.before_the_review(said, "Revisar", "Otra versión", "Crear", "Por aprobar")
    assert here != said and "toca «Revisar»" in here.replace("Toca", "toca")


def test_a_warning_typed_for_the_piece_goes_before_every_other_notice() -> None:
    typed = {"text": "Una mesa con pan, con trazas de nuez", "fits": True, "warning": True}
    typed |= {"mixed": "con trazas de nuez", "removed": True}
    product = {"text": WARNING, "fits": False, "product": True, "removed": True}
    other = {"text": "Los martes hay 2x1.", "fits": True}
    params = {notices.LEFT_OUT_PARAM: [other, typed]}
    first, second = notices.left_out_notices([SimpleNamespace(params=params)])
    assert first == (
        "No pusimos en la imagen esta advertencia tuya: «Una mesa con pan, con trazas de nuez». "
        "Está en la misma frase que lo que se ve en la foto y no pudimos separarla. Por eso "
        "quitamos otras frases. Agrégala al texto de la publicación con «Editar texto»."
    )
    assert "2x1" in second
    params[notices.LEFT_OUT_PARAM].append(product)  # with the product's, after it
    first, second = notices.left_out_notices([SimpleNamespace(params=params)])
    assert first.startswith("A la imagen le faltan 2 advertencias. La primera: «Una mesa con pan,")
    said = notices.left_out_notices([SimpleNamespace(params=params)], [typed["text"]])
    assert said == (TOLD, second)


MIXED_WARNING = {"warning": True, "mixed": "con trazas de nuez", "removed": True, "fits": True}
OF_THE_PRODUCT = {"product": True, "fits": False, "removed": True}


@pytest.mark.parametrize(
    ("texts", "more", "said"),
    [
        (
            ["Los martes hay 2x1.", "Abrimos el lunes.", "Vale $20.000."],
            {"fits": False},
            "En este diseño no caben {n} frases que escribiste. La primera: «{q}».",
        ),
        (
            ["Contiene maní.", "Contiene soya.", "No usar en menores de 2 años."],
            OF_THE_PRODUCT,
            "A la imagen le faltan {n} advertencias de tu producto. La primera: «{q}».",
        ),
        (
            ["Hoy no\nabrimos.", "Pan sin\ngluten.", "Nunca\nmaní."],
            OF_THE_PRODUCT,
            "A la imagen le faltan {n} frases de tu producto. La primera: «{q}».",
        ),
        (
            ["Hoy no\nabrimos.", "Pan sin\ngluten.", "Nunca\nmaní."],
            {"fits": True},
            "No pusimos en la imagen {n} frases tuyas. La primera: «{q}».",
        ),
        (
            [f"Una mesa {i}, con trazas de nuez." for i in "abc"],
            {**MIXED_WARNING, "mixed": ""},  # with their fact, one would be enough for all
            "A la imagen le faltan {n} advertencias tuyas. La primera: «{q}».",
        ),
    ],
)
def test_the_owner_always_knows_how_many_are_left(texts, more, said) -> None:
    """Each one that they add to the caption brings the next, until there is none."""
    media, caption = (
        [SimpleNamespace(params={"layer_left_out": [{"text": t} | more for t in texts]})],
        [],
    )
    for left in range(len(texts), 0, -1):
        quote = texts[len(texts) - left].removesuffix(".").replace("\n", " / ")
        [notice] = notices.left_out_notices(media, caption)
        if left > 1:
            assert notice.startswith(said.format(n=left, q=quote))
        assert ("Cuando la agregues, verás la siguiente." in notice) is (left > 1)
        assert "Si son" not in notice and "agrégalas" not in notice
        assert f"«{quote}»" in notice and ("La primera" in notice) is (left > 1)
        here = notices.before_the_review(notice, "Revisar", "Otra versión", "Crear", "Por aprobar")
        assert "toca «Revisar»" in here.replace("Toca", "toca")
        assert ("verás la siguiente" in here) is (left > 1) and "agrégalas" not in here
        caption.append(texts[len(texts) - left])
    assert notices.left_out_notices(media, caption) == ()


def test_there_are_three_boxes_at_most_and_none_is_skipped() -> None:
    entries = [
        {"text": "Una mesa de madera.", "fits": True},
        {"text": "Los martes hay 2x1.", "fits": True},
        {"text": "Pan sin\ngluten.", "fits": True},
        {"text": "Contiene maní."} | OF_THE_PRODUCT,
        {"text": "Una mesa con pan, con trazas de nuez."} | MIXED_WARNING,
    ]
    media, caption, seen = [SimpleNamespace(params={"layer_left_out": entries})] * 2, [], []
    first = notices.left_out_notices(media)[0]
    assert first.startswith("A la imagen le faltan 2 advertencias. La primera: «Una mesa con pan")
    while found := notices.left_out_notices(media, caption):
        assert len(found) <= 3
        quoted = found[0].split("«")[1].split("»")[0]
        [text] = [e["text"] for e in entries if e["text"].replace("\n", " / ") == f"{quoted}."]
        seen.append(text)
        caption.append(text)
    assert seen == [entries[i]["text"] for i in (4, 3, 1, 0, 2)]


NUTS = {"text": "Una mesa con galletas, con trazas de nuez.", "mixed": "con trazas de nuez"}
NUTS |= {"fits": True, "warning": True}


@pytest.mark.parametrize(
    ("caption", "told"),
    [
        ("Con trazas de nuez", True),
        ("Galletas de la casa. Con trazas de nuez.", True),
        ("Galletas con trazas de nuez 🌰", True),
        ("Una mesa con galletas, con trazas de nuez", True),
        ("Con nuez", False),  # it has to be whole
        ("nuez", False),
        ("Galletas sin trazas de nuez", False),
        ("Sin trazas de nuez", False),
        ("No son con trazas de nuez", False),
        ("Cero galletas con trazas de nuez", False),
    ],
)
def test_the_fact_of_a_mixed_sentence_is_enough(caption: str, told: bool) -> None:
    from qualify_api.creative.image_pipeline.style_layer import still_missing

    media = [SimpleNamespace(params={"layer_left_out": [NUTS]})]
    assert (notices.left_out_notices(media, [caption]) == ()) is told
    assert (still_missing([NUTS], {"idea": {"text": caption}}) == []) is told


@pytest.mark.parametrize("said", ["Sin", "Libre de", "Cero", "No tiene", "0 %", "Galletas sin"])
def test_a_fact_that_the_text_denies_is_still_missing(said: str) -> None:
    media = [SimpleNamespace(params={"layer_left_out": [{**NUTS, "mixed": "trazas de nuez"}]})]
    assert notices.left_out_notices(media, ["Contiene trazas de nuez."]) == ()
    assert notices.left_out_notices(media, [f"{said} trazas de nuez."])


def test_when_nobody_knows_the_fact_it_is_the_whole_sentence() -> None:
    media = [SimpleNamespace(params={"layer_left_out": [{**NUTS, "mixed": ""}]})]
    assert notices.left_out_notices(media, ["Con trazas de nuez"])
    assert notices.left_out_notices(media, [NUTS["text"]]) == ()


# -- private notes, orders to us and messages lost with a scene (m-25042550, UX review) -----------

NOTE = "Pedro nos debe la harina y sale en la foto con una torta"
GUITAR = "Una guitarra de abeto con estuche incluido colgada en la pared"
_ON_THE_IMAGE = "con «Cambiar el texto de la imagen»."
_IN_THE_CAPTION = "al texto de la publicación con «Editar texto»."


def _entry(text: str = NOTE, **more: Any) -> dict[str, Any]:
    return {"text": text, "fits": False, "todays": True, **more}


def _private(**more: Any) -> dict[str, Any]:
    return _entry(mixed="nos debe la harina", private=["nos debe la harina"], **more)


def _said(params: dict[str, Any], *caption: str) -> list[str]:
    """Every notice of the piece, that of the style first, as the two screens put them."""
    media = [SimpleNamespace(params=params)]
    without = notices.style_notice(media, caption)
    return [*([without[1]] if without else []), *notices.left_out_notices(media, caption)]


@pytest.mark.parametrize(("fits", "where"), [(True, _ON_THE_IMAGE), (False, _IN_THE_CAPTION)])
def test_a_private_note_says_why_it_is_not_there(fits: bool, where: str) -> None:
    params = {"layer_left_out": [_private(fits=fits)]}
    text = (
        f"No pusimos en la imagen esto que escribiste: «{NOTE}». Nos pareció privado: revisa que "
        "el texto de la publicación tampoco lo diga. Si es para tus clientes, agrégalo "
    )
    assert _said(params) == _said(params, "Pedro hace tortas", "Harina") == [text + where]


@pytest.mark.parametrize(
    ("caption", "quoted"),
    [
        (f"Hola. {NOTE}. ¡Te esperamos!", NOTE),
        ("Pedro ya no nos debe la harina", "nos debe la harina"),
        ("¡Nos debe la HARINA!", "nos debe la harina"),
    ],
)
def test_a_private_note_that_the_caption_says_is_told(caption: str, quoted: str) -> None:
    assert _said({"layer_left_out": [_private()]}, "Hoy hay torta", caption) == [
        f"El texto de la publicación dice esto, que nos pareció privado: «{quoted}». Si no es para "
        "tus clientes, quítalo con «Editar texto»."
    ]


def test_an_order_that_only_the_judge_saw_is_told_as_any_other() -> None:
    assert _said({"layer_left_out": [_entry(mixed="", for_us=True)]}) == [
        f"Tomamos esta frase como una indicación para nosotros: «{NOTE}». Si es para tus clientes, "
        f"agrégala {_IN_THE_CAPTION}"
    ]


@pytest.mark.parametrize("kind", [{"private": [NOTE]}, {"for_us": True}])
def test_a_note_beside_the_notice_of_the_style_is_not_for_the_customers(kind: Any) -> None:
    left = {"layer_left_out": [_entry(mixed="", **kind)]}
    first, second = _said(_params(style_run.NOTHING_TO_TELL) | left)
    assert first == notices.NOTHING_TO_TELL_TEXT and NOTE in second
    # nor does it say that the publication has to have it
    first, _second = _said(_params(style_run.FACT_IN_SCENE) | left)
    assert "esta tampoco lo dice" not in first


@pytest.mark.parametrize("fact", ["con estuche incluido", ""])
def test_a_message_lost_with_a_scene_is_asked_for_without_it(fact: str) -> None:
    params = _params(style_run.FACT_IN_SCENE) | {"layer_left_out": [_entry(GUITAR, mixed=fact)]}
    first, second = _said(params)
    assert first == notices.FACT_NOT_HERE_TEXT and "Revisa que" not in first
    assert ", y esta tampoco lo dice completo. Puedes crear otra con ese mensaje en" in first
    assert second == (
        f"No pusimos en la imagen esto que escribiste: «{GUITAR}». Agrega la parte para tus "
        "clientes al texto de la publicación con «Editar texto»."
    )
    # once the caption says it there is one notice, which has nothing to add
    assert _said(params, GUITAR) == [notices.FACT_IN_SCENE_TEXT]


def test_a_message_with_no_scene_is_asked_for_whole() -> None:
    params = _params(style_run.FACT_IN_SCENE, FACT_LOST_ALONE)
    text = "Cambiamos el aceite de tu moto y te damos café"
    first, second = _said(params | {"layer_left_out": [_entry(text, mixed="")]})
    assert first.endswith(
        ", y esta tampoco lo dice completo. Puedes crear otra con ese mensaje en una frase corta."
    )
    assert second.endswith(f"«{text}». Agrégalo {_IN_THE_CAPTION}")


def test_with_the_style_the_step_is_that_of_the_image() -> None:
    entry = {"text": GUITAR, "fits": True, "mixed": "con estuche incluido"}
    [note] = _said({"layer_left_out": [entry]})
    assert note.endswith(f"Si es para tus clientes, agrégalo {_ON_THE_IMAGE}")


def test_on_crear_and_on_the_panel_the_new_steps_lead_to_their_button() -> None:
    def there(text: str) -> str:
        return notices.before_the_review(text, "Ver publicación", "x", "y", "z")

    [note] = _said({"layer_left_out": [_private(fits=True)]})
    assert there(note).endswith(f"clientes, toca «Ver publicación» y agrégalo {_ON_THE_IMAGE}")
    [note] = _said({"layer_left_out": [_private()]}, NOTE)
    assert there(note).endswith("clientes, toca «Ver publicación» y quítalo con «Editar texto».")
    lost = _params(style_run.FACT_IN_SCENE) | {"layer_left_out": [_entry(GUITAR, mixed="")]}
    assert there(_said(lost)[1]).endswith(
        "Toca «Ver publicación» y agrega la parte para tus clientes al texto de la publicación con "
        "«Editar texto»."
    )


def test_an_image_that_cannot_be_changed_names_the_other_button() -> None:
    lines = {"text": "Hoy no\nabrimos", "fits": True}
    for entries in ([_private(fits=True)], [lines], [lines, _entry("Hay café", unread=True)]):
        for note in _said({"layer_left_out": entries}):
            other = notices.without_the_image_s_button(note)
            assert "Cambiar el texto de la imagen" not in other
            assert "«Editar texto»" in other
            assert notices.without_the_image_s_button(other) == other
