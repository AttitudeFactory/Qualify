"""What the owner reads when a publication was made without the brand's style, and when its new
version could not use it (m-25192166). Said wherever the piece is reviewed, with one next step;
the reason itself (`style_run`'s codes, `detail`) stays for the team.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from qualify_creative.layer_spec.day_limits import gives_an_hour, limits_are_told
from qualify_creative.render.brand_still import TEMPLATE_ID

from qualify_api.creative.image_pipeline.style_line_breaks import is_in_doubt, limits
from qualify_api.creative.image_pipeline.style_unit_labels import sentences_in
from qualify_api.creative.image_pipeline.style_units import (
    asks_for_the_photo,
    is_told,
    not_told,
    says_more,
)

#: `image_assets.params`: why the piece came out without the brand's style. `code` is one of
#: `style_run`'s closed list; `detail` is for the team, never shown.
STYLE_FALLBACK_PARAM = "brand_style_fallback"
#: `image_assets.params`: the warnings a styled slide was drawn with whole, each with its slot.
#: Only «Cambiar textos» reads it: it goes to no model.
WARNINGS_PARAM = "layer_warnings"
#: `image_assets.params`: what the owner typed that a styled piece does not say, and whether it has
#: room in the design (`style_layer.left_out`). Also, with `product`, each warning of the product
#: that is not there, and whether other texts were `removed` because of it (m-25042550); its text is
#: "" when the description that may have it could not be read. Of what they typed: `warning`, one
#: that nobody can print for how it is written; `mixed`, a scene with something else, and what is
#: not the scene in it ("": nobody knows); `perhaps`, a warning for one model and an order to us or
#: something private for the other; `for_us`, one that the models took for an order or a scene and
#: is quoted only for its «no»; `agreed` and `rest`, what both models say is for the customer of a
#: sentence that they read differently, and the others of its clauses, with `image`, the sentence of
#: the image that has the first when it does (`style_units.not_told`). Of a piece without the style
#: (`todays`, `style_missed`): the same, only of what is for a customer, and with `unread` any
#: sentence that no model read. Of either, `maybe` when the image may say it in other words
#: (`style_units.as_known`).
LEFT_OUT_PARAM = "layer_left_out"
#: What the images of a piece say, only when one of them left out the owner's days (`"days"` in its
#: entry, m-25397970): their notice goes once any of them, or the caption, says the same hours.
SAYS_PARAM = "layer_says"
#: The most characters of it that the notice quotes. Of a warning, a scene with something else and
#: a sentence in lines, a longer one loses its scene and never the rest (`_quote_of`).
QUOTE_MAX = 140
#: `piece_versions.failure_reason` of a new version that did not come out: this + the code.
STYLE_CAUSE = "brand_style:"

#: «Diseño libre» (`free_run`): why a piece came out with today's look instead, in the params of its
#: first file, and the cause kept with a version that did not replace a free design.
FREE_FALLBACK_PARAM = "free_design_fallback"
FREE_CAUSE = "free_design:"
#: which way the piece went, for us to count: `free_design`, or why not (never shown)
FREE_PATH_PARAM = "free_design_path"
#: in the params of a free design: the version of the brand's style it was made with, if any
FREE_STYLE_PARAM = "free_design_style"
#: in the params of a free design: what Claude left for the owner to confirm (`free_note`), or True
#: when its words are not for them
FREE_NOTE_PARAM = "free_design_note"
FREE_NOTE_START = "Revisa esto antes de aprobar."
#: then what Claude wrote, as it wrote it
FREE_NOTE_THEIRS = "La IA que diseñó la imagen te dejó este aviso:"
FREE_NOTE_UNSHOWN = (
    "La IA encontró algo por confirmar en esta imagen. Compara los productos, las marcas y las "
    "cantidades con lo que vendes."
)
#: what to do about it, with the buttons of each screen: the publication's page, the last step of
#: «Crear» and the panel of the calendar
FREE_NOTE_ON_THE_PAGE = (
    "Si algo no coincide con lo que vendes, no uses «Regenerar», porque repite la misma foto y el "
    "mismo pedido. Toca «Descartar» y crea otra con los datos correctos."
)
FREE_NOTE_ON_CREATE = (
    "Si algo no coincide con lo que vendes, toca «Hacer otra versión de esta» y cambia la foto o "
    "lo que pediste."
)
FREE_NOTE_ON_THE_PLAN = (
    "Si algo no coincide con lo que vendes, toca «No la quiero» y crea otra con la foto o el "
    "pedido correctos."
)
FREE_AGAIN_TEXT = (
    "Esta vez la publicación salió con un diseño más sencillo. Puedes usarla así o pedir otra "
    "versión para intentarlo de nuevo."
)
#: inside «La nueva versión no se pudo generar: … Se mantiene la versión anterior»
FREE_KEPT_TEXT = "el diseño no quedó bien esta vez"

#: The first words of `detail` in a `file_missing`: which file it was.
LOGO_FILE = "the brand's logo"
CUTOUT_FILE = "the product's cutout"
STYLE_PHOTO_FILE = "a photo of the style"
#: …and how it ends when the store says the file is not there (else it did not answer).
_GONE = ("FileNotFoundError", "ObjectNotFound")

_WITHOUT = "Esta publicación salió sin el estilo de tu marca"
AGAIN_TEXT = (
    f"{_WITHOUT}: esta vez no pudimos usarlo. Puedes usarla así o pedir otra versión para "
    "intentarlo de nuevo."
)
NO_DESIGN_TEXT = (
    f"{_WITHOUT}: ese estilo todavía no tiene un diseño para este tipo de publicación. Puedes "
    "usarla así."
)
#: What the product's name has that no design takes, by the code of the fallback.
NAME_REASONS = {
    "name_too_long": "el nombre del producto es muy largo para ese diseño",
    "name_has_symbol": "el nombre del producto tiene un símbolo que ese diseño no puede mostrar",
    # «Dr.Pepper» looks like one too
    "name_has_link": "el nombre del producto tiene algo que parece una dirección web, y ese diseño "
    "no puede mostrarlo",
    "name_not_a_title": "el nombre del producto no se puede usar como título en ese diseño",
}
DOES_NOT_FIT_TEXT = (
    f"{_WITHOUT}: el precio o los datos de tu negocio no caben en ese diseño. Puedes usarla así."
)
LOGO_GONE_TEXT = (
    f"{_WITHOUT}: no encontramos tu logo. Súbelo de nuevo en «Tu marca» y pide otra versión."
)
CUTOUT_GONE_TEXT = (
    f"{_WITHOUT}: no encontramos la foto sin fondo de tu producto. En Galería toca «Ver foto sin "
    "fondo», luego «Dejar de usarla», y pide otra versión."
)
#: The name refusals whose next step is not only «use it as it is».
_NAME_STEPS = {
    "name_has_link": "Puedes usarla así o cambiar el nombre en Galería y crear otra.",
    "name_not_a_title": "Puedes usarla así o ponerle en Galería un nombre que solo diga qué es, y "
    "crear otra.",
}
WARNING_LEFT_OUT_TEXT = (
    f"{_WITHOUT}: tu advertencia no cabe completa en ese diseño y no quisimos cortarla. Revisa que "
    "la publicación la diga antes de usarla. También puedes crear otra con la advertencia más "
    "corta."
)
_WARNING_IN_SCENE = (
    "escribiste la advertencia junto con lo que se ve en la foto y no pudimos separarla"
)
WARNING_IN_SCENE_TEXT = (
    f"{_WITHOUT}: {_WARNING_IN_SCENE}. Revisa que la publicación la diga antes de usarla, o crea "
    "otra con la advertencia en una frase aparte."
)
_FACT_IN_SCENE = "con ese estilo no iba a salir completo lo que escribiste para tus clientes"
_IN_ITS_OWN = "con ese mensaje en una frase aparte."
FACT_IN_SCENE_TEXT = (
    f"{_WITHOUT}: {_FACT_IN_SCENE}. Revisa que la publicación lo diga, o crea otra {_IN_ITS_OWN}"
)
#: The same when the publication does not say it whole either, and another notice quotes it.
FACT_NOT_HERE_TEXT = (
    f"{_WITHOUT}: {_FACT_IN_SCENE}, y en esta tampoco salió. Puedes crear otra {_IN_ITS_OWN}"
)
_JOIN = "está escrita en varios renglones y no sabemos cómo unirla sin cambiar lo que dice"
_IN_LINES = f"una frase tuya {_JOIN}"
SENTENCE_IN_LINES_TEXT = (
    f"{_WITHOUT}: {_IN_LINES}. Revisa la publicación antes de usarla, o crea otra con esa frase en "
    "un solo renglón."
)
_WHICH_PART = "no supimos qué mensaje querías para tus clientes"
_CHECK_WHAT_MATTERS = "Revisa que la imagen diga lo importante antes de usarla. "
NOTHING_TO_TELL_TEXT = (
    f"{_WITHOUT}: {_WHICH_PART}. {_CHECK_WHAT_MATTERS}La "
    "próxima vez escribe el mensaje para ellos en una frase aparte."
)
#: The same when it is told beside it what of theirs the image does not have, or may not.
WHICH_PART_TEXT = f"{_WITHOUT}: {_WHICH_PART}."
_NAME_AND_WARNING = (
    "el nombre del producto habla de lo mismo que su advertencia y no caben juntos en ese diseño"
)
NAME_AND_WARNING_TEXT = (
    f"{_WITHOUT}: {_NAME_AND_WARNING}. Revisa la publicación antes de usarla. En Galería puedes "
    "acortar la advertencia o cambiar el nombre, y crear otra."
)
PHOTO_GONE_TEXT = f"{_WITHOUT}: falta una de las fotos de ese estilo. Puedes usarla así."
#: The version before had the style and this one does not: the switch is off.
SWITCHED_OFF_TEXT = (
    "Esta versión salió sin el estilo de tu marca porque ahora no está disponible. Puedes usarla "
    "así o volver a la versión anterior."
)

#: What follows «Se mantiene la versión anterior.» when it was the style that failed.
KEPT_NO_DESIGN_STEP = "Úsala solo si su precio y sus datos siguen bien."
KEPT_AGAIN_STEP = "Puedes intentarlo de nuevo en unos minutos."
KEPT_LOGO_STEP = "Sube tu logo de nuevo en «Tu marca» y pide otra versión."
KEPT_CUTOUT_STEP = (
    "En Galería toca «Ver foto sin fondo», luego «Dejar de usarla», y pide otra versión."
)
KEPT_PHOTO_STEP = "Puedes seguir con ella."
#: The one before may print only a part too: it is not recommended without looking.
KEPT_FACT_STEP = (
    "Revisa que esta lo diga completo, o crea otra con ese mensaje en una frase aparte."
)
KEPT_NAME_AND_WARNING_STEP = (
    "En Galería acorta la advertencia o cambia el nombre, y pide otra versión."
)

_LOGO, _CUTOUT, _PHOTO = "logo", "cutout", "photo"
_GONE_TEXTS = {_LOGO: LOGO_GONE_TEXT, _CUTOUT: CUTOUT_GONE_TEXT, _PHOTO: PHOTO_GONE_TEXT}
_GONE_STEPS = {_LOGO: KEPT_LOGO_STEP, _CUTOUT: KEPT_CUTOUT_STEP, _PHOTO: KEPT_PHOTO_STEP}

#: Why their styled piece stayed, after «No salió la versión nueva:», when trying again would
#: end the same.
_KEPT_REASONS = {
    "warning_left_out": "tu advertencia no cabe completa en ese diseño y no quisimos cortarla",
    "warning_in_scene": _WARNING_IN_SCENE,
    "sentence_in_lines": _IN_LINES,
    "nothing_to_tell": _WHICH_PART,
    "fact_in_scene": (
        "con el estilo de tu marca no iba a salir completo lo que escribiste para tus clientes"
    ),
    "name_and_warning": _NAME_AND_WARNING,
}
_GONE_REASONS = {
    _LOGO: "no encontramos tu logo",
    _CUTOUT: "no encontramos la foto sin fondo de tu producto",
    _PHOTO: "falta una de las fotos de ese estilo",
}


def _gone_file(detail: str) -> str:
    """Which file of a `file_missing` is not there any more; "" when it may well be."""
    what, _, why = detail.partition(": ")
    if what in (LOGO_FILE, CUTOUT_FILE, STYLE_PHOTO_FILE) and why and why not in _GONE:
        return ""
    return {LOGO_FILE: _LOGO, CUTOUT_FILE: _CUTOUT}.get(what, _PHOTO)


#: The end of a reason, and the same when the warning is told apart (`left_out_notices`): that
#: notice says what to do about it, and it is not «así» that they may use the piece.
_BESIDE_ITS_WARNING = (
    (" Puedes usarla así.", ""),
    ("Puedes usarla así o ", "Puedes "),
    (
        "Revisa que la publicación la diga antes de usarla. También puedes crear otra con la "
        "advertencia más corta.",
        "Puedes crear otra con la advertencia más corta.",
    ),
    (
        "Revisa que la publicación la diga antes de usarla, o crea otra con la advertencia en una "
        "frase aparte.",
        "Puedes crear otra con la advertencia en una frase aparte.",
    ),
)
#: The same when another notice already asks to check the image.
_BESIDE_A_CHECK = (
    ("Revisa la publicación antes de usarla, o crea otra ", "Puedes crear otra "),
    ("Revisa la publicación antes de usarla. ", ""),
    ("Revisa que la publicación lo diga, o crea otra ", "Puedes crear otra "),
)


def fallback_text(params: Mapping[str, Any] | None, caption: Collection[str] = ()) -> str:
    """The notice of one file's params, "" when it has the style or never had to. `caption`: the
    publication's text, that may say what the image does not."""
    text = _fallback_text(params)
    missing = (params or {}).get(LEFT_OUT_PARAM) or ()
    if any(entry.get(kind) for entry in missing for kind in ("warning", "product")):
        for end, beside in _BESIDE_ITS_WARNING:
            text = text.replace(end, beside)
    unsaid = [entry for entry in missing if not is_told(entry, caption)]
    if text == FACT_IN_SCENE_TEXT and any(
        (entry.get("mixed") or entry.get("each")) and not entry.get("maybe") for entry in unsaid
    ):
        return FACT_NOT_HERE_TEXT
    if any(entry.get("maybe") and not _is_for_us(entry) for entry in unsaid):
        for end, beside in _BESIDE_A_CHECK:
            text = text.replace(end, beside)
    # one that is told only for its «no» is for us, as both models say
    mine = (e for e in missing if e.get("text") and not (e.get("product") or e.get("for_us")))
    if text != NOTHING_TO_TELL_TEXT:
        return text
    if any(mine):
        return WHICH_PART_TEXT
    # another notice already quotes what to look for
    quoted = any(entry.get("for_us") or entry.get("maybe") for entry in missing)
    return text.replace(_CHECK_WHAT_MATTERS, "") if quoted else text


def _is_for_us(entry: Mapping[str, Any]) -> bool:
    """Whether its own notice says that we took it for something for us, and asks to check
    nothing of the image."""
    return bool(entry.get("order") or (entry.get("for_us") and not is_in_doubt(entry["text"])))


def _fallback_text(params: Mapping[str, Any] | None) -> str:
    missed = (params or {}).get(STYLE_FALLBACK_PARAM)
    if not isinstance(missed, Mapping):
        return ""
    code = str(missed.get("code") or "")
    if code == "file_missing":
        return _GONE_TEXTS.get(_gone_file(str(missed.get("detail") or "")), AGAIN_TEXT)
    if code == "sentence_in_lines" and missed.get("text"):
        return SENTENCE_IN_LINES_TEXT.replace(_IN_LINES, _in_lines(str(missed["text"])))
    if code in NAME_REASONS:
        step = _NAME_STEPS.get(code, "Puedes usarla así.")
        return f"{_WITHOUT}: {NAME_REASONS[code]}. {step}"
    return {
        "no_recipe": NO_DESIGN_TEXT,
        "does_not_fit": DOES_NOT_FIT_TEXT,
        "switched_off": SWITCHED_OFF_TEXT,
        "warning_left_out": WARNING_LEFT_OUT_TEXT,
        "warning_in_scene": WARNING_IN_SCENE_TEXT,
        "sentence_in_lines": SENTENCE_IN_LINES_TEXT,
        "fact_in_scene": FACT_IN_SCENE_TEXT,
        "nothing_to_tell": NOTHING_TO_TELL_TEXT,
        "name_and_warning": NAME_AND_WARNING_TEXT,
    }.get(code, AGAIN_TEXT)


def style_notice(media: Iterable[Any], caption: Iterable[str] = ()) -> tuple[str, str] | None:
    """`(code, text)` of a piece made without the brand's style, one for all its images. `caption`:
    as in `left_out_notices`, which quotes what neither says."""
    caption = tuple(caption)
    for item in media:
        if text := fallback_text(item.params, caption):
            return STYLE_CAUSE + str(item.params[STYLE_FALLBACK_PARAM].get("code") or ""), text
    return None


#: a last period that is of the word before it: «2 p. m.», «12 m.»
_ITS_OWN_PERIOD = re.compile(r"(?:\b[ap]\.? ?|\d ?)m\.$", re.IGNORECASE)


def _on_one_line(text: str) -> str:
    """The line breaks that nobody knows how to join (`style_line_breaks`) are seen: «Hoy no /
    abrimos»."""
    lines = (" ".join(line.split()) for line in text.splitlines())
    line = " / ".join(filter(None, lines))
    return line if _ITS_OWN_PERIOD.search(line) else line.removesuffix(".")


def _quote_of(entry: Mapping[str, Any]) -> str:
    """What the notice quotes of an entry of `LEFT_OUT_PARAM`: only the scene is ever cut from a
    warning, a scene with something else or a sentence in lines, for the owner has to see what is
    missing. When nobody knows which part is the scene, all of it is there."""
    text = str(entry["text"])
    if entry.get("each"):  # an offer is never quoted without what goes with it
        return _on_one_line(text)
    if not (entry.get("product") or entry.get("warning") or "mixed" in entry or is_in_doubt(text)):
        return _quote(text)
    whole, fact = _on_one_line(text), _on_one_line(str(entry.get("mixed") or ""))
    before, found, after = whole.partition(fact) if fact else ("", "", "")
    if len(whole) <= QUOTE_MAX or not found:
        return whole
    mark = "… · " if before.rstrip().endswith("·") else "…, "
    return (mark if before else "") + fact + ("…" if after else "")


def _quote(text: str) -> str:
    """The beginning of what the owner wrote, cut between words."""
    text = _on_one_line(text)
    if len(text) <= QUOTE_MAX:
        return text
    cut = text[:QUOTE_MAX]  # room for «…»
    whole = cut[: cut.rfind(" ")] if " " in cut else cut[:-1]
    return whole.rstrip(" ,;:.") + "…"


def _in_lines(text: str) -> str:
    return f"tu frase «{_on_one_line(text)}» {_JOIN}"


def caption_texts(payload: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The parts of a publication's text that the owner writes sentences in."""
    return tuple(str((payload or {}).get(key) or "") for key in ("hook", "caption", "cta"))


def left_out_notices(media: Iterable[Any], caption: Iterable[str] = ()) -> tuple[str, ...]:
    """What neither the piece's images nor its text (`caption`) say, each thing in its own box
    with its own step: the warnings (those that the owner typed and then the product's), that
    nobody knows what the product's description warns of, what only the owner knows whether it
    warns, each sentence that the image has in part, what else they typed, the sentences with a
    fact first, what is in lines that nobody knows how to join, what the image may say in other
    words (`maybe`: they never say that it is missing; a warning and what an order asks to say
    go apart), and what we took for an instruction to us. Those last two quote all of them, for
    nobody adds an instruction; each of the others quotes its first one and says how many there
    are: once it is added, the next one is quoted. When another box quotes something too, the
    last of those goes on from it («Tampoco…»). None when all of it is there. A piece without
    the brand's style has its own notice, and here only what `style_missed` found, whatever the
    reason."""
    media = list(media)
    caption, without = list(caption), style_notice(media)
    quoted = {((x.params or {}).get(STYLE_FALLBACK_PARAM) or {}).get("text") for x in media}
    quoted.discard("")  # not the entry of a description that could not be read
    says = [said for item in media if (said := (item.params or {}).get(SAYS_PARAM))]
    texts = [*caption, *(text for said in says for text in said["texts"])]

    def hours_told(text: str) -> bool:
        there = [sentence for said in texts for sentence in sentences_in(said)]
        return limits_are_told(text, there, [said["hours"] for said in says])

    missing: dict[str, Mapping[str, Any]] = {}
    for item in media:
        for entry in (item.params or {}).get(LEFT_OUT_PARAM) or ():
            if entry["text"] in quoted or (without and not entry.get("todays")):
                continue
            told = is_told(entry, caption) or (entry.get("days") and hours_told(entry["text"]))
            left = None if told else entry  # they already added it there
            if left and left.get("each"):  # or a part of it
                left = not_told(left, caption)
            if left:
                missing.setdefault(left["text"], left)
    # what the image may say in other words: nothing here says that it is missing
    maybe = [
        entry
        for entry in missing.values()
        if entry.get("maybe") and (not entry.get("for_us") or is_in_doubt(entry["text"]))
    ]
    missing = {text: entry for text, entry in missing.items() if entry not in maybe}
    in_lines = [entry for entry in maybe if entry.get("order")]
    asked = [entry for entry in maybe if entry.get("asked")]
    warn = [
        entry
        for entry in maybe
        if (entry.get("warning") or entry.get("product"))
        and not (entry.get("unread") or entry.get("perhaps"))
    ]
    maybe = [entry for entry in maybe if entry not in (*in_lines, *asked, *warn)]
    # what may be a warning and only they know. Every sentence in lines is told as one of those
    unread = [
        entry
        for entry in missing.values()
        if entry.get("unread") or (entry.get("perhaps") and not is_in_doubt(entry["text"]))
    ]
    every = [entry for entry in missing.values() if entry not in unread]
    warnings = [entry for entry in every if entry.get("warning") and not entry.get("perhaps")]
    warnings += [entry for entry in every if entry.get("product")]
    typed = [entry for entry in every if entry not in warnings]
    orders = [e for e in typed if e.get("for_us") and not is_in_doubt(e["text"])]
    typed = [entry for entry in typed if entry not in orders]
    partly = [entry for entry in typed if entry.get("image")]
    typed = [entry for entry in typed if entry not in partly]
    lines = [entry for entry in typed if is_in_doubt(entry["text"])]
    typed = [entry for entry in typed if entry not in lines]
    # what may be only about the photo goes after all that the customer should know
    typed.sort(
        key=lambda entry: (
            not entry.get("mixed") and asks_for_the_photo(entry["text"]),
            not (entry.get("mixed") or says_more(entry["text"])),
        )
    )
    lines.sort(key=lambda entry: bool(entry.get("order")))  # it is not for the image
    known = [entry for entry in warnings if entry["text"]]
    warned = _warnings_left_out(known, why=without[0] if without else "")
    also = sum(map(bool, (known, unread, typed, lines))) > 1
    said = (
        warned,
        _product_in_doubt([e for e in warnings if not e["text"]], told=_REMOVED in warned),
        _not_read(unread, also=also and not typed and not lines),
        *map(_said_in_part, partly),
        _typed_left_out(typed, also=also and not lines),
        _typed_in_lines(lines, also=also),
        _warning_to_check(warn),
        _asked_to_check(asked),
        _to_check([entry for entry in maybe if not entry.get("product")]),
        _to_check([entry for entry in maybe if entry.get("product")]),
        _asked_in_lines(in_lines),
        _taken_for_us(orders),
    )
    return tuple(filter(None, said))


#: What the style left out so that a warning is never beside a text that may deny it.
_REMOVED = "Por eso quitamos otras frases. "


def _also_left_out(many: int, quote: str) -> str:
    """How the last box starts when one before it says that something is not in the image."""
    if many > 1:
        return f"Tampoco pusimos en la imagen {many} frases más. La primera: «{quote}»."
    return f"Tampoco pusimos en la imagen esto: «{quote}»."


def _of_this(text: str) -> str:
    """What follows «esta frase», after «esto»."""
    for said, then in (
        ("unirla", "unirlo"),
        ("escríbela", "escríbelo"),
        ("La leímos", "Lo leímos"),
    ):
        text = text.replace(said, then)
    return text


#: What the owner can do about it, and the same where only `review` leads to those buttons.
_WARNING_STEP = (
    "Agrégala al texto de la publicación con «Editar texto», o acórtala en la descripción del "
    "producto, en Galería, y pide otra versión.",
    "Toca «{review}»: ahí puedes agregarla al texto de la publicación con «Editar texto» o, si la "
    "acortas en la descripción del producto, en Galería, pedir otra versión.",
)
#: The same when it is in lines that nobody knows how to join: the owner writes it again.
_UNJOINED = "Está en varios renglones y al unirla podría decir otra cosa."
_LINES_STEP = (
    "Escríbela en uno solo, con comas o puntos, en su descripción, en Galería, y pide otra "
    "versión.",
    "Escríbela en uno solo, con comas o puntos, en su descripción, en Galería. Después toca "
    "«{review}» y pide otra versión.",
)
_LINES_IN_THE_IMAGE = (
    "Si es para tus clientes, escríbela en uno solo, con comas o puntos, con «Cambiar el texto de "
    "la imagen».",
    "Si es para tus clientes, toca «{review}» y escríbela en uno solo, con comas o puntos, con "
    "«Cambiar el texto de la imagen».",
)
_LINES_IN_THE_CAPTION = (
    "Si es para tus clientes, escríbela en uno solo, con comas o puntos, en el texto de la "
    "publicación, con «Editar texto».",
    "Si es para tus clientes, toca «{review}» y escríbela en uno solo, con comas o puntos, en el "
    "texto de la publicación, con «Editar texto».",
)
#: What the owner can do about a warning that is in the same sentence as the scene.
_APART_STEP = (
    "Agrégala al texto de la publicación con «Editar texto».",
    "Toca «{review}» y agrégala al texto de la publicación con «Editar texto».",
)
#: The same when what could not be read is a description that may have a warning.
_NOT_READ = (
    "Varios productos tienen este nombre y no pudimos leer la descripción de todos: alguno puede "
    "tener una advertencia."
)
_NOT_READ_STEP = (
    "Si la tiene, agrégala al texto de la publicación con «Editar texto».",
    "Si la tiene, toca «{review}» y agrégala al texto de la publicación con «Editar texto».",
)


#: The same for one product.
_NOT_READ_ONE = "No pudimos leer la descripción de tu producto: puede tener una advertencia."
#: The same when they were read and nothing tells which product is that of the piece: the catalog
#: has more than one whose name starts as the brief's does (`style_run._products_of`).
_WHICH_ONE = (
    "Tienes varios productos con un nombre parecido. Revisa si la descripción del que va en esta "
    "publicación tiene una advertencia."
)
_IF_IT_WARNS = (
    "Si es una advertencia, agrégala al texto de la publicación con «Editar texto».",
    "Si es una advertencia, toca «{review}» y agrégala al texto de la publicación con «Editar "
    "texto».",
)
_IF_ANY_WARNS = (
    "Si alguna es una advertencia, agrégala al texto de la publicación con «Editar texto».",
    "Si alguna es una advertencia, toca «{review}» y agrégala al texto de la publicación con "
    "«Editar texto».",
)
#: The same of a sentence that may be only for us, as one of the two models says.
_IF_IT_IS_FOR_THEM = (
    "Si es una advertencia para tus clientes, agrégala al texto de la publicación con «Editar "
    "texto»; si no, déjalo así.",
    "Si es una advertencia para tus clientes, toca «{review}» y agrégala al texto de la "
    "publicación con «Editar texto»; si no, déjalo así.",
)
_IF_ANY_IS_FOR_THEM = (
    "Si alguna es una advertencia para tus clientes, agrégala al texto de la publicación con "
    "«Editar texto»; si no, déjalo así.",
    "Si alguna es una advertencia para tus clientes, toca «{review}» y agrégala al texto de la "
    "publicación con «Editar texto»; si no, déjalo así.",
)
#: the most characters of the sentences that nobody read in their notice; the first goes whole
_NOT_READ_MAX = 300


def _all_quoted(missing: Iterable[Mapping[str, Any]]) -> str:
    """The sentences of a notice that quotes them all, each whole, and how many have no room."""
    quotes = [_on_one_line(str(entry["text"])) for entry in missing]
    shown = [
        quote
        for i, quote in enumerate(quotes)
        if not i or len("".join(quotes[: i + 1])) <= _NOT_READ_MAX
    ]
    rest = len(quotes) - len(shown)
    more = f" y {rest} {'frase' if rest == 1 else 'frases'} más" if rest else ""
    return ", ".join(f"«{quote}»" for quote in shown) + more


def _facts_first(missing: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return sorted(missing, key=lambda e: (not limits(e["text"]), not says_more(e["text"])))


def _not_read(missing: list[Mapping[str, Any]], *, also: bool = False) -> str:
    """The sentences of theirs that no model read, for the style was left before, or that one read
    as a warning and the other as only for us: any of them may be a warning, and only they know. The
    ones that deny, limit or give a fact go first. When all are of the product's description, it
    says so."""
    if not missing:
        return ""
    said = _all_quoted(_facts_first(missing))
    if any(entry.get("perhaps") for entry in missing):
        step = _IF_IT_IS_FOR_THEM if len(missing) == 1 else _IF_ANY_IS_FOR_THEM
        removed = _REMOVED if any(e.get("removed") for e in missing) else ""
        what = "esta frase tuya" if len(missing) == 1 else "estas frases tuyas"
        start = f"No pusimos en la imagen {what}"
        if also:  # here they are all quoted
            what = "esto" if len(missing) == 1 else f"{len(missing)} frases más"
            start = f"Tampoco pusimos en la imagen {what}"
        return f"{start}: {said}. {removed}{step[0]}"
    step = _IF_IT_WARNS if len(missing) == 1 else _IF_ANY_WARNS
    start = "La imagen no dice"
    theirs = [entry for entry in missing if not entry.get("product")]
    if not theirs:  # they did not type any of it here
        start = "De la descripción de tu producto, la imagen no dice"
    elif len(theirs) < len(missing):  # each is quoted where they wrote it
        start = "La imagen no dice esto que escribiste"
        described = _all_quoted(_facts_first(e for e in missing if e.get("product")))
        said = (
            f"{_all_quoted(_facts_first(theirs))}. Tampoco dice esto de la descripción de tu "
            f"producto: {described}"
        )
    return f"No pudimos revisar si falta una advertencia. {start}: {said}. {step[0]}"


#: before the step of a notice with more than one: only the first is quoted
_THEN_THE_NEXT = "Cuando la agregues, verás la siguiente. "


def _product_in_doubt(missing: list[Mapping[str, Any]], *, told: bool) -> str:
    """That the product's description may have a warning that nobody read, or that nothing tells
    which product it is. `told`: the box before already says that other sentences were removed."""
    if not missing:
        return ""
    not_read = _NOT_READ_ONE if any(entry.get("todays") for entry in missing) else _NOT_READ
    if any(entry.get("which") for entry in missing):
        not_read = _WHICH_ONE
    removed = _REMOVED if missing[0].get("removed") and not told else ""
    return f"{not_read} {removed}{_NOT_READ_STEP[0]}"


#: What the owner can do when the image may say it in other words.
_CHECK_STEP = (
    "Si falta algo para tus clientes, agrégalo al texto de la publicación con «Editar texto».",
    "Si falta algo para tus clientes, toca «{review}» y agrégalo al texto de la publicación con "
    "«Editar texto».",
)


_IF_THE_WARNING_IS_NOT = tuple(
    (
        f"Si falta{which}, agrégala al texto de la publicación con «Editar texto».",
        f"Si falta{which}, toca «{{review}}» y agrégala al texto de la publicación con «Editar "
        "texto».",
    )
    for which in ("", " alguna")
)
_IF_IT_IS_NOT = (
    "Si falta, agrégalo al texto de la publicación con «Editar texto».",
    "Si falta, toca «{review}» y agrégalo al texto de la publicación con «Editar texto».",
)


def _warning_to_check(missing: list[Mapping[str, Any]]) -> str:
    """The warnings that the image may say in other words."""
    if not missing:
        return ""
    what = "esta advertencia" if len(missing) == 1 else "estas advertencias"
    step = _IF_THE_WARNING_IS_NOT[len(missing) > 1][0]
    return f"Revisa que la imagen diga {what}: {_all_quoted(missing)}. {step}"


def _asked_to_check(missing: list[Mapping[str, Any]]) -> str:
    """What an order to us asks to say to the customer, and the image may say in other words."""
    if not missing:
        return ""
    said = _all_quoted([{"text": entry.get("mixed") or entry["text"]} for entry in missing])
    return f"Revisa que la imagen diga completo esto: {said}. {_IF_IT_IS_NOT[0]}"


def _to_check(missing: list[Mapping[str, Any]]) -> str:
    """What was not printed as they wrote it and the image may say in other words, all of it: the
    owner is asked to look, and is not told that it is missing."""
    if not missing:
        return ""
    first = sorted(_facts_first(missing), key=lambda entry: not entry.get("warning"))
    what = "" if len(missing) == 1 else " estas frases"
    if missing[0].get("product"):
        what = " la descripción de tu producto"
    unread = any(entry.get("unread") for entry in missing)
    start = "No pudimos revisar si falta una advertencia. " if unread else ""
    said = f"Revisa que la imagen diga lo importante de{what}: {_all_quoted(first)}."
    return f"{start}{said} {_CHECK_STEP[0]}"


def _warnings_left_out(missing: list[Mapping[str, Any]], *, why: str = "") -> str:
    """The first warning that is nowhere. The sentences of the product in lines that nobody knows
    how to join are here too, whether they warn or not. `why`: the cause of a piece without the
    style, whose notice goes before this one and may already say that it is with the scene."""
    if not missing:
        return ""
    first = missing[0]
    removed = _REMOVED if first.get("removed") else ""
    mine, lines = bool(first.get("warning")), is_in_doubt(first["text"])
    if len(missing) > 1:
        what = "advertencias"
        if any(e.get("product") and is_in_doubt(e["text"]) for e in missing):
            what = "frases"
        whose = "" if mine else " de tu producto"
        if all(entry.get("warning") for entry in missing):
            whose = " tuyas"
        said = (
            f"A la imagen le faltan {len(missing)} {what}{whose}. La primera: «{_quote_of(first)}»."
        )
    elif mine:
        said = f"No pusimos en la imagen esta advertencia tuya: «{_quote_of(first)}»."
    elif lines:
        said = f"No pusimos en la imagen esta frase de tu producto: «{_quote_of(first)}»."
    elif first.get("todays"):
        said = f"No pusimos en la imagen la advertencia de tu producto: «{_quote_of(first)}»."
    else:
        said = f"La advertencia de tu producto no cabe en esta imagen: «{_quote_of(first)}»."
    then = _THEN_THE_NEXT if len(missing) > 1 else ""
    if lines and mine:
        step = _LINES_IN_THE_IMAGE if _goes_on_the_image(first) else _LINES_IN_THE_CAPTION
        return f"{said} {_UNJOINED} {removed}{then}{step[0]}"
    if lines:
        return f"{said} {_UNJOINED} {then}{_LINES_STEP[0]}"
    told = why == f"{STYLE_CAUSE}warning_in_scene"
    if told or ((first.get("todays") or first.get("hidden")) and "mixed" not in first):
        step = f"{_ONLY_THEIRS} {_IN_THE_CAPTION}." if "mixed" in first else _APART_STEP[0]
        return f"{said} {removed}{then}{step}"
    if mine:
        return (
            f"{said} Está en la misma frase que lo que se ve en la foto y no pudimos separarla. "
            f"{removed}{then}{_ONLY_THEIRS} {_IN_THE_CAPTION}."
        )
    return f"{said} Tus clientes no la verán ahí. {removed}{then}{_WARNING_STEP[0]}"


def _goes_on_the_image(entry: Mapping[str, Any]) -> bool:
    """Whether the owner can add it with «Cambiar el texto de la imagen»: it has room and no hour,
    which that box refuses (`text_edit`)."""
    return bool(entry["fits"]) and not gives_an_hour(str(entry["text"]))


def _where(missing: Iterable[Mapping[str, Any]]) -> str:
    """Where the owner adds what is missing: in the image when it can go there."""
    if all(map(_goes_on_the_image, missing)):
        return "con «Cambiar el texto de la imagen»"
    return _IN_THE_CAPTION


#: The step of a sentence that is quoted with what is seen in the photo.
_ONLY_THEIRS = "Agrega la parte para tus clientes"
_IN_THE_CAPTION = "al texto de la publicación con «Editar texto»"


#: The step of one, or of several, that the image may say in other words.
_IF_IT_IS_NOT_THERE = tuple(
    (
        f"{which} para tus clientes y la imagen no la dice, agrégala al texto de la publicación "
        "con «Editar texto».",
        f"{which} para tus clientes y la imagen no la dice, toca «{{review}}» y agrégala al texto "
        "de la publicación con «Editar texto».",
    )
    for which in ("Si es", "Si alguna es")
)


def _asked_in_lines(missing: list[Mapping[str, Any]]) -> str:
    """The orders to us in lines whose words the image may have."""
    if not missing:
        return ""
    said = f"Leímos esto como un pedido para nosotros: {_all_quoted(missing)}."
    return f"{said} Revisa que la publicación lo cumpla."


def _taken_for_us(missing: list[Mapping[str, Any]]) -> str:
    """The sentences with a «no» that the models took for an order to us or a scene (`for_us`)."""
    if not missing:
        return ""
    start, which = "Tomamos esta frase como una indicación para nosotros", "Si es"
    if len(missing) > 1:
        start, which = "Tomamos estas frases como indicaciones para nosotros", "Si alguna es"
    step = f"{which} para tus clientes, agrégala {_where(missing)}."
    if any(entry.get("maybe") for entry in missing):  # today's writer read them
        step = _IF_IT_IS_NOT_THERE[len(missing) > 1][0]
    return f"{start}: {_all_quoted(missing)}. {step}"


def _said_in_part(entry: Mapping[str, Any]) -> str:
    """A sentence of theirs of which the image has a part, whole: nobody knows if the rest is for
    the customer."""
    step = f"Si el resto es para tus clientes, agrégalo {_where([entry])}."
    said = _on_one_line(str(entry["text"]))
    there = _on_one_line(entry["image"])
    return f"Escribiste: «{said}». De eso, la imagen solo dice: «{there}». {step}"


def _typed_left_out(missing: list[Mapping[str, Any]], *, also: bool = False) -> str:
    if not missing:
        return ""
    many, fit = sum(len(e.get("each") or "1") for e in missing), [e["fits"] for e in missing]
    todays = any(entry.get("todays") for entry in missing)  # it was not for room
    said = _quote_of(missing[0])
    where = _where(missing)
    # their days without the limit that they put to them (m-25397970)
    halved = "A medias podría confundir. " if all(e.get("days") for e in missing) else ""
    if len(missing) > 1:
        what = "No pusimos en la imagen" if any(fit) or todays else "En este diseño no caben"
        start = f"{what} {many} frases que escribiste. La primera: «{said}»."
        start = _also_left_out(many, said) if also else start
        if missing[0].get("each"):
            start = start.replace("La primera: ", "Estas van juntas: ")
            then = _THEN_THE_NEXT.replace("la agregues", "las agregues")
            step = f"{then}Si son para tus clientes, agrégalas juntas {where}."
            return f"{start} Una sola podría confundir. {step}"
        step = _ONLY_THEIRS if "mixed" in missing[0] else "Si es para tus clientes, agrégala"
        return f"{start} {halved}{_THEN_THE_NEXT}{step} {where}."
    what = "No pusimos en la imagen" if all(fit) or todays else "En este diseño no cabe"
    start = _also_left_out(1, said) if also else f"{what} esto que escribiste: «{said}»."
    if missing[0].get("each"):
        whole = f"Si es para tus clientes, agrégalo completo {where}."
        return f"{start} Va junto: una sola parte podría confundir. {whole}"
    step = _ONLY_THEIRS if "mixed" in missing[0] else "Si es para tus clientes, agrégalo"
    return f"{start} {halved}{step} {where}."


def _typed_in_lines(missing: list[Mapping[str, Any]], *, also: bool = False) -> str:
    """The first sentence of theirs in lines that nobody knows how to join: then, the next one. An
    order to us is not for the image."""
    if not missing:
        return ""
    first, many = missing[0], len(missing)
    said = f"No pusimos en la imagen esta frase tuya: «{_quote_of(first)}»."
    if many > 1:
        said = f"No pusimos en la imagen {many} frases tuyas. La primera: «{_quote_of(first)}»."
    if also:
        said = _also_left_out(many, _quote_of(first))
    step = _LINES_IN_THE_IMAGE if _goes_on_the_image(first) else _LINES_IN_THE_CAPTION
    then = f"{_UNJOINED} {_THEN_THE_NEXT if many > 1 else ''}{step[0]}"
    if first.get("order"):
        then = "La leímos como un pedido para nosotros. Revisa que la publicación lo cumpla."
    return f"{said} {_of_this(then) if also and many == 1 else then}"


#: What the notices of a styled piece tell the owner to do, and what goes before it on a screen
#: that does not have that button yet.
_AFTERWARDS = ". Después abre esta publicación en «{pending}» y, en «{another}», toca «{button}»."
_ON_THE_REVIEW = (
    ("para tus clientes, agrég", "para tus clientes, toca «{review}» y agrég"),
    (". Agrega la parte para tus", ". Toca «{review}» y agrega la parte para tus"),
    (
        "Puedes usarla así o pedir otra versión para intentarlo de nuevo.",
        "En «{review}» puedes usarla así o pedir otra versión.",
    ),
    (
        "Puedes usarla así o volver a la versión anterior.",
        "En «{review}» puedes usarla así o volver a la versión anterior.",
    ),
    (
        "Puedes pedir otra versión para intentarlo de nuevo.",
        "En «{review}» puedes pedir otra versión.",
    ),
    ("Puedes volver a la versión anterior.", "En «{review}» puedes volver a la versión anterior."),
    (", y pide otra versión.", _AFTERWARDS),  # the photo without background
    (" y pide otra versión.", _AFTERWARDS),  # the logo
)


#: the steps at the end of a notice, and the same as «Crear» says them
_STEPS = (
    _WARNING_STEP,
    _IF_IT_WARNS,
    _IF_ANY_WARNS,
    _IF_IT_IS_FOR_THEM,
    _IF_ANY_IS_FOR_THEM,
    _NOT_READ_STEP,
    _LINES_STEP,
    _APART_STEP,
    _CHECK_STEP,
    *_IF_THE_WARNING_IS_NOT,
    _IF_IT_IS_NOT,
    *_IF_IT_IS_NOT_THERE,
    _LINES_IN_THE_IMAGE,
    _LINES_IN_THE_CAPTION,
    tuple(map(_of_this, _LINES_IN_THE_IMAGE)),
    tuple(map(_of_this, _LINES_IN_THE_CAPTION)),
)


def before_the_review(
    notice: str,
    review: str,
    another: str,
    button: str,
    pending: str,
    note_end: str = FREE_NOTE_ON_THE_PAGE,
) -> str:
    """A notice as «Crear» shows it, where only `review` leads to the screen that has what it
    names. `another` and `button`: the card of that screen that asks for another version and its
    button; `pending`: the list where the publication waits; `note_end`: what to do there about what
    Claude left to confirm."""
    if notice.startswith(FREE_NOTE_START):  # the rest are not our words: nothing else is changed
        return notice.removesuffix(FREE_NOTE_ON_THE_PAGE) + note_end
    for there, here in _STEPS:
        if notice.endswith(there):
            return notice.removesuffix(there) + here.format(review=review)
    for said, then in _ON_THE_REVIEW:
        head, found, tail = notice.rpartition(said)  # the last: what the owner typed is quoted
        if found:
            return (
                head
                + then.format(review=review, another=another, button=button, pending=pending)
                + tail
            )
    return notice


def free_design_notice(media: Iterable[Any]) -> tuple[str, str] | None:
    """`(code, text)` of a piece that was to be a free design and came out with today's look."""
    for item in media:
        if missed := (item.params or {}).get(FREE_FALLBACK_PARAM):
            return FREE_CAUSE + str(missed.get("code") or ""), FREE_AGAIN_TEXT
    return None


def free_design_notes(media: Iterable[Any]) -> tuple[str, ...]:
    """What Claude left for the owner to confirm in a free design, for a piece that waits for
    their decision. It informs: approving is theirs."""
    notes = ((item.params or {}).get(FREE_NOTE_PARAM) for item in media)
    return tuple(
        f"{FREE_NOTE_START} "
        + (FREE_NOTE_UNSHOWN if note is True else f"{FREE_NOTE_THEIRS} {_ended(str(note))}")
        + f" {FREE_NOTE_ON_THE_PAGE}"
        for note in dict.fromkeys(notes)
        if note
    )


def _ended(text: str) -> str:
    return text if text.endswith((".", "!", "?", "…")) else f"{text}."


def styled(media: Iterable[Any]) -> bool:
    """Every image has the brand's style: its letter and colours are the style's, not the kit's,
    so the kit's warnings about them say nothing true of this piece."""
    all_params = [item.params or {} for item in media]
    return bool(all_params) and all(
        params.get("composer") == TEMPLATE_ID or params.get(FREE_STYLE_PARAM)
        for params in all_params
    )


def kept_cause(code: str, detail: str) -> str:
    """`STYLE_CAUSE` + the code, and + the file when it is gone: trying again would fail too."""
    gone = _gone_file(detail) if code == "file_missing" else ""
    return f"{STYLE_CAUSE}{code}:{gone}" if gone else STYLE_CAUSE + code


def kept_reason(code: str, detail: str, text: str = "") -> str:
    """Why the new version could not use the style, "" when it may well work next time. `text`: the
    sentence of theirs that it is about."""
    if code == "sentence_in_lines" and text:
        return _in_lines(text)
    if code == "file_missing":
        return _GONE_REASONS.get(_gone_file(detail), "")
    return _KEPT_REASONS.get(code, "")


def kept_step(cause: str) -> str:
    """What the owner can do when their styled piece stayed, by the cause kept with the version
    that did not come out; "" for any other cause."""
    if cause.startswith(FREE_CAUSE):
        return KEPT_AGAIN_STEP
    if not cause.startswith(STYLE_CAUSE):
        return ""
    code, _, gone = cause.removeprefix(STYLE_CAUSE).partition(":")
    if code == "fact_in_scene":
        return KEPT_FACT_STEP
    # the same words would end the same: trying again is not offered
    if code in _KEPT_REASONS and code != "name_and_warning":
        return KEPT_PHOTO_STEP
    if code == "name_and_warning":
        return KEPT_NAME_AND_WARNING_STEP
    if code in ("no_recipe", "does_not_fit", *NAME_REASONS):
        return KEPT_NO_DESIGN_STEP
    return _GONE_STEPS.get(gone, KEPT_AGAIN_STEP)


__all__ = [
    "FREE_CAUSE",
    "FREE_FALLBACK_PARAM",
    "FREE_PATH_PARAM",
    "FREE_NOTE_ON_CREATE",
    "FREE_NOTE_ON_THE_PAGE",
    "FREE_NOTE_ON_THE_PLAN",
    "FREE_NOTE_PARAM",
    "free_design_notes",
    "free_design_notice",
    "LEFT_OUT_PARAM",
    "SAYS_PARAM",
    "NAME_REASONS",
    "STYLE_CAUSE",
    "STYLE_FALLBACK_PARAM",
    "before_the_review",
    "caption_texts",
    "fallback_text",
    "kept_cause",
    "kept_reason",
    "kept_step",
    "left_out_notices",
    "style_notice",
    "styled",
]
