"""View-models for the Planificador (QUA-108) — pure, no Reflex, no database.

Everything here is serialized to the browser, so it is a whitelist of display fields: ids
as strings, labels pre-formatted server-side, tones by name. The week-building logic
(hour rows, today, list grouping, labels) lives here as plain functions so it is
unit-testable without the Reflex runtime.

## Two views of the same week (concept reviewed against Buffer, Later and TRYHOLO.ai —
## concept only, no code or design copied)

- **Calendario**: seven day columns crossed with a real time axis, one row per hour of
  the day (24, 12-hour labels "9 a. m." / "3 p. m."), opened scrolled to the start of
  the working day. A compact chip sits in the row of its hour; several chips in the
  same hour stack in that cell, in time order. No absolute positioning by minute:
  Reflex has no primitive for it and a business plans a handful of posts a week, so
  hour granularity is what the operator reads anyway.
- **Lista**: the same events grouped by day ("Hoy, 25 de septiembre"), time on the left,
  wide cards — the view for reading the plan rather than seeing its shape.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, available_timezones

from qualify_api.planner.publishable import (
    REASON_TEXT,
    UnpublishableReason,
    destination_options,
    format_video_duration,
    story_video_too_long,
    video_seconds_of,
)
from qualify_api.planner.recurrence import (
    SERIES_CAP,
    InvalidRecurrence,
    weekly_days,
    weekly_days_on,
)

from .brand_answers_vm import lowercase_without_accents
from .creative_vm import (
    CONTENT_TYPE_LABELS,
    FINAL_PREPARING_LABEL,
    KIND_LABELS,
    OWN_MEDIA_KIND,
    REVIEW_PORT_LABELS,
    VIEW_ONLY_NOTE,
    data_template_label,
    is_view_only_upload,
)

VIEW_CALENDAR = "calendar"
VIEW_LIST = "list"

# m-24842987 (PUBLICAR-6, N7): the week and the view travel in the address, so every
# ficha opened from Tu semana can say «‹ Tu semana» and bring the owner back to the same
# week, in the same view — after a reload or from another screen too.
# `/planner?semana=2026-10-19&vista=lista`; a ficha gets `?desde=semana&semana=…&vista=…`.
URL_WEEK = "semana"
URL_VIEW = "vista"
URL_FROM = "desde"
FROM_WEEK = "semana"
PLANNER_PATH = "/planner"
BACK_TO_WEEK = "Tu semana"  # shown after a «‹» glyph — «‹ Tu semana» (N7)
# m-24854881: a ficha not opened from Tu semana goes back to the list it belongs to.
BACK_TO_DRAFTS = "Por aprobar"  # «‹ Por aprobar»
SEE_PIECE = "Ver publicación"  # the panel's way to the publication's own page
# m-24986801 (N7): a ficha or Tu semana opened from «Aprobados» goes back there.
FROM_APPROVED = "aprobados"
BACK_TO_APPROVED = "Aprobados"  # «‹ Aprobados»
_VIEW_TO_URL = {VIEW_LIST: "lista", VIEW_CALENDAR: "calendario"}
_URL_TO_VIEW = {v: k for k, v in _VIEW_TO_URL.items()}


def parse_week_param(value: object) -> str:
    """`?semana=` → the Monday (ISO) of the week that date falls in; "" for junk."""
    try:
        day = date.fromisoformat(str(value or "").strip())
    except ValueError:
        return ""
    return (day - timedelta(days=day.weekday())).isoformat()


def parse_view_param(value: object) -> str:
    """`?vista=` → VIEW_LIST / VIEW_CALENDAR; "" when absent or unknown."""
    return _URL_TO_VIEW.get(str(value or "").strip().lower(), "")


def _week_query(monday_iso: str, view_mode: str) -> list[tuple[str, str]]:
    parts: list[tuple[str, str]] = []
    monday = parse_week_param(monday_iso)
    if monday:
        parts.append((URL_WEEK, monday))
    if view_mode in _VIEW_TO_URL:
        parts.append((URL_VIEW, _VIEW_TO_URL[view_mode]))
    return parts


def week_href(monday_iso: str, view_mode: str) -> str:
    """The address of Tu semana on that week and view («‹ Tu semana»'s target)."""
    query = "&".join(f"{k}={v}" for k, v in _week_query(monday_iso, view_mode))
    return f"{PLANNER_PATH}?{query}" if query else PLANNER_PATH


def week_return_query(monday_iso: str, view_mode: str) -> str:
    """`?desde=semana&semana=…&vista=…` — appended to a ficha's address by Tu semana."""
    parts = [(URL_FROM, FROM_WEEK), *_week_query(monday_iso, view_mode)]
    return "?" + "&".join(f"{k}={v}" for k, v in parts)


def from_week_href(href: str, monday_iso: str, view_mode: str) -> str:
    """A ficha's address when opened from Tu semana: it carries where to come back to."""
    if not href:
        return ""
    query = week_return_query(monday_iso, view_mode)
    return href + ("&" + query[1:] if "?" in href else query)


def back_to_week_href(params: Mapping[str, object]) -> str:
    """On a ficha: «‹ Tu semana»'s target when it was opened from Tu semana, else ""."""
    if str(params.get(URL_FROM, "") or "") != FROM_WEEK:
        return ""
    return week_href(
        parse_week_param(params.get(URL_WEEK, "")), parse_view_param(params.get(URL_VIEW, ""))
    )


# QUA-118 v2 (founder review, 2026-10-06): the assign flow plans SEVERAL POSTs at once —
# a story at 2 a. m., a carousel at 10 a. m. and a reel at 11 a. m. are one plan. Three
# steps, each named by an icon and a word, never a number: pick the content from a grid,
# set each piece's date, time, accounts and tags, then confirm over a phone-shaped
# preview of every piece (edit or drop any of them there) with the plan's goals. The
# reschedule flow walks the same steps with one piece, already chosen.
# m-24842985 (PUBLICAR-3, N6): the second step asks one question — «¿Cuándo sale?» — with
# only the day and the hour (or «Ahora»); everything else sits behind «Más opciones».
ASSIGN_STEPS: tuple[str, ...] = ("Contenido", "Cuándo sale", "Confirmar")
ASSIGN_STEP_ICONS: tuple[str, ...] = ("layout-grid", "calendar-clock", "circle-check")
STEP_POST, STEP_WHEN, STEP_PREVIEW = range(3)
STEP_LAST = STEP_PREVIEW

REPEAT_BY_COUNT = "count"
REPEAT_BY_UNTIL = "until"
DEFAULT_WEEKS = 4  # how long a new weekly series lasts

# The recurrence refusals, in the operator's words (`recurrence.InvalidRecurrence.code`).
SERIES_MESSAGES: dict[str, str] = {
    "end_required": (
        "Indica cuándo termina la serie: una fecha de fin o un número de ocurrencias "
        "(solo una de las dos)."
    ),
    "count_too_small": "La serie necesita al menos una ocurrencia.",
    "too_many": f"El máximo es {SERIES_CAP} fechas. Quita días o semanas.",
    "until_before_first": "La fecha de fin de la serie es anterior a la primera publicación.",
    "days_required": "Elige al menos un día de la semana.",
}
# The weekday picker of a weekly series, Monday first (`date.weekday()` order).
WEEKDAY_INITIALS: tuple[str, ...] = ("L", "M", "X", "J", "V", "S", "D")
WEEKDAY_NAMES: tuple[str, ...] = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)
SERIES_UNKNOWN_MESSAGE = "La serie no es válida. Revisa cómo termina."

# Hour rows of the calendar view: one per hour of the day, 00 → 23. The calendar opens
# scrolled to OPENING_HOUR so the working day is what the operator sees first.
HOUR_ROW_KEYS: tuple[int, ...] = tuple(range(24))
OPENING_HOUR = 7

_WEEKDAYS = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")
_WEEKDAYS_LONG = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
_MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
_MONTHS_LONG = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

# MP-11: what a template output's chip says about its planning state, by event status.
OUTPUT_UNSCHEDULED = "sin programar"
OUTPUT_NOT_PUBLISHABLE = "no publicable"
_OUTPUT_STATE: dict[str, tuple[str, str]] = {
    "publishing": ("publicando", "info"),
    "published": ("publicada", "ok"),
}
#: m-24842983: the chip's short word for a template output — the owner's words, never
#: «Feed» (the long name, «Reel (video corto) 9:16», is `REVIEW_PORT_LABELS`).
_OUTPUT_WORDS: dict[str, str] = {"reel": "Reel", "feed": "Publicación", "story": "Historia"}


def output_label(port: str | None) -> str:
    """The word a card or chip prints for a template output ("Reel" / "Feed" /
    "Historia"); "" for a whole-POST event."""
    if not port:
        return ""
    return _OUTPUT_WORDS.get(port, port.title())


def output_long_label(port: str) -> str:
    """The output's full name for the «Salida» control ("Reel 9:16")."""
    return REVIEW_PORT_LABELS.get(port, port.title())


# (long label, short label for the compact calendar card, tone). This is the POST's
# approval — a different axis from the event's state below, so it never reuses one of
# the five state words ("pending" reads «En revisión», not «Pendiente»).
_APPROVAL_LABEL: dict[str, tuple[str, str, str]] = {
    "approved": ("Aprobado", "Aprobado", "ok"),
    "pending": ("En revisión", "En revisión", "warn"),
    "rejected": ("Rechazado", "Rechazado", "error"),
    "not_ready": ("En producción", "En producción", "neutral"),
}
_MISSING_POST = ("Publicación no disponible", "No disponible", "error")

# QUA-118 A1 — the five visible states of a calendar event, and the only five words the
# UI ever prints for one: Programado · Pendiente · Publicado · Vencido · Fallido. They are
# derived from what already exists (`EventStatus`, `rules.is_expired_scheduled`, the
# POST's approval); nothing new is persisted. Two persisted statuses have no word of
# their own on purpose: `publishing` is a transient of seconds and reads «Programado»
# while the attempt runs. `cancelled` is not one of the five: «Cancelar publicación»
# removes the event from the calendar (`PlannerService.cancel_and_delete`), but changing
# the words on an image cancels the date and keeps it (`text_edit`), so it needs a word.
CANCELLED_LABEL = ("Fecha cancelada", "neutral")
#: m-25384385: «Aprobar» refused and the panel read again has no «Aprobar», for that reason
DATE_CANCELLED_BY_TEXT_EDIT = (
    "Cambiaste los textos y esta fecha se canceló. "
    "Abre la publicación y apruébala: si la hora no pasó, la fecha vuelve."
)
_STATUS_LABEL: dict[str, tuple[str, str]] = {
    "scheduled": ("Programado", "info"),
    "publishing": ("Programado", "info"),
    "published": ("Publicado", "ok"),
    "failed": ("Fallido", "error"),
    "cancelled": CANCELLED_LABEL,
}
# A scheduled event whose POST is no longer approved (edited after approval — the only
# way there since D1): it must go through review again before the worker will take it.
PENDING_LABEL = ("Pendiente", "warn")
# QUA-115: a scheduled event past its 24 h execution window, approved or not. The worker
# will not touch it; only "Reprogramar" brings it back. Takes precedence over PENDING.
EXPIRED_LABEL = ("Vencido", "warn")
EXPIRED_NOTE = "Pasaron más de 24 h de la hora programada. Reprográmalo para volver a publicarlo."

# The POST category vocabulary is QUA-109's. These labels cover what the temporary
# adapter returns plus the categories QUA-109 is expected to introduce.
_CATEGORY_LABEL: dict[str, str] = {
    "feed": "Publicación",
    "gallery": "Carrusel",
    "galeria": "Carrusel",  # `PostCategory.GALERIA` (QUA-109)
    "carousel": "Carrusel",
    "story": "Historia",
    "reel": "Reel",
    "tiktok_video": "Video TikTok",
}


def hour_row_for(hour: int) -> int:
    """The calendar row an event at local `hour` sits in."""
    return hour


def _meridiem(hour: int) -> tuple[int, str]:
    return (hour % 12 or 12), ("a. m." if hour < 12 else "p. m.")


def hour_row_label(hour: int) -> str:
    """12-hour label for a calendar row: "12 a. m.", "9 a. m.", "12 p. m.", "3 p. m."."""
    h, suffix = _meridiem(hour)
    return f"{h} {suffix}"


def time_label_12h(moment: datetime) -> str:
    """12-hour clock time for a card: "9:20 a. m.", "3:50 p. m."."""
    h, suffix = _meridiem(moment.hour)
    return f"{h}:{moment.minute:02d} {suffix}"


def approval_label(approval: str | None) -> tuple[str, str]:
    long_label, _short, tone = _approval(approval)
    return long_label, tone


def approval_short(approval: str | None) -> str:
    return _approval(approval)[1]


def _approval(approval: str | None) -> tuple[str, str, str]:
    if approval is None:
        return _MISSING_POST
    return _APPROVAL_LABEL.get(approval, ("Aprobación desconocida", "Desconocida", "neutral"))


# "Approved" is a human decision; "ready" is `publishable.evaluate` (via
# `PostSummary.is_publishable`) — the same verdict QUA-111's executor applies. An approved
# POST shows which of the two it is, so "Aprobado + Programado" never promises a publish
# the worker will refuse.
READY_TO_PUBLISH = ("Listo para publicar", "Listo", "ok")
APPROVED_NOT_READY = ("Aprobado, pero no listo para publicar", "No listo", "warn")


@dataclass(frozen=True)
class Readiness:
    label: str
    short: str
    tone: str
    note: str  # the evaluator's reason when the POST cannot be published; "" otherwise


def readiness(approval: str | None, *, is_publishable: bool, reason: str) -> Readiness:
    """What the calendar says about a POST's approval AND publishability. Only reads the
    verdict the reader already computed — it decides nothing itself."""
    if approval == "approved":
        label, short, tone = READY_TO_PUBLISH if is_publishable else APPROVED_NOT_READY
    else:
        label, short, tone = _approval(approval)
    note = "" if is_publishable or approval is None else reason
    return Readiness(label, short, tone, note)


def pending_card_note(note: str) -> str:
    """A «Por aprobar» card's notice (m-25418624): every reason but «not approved», which
    the screen's name already says."""
    return "" if note == REASON_TEXT[UnpublishableReason.NOT_APPROVED] else note


@dataclass(frozen=True)
class EventActions:
    """What the event dialog (and the card menu) may offer — one rule for both.

    The POST's own state decides with the event's: rejecting is the creative FSM's
    `generated → rejected` edge, so it is offered only for a POST in review; a REJECTED
    POST has nothing to move or cancel, only "Quitar del calendario" (its unpublished
    events are removed; the service re-checks the rejection). Every action is enforced
    again server-side — this only decides what is shown."""

    can_modify: bool  # Reprogramar / Cancelar publicación
    can_reject_post: bool  # "Rechazar POST"
    can_remove_rejected: bool  # "Quitar del calendario" for a rejected POST


def event_actions(*, status: str, approval: str | None, lifecycle: str | None) -> EventActions:
    rejected = approval == "rejected"
    return EventActions(
        can_modify=status == "scheduled" and not rejected,
        can_reject_post=status == "scheduled" and lifecycle == "generated",
        can_remove_rejected=rejected and status in ("scheduled", "cancelled"),
    )


def status_label(status: str, *, pending: bool = False, expired: bool = False) -> tuple[str, str]:
    """One of the five visible states (QUA-118 A1). `pending` = a scheduled event whose
    POST is not approved; `expired` = past the execution window (QUA-115) — expiry wins,
    whatever the POST says, because rescheduling is the only way forward."""
    if expired:
        return EXPIRED_LABEL
    if pending:
        return PENDING_LABEL
    return _STATUS_LABEL.get(status, (status, "neutral"))


def is_pending(status: str, approval: str | None) -> bool:
    """The «Pendiente» rule, shared by the card and the detail dialog: a `scheduled` event
    of a POST that exists and is not approved."""
    return status == "scheduled" and approval is not None and approval != "approved"


#: m-25019217: `galeria` (`PostCategory.GALERIA`) is ONE feed image or a carousel — the
#: category alone cannot say which; the number of files can.
_SINGLE_GALERIA_LABEL = "Publicación"


def category_label(category: str | None, item_count: int = 0) -> str:
    """The category's word. With `item_count` (the POST's files), a `galeria` POST with
    ONE file reads «Publicación» — only 2+ files are a «Carrusel»; 0 = unknown."""
    if not category:
        return "Sin categoría"
    if category == "galeria" and item_count == 1:
        return _SINGLE_GALERIA_LABEL
    return _CATEGORY_LABEL.get(category, category.replace("_", " ").capitalize())


def content_type_label(content_type: str | None) -> str:
    """The content type in the owner's words (`creative_vm.CONTENT_TYPE_LABELS`); "" for
    none or one without a Spanish word — never the raw value («product»)."""
    value = content_type or ""
    if value.startswith("data_template."):  # `planner_provider._about`
        return data_template_label(value.removeprefix("data_template."))
    return CONTENT_TYPE_LABELS.get(value, "")


def week_label(monday: date) -> str:
    sunday = monday + timedelta(days=6)
    if monday.month == sunday.month:
        return f"{monday.day} – {sunday.day} {_MONTHS[sunday.month - 1]} {sunday.year}"
    if monday.year == sunday.year:
        return (
            f"{monday.day} {_MONTHS[monday.month - 1]} – "
            f"{sunday.day} {_MONTHS[sunday.month - 1]} {sunday.year}"
        )
    return (
        f"{monday.day} {_MONTHS[monday.month - 1]} {monday.year} – "
        f"{sunday.day} {_MONTHS[sunday.month - 1]} {sunday.year}"
    )


def month_label(monday: date) -> str:
    """The toolbar's heading for a week: "Septiembre de 2026", or "Septiembre – octubre
    de 2026" / "Diciembre de 2026 – enero de 2027" when the week spans two months."""
    sunday = monday + timedelta(days=6)
    first = _MONTHS_LONG[monday.month - 1]
    last = _MONTHS_LONG[sunday.month - 1]
    if monday.month == sunday.month:
        return f"{first.capitalize()} de {sunday.year}"
    if monday.year == sunday.year:
        return f"{first.capitalize()} – {last} de {sunday.year}"
    return f"{first.capitalize()} de {monday.year} – {last} de {sunday.year}"


def date_label(day: date) -> str:
    return f"{_WEEKDAYS[day.weekday()]} {day.day} {_MONTHS[day.month - 1]}"


def day_title(day: date, today: date) -> str:
    """The list view's day heading: "Hoy, 25 de septiembre", "Mañana, …", "Sábado 27 de …"."""
    rest = f"{day.day} de {_MONTHS_LONG[day.month - 1]}"
    if day == today:
        return f"Hoy, {rest}"
    if day == today + timedelta(days=1):
        return f"Mañana, {rest}"
    if day == today - timedelta(days=1):
        return f"Ayer, {rest}"
    return f"{_WEEKDAYS_LONG[day.weekday()]} {rest}"


# ---------------------------------------------------------------------------
# An empty week (m-24842982, audit m4 H2): on a phone the «Por programar» panel is not
# on screen, so the empty week itself says how many approved publications are waiting
# and offers the one button that plans them all.

EMPTY_WEEK_TITLE = "Tu semana está libre"
#: The week is not free, the filters hide it: never say «libre» here.
FILTERED_WEEK_TITLE = "Nada con esos filtros esta semana"
FILTERED_WEEK_BODY = "Quita los filtros para ver todo lo que tienes programado."
NO_APPROVED_BODY = "Todavía no tienes publicaciones aprobadas."
# m-25398265: some are approved, and none waits for its first date; the second when one of
# them can be repeated.
ALL_DATED_BODY = "No tienes publicaciones por programar."
ALL_DATED_REPEAT_BODY = (
    ALL_DATED_BODY + " Para repetir una, toca «Programar publicación» y elígela."
)
CREATE_ACTION = "Crear una publicación"
BLOCKED_ONE_BODY = (
    "Tienes una publicación aprobada que no se puede programar. Mira el motivo en «Por programar»."
)
BLOCKED_MANY_BODY = (
    "Tienes publicaciones aprobadas que no se pueden programar. Mira el motivo en «Por programar»."
)
CANCEL_QUESTION = "¿Cancelar esta publicación? Sale del calendario en esta fecha, pero no se borra."


@dataclass(frozen=True)
class WaitingCopy:
    """What the empty week says for `count` approved publications without a date."""

    body: str
    action: str


def waiting_copy(
    count: int, *, blocked: int = 0, has_approved: bool = False, can_repeat: bool = False
) -> WaitingCopy:
    """«Tienes 3 publicaciones aprobadas esperando día y hora.» + «Programar mis 3
    publicaciones»; one reads in the singular; none sends to «Crear una publicación»,
    without denying the approved ones that already have their date (`has_approved`), and
    says how to repeat one when there is one to repeat (`can_repeat`). With none to
    schedule but `blocked` approved ones in the panel, it sends there for the reason."""
    if count <= 0:
        body = NO_APPROVED_BODY
        if can_repeat:
            body = ALL_DATED_REPEAT_BODY
        elif has_approved:
            body = ALL_DATED_BODY
        if blocked > 0:
            body = BLOCKED_ONE_BODY if blocked == 1 else BLOCKED_MANY_BODY
        return WaitingCopy(body=body, action=CREATE_ACTION)
    if count == 1:
        return WaitingCopy(
            body="Tienes 1 publicación aprobada esperando día y hora.",
            action="Programar mi publicación",
        )
    return WaitingCopy(
        body=f"Tienes {count} publicaciones aprobadas esperando día y hora.",
        action=f"Programar mis {count} publicaciones",
    )


# ---------------------------------------------------------------------------
# Timezones — the Planificador's view zone picker


# Palette keys a planning tag may use (migration 0025). They are Radix scale names.
TAG_COLORS: tuple[str, ...] = ("teal", "blue", "violet", "pink", "amber", "green", "orange", "gray")

# The Spanish city name of every zone the picker offers (m-25434926): the zone.tab
# zones of the countries in `_COUNTRY_ES`, plus UTC. Reviewed by eye, all of them.
_TZ_CITY_ES: dict[str, str] = {
    # AR
    "America/Argentina/Buenos_Aires": "Buenos Aires",
    "America/Argentina/Cordoba": "Córdoba",
    "America/Argentina/Salta": "Salta",
    "America/Argentina/Jujuy": "Jujuy",
    "America/Argentina/Tucuman": "Tucumán",
    "America/Argentina/Catamarca": "Catamarca",
    "America/Argentina/La_Rioja": "La Rioja",
    "America/Argentina/San_Juan": "San Juan",
    "America/Argentina/Mendoza": "Mendoza",
    "America/Argentina/San_Luis": "San Luis",
    "America/Argentina/Rio_Gallegos": "Río Gallegos",
    "America/Argentina/Ushuaia": "Ushuaia",
    # AW
    "America/Aruba": "Oranjestad",
    # BE
    "Europe/Brussels": "Bruselas",
    # BO
    "America/La_Paz": "La Paz",
    # BQ
    "America/Kralendijk": "Kralendijk",
    # BR
    "America/Noronha": "Fernando de Noronha",
    "America/Belem": "Belém",
    "America/Fortaleza": "Fortaleza",
    "America/Recife": "Recife",
    "America/Araguaina": "Araguaína",
    "America/Maceio": "Maceió",
    "America/Bahia": "Salvador de Bahía",
    "America/Sao_Paulo": "São Paulo",
    "America/Campo_Grande": "Campo Grande",
    "America/Cuiaba": "Cuiabá",
    "America/Santarem": "Santarém",
    "America/Porto_Velho": "Porto Velho",
    "America/Boa_Vista": "Boa Vista",
    "America/Manaus": "Manaos",
    "America/Eirunepe": "Eirunepé",
    "America/Rio_Branco": "Río Branco",
    # CA
    "America/St_Johns": "San Juan de Terranova",
    "America/Halifax": "Halifax",
    "America/Glace_Bay": "Glace Bay",
    "America/Moncton": "Moncton",
    "America/Goose_Bay": "Goose Bay",
    "America/Blanc-Sablon": "Blanc-Sablon",
    "America/Toronto": "Toronto",
    "America/Iqaluit": "Iqaluit",
    "America/Atikokan": "Atikokan",
    "America/Winnipeg": "Winnipeg",
    "America/Resolute": "Resolute",
    "America/Rankin_Inlet": "Rankin Inlet",
    "America/Regina": "Regina",
    "America/Swift_Current": "Swift Current",
    "America/Edmonton": "Edmonton",
    "America/Cambridge_Bay": "Cambridge Bay",
    "America/Inuvik": "Inuvik",
    "America/Vancouver": "Vancouver",
    "America/Creston": "Creston",
    "America/Dawson_Creek": "Dawson Creek",
    "America/Fort_Nelson": "Fort Nelson",
    "America/Whitehorse": "Whitehorse",
    "America/Dawson": "Dawson",
    # CH
    "Europe/Zurich": "Zúrich",
    # CL
    "America/Santiago": "Santiago de Chile",
    "America/Coyhaique": "Coyhaique",
    "America/Punta_Arenas": "Punta Arenas",
    "Pacific/Easter": "Isla de Pascua",
    # CO
    "America/Bogota": "Bogotá",
    # CR
    "America/Costa_Rica": "San José",
    # CU
    "America/Havana": "La Habana",
    # CW
    "America/Curacao": "Willemstad",
    # DE
    "Europe/Berlin": "Berlín",
    "Europe/Busingen": "Büsingen",
    # DO
    "America/Santo_Domingo": "Santo Domingo",
    # EC
    "America/Guayaquil": "Guayaquil",
    "Pacific/Galapagos": "Galápagos",
    # ES
    "Europe/Madrid": "Madrid",
    "Africa/Ceuta": "Ceuta",
    "Atlantic/Canary": "Canarias",
    # FR
    "Europe/Paris": "París",
    # GB
    "Europe/London": "Londres",
    # GT
    "America/Guatemala": "Ciudad de Guatemala",
    # HN
    "America/Tegucigalpa": "Tegucigalpa",
    # IT
    "Europe/Rome": "Roma",
    # MX
    "America/Mexico_City": "Ciudad de México",
    "America/Cancun": "Cancún",
    "America/Merida": "Mérida",
    "America/Monterrey": "Monterrey",
    "America/Matamoros": "Matamoros",
    "America/Chihuahua": "Chihuahua",
    "America/Ciudad_Juarez": "Ciudad Juárez",
    "America/Ojinaga": "Ojinaga",
    "America/Mazatlan": "Mazatlán",
    "America/Bahia_Banderas": "Bahía de Banderas",
    "America/Hermosillo": "Hermosillo",
    "America/Tijuana": "Tijuana",
    # NI
    "America/Managua": "Managua",
    # NL
    "Europe/Amsterdam": "Ámsterdam",
    # PA
    "America/Panama": "Panamá",
    # PE
    "America/Lima": "Lima",
    # PR
    "America/Puerto_Rico": "San Juan, Puerto Rico",
    # PT
    "Europe/Lisbon": "Lisboa",
    "Atlantic/Madeira": "Madeira",
    "Atlantic/Azores": "Azores",
    # PY
    "America/Asuncion": "Asunción",
    # SV
    "America/El_Salvador": "San Salvador",
    # TT
    "America/Port_of_Spain": "Puerto España",
    # US
    "America/New_York": "Nueva York",
    "America/Detroit": "Detroit",
    "America/Kentucky/Louisville": "Louisville",
    "America/Kentucky/Monticello": "Monticello, Kentucky",
    "America/Indiana/Indianapolis": "Indianápolis",
    "America/Indiana/Vincennes": "Vincennes, Indiana",
    "America/Indiana/Winamac": "Winamac, Indiana",
    "America/Indiana/Marengo": "Marengo, Indiana",
    "America/Indiana/Petersburg": "Petersburg, Indiana",
    "America/Indiana/Vevay": "Vevay, Indiana",
    "America/Chicago": "Chicago",
    "America/Indiana/Tell_City": "Tell City, Indiana",
    "America/Indiana/Knox": "Knox, Indiana",
    "America/Menominee": "Menominee",
    "America/North_Dakota/Center": "Center, Dakota del Norte",
    "America/North_Dakota/New_Salem": "New Salem, Dakota del Norte",
    "America/North_Dakota/Beulah": "Beulah, Dakota del Norte",
    "America/Denver": "Denver",
    "America/Boise": "Boise",
    "America/Phoenix": "Phoenix",
    "America/Los_Angeles": "Los Ángeles",
    "America/Anchorage": "Anchorage",
    "America/Juneau": "Juneau",
    "America/Sitka": "Sitka",
    "America/Metlakatla": "Metlakatla",
    "America/Yakutat": "Yakutat",
    "America/Nome": "Nome",
    "America/Adak": "Adak",
    "Pacific/Honolulu": "Honolulu",
    # UY
    "America/Montevideo": "Montevideo",
    # VE
    "America/Caracas": "Caracas",
    "UTC": "UTC",
}


# Old names (tz database links) a session or a business may still have saved, by the
# zone they stand for. They are not offered; they read as that zone.
_TZ_LINKS: dict[str, str] = {
    "America/Argentina/Buenos_Aires": "America/Buenos_Aires",
    "America/Argentina/Catamarca": "America/Catamarca America/Argentina/ComodRivadavia",
    "America/Argentina/Cordoba": "America/Cordoba America/Rosario",
    "America/Argentina/Jujuy": "America/Jujuy",
    "America/Argentina/Mendoza": "America/Mendoza",
    "America/Indiana/Indianapolis": "America/Indianapolis America/Fort_Wayne US/East-Indiana",
    "America/Indiana/Knox": "America/Knox_IN US/Indiana-Starke",
    "America/Kentucky/Louisville": "America/Louisville",
    "America/New_York": "US/Eastern",
    "America/Detroit": "US/Michigan",
    "America/Chicago": "US/Central",
    "America/Denver": "America/Shiprock US/Mountain Navajo",
    "America/Phoenix": "US/Arizona",
    "America/Los_Angeles": "US/Pacific",
    "America/Anchorage": "US/Alaska",
    "America/Adak": "America/Atka US/Aleutian",
    "Pacific/Honolulu": "Pacific/Johnston US/Hawaii",
    "America/Toronto": "America/Montreal America/Nipigon America/Thunder_Bay Canada/Eastern",
    "America/Winnipeg": "America/Rainy_River Canada/Central",
    "America/Edmonton": "America/Yellowknife Canada/Mountain",
    "America/Iqaluit": "America/Pangnirtung",
    "America/Halifax": "Canada/Atlantic",
    "America/St_Johns": "Canada/Newfoundland",
    "America/Vancouver": "Canada/Pacific",
    "America/Regina": "Canada/Saskatchewan",
    "America/Whitehorse": "Canada/Yukon",
    "America/Tijuana": "America/Ensenada America/Santa_Isabel Mexico/BajaNorte",
    "America/Mazatlan": "Mexico/BajaSur",
    "America/Mexico_City": "Mexico/General",
    "America/Rio_Branco": "America/Porto_Acre Brazil/Acre",
    "America/Sao_Paulo": "Brazil/East",
    "America/Manaus": "Brazil/West",
    "America/Noronha": "Brazil/DeNoronha",
    "America/Santiago": "Chile/Continental",
    "Pacific/Easter": "Chile/EasterIsland",
    "America/Havana": "Cuba",
    "Europe/London": "Europe/Belfast GB",
    "Europe/Lisbon": "Portugal",
    "UTC": "Etc/UTC Etc/UCT Etc/Universal Etc/Zulu UCT Universal Zulu",
}
_TZ_ALIASES: dict[str, str] = {
    old: zone for zone, links in _TZ_LINKS.items() for old in links.split()
}


# The countries whose zones the picker offers, by ISO code.
_COUNTRY_ES: dict[str, str] = {
    "AR": "Argentina",
    "AW": "Aruba",
    "BE": "Bélgica",
    "BO": "Bolivia",
    "BQ": "Caribe Neerlandés",
    "BR": "Brasil",
    "CA": "Canadá",
    "CH": "Suiza",
    "CL": "Chile",
    "CO": "Colombia",
    "CR": "Costa Rica",
    "CU": "Cuba",
    "CW": "Curazao",
    "DE": "Alemania",
    "DO": "República Dominicana",
    "EC": "Ecuador",
    "ES": "España",
    "FR": "Francia",
    "GB": "Reino Unido",
    "GT": "Guatemala",
    "HN": "Honduras",
    "IT": "Italia",
    "MX": "México",
    "NI": "Nicaragua",
    "NL": "Países Bajos",
    "PA": "Panamá",
    "PE": "Perú",
    "PR": "Puerto Rico",
    "PT": "Portugal",
    "PY": "Paraguay",
    "SV": "El Salvador",
    "TT": "Trinidad y Tobago",
    "US": "Estados Unidos",
    "UY": "Uruguay",
    "VE": "Venezuela",
}


def _tz_table(name: str) -> str:
    """Read a table shipped with the tz database: the `tzdata` package (always present on
    Windows, where zoneinfo needs it), else the system database. "" if neither has it."""
    try:
        return resources.files("tzdata.zoneinfo").joinpath(name).read_text(encoding="utf-8")
    except (ModuleNotFoundError, FileNotFoundError, OSError):
        system = Path("/usr/share/zoneinfo") / name
        return system.read_text(encoding="utf-8") if system.exists() else ""


@lru_cache(maxsize=1)
def zone_countries() -> dict[str, str]:
    """IANA zone → Spanish country name, for the zone.tab zones of `_COUNTRY_ES`."""
    zones: dict[str, str] = {}
    for line in _tz_table("zone.tab").splitlines():
        if line and not line.startswith("#"):
            parts = line.split("\t")
            if len(parts) >= 3 and parts[0] in _COUNTRY_ES:
                zones[parts[2].strip()] = _COUNTRY_ES[parts[0]]
    return zones


#: m-24842984: the first sentence of a publication in review, always true on its own.
REVIEW_NOTHING_WITHOUT_YOU = "Nada sale sin tu aprobación."
#: the panel's «Aprobar» failure callout, brought into sight (m-25384385)
REVIEW_ERROR_ID = "q-planner-review-error"
#: m-24842984: left on the panel when «Aprobar» finds no version that passes the brand
#: rules (or a price the catalog does not have) — where to fix it, with a link there.
REVIEW_EDIT_NOTE = "Ninguna versión cumple las reglas de tu marca. Ábrela y edítala."
REVIEW_EDIT_LINK = "Ver publicación ›"

# What the Planificador tells the operator about automatic publication (QUA-111).
AUTO_PUBLISH_ACTIVE = "active"  # the worker runs for this tenant and it has an account
AUTO_PUBLISH_NO_CONNECTION = "no_connection"  # worker fine; the tenant has no active account
AUTO_PUBLISH_UNAVAILABLE = "unavailable"  # the worker is not running (or excludes the tenant)


def auto_publish_state(*, worker_covers_tenant: bool, has_active_connection: bool) -> str:
    """The service's availability comes first: with no worker, connecting an account
    would not help, so that is not what the operator is told to do."""
    if not worker_covers_tenant:
        return AUTO_PUBLISH_UNAVAILABLE
    return AUTO_PUBLISH_ACTIVE if has_active_connection else AUTO_PUBLISH_NO_CONNECTION


def canonical_tz(name: str) -> str:
    """The zone an old name stands for («America/Buenos_Aires»); any other, itself."""
    return _TZ_ALIASES.get(name, name)


def same_zone(a: str, b: str) -> bool:
    """Do both names stand for one zone?"""
    return canonical_tz(a) == canonical_tz(b)


def tz_city(name: str) -> str:
    """The Spanish city name of a zone, "" when there is none."""
    zone = canonical_tz(name)
    city = _TZ_CITY_ES.get(zone, "")
    if not city and zone in zone_countries():  # a zone newer than the list above
        city = zone.rsplit("/", 1)[-1].replace("_", " ")
    return city


def tz_offset(name: str, at: datetime) -> int:
    """UTC offset of zone `name` at instant `at`, in minutes."""
    # a server's tz database may lack the old names: ask for the zone they point at
    offset = at.astimezone(ZoneInfo(canonical_tz(name))).utcoffset()
    return int(offset.total_seconds() // 60) if offset is not None else 0


def tz_offset_label(minutes: int) -> str:
    sign = "-" if minutes < 0 else "+"
    hours, mins = divmod(abs(minutes), 60)
    return f"GMT{sign}{hours}:{mins:02d}"


@dataclass(frozen=True)
class TzOptionVM:
    value: str  # IANA name
    city: str
    country: str  # "" for UTC and a few oceanic zones
    offset_label: str  # "GMT-5:00"
    search: str  # lowercase, unaccented haystack for the picker's filter


def tz_option(name: str, at: datetime) -> TzOptionVM:
    country = zone_countries().get(canonical_tz(name), "")
    label = tz_offset_label(tz_offset(name, at))
    city = tz_city(name) or label  # never the database's English name
    if country and city.endswith(f", {country}"):
        country = ""  # the city already says it: «San Juan, Puerto Rico»
    return TzOptionVM(
        value=name,
        city=city,
        country=country,
        offset_label=label,
        search=lowercase_without_accents(f"{city} {country} {name} {label}"),
    )


def timezone_options(at: datetime) -> list[TzOptionVM]:
    """The zones of the countries we name in Spanish, plus UTC, west to east, then by city.
    Without the tz tables, the zones of `_TZ_CITY_ES`."""
    offered = zone_countries() or _TZ_CITY_ES
    names = set(offered) & available_timezones() | {"UTC"}
    return sorted(
        (tz_option(n, at) for n in names),
        key=lambda o: (tz_offset(o.value, at), o.city),
    )


# ---------------------------------------------------------------------------
# VMs


@dataclass(frozen=True)
class TagSuggestionVM:
    """A recommended planning tag, offered until the tenant creates it."""

    name: str
    color: str
    hint: str


# The recommended set. Each colour means one thing so the calendar reads at a glance:
# amber = money on the table, violet = something new, pink = a date, blue = teaching,
# teal = the brand itself, green = the community, orange = practical notices.
TAG_SUGGESTIONS: tuple[TagSuggestionVM, ...] = (
    TagSuggestionVM("Promoción", "amber", "Ofertas, descuentos, combos"),
    TagSuggestionVM("Lanzamiento", "violet", "Producto o servicio nuevo"),
    TagSuggestionVM("Fecha especial", "pink", "Temporada, festivos, aniversarios"),
    TagSuggestionVM("Educativo", "blue", "Tips, tutoriales, preguntas frecuentes"),
    TagSuggestionVM("Marca", "teal", "Detrás de cámaras, equipo, historia"),
    TagSuggestionVM("Comunidad", "green", "Testimonios, clientes, colaboraciones"),
    TagSuggestionVM("Aviso", "orange", "Horarios, cierres, recordatorios"),
)


@dataclass(frozen=True)
class TagVM:
    """A planning tag (migration 0025) as the UI shows it."""

    id: str
    name: str
    color: str  # one of TAG_COLORS


@dataclass(frozen=True)
class ConnectionChoiceVM:
    """An account the operator can plan onto (active connections only). QUA-118 AC 6:
    `compatible` says whether the Planificador can publish to its channel; an
    incompatible one is listed disabled with `note` and never gets an event."""

    id: str
    label: str  # "@cuenta"
    platform: str
    compatible: bool = True
    note: str = ""


# QUA-118: the POST's five gallery states (`planner.gallery.GalleryState`) as the card
# prints them — a different entity from the five event states, deliberately other words.
# m-24842981 (CREAR-3): the owner's words. «needs_action» covers two different jobs for
# the owner — a publication waiting for their review («Por revisar», `CARD_STATES`) and
# an approved one that cannot go out yet («Le falta algo») — so the card splits it.
GALLERY_LABELS: dict[str, tuple[str, str]] = {
    "draft": ("Creándose", "neutral"),
    "needs_action": ("Le falta algo", "warn"),
    "schedulable": ("Lista para programar", "ok"),
    "used": ("Ya salió", "info"),
    "discarded": ("Descartada", "error"),
    "failed": ("No salió", "error"),
}
GALLERY_FILTER_ALL = "all"


@dataclass(frozen=True)
class CardStateVM:
    """What a «Por aprobar» card says about a publication (m-24842981): its state in
    words and tone, and its ONE main button — what the owner has to do with it."""

    key: str
    label: str
    tone: str
    action: str  # CARD_ACTION_*: what the main button does
    action_label: str


CARD_ACTION_REVIEW = "review"  # opens the publication's page
CARD_ACTION_SCHEDULE = "schedule"  # hands it to Tu semana to choose day and time
CARD_ACTION_VIEW = "view"  # opens the publication's page, nothing to do
CARD_ACTION_PLANNER = "planner"  # opens Tu semana on it: it is already on the calendar
CARD_ACTION_WAIT = "wait"  # nothing to do yet: the button is disabled and says why

#: The ready card's button keeps the name CREAR-1 (m-24842978) gave this same step —
#: it opens Tu semana, where «Programar» is the final, confirming verb (navigation map
#: §3); the ticket's table said «Programar», flagged to the founder in the PR.
SCHEDULE_ACTION_LABEL = "Elegir día y hora"

# In the order the filters show them: what needs the owner first, history last.
CARD_STATES: dict[str, CardStateVM] = {
    s.key: s
    for s in (
        CardStateVM("review", "Por revisar", "warn", CARD_ACTION_REVIEW, "Revisar"),
        CardStateVM("missing", "Le falta algo", "warn", CARD_ACTION_REVIEW, "Ver qué falta"),
        # review 2026-10-24 (finding 8): approved, its video final still being made —
        # the owner waits; the button stays disabled with the same words until it lands
        CardStateVM(
            "preparing",
            FINAL_PREPARING_LABEL,
            "info",
            CARD_ACTION_WAIT,
            FINAL_PREPARING_LABEL,
        ),
        CardStateVM(
            "ready", "Lista para programar", "ok", CARD_ACTION_SCHEDULE, SCHEDULE_ACTION_LABEL
        ),
        CardStateVM("scheduled", "Programada", "info", CARD_ACTION_PLANNER, "Ver en Tu semana"),
        CardStateVM("used", "Ya salió", "info", CARD_ACTION_VIEW, "Ver"),
        CardStateVM("discarded", "Descartada", "error", CARD_ACTION_VIEW, "Ver"),
        CardStateVM("drafting", "Creándose", "neutral", CARD_ACTION_VIEW, "Ver"),
        CardStateVM("failed", "No salió", "error", CARD_ACTION_VIEW, "Ver qué pasó"),
    )
}
_CARD_STATE_BY_GALLERY: dict[str, str] = {
    "draft": "drafting",
    "needs_action": "missing",
    "schedulable": "ready",
    "used": "used",
    "discarded": "discarded",
    "failed": "failed",
}
GALLERY_STATE_FILTERS: tuple[tuple[str, str], ...] = tuple(
    (key, state.label) for key, state in CARD_STATES.items()
)

# m-24986801 (docs/ux-aprobados-y-menus.md §2–§3): «Por aprobar» keeps only what waits
# for the owner's decision; what they already approved lives in «Aprobados»; what they
# discarded is folded at the foot of «Por aprobar» (founder decision D2). m-25437694: one
# that failed stays in the list for `FAILED_SHOWN_FOR`, then folds apart.
PENDING_CARD_STATES: frozenset[str] = frozenset({"review", "drafting", "failed"})
APPROVED_CARD_STATES: frozenset[str] = frozenset(
    {"missing", "preparing", "ready", "scheduled", "used"}
)
DISCARDED = "discarded"
#: m-25437694: how long a publication that failed stays in the list.
FAILED_SHOWN_FOR = timedelta(days=7)


def failed_long_ago(failed_at: str | None, *, now: datetime) -> bool:
    """Whether a failure of `failed_at` (ISO-8601) has left the list by `now`."""
    return bool(failed_at) and now - datetime.fromisoformat(failed_at) >= FAILED_SHOWN_FOR


#: «Por aprobar»'s state chips («Todas · Por revisar · Creándose · No salió»), in order.
PENDING_STATE_FILTERS: tuple[tuple[str, str], ...] = tuple(
    (key, label) for key, label in GALLERY_STATE_FILTERS if key in PENDING_CARD_STATES
)

# m-24842962 (N11): Inicio's «publicaciones listas para que las apruebes» opens the
# gallery already filtered — `/drafts?estado=por-completar`. Slugs = the chips' words.
GALLERY_FILTER_PARAM = "estado"
# founder 2026-10-24: Inicio's «videos vencen pronto» opens the same list sorted by
# expiry — `&orden=vence`.
GALLERY_ORDER_PARAM = "orden"
GALLERY_ORDER_EXPIRY = "vence"
# m-24986801: the slugs name CARD states (`CARD_STATES`, what `filter_posts` compares),
# never the derived gallery states — «por-completar» used to translate to
# `needs_action`, which no card carries, so Inicio's link opened an empty list.
GALLERY_FILTER_SLUGS: dict[str, str] = {
    "todas": GALLERY_FILTER_ALL,
    "borrador": "drafting",
    "creandose": "drafting",
    "por-completar": "review",
    "por-revisar": "review",
    "listo": "ready",
    "usado": "used",
    "desechado": DISCARDED,
    "no-salio": "failed",
}


def gallery_filter_from_param(slug: str) -> str | None:
    """`?estado=por-completar` → `"review"`; absent or unknown → None (keep the
    filter the owner already had)."""
    return GALLERY_FILTER_SLUGS.get(slug.strip().lower()) if slug else None


# m-24986801 (N5): which list of «Por aprobar» / «Aprobados» is open, in the address —
# `?ver=publicaciones` | `?ver=stickers`; the type filter of «Aprobados» is `&tipo=`.
VIEW_PARAM = "ver"
VIEW_POSTS = "publicaciones"
VIEW_STICKERS = "stickers"
KIND_PARAM = "tipo"
APPROVED_ROUTE = "/aprobados"
DRAFTS_ROUTE = "/drafts"


def view_from_param(value: object) -> str:
    """`?ver=` → VIEW_POSTS / VIEW_STICKERS; "" when absent or unknown."""
    text = str(value or "").strip().lower()
    return text if text in (VIEW_POSTS, VIEW_STICKERS) else ""


def approved_redirect(slug: str) -> str:
    """`/drafts?estado=listo|usado` point at states that live in «Aprobados» now: the
    address it moves to, or "" when the slug stays in «Por aprobar»."""
    key = gallery_filter_from_param(slug)
    if key is None or key not in APPROVED_CARD_STATES:
        return ""
    return f"{APPROVED_ROUTE}?estado={slug.strip().lower()}"


def tab_label(name: str, count: int, *, known: bool = True) -> str:
    """«Publicaciones (3)» — the number in the item's words, never a coloured dot; with
    0, or before the number is known, the bare name."""
    return f"{name} ({count})" if known and count > 0 else name


def count_line(shown: int, total: int, *, filtered: bool) -> str:
    """«3 publicaciones» · «1 publicación» · filtered «2 de 5 publicaciones»."""
    noun = "publicación" if total == 1 else "publicaciones"
    return f"{shown} de {total} {noun}" if filtered else f"{total} {noun}"


def is_approved_card(post: PostOptionVM) -> bool:
    """«Aprobados»: approved by the owner and in one of the approved card states."""
    return post.is_approved and post.card_state in APPROVED_CARD_STATES


def is_pending_card(post: PostOptionVM) -> bool:
    """«Por aprobar»: everything not discarded that the owner has not approved yet. An
    own-media piece (m-25019217) never is: it was born approved, from «Publicar». One that
    failed `FAILED_SHOWN_FOR` ago is not either (`failed_earlier`)."""
    if post.content_kind == OWN_MEDIA_KIND or post.failed_earlier:
        return False
    return post.card_state != DISCARDED and not is_approved_card(post)


# -- «Aprobados» › «Tipo»: the owner's own uploads apart from what was generated --------
# (m-25019217, founder 2026-11-13). Two groups on top of the per-kind options.

#: Every kind that Qualify generated (all but `OWN_MEDIA_KIND`) — a filter value only.
GENERATED_KINDS = "generated"
OWN_MEDIA_OPTION = "Subidas por ti"
GENERATED_OPTION = "Creadas en Qualify"


def is_own_media(post: PostOptionVM) -> bool:
    return post.content_kind == OWN_MEDIA_KIND


def can_schedule_again(post: PostOptionVM) -> bool:
    """«Volver a programar» (m-25019220): the same verdict as «Aprobados»' card — ready
    to schedule (`gallery_state` «schedulable», which a used one-shot piece is not) and
    never a view-only upload."""
    return post.gallery_state == "schedulable" and not post.view_only


HAS_DATE_NOTE = "Ya tiene fecha: le sumas otra"
WENT_OUT_NOTE = "Ya salió antes: puedes repetirla"
OTHER_DATE_NOTE = "Ya está programada, y eso no cambia."


def repeat_note(post: PostOptionVM, *, waiting: bool) -> str:
    """What the drawer's tile says of a piece that has a live date or already went out
    (m-25398265), reusable or one-shot, so choosing it is knowingly adding a date. "" for
    one still `waiting` for its first date (`PlannerService.list_unscheduled`, a package
    with an output left included), for one whose date expired (`in_calendar` is False then)
    and for one that cannot be chosen."""
    if waiting or not post.schedulable:
        return ""
    if post.in_calendar:
        return HAS_DATE_NOTE
    return WENT_OUT_NOTE if post.used_count > 0 else ""


def other_date_note(post: PostOptionVM, *, series: bool) -> str:
    """«¿Cuándo sale?» of a piece that already has a live date: this one is added to it.
    A weekly series adds several, so it only says what is scheduled stays."""
    if post.repeat_note != HAS_DATE_NOTE:
        return ""
    return OTHER_DATE_NOTE if series else OTHER_DATE_NOTE + " Con esta saldrá una vez más."


def matches_kind(post: PostOptionVM, content_kind: str) -> bool:
    """«Tipo»: no filter, the historias, the generated group, or one kind exactly."""
    if content_kind in ("", GALLERY_FILTER_ALL):
        return True
    if content_kind == STORIES_FILTER:
        return post.is_story
    if content_kind == GENERATED_KINDS:
        return not is_own_media(post)
    return post.content_kind == content_kind


def approved_kind_choices(posts: Iterable[PostOptionVM]) -> list[CategoryOptionVM]:
    """«Aprobados»' «Tipo» options (the «Todos los tipos» entry is the page's): with
    uploads AND generated pieces, «Subidas por ti» and «Creadas en Qualify» first, then
    each generated kind; otherwise only the kinds that exist — never an empty choice.
    «Historias» comes first whenever there is one (founder 2026-11-16)."""
    posts = list(posts)
    own = any(is_own_media(p) for p in posts)
    kinds: dict[str, str] = {}
    for post in posts:
        if not is_own_media(post) and post.content_kind_label:
            kinds.setdefault(post.content_kind, post.content_kind_label)
    options = [CategoryOptionVM(value=key, label=label) for key, label in kinds.items()]
    if own and kinds:
        options = [
            CategoryOptionVM(value=OWN_MEDIA_KIND, label=OWN_MEDIA_OPTION),
            CategoryOptionVM(value=GENERATED_KINDS, label=GENERATED_OPTION),
            *options,
        ]
    elif own:
        options = [CategoryOptionVM(value=OWN_MEDIA_KIND, label=OWN_MEDIA_OPTION)]
    return stories_option(posts) + options


def stories_option(posts: Iterable[PostOptionVM]) -> list[CategoryOptionVM]:
    """The «Historias» entry of «Tipo», only when there is a historia to show."""
    if any(post.is_story for post in posts):
        return [CategoryOptionVM(value=STORIES_FILTER, label=STORIES_OPTION)]
    return []


def sort_pending(posts: Iterable[PostOptionVM]) -> list[PostOptionVM]:
    """«Por aprobar»: «Por revisar» first, then «Creándose» (stable: newest first kept).
    One that failed keeps its place by date among the first: it is not sent to the end."""
    order = {"review": 0, "failed": 0, "drafting": 1}
    return sorted(posts, key=lambda p: order.get(p.card_state, 9))


def sort_approved(posts: Iterable[PostOptionVM]) -> list[PostOptionVM]:
    """«Aprobados»: «Le falta algo» first (it needs something of the owner), then the most
    recently approved; a publication without an approval date keeps the reader's own
    order (newest created first) after the dated ones."""
    items = list(posts)
    missing = [p for p in items if p.card_state == "missing"]
    rest = [p for p in items if p.card_state != "missing"]
    dated = sorted((p for p in rest if p.approved_at), key=lambda p: p.approved_at, reverse=True)
    return missing + dated + [p for p in rest if not p.approved_at]


def with_origin(href: str, origin: str) -> str:
    """A ficha's address carrying where it was opened from (`?desde=aprobados`, N7)."""
    if not href or not origin:
        return href
    return href + ("&" if "?" in href else "?") + f"{URL_FROM}={origin}"


def card_state(
    gallery_state: str,
    *,
    waiting_review: bool,
    times_published: int = 0,
    final_rendering: bool = False,
) -> CardStateVM | None:
    """The card's state (m-24842981): a publication generated and waiting for the
    owner is «Por revisar» whatever else it lacks — reviewing comes first. An approved
    one held back only because its video final is being made (`final_rendering`) is
    «Preparando el video final»: nothing for the owner to fix. A «used» one that has
    never gone out is only on the calendar: «Programada», not «Ya salió»."""
    key = _CARD_STATE_BY_GALLERY.get(gallery_state)
    if key is None:
        return None
    if gallery_state == "needs_action" and waiting_review:
        key = "review"
    elif gallery_state == "needs_action" and final_rendering:
        key = "preparing"
    if gallery_state == "used" and times_published <= 0:
        key = "scheduled"
    return CARD_STATES[key]


#: The card states where «Ya probada» / «Por probar» helps a decision — whether to
#: repeat it. Everywhere else the line is noise on a phone (UX review, m-24842981).
HISTORY_CARD_STATES: frozenset[str] = frozenset({"ready", "used"})

#: One line per word for the «Contenido» step's legend, which speaks of no single count.
UNPROVEN_LEGEND = "Ha salido una vez o ninguna: aún no sabemos si funciona."
PROVEN_LEGEND = "Ya salió varias veces: puedes repetirla."


def history_help(times_published: int) -> str:
    """The visible help under «Ya probada» / «Por probar» (m-24842981): how many times
    the publication already went out — on the card and on its own page, never only in
    a tooltip (N12). The threshold is the temperature's (`COLD_MIN_USES`)."""
    n = max(times_published, 0)
    if n >= COLD_MIN_USES:
        return f"Ya salió {n} veces en tus redes: puedes repetirla."
    if n == 1:
        return "Salió 1 vez en tus redes: aún no sabemos si funciona."
    return "Todavía no ha salido en tus redes: aún no sabemos si funciona."


def history_word(times_published: int) -> str:
    """«Ya probada» / «Por probar» (m-24842981, the words approved in wave 1)."""
    return "Ya probada" if max(times_published, 0) >= COLD_MIN_USES else "Por probar"


@dataclass(frozen=True)
class CategoryOptionVM:
    """One category the gallery can filter by: the raw value and its label."""

    value: str
    label: str


@dataclass(frozen=True)
class SeriesPreviewVM:
    """What the «Fecha y hora» step says about the recurrence being set up: how many
    occurrences, on which days, or why the series cannot be built. `count == 1` with
    `enabled=False` is a single publication."""

    enabled: bool = False
    count: int = 1
    dates: list[str] = field(default_factory=list)  # "lun 12 oct", in order
    summary: str = ""  # "Semanal · 4 veces · del 12 oct al 2 nov"
    error: str = ""  # "" when valid
    over_cap: bool = False  # `error` is the cap on dates, already written by the stepper


@dataclass(frozen=True)
class OutputChipVM:
    """One template output of a POST as the Sin programar card and the «Salida»
    control show it (MP-11): «Feed · lun 12:00 @bianki», «Historia · sin programar»."""

    port: str  # "reel" / "feed" / "story"
    label: str  # "Reel 9:16" — the «Salida» control
    word: str  # "Reel" — the chip
    state_label: str  # "sin programar" / "lun 12:00 · @bianki" / "publicada" / "no publicable"
    tone: str  # neutral / ok / info / warn
    scheduled: bool  # has a live event (scheduled / publishing / published)
    note: str = ""  # why this output cannot be published yet ("" when it can)
    # QUA-118 v2: where this output may go out, what it is, and where it starts.
    destinations: list[DestinationChoiceVM] = field(default_factory=list)
    default_destination: str = ""
    kind: str = "image"
    kind_label: str = "Imagen"


@dataclass(frozen=True)
class EventCardVM:
    event_id: str
    post_id: str
    time_label: str  # "3:30 p. m.", local to the tenant zone
    title: str
    caption_excerpt: str
    thumbnail_url: str  # "" when there is none (or it expired)
    platform: str
    account_label: str
    category_label: str
    content_type_label: str
    approval_label: str
    approval_short: str
    approval_tone: str
    status_label: str
    status_tone: str
    overdue: bool
    can_modify: bool  # only a scheduled event can be moved or cancelled
    muted: bool  # cancelled: stays visible (history) but visually recedes
    detail_href: str
    date_label: str
    tags: list[TagVM] = field(default_factory=list)
    readiness_note: str = ""  # why the POST cannot be published yet ("" when it can)
    # The POST's R2-only video: the card shows its first frame instead of a placeholder.
    video_url: str = ""
    # MP-11: "Reel" / "Feed" / "Historia" when the event publishes one template output;
    # "" for a whole-POST event. The same POST shows up to three times in a week.
    output_label: str = ""
    # QUA-118 v2: where the event goes out — `post` / `reel` / `story` and its word, on
    # every card so it reads without opening the event ("" only when unknown).
    destination: str = ""
    destination_label: str = ""
    # QUA-118 v2: the POST's temperature (`temperature`) — Cold (proven, evergreen) or
    # Hot (new) — so the calendar shows it on the chip, with its frost or fire.
    temperature: str = ""
    temperature_label: str = ""
    temperature_hint: str = ""
    # QUA-143: the POST's campaign — name and palette key ("" for an independent POST).
    # Identity, never state: drawn with the tag palette, never on the status edge.
    campaign_name: str = ""
    campaign_color: str = ""
    # m-25019217: the publication on Instagram («Ver en Instagram», new tab) — only for a
    # published event whose attempt recorded a permalink (`instagram_link`), "" otherwise.
    permalink: str = ""
    # m-25026486: the time in two whole tokens for the narrow calendar chip — «9:33» and
    # «a. m.» (`time_label` split once); the chip drops the suffix, never cuts a token.
    time_hm: str = ""
    time_suffix: str = ""
    # m-25026486: the published events of one batch share this key
    # (`batch_group_keys`); "" for an event that is not in a batch of two or more.
    group_key: str = ""
    #: The card's picture in the week: the small copy, or `thumbnail_url`.
    grid_url: str = ""
    #: The list's one type pill: «Publicación», «Carrusel», «Reel…» or «Historia».
    type_label: str = field(init=False, default="")

    def __post_init__(self) -> None:
        carousel = (
            self.destination == "post"
            and self.category_label == _CATEGORY_LABEL["galeria"]
            and not self.output_label
        )
        label = (
            _CATEGORY_LABEL["galeria"]
            if carousel
            else self.destination_label or self.output_label or self.category_label
        )
        object.__setattr__(self, "type_label", label)


@dataclass(frozen=True)
class EventGroupVM:
    """m-25026241: one entry of a day (list view) or an hour cell (calendar) — a lone
    event (`is_group` False, `cards` = [it]) or the published events of one account in
    one batch (`batch_group_keys`), shown folded as «1:17 – 1:20 a. m. · 9 publicaciones»."""

    key: str
    is_group: bool
    count: int
    time_label: str
    label: str  # «2:12 a. m. · 9 publicaciones» ("" for a lone event)
    #: The calendar chip's one line: «9 publicaciones · 2:12 a. m.» — the count first,
    #: so the ellipsis takes the time (the hour row already says it).
    chip_label: str
    aria_label: str  # the row's accessible name: time, count and account
    cards: list[EventCardVM] = field(default_factory=list)
    #: The thumbnails the folded row shows (`GROUP_PREVIEW`), then «+N» for the rest.
    preview: list[EventCardVM] = field(default_factory=list)
    preview_more: int = 0


@dataclass(frozen=True)
class DayColumnVM:
    """One day: the calendar's column header and the list view's group."""

    iso: str
    weekday: str
    day_number: str
    title: str  # "Hoy, 25 de septiembre"
    is_today: bool
    is_past: bool
    count: int
    cards: list[EventCardVM] = field(default_factory=list)
    #: m-25026241: `cards` with batches folded (`group_entries`).
    #: Not `entries`: a Reflex object var already has an `.entries()` method.
    groups: list[EventGroupVM] = field(default_factory=list)


@dataclass(frozen=True)
class HourCellVM:
    day_iso: str
    hour: int  # 0-23 — a click on an empty cell plans a publication at this hour
    is_today: bool
    is_past: bool
    cards: list[EventCardVM] = field(default_factory=list)
    # Up to `CELL_VISIBLE` entries show in the cell (`visible_entries`, the hour row grows
    # to fit them); from the next one on, a «+N más» pill opens, beside it, the events
    # that did not fit.
    more: list[EventCardVM] = field(default_factory=list)
    more_count: int = 0
    heading: str = ""  # «Mar 6 · 6 p. m.» — the subtitle of that list
    #: m-25026241: the first `CELL_VISIBLE` entries (a batch counts as one);
    #: the events of the entries after them are `more`.
    visible_entries: list[EventGroupVM] = field(default_factory=list)


@dataclass(frozen=True)
class HourRowVM:
    """One row of the calendar grid: a time label and seven cells (Monday → Sunday)."""

    key: int
    label: str
    cells: list[HourCellVM] = field(default_factory=list)


@dataclass(frozen=True)
class WeekGrid:
    days: list[DayColumnVM]
    rows: list[HourRowVM]


@dataclass(frozen=True)
class PostOptionVM:
    """A POST as the Sin programar panel and the assign dialog show it."""

    post_id: str
    title: str
    caption_excerpt: str
    thumbnail_url: str
    category_label: str
    approval_label: str
    approval_tone: str
    detail_href: str
    approval_short: str = ""
    readiness_note: str = ""  # why the POST cannot be published yet ("" when it can)
    # m-25418624: the same, as a «Por aprobar» card says it — "" for «not approved»,
    # which the screen's name already says
    card_note: str = ""
    # MP-11: the POST's template outputs with their planning state; empty for a POST
    # planned whole. `next_port` is the first output without a live event — what the
    # «Salida» control preselects.
    outputs: list[OutputChipVM] = field(default_factory=list)
    has_outputs: bool = False
    next_port: str = ""
    # QUA-118: the raw category (the preview frame's shape) and whether the POST may be
    # planned at all (D1: approved and publishable — `readiness_note` says why not).
    category: str = ""
    schedulable: bool = False
    video_url: str = ""
    # QUA-118 gallery: the derived state (`GALLERY_LABELS` key), its word and tone, and
    # the POST's history (D2) — «Usado ×N» and «En calendario» are badges, never the
    # state itself, so a `recurrente` POST reads Listo + Usado ×3.
    gallery_state: str = ""
    gallery_label: str = ""
    gallery_tone: str = "neutral"
    used_count: int = 0
    in_calendar: bool = False
    #: m-25398265: what the drawer's tile says when choosing it adds a date (`repeat_note`);
    #: only Tu semana's reader fills it.
    repeat_note: str = ""
    media_label: str = ""  # "Video · Reel 9:16"
    content_kind: str = ""
    content_kind_label: str = ""
    # QUA-118 v2: the format the grid tile shows («Reel», «Historia», «Carrusel», «Feed»,
    # «Multiformato», key in `KIND_ICONS`), and the POST's temperature (`temperature`).
    kind: str = "image"
    kind_label: str = "Imagen"
    # QUA-118 v2: where it may go out and what the selector starts on.
    destinations: list[DestinationChoiceVM] = field(default_factory=list)
    default_destination: str = ""
    # The POST waits for the human's decision (creative status `generated`): the gallery
    # card offers «Aprobar» / «Rechazar» right there, without opening the POST.
    can_review: bool = False
    temperature: str = "hot"
    temperature_label: str = "Por probar"
    temperature_hint: str = ""
    # QUA-143: the POST's campaign ("" when independent) — the gallery card's badge and
    # the drawer's piece header — and how many publications the POST already has (the
    # drawer warns that a campaign change reaches all of them).
    campaign_name: str = ""
    campaign_color: str = ""
    campaign_id: str = ""
    event_count: int = 0
    # m-24828907: the card's retention badge — «Se elimina en N días» (warn) inside the
    # 15-day window, «Contenido eliminado» (neutral) once the files are gone; "" otherwise.
    retention_label: str = ""
    retention_tone: str = "neutral"
    # m-24842981 (CREAR-3): the «Por aprobar» card — its state in words (`CARD_STATES`),
    # its one main button, and the visible help under «Ya probada» / «Por probar».
    card_state: str = ""
    card_label: str = ""
    card_tone: str = "neutral"
    card_action: str = CARD_ACTION_VIEW
    card_action_label: str = "Ver"
    history_word: str = ""
    history_help: str = ""
    #: m-25437694: failed more than `FAILED_SHOWN_FOR` ago: folded, out of the list.
    failed_earlier: bool = False
    # founder 2026-10-24: a vista previa waiting for approval says until when
    # («Apruébala antes del jueves 30 de octubre para tener el video final.»); once it
    # expired, the card offers «Crearla otra vez».
    expiry_note: str = ""
    preview_expired: bool = False
    #: m-25419928: its paid final was lost: only another publication gets the video.
    final_lost: bool = False
    #: m-25406906: approved, its final failed and nothing holds it: «Descartar».
    can_discard_failed: bool = False
    #: its discard also gives seconds back (a video made of parts)
    discard_gives_back: bool = False
    # …and what «Crearla otra vez» uses, before it is pressed («Usa 1 de tus vistas
    # previas. Te quedan {p}.»); when the vista previa expires (Unix seconds, 0 = none),
    # for the «vencen pronto» order.
    recreate_note: str = ""
    expires_at: float = 0.0
    # m-24986801: when the owner approved it (ISO-8601, "" unknown) — «Aprobados» shows
    # the most recently approved first — and whether they did (a publication waiting for
    # review that lacks something else still belongs to «Por aprobar»).
    approved_at: str = ""
    is_approved: bool = False
    #: what the card's picture was painted from; «Aprobar» carries it (m-25384385)
    images_seen: str = ""
    #: m-25019220: a view-only own upload (`creative_vm.is_view_only_upload`) — no «Por
    #: probar», a plain line saying why (`history_help`), never scheduled again.
    view_only: bool = False
    #: A historia (Instagram story, 9:16): the card says «Historia» and the «Tipo» filter
    #: has «Historias» (`is_story_post`).
    is_story: bool = False
    #: The one file «Abrir en Instagram» hands to the phone (`story_share_source`): an
    #: approved historia's own image or video; "" when it is not offered.
    story_share_url: str = ""
    #: HIS-1 (m-25130281): the story-only ad wizard will have a source for this historia
    #: (`promotion_unpublished_provider.story_ad_ready`) — only then the card offers it.
    story_ad_ready: bool = False
    #: m-25188222: not ready yet only because N1's cover of its video is being made.
    story_cover_pending: bool = False
    #: N3 (m-25142902): this historia already has a story ad (prepared or created).
    story_ad_exists: bool = False
    #: The gallery card's media line: `media_label`, minus «Historia» on a historia —
    #: the card already says it in its label («Imagen · 9:16»). Other screens keep
    #: `media_label`, which names the format.
    card_media_label: str = ""
    #: m-25120706: a «Publicación del mes» says the date it was made for
    #: (`occasion_label_text`); "" for every other publication.
    occasion_label: str = ""
    #: The picture of a grid tile: the small copy, or `thumbnail_url` (which stays the one
    #: that is shared, enlarged and published).
    grid_url: str = ""


def retention_badge(state: str, days_left: int | None) -> tuple[str, str]:
    """(label, tone) of a gallery card's retention badge (m-24828907)."""
    if state == "purged":
        return "Contenido eliminado", "neutral"
    if state != "warning" or days_left is None:
        return "", "neutral"
    if days_left <= 0:
        return "Se elimina hoy", "warn"
    if days_left == 1:
        return "Se elimina mañana", "warn"
    return f"Se elimina en {days_left} días", "warn"


@dataclass(frozen=True)
class SeasonNoticeVM:
    """«Navidad está cerca: crea tus stickers y videos.» (m-24976896, spec
    `docs/ux-stickers-videos.md` §4): at most one, the backend decides when."""

    season_key: str = ""
    text: str = ""
    action_label: str = ""  # «Crear para Navidad»
    action_href: str = ""  # Tu marca → the flow with that season chosen
    dismiss_label: str = "Ahora no"


EMPTY_SEASON_NOTICE = SeasonNoticeVM()


@dataclass(frozen=True)
class EventDetailVM:
    final_review: bool = False
    event_id: str = ""
    post_id: str = ""
    title: str = ""
    caption_excerpt: str = ""
    thumbnail_url: str = ""
    category_label: str = ""
    content_type_label: str = ""
    approval_label: str = ""
    approval_tone: str = "neutral"
    #: m-24945889: the POST is approved — it may be the business's «Tu oferta».
    approved: bool = False
    status_label: str = ""
    status_tone: str = "neutral"
    when_label: str = ""  # "Lun 28 sep · 3:00 p. m. · Hora de Bogotá"
    platform: str = ""
    account_label: str = ""
    revision: int = 0
    can_modify: bool = False
    can_reject_post: bool = False  # the POST is in review → "Rechazar POST"
    can_remove_rejected: bool = False  # the POST is rejected → "Quitar del calendario"
    detail_href: str = ""
    publish_note: str = ""  # why this POST cannot be published yet, if so
    # QUA-115: past the execution window. The dialog then shows EXPIRED_NOTE instead of
    # the "publishes in the next minute it is ready" wording, which is false until the
    # event is rescheduled. `publish_note` keeps the POST's own reason for the form.
    expired: bool = False
    #: m-25419928: its video final is on its way or was lost — the card's words, which
    #: replace both notes above ("" otherwise).
    video_note: str = ""
    # Backend path (`r2_media`) of the POST's R2-only video, "" when there is none.
    video_url: str = ""
    # Pre-filled values for the reschedule form.
    local_date: str = ""
    local_time: str = ""
    tz_name: str = ""  # the zone those two are in: a move is saved in it
    connection_id: str = ""
    tags: list[TagVM] = field(default_factory=list)
    tag_ids: list[str] = field(default_factory=list)
    # MP-11: the output this event publishes ("" for the whole POST), and its word.
    output_port: str = ""
    output_label: str = ""
    # QUA-118 v2: where it goes out — fixed for the event, shown on the panel.
    destination: str = ""
    destination_label: str = ""
    kind: str = "image"  # what the content IS — the panel's chip
    kind_label: str = "Imagen"
    goals: list[str] = field(default_factory=list)  # the plan's goals, as labels (0042)
    goal_keys: list[str] = field(default_factory=list)  # the same goals, as keys
    # QUA-143: the POST's campaign ("" when independent), read through the POST.
    campaign_name: str = ""
    campaign_color: str = ""
    # m-25019217: «Ver en Instagram» — `instagram_link`, "" when there is none.
    permalink: str = ""
    #: m-25019224: the event already went out (`published`) — the panel speaks in the
    #: past and offers looking at it or scheduling it again (`panel_title`, `panel_hint`).
    went_out: bool = False
    panel_title: str = field(init=False, default="")
    panel_hint: str = field(init=False, default="")
    # N13 (m-24842959): «Aprobada por ti: sale el lunes 28 de septiembre a las 3:00 p. m.»
    # — derived from local_date/local_time, so every builder gets it without passing it.
    approved_line: str = field(init=False, default="")
    # m-24842984: what a publication in review says above «Aprobar» / «No la quiero» —
    # «Nada sale sin tu aprobación. Si la apruebas, sale el lunes 28 … a las 3:00 p. m.»
    review_line: str = field(init=False, default=REVIEW_NOTHING_WITHOUT_YOU)
    #: what the panel's picture was painted from; «Aprobar» carries it (m-25384385)
    images_seen: str = ""
    #: the image was made without the brand's style, or its new version failed (m-25192166)
    style_notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        title, hint = event_panel_texts(went_out=self.went_out, has_link=self.permalink != "")
        object.__setattr__(self, "panel_title", title)
        object.__setattr__(self, "panel_hint", hint)
        object.__setattr__(self, "approved_line", approved_line(self.local_date, self.local_time))
        object.__setattr__(
            self,
            "review_line",
            review_line(
                self.local_date,
                self.local_time,
                expired=self.expired,
                publish_note=self.publish_note,
            ),
        )


# ---------------------------------------------------------------------------
# Builders — take plain values (not ORM rows, not service types) so the page state and
# the tests can call them the same way.


@dataclass(frozen=True)
class CardInput:
    """What one planned event contributes to the week — decoupled from the service's
    dataclasses so this module does not import the backend."""

    event_id: str
    post_id: str
    scheduled_at: datetime  # aware
    status: str
    overdue: bool
    connection_id: str
    post_title: str | None  # None → the POST could not be read
    caption_excerpt: str = ""
    thumbnail_url: str | None = None
    category: str | None = None
    #: m-25019217: the POST's number of files (`PostSummary.asset_count`), 0 = unknown —
    #: a `galeria` with one file reads «Publicación», not «Carrusel»
    item_count: int = 0
    content_type: str | None = None
    approval: str | None = None
    detail_href: str = ""
    tags: tuple[TagVM, ...] = ()
    is_publishable: bool = False  # `PostSummary.is_publishable`
    unpublishable_reason: str = ""  # `PostSummary.unpublishable_reason`
    video_url: str = ""  # backend path of the POST's R2-only video (`r2_media`), or ""
    final_state: str = ""
    #: A Clip's final in the server's words (`VideoDraftVM.clip_final`), over
    #: `final_state`'s own; `final_note` "" = none.
    final_badge: str = ""
    final_tone: str = ""
    final_note: str = ""
    final_lost: bool = False
    expired: bool = False  # QUA-115: `PlannedEvent.expired` — past the execution window
    output_port: str | None = None  # MP-11: `EventRecord.output_port`
    destination: str | None = None  # QUA-118 v2: `EventRecord.destination`
    times_published: int | None = None  # the POST's history (D2) — None: POST unreadable
    campaign_name: str = ""  # QUA-143: `PostSummary.campaign.name`, "" when independent
    campaign_color: str = ""
    permalink: str = ""  # m-25019217: `publish_attempts.permalink` of the event's attempt
    grid_url: str = ""  # the small copy of `thumbnail_url`, "" when there is none


#: The event panel's heading (m-25019224, UX review): planned, or already out.
PANEL_TITLE_PLANNED = "Publicación planificada"
PANEL_HINT_PLANNED = "Qué sale, cuándo y dónde. Desde aquí la apruebas, la mueves o la cancelas."
PANEL_TITLE_OUT = "Publicación que ya salió"
PANEL_HINT_OUT_LINK = "Mírala en Instagram o vuelve a programarla."
PANEL_HINT_OUT = "Puedes volver a programarla desde Aprobados."
#: The stage badge's prefix: «Sale como Publicación» / «Salió como publicación».
DEST_PREFIX_PLANNED = "Sale como "
DEST_PREFIX_OUT = "Salió como "


def event_panel_texts(*, went_out: bool, has_link: bool) -> tuple[str, str]:
    """`(title, hint)` of the event panel: in the past once it went out, naming Instagram
    only when there is a link to open."""
    if not went_out:
        return PANEL_TITLE_PLANNED, PANEL_HINT_PLANNED
    return PANEL_TITLE_OUT, PANEL_HINT_OUT_LINK if has_link else PANEL_HINT_OUT


#: The published card's «⋯» menu (m-25019224): what to do with one that went out.
RESCHEDULE_AGAIN = "Volver a programar"
MORE_DETAILS = "Más detalles"

#: «Ver en Instagram» (m-25019217): the link of a publication that went out.
VIEW_ON_INSTAGRAM = "Ver en Instagram"
_INSTAGRAM_HOSTS = ("instagram.com", "www.instagram.com")


def instagram_link(status: str, permalink: str | None) -> str:
    """The publication's address on Instagram, or "" — only for an event that WENT OUT
    and only an `https://` Instagram address (the link opens in a new tab; anything else
    — an empty permalink, another scheme or host — is never offered)."""
    if status != "published" or not permalink:
        return ""
    parts = urlsplit(permalink.strip())
    if parts.scheme != "https" or parts.hostname not in _INSTAGRAM_HOSTS:
        return ""
    return permalink.strip()


def event_readiness(
    *, status: str, approval: str | None, is_publishable: bool, reason: str
) -> Readiness:
    """A scheduled event shows readiness (it is what decides whether it will publish);
    one that already ran, or was cancelled, keeps the plain approval wording."""
    if status == "scheduled":
        return readiness(approval, is_publishable=is_publishable, reason=reason)
    long_label, short, tone = _approval(approval)
    return Readiness(long_label, short, tone, "")


def build_card(
    item: CardInput, *, zone: ZoneInfo, connections: Mapping[str, tuple[str, str]]
) -> EventCardVM:
    local = item.scheduled_at.astimezone(zone)
    platform, account = connections.get(item.connection_id, ("", "Cuenta desconocida"))
    approval = item.approval if item.post_title is not None else None
    ready = event_readiness(
        status=item.status,
        approval=approval,
        is_publishable=item.is_publishable,
        reason=item.unpublishable_reason,
    )
    pending = is_pending(item.status, approval)
    # m-25418467: a piece waiting for approval says that, not what its final video does —
    # unless its time already passed
    if (
        item.final_state
        and item.status == "scheduled"
        and (not pending or item.overdue or item.expired)
    ):
        from .final_review_vm import final_state

        badge, tone, note = final_state(
            item.final_state,
            overdue=item.overdue,
            expired=item.expired,
            hour=time_label_12h(local),
            lost=item.final_lost,
            to_approve=pending,
        )
        # «No salió a las…» and «Vencido» are said first
        if item.final_note and not (item.overdue or item.expired):
            badge, tone, note = item.final_badge, item.final_tone, item.final_note
        elif item.final_lost:  # under «No salió a las…», what happened to the video
            note = f"{note} {item.final_note}"
        ready = Readiness(badge, badge, tone, note)
    s_label, s_tone = status_label(item.status, pending=pending, expired=item.expired)
    return EventCardVM(
        event_id=item.event_id,
        post_id=item.post_id,
        time_label=(when := time_label_12h(local)),
        time_hm=when.partition(" ")[0],
        time_suffix=when.partition(" ")[2],
        title=item.post_title if item.post_title is not None else "Publicación no disponible",
        caption_excerpt=item.caption_excerpt,
        thumbnail_url=item.thumbnail_url or "",
        grid_url=item.grid_url or item.thumbnail_url or "",
        platform=platform,
        account_label=account,
        category_label=category_label(item.category, item.item_count),
        content_type_label=content_type_label(item.content_type),
        approval_label=ready.label,
        approval_short=ready.short,
        approval_tone=ready.tone,
        status_label=s_label,
        status_tone=s_tone,
        # `overdue` is the card's "needs attention" flag (amber edge + warning icon): a
        # Pendiente or Vencido event will not publish as is.
        overdue=pending or item.expired or item.overdue,
        can_modify=event_actions(status=item.status, approval=approval, lifecycle=None).can_modify,
        muted=item.status == "cancelled",
        detail_href=item.detail_href,
        date_label=date_label(local.date()),
        tags=list(item.tags),
        # The POST's own reason stays here (list view, reschedule form); the expiry note
        # is the detail dialog's (`EXPIRED_NOTE` via `EventDetailVM.expired`).
        readiness_note=ready.note,
        video_url=item.video_url,
        output_label=output_label(item.output_port),
        destination=item.destination or "",
        destination_label=DESTINATION_LABELS.get(item.destination or "", ""),
        campaign_name=item.campaign_name,
        campaign_color=item.campaign_color,
        permalink=instagram_link(item.status, item.permalink),
        **(_temperature_fields(item.times_published) if item.times_published is not None else {}),
    )


CELL_VISIBLE = 5

# -- m-25026241 / m-25026486: a batch of publications folds into one row --------------

#: How many thumbnails a folded row shows before «+N» (they fit at 375 px).
GROUP_PREVIEW = 4


#: m-25026486: a batch lasts at most this long, counted from its FIRST publication (same
#: account, same displayed day) — a mural staged over a few minutes is one batch, and a
#: group never swallows a whole afternoon (UX review: a chain rule hid two hour rows).
BATCH_SPAN = timedelta(minutes=15)


@dataclass(frozen=True)
class BatchInput:
    """What the batch rule reads of one event."""

    event_id: str
    scheduled_at: datetime  # aware
    connection_id: str
    status: str


def batch_group_keys(events: Iterable[BatchInput], zone: ZoneInfo) -> dict[str, str]:
    """THE grouping rule (m-25026486): `published` events of one account on one
    DISPLAYED day (`zone`, the calendar's) form a batch: the first opens it, every later
    one that went out at most `BATCH_SPAN` after THAT first joins, the next opens a new
    batch — so a batch never lasts more than 15 minutes. Returns event id → batch key,
    only for batches of two or more; scheduled / publishing / failed events and lone
    publications get none.

    The key is the account plus the UTC second of the batch's FIRST event: stable across
    reloads (`open_groups` keeps working); a publication that joins at the end keeps it,
    one that lands before the first (or bridges two batches) starts a new key — that
    group shows folded again. One sort per day and account, one walk."""
    buckets: dict[tuple[date, str], list[BatchInput]] = {}
    for event in events:
        if event.status != "published":
            continue
        day = event.scheduled_at.astimezone(zone).date()
        # in UTC: two datetimes sharing a zone subtract by wall time (a DST night lies)
        utc = replace(event, scheduled_at=event.scheduled_at.astimezone(UTC))
        buckets.setdefault((day, event.connection_id), []).append(utc)
    keys: dict[str, str] = {}
    for (_day, connection_id), members in buckets.items():
        members.sort(key=lambda e: (e.scheduled_at, e.event_id))
        batch: list[BatchInput] = []
        for event in [*members, None]:
            if (
                event is not None
                and batch
                and event.scheduled_at - batch[0].scheduled_at <= BATCH_SPAN
            ):
                batch.append(event)
                continue
            if len(batch) > 1:
                first = batch[0].scheduled_at.astimezone(UTC)
                key = f"{first:%Y-%m-%dT%H:%M:%SZ}|{connection_id}"
                keys.update((e.event_id, key) for e in batch)
            batch = [event] if event is not None else []
    return keys


#: The id of an event card's «⋯» button (`planner_page._card_menu`).
MENU_ID_PREFIX = "q-ev-menu-"


def menu_focus_script(event_id: str) -> str:
    """Give the focus back to an event card's «⋯» once its panel closed. Radix returns
    the focus itself when the closing animation ends (to <body>, the menu that opened the
    panel being gone), so this tries again after it — only while the focus is still
    lost, never stealing it from where the owner already moved. Nothing when the card
    is not on screen."""
    safe = "".join(ch for ch in event_id if ch.isalnum() or ch == "-")
    return (
        "[60, 250, 500, 900, 1500].forEach(function (ms) { setTimeout(function () { "
        f"var e = document.getElementById('{MENU_ID_PREFIX}{safe}'); "
        "var a = document.activeElement; "
        "if (e && (!a || a === document.body)) { e.focus(); } }, ms); });"
    )


def panel_focus_script(selector: str) -> str:
    """Give `selector` of the open panel the focus when it was left outside the panel's
    controls (on <body>, on the panel itself, or on a dialog that is closing)."""
    return (
        "[60, 250, 500, 900].forEach(function (ms) { setTimeout(function () { "
        "var d = document.querySelector('.q-drawer[data-state=open]'); "
        f"var e = d && d.querySelector('{selector}'); var a = document.activeElement; "
        "if (e && (!a || a === d || !d.contains(a))) { e.focus({preventScroll: true}); } "
        "}, ms); });"
    )


#: At most this many open groups are remembered per session (oldest dropped first).
OPEN_GROUPS_MAX = 50


def prune_open_groups(
    open_keys: Sequence[str], week_keys: Iterable[str], monday: date
) -> list[str]:
    """The open groups worth remembering after a week was read (review m-25026241): a
    key of THIS week stays only while its group still exists; a key of another week is
    kept (coming back finds it open); at most `OPEN_GROUPS_MAX`, newest kept. A key's day
    is its UTC date, so the week is widened by a day each side."""
    present = set(week_keys)
    first, last = monday - timedelta(days=1), monday + timedelta(days=8)
    kept: list[str] = []
    for key in open_keys:
        try:
            day = date.fromisoformat(key[:10])
        except ValueError:
            continue  # not a group key at all
        if first <= day <= last and key not in present:
            continue
        kept.append(key)
    return kept[-OPEN_GROUPS_MAX:]


def group_label(time_label: str, count: int) -> str:
    """«1:17 – 1:20 a. m. · 9 publicaciones» — a group has two or more, never one."""
    return f"{time_label} · {count} publicaciones"


def time_range_label(first: str, last: str) -> str:
    """A batch's time, from the cards' own labels: one time when every publication shares
    the displayed minute, else a range — «1:17 – 1:20 a. m.», or with both halves of the
    day «11:50 a. m. – 12:05 p. m.»."""
    if first == last:
        return first
    first_hm, _, first_suffix = first.partition(" ")
    if first_suffix and first_suffix == last.partition(" ")[2]:
        return f"{first_hm} – {last}"
    return f"{first} – {last}"


def group_entries(cards: Sequence[EventCardVM]) -> list[EventGroupVM]:
    """`cards` (already in time order) as entries: published events sharing a
    `group_key` with at least one other become ONE group, placed where its first event
    was; every other event stays a lone entry, exactly as before. Pure."""
    members: dict[str, list[EventCardVM]] = {}
    for card in cards:
        if card.group_key:
            members.setdefault(card.group_key, []).append(card)
    entries: list[EventGroupVM] = []
    placed: set[str] = set()
    for card in cards:
        group = members.get(card.group_key, []) if card.group_key else []
        if len(group) < 2:
            entries.append(
                EventGroupVM(
                    key=card.event_id,
                    is_group=False,
                    count=1,
                    time_label=card.time_label,
                    label="",
                    chip_label="",
                    aria_label=card.title,
                    cards=[card],
                )
            )
            continue
        if card.group_key in placed:
            continue
        placed.add(card.group_key)
        count = len(group)
        when = time_range_label(group[0].time_label, group[-1].time_label)
        entries.append(
            EventGroupVM(
                key=card.group_key,
                is_group=True,
                count=count,
                time_label=when,
                label=group_label(when, count),
                chip_label=f"{count} publicaciones",
                aria_label=(
                    f"{group_label(when, count)} en {card.account_label}"
                    if card.account_label
                    else group_label(when, count)
                ),
                cards=list(group),
                preview=list(group[:GROUP_PREVIEW]),
                preview_more=max(count - GROUP_PREVIEW, 0),
            )
        )
    return entries


def _cell(
    *,
    day_iso: str,
    hour: int,
    is_today: bool,
    is_past: bool,
    entries: Sequence[EventGroupVM],
    heading: str = "",
) -> HourCellVM:
    """A calendar cell: its entries (the day's groups that START in this hour, m-25026486
    — a batch running into the next hour is not drawn there again), and the split the
    grid draws — the first `CELL_VISIBLE`, then the rest behind «+N más»."""
    entries = list(entries)
    cards = [card for entry in entries for card in entry.cards]
    shown = entries[:CELL_VISIBLE]
    more = [card for entry in entries[CELL_VISIBLE:] for card in entry.cards]
    return HourCellVM(
        day_iso=day_iso,
        hour=hour,
        is_today=is_today,
        is_past=is_past,
        cards=cards,
        more=more,
        more_count=len(more),
        heading=heading,
        visible_entries=shown,
    )


def build_week(
    *,
    monday: date,
    today: date,
    zone: ZoneInfo,
    items: Iterable[CardInput],
    connections: Mapping[str, tuple[str, str]],
) -> WeekGrid:
    """The week as seven day groups (list view, headers) and as hour rows × seven cells
    (calendar view). Cards are chronological everywhere. An event outside the week is
    ignored (the service already filters)."""
    week_days = [monday + timedelta(days=i) for i in range(7)]
    in_week = [item for item in items if item.scheduled_at.astimezone(zone).date() in week_days]
    # m-25026486: the batches of what went out (`batch_group_keys`, the one rule)
    batch_keys = batch_group_keys(
        (BatchInput(i.event_id, i.scheduled_at, i.connection_id, i.status) for i in in_week),
        zone,
    )
    by_day: dict[date, list[tuple[datetime, EventCardVM]]] = {d: [] for d in week_days}
    row_of: dict[str, int] = {}
    for item in in_week:
        local = item.scheduled_at.astimezone(zone)
        card = build_card(item, zone=zone, connections=connections)
        if item.event_id in batch_keys:
            card = replace(card, group_key=batch_keys[item.event_id])
        by_day[local.date()].append((item.scheduled_at, card))
        row_of[item.event_id] = hour_row_for(local.hour)

    def ordered(pairs: list[tuple[datetime, EventCardVM]]) -> list[EventCardVM]:
        return [card for _, card in sorted(pairs, key=lambda pair: pair[0])]

    day_groups = {d: group_entries(ordered(by_day[d])) for d in week_days}
    # a group sits in the hour cell of its FIRST publication, once
    by_cell: dict[tuple[int, date], list[EventGroupVM]] = {}
    for d, groups in day_groups.items():
        for entry in groups:
            by_cell.setdefault((row_of[entry.cards[0].event_id], d), []).append(entry)

    days = [
        DayColumnVM(
            iso=d.isoformat(),
            weekday=_WEEKDAYS[d.weekday()],
            day_number=str(d.day),
            title=day_title(d, today),
            is_today=d == today,
            is_past=d < today,
            count=len(by_day[d]),
            cards=ordered(by_day[d]),
            groups=day_groups[d],
        )
        for d in week_days
    ]
    rows = [
        HourRowVM(
            key=key,
            label=hour_row_label(key),
            cells=[
                _cell(
                    day_iso=d.isoformat(),
                    hour=key,
                    is_today=d == today,
                    is_past=d < today,
                    entries=by_cell.get((key, d), []),
                    heading=f"{_WEEKDAYS[d.weekday()]} {d.day} · {hour_row_label(key)}",
                )
                for d in week_days
            ],
        )
        for key in HOUR_ROW_KEYS
    ]
    return WeekGrid(days=days, rows=rows)


def build_post_option(
    *,
    post_id: str,
    title: str,
    caption_excerpt: str,
    thumbnail_url: str | None,
    category: str | None,
    approval: str,
    detail_href: str,
    is_publishable: bool,
    unpublishable_reason: str,
    outputs: Iterable[OutputChipVM] = (),
    video_url: str = "",
    gallery_state: str = "",
    times_published: int = 0,
    has_live_event: bool = False,
    media_types: tuple[str, ...] = (),
    image_size: tuple[int, int] | None = None,
    video_seconds: float | None = None,
    preferred_destination: str | None = None,
    lifecycle_status: str = "",
    campaign_name: str = "",
    campaign_color: str = "",
    campaign_id: str = "",
    event_count: int = 0,
    retention_state: str = "",
    purge_days_left: int | None = None,
    final_rendering: bool = False,
    can_schedule_pending_final: bool = False,
    expiry_note: str = "",
    preview_expired: bool = False,
    recreate_note: str = "",
    expires_at: float = 0.0,
    content_kind: str = "",
    approved_at: str = "",
    reuse_type: str | None = None,
    occasion_label: str = "",
    images_seen: str = "",
    can_discard_failed: bool = False,
    discard_gives_back: bool = False,
) -> PostOptionVM:
    ready = readiness(approval, is_publishable=is_publishable, reason=unpublishable_reason)
    r_label, r_tone = retention_badge(retention_state, purge_days_left)
    chips = list(outputs)
    g_label, g_tone = GALLERY_LABELS.get(gallery_state, ("", "neutral"))
    card = card_state(
        gallery_state,
        # m-24986801 (UX review): while the owner has not approved it, it waits for their
        # review whatever else it lacks — «Le falta algo» is a state of «Aprobados» only
        waiting_review=lifecycle_status == "generated" or approval == "pending",
        times_published=times_published,
        final_rendering=final_rendering,
    )
    view_only = is_view_only_upload(content_kind, reuse_type)
    # m-25019220: a view-only upload is never «Por probar» — nothing to repeat
    shows_history = card is not None and card.key in HISTORY_CARD_STATES and not view_only
    if card is not None:  # the same words on every surface that prints the state
        g_label, g_tone = card.label, card.tone
    kind, aspect = frame_shape(category or "", "", len(media_types), image_size)
    ratio = aspect.replace(" / ", ":")
    medium = "Video" if video_url else "Imagen"
    return PostOptionVM(
        post_id=post_id,
        title=title,
        caption_excerpt=caption_excerpt,
        thumbnail_url=thumbnail_url or "",
        category_label=category_label(category, len(media_types)),
        approval_label=ready.label,
        approval_tone=ready.tone,
        detail_href=detail_href,
        approval_short=ready.short,
        readiness_note=ready.note,
        card_note=pending_card_note(ready.note),
        outputs=chips,
        has_outputs=bool(chips),
        next_port=next((chip.port for chip in chips if not chip.scheduled), ""),
        category=category or "",
        schedulable=approval == "approved" and (is_publishable or can_schedule_pending_final),
        video_url=video_url,
        gallery_state=gallery_state,
        gallery_label=g_label,
        gallery_tone=g_tone,
        used_count=times_published,
        in_calendar=has_live_event,
        media_label=f"{medium} · {kind}" + ("" if ratio in kind else f" {ratio}"),
        content_kind=content_kind,
        content_kind_label=KIND_LABELS.get(content_kind, ""),
        **_kind_fields(media_types, category or "", has_outputs=bool(chips)),
        **_temperature_fields(times_published),
        destinations=(choices := destinations_for(media_types, image_size, video_seconds)),
        default_destination=default_destination(
            choices, preferred_destination or _CATEGORY_DESTINATION.get(category or "")
        ),
        can_review=lifecycle_status == "generated",
        can_discard_failed=can_discard_failed,
        discard_gives_back=discard_gives_back,
        campaign_name=campaign_name,
        campaign_color=campaign_color,
        campaign_id=campaign_id,
        event_count=event_count,
        retention_label=r_label,
        retention_tone=r_tone,
        card_state=card.key if card is not None else "",
        card_label=card.label if card is not None else "",
        card_tone=card.tone if card is not None else "neutral",
        card_action=card.action if card is not None else CARD_ACTION_VIEW,
        card_action_label=card.action_label if card is not None else "Ver",
        history_word=history_word(times_published) if shows_history else "",
        expiry_note=expiry_note,
        preview_expired=preview_expired and lifecycle_status == "generated",
        recreate_note=recreate_note if preview_expired else "",
        expires_at=expires_at if lifecycle_status == "generated" else 0.0,
        history_help=(
            VIEW_ONLY_NOTE if view_only else history_help(times_published) if shows_history else ""
        ),
        approved_at=approved_at or "",
        images_seen=images_seen,
        is_approved=approval == "approved",
        view_only=view_only,
        is_story=(story := is_story_post(category or "", [chip.port for chip in chips])),
        card_media_label=(
            story_card_line(medium, image_size)
            if story
            else f"{medium} · {kind}" + ("" if ratio in kind else f" {ratio}")
        ),
        story_share_url=story_share_source(
            is_story=story,
            approved=approval == "approved",
            # the final file is ready: not a vista previa, not one being remade
            # (`MEDIA_DRAFT_PENDING` / `MEDIA_FINAL_UNCONFIRMED` leave this False); with
            # one output, the POST's verdict IS that output's (`draft_post_reader`)
            publishable=is_publishable,
            kind=story_share_kind(
                _kind_fields(media_types, category or "", has_outputs=bool(chips))["kind"],
                chips,
                media_types,
            ),
            video_url=video_url,
            thumbnail_url=thumbnail_url or "",
        ),
        occasion_label=occasion_label,
    )


#: m-25120706: how each calendar name (`ads/data/calendario-v1.json`, every country) reads
#: after «para». Proper names (Navidad, Halloween, Black Friday…) go bare and as written;
#: a name missing here also goes bare (the test over the JSON makes a new one a decision).
OCCASION_PHRASES: Final[dict[str, str]] = {
    "Día de Reyes": "el Día de Reyes",
    "Día de la Madre": "el Día de la Madre",
    "Día de la Niñez": "el Día de la Niñez",
    "Día de las Madres": "el Día de las Madres",
    "Día de los Enamorados": "el Día de los Enamorados",
    "Día de los Hijos": "el Día de los Hijos",
    "Día del Niño": "el Día del Niño",
    "Día del Padre": "el Día del Padre",
    "Regreso a clases": "el regreso a clases",
    # paydays: common nouns, lowercase with their article
    "Quincena": "la quincena",
    "Prima de servicios": "la prima de servicios",
    "Aguinaldo": "el aguinaldo",
    "Cobro del sueldo": "el cobro del sueldo",
    "Utilidades y aguinaldos": "las utilidades y aguinaldos",
    # proper names, no article
    "Navidad": "Navidad",
    "Carnaval": "Carnaval",
    "Halloween": "Halloween",
    "San Valentín": "San Valentín",
    "Amor y Amistad": "Amor y Amistad",
    "Black Friday": "Black Friday",
    "Black Week": "Black Week",
    "Cyber Monday": "Cyber Monday",
    "CyberLunes": "CyberLunes",
    "Hot Sale": "Hot Sale",
}


def occasion_label_text(name: str, day: date) -> str:
    """m-25120706: why a «Publicación del mes» is in the gallery — «Te la preparamos para
    el Día de la Madre (9 de mayo)», «… para Navidad (25 de diciembre)»."""
    phrase = OCCASION_PHRASES.get(name, name)
    return f"Te la preparamos para {phrase} ({day.day} de {_MONTHS_LONG[day.month - 1]})"


# -- Historias (founder 2026-11-16): a label, a filter and «Abrir en Instagram» ----------

#: «Tipo» › «Historias»: a filter value, never a creation type.
STORIES_FILTER = "historias"
STORIES_OPTION = "Historias"
STORY_CATEGORY = "story"
STORY_PORT = "story"


def story_card_line(medium: str, image_size: tuple[int, int] | None) -> str:
    """The gallery card's media line for a historia (its label already says
    «Historia»): «Imagen · 9:16» only when the picture is KNOWN to be 9:16; otherwise —
    a 4:5 photo marked a historia, a video (its size is not read here) — «Imagen ·
    Historia» / «Video · Historia», never a ratio it does not have."""
    if image_size and image_size[0] > 0 and image_size[1] > 0:
        if abs(image_size[0] / image_size[1] - 9 / 16) <= 0.02:
            return f"{medium} · 9:16"
    return f"{medium} · Historia"


def is_story_post(category: str, output_ports: Iterable[str] = ()) -> bool:
    """A historia: its category is `story` (a template rendered 9:16 for stories, an own
    upload in 9:16 — `default_category`), or every template output it has is the
    `story` port. A package with a reel AND a story is not one («Multiformato»)."""
    if category == STORY_CATEGORY:
        return True
    ports = list(output_ports)
    return bool(ports) and all(port == STORY_PORT for port in ports)


def story_share_kind(
    post_kind_key: str, chips: Sequence[OutputChipVM], media_types: Sequence[str]
) -> str:
    """What the shared file is. A template historia comes as ONE `story` output (its
    kind reads «Multiformato»): when that output is the POST's only file, the POST's own
    picture (`thumbnail_url`: `preview_key` or the first asset) or R2 video (`video_url`:
    the first asset) IS that output's file, so it is shared as the output's kind. Any
    other package, or a POST with more files than that one, keeps its own kind."""
    if len(chips) == 1 and chips[0].port == STORY_PORT and len(media_types) == 1:
        return chips[0].kind
    return post_kind_key


def story_share_source(
    *,
    is_story: bool,
    approved: bool,
    kind: str,
    video_url: str,
    thumbnail_url: str,
    publishable: bool = True,
) -> str:
    """The file «Abrir en Instagram» hands to Instagram, or "" when it is not offered:
    only an approved historia of ONE image or ONE video whose file the browser can
    fetch (a `/r2media/` path or an http(s) URL). A video without its own file is never
    shared as its poster."""
    if not (is_story and approved and publishable):
        return ""
    if kind == "video":
        return video_url
    if kind != "image":
        return ""
    if thumbnail_url.startswith(("/r2media/", "http://", "https://")):
        return thumbnail_url
    return ""


def filter_posts(
    posts: Iterable[PostOptionVM], *, state: str, category: str, content_kind: str = "all"
) -> list[PostOptionVM]:
    """The gallery's filters: by the card's state (`CARD_STATES`, m-24842981) and by raw
    category; `GALLERY_FILTER_ALL` (or "") means no filter on that axis."""
    return [
        post
        for post in posts
        if (state in ("", GALLERY_FILTER_ALL) or post.card_state == state)
        and (category in ("", GALLERY_FILTER_ALL) or post.category == category)
        and matches_kind(post, content_kind)
    ]


def category_options(posts: Iterable[PostOptionVM]) -> list[CategoryOptionVM]:
    """The categories present among `posts`, each once, in first-seen order."""
    seen: dict[str, str] = {}
    for post in posts:
        if post.category and post.category not in seen:
            seen[post.category] = post.category_label
    return [CategoryOptionVM(value=value, label=label) for value, label in seen.items()]


# ---------------------------------------------------------------------------
# QUA-118: the assign drawer's pure pieces (tested without Reflex)


def _short_day(day: date) -> str:
    return f"{_WEEKDAYS[day.weekday()].lower()} {day.day} {_MONTHS[day.month - 1]}"


def series_weeks(value: object) -> int:
    """A piece's weeks, always within 1..`SERIES_CAP`. A plan kept in an older session
    holds text ("4", "" or "13"): what is not a number reads as the default."""
    try:
        weeks = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        weeks = DEFAULT_WEEKS
    return min(max(weeks, 1), SERIES_CAP)


def series_preview(
    first_day_iso: str,
    *,
    repeat: bool,
    mode: str,
    count: int,
    until_iso: str,
    weekdays: list[int] | None = None,
) -> SeriesPreviewVM:
    """The «Fecha y hora» step's reading of the recurrence controls — the same rule the
    service applies (`recurrence.weekly_days`), so the step never promises a series
    the backend will refuse. Not repeating → one occurrence, no summary."""
    if not repeat:
        return SeriesPreviewVM()
    try:
        first_day = date.fromisoformat(first_day_iso)
    except ValueError:
        return SeriesPreviewVM(enabled=True, count=0, error="Elige primero la fecha.")
    try:
        if weekdays is not None:
            # QUA-118 v2: several weekdays, `count` weeks each
            # (`recurrence.weekly_days_on`); no weekday chosen → the start date's own.
            days = weekly_days_on(first_day, weekdays or [first_day.weekday()], count)
        elif mode == REPEAT_BY_UNTIL:
            if not until_iso:
                return SeriesPreviewVM(enabled=True, count=0, error="Elige la fecha de fin.")
            days = weekly_days(first_day, until=date.fromisoformat(until_iso))
        else:
            days = weekly_days(first_day, count=count)
    except ValueError as exc:  # InvalidRecurrence is a ValueError; a bad until_iso too
        code = exc.code if isinstance(exc, InvalidRecurrence) else ""
        message = SERIES_MESSAGES.get(code, SERIES_UNKNOWN_MESSAGE)
        if code == "too_many" and weekdays is not None:
            total = len(set(weekdays or [first_day.weekday()])) * count
            message = f"Son {total} fechas y el máximo es {SERIES_CAP}. Quita días o semanas."
        return SeriesPreviewVM(enabled=True, count=0, error=message, over_cap=code == "too_many")
    n = len(days)
    times = "1 vez" if n == 1 else f"{n} veces"
    span = (
        f"el {_short_day(days[0])}"
        if n == 1
        else f"del {_short_day(days[0])} al {_short_day(days[-1])}"
    )
    return SeriesPreviewVM(
        enabled=True,
        count=n,
        dates=[_short_day(d) for d in days],
        summary=f"Semanal · {times} · {span}",
    )


def assign_steps_done(*, post_ok: bool, when_ok: bool, reached: int) -> list[bool]:
    """Which steps count as completed: the two input steps by their own validity AND
    only once reached (a defaulted date or a preselected account is not a step the
    operator completed); never the last one — confirming is the act, not a state. A
    later step is never done while an earlier one is not, so the stepper cannot show a
    gap. `reached` is the furthest step visited."""
    return [post_ok, post_ok and when_ok and reached >= STEP_WHEN, False]


def frame_shape(
    category: str,
    output_port: str,
    item_count: int = 0,
    image_size: tuple[int, int] | None = None,
) -> tuple[str, str]:
    """(kind label, CSS aspect ratio) for a preview frame: the template output when the
    event publishes one, else the POST's category. m-25019217: a `galeria` POST with ONE
    file (`item_count`) is a feed image («Publicación» 4:5), not a «Carrusel»; with its
    first image's real size known (`image_size`, code review m-25019224) a square one
    keeps 1:1 — 4:5 only when the size is unknown or not square."""
    if output_port == "reel":
        return "Reel", "9 / 16"
    if output_port == "story":
        return "Historia", "9 / 16"
    if output_port == "feed":
        return "Publicación (vertical)", "4 / 5"
    if category in ("reel", "tiktok_video"):
        return "Reel", "9 / 16"
    if category == "story":
        return "Historia", "9 / 16"
    if category == "galeria" and item_count != 1:
        return "Carrusel", "1 / 1"
    if _is_square(image_size):
        return "Publicación", "1 / 1"
    return "Publicación", "4 / 5"


def _is_square(size: tuple[int, int] | None) -> bool:
    """Width and height within 2 % of each other (a 1080×1080 or 1024×1024 image)."""
    if not size or size[0] <= 0 or size[1] <= 0:
        return False
    return abs(size[0] - size[1]) <= 0.02 * max(size)


def media_label(post: PostOptionVM | None, output_port: str) -> str:
    """ "Video · Reel 9:16" — the POST's media as the summary card prints it."""
    if post is None:
        return ""
    single = 1 if post.kind in (_IMAGE_KIND[0], _VIDEO_KIND[0]) else 0
    kind, aspect = frame_shape(post.category, output_port, single)
    medium = "Video" if post.video_url else "Imagen"
    ratio = aspect.replace(" / ", ":")
    return f"{medium} · {kind}" + ("" if ratio in kind else f" {ratio}")


def build_output_chip(
    *,
    port: str,
    is_publishable: bool,
    unpublishable_reason: str,
    event_status: str | None,
    when_label: str = "",
    account_label: str = "",
    media_types: tuple[str, ...] = (),
    image_size: tuple[int, int] | None = None,
    video_seconds: float | None = None,
    preferred_destination: str | None = None,
    can_schedule_pending_final: bool = False,
) -> OutputChipVM:
    """One output's chip (MP-11). `event_status` is the live event's, or None when the
    output has none. A scheduled output reads «lun 12:00 · @bianki»; an unscheduled one
    that cannot be published yet reads «no publicable» with the reason as its note."""
    if event_status is None:
        if is_publishable or can_schedule_pending_final:
            state, tone, note = OUTPUT_UNSCHEDULED, "neutral", ""
        else:
            state, tone, note = OUTPUT_NOT_PUBLISHABLE, "warn", unpublishable_reason
    elif event_status in _OUTPUT_STATE:
        (state, tone), note = _OUTPUT_STATE[event_status], ""
    else:
        state = " · ".join(part for part in (when_label, account_label) if part) or "programada"
        tone, note = "ok", ""
    return OutputChipVM(
        port=port,
        label=output_long_label(port),
        word=output_label(port),
        state_label=state,
        tone=tone,
        scheduled=event_status is not None,
        note=note,
        destinations=(choices := destinations_for(media_types, image_size, video_seconds)),
        default_destination=default_destination(
            choices, preferred_destination or _PORT_DESTINATION.get(port)
        ),
        **_kind_fields(media_types, "", has_outputs=False),
    )


# ---------------------------------------------------------------------------
# QUA-118 v2: format, temperature, goals and the multi-POST plan (pure, tested directly)

# What the content IS (QUA-118 v2): read from its media, never from where it goes out.
# The key drives the tile's colour (`q-kind-*`); the destination has its own (`q-dest-*`).
_IMAGE_KIND = ("image", "Imagen", "image")
_VIDEO_KIND = ("video", "Video", "film")
_CAROUSEL_KIND = ("carousel", "Carrusel", "gallery-horizontal-end")
_PACK_KIND = ("pack", "Multiformato", "layers")
# Every content key with its glyph — the page matches over it (`rx.icon` needs a literal).
KIND_ICONS: dict[str, str] = {
    key: icon for key, _word, icon in (_IMAGE_KIND, _VIDEO_KIND, _CAROUSEL_KIND, _PACK_KIND)
}
# Only when the media is unknown (a POST read without assets): the category's usual shape.
_CATEGORY_KIND: dict[str, tuple[str, str, str]] = {
    "reel": _VIDEO_KIND,
    "tiktok_video": _VIDEO_KIND,
    "story": _IMAGE_KIND,
    "galeria": _CAROUSEL_KIND,
}


def post_kind(
    media_types: tuple[str, ...] | list[str] = (),
    *,
    category: str = "",
    has_outputs: bool = False,
) -> tuple[str, str, str]:
    """(key, word, glyph) of what the content is: one image, one video, a carousel, or a
    template package not yet split into one output («Multiformato»). `media_types` is
    the publisher's vocabulary (IMAGE / VIDEO), in order."""
    if has_outputs:
        return _PACK_KIND
    types = tuple(media_types)
    if len(types) == 1:
        return _VIDEO_KIND if types[0] == "VIDEO" else _IMAGE_KIND
    if len(types) >= 2:
        return _CAROUSEL_KIND
    return _CATEGORY_KIND.get(category, _IMAGE_KIND)


def _kind_fields(
    media_types: tuple[str, ...], category: str, *, has_outputs: bool
) -> dict[str, str]:
    key, label, _icon = post_kind(media_types, category=category, has_outputs=has_outputs)
    return {"kind": key, "kind_label": label}


# Where an event goes out (QUA-118 v2, `publishable.DESTINATIONS`): the word the operator
# reads everywhere — never «Feed» — and its glyph.
DESTINATION_LABELS: dict[str, str] = {
    "post": "Publicación",
    "reel": "Reel (video corto)",
    "story": "Historia",
}
DESTINATION_ICONS: dict[str, str] = {
    "post": "grid-3x3",
    "reel": "clapperboard",
    "story": "circle-fading-plus",
}
DESTINATION_REQUIRED = "Elige dónde quieres publicarlo."


@dataclass(frozen=True)
class DestinationChoiceVM:
    """One button of «¿Dónde quieres publicarlo?» (`publishable.DestinationOption`)."""

    key: str  # post / reel / story
    label: str
    available: bool
    reason: str = ""  # why it is off, printed under the selector
    warning: str = ""  # what Meta may still refuse: a story video too long / of unknown length
    # m-25026481: a «Historia» whose video is KNOWN to last over 60 s, and that length
    too_long: bool = False
    duration_label: str = ""
    # a «Historia» of a video whose length could NOT be read (the generic caution); a
    # 60.0–60.5 s video also gets that caution but its length is known: False there
    length_unknown: bool = False


def destination_choices(options, video_seconds: float | None = None) -> list[DestinationChoiceVM]:
    """The offered options of `publishable.destination_options`, as the selector shows
    them; a destination that is not offered (a video's «Publicación») is left out. The
    «Historia» of a video known to be too long carries that (m-25026481)."""
    too_long = story_video_too_long(video_seconds)
    duration = format_video_duration(video_seconds) if too_long and video_seconds else ""
    unread = video_seconds_of(video_seconds) is None
    return [
        DestinationChoiceVM(
            key=o.destination,
            label=DESTINATION_LABELS[o.destination],
            available=o.available,
            reason=o.reason,
            warning=o.warning,
            too_long=too_long and o.destination == "story",
            duration_label=duration if o.destination == "story" else "",
            # only a video's story carries a warning: with no length, it is the generic one
            length_unknown=unread and o.destination == "story" and bool(o.warning),
        )
        for o in options
        if o.offered
    ]


_CATEGORY_DESTINATION: dict[str, str] = {"reel": "reel", "story": "story", "galeria": "post"}
_PORT_DESTINATION: dict[str, str] = {"reel": "reel", "story": "story", "feed": "post"}


def destinations_for(
    media_types: tuple[str, ...],
    image_size: tuple[int, int] | None,
    video_seconds: float | None = None,
) -> list[DestinationChoiceVM]:
    """The selector's buttons for content of this shape (`publishable.destination_options`
    — the same rule the service and the executor apply). `video_seconds` (m-25026481): a
    video's known length, so a «Historia» longer than 60 s warns with that length."""
    return destination_choices(
        destination_options(tuple(media_types), image_size, video_seconds=video_seconds),
        video_seconds,
    )


#: m-25026481: what «Confirmar» says about the plan's video stories — those whose length
#: is KNOWN to be over 60 s (each row carries `STORY_TOO_LONG_TAG`; one alone is named
#: by its hour) and those whose length could not be read.
STORY_TOO_LONG_TAG = "Dura más de 1 minuto"
STORY_TOO_LONG_NOTE_ONE = (
    "La Historia {when} dura {duration}: Instagram la rechazará. Vuelve atrás y cámbiala a Reel."
)
STORY_TOO_LONG_NOTE_MANY = (
    "{n} Historias de video de este plan duran más de 1 minuto: Instagram las rechazará. "
    "Vuelve atrás y cámbialas a Reel."
)
STORY_UNKNOWN_NOTE = (
    "No pudimos leer cuánto duran algunas Historias de video de este plan. Si alguna dura "
    "más de 1 minuto, cámbiala a Reel: Instagram la rechazará."
)


def _at_hour(time_text: str) -> str:
    """«a las 2:00 p. m.» / «a la 1:00 p. m.»."""
    return ("a la " if time_text.startswith("1:") else "a las ") + time_text


def story_too_long_note(rows: list[PlanRowVM], *, several_days: bool = False) -> str:
    """The note for the plan's too-long video stories: one is named by its hour (and its
    day when the plan spans several days); several are counted — their rows say which."""
    if not rows:
        return ""
    if len(rows) > 1:
        return STORY_TOO_LONG_NOTE_MANY.format(n=len(rows))
    row = rows[0]
    if row.now:
        when = "de «Ahora»"
    elif several_days and row.day_label:
        when = f"del {row.day_label} {_at_hour(row.time_label)}"
    else:
        when = "de " + _at_hour(row.time_label).removeprefix("a ")
    return STORY_TOO_LONG_NOTE_ONE.format(when=when, duration=row.video_duration)


def story_unknown_note(count: int) -> str:
    return STORY_UNKNOWN_NOTE if count > 0 else ""


def default_destination(choices: list[DestinationChoiceVM], preferred: str | None) -> str:
    """What the selector starts on: what the POST publishes as today (its category or
    output), when that is available; else the first available one; else ""."""
    available = [c.key for c in choices if c.available]
    if preferred in available:
        return preferred or ""
    return available[0] if available else ""


# Cold / Hot (founder's brief, 2026-10-06). The words are the boss's, the idea is the
# market's: «cold» is EVERGREEN content — it has worked every time it went out and can be
# repeated safely (brands recycle their top performers every 60–90 days); «hot» is content
# just made, still to prove itself on the channels. Until per-post performance metrics
# land, "worked" is read from the POST's own publishing history (D2): reused from the
# Planificador at least `COLD_MIN_USES` times means the team keeps choosing it.
TEMPERATURE_COLD = "cold"
TEMPERATURE_HOT = "hot"
COLD_MIN_USES = 2
#: One glyph per temperature, everywhere it is drawn.
TEMPERATURE_ICONS = {TEMPERATURE_COLD: "badge-check", TEMPERATURE_HOT: "flask-conical"}


def temperature(times_published: int) -> tuple[str, str, str]:
    """(key, word, hint) for a POST published `times_published` times."""
    key = TEMPERATURE_COLD if times_published >= COLD_MIN_USES else TEMPERATURE_HOT
    word = history_word(times_published)
    return key, word, f"{word}. {history_help(times_published)}"


def _temperature_fields(times_published: int) -> dict[str, str]:
    key, label, hint = temperature(times_published)
    return {"temperature": key, "temperature_label": label, "temperature_hint": hint}


@dataclass(frozen=True)
class PlanGoalVM:
    """One goal the operator can set for a plan (the confirm step's checks)."""

    key: str
    label: str
    icon: str
    color: str  # a Radix scale — identity, like a tag colour, never a state
    hint: str


PLAN_GOALS: tuple[PlanGoalVM, ...] = (
    PlanGoalVM("likes", "Me gusta", "heart", "pink", "Que guste: reacciones"),
    PlanGoalVM("views", "Vistas", "eye", "blue", "Que la vea más gente"),
    PlanGoalVM("comments", "Comentarios", "message-circle", "violet", "Abrir conversación"),
    PlanGoalVM("ads", "Para anunciar pagando", "megaphone", "amber", "Buena para un anuncio"),
    PlanGoalVM("followers", "Seguidores", "user-plus", "green", "Crecer la comunidad"),
    PlanGoalVM("engagement", "Interacción", "sparkles", "teal", "Guardados y compartidos"),
)
PLAN_GOAL_KEYS: frozenset[str] = frozenset(g.key for g in PLAN_GOALS)


def goal_labels(keys) -> list[str]:
    """The stored goal keys (0042) as the panel prints them, in `PLAN_GOALS` order."""
    chosen = set(keys or ())
    return [g.label for g in PLAN_GOALS if g.key in chosen]


def join_es(items: list[str]) -> str:
    """Spanish list join: ['a'] → 'a', ['a', 'b'] → 'a y b', ['a', 'b', 'c'] → 'a, b y c'."""
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " y " + items[-1]


PLAN_OUTPUT_REQUIRED = "Elige qué formato programar (reel, publicación o historia)."
PLAN_ACCOUNT_REQUIRED = "Elige al menos una cuenta compatible."
PLAN_DATE_REQUIRED = "Elige la fecha y la hora."
PLAN_DATE_PAST = "Esa fecha ya pasó. Elige una de hoy en adelante."
PLAN_TIME_PAST = "Esa hora ya pasó. Elige una posterior."


def split_time(value: str) -> tuple[int, int]:
    """ "15:50" → (15, 50); anything unparsable → 09:00."""
    try:
        hour_text, minute_text = value.split(":")[:2]
        hour, minute = int(hour_text), int(minute_text)
    except ValueError:
        return 9, 0
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return 9, 0
    return hour, minute


def time_label(at: str) -> str:
    """ "10:00 a. m." """
    hour, minute = split_time(at)
    return f"{hour % 12 or 12}:{minute:02d} {'a. m.' if hour < 12 else 'p. m.'}"


def when_label(day_iso: str, at: str) -> str:
    """ "lun 12 oct · 10:00 a. m." — "" without a valid date."""
    try:
        day = date.fromisoformat(day_iso)
    except ValueError:
        return ""
    return f"{_short_day(day)} · {time_label(at)}"


@dataclass(frozen=True)
class PlanItem:
    """One piece of a plan as the operator edits it: which POST (and output), when,
    where, with which tags, and whether it repeats weekly. Raw values only; the row the
    page renders is `build_plan_row`'s."""

    post_id: str
    date: str = ""
    time: str = "09:00"
    connection_ids: list[str] = field(default_factory=list)
    tag_ids: list[str] = field(default_factory=list)
    output_port: str = ""
    repeat: bool = False
    repeat_count: int = DEFAULT_WEEKS
    destination: str = ""  # post / reel / story — where this piece goes out
    # The weekdays of a weekly series (0 = Monday); empty → the date's own weekday.
    repeat_days: list[int] = field(default_factory=list)
    # QUA-143: the campaign chosen for the piece's POST — a campaign id, `CAMPAIGN_NONE` or
    # `CAMPAIGN_NEW` (then `new_campaign_name`/`_color`). "" = keep the POST's own. It is
    # the POST's campaign: applied to the POST on «Confirmar», never to the publication.
    campaign: str = ""
    new_campaign_name: str = ""
    new_campaign_color: str = ""
    # m-24842985: «Ahora» — it goes out at the time «Programar» is tapped (`now_slot`),
    # not at `date`/`time`. Nothing is created before that tap.
    now: bool = False

    # A plan kept in a session from before a field existed (Reflex keeps dev state across
    # reloads) reads the field's default instead of failing.
    _LATER_DEFAULTS = {
        "destination": "",
        "repeat_days": (),
        "campaign": "",
        "new_campaign_name": "",
        "new_campaign_color": "",
        "now": False,
    }

    def __getattr__(self, name: str):
        if name in PlanItem._LATER_DEFAULTS:
            default = PlanItem._LATER_DEFAULTS[name]
            return list(default) if isinstance(default, tuple) else default
        raise AttributeError(name)


@dataclass(frozen=True)
class PlanRowVM:
    """One piece of the plan, ready to render in «Programación» and «Confirmar»."""

    post_id: str
    title: str
    caption_excerpt: str
    thumbnail_url: str
    video_url: str
    kind: str  # image / video / carousel / pack — what the content IS
    kind_label: str
    aspect: str  # CSS aspect-ratio of the frame
    media_label: str
    temperature: str
    temperature_label: str
    temperature_hint: str
    date: str
    time: str
    hour12: str
    minute: str
    meridiem: str
    when_label: str
    day_label: str  # "lun 12 oct"
    time_label: str
    connection_ids: list[str]
    tag_ids: list[str]
    accounts: list[ConnectionChoiceVM]
    tags: list[TagVM]
    first_account: str
    output_port: str
    output_label: str
    outputs: list[OutputChipVM]
    has_outputs: bool
    repeat: bool
    repeat_count: int
    series: SeriesPreviewVM
    event_count: int
    note: str  # it will be scheduled but not published yet: why ("" when ready)
    error: str  # why this piece cannot be planned as set ("" when it can)
    # QUA-118 v2: where it goes out, the selector's buttons, and what to say about it.
    destination: str = ""
    destination_label: str = ""
    destinations: list[DestinationChoiceVM] = field(default_factory=list)
    destination_warning: str = ""  # e.g. a video story longer than 60 s
    mock: str = "post"  # the phone mock: post / carousel / reel / story
    repeat_days: list[int] = field(default_factory=list)  # chosen weekdays (0 = Monday)
    # QUA-143 — the POST's campaign: the one it HAS (the header badge) and the one chosen
    # here (the selector, `campaign_value`), whether that is a change, what the change
    # reaches («sus otras N publicaciones») and the new campaign being typed.
    current_campaign_name: str = ""
    current_campaign_color: str = ""
    campaign_value: str = ""
    chosen_campaign_name: str = ""
    chosen_campaign_color: str = ""
    campaign_changed: bool = False
    campaign_warning: str = ""
    creating_campaign: bool = False
    new_campaign_name: str = ""
    new_campaign_color: str = ""
    # m-24842985 (PUBLICAR-3): «Ahora», the one sentence of where it goes out («Sale en
    # @cuenta (Instagram)»), the confirmation sentence («Sale el jueves 30 a las 7:00
    # p. m. en Instagram @cuenta») and whether what is missing sits behind «Más opciones»
    # (then that fold opens on its own).
    now: bool = False
    other_date_note: str = ""  # m-25398265: it already has a live date (`other_date_note`)
    accounts_line: str = ""
    sale_line: str = ""
    needs_more: bool = False
    # m-25026481: «Historia» chosen for a video KNOWN to last over 60 s, and that length
    # («1 min 5 s»): it opens «Más opciones» (where the warning is) and tags the row on
    # «Confirmar».
    story_too_long: bool = False
    video_duration: str = ""
    # «Historia» chosen for a video whose length could not be read: counted by the
    # plan's «No pudimos leer…» note. Both flags are False in a reschedule: there the
    # destination cannot change, so only the row's own warning speaks.
    story_length_unknown: bool = False
    #: The picture of the plan's small frames: the small copy, or `thumbnail_url`.
    grid_url: str = ""


CAMPAIGN_NONE = "none"  # the selector's «Sin campaña» (same value as the POST detail)
CAMPAIGN_NEW = "new"  # the selector's «Nueva campaña»
CAMPAIGN_NAME_REQUIRED = "Escribe el nombre de la nueva campaña."


def campaign_value(item: PlanItem, post: PostOptionVM | None) -> str:
    """What the piece's selector shows: the operator's pick, else the POST's own."""
    if item.campaign:
        return item.campaign
    return (post.campaign_id if post is not None and post.campaign_id else "") or CAMPAIGN_NONE


def campaign_warning(existing: int) -> str:
    """QUA-143 AC 19: a campaign change reaches every publication the POST already has."""
    if existing <= 0:
        return ""
    if existing == 1:
        return "La campaña es de la publicación y también se aplicará a su otra fecha programada."
    return (
        f"La campaña es de la publicación y también se aplicará a sus otras {existing} "
        "fechas programadas."
    )


def plan_item_error(
    item: PlanItem,
    *,
    post: PostOptionVM | None,
    accounts: list[ConnectionChoiceVM],
    series: SeriesPreviewVM,
    today_iso: str,
    now_hhmm: str,
    reschedule: bool = False,
    destinations: list[DestinationChoiceVM] | None = None,
) -> str:
    """The first thing that keeps `item` from being planned, in the operator's words:
    the output of a package, where it goes out, the date and time, the weekly series,
    the accounts — and a new campaign without a name (QUA-143)."""
    if not reschedule and item.campaign == CAMPAIGN_NEW and not item.new_campaign_name.strip():
        return CAMPAIGN_NAME_REQUIRED
    if not reschedule and post is not None and post.has_outputs:
        if not item.output_port:
            return PLAN_OUTPUT_REQUIRED
        for chip in post.outputs:
            if chip.port == item.output_port and chip.note:
                return chip.note
    if not reschedule and destinations is not None:
        chosen = next((d for d in destinations if d.key == item.destination), None)
        if chosen is None:
            return DESTINATION_REQUIRED
        if not chosen.available:
            return chosen.reason
    if not item.now:
        if not item.date or not item.time:
            return PLAN_DATE_REQUIRED
        if today_iso and item.date < today_iso:
            return PLAN_DATE_PAST
        if today_iso and now_hhmm and item.date == today_iso and item.time <= now_hhmm:
            return PLAN_TIME_PAST
    if series.error:
        return series.error
    if not accounts:
        return PLAN_ACCOUNT_REQUIRED
    return ""


NOW_LABEL = "Ahora"
#: m-24842985: what «Ahora» means, said where it is chosen — the owner still taps
#: «Programar»; it goes out in the next few minutes after that, never before. The drawer
#: names the button actually shown («Guardar cambios» on a move) with `now_hint`.
NOW_HINT = "Sale unos minutos después de que toques «Programar»."
SUBMIT_ASSIGN = "Programar"
SUBMIT_RESCHEDULE = "Guardar cambios"
#: The minutes «Ahora» leaves between the tap and the instant it is planned for, so the
#: service (which refuses an instant already gone) never sees it in the past.
NOW_LEAD_MINUTES = 1
PLATFORM_NAMES: dict[str, str] = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "tiktok": "TikTok",
}
# The errors the «¿Cuándo sale?» fields fix themselves; any other sits behind «Más opciones».
_WHEN_ERRORS = frozenset({"", PLAN_DATE_REQUIRED, PLAN_DATE_PAST, PLAN_TIME_PAST})


def _platform_name(platform: str) -> str:
    return PLATFORM_NAMES.get(platform, platform.capitalize())


def accounts_line(accounts: Iterable[ConnectionChoiceVM]) -> str:
    """ "Sale en Instagram @cuenta" — the accounts already chosen, said before «Más
    opciones» so the owner knows where it goes without opening it; the same words as
    the confirmation sentence (`sale_line`). "" with none."""
    names = [f"{_platform_name(a.platform)} {a.label}" for a in accounts]
    return f"Sale en {join_es(names)}" if names else ""


def now_slot(tz_name: str, now: datetime) -> tuple[str, str]:
    """«Ahora» as a wall-clock date and time in `tz_name`: the next whole minute after
    `now` plus `NOW_LEAD_MINUTES` — always in the future, so the calendar worker takes
    it on its next pass. Rolls over midnight (and the year) like a clock does. A name that
    is no zone raises: another zone's «Ahora» would be hours away."""
    local = now.astimezone(ZoneInfo(tz_name)).replace(second=0, microsecond=0)
    slot = local + timedelta(minutes=1 + NOW_LEAD_MINUTES)
    return slot.date().isoformat(), slot.strftime("%H:%M")


def sale_line(
    day_iso: str,
    at: str,
    accounts: Iterable[ConnectionChoiceVM],
    *,
    today_iso: str = "",
    now: bool = False,
    button: str = SUBMIT_ASSIGN,
) -> str:
    """m-24842985 (N13): the confirmation in one sentence — «Sale el jueves 30 a las
    7:00 p. m. en Instagram @cuenta». The month is said only when it is not this month's
    («el martes 3 de noviembre»); «Ahora» → «Sale en Instagram @cuenta unos minutos
    después de que toques «Programar»» — it goes out because the owner taps `button`.
    No final period: «p. m.» already ends it. "" without a valid date (and not «Ahora»)."""
    where = join_es([f"{_platform_name(a.platform)} {a.label}" for a in accounts])
    tail = f" en {where}" if where else ""
    if now:
        return f"Sale{tail} unos minutos después de que toques «{button}»"
    try:
        day = date.fromisoformat(day_iso)
    except ValueError:
        return ""
    try:
        today: date | None = date.fromisoformat(today_iso)
    except ValueError:
        today = None
    hour, _minute = split_time(at)
    article = "a la" if hour % 12 == 1 else "a las"
    weekday = _WEEKDAYS_LONG[day.weekday()].lower()
    same_month = today is not None and (day.year, day.month) == (today.year, today.month)
    month = "" if same_month else f" de {_MONTHS_LONG[day.month - 1]}"
    return f"Sale el {weekday} {day.day}{month} {article} {time_label(at)}{tail}"


def notice_when(at: datetime, today: date) -> str:
    """«jueves 24, 7 p. m.»; the month only when it is not this month's. `at` already in the
    zone it is said in."""
    hour, suffix = _meridiem(at.hour)
    clock = f"{hour}:{at.minute:02d}" if at.minute else f"{hour}"
    same_month = (at.year, at.month) == (today.year, today.month)
    month = "" if same_month else f" de {_MONTHS_LONG[at.month - 1]}"
    return f"{_WEEKDAYS_LONG[at.weekday()].lower()} {at.day}{month}, {clock} {suffix}"


def build_plan_row(
    item: PlanItem,
    *,
    post: PostOptionVM | None,
    connections: Iterable[ConnectionChoiceVM],
    tags: Iterable[TagVM] = (),
    today_iso: str = "",
    now_hhmm: str = "",
    reschedule: bool = False,
    campaigns: Iterable = (),
) -> PlanRowVM:
    """`item` as the page renders it. `post` is None only for a POST no longer listed.
    `campaigns` are the brand's (anything with `id`, `name`, `color`)."""
    if post is None:
        post = PostOptionVM(
            post_id=item.post_id,
            title="Publicación no disponible",
            caption_excerpt="",
            thumbnail_url="",
            category_label="",
            approval_label="",
            approval_tone="neutral",
            detail_href="",
        )
    chosen = set(item.connection_ids)
    accounts = [c for c in connections if c.id in chosen and c.compatible]
    tag_set = set(item.tag_ids)
    repeats = item.repeat and not reschedule and not item.now
    series = series_preview(
        item.date,
        repeat=repeats,
        mode=REPEAT_BY_COUNT,
        count=series_weeks(item.repeat_count),
        until_iso="",
        weekdays=list(item.repeat_days),
    )
    chip = next((c for c in post.outputs if c.port == item.output_port), None)
    if chip is not None:
        key, label = chip.kind, chip.kind_label
        destinations = chip.destinations
    elif post.has_outputs and not item.output_port:
        key, label, _icon = post_kind(has_outputs=True)
        destinations = []
    else:
        key, label = post.kind, post.kind_label
        destinations = post.destinations
    dest = item.destination
    chosen = next((d for d in destinations if d.key == dest), None)
    too_long = not reschedule and chosen is not None and chosen.too_long
    unknown_length = not reschedule and chosen is not None and chosen.length_unknown
    mock = {"reel": "reel", "story": "story"}.get(dest, "carousel" if key == "carousel" else "post")
    aspect = {"reel": "9 / 16", "story": "9 / 16", "carousel": "1 / 1"}.get(mock, "4 / 5")
    hour, minute = split_time(item.time)
    output_label = (
        chip.label if chip else (output_long_label(item.output_port) if item.output_port else "")
    )
    value = campaign_value(item, post)
    current = post.campaign_id or CAMPAIGN_NONE
    known = {c.id: c for c in campaigns}
    if value == CAMPAIGN_NEW:
        chosen_name, chosen_color = item.new_campaign_name.strip(), item.new_campaign_color
    elif value in known:
        chosen_name, chosen_color = known[value].name, known[value].color
    else:
        chosen_name, chosen_color = "", ""
    changed = not reschedule and value != current
    error = plan_item_error(
        item,
        post=post,
        accounts=accounts,
        series=series,
        today_iso=today_iso,
        now_hhmm=now_hhmm,
        reschedule=reschedule,
        destinations=None if reschedule else destinations,
    )
    campaign_fields = {
        "current_campaign_name": post.campaign_name,
        "current_campaign_color": post.campaign_color,
        "campaign_value": value,
        "chosen_campaign_name": chosen_name,
        "chosen_campaign_color": chosen_color,
        "campaign_changed": changed,
        "campaign_warning": campaign_warning(post.event_count) if changed else "",
        "creating_campaign": value == CAMPAIGN_NEW and not reschedule,
        "new_campaign_name": item.new_campaign_name,
        "new_campaign_color": item.new_campaign_color,
    }
    return PlanRowVM(
        post_id=item.post_id,
        title=post.title,
        caption_excerpt=post.caption_excerpt,
        thumbnail_url=post.thumbnail_url,
        grid_url=post.grid_url or post.thumbnail_url,
        video_url=post.video_url,
        kind=key,
        kind_label=label,
        aspect=aspect,
        media_label=media_label(post, item.output_port),
        temperature=post.temperature,
        temperature_label=post.temperature_label,
        temperature_hint=post.temperature_hint,
        date=item.date,
        time=item.time,
        hour12=str(hour % 12 or 12),
        minute=f"{minute:02d}",
        meridiem="am" if hour < 12 else "pm",
        when_label=NOW_LABEL if item.now else when_label(item.date, item.time),
        day_label=when_label(item.date, item.time).split(" · ")[0],
        time_label=time_label(item.time),
        connection_ids=list(item.connection_ids),
        tag_ids=list(item.tag_ids),
        accounts=accounts,
        tags=[t for t in tags if t.id in tag_set],
        first_account=accounts[0].label if accounts else "tu_cuenta",
        output_port=item.output_port,
        output_label=output_label,
        outputs=[] if reschedule else list(post.outputs),
        has_outputs=post.has_outputs and not reschedule,
        repeat=repeats,
        repeat_count=series_weeks(item.repeat_count),
        series=series,
        event_count=max(series.count, 1) * len(accounts),
        note=chip.note if chip else post.readiness_note,
        error=error,
        destination=dest,
        destination_label=DESTINATION_LABELS.get(dest, ""),
        destinations=[] if reschedule else list(destinations),
        destination_warning=chosen.warning if chosen is not None else "",
        mock=mock,
        repeat_days=list(item.repeat_days),
        now=item.now,
        other_date_note="" if reschedule else other_date_note(post, series=series.enabled),
        accounts_line=accounts_line(accounts),
        sale_line=sale_line(
            item.date,
            item.time,
            accounts,
            today_iso=today_iso,
            now=item.now,
            button=SUBMIT_RESCHEDULE if reschedule else SUBMIT_ASSIGN,
        ),
        needs_more=error not in _WHEN_ERRORS or too_long,
        story_too_long=too_long,
        story_length_unknown=unknown_length,
        video_duration=chosen.duration_label if too_long and chosen is not None else "",
        **campaign_fields,
    )


def _day_and_hour(day_iso: str, at: str) -> str:
    """ "el jueves 29 de octubre a las 7:00 p. m." («a la 1:…»); "" without a valid date."""
    try:
        day = date.fromisoformat(day_iso)
    except ValueError:
        return ""
    hour, _minute = split_time(at)
    article = "a la" if hour % 12 == 1 else "a las"
    weekday = _WEEKDAYS_LONG[day.weekday()].lower()
    month = _MONTHS_LONG[day.month - 1]
    return f"el {weekday} {day.day} de {month} {article} {time_label(at)}"


def scheduled_message(
    *, created: int, day_iso: str, at: str, reschedule: bool, now: bool = False
) -> str:
    """m-24842983 (N3): the confirmation after «Programar» says the day and the hour —
    «Publicación programada para el jueves 29 de octubre a las 7:00 p. m.». With several
    pieces it names the first one out. No final period: «p. m.» already ends it.
    m-24842985: a plan made only of «Ahora» says when that is — in the next minutes."""
    when = _day_and_hour(day_iso, at)
    if now:
        if reschedule:
            return "Publicación reprogramada: sale en unos minutos"
        if created == 1:
            return "Publicación programada: sale en unos minutos"
        return f"{created} publicaciones programadas: salen en unos minutos"
    if reschedule:
        head = "Publicación reprogramada"
    elif created == 1:
        head = "Publicación programada"
    else:
        return f"{created} publicaciones programadas" + (
            f". La primera sale {when}" if when else ""
        )
    return head + (f" para {when}" if when else "")


#: m-24842984: the toast after «Aprobar» when the publication cannot go out as planned —
#: the panel's own note says what is missing (an account, the media, an expired hour).
APPROVED_CHECK_TOAST = "Publicación aprobada. Aquí arriba te decimos qué falta para que salga."


def _when_phrase(day_iso: str, at: str) -> str:
    """«el lunes 28 de septiembre a las 3:00 p. m.» («a la 1:…»); "" without a valid date."""
    try:
        day = date.fromisoformat(day_iso)
    except ValueError:
        return ""
    hour, _minute = split_time(at)
    article = "a la" if hour % 12 == 1 else "a las"
    weekday = _WEEKDAYS_LONG[day.weekday()].lower()
    month = _MONTHS_LONG[day.month - 1]
    return f"el {weekday} {day.day} de {month} {article} {time_label(at)}"


def review_line(day_iso: str, at: str, *, expired: bool = False, publish_note: str = "") -> str:
    """m-24842984: the event panel of a publication still in review — «Nada sale sin tu
    aprobación. Si la apruebas, sale el lunes 28 de septiembre a las 3:00 p. m.». Only
    the first sentence when the hour is gone (expired: approving alone does not bring it
    back), unknown, or something else is missing (`publish_note`: the media, the text) —
    N13, never an hour approving alone will not keep. The panel also drops the second
    sentence when no account can publish. No final period after «p. m.»."""
    when = "" if expired or publish_note else _when_phrase(day_iso, at)
    if not when:
        return REVIEW_NOTHING_WITHOUT_YOU
    return f"{REVIEW_NOTHING_WITHOUT_YOU} Si la apruebas, sale {when}"


def approved_toast(detail: EventDetailVM, auto_publish: str) -> str:
    """m-24842984: what «Aprobar» says once the panel is read again. The day and hour
    only when the publication will really go out then — approved and ready, still
    scheduled, not expired, and the worker able to publish (N13: the same conditions as
    the panel's «Aprobada por ti: sale …» line); otherwise, look at what is missing."""
    goes_out = (
        detail.approval_tone == "ok"
        and detail.status_tone == "info"
        and not detail.expired
        and auto_publish == AUTO_PUBLISH_ACTIVE
        and detail.approved_line != ""
    )
    return detail.approved_line if goes_out else APPROVED_CHECK_TOAST


def approved_line(day_iso: str, at: str) -> str:
    """N13 (m-24842959): what the event panel says of an approved, scheduled publication —
    «Aprobada por ti: sale el lunes 28 de septiembre a las 3:00 p. m.» («a la 1:…»).
    "" without a valid date; no final period, «p. m.» already ends the sentence. The
    owner approved it; Qualify never publishes on its own."""
    when = _when_phrase(day_iso, at)
    return f"Aprobada por ti: sale {when}" if when else ""
