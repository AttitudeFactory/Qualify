"""«¿Cómo se vería tu marca?» (m-25042557): what the owner sees of the proposed styles, every
text of the screen and its address. Pure: no database, no Reflex."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Final
from uuid import UUID

from qualify_api.creative.brand_style_rounds import (
    PROBLEM_CAP,
    PROBLEM_LOGO,
    PROBLEM_PHOTO,
    REQUESTED_N,
    StyleOptions,
    StyleProposal,
)
from qualify_api.creative.brand_style_samples import MISSING_LOGO, MISSING_PHOTO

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

ROUTE: Final = BRAND_STYLE_PATH
BRAND_ROUTE: Final = BRAND_KIT_PATH
HOME_ROUTE: Final = "/"
GALLERY_ROUTE: Final = "/catalog"
STYLE_PARAM: Final = "estilo"

# --- what the page is showing (`Screen.kind`) ------------------------------------------------
OWN: Final = "own"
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
#: The states whose button asks for a round.
CAN_ASK: Final = frozenset({START, FAILED, FAILED_LOGO, FAILED_PHOTO})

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
LOAD_FAILED: Final = "No pudimos cargar tus opciones. Inténtalo de nuevo."

WAIT_TITLE: Final = "Estamos preparando tus opciones"
#: PR 2 adds the card in Inicio, and with it «aquí y en Inicio».
WAIT_DETAIL: Final = "Tarda unos dos minutos. Puedes salir: las encuentras aquí y en Tu marca."
WAIT_LINE: Final = "Estamos preparando otras opciones. Tarda unos dos minutos."
WAIT_SLOW_TEXT: Final = "Está tardando más de lo normal. Puedes salir y volver después."
REFRESH: Final = "Actualizar"
ELSEWHERE: Final = "Seguir con otra cosa"
READY_ANNOUNCED: Final = "Tus opciones de estilo están listas."

IN_USE: Final = "En uso"
LIKED_TITLE: Final = "Las que te gustaron"
LIKE: Final = "Me gusta"
LIKE_FAILED: Final = "No pudimos guardar tu «Me gusta». Inténtalo de nuevo."
MORE_TITLE: Final = "¿Ninguna te convence?"
MORE_LABEL: Final = "Ver otras opciones"
NONE_LEFT_TEXT: Final = (
    "Ya viste todas las opciones. Elige la que más se acerque: puedes cambiarla cuando quieras."
)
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
#: PR 2 asks for the photo right here; until then the round only uses reviewed ones.
PHOTO_TITLE: Final = "Solo falta la foto de un producto"
PHOTO_TEXT: Final = (
    "Sube a tu Galería la foto de un producto y revisa cómo queda sin fondo. "
    "Después vuelve a Tu marca para ver tus opciones."
)
GO_TO_GALLERY: Final = "Ir a Galería"
START_TITLE: Final = "Ya tenemos lo que hace falta"
START_TEXT: Final = "Tarda unos dos minutos y no usa tus creaciones."
PREPARE: Final = "Preparar mis opciones"

OWN_TITLE: Final = "Tu marca ya tiene su estilo"
OWN_TEXT: Final = "Tus imágenes nuevas salen con él. No tienes que hacer nada."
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
    "quedan aquí; las demás dejan de verse."
)
ASK: Final = "Preparar otras"

DONE_TITLE: Final = "Listo, este es tu estilo"
DONE_TEXT: Final = "Tus imágenes nuevas saldrán con este estilo. Las que ya creaste no cambian."
CREATE: Final = "Crear publicación"
KEEP_CREATING: Final = "Seguir con tu publicación"

#: The card in «Tu marca»: kind -> (text, button, whether the button is soft).
CARDS: Final[Mapping[str, tuple[str, str, bool]]] = {
    NO_LOGO: ("Para mostrarte cómo se vería tu marca, falta tu logo.", UPLOAD_LOGO, False),
    NO_PHOTO: (
        "Solo falta una foto de un producto para mostrarte cómo se vería tu marca.",
        "Ver qué falta",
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


#: The drawings of an option: its field here -> the piece of the round's samples.
SAMPLES: Final[Mapping[str, str]] = {
    "hero": "product_hero",
    "alt": "product_alt",
    "story": "story",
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
class Screen:
    kind: str
    #: the newest round, then the ones the owner marked in earlier rounds
    options: list[OptionRow] = field(default_factory=list)
    liked: list[OptionRow] = field(default_factory=list)
    active_id: str = ""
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
    #: `newest_round` when this was read
    seen: str = ""


def newest_round(options: StyleOptions) -> str:
    """The brand's newest round that says something to the owner, or "" before the first."""
    for one in (options.preparing, options.failed):
        if one is not None:
            return str(one.id)
    return str(options.proposals[0].round_id) if options.proposals else ""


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
    link: Callable[[str], str],
) -> Screen:
    """What the page shows of a brand without a style of its own. `missing` counts only while
    there is nothing else to show; `link` gives a drawing its address."""
    since = options.preparing.created_at.timestamp() if options.preparing else 0.0
    seen = newest_round(options)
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
    liked = [p for p in options.proposals if p.round_id != newest and p.favorite]
    total = len(last) + len(liked)
    rows = [
        _row(p, number, total, active_id=active_id, link=link)
        for number, p in enumerate([*last, *liked], 1)
    ]
    footer = "" if since else PAUSED if stopped else MORE if options.rounds_left else NONE_LEFT
    return Screen(
        OPTIONS,
        options=rows[: len(last)],
        liked=rows[len(last) :],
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


# --- addresses -------------------------------------------------------------------------------


def return_path(params: Mapping[str, object]) -> str:
    """`?volver=`, already safe; never this page itself."""
    path = return_path_from_query(params)
    return "" if path.split("?", 1)[0].rstrip("/") == ROUTE else path


def back_label(return_to: str) -> str:
    """The way back says where it leads (N7)."""
    if return_to in ("", BRAND_ROUTE):
        return "Tu marca"
    return "Inicio" if return_to == HOME_ROUTE else return_label_for(return_to)


def keeps_creating(return_to: str) -> bool:
    """The owner came in the middle of a publication."""
    return return_to.split("?", 1)[0].rstrip("/") == CREATE_RETURN_PATH


def logo_href(return_to: str = "") -> str:
    """The logo's section of «Tu marca», with the way back here (and from here to where the
    owner came from)."""
    here = with_query(ROUTE, **{RETURN_PARAM: return_to})
    return with_query(BRAND_ROUTE, **{BRAND_SECTION_PARAM: "brandboard", RETURN_PARAM: here})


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


#: Closing takes the option's own step out of the history; one opened by its address (no step
#: of ours) only loses the parameter.
CLOSE_SCRIPT: Final = (
    "(() => { const u = new URL(window.location.href);"
    f" if (!u.searchParams.has('{STYLE_PARAM}')) return;"
    " if (window.history.state?.qStyleOption) { window.history.back(); return; }"
    f" u.searchParams.delete('{STYLE_PARAM}');"
    " window.history.replaceState(window.history.state, '', u.pathname + u.search); })()"
)
