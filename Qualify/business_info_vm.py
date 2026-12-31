"""«Datos de tu negocio» (m-25017300): the screen's texts and pure rules. No Reflex, no I/O.

Every text of a week that «Así sale en tus imágenes» or the cards show comes from
`qualify_api.business_info` (the same functions the images use); this module only places it.

A week is `{weekday (1 = Monday): [(opens, closes), …]}` with «HH:MM» strings. A day that
is not in it is closed; `("00:00", "00:00")` is 24 hours.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import time
from urllib.parse import parse_qs, urlsplit

from qualify_api.business_info import (
    HoursOverlap,
    HoursSameOpenClose,
    Shift,
    clock_text,
    day_name,
    day_short_name,
    days_text,
    hours_groups,
    hours_sentence,
    piece_hours_text,
)

from .catalog_vm import CREATE_RETURN_PATH
from .chat_settings_vm import SETTINGS_CLOSED_ROUTE
from .nav_url import with_query

ROUTE = "/brand/negocio"
TITLE = "Datos de tu negocio"
SUBTITLE = "Escríbelos una vez y tus imágenes los muestran bien."
BACK_TO_BRAND = "Tu marca"
PROFILE_HREF = with_query("/chats/ajustes/whatsapp/perfil", volver=ROUTE)

VIEW_SUMMARY = ""
VIEW_HOURS = "horario"
VIEW_ADDRESS = "direccion"
VIEW_PAYMENTS = "pagos"
VIEW_WEBSITE = "web"
VIEWS = (VIEW_HOURS, VIEW_ADDRESS, VIEW_PAYMENTS, VIEW_WEBSITE)
#: «Horario, menú y más» (m-25042561): its list and the screen of each datum.
DATA_RETURN_PATHS = (
    "/create/datos",
    *(f"/create/datos/{d}" for d in ("horario", "ubicacion", "pagos", "contacto", "menu")),
)
HOURS_STEPS = 3
MAX_RANGES = 3
ALL_DAY = ("00:00", "00:00")

#: What the image layouts take (`layer_spec` catalog, «info_value»): the square one 44
#: letters, every other one 60.
SQUARE_LIMIT = 44
IMAGE_LIMIT = 60
MAX_ADDRESS = 256
MAX_REFERENCE = 120

NO_SESSION = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."
LOAD_FAILED = "No pudimos cargar los datos de tu negocio. Toca «Reintentar» en un momento."
AFTER_CHANGE = "Vale para lo que crees desde ahora. Lo que ya creaste no cambia."
SAVE_AND_RETURN = "Guardar y volver"
MENU_NOTICE = "Tu menú de WhatsApp no cambia solo. Si ahí dices tu horario, cámbialo también."
SEE_MENU = "Ver mi menú"
MENU_HREF = "/chats/ajustes/whatsapp"

# -- hours --------------------------------------------------------------------------------

DAYS_TITLE = "¿Qué días abres?"
DAYS_GROUP = "Días que abres"
DAYS_HELP = "Los que no marques salen como cerrados."
ALL_DAYS = "Marcar todos los días"
NO_DAYS = "Marca al menos un día."
TIMES_TITLE = "¿A qué hora abres y cierras?"
REVIEW_TITLE = "Revisa tu horario"
TITLES = (DAYS_TITLE, TIMES_TITLE, REVIEW_TITLE)
ALL_DAY_LABEL = "Abrimos las 24 horas"
SPLIT_QUESTION = "¿Cierras un rato y vuelves a abrir?"
ADD_RANGE = "Agregar otro horario"
RANGES_FULL = "Puedes poner hasta 3 horarios por día."
DIFFERENT_DAY = "Si un día es distinto, lo cambias en el paso siguiente."
RANGE_TITLES = ("Primer horario", "Segundo horario", "Tercer horario")
_RANGE_ORDINALS = ("primer horario", "segundo horario", "tercer horario")
CLOSED = "Cerrado"
PREVIEW_LABEL = "Así sale en tus imágenes"
LONG_SQUARE = "Es largo para la imagen cuadrada: ahí no sale. En las verticales sí."
LONG_EVERY = (
    "Es largo para una imagen: no sale en ninguna. Se guarda igual, y así ninguna imagen "
    "dice otra hora."
)
SAVE_HOURS = "Guardar horario"
REMOVE_HOURS = "Quitar mi horario"
REMOVE_HOURS_TITLE = "¿Quitar tu horario?"
REMOVE_HOURS_BODY = "Tus imágenes nuevas dejan de mostrarlo. Las que ya creaste no cambian."
REMOVE_HOURS_CONFIRM = "Quitar horario"
OPEN_THIS_DAY = "Abrimos este día"
ALSO_USE = "Usar este horario también en"
DONE = "Listo"
MISSING_TIME = "Elige la hora de apertura y la de cierre."
SAME_TIME = (
    "La hora de apertura y la de cierre son iguales. Cambia una de las dos o marca "
    "«Abrimos las 24 horas»."
)
ALL_CLOSED = (
    "Deja al menos un día abierto. Si ya no quieres mostrar tu horario, toca «Quitar mi horario»."
)
HOURS_SAVE_FAILED = "No pudimos guardar tu horario. Tus cambios siguen aquí: vuelve a intentarlo."
HOURS_REMOVE_FAILED = "No pudimos quitar tu horario. Sigue guardado: vuelve a intentarlo."
ALSO_CLOSE = "Cerrar también"
HOURS_SAVED = "Listo: guardamos tu horario."
HOURS_SAVED_OLD = (
    "Listo: guardamos tu horario. Tienes publicaciones con el anterior: revísalas en "
    "«Datos de tu negocio»."
)
HOURS_REMOVED = "Listo: quitamos tu horario."
DISCARD_HOURS = "Tienes cambios sin guardar en tu horario."

Week = dict[int, list[tuple[str, str]]]


@dataclass(frozen=True)
class Choice:
    value: str
    label: str


@dataclass(frozen=True)
class RangeVM:
    """One «Abre / Cierra» pair on screen."""

    index: int
    title: str
    opens: str
    closes: str
    opens_name: str
    closes_name: str
    opens_id: str
    closes_id: str
    notice: str
    removable: bool
    opens_choices: list[Choice] = field(default_factory=list)
    closes_same_day: list[Choice] = field(default_factory=list)
    closes_next_day: list[Choice] = field(default_factory=list)


@dataclass(frozen=True)
class DayVM:
    """One row of «Revisa tu horario»."""

    weekday: int
    name: str
    text: str
    button_name: str
    button_id: str
    marked: bool


@dataclass(frozen=True)
class DayPick:
    """One day card of step 1, or one «también en» box."""

    weekday: int
    short: str
    name: str
    on: bool


def parse_time(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def _minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


HALF_HOURS = tuple(_hhmm(m) for m in range(0, 24 * 60, 30))


def _label(value: str, uy: bool) -> str:
    return clock_text(parse_time(value), twenty_four_hour=uy)


def opens_choices(current: str, uy: bool) -> list[Choice]:
    """Every half hour, plus a saved time that is not one (11:15), in its place."""
    values = sorted({*HALF_HOURS, *([current] if current else [])})
    return [Choice(v, _label(v, uy)) for v in values]


def closes_choices(opens: str, current: str, uy: bool) -> tuple[list[Choice], list[Choice]]:
    """(same day, «Al día siguiente»): from half an hour after `opens` and round the clock,
    never `opens` itself. Without `opens` there is nothing to close."""
    if not opens:
        return [], []
    start = _minutes(opens)
    values = {*HALF_HOURS, *([current] if current else [])}
    ordered = sorted(values - {opens}, key=lambda v: (_minutes(v) - start) % (24 * 60))
    same = [Choice(v, _label(v, uy)) for v in ordered if _minutes(v) > start]
    following = [Choice(v, _label(v, uy)) for v in ordered if _minutes(v) < start]
    return same, following


def crosses_midnight(opens: str, closes: str) -> bool:
    return bool(opens and closes) and _minutes(closes) < _minutes(opens)


def keeps_closing(old_opens: str, new_opens: str, closes: str) -> str:
    """«Cierra» after «Abre» changed: emptied when it equals the new opening, or when a
    same-day closing would turn into the next day."""
    if not closes or closes == new_opens:
        return ""
    if old_opens and not crosses_midnight(old_opens, closes):
        return "" if crosses_midnight(new_opens, closes) else closes
    return closes


def next_day_notice(opens: str, closes: str, uy: bool) -> str:
    if closes == "00:00" or not crosses_midnight(opens, closes):
        return ""
    text = _label(closes, uy)
    hour = parse_time(closes).hour
    if text == "mediodía":
        when = "al mediodía"
    elif (hour if uy else hour % 12) == 1:
        when = f"a la {text}"
    else:
        when = f"a las {text}"
    return f"Cierras {when} del día siguiente."


def range_vms(
    ranges: Sequence[tuple[str, str]], *, uy: bool, subject: str, prefix: str
) -> list[RangeVM]:
    """`subject` names the days in the selects' spoken names («martes a domingo»)."""
    split = len(ranges) > 1
    out: list[RangeVM] = []
    for index, (opens, closes) in enumerate(ranges):
        same, following = closes_choices(opens, closes, uy)
        about = f"{_RANGE_ORDINALS[index]}" if split else subject
        out.append(
            RangeVM(
                index=index,
                title=RANGE_TITLES[index] if split else "",
                opens=opens,
                closes=closes,
                opens_name=f"Abre, {about}",
                closes_name=f"Cierra, {about}",
                opens_id=f"{prefix}-abre-{index}",
                closes_id=f"{prefix}-cierra-{index}",
                notice=next_day_notice(opens, closes, uy),
                removable=index > 0,
                opens_choices=opens_choices(opens, uy),
                closes_same_day=same,
                closes_next_day=following,
            )
        )
    return out


def week_from_shifts(shifts: Sequence[Shift]) -> Week:
    week: Week = {}
    for shift in sorted(shifts, key=lambda s: (s.weekday, s.opens_at)):
        week.setdefault(shift.weekday, []).append(
            (f"{shift.opens_at:%H:%M}", f"{shift.closes_at:%H:%M}")
        )
    return week


def shifts_from_week(week: Mapping[int, Sequence[tuple[str, str]]]) -> list[Shift]:
    """The complete ranges as `Shift`s (an incomplete one raises `ValueError`)."""
    return [
        Shift(day, parse_time(opens), parse_time(closes))
        for day in sorted(week)
        for opens, closes in week[day]
    ]


def merged_week(entry: Week, form: Week, current: Week) -> Week:
    """The week to write when the one saved may have changed since the form opened
    (another tab): a day the owner changed goes as written, every other one as it is now.
    A form that started with no week is written as it is."""
    if not entry:
        return dict(form)
    merged: Week = {}
    for day in range(1, 8):
        source = form if form.get(day) != entry.get(day) else current
        if day in source:
            merged[day] = list(source[day])
    return merged


def complete(ranges: Sequence[tuple[str, str]]) -> bool:
    return bool(ranges) and all(opens and closes for opens, closes in ranges)


def common_ranges(week: Week) -> list[tuple[str, str]]:
    """The ranges most days share: what step 2 shows for a saved week."""
    groups = hours_groups(shifts_from_week(week))
    if not groups:
        return [("", "")]
    best = max(groups, key=lambda g: len(g.days))
    return [(f"{a:%H:%M}", f"{b:%H:%M}") for a, b in best.ranges]


def day_text(ranges: Sequence[tuple[str, str]], uy: bool) -> str:
    """One day in «Revisa tu horario»."""
    if not ranges:
        return CLOSED
    if list(ranges) == [ALL_DAY]:
        return "24 horas"
    return " y ".join(
        f"{_label(a, uy)} a {_label(b, uy)}" if a and b else MISSING_TIME for a, b in ranges
    )


def day_rows(week: Week, *, uy: bool, marked: Sequence[int]) -> list[DayVM]:
    return [
        DayVM(
            weekday=day,
            name=day_name(day).capitalize(),
            text=day_text(week.get(day, []), uy),
            button_name=f"Cambiar el horario del {day_name(day)}",
            button_id=f"negocio-dia-{day}",
            marked=day in marked,
        )
        for day in range(1, 8)
    ]


def day_picks(chosen: Sequence[int], *, skip: int = 0) -> list[DayPick]:
    return [
        DayPick(day, day_short_name(day).capitalize(), day_name(day), day in chosen)
        for day in range(1, 8)
        if day != skip
    ]


def preview_text(shifts: Sequence[Shift], uy: bool) -> str:
    """Exactly what the images read (`creative.layer_store.load_business_facts`)."""
    return piece_hours_text(shifts, twenty_four_hour=uy) or ""


def hours_length_notice(text: str) -> str:
    if len(text) > IMAGE_LIMIT:
        return LONG_EVERY
    return LONG_SQUARE if len(text) > SQUARE_LIMIT else ""


def hours_summary(shifts: Sequence[Shift], uy: bool) -> str:
    """The card's words: the open days, then the closed ones («Lunes, cerrado.»)."""
    sentence = hours_sentence(shifts, twenty_four_hour=uy)
    if not sentence:
        return ""
    open_days = {s.weekday for s in shifts}
    closed = [d for d in range(1, 8) if d not in open_days]
    if not closed:
        return sentence
    stop = "" if sentence.endswith(".") else "."
    return f"{sentence}{stop} {days_text(closed).capitalize()}, cerrado."


def hours_refusal(exc: BaseException) -> str:
    """The owner's words for a refused week."""
    if isinstance(exc, HoursSameOpenClose):
        return SAME_TIME
    message = getattr(exc, "message", "")
    return message if isinstance(message, str) and message else HOURS_SAVE_FAILED


def refused_days(exc: BaseException) -> list[int]:
    return list(exc.days) if isinstance(exc, HoursOverlap) else []


# -- address ------------------------------------------------------------------------------

ADDRESS_TITLE = "¿Dónde está tu negocio?"
ADDRESS_LABEL = "Dirección"
ADDRESS_PLACEHOLDER = "Calle 10 # 5-20, Centro"
ADDRESS_HELP = "Con barrio o centro comercial."
REFERENCE_LABEL = "Referencia (opcional)"
REFERENCE_PLACEHOLDER = "Frente al parque"
REFERENCE_HELP = "No sale en la imagen."
SAVE_ADDRESS = "Guardar dirección"
REMOVE_ADDRESS = "Quitar mi dirección"
REMOVE_ADDRESS_TITLE = "¿Quitar tu dirección?"
REMOVE_ADDRESS_CONFIRM = "Quitar dirección"
REMOVE_ADDRESS_BODY = (
    "Tus imágenes nuevas dejan de mostrarla. Las que ya creaste no cambian. Tu WhatsApp "
    "sigue igual."
)
REMOVE_ADDRESS_FALLBACK = (
    "Tus imágenes nuevas mostrarán la de tu WhatsApp. Las que ya creaste no cambian. Tu "
    "WhatsApp sigue igual."
)
ADDRESS_LONG_SQUARE = "Es larga para la imagen cuadrada: ahí no sale. En las verticales sí."
ADDRESS_LONG_EVERY = (
    "Es larga para una imagen: no sale en ninguna. Déjala en 60 letras y pasa el resto a la "
    "referencia."
)
ADDRESS_SAVE_FAILED = (
    "No pudimos guardar tu dirección. Lo que escribiste sigue aquí: vuelve a intentarlo."
)
ADDRESS_REMOVE_FAILED = "No pudimos quitar tu dirección. Sigue guardada: vuelve a intentarlo."
WRITE_ADDRESS = "Escribe tu dirección."
ADDRESS_SAVED = "Listo: guardamos tu dirección."
ADDRESS_SAVED_OLD = (
    "Listo: guardamos tu dirección. Tienes publicaciones con la anterior: revísalas en "
    "«Datos de tu negocio»."
)
ADDRESS_REMOVED = "Listo: quitamos tu dirección."
DISCARD_ADDRESS = "Tienes cambios sin guardar en tu dirección."
BROUGHT_FROM_WHATSAPP = "Trajimos la de tu WhatsApp. Revísala y guárdala."
USE_WHATSAPP = "Usar la de mi WhatsApp"
FROM_WHATSAPP = "Es la de tu WhatsApp. Tus imágenes la usan mientras no pongas otra aquí."
SEE_PROFILE = "Ver mi perfil de WhatsApp"


def one_line(value: str) -> str:
    """As the service keeps it: one line, single spaces."""
    return " ".join((value or "").split())


def address_length_notice(value: str) -> str:
    length = len(one_line(value))
    if length > IMAGE_LIMIT:
        return ADDRESS_LONG_EVERY
    return ADDRESS_LONG_SQUARE if length > SQUARE_LIMIT else ""


def _comparable(value: str) -> str:
    plain = "".join(
        c if c.isalnum() else " "
        for c in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(c)
    )
    return " ".join(plain.split())


@dataclass(frozen=True)
class Line:
    """A WhatsApp number of the business, oldest first, and the address of its profile."""

    phone: str
    address: str


def whatsapp_address(lines: Sequence[Line]) -> str:
    """The one the images use when the business has none of its own: the first number's."""
    return lines[0].address if lines else ""


def difference_note(address: str, lines: Sequence[Line]) -> str:
    """Said when a number's profile shows another address than the one saved here."""
    if not address:
        return ""
    for line in lines:
        if line.address and _comparable(line.address) != _comparable(address):
            which = f" {line.phone}" if len(lines) > 1 and line.phone else ""
            return (
                f"En tu WhatsApp{which} sale otra dirección: «{line.address}». Tus imágenes "
                "usan la de aquí."
            )
    return ""


def other_whatsapp_address(address: str, lines: Sequence[Line]) -> str:
    """What «Usar la de mi WhatsApp» writes into the field ("" = no button)."""
    for line in lines:
        if line.address and _comparable(line.address) != _comparable(address):
            return line.address
    return ""


# -- website ------------------------------------------------------------------------------

WEBSITE_CARD_TITLE = "Página web (opcional)"
NO_WEBSITE = "Todavía no la has puesto. Tu publicación de contacto sale sin ella."
ADD_WEBSITE = "Agregar mi página web"
CHANGE_WEBSITE = "Cambiar mi página web"
WEBSITE_TITLE = "¿Cuál es tu página web?"
WEBSITE_LABEL = "Página web"
WEBSITE_PLACEHOLDER = "minegocio.com"
WEBSITE_HELP = (
    "Sale en tu publicación de contacto. Para ver cuántas personas la visitan, ve a Resultados."
)
#: Room for a pasted address with its scheme; the 60 of the image are checked on save.
MAX_WEBSITE_INPUT = 300
SAVE_WEBSITE = "Guardar página web"
REMOVE_WEBSITE = "Quitar mi página web"
REMOVE_WEBSITE_TITLE = "¿Quitar tu página web?"
REMOVE_WEBSITE_BODY = (
    "Tus publicaciones de contacto nuevas dejan de mostrarla. Las que ya creaste no cambian."
)
REMOVE_WEBSITE_CONFIRM = "Quitar página web"
WEBSITE_SAVE_FAILED = (
    "No pudimos guardar tu página web. Lo que escribiste sigue aquí: vuelve a intentarlo."
)
WEBSITE_REMOVE_FAILED = "No pudimos quitar tu página web. Sigue guardada: vuelve a intentarlo."
WEBSITE_SAVED = "Listo: guardamos tu página web."
WEBSITE_SAVED_OLD = (
    "Listo: guardamos tu página web. Tienes publicaciones con la anterior: revísalas en "
    "«Datos de tu negocio»."
)
WEBSITE_REMOVED = "Listo: quitamos tu página web."
DISCARD_WEBSITE = "Tienes cambios sin guardar en tu página web."


# -- payments -----------------------------------------------------------------------------

PAYMENTS_TITLE = "Formas de pago"
NO_PAYMENTS = "Todavía no has puesto cómo te pagan. Tus imágenes no lo muestran."
NONE_OFFERED = "Todas tus formas de pago están apagadas. Tus imágenes no las muestran."
NO_NUMBER_EMPTY_TITLE = "Todavía no has puesto cómo te pagan"
NO_NUMBER_EMPTY_TEXT = (
    "Agrégalo y tus imágenes lo muestran. Cuando conectes tu WhatsApp, tus clientes "
    "también lo ven al pedir."
)


def payments_summary(methods: Sequence[tuple[str, bool]]) -> str:
    """(name, offered) pairs → the card's line."""
    offered = " · ".join(name for name, active in methods if active and name)
    if offered:
        return offered
    return NONE_OFFERED if methods else NO_PAYMENTS


# -- the address bar ----------------------------------------------------------------------


def returns_to_post(return_to: str) -> bool:
    """«Guardar y volver»: only Crear, the data publications and «Cuando estás cerrado»
    (an allow-list)."""
    path = return_to.split("?")[0]
    return path in (CREATE_RETURN_PATH, SETTINGS_CLOSED_ROUTE) or return_to in DATA_RETURN_PATHS


def address_for(view: str, step: int = 0, return_to: str = "") -> str:
    return with_query(ROUTE, dato=view, paso=str(step) if step else "", volver=return_to)


def params_of(href: str) -> dict[str, str]:
    """The query of the live address a history lease carries."""
    return {k: v[0] for k, v in parse_qs(urlsplit(href or "").query).items() if v}


def push_script(url: str) -> str:
    """A new «atrás» step, counting how deep inside the screen it is."""
    target = json.dumps(url)
    return (
        f"if (window.location.pathname + window.location.search !== {target}) "
        "window.history.pushState({ ...window.history.state,"
        " qPrevHref: window.location.pathname + window.location.search,"
        " qNegocio: (window.history.state?.qNegocio || 0) + 1 }, '', "
        f"{target});"
    )


def to_summary_script(return_to: str = "") -> str:
    """Back to the summary, consuming every entry the screen added (so «atrás» never
    reopens what was just saved). The visit may have started on an editor's own address:
    that entry is rewritten to the summary's, before the page reads it."""
    target = json.dumps(address_for(VIEW_SUMMARY, return_to=return_to))
    return (
        "(() => { const fix = () => {"
        " if (new URL(window.location.href).searchParams.has('dato'))"
        f" window.history.replaceState(window.history.state, '', {target}); }};"
        " const n = window.history.state?.qNegocio || 0;"
        " if (n > 0) { window.addEventListener('popstate', fix, { once: true });"
        " window.history.go(-n); return; }"
        " fix(); })();"
    )


def return_script(url: str) -> str:
    """Back to the screen that sent the owner here, leaving behind every entry this one
    added, so the phone's «atrás» over it never reopens an editor. Opened on its own
    address (nothing before it), the address is replaced."""
    return (
        "(() => { const s = window.history.state || {};"
        " if ((s.idx || 0) > 0) window.history.go(-((s.qNegocio || 0) + 1));"
        f" else window.location.replace({json.dumps(url)}); }})();"
    )


def show_script(element_id: str, focus_id: str = "") -> str:
    """Bring `element_id` whole into view, under the fixed head, and focus `focus_id`
    (else the element itself) — on a phone too: none of these opens the keyboard. After a
    moment, so a closing dialog does not take the focus back."""
    return (
        "window.setTimeout(() => {"
        f" const e = document.getElementById({json.dumps(element_id)});"
        " if (e) e.scrollIntoView({ block: 'center' });"
        f" const f = document.getElementById({json.dumps(focus_id or element_id)});"
        " if (f) f.focus({ preventScroll: true });"
        "}, 250);"
    )


# -- the posts that already exist (§7) ------------------------------------------------------


@dataclass(frozen=True)
class StaleLink:
    label: str
    href: str


@dataclass(frozen=True)
class StaleNotice:
    """ "" = nothing unpublished shows the old datum."""

    text: str = ""
    links: list[StaleLink] = field(default_factory=list)


def stale_notice(datum: str, *, week: int, pending: int, approved: int) -> StaleNotice:
    """`datum` is «horario», «dirección», «contacto»…."""
    total = week + pending + approved
    if not total:
        return StaleNotice()
    if total == 1:
        text = (
            f"1 publicación sin publicar muestra tu {datum} anterior. Revísala antes de que salga."
        )
    else:
        text = (
            f"{total} publicaciones sin publicar muestran tu {datum} anterior. "
            "Revísalas antes de que salgan."
        )
    places = (
        (week, "Tu semana", "/planner"),
        (pending, "Por aprobar", "/drafts"),
        (approved, "Aprobados", "/aprobados"),
    )
    return StaleNotice(text, [StaleLink(f"{n} en {name}", href) for n, name, href in places if n])
