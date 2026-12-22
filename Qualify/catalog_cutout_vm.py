"""The cutout approval drawer (m-25042551 (b)): its view models and words — pure, no
Reflex, no DB. The states come from `qualify_api.creative.product_cutouts`; everything the
drawer, the tiles, the «Listo» step and the Galería cards say is decided here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from urllib.parse import urlencode

from qualify_api.creative import product_cutouts as pc

#: `/catalog?recorte=<media_id>` opens one photo; `/catalog?recortes=1` the queue.
ONE_PARAM: Final = "recorte"
QUEUE_PARAM: Final = "recortes"
_CATALOG_PATH: Final = "/catalog"
#: What the cutout's address drops: the other drawers', which are never nested with it.
_NOT_KEPT: Final = (ONE_PARAM, QUEUE_PARAM, "producto", "flujo", "paso")
SLOW_AFTER_S: Final = 120

WORKING_STATES: Final = frozenset({pc.STATE_WORKING})
DECIDE_STATES: Final = frozenset(
    {pc.STATE_READY, pc.STATE_SECOND_READY, pc.STATE_APPROVED, pc.STATE_REJECTED}
)

#: `ended`: the drawer's closing screen.
END_APPROVED: Final = "approved"
END_WHOLE: Final = "whole"
END_QUEUE_DONE: Final = "queue_done"
END_QUEUE_WAITING: Final = "queue_waiting"

TITLE: Final = "Tu foto sin fondo"
COMPARE: Final = (
    "Quitamos el fondo para mostrar solo tu producto. Compara las dos: si cambió o quedó "
    "algo del fondo, no uses la foto sin fondo; seguiremos con tu foto completa."
)
OTHER_WAY_FAILED: Final = (
    "No pudimos hacer otra versión sin fondo. Esta es la de antes: puedes usarla o seguir "
    "con tu foto completa."
)
SECOND_READY: Final = (
    "Esta vez le quitamos el fondo a tu foto tal como es. El borde puede quedar menos fino."
)
KEPT_PIECES: Final = "Las publicaciones que ya creaste no cambian."
WORKING_ONE: Final = (
    "Estamos quitando el fondo de tu foto. Tarda menos de un minuto y no usa tus creaciones."
)
WORKING_SEVERAL: Final = "Estamos quitando el fondo de tus fotos. Puedes salir y volver después."
WORKING_SLOW: Final = "Está tardando más de lo normal. Puedes salir y volver después."
NOTHING_WORKED: Final = (
    "No pudimos quitar el fondo de esta foto. Usaremos tu foto completa, con el marco de tu marca."
)
#: The backend's own words for these two.
GONE: Final = pc.PhotoGone.message
SAVE_FAILED: Final = pc.ProductCutoutError.message
LOAD_FAILED: Final = "Algo falló de nuestro lado. Inténtalo otra vez en un minuto."
IMAGE_FAILED: Final = "No pudimos cargar la imagen. Puedes seguir y revisarla después."
_END_TEXT: Final = {
    END_APPROVED: (
        "Listo. Tus próximas publicaciones con este producto pueden usar la foto sin fondo."
    ),
    END_WHOLE: "Listo. Usaremos tu foto completa, con el marco de tu marca.",
    END_QUEUE_DONE: "Listo. Revisaste todas tus fotos sin fondo.",
    END_QUEUE_WAITING: "Por ahora no hay más. Seguimos quitando el fondo de tus otras fotos.",
}

USE: Final = "Usar foto sin fondo"
USE_WHOLE: Final = "Usar mi foto completa"
TRY_OTHER: Final = "Probar de otra forma"
STOP_USING: Final = "Dejar de usarla"
KEEP_USING: Final = "Seguir usándola"
UNDERSTOOD: Final = "Entendido"
NEXT: Final = "Seguir"
CREATE: Final = "Crear publicación"
BACK_TO_PRODUCT: Final = "Volver al producto"
BACK_TO_GALLERY: Final = "Volver a Galería"

REVIEW_ONE: Final = "Revisar foto sin fondo"
#: The tile while there is nothing to review yet.
WATCH: Final = "Ver cómo va"
#: The tile's delete button, next to «Quitar el fondo».
REMOVE_PHOTO: Final = "Quitar foto"
REQUEST: Final = "Quitar el fondo"
#: The same request after no attempt worked.
RETRY: Final = "Intentar de nuevo"
SEE: Final = "Ver foto sin fondo"
#: The badge above it already says the whole photo is in use.
SEE_AGAIN: Final = SEE
BADGE_WORKING: Final = "Quitando el fondo…"
BADGE_REVIEW: Final = "Foto por revisar"
BADGE_APPROVED: Final = "Con foto sin fondo"
BADGE_WHOLE: Final = "Con tu foto completa"

CARD_LABEL: Final = "Fotos sin fondo por revisar"
CARD_BUTTON: Final = "Revisar fotos"
CREATE_WARNING: Final = (
    "La foto sin fondo de este producto está por revisar. Si creas ahora, saldrá tu foto completa."
)

CLOSER: Final = "Ver de cerca"
PAIR: Final = "Ver las dos"
ZOOM_IN: Final = "Acercar"
ZOOM_OUT: Final = "Alejar"
ORIGINAL_LABEL: Final = "Tu foto"
CUTOUT_LABEL: Final = "Sin fondo"
TAB_ORIGINAL: Final = "original"
TAB_CUTOUT: Final = "cutout"
TAB_NAME: Final = "Qué imagen ver"
ZOOM_REGION: Final = "Imagen ampliada, desliza para moverla"
CLOSER_ORIGINAL: Final = "Ver de cerca tu foto"
CLOSER_CUTOUT: Final = "Ver de cerca la foto sin fondo"

#: What a photo's tile shows; a photo with no attempt has none and reads as `TILE_REQUEST`.
TILE_WORKING: Final = "working"
TILE_REVIEW: Final = "review"
TILE_APPROVED: Final = "approved"
TILE_REJECTED: Final = "rejected"
TILE_NOTHING: Final = "nothing"
TILE_RETRY: Final = "retry"
TILE_REQUEST: Final = "request"


@dataclass(frozen=True)
class CutoutVM:
    """One photo beside its cutout, as plain strings the state can carry."""

    media_id: str = ""
    product_id: str = ""
    product_name: str = ""
    original_key: str = ""  # upload-store key of the photo, never touched
    is_primary: bool = False
    state: str = pc.STATE_NONE
    cutout_id: str = ""
    cutout_src: str = ""  # a view path, only for the photo on screen
    can_try_other_way: bool = False
    other_way_failed: bool = False  # the earlier cut is back: the other way gave nothing
    can_request: bool = False
    slow: bool = False  # working for over two minutes


def build_cutout_vm(view: Any, *, now: datetime, cutout_src: str = "") -> CutoutVM:
    """A `PhotoCutout` as the screen's row."""
    since = view.working_since
    return CutoutVM(
        media_id=str(view.photo.media_id),
        product_id=str(view.photo.product_id),
        product_name=view.photo.product_name,
        original_key=view.photo.object_key,
        is_primary=view.photo.is_primary,
        state=view.state,
        cutout_id=str(view.cutout.id) if view.cutout is not None else "",
        cutout_src=cutout_src,
        can_try_other_way=view.can_try_other_way,
        other_way_failed=view.other_way_failed,
        can_request=view.can_request,
        slow=since is not None and (now - since).total_seconds() > SLOW_AFTER_S,
    )


def to_review(photos: Sequence[CutoutVM], deferred: Sequence[str] = ()) -> list[CutoutVM]:
    """The queue: the photos waiting for the owner, in the service's order (main photos
    first), the ones sent to the other way last."""
    waiting = [p for p in photos if p.state in pc.STATES_TO_REVIEW]
    return sorted(waiting, key=lambda p: p.media_id in deferred)


def working_count(photos: Sequence[CutoutVM]) -> int:
    return sum(1 for p in photos if p.state in WORKING_STATES)


def tile_kind(photo: CutoutVM) -> str:
    if photo.state in WORKING_STATES:
        return TILE_WORKING
    if photo.state in pc.STATES_TO_REVIEW:
        return TILE_REVIEW
    if photo.state == pc.STATE_APPROVED:
        return TILE_APPROVED
    if photo.state == pc.STATE_REJECTED:
        return TILE_REJECTED
    if photo.state == pc.STATE_NOTHING_WORKED:
        return TILE_RETRY if photo.can_request else TILE_NOTHING
    return TILE_REQUEST


def working_text(*, several: bool, slow: bool) -> str:
    if slow:
        return WORKING_SLOW
    return WORKING_SEVERAL if several else WORKING_ONE


def body_text(photo: CutoutVM, *, ended: str, several: bool) -> str:
    """The drawer's one sentence for what is on screen."""
    if ended:
        return _END_TEXT.get(ended, "")
    if photo.state in WORKING_STATES:
        return working_text(several=several, slow=photo.slow)
    if photo.state == pc.STATE_SECOND_READY:
        return SECOND_READY
    if photo.state == pc.STATE_APPROVED:
        return KEPT_PIECES
    if photo.state == pc.STATE_NOTHING_WORKED:
        return NOTHING_WORKED
    if photo.other_way_failed and photo.state == pc.STATE_READY:
        return OTHER_WAY_FAILED
    return COMPARE if photo.state in DECIDE_STATES else ""


def badge_of(photo: CutoutVM, *, ended: str) -> tuple[str, str]:
    """(label, tone) of the drawer's badge; ("", "neutral") for none."""
    if ended == END_APPROVED or (not ended and photo.state == pc.STATE_APPROVED):
        return BADGE_APPROVED, "ok"
    if ended == END_WHOLE:
        return BADGE_WHOLE, "neutral"
    if ended:
        return "", "neutral"
    if photo.state in WORKING_STATES:
        return BADGE_WORKING, "neutral"
    if photo.state in pc.STATES_TO_REVIEW:
        return BADGE_REVIEW, "warn"
    if photo.state in (pc.STATE_REJECTED, pc.STATE_NOTHING_WORKED):
        return BADGE_WHOLE, "neutral"
    return "", "neutral"


def button_labels(photo: CutoutVM, *, broken: bool = False) -> tuple[str, str]:
    """(soft, solid) of the decision footer; "" draws no button. With an image that did not
    load (`broken`) nothing is approved or paid: keep the whole photo, or move on."""
    if broken and photo.state in DECIDE_STATES:
        return (STOP_USING if photo.state == pc.STATE_APPROVED else USE_WHOLE), NEXT
    if photo.state == pc.STATE_READY:
        return (TRY_OTHER if photo.can_try_other_way else USE_WHOLE), USE
    if photo.state in (pc.STATE_SECOND_READY, pc.STATE_REJECTED):
        return USE_WHOLE, USE
    if photo.state == pc.STATE_APPROVED:
        return STOP_USING, KEEP_USING
    if photo.state == pc.STATE_NOTHING_WORKED:
        return "", UNDERSTOOD
    return "", ""


def subtitle(product_name: str, *, queue_total: int, remaining: int) -> str:
    """«Shawarma mixto · Quedan 3», «… · Es la última», or only the name for one photo."""
    if queue_total <= 1:
        return product_name
    counter = f"Quedan {remaining}" if remaining > 1 else "Es la última"
    return f"{product_name} · {counter}"


def card_text(count: int) -> str:
    """The «Fotos sin fondo por revisar» card of «Qualify te sugiere»."""
    if count == 1:
        return "Tienes 1 foto sin fondo. Revísala antes de usarla."
    return f"Tienes {count} fotos sin fondo. Revísalas una por una; puedes parar cuando quieras."


def original_alt(product_name: str) -> str:
    return f"Tu foto de {product_name}"


def cutout_alt(product_name: str, photo_state: str) -> str:
    suffix = ", por revisar" if photo_state in pc.STATES_TO_REVIEW else ""
    return f"Foto sin fondo de {product_name}{suffix}"


def cutout_href(query: dict[str, Any], *, media_id: str = "", queue: bool = False) -> str:
    """`/catalog` naming the photo or the queue, keeping the other parameters (`volver`);
    with neither, the plain list."""
    params = {k: str(v) for k, v in query.items() if k not in _NOT_KEPT}
    if queue:
        params[QUEUE_PARAM] = "1"
    elif media_id:
        params[ONE_PARAM] = media_id
    return f"{_CATALOG_PATH}?{urlencode(params)}" if params else _CATALOG_PATH
