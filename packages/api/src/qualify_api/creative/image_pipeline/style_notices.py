"""What the owner reads when a publication was made without the brand's style, and when its new
version could not use it (m-25192166). Said wherever the piece is reviewed, with one next step;
the reason itself (`style_run`'s codes, `detail`) stays for the team.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from qualify_creative.render.brand_still import TEMPLATE_ID

#: `image_assets.params`: why the piece came out without the brand's style. `code` is one of
#: `style_run`'s closed list; `detail` is for the team, never shown.
STYLE_FALLBACK_PARAM = "brand_style_fallback"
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
    f"{_WITHOUT}: todavía no tiene un diseño para este tipo de publicación. Puedes usarla así."
)
DOES_NOT_FIT_TEXT = (
    f"{_WITHOUT}: el precio o los datos de tu negocio son muy largos para el diseño. Escríbelos "
    "más cortos y pide otra versión."
)
LOGO_GONE_TEXT = (
    f"{_WITHOUT}: no encontramos tu logo. Súbelo de nuevo en «Tu marca» y pide otra versión."
)
CUTOUT_GONE_TEXT = (
    f"{_WITHOUT}: no encontramos la foto sin fondo de tu producto. Hazla de nuevo en Galería y "
    "pide otra versión."
)
PHOTO_GONE_TEXT = (
    f"{_WITHOUT}: falta una de las fotos de ese estilo. Elige otro en «Tu marca» y pide otra "
    "versión."
)

#: What follows «Se mantiene la versión anterior.» when it was the style that failed.
KEPT_NO_DESIGN_STEP = "Puedes seguir con ella."
KEPT_AGAIN_STEP = "Puedes intentarlo de nuevo en unos minutos."


def _file_text(detail: str) -> str:
    what, _, why = detail.partition(": ")
    if what in (LOGO_FILE, CUTOUT_FILE, STYLE_PHOTO_FILE) and why and why not in _GONE:
        return AGAIN_TEXT  # it may well be there
    return {LOGO_FILE: LOGO_GONE_TEXT, CUTOUT_FILE: CUTOUT_GONE_TEXT}.get(what, PHOTO_GONE_TEXT)


def fallback_text(params: Mapping[str, Any] | None) -> str:
    """The notice of one file's params, "" when it has the style or never had to."""
    missed = (params or {}).get(STYLE_FALLBACK_PARAM)
    if not isinstance(missed, Mapping):
        return ""
    code = str(missed.get("code") or "")
    if code == "file_missing":
        return _file_text(str(missed.get("detail") or ""))
    return {"no_recipe": NO_DESIGN_TEXT, "does_not_fit": DOES_NOT_FIT_TEXT}.get(code, AGAIN_TEXT)


def style_notice(media: Iterable[Any]) -> tuple[str, str] | None:
    """`(code, text)` of a piece made without the brand's style, one for all its images."""
    for item in media:
        if text := fallback_text(item.params):
            return STYLE_CAUSE + str(item.params[STYLE_FALLBACK_PARAM].get("code") or ""), text
    return None


def styled(media: Iterable[Any]) -> bool:
    """Every image has the brand's style: its letter and colours are the style's, not the kit's,
    so the kit's warnings about them say nothing true of this piece."""
    composers = [(item.params or {}).get("composer") for item in media]
    return bool(composers) and set(composers) == {TEMPLATE_ID}


def kept_step(cause: str) -> str:
    """What the owner can do when their styled piece stayed, by the cause kept with the version
    that did not come out; "" for any other cause."""
    if not cause.startswith(STYLE_CAUSE):
        return ""
    no_design = cause.removeprefix(STYLE_CAUSE) in ("no_recipe", "does_not_fit")
    return KEPT_NO_DESIGN_STEP if no_design else KEPT_AGAIN_STEP


__all__ = [
    "STYLE_CAUSE",
    "STYLE_FALLBACK_PARAM",
    "fallback_text",
    "kept_step",
    "style_notice",
    "styled",
]
