"""m-25454614: the owner's logo on a Clip put together in «Arma tu video» — pure, no Reflex.

One per video, and only when the owner adds it: `{"key", "x", "y", "width"}` (`{}` = none),
its centre and width as fractions of the 1080×1920 video (`schemas.ClipLogo`). A logo the
app picks by itself (`brand_logo_key`) is never one of these. The words the screen says about
it are here, with the ones about moving a text or the logo on the preview and about what
covers what (`assets/preview-drag.js`, `assets/preview-layout.js`)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from urllib.parse import quote

from qualify_creative.schemas import CLIP_LOGO_WIDTH_MAX, CLIP_LOGO_WIDTH_MIN

from .generator_summary_vm import logo_plain_name

#: The id the logo is chosen by, where a block's would be, and its word in the address.
BLOCK = "logo"
#: Where it starts: the corner of the safe zone. The preview and the video keep it whole
#: inside, whatever its shape is, so it sits against the top and the left.
START_X = 0.0593
START_Y = 0.1406
START_WIDTH = 0.22
#: The slider, in % of the video's width.
SIZE_MIN = round(CLIP_LOGO_WIDTH_MIN * 100)
SIZE_MAX = round(CLIP_LOGO_WIDTH_MAX * 100)

TITLE = "Logo"
HELP = "Tu logo ya está en el video. Toca «Listo» para verlo y moverlo."
HELP_NONE = "Toca tu logo para ponerlo en el video."
CHOICES_LABEL = "¿Cuál logo usas?"
SIZE_LABEL = "Tamaño"
SIZE_NAME = "Tamaño del logo"
REMOVE = "Quitar logo"
NO_LOGO = "Todavía no tienes un logo. Súbelo en «Tu marca» y vuelve: tu video te espera aquí."
SVG_ONLY = (
    "Este logo no sirve para video. Súbelo como foto (PNG o JPG) y vuelve: tu video te espera aquí."
)
UPLOAD = "Subir logo"


def upload_url(back: str) -> str:
    """Where a logo is uploaded, with the way back to `back` (a route of this app)."""
    return f"/brand/kit?seccion=brandboard&volver={quote(back, safe='/')}"


UPLOAD_URL = upload_url("/create")
#: «Editar video» only: the brand's logos could not be read, and the button that reads them.
UNREAD = "No pudimos cargar tus logos. Toca «Reintentar»."
RETRY = "Reintentar"
STILL_UNREAD = "Todavía no pudimos cargar tus logos. Prueba en un momento."
#: «Editar video» only: parts with AI that were made with the logo on them, before and after
#: the owner puts his.
PAINTED = (
    "Tus partes con IA ya muestran tu logo. Si lo pones aquí, en esas partes se verá dos veces."
)
PAINTED_ON = (
    "En tus partes con IA tu logo se ve dos veces, porque ya lo traían. Si no te gusta, quita este."
)
#: In «Recursos de tu marca», the way to the logo's tab.
GO = "Poner tu logo en el video"
GO_CHANGE = "Cambiar o quitar tu logo"
MISSING = "Ya no encontramos este logo en tu marca. Elige otro o quítalo."
ADDED_LINE = "Pusiste tu logo."
CHANGED_LINE = "Cambiaste tu logo."
MOVED_LINE = "Moviste tu logo."
REMOVED_LINE = "Quitaste tu logo."
RETURNED_LINE = "Devolvimos tu logo."

#: Moving things on the preview.
MOVE_HINT = (
    "Arrástralo con el dedo o el mouse. Con el teclado, usa las flechas para moverlo, "
    "Mayúsculas y las flechas para moverlo más, y Escape para soltarlo."
)
MOVE_TIP = "También puedes arrastrarlo en la vista previa."
#: Under the preview, what can be done there (m-25454613).
TIP_IDLE = "Toca un texto o tu logo y arrástralo a donde lo quieras."
TIP_PICKED = "Arrástralo a donde quieras. Toca fuera para soltarlo."
#: Under «Dónde va el texto», once the text was moved by hand.
MOVED_TIP = "Toca uno para devolverlo a su lugar."
WIDE_TEXT = (
    "Este texto ocupa casi todo el ancho. Para moverlo hacia los lados, "
    "elige letras más chicas o acorta el texto."
)
WIDE_LOGO = "Tu logo ocupa casi todo el ancho. Para moverlo hacia los lados, hazlo más chico."
WIDE_BAND = "La franja va de lado a lado: muévela hacia arriba o hacia abajo."

#: What covers what; the marks are filled by `assets/preview-layout.js`.
_MOVE_IT = " Muévelo si quieres que se vean los dos."
OVER_LOGO = "El texto «{text}» tapa tu logo {when}." + _MOVE_IT
OVER_TEXT = "El texto «{text}» tapa el texto «{other}» {when}." + _MOVE_IT
WHEN_RANGE = "del segundo {from} al {to}"
WHEN_ALWAYS = "durante todo el video"

Logo = dict[str, object]


def _fraction(value: object, low: float, high: float) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return round(min(max(number, low), high), 4) if math.isfinite(number) else None


def put(logo: Mapping[str, object], key: str) -> Logo:
    """`key` on the video: the first one starts at the top left; another one takes the
    place and the size of the one it changes."""
    if not key:
        return dict(logo)
    if logo:
        return {**logo, "key": key}
    return {"key": key, "x": START_X, "y": START_Y, "width": START_WIDTH}


def moved(logo: Mapping[str, object], x: object, y: object) -> Logo:
    """Its centre at `x`, `y`; without a logo, or with unreadable numbers, as it was."""
    across, down = _fraction(x, 0.0, 1.0), _fraction(y, 0.0, 1.0)
    if not logo or across is None or down is None:
        return dict(logo)
    return {**logo, "x": across, "y": down}


def sized(logo: Mapping[str, object], percent: object) -> Logo:
    """`percent` of the video's width, inside the slider's ends."""
    value = _fraction(percent, SIZE_MIN, SIZE_MAX)
    if not logo or value is None:
        return dict(logo)
    return {**logo, "width": round(value / 100, 4)}


def size_percent(logo: Mapping[str, object]) -> int:
    width = _fraction(logo.get("width"), CLIP_LOGO_WIDTH_MIN, CLIP_LOGO_WIDTH_MAX)
    return round((START_WIDTH if width is None else width) * 100)


def asset_of(
    logo: Mapping[str, object], assets: Sequence[Mapping[str, str]]
) -> Mapping[str, str] | None:
    """The Brand Kit's file behind the logo, None when it is not there any more."""
    return next(
        (a for a in assets if a.get("kind") == "logo" and a.get("key") == logo.get("key")), None
    )


def is_missing(logo: Mapping[str, object], assets: Sequence[Mapping[str, str]]) -> bool:
    return bool(logo) and asset_of(logo, assets) is None


def _version_name(label: str) -> str:
    """«Imagotipo» → «El dibujo con el nombre» (`logo_plain_name`)."""
    plain = logo_plain_name(label)
    return plain[:1].upper() + plain[1:] if plain else TITLE


def choices(
    logo: Mapping[str, object], assets: Sequence[Mapping[str, str]]
) -> list[dict[str, str]]:
    """The brand's logos to choose from, the one on the video marked."""
    return [
        {
            "key": a["key"],
            "label": _version_name(a.get("label") or ""),
            "view": a.get("view") or "",
            "chosen": "1" if logo and a.get("key") == logo.get("key") else "",
        }
        for a in assets
        if a.get("kind") == "logo" and a.get("key")
    ]


def painted_line(painted: bool, on: bool, to_choose: bool) -> str:
    """What is warned about the parts with AI that already show the logo; "" when there is
    nothing he could do about it (none on the video and none to put)."""
    if not painted:
        return ""
    if on:
        return PAINTED_ON
    return PAINTED if to_choose else ""


def preview_row(logo: Mapping[str, object], view: str) -> dict[str, str]:
    """What `ui.edit_preview` draws (`view` "" = no logo)."""
    if not logo or not view:
        return {"view": "", "x": "", "y": "", "w": ""}
    return {
        "view": view,
        "x": str(logo.get("x")),
        "y": str(logo.get("y")),
        "w": str(logo.get("width")),
    }


def media(logo: Mapping[str, object], references: Sequence[str]) -> dict[str, object]:
    """The brief's logo fields for a video put together in the editor: only the one the
    owner put, never one the app picked by itself. A logo is never also an extra image of
    the brand (`MediaInputs`)."""
    if not logo:
        return {"brand_logo_key": None, "brand_logo_reference_keys": []}
    return {
        "brand_logo_key": logo["key"],
        "clip_logo": {"x": logo["x"], "y": logo["y"], "width": logo["width"]},
        "brand_logo_reference_keys": [key for key in references if key != logo["key"]],
    }


def of_brief(media_inputs: object) -> Logo:
    """The logo of a made Clip's brief (`MediaInputs`), {} when it draws none."""
    spot = getattr(media_inputs, "clip_logo", None)
    key = getattr(media_inputs, "brand_logo_key", None)
    if spot is None or not key:
        return {}
    return {"key": str(key), "x": spot.x, "y": spot.y, "width": spot.width}
