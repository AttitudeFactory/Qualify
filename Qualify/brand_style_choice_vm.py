"""«¿Cómo se vería tu marca?» (m-25042557): what the owner sees of the proposed styles, every
text of the screen and its address. Pure: no database, no Reflex."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Final, NamedTuple
from uuid import UUID

from qualify_api.creative.brand_style_rounds import (
    PROBLEM_CAP,
    PROBLEM_LOGO,
    PROBLEM_PHOTO,
    REQUESTED_N,
    StyleOptions,
    StyleProposal,
)
from qualify_api.creative.brand_style_samples import MIN_PHOTO_SIDE, MISSING_LOGO, MISSING_PHOTO

from .catalog_choose_vm import ChoiceVM, ProductChoicesVM
from .catalog_cutout_vm import CUTOUT_LABEL, ORIGINAL_LABEL
from .catalog_vm import (
    BRAND_KIT_PATH,
    BRAND_SECTION_PARAM,
    BRAND_STYLE_PATH,
    CREATE_RETURN_PATH,
    RETURN_PARAM,
    return_label_for,
    return_path_from_query,
)
from .nav_url import with_query
from .photo_upload_vm import TOO_MANY_TEXT
from .ui.steps_vm import DOCUMENT_JS, STEP_PARAM, step_position, visible_steps

ROUTE: Final = BRAND_STYLE_PATH
BRAND_ROUTE: Final = BRAND_KIT_PATH
HOME_ROUTE: Final = "/"
GALLERY_ROUTE: Final = "/catalog"
STYLE_PARAM: Final = "estilo"
#: What `CatalogService.add_media` makes of every photo (`export_for_instagram`).
CATALOG_WIDTH: Final = 1080

# --- what the page is showing (`Screen.kind`) ------------------------------------------------
NO_LOGO: Final = "no_logo"
NO_PHOTO: Final = "no_photo"
#: nothing is missing and no round was ever asked for
START: Final = "start"
PREPARING: Final = "preparing"
OPTIONS: Final = "options"
FAILED: Final = "failed"
FAILED_LOGO: Final = "failed_logo"
FAILED_PHOTO: Final = "failed_photo"
#: trying again does not help: somebody has to look
PAUSED: Final = "paused"
#: The states before anything was asked for: a brand whose style was loaded (`Screen.own`) is
#: asked first whether it wants options at all (m-25389267).
NOTHING_ASKED: Final = frozenset({NO_LOGO, NO_PHOTO, START})
#: The states whose button asks for a round.
CAN_ASK: Final = frozenset({FAILED, FAILED_LOGO})
#: The states that ask for the photo of a product, step by step.
ASKS_PHOTO: Final = frozenset({NO_PHOTO, START, FAILED_PHOTO})

# --- the steps that ask for what is missing (`photo_step`) -----------------------------------
STEP_LOGO: Final = "logo"
#: a photo of the catalogue: is it good?
STEP_CHECK: Final = "check"
#: the drop zone, then the photo that was picked
STEP_PICK: Final = "pick"
STEP_PICKED: Final = "picked"
STEP_PRODUCT: Final = "product"

# --- what follows the options (`Screen.footer`) ----------------------------------------------
MORE: Final = "more"
NONE_LEFT: Final = "none_left"

# --- waiting ---------------------------------------------------------------------------------
POLL_MS: Final = 5_000
SLOW_AFTER_S: Final = 4 * 60
STOP_AFTER_S: Final = 15 * 60
WAIT_SLOW: Final = "slow"
WAIT_STOPPED: Final = "stopped"

# --- texts -----------------------------------------------------------------------------------
TITLE: Final = "¿Cómo se vería tu marca?"
SUBTITLE: Final = (
    "Preparamos estas opciones con tu logo, tus colores y tus fotos. Toca una para verla en grande."
)
SUBTITLE_ONE: Final = (
    "Preparamos esta opción con tu logo, tus colores y tus fotos. Tócala para verla en grande."
)
#: m-25042552: the subtitle beside `LOGO_CHANGED`, which already says what they were made with.
SUBTITLE_OPEN: Final = "Toca una para verla en grande."
SUBTITLE_OPEN_ONE: Final = "Tócala para verla en grande."
LOAD_FAILED: Final = "No pudimos cargar tus opciones. Inténtalo de nuevo."
#: m-25042552: the logo changed while there are options nobody chose from.
LOGO_CHANGED: Final = (
    "Preparamos estas opciones con tu logo anterior. Tus imágenes saldrán con el nuevo."
)
#: m-25042552: the same while they are still being prepared.
LOGO_CHANGED_PREPARING: Final = (
    "Las opciones que estamos preparando llevan tu logo anterior. Tus imágenes saldrán con el "
    "nuevo."
)
#: m-25042552: said instead of «Sección guardada.» when saving the logo started the first round.
STARTED_BY_LOGO: Final = "Logo guardado. Estamos preparando opciones para tu marca."
#: m-25042552: said when approving a cutout started the first round.
STARTED_BY_PHOTO: Final = (
    "Con esta foto estamos preparando opciones para tu marca. En unos dos minutos las ves en "
    "Inicio."
)

WAIT_TITLE: Final = "Estamos preparando tus opciones"
WAIT_DETAIL: Final = "Tarda unos dos minutos. Puedes salir: las encuentras aquí y en Inicio."
WAIT_LINE: Final = "Estamos preparando otras opciones. Tarda unos dos minutos."
WAIT_SLOW_TEXT: Final = "Está tardando más de lo normal. Puedes salir y volver después."
REFRESH: Final = "Actualizar"
ELSEWHERE: Final = "Seguir con otra cosa"
READY_ANNOUNCED: Final = "Tus opciones de estilo están listas."
#: The same away from the page, to a brand with a loaded style: nothing else there names them.
OWN_READY: Final = f"{READY_ANNOUNCED} Míralas en Tu marca."

IN_USE: Final = "En uso"
#: Over the newest ones, when there are others below.
NEWEST_TITLE: Final = "Las más nuevas"
LIKED_TITLE: Final = "Las que te gustaron"
LIKE: Final = "Me gusta"
LIKE_FAILED: Final = "No pudimos guardar tu «Me gusta». Inténtalo de nuevo."
MORE_TITLE: Final = "¿Ninguna te convence?"
MORE_TITLE_ONE: Final = "¿No te convence?"
MORE_LABEL: Final = "Preparar otras opciones"
NONE_LEFT_TEXT: Final = (
    "Ya viste todas las opciones. Elige la que más se acerque: puedes cambiarla cuando quieras."
)
#: m-25389264: the same with the earlier ones in `EARLIER_TITLE`.
NONE_LEFT_EARLIER: Final = (
    "Ya no quedan opciones por preparar. Puedes elegir cualquiera, también de las anteriores, y "
    "cambiarla cuando quieras."
)
EARLIER_TITLE: Final = "Ver las anteriores"
HELP_TEXT: Final = "No pudimos preparar más opciones por ahora. Escríbenos y lo revisamos contigo."
HELP: Final = "Pedir ayuda"
#: What the help drawer opens with, in the owner's words.
HELP_NONE_LEFT: Final = "Ya vi todas las opciones de estilo para mi marca y ninguna me convence."
HELP_PAUSED: Final = "No pude ver más opciones de estilo para mi marca."
#: The same with no options at all: «más» would confuse.
NONE_HELP_TEXT: Final = "Escríbenos y lo revisamos contigo."
HELP_NONE_READY: Final = "No pude ver opciones de estilo para mi marca."

FAILED_TITLE: Final = "No pudimos preparar tus opciones"
FAILED_TEXT: Final = "No gastaste nada."
RETRY: Final = "Intentar de nuevo"
FAILED_LOGO_TEXT: Final = "No pudimos abrir tu logo. Súbelo de nuevo."
EXTRA_FAILED: Final = "No pudimos preparar otras opciones. Las de antes siguen aquí."
FIRST_NOT_ASKED: Final = "No pudimos preparar tus opciones. Inténtalo de nuevo."

LOGO_TITLE: Final = "Falta tu logo"
LOGO_TEXT: Final = "Sube tu logo y te mostramos cómo se vería tu marca."
UPLOAD_LOGO: Final = "Subir logo"
PHOTO_MISSING: Final = "Solo falta la foto de un producto."
CHOOSE_PHOTO: Final = "Elegir foto"

CHECK_TITLE: Final = "¿Se ve bien tu producto?"
CHECK_TEXT: Final = "La usaremos para mostrarte cómo se vería tu marca."
CHECK_TEXT_BOTH: Final = "Usaremos las dos para mostrarte cómo se vería tu marca."
CHECKS_TITLE: Final = "Revisa que:"
CHECKS: Final = (
    "se vea completo, con luz y sin estar borroso",
    "no tenga letras encima",
    "no salgan otras personas",
)
OTHER_PHOTO: Final = "Usar otra foto"
YES_PREPARE: Final = "Sí, preparar mis opciones"
#: The two pictures of a photo with its approved cutout: a round draws with both.
CUT_LABEL: Final = CUTOUT_LABEL
WHOLE_LABEL: Final = ORIGINAL_LABEL

PICK_TITLE: Final = "Muéstranos un producto"
PICK_TEXT: Final = "Elige el que más vendes."
PICK_ZONE: Final = "Toca para tomar una foto o elegirla de tu galería"
#: not «tu galería», which in the zone above is the phone's
PICK_KEPT: Final = "Elegir una que ya subiste"
GALLERY_TITLE: Final = "Tu Galería"
GALLERY_HELP: Final = "Toca la foto que quieres usar. Las muy pequeñas no aparecen."
GALLERY_FAILED: Final = "No pudimos abrir tu Galería. Inténtalo de nuevo."
GALLERY_EMPTY: Final = "Todavía no hay fotos para elegir. Sube una nueva."
GALLERY_PHOTO_GONE: Final = "Esa foto ya no está en tu Galería. Elige otra."
GALLERY_PHOTO_FAILED: Final = "No pudimos abrir esa foto. Inténtalo de nuevo o elige otra."
PICK_TIPS_TITLE: Final = "Sale mejor si:"
PICK_TIPS: Final = (
    "se ve un solo producto",
    "está cerca y con luz",
    "no tiene letras encima",
    "no salen otras personas",
)
USE_PHOTO: Final = "Usar esta foto"
PICK_AGAIN: Final = "Elegir otra"
PICKED_ALT: Final = "Tu foto"

PRODUCT_TITLE: Final = "¿Qué producto es?"
PRODUCT_CHOICE: Final = "Elige uno de tus productos"
NEW_PRODUCT: Final = "Producto nuevo"
#: `NEW_PRODUCT` in the list: no product has it as its id
NEW: Final = "new"
NAME_LABEL: Final = "Nombre"
NAME_EXAMPLE: Final = "Ej.: Shawarma mixto"
PRICE_LABEL: Final = "Precio (opcional)"
PRICE_HINT: Final = "Si lo escribes, sale en la muestra."
GALLERY_NOTE: Final = "La foto queda en tu Galería."
WHATSAPP_NOTE: Final = "También aparecerá en tu menú de WhatsApp."
PREPARE: Final = "Preparar mis opciones"
NAME_MISSING: Final = "El producto necesita un nombre."
PRODUCT_GONE: Final = "Ese producto ya no está en tus productos. Elige otro."

PHOTO_SMALL: Final = (
    "Esta foto es muy pequeña y tu producto saldría borroso. Elige la original o toma una nueva."
)
PHOTO_UNREADABLE: Final = "No pudimos abrir esta foto. Prueba con otra."
PHOTO_HEAVY: Final = "Esta foto pesa demasiado. Toma una nueva desde aquí."
PHOTO_IS_VIDEO: Final = "Eso es un video. Elige una foto."
PHOTO_NOT_SENT: Final = "No pudimos subir tu foto. Revisa tu conexión e inténtalo de nuevo."

OWN_TITLE: Final = "Tu marca ya tiene su estilo"
OWN_TEXT: Final = (
    "Tus imágenes nuevas salen con él. Si quieres comparar, te preparamos cuatro opciones más. "
    "El tuyo sigue en uso hasta que elijas otra."
)
OWN_NOTE: Final = "Tardan unos dos minutos y no usan tus creaciones."
OWN_LOGO_TEXT: Final = "Sube tu logo y te preparamos otras opciones."
#: While they are prepared, and when it failed.
OWN_KEPT: Final = "Tu estilo de ahora sigue en uso."
#: Above the options, when the one in use is not among those on view.
IN_USE_ELSEWHERE: Final = "Tu estilo de ahora sigue en uso hasta que elijas otra."
#: Inicio says nothing of them to a brand that has a style.
OWN_WAIT_DETAIL: Final = f"Tarda unos dos minutos. Puedes salir: las encuentras aquí. {OWN_KEPT}"
GO_TO_BRAND: Final = "Ir a Tu marca"

PREVIOUS: Final = "Anterior"
NEXT: Final = "Siguiente"
HERO_CAPTION: Final = "Tu producto"
ALT_CAPTION: Final = "Otra publicación"
STORY_CAPTION: Final = "Una historia"
CHOOSE_NOTE: Final = "Tus imágenes nuevas saldrán así. Puedes cambiarlo cuando quieras."
CHOOSE: Final = "Elegir este estilo"
ASSET_GONE: Final = "Este estilo usa una imagen que ya quitaste. Elige otro."
CHOOSE_FAILED: Final = "No pudimos guardar tu elección. Inténtalo de nuevo."

CANCEL: Final = "Cancelar"
CHOSEN_ELSEWHERE: Final = "Ya se eligió otro estilo desde otra pantalla."
CHANGE_TITLE: Final = "¿Cambiar a este estilo?"
CHANGE_START: Final = "Tus imágenes nuevas saldrán con «"
CHANGE_END: Final = (
    "». Las que ya creaste no cambian, tampoco las aprobadas ni las programadas. "
    "Tu estilo de ahora queda guardado en Tu marca."
)
CHANGE: Final = "Cambiar a este estilo"
ASK_TITLE: Final = "¿Preparamos otras opciones?"
ASK_NO_FAVORITE: Final = "Todavía no marcaste ninguna. Si alguna te gusta, márcala antes."
ASK_BODY: Final = (
    "Tardan unos dos minutos y no usan tus creaciones. Las que marcaste con «Me gusta» se "
    "quedan aquí; las demás las guardamos aparte."
)
ASK: Final = "Preparar otras"

DONE_TITLE: Final = "Listo, este es tu estilo"
DONE_TEXT: Final = "Tus imágenes nuevas saldrán con este estilo. Las que ya creaste no cambian."
CREATE: Final = "Crear publicación"
KEEP_CREATING: Final = "Seguir con tu publicación"
#: m-25195547: who came from the month's card in «Tu semana»
WEEK_ROUTE: Final = "/planner"
WEEK_LABEL: Final = "Tu semana"
BACK_TO_WEEK: Final = "Volver a tu semana"

#: The card in «Tu marca»: kind -> (text, button, whether the button is soft).
CARDS: Final[Mapping[str, tuple[str, str, bool]]] = {
    NO_LOGO: ("Para mostrarte cómo se vería tu marca, falta tu logo.", UPLOAD_LOGO, False),
    NO_PHOTO: (
        "Solo falta una foto de un producto para mostrarte cómo se vería tu marca.",
        CHOOSE_PHOTO,
        False,
    ),
    START: ("Mira cómo se vería tu marca antes de crear.", "Ver", True),
    PREPARING: ("Estamos preparando tus opciones. Tarda unos dos minutos.", "Ver", True),
    OPTIONS: (
        "Tus opciones están listas. Elige cómo se verán tus imágenes.",
        "Ver mis opciones",
        False,
    ),
    **dict.fromkeys(
        (FAILED, FAILED_LOGO, FAILED_PHOTO, PAUSED),
        (f"{FAILED_TITLE}.", "Ver qué pasó", False),
    ),
}

#: The notice in «Crear»: kind -> (text, button); no button: there is nothing to do yet. Creating
#: works the same with it, and a round that failed is not said there.
CREATE_NOTICES: Final[Mapping[str, tuple[str, str]]] = {
    NO_LOGO: (LOGO_TEXT, UPLOAD_LOGO),
    NO_PHOTO: CARDS[NO_PHOTO][:2],
    START: (CARDS[START][0], "Ver cómo se vería"),
    PREPARING: ("Estamos preparando opciones para tu marca. Puedes seguir creando.", ""),
    OPTIONS: ("Elige cómo se verá tu marca antes de crear.", "Elegir mi estilo"),
}
#: Where each of them goes among the notices of «Crear» (`one_notice`): choosing comes before
#: everything, what is missing after the brand itself, and what needs nothing from the owner last.
PLACE_READY, PLACE_ASKS, PLACE_WAITS = 1, 3, 5


def create_place(kind: str) -> int:
    """0 for a kind without a notice."""
    if kind not in CREATE_NOTICES:
        return 0
    return {OPTIONS: PLACE_READY, PREPARING: PLACE_WAITS}.get(kind, PLACE_ASKS)


class CreateNotices(NamedTuple):
    style: Any
    brand: Any
    voice: Any


def one_notice(
    *, only_one: Any, style: Any, read: Any, place: Any, brand: Any, voice: Any
) -> CreateNotices:
    """Which notice «Crear» shows, the first that applies (UX review, m-25042557): options ready,
    «Completa tu marca», what is missing for the options, «Tu marca todavía no tiene su voz»,
    options on their way. Without `only_one` (the switch off) the brand's and the voice's come up
    as before, together. `style`: what is being created takes the brand's style; until that is
    `read` none is shown, so that one never gives way to another under the owner's thumb. It works
    on Vars, hence `&`, `|` and `~` only."""
    reading = style & ~read
    ready = style & (place == PLACE_READY)
    asks = style & (place == PLACE_ASKS)
    waits = style & (place == PLACE_WAITS)
    return CreateNotices(
        style=only_one & read & (ready | (~brand & (asks | (~voice & waits)))),
        brand=brand & ~(only_one & (reading | ready)),
        voice=voice & ~(only_one & (reading | ready | brand | asks)),
    )


#: The drawings of an option: its field here -> the piece of the round's samples.
SAMPLES: Final[Mapping[str, str]] = {
    "hero": "product_hero",
    "alt": "product_alt",
    "story": "product_story",
}


@dataclass(frozen=True)
class OptionRow:
    """A proposed style as it is drawn."""

    id: str = ""
    name: str = ""
    favorite: bool = False
    in_use: bool = False
    #: addresses of the drawings; empty: that one is not shown
    hero: str = ""
    alt: str = ""
    story: str = ""
    #: what the picture's button, the heart and the pictures say to a screen reader
    open_label: str = ""
    like_label: str = ""
    picture_label: str = ""
    #: «Opción 2 de 4»
    position: str = ""


@dataclass(frozen=True)
class ProductChoice:
    id: str = ""
    name: str = ""


@dataclass(frozen=True)
class CatalogPhoto:
    """The photo of the catalogue the owner is asked about, as a round would use it."""

    media_id: str = ""
    name: str = ""
    #: its address, and the one of its approved cutout with its id ("": it has none)
    url: str = ""
    cut_url: str = ""
    cut_id: str = ""


@dataclass(frozen=True)
class Needs:
    """What the steps that ask for the photo show."""

    photo: CatalogPhoto = CatalogPhoto()
    products: list[ProductChoice] = field(default_factory=list)
    #: a new product also shows in the menu of the business's number
    whatsapp: bool = False
    currency: str = ""
    #: there are photos to choose from in the business's Galería
    gallery: bool = False


@dataclass(frozen=True)
class GalleryPhotos:
    """The photos of the business a round could use, as CM-5's tiles."""

    products: list[ProductChoicesVM] = field(default_factory=list)
    business: list[ChoiceVM] = field(default_factory=list)

    @property
    def tokens(self) -> set[str]:
        groups = (*(p.choices for p in self.products), self.business)
        return {one.token for group in groups for one in group}


@dataclass(frozen=True)
class Screen:
    kind: str
    #: the newest round, then the ones the owner marked in earlier rounds
    options: list[OptionRow] = field(default_factory=list)
    liked: list[OptionRow] = field(default_factory=list)
    #: the rest of the earlier rounds, once no more can be asked for (m-25389264)
    earlier: list[OptionRow] = field(default_factory=list)
    active_id: str = ""
    #: the style in use is one that was loaded, not an option of any round
    own: bool = False
    #: when the round being prepared was asked for (epoch seconds; 0: none)
    preparing_since: float = 0.0
    #: how many of the newest round are not there («Esta vez te mostramos 3…»)
    count_note: str = ""
    #: why the last extra round failed (`FAILED*`), with the earlier options still there
    extra: str = ""
    #: what was wrong with the photo (`FAILED_PHOTO`)
    photo_note: str = ""
    footer: str = ""
    left_note: str = ""
    #: the brand's newest round when this was read, or "" before the first
    seen: str = ""
    #: the options on screen were prepared with another logo than today's
    logo_changed: bool = False
    #: read for the page only, and only when it asks for what is missing
    needs: Needs | None = None


def count_note(shown: int) -> str:
    if not 0 < shown < REQUESTED_N:
        return ""
    if REQUESTED_N - shown == 1:
        return f"Esta vez te mostramos {shown}: la otra no quedó bien."
    many = "una" if shown == 1 else str(shown)
    return f"Esta vez te mostramos {many}: las demás no quedaron bien."


def left_note(rounds_left: int) -> str:
    times = "1 vez" if rounds_left == 1 else f"{rounds_left} veces"
    return f"Puedes pedir más {times}. No usa tus creaciones."


def waiting(since: float, now: float) -> str:
    """How the wait goes, from the age of the round: leaving and coming back changes nothing."""
    age = now - since
    return WAIT_STOPPED if age >= STOP_AFTER_S else WAIT_SLOW if age >= SLOW_AFTER_S else ""


def _failure(problem: str | None) -> str:
    return {PROBLEM_LOGO: FAILED_LOGO, PROBLEM_PHOTO: FAILED_PHOTO, PROBLEM_CAP: PAUSED}.get(
        problem or "", FAILED
    )


def _row(
    one: StyleProposal, number: int, total: int, *, active_id: str, link: Callable[[str], str]
) -> OptionRow:
    def drawn(piece: str) -> str:
        key = one.samples.get(piece, "")
        return link(key) if key else ""

    return OptionRow(
        id=str(one.version_id),
        name=one.name,
        favorite=one.favorite,
        in_use=str(one.version_id) == active_id,
        **{name: drawn(piece) for name, piece in SAMPLES.items()},
        open_label=f"Ver en grande: {one.name}, opción {number} de {total}",
        like_label=f"{LIKE}: {one.name}",
        picture_label=f"Ejemplo de publicación con el estilo {one.name}",
        position=f"Opción {number} de {total}",
    )


def screen(
    options: StyleOptions,
    *,
    active_id: str = "",
    missing: tuple[str, ...] = (),
    places: Mapping[str, bool] | None = None,
    link: Callable[[str], str],
) -> Screen:
    """What the page shows of a brand's rounds. `missing` counts only while
    there is nothing else to show; `link` gives a drawing its address.
    `places`: the options already on view -> whether they are among the marked ones; with the
    earlier ones on view too, each stays where the owner saw it."""
    since = options.preparing.created_at.timestamp() if options.preparing else 0.0
    seen = str(options.newest or "")
    failure = _failure(options.failed.problem) if options.failed else ""
    stopped = options.paused or failure == PAUSED
    photo_note = (options.failed.problem_text or "") if failure == FAILED_PHOTO else ""
    if not options.proposals:
        # asking again would be refused, and there is nothing to choose from either
        stopped = stopped or (bool(failure) and not options.rounds_left)
        kind = (
            PREPARING
            if since
            else PAUSED
            if stopped
            else failure
            or (NO_LOGO if MISSING_LOGO in missing else "")
            or (NO_PHOTO if MISSING_PHOTO in missing else START)
        )
        return Screen(
            kind, active_id=active_id, preparing_since=since, photo_note=photo_note, seen=seen
        )

    newest = options.proposals[0].round_id
    last = [p for p in options.proposals if p.round_id == newest]
    footer = "" if since else PAUSED if stopped else MORE if options.rounds_left else NONE_LEFT
    over = footer in (PAUSED, NONE_LEFT)
    where = (places or {}) if over else {}
    liked: list[StyleProposal] = []
    earlier: list[StyleProposal] = []
    for one in options.proposals:
        if one.round_id != newest:
            marked = where.get(str(one.version_id), one.favorite)
            (liked if marked else earlier).append(one)

    def rows(shown: list[StyleProposal]) -> list[OptionRow]:
        return [
            _row(p, number, len(shown), active_id=active_id, link=link)
            for number, p in enumerate(shown, 1)
        ]

    first = rows([*last, *liked])
    return Screen(
        OPTIONS,
        options=first[: len(last)],
        liked=first[len(last) :],
        earlier=rows(earlier) if over else [],
        active_id=active_id,
        preparing_since=since,
        count_note=count_note(len(last)),
        extra="" if stopped else failure,
        photo_note=photo_note,
        footer=footer,
        left_note=left_note(options.rounds_left) if footer == MORE else "",
        seen=seen,
    )


def picture_at(rows: Iterable[OptionRow], address: str) -> tuple[str, str] | None:
    """The option and the drawing (`SAMPLES`) shown at `address`."""
    found = ((r.id, name) for r in rows for name in SAMPLES if getattr(r, name) == address)
    return next(found, None) if address else None


def relinked(row: OptionRow, links: Mapping[str, str]) -> OptionRow:
    """`row` with the addresses that failed replaced by the ones asked for since; "" leaves
    that picture out, and one that stands for itself is still being asked for."""

    def newest(address: str) -> str:
        while (after := links.get(address, address)) != address:
            address = after
        return address

    return replace(row, **{name: newest(getattr(row, name)) for name in SAMPLES})


# --- asking for the photo --------------------------------------------------------------------

_VIDEO_SUFFIXES: Final = (".mp4", ".mov", ".m4v", ".webm", ".avi", ".3gp", ".mkv")


def is_video(name: str, content_type: str = "") -> bool:
    return content_type.startswith("video/") or name.lower().endswith(_VIDEO_SUFFIXES)


def large_enough(width: int, height: int) -> bool:
    """Whether a round takes this photo: as it is, and as the catalogue keeps it (it stores
    every photo `CATALOG_WIDTH` wide, so a very wide one ends up low)."""
    if width <= 0 or height <= 0:
        return False
    kept = round(height * CATALOG_WIDTH / width)
    return min(width, height, kept) >= MIN_PHOTO_SIDE


def refused_file(rejected: Iterable[object] | None) -> str:
    """What react-dropzone refused, in the owner's words."""
    for row in rejected or ():
        if not isinstance(row, Mapping):
            continue
        codes = {str(e.get("code")) for e in row.get("errors") or () if isinstance(e, Mapping)}
        file = row.get("file")
        file = file if isinstance(file, Mapping) else {}
        name = str(file.get("name") or file.get("path") or "")
        if "too-many-files" in codes:
            return TOO_MANY_TEXT
        if is_video(name, str(file.get("type") or "")):
            return PHOTO_IS_VIDEO
        if "file-too-large" in codes:
            return PHOTO_HEAVY
    return PHOTO_UNREADABLE


def step_count(step: str, *, had_no_logo: bool, has_photo: bool) -> tuple[int, int]:
    """«Paso N de M», with the steps this owner really has: the logo when it was missing, the
    photo, and the product unless the photo is already one of the catalogue."""
    photo = STEP_PICK if step in (STEP_PICKED, STEP_PRODUCT) else step
    if step == STEP_LOGO:
        photo = STEP_CHECK if has_photo else STEP_PICK
    skipped = set() if had_no_logo or step == STEP_LOGO else {STEP_LOGO}
    if photo == STEP_CHECK:
        skipped.add(STEP_PRODUCT)
    current = STEP_PICK if step == STEP_PICKED else step
    return step_position(current, visible_steps((STEP_LOGO, photo, STEP_PRODUCT), skipped))


# --- addresses -------------------------------------------------------------------------------


def return_path(params: Mapping[str, object]) -> str:
    """`?volver=`, already safe; never this page itself."""
    path = return_path_from_query(params)
    return "" if path.split("?", 1)[0].rstrip("/") == ROUTE else path


def back_label(return_to: str) -> str:
    """The way back says where it leads (N7)."""
    if return_to in ("", BRAND_ROUTE):
        return "Tu marca"
    if return_to == WEEK_ROUTE:
        return WEEK_LABEL
    return "Inicio" if return_to == HOME_ROUTE else return_label_for(return_to)


def keeps_creating(return_to: str) -> bool:
    """The owner came in the middle of a publication."""
    return return_to.split("?", 1)[0].rstrip("/") == CREATE_RETURN_PATH


def logo_href(return_to: str = "") -> str:
    """The logo's section of «Tu marca», with the way back here (and from here to where the
    owner came from)."""
    here = screen_href(return_to)
    return with_query(BRAND_ROUTE, **{BRAND_SECTION_PARAM: "brandboard", RETURN_PARAM: here})


def screen_href(return_to: str) -> str:
    """This page, coming from `return_to`."""
    return with_query(ROUTE, **{RETURN_PARAM: return_to})


def style_param(params: Mapping[str, object]) -> str:
    """`?estilo=`: a version id, or ""."""
    value = params.get(STYLE_PARAM, "")
    try:
        return str(UUID(value)) if isinstance(value, str) else ""
    except ValueError:
        return ""


def open_script(version_id: UUID) -> str:
    """The option gets its address as a new history step, so «atrás» closes it."""
    return (
        "(() => { const u = new URL(window.location.href);"
        f" u.searchParams.set('{STYLE_PARAM}', '{version_id}');"
        " window.history.pushState({...window.history.state, qStyleOption: true}, '',"
        " u.pathname + u.search); return 'ok'; })()"
    )


def move_script(version_id: UUID) -> str:
    """«Anterior» / «Siguiente»: the same history step, on another option."""
    return (
        "(() => { const u = new URL(window.location.href);"
        f" u.searchParams.set('{STYLE_PARAM}', '{version_id}');"
        " window.history.replaceState(window.history.state, '', u.pathname + u.search); })()"
    )


def step_param(params: Mapping[str, object]) -> int:
    """`?paso=`, or 0 without one."""
    value = params.get(STEP_PARAM, "")
    return int(value) if isinstance(value, str) and value.isdecimal() and len(value) < 3 else 0


def _step_url(number: int) -> str:
    change = f"set('{STEP_PARAM}', '{number}')" if number else f"delete('{STEP_PARAM}')"
    return f"const u = new URL(window.location.href); u.searchParams.{change};"


def step_push_script(number: int) -> str:
    """One step further: a history entry of its own, that knows how many are below it. Like the
    two below, it gives the page load back (`StylePhotoSteps.step_addressed`)."""
    return (
        f"(() => {{ {_step_url(number)} const s = window.history.state || {{}};"
        " window.history.pushState({...s, qStyleStep: (s.qStyleStep || 0) + 1}, '',"
        f" u.pathname + u.search); return {DOCUMENT_JS}; }})()"
    )


def step_set_script(number: int) -> str:
    """The address says the step on screen (0: none); the history stays as it is."""
    return (
        f"(() => {{ {_step_url(number)}"
        " window.history.replaceState(window.history.state, '', u.pathname + u.search);"
        f" return {DOCUMENT_JS}; }})()"
    )


def step_back_script(number: int) -> str:
    """«Atrás»: through the entry of that step when it is ours; `number` otherwise."""
    return (
        "(() => { if (window.history.state?.qStyleStep) { window.history.back();"
        f" return {DOCUMENT_JS}; }}"
        f" return {step_set_script(number)}; }})()"
    )


#: The steps are over: their entries leave the way back.
STEPS_DONE_SCRIPT: Final = (
    "(() => { const n = window.history.state?.qStyleStep || 0;"
    f" if (n) {{ window.history.go(-n); return; }} {step_set_script(0)}; }})()"
)

#: Closing takes the option's own step out of the history; one opened by its address (no step
#: of ours) only loses the parameter.
CLOSE_SCRIPT: Final = (
    "(() => { const u = new URL(window.location.href);"
    f" if (!u.searchParams.has('{STYLE_PARAM}')) return;"
    " if (window.history.state?.qStyleOption) { window.history.back(); return; }"
    f" u.searchParams.delete('{STYLE_PARAM}');"
    " window.history.replaceState(window.history.state, '', u.pathname + u.search); })()"
)
