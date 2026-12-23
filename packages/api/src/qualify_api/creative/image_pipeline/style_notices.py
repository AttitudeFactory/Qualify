"""What the owner reads when a publication was made without the brand's style, and when its new
version could not use it (m-25192166). Said wherever the piece is reviewed, with one next step;
the reason itself (`style_run`'s codes, `detail`) stays for the team.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from qualify_creative.render.brand_still import TEMPLATE_ID

from qualify_api.creative.image_pipeline.style_line_breaks import is_in_doubt
from qualify_api.creative.image_pipeline.style_units import says_whole

#: `image_assets.params`: why the piece came out without the brand's style. `code` is one of
#: `style_run`'s closed list; `detail` is for the team, never shown.
STYLE_FALLBACK_PARAM = "brand_style_fallback"
#: `image_assets.params`: the warnings a styled slide was drawn with whole, each with its slot.
#: Only «Cambiar textos» reads it: it goes to no model.
WARNINGS_PARAM = "layer_warnings"
#: `image_assets.params`: what the owner typed that a styled piece does not say, and whether it has
#: room in the design (`style_layer.left_out`). Also, with `product`, each warning of the product
#: that is not there, and whether other texts were `removed` because of it (m-25042550); its text is
#: "" when the description that may have it could not be read.
LEFT_OUT_PARAM = "layer_left_out"
#: The most characters of it that the notice quotes.
QUOTE_MAX = 60
#: `piece_versions.failure_reason` of a new version that did not come out: this + the code.
STYLE_CAUSE = "brand_style:"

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
_IN_LINES = (
    "una frase tuya está escrita en varios renglones y no sabemos cómo unirla sin cambiar lo que "
    "dice"
)
SENTENCE_IN_LINES_TEXT = (
    f"{_WITHOUT}: {_IN_LINES}. Revisa que la publicación la diga bien antes de usarla, o crea otra "
    "con ella en uno solo, con comas o puntos."
)
NOTHING_TO_TELL_TEXT = (
    f"{_WITHOUT}: no encontramos en lo que escribiste nada para contarles a tus clientes. Revisa "
    "la publicación antes de usarla. La próxima vez escribe una idea, un consejo o una novedad "
    "para ellos."
)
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
    "nothing_to_tell": "no encontramos en lo que escribiste nada para contarles a tus clientes",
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


def fallback_text(params: Mapping[str, Any] | None) -> str:
    """The notice of one file's params, "" when it has the style or never had to."""
    missed = (params or {}).get(STYLE_FALLBACK_PARAM)
    if not isinstance(missed, Mapping):
        return ""
    code = str(missed.get("code") or "")
    if code == "file_missing":
        return _GONE_TEXTS.get(_gone_file(str(missed.get("detail") or "")), AGAIN_TEXT)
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
        "nothing_to_tell": NOTHING_TO_TELL_TEXT,
        "name_and_warning": NAME_AND_WARNING_TEXT,
    }.get(code, AGAIN_TEXT)


def style_notice(media: Iterable[Any]) -> tuple[str, str] | None:
    """`(code, text)` of a piece made without the brand's style, one for all its images."""
    for item in media:
        if text := fallback_text(item.params):
            return STYLE_CAUSE + str(item.params[STYLE_FALLBACK_PARAM].get("code") or ""), text
    return None


def _quote(text: str) -> str:
    """The beginning of what the owner wrote, cut between words. The line breaks that nobody knows
    how to join (`style_line_breaks`) are seen: «Hoy no / abrimos»."""
    lines = (" ".join(line.split()) for line in text.splitlines())
    text = " / ".join(filter(None, lines)).removesuffix(".")
    if len(text) <= QUOTE_MAX:
        return text
    cut = text[:QUOTE_MAX]  # room for «…»
    whole = cut[: cut.rfind(" ")] if " " in cut else cut[:-1]
    return whole.rstrip(" ,;:.") + "…"


def caption_texts(payload: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The parts of a publication's text that the owner writes sentences in."""
    return tuple(str((payload or {}).get(key) or "") for key in ("hook", "caption", "cta"))


def left_out_notices(media: Iterable[Any], caption: Iterable[str] = ()) -> tuple[str, ...]:
    """What neither the piece's images nor its text (`caption`) say: a notice for the product's
    warning and, after it, those of what the owner typed, apart for what is in lines that nobody
    knows how to join; none when all of it is there. Each goes in its own box. A piece without the
    brand's style has its own notice, and only that one."""
    media = list(media)
    if style_notice(media):
        return ()
    caption = list(caption)
    missing = [
        entry
        for item in media
        for entry in (item.params or {}).get(LEFT_OUT_PARAM) or ()
        # they already added it there
        if not (entry["text"] and says_whole(entry["text"], caption))
    ]
    warnings = [entry for entry in missing if entry.get("product")]
    typed = [entry for entry in missing if not entry.get("product")]
    lines = [entry for entry in typed if is_in_doubt(entry["text"])]
    typed = [entry for entry in typed if entry not in lines]
    said = (_product_warning(warnings), _typed_left_out(typed), _typed_in_lines(lines))
    return tuple(filter(None, said))


#: What the owner can do about it, and the same where only `review` leads to those buttons.
_WARNING_STEP = (
    "Agrégala al texto de la publicación con «Editar texto», o acórtala en la descripción del "
    "producto, en Galería, y pide otra versión.",
    "Toca «{review}»: ahí puedes agregarla al texto de la publicación con «Editar texto» o, si la "
    "acortas en la descripción del producto, en Galería, pedir otra versión.",
)
#: The same when it is in lines that nobody knows how to join: the owner writes it again.
_UNJOINED = "Está escrita en varios renglones y no sabemos cómo unirla sin cambiar lo que dice."
_LINES_STEP = (
    "Escríbela en uno solo, con comas o puntos, en la descripción del producto, en Galería, y pide "
    "otra versión.",
    "Escríbela en uno solo, con comas o puntos, en la descripción del producto, en Galería. "
    "Después toca «{review}» y pide otra versión.",
)
_LINES_IN_THE_IMAGE = (
    "Escríbela en uno solo, con comas o puntos, con «Cambiar el texto de la imagen».",
    "Toca «{review}» y escríbela en uno solo, con comas o puntos, con «Cambiar el texto de la "
    "imagen».",
)
_LINES_IN_THE_CAPTION = (
    "Escríbela en uno solo, con comas o puntos, en el texto de la publicación, con «Editar texto».",
    "Toca «{review}» y escríbela en uno solo, con comas o puntos, en el texto de la publicación, "
    "con «Editar texto».",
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


def _product_warning(missing: list[Mapping[str, Any]]) -> str:
    """The first warning of the product that is nowhere: once it is added, the next one."""
    if not missing:
        return ""
    removed = "Por eso quitamos otras frases. " if missing[0].get("removed") else ""
    if not missing[0]["text"]:
        return f"{_NOT_READ} {removed}{_NOT_READ_STEP[0]}"
    if is_in_doubt(missing[0]["text"]):
        return (
            "No pusimos en la imagen esta parte de la descripción de tu producto: "
            f"«{_quote(missing[0]['text'])}». Tus clientes no la verán ahí. {removed}{_UNJOINED} "
            f"{_LINES_STEP[0]}"
        )
    return (
        f"La advertencia de tu producto no cabe en esta imagen: «{_quote(missing[0]['text'])}». "
        f"Tus clientes no la verán ahí. {removed}{_WARNING_STEP[0]}"
    )


def _typed_left_out(missing: list[Mapping[str, Any]]) -> str:
    if not missing:
        return ""
    many = len(missing) > 1
    if out := [entry for entry in missing if not entry["fits"]]:
        said = _quote(out[0]["text"])
        what = (
            f"En este diseño no caben todas las frases que escribiste. Falta: «{said}»."
            if many
            else f"En este diseño no cabe esto que escribiste: «{said}»."
        )
        return (
            f"{what} Si es para tus clientes, agrégalo al texto de la publicación con «Editar "
            "texto»."
        )
    said = _quote(missing[0]["text"])
    if many:
        return (
            f"No pusimos en la imagen {len(missing)} frases que escribiste. La primera: «{said}». "
            "Si son para tus clientes, agrégalas con «Cambiar el texto de la imagen»."
        )
    return (
        f"No pusimos en la imagen esto que escribiste: «{said}». Si es para tus clientes, "
        "agrégalo con «Cambiar el texto de la imagen»."
    )


def _typed_in_lines(missing: list[Mapping[str, Any]]) -> str:
    """The first sentence of theirs in lines that nobody knows how to join: then, the next one."""
    if not missing:
        return ""
    first = missing[0]
    step = _LINES_IN_THE_IMAGE if first["fits"] else _LINES_IN_THE_CAPTION
    return (
        f"No pusimos en la imagen esta frase que escribiste: «{_quote(first['text'])}». "
        f"{_UNJOINED} {step[0]}"
    )


#: What the notices of a styled piece tell the owner to do, and what goes before it on a screen
#: that does not have that button yet.
_AFTERWARDS = ". Después abre esta publicación en «{pending}» y, en «{another}», toca «{button}»."
_ON_THE_REVIEW = (
    ("para tus clientes, agrég", "para tus clientes, toca «{review}» y agrég"),
    (
        "Puedes usarla así o pedir otra versión para intentarlo de nuevo.",
        "En «{review}» puedes usarla así o pedir otra versión.",
    ),
    (
        "Puedes usarla así o volver a la versión anterior.",
        "En «{review}» puedes usarla así o volver a la versión anterior.",
    ),
    (", y pide otra versión.", _AFTERWARDS),  # the photo without background
    (" y pide otra versión.", _AFTERWARDS),  # the logo
)


#: the steps at the end of a notice, and the same as «Crear» says them
_STEPS = (_WARNING_STEP, _NOT_READ_STEP, _LINES_STEP, _LINES_IN_THE_IMAGE, _LINES_IN_THE_CAPTION)


def before_the_review(notice: str, review: str, another: str, button: str, pending: str) -> str:
    """A notice as «Crear» shows it, where only `review` leads to the screen that has what it
    names. `another` and `button`: the card of that screen that asks for another version and its
    button; `pending`: the list where the publication waits."""
    for there, here in _STEPS:
        if notice.endswith(there):
            return notice.removesuffix(there) + here.format(review=review)
    if "En este diseño no caben todas las frases que escribiste. Falta" in notice:  # they add them
        notice = notice.replace(
            "Si es para tus clientes, agrégalo", "Si son para tus clientes, agrégalas"
        )
    for said, then in _ON_THE_REVIEW:
        head, found, tail = notice.rpartition(said)  # the last: what the owner typed is quoted
        if found:
            return (
                head
                + then.format(review=review, another=another, button=button, pending=pending)
                + tail
            )
    return notice


def styled(media: Iterable[Any]) -> bool:
    """Every image has the brand's style: its letter and colours are the style's, not the kit's,
    so the kit's warnings about them say nothing true of this piece."""
    composers = [(item.params or {}).get("composer") for item in media]
    return bool(composers) and set(composers) == {TEMPLATE_ID}


def kept_cause(code: str, detail: str) -> str:
    """`STYLE_CAUSE` + the code, and + the file when it is gone: trying again would fail too."""
    gone = _gone_file(detail) if code == "file_missing" else ""
    return f"{STYLE_CAUSE}{code}:{gone}" if gone else STYLE_CAUSE + code


def kept_reason(code: str, detail: str) -> str:
    """Why the new version could not use the style, "" when it may well work next time."""
    if code == "file_missing":
        return _GONE_REASONS.get(_gone_file(detail), "")
    return _KEPT_REASONS.get(code, "")


def kept_step(cause: str) -> str:
    """What the owner can do when their styled piece stayed, by the cause kept with the version
    that did not come out; "" for any other cause."""
    if not cause.startswith(STYLE_CAUSE):
        return ""
    code, _, gone = cause.removeprefix(STYLE_CAUSE).partition(":")
    # the same words would end the same: trying again is not offered
    if code in ("warning_left_out", "warning_in_scene", "sentence_in_lines", "nothing_to_tell"):
        return KEPT_PHOTO_STEP
    if code == "name_and_warning":
        return KEPT_NAME_AND_WARNING_STEP
    if code in ("no_recipe", "does_not_fit", *NAME_REASONS):
        return KEPT_NO_DESIGN_STEP
    return _GONE_STEPS.get(gone, KEPT_AGAIN_STEP)


__all__ = [
    "LEFT_OUT_PARAM",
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
