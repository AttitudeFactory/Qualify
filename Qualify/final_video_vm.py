"""«Tu video completo» of a video by parts (m-24921084, `docs/ux-video-por-planos.md`
§3e and §4): plain-language words and states for the card under the parts list. Pure —
no state, provider, session or database object.

It reads the backend's `qualify_api.creative.final_video.FinalVideo` through the small
`FinalVideoFacts` protocol (attribute names only), so this module never imports the
join machinery. The month's video is counted in SECONDS (ADR 44 F1 = (b), VE-21): every
«videos del mes» of the UX copy reads «segundos de video del mes» here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .creative_vm import (
    renewal_day_label,
)

# the backend's `JoinState` / `Blocker` values (strings: no import of the backend)
WAITING = "waiting"
JOINING = "joining"
REJOINING = "rejoining"
READY = "ready"
FAILED = "failed"
APPROVED = "approved"
PURGED = "purged"
DISCARDED = "discarded"

TITLE = "Tu video completo"
PREVIEW_BADGE = "Vista previa"
JOINING_WORD = "Juntando"
JOINING_TEXT = "Juntando tus partes…"
FAILED_WORD = "No salió"
PREVIEW_TEXT = (
    "Es una vista previa en calidad baja, para que decidas rápido. Al aprobarla "
    "preparamos cada parte en alta calidad y las juntamos."
)
APPROVE_LABEL = "Aprobar"
JOIN_FAILED_TEXT = (
    "No pudimos juntar tus partes. Siguen guardadas y no se descontó nada. Toca «Juntar otra vez»."
)
REJOIN_LABEL = "Juntar otra vez"
#: `qualify_api.creative.parts.DISCARDED_PARENT_TEXT`
DISCARDED_TEXT = "Descartaste esta publicación. Para tener otro video, crea otra publicación."
#: `qualify_api.creative.parts.PURGED_PARENT_TEXT` (founder's text, m-24921069) — the
#: same words, kept equal by a test
PURGED_TEXT = (
    "Los archivos de este video ya se borraron, así que ya no puedes cambiar sus partes. "
    "Crea un video nuevo para empezar otra vez."
)
#: every part has its vista previa and the joined one is on its way (copy propuesto)
APPROVE_WAIT_JOIN_HINT = "Disponible cuando terminemos de juntar tus partes."

_WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MONTHS = (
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


class VideoUseFacts(Protocol):
    uses: int
    quota: int
    left: int
    unlimited: bool
    in_seconds: bool
    renews_on: date | None


class PreviewUseFacts(Protocol):
    uses: int
    left: int
    quota: int
    unlimited: bool
    renews_on: date | None


class FinalVideoFacts(Protocol):
    """What the card reads of the backend's `FinalVideo`."""

    @property
    def state(self) -> str: ...
    @property
    def seconds(self) -> int: ...
    @property
    def planned(self) -> int: ...
    @property
    def can_approve(self) -> bool: ...
    @property
    def blocker(self) -> str | None: ...
    @property
    def expires_at(self) -> datetime | None: ...
    @property
    def expired_parts(self) -> tuple[int, ...]: ...
    @property
    def failed_parts(self) -> tuple[int, ...]: ...
    @property
    def redo_parts(self) -> tuple[int, ...]: ...
    @property
    def video_use(self) -> VideoUseFacts | None: ...
    @property
    def recreate_use(self) -> PreviewUseFacts | None: ...


@dataclass(frozen=True)
class FinalVideoCardVM:
    header: str  # «Tu video completo · 18 s · Vista previa»
    title: str
    seconds_label: str  # «18 s»
    badge: str  # «Vista previa»
    pill_word: str  # «Juntando» / «No salió» / "" (no pill)
    pill_tone: str  # `signal_pill` tone: info / error / neutral
    status_text: str  # «Juntando tus partes…» / the join failure / purged / ""
    show_video: bool  # a joined preview to play (the earlier one while rejoining)
    preview_text: str
    deadline_text: str  # «Apruébalo antes del jueves 6 de noviembre para tener el video final.»
    approve_visible: bool
    approve_label: str
    approve_enabled: bool
    approve_hint: str  # why it is off, beside the button ("" when on)
    quota_text: str  # «Al aprobar usas 15 de tus 40 segundos de video del mes. …»
    change_part_visible: bool
    rejoin_visible: bool
    rejoin_label: str
    recreate_visible: bool
    recreate_label: str  # «Crear la parte 3 otra vez» / «Crear las partes 2 y 3 otra vez»
    recreate_text: str  # «Crea otra vez la parte 3. Usa 1 vista previa. Te quedan 9 …»
    expired_text: str = ""  # the ONE notice for every expired part ("" = none)
    expired_numbers: tuple[int, ...] = ()  # the parts that notice names (numbers shown)
    creating_text: str = ""  # «La parte 5 todavía se está creando.»
    unmade_text: str = ""  # «La parte 6 todavía no se creó.»
    create_visible: bool = False
    create_label: str = ""  # «Crear la parte 6» / «Crear las que faltan»
    create_text: str = ""  # «Crea la parte 6. Usa 1 vista previa.»
    charged_note: str = ""  # «La parte 1 ya está aprobada: no vuelve a contar.»


def seconds_header(seconds: int) -> str:
    """«Tu video completo · 18 s · Vista previa» (no length while it is unknown)."""
    if seconds > 0:
        return f"{TITLE} · {seconds} s · {PREVIEW_BADGE}"
    return f"{TITLE} · {PREVIEW_BADGE}"


def pill(state: str) -> tuple[str, str]:
    """The `signal_pill` (word, tone) of the card's header: «Juntando» (`info`) only
    while the parts are really being joined, «No salió» (`error`) when they could not
    be; none while waiting for the parts, once ready, approved or purged."""
    if state in (JOINING, REJOINING):
        return JOINING_WORD, "info"
    if state == FAILED:
        return FAILED_WORD, "error"
    return "", "neutral"


def local_day(moment: datetime, zone: str) -> datetime:
    """`moment` in the business's zone (UTC when the zone is unknown)."""
    try:
        return moment.astimezone(ZoneInfo(zone))
    except (ZoneInfoNotFoundError, ValueError):
        return moment


def deadline_text(expires_at: datetime | None, zone: str = "UTC") -> str:
    """«Apruébalo antes del jueves 6 de noviembre para tener el video final.» — the
    nearest of the parts' deadlines, in the business's zone ("" when unknown)."""
    if expires_at is None:
        return ""
    day = local_day(expires_at, zone)
    return (
        f"Apruébalo antes del {_WEEKDAYS[day.weekday()]} {day.day} de "
        f"{_MONTHS[day.month - 1]} para tener el video final."
    )


def parts_list(indexes: Sequence[int]) -> str:
    """«la parte 3» / «las partes 2 y 3» / «las partes 1, 2 y 4»."""
    if len(indexes) == 1:
        return f"la parte {indexes[0]}"
    head = ", ".join(str(i) for i in indexes[:-1])
    return f"las partes {head} y {indexes[-1]}"


def _and(clauses: Sequence[str]) -> str:
    """«a» / «a y b» / «a, b y c»."""
    if len(clauses) == 1:
        return clauses[0]
    return f"{', '.join(clauses[:-1])} y {clauses[-1]}"


def _creating(facts: FinalVideoFacts) -> tuple[int, ...]:
    # optional on the protocol: a reader without it simply says nothing of them
    return tuple(getattr(facts, "creating_parts", ()) or ())


def creating_text(indexes: Sequence[int]) -> str:
    """«La parte 5 todavía se está creando.» / «Las partes 3 y 5 todavía se están
    creando.» ("" when none)."""
    if not indexes:
        return ""
    what = parts_list(indexes)
    verb = "se está" if len(indexes) == 1 else "se están"
    return f"{what[0].upper()}{what[1:]} todavía {verb} creando."


def _can_change_any(facts: FinalVideoFacts) -> bool:
    """«Cambiar una parte» only when some part can change now (live test 2026-11-10: it
    offered parts «En fila»). A reader without `changeable_parts` keeps the button."""
    changeable = getattr(facts, "changeable_parts", None)
    return True if changeable is None else bool(changeable)


def _unmade(facts: FinalVideoFacts) -> tuple[int, ...]:
    return tuple(getattr(facts, "unmade_parts", ()) or ())


def unmade_text(indexes: Sequence[int]) -> str:
    """A part of the plan never created is not «being made» (visual review 2026-11-09):
    «La parte 6 todavía no se creó.» / «Las partes 6 y 7 todavía no se crearon.»"""
    if not indexes:
        return ""
    what = parts_list(indexes)
    verb = "se creó" if len(indexes) == 1 else "se crearon"
    return f"{what[0].upper()}{what[1:]} todavía no {verb}."


def create_label(indexes: Sequence[int]) -> str:
    """«Crear la parte 6» / «Crear las que faltan» ("" when none)."""
    if not indexes:
        return ""
    return f"Crear la parte {indexes[0]}" if len(indexes) == 1 else "Crear las que faltan"


def create_text(indexes: Sequence[int]) -> str:
    """Under «Crear la parte 6», naming the unit (one vista previa per part, as «Crear la
    parte 4 otra vez»): «Crea la parte 6. Usa 1 vista previa.»"""
    if not indexes:
        return ""
    verb = "Usa" if len(indexes) == 1 else "Usan"
    return f"Crea {parts_list(indexes)}. {verb} {_previews(len(indexes))}."


def approve_hint(facts: FinalVideoFacts) -> str:
    """Beside a disabled «Aprobar», EVERY reason in one sentence (visual review
    2026-11-09: naming only the expired part hid the one still being made): «Disponible
    cuando la parte 5 tenga su vista previa y crees otra vez la parte 4.» — the parts
    being made, those to change (failed or to redo), the expired ones. Otherwise «Disponible
    cuando las 4 partes tengan su vista previa.» or `APPROVE_WAIT_JOIN_HINT` (only the
    join missing). "" when on, approved, purged, or the join failed (its own message
    says what to do)."""
    blocker = None if facts.blocker is None else str(facts.blocker)
    if facts.can_approve or blocker in (None, APPROVED, PURGED, "join_failed"):
        return ""
    clauses = []
    creating = _creating(facts)
    if creating:
        verb = "tenga" if len(creating) == 1 else "tengan"
        clauses.append(f"{parts_list(creating)} {verb} su vista previa")
    unmade = _unmade(facts)
    if unmade:
        clauses.append(f"crees {parts_list(unmade)}")
    fix = sorted({*facts.failed_parts, *facts.redo_parts})
    if fix:
        clauses.append(f"decidas qué hacer con {parts_list(fix)}")
    if facts.expired_parts:
        clauses.append(f"crees otra vez {parts_list(facts.expired_parts)}")
    if clauses:
        return f"Disponible cuando {_and(clauses)}."
    if blocker == "joining":
        return APPROVE_WAIT_JOIN_HINT
    if facts.planned == 1:
        return "Disponible cuando la parte tenga su vista previa."
    return f"Disponible cuando las {facts.planned} partes tengan su vista previa."


#: Deivid, 2026-11-10: when parts approved before are not charged again, what approving
#: uses is shorter than the video — the sentence names what is still to approve, and
#: `charged_note` says which part does not count again.
_REMAINING_HEAD = "Lo que falta aprobar dura"


def quota_text(use: VideoUseFacts | None, seconds: int = 0) -> str:
    """Beside «Aprobar», in seconds, in THE words Deivid approved for the plan's step
    (UI-6, `reel_parts_vm.seconds_line` — reused, so the two never drift apart):
    «Este video dura 24 s y este mes te quedan 35 s de video. Al aprobarlo te quedarían
    11 s.»; short: «… Para aprobarlo, quita partes o espera al 1 de diciembre, cuando
    vuelven tus 40 segundos.»; nothing left: «… ya usaste tus 40 segundos de video de
    este mes. Para aprobarlo, espera al 1 de diciembre, cuando vuelven.» `seconds` is
    how long the video lasts (0 = unknown: what approving uses). When parts approved
    before make approving use less than that, the sentence is about what is left to
    approve («Lo que falta aprobar dura 20 s …», with `charged_note`). "" without a
    quota, with an unlimited plan, or when approving uses nothing."""
    from .reel_parts_vm import seconds_line  # noqa: PLC0415 — keeps this module light

    if use is None or use.unlimited or use.quota <= 0 or use.uses <= 0:
        return ""
    day = renewal_day_label(use.renews_on)
    lasts = seconds if seconds > 0 else use.uses
    if lasts > use.uses:  # approved parts are not charged again
        line = seconds_line(use.uses, use.uses, use.left, use.quota, renews=day)
        return line.replace("Este video dura", _REMAINING_HEAD, 1)
    return seconds_line(use.uses, lasts, use.left, use.quota, renews=day)


def charged_note(approved: Sequence[int], seconds: int, use: VideoUseFacts | None) -> str:
    """Why approving uses fewer seconds than the video lasts (UX, 2026-11-10): «La parte
    1 ya está aprobada y no gasta tus segundos otra vez.» — whenever a part was approved
    before (its seconds were charged then) and the month is counted: whether the rest
    fits, does not fit, or nothing is left. "" without approved parts, a quota, or with
    an unlimited plan. `seconds` is kept for the callers' signature."""
    del seconds  # the note no longer depends on the length (UX, 2026-11-10)
    if not approved or use is None or use.unlimited or use.quota <= 0:
        return ""
    what = parts_list(approved)
    if len(approved) == 1:
        return f"{what[0].upper()}{what[1:]} ya está aprobada y no gasta tus segundos otra vez."
    return f"{what[0].upper()}{what[1:]} ya están aprobadas y no gastan tus segundos otra vez."


def _previews(count: int) -> str:
    return "1 vista previa" if count == 1 else f"{count} vistas previas"


def recreate_label(indexes: Sequence[int]) -> str:
    """The card's ONE button: «Crear la parte 3 otra vez» / «Crear las partes 2 y 3
    otra vez». "" without an expired part."""
    return f"Crear {parts_list(indexes)} otra vez" if indexes else ""


def recreate_text(indexes: Sequence[int], use: PreviewUseFacts | None) -> str:
    """The line under that button (UX §3e), always naming the unit: «Crea otra vez la
    parte 3. Usa 1 vista previa. Te quedan 9 vistas previas.» — and, when the month is
    short, when they come back: «… y este mes te queda 1 vista previa. Vuelven el 1 de
    diciembre.» "" without an expired part."""
    if not indexes:
        return ""
    what = f"Crea otra vez {parts_list(indexes)}."
    if use is None or use.unlimited or use.quota <= 0 or use.uses <= 0:
        return what
    verb = "Usa" if len(indexes) == 1 else "Usan"
    left = ("te queda " if use.left == 1 else "te quedan ") + _previews(max(use.left, 0))
    if use.uses > use.left:
        day = renewal_day_label(use.renews_on)
        back = f" Vuelven el {day}." if day else ""
        return f"{what} {verb} {_previews(use.uses)} y este mes {left}.{back}"
    return f"{what} {verb} {_previews(use.uses)}. {left[0].upper()}{left[1:]}."


def expired_text(indexes: Sequence[int], total: int) -> str:
    """§4 «Vista previa vencida (7 días)»: the ONE notice for every expired part, as the
    card shows it and the parts' live region says it. `total`: the parts the video keeps.
    "" without an expired part."""
    if not indexes:
        return ""
    if len(indexes) == 1:
        return (
            f"La vista previa de {parts_list(indexes)} venció. "
            "Créala otra vez para tener el video final."
        )
    what = f"tus {total} partes" if len(indexes) == total else parts_list(indexes)
    return f"Las vistas previas de {what} vencieron. Créalas otra vez para tener el video final."


def final_video_card(facts: FinalVideoFacts, *, zone: str = "UTC") -> FinalVideoCardVM:
    """The whole card from the backend's `FinalVideo`. Pure."""
    state = str(facts.state)
    word, tone = pill(state)
    if state in (JOINING, REJOINING):
        status = JOINING_TEXT
    elif state == FAILED:
        status = JOIN_FAILED_TEXT
    elif state == PURGED:
        status = PURGED_TEXT
    elif state == DISCARDED:
        status = DISCARDED_TEXT
    else:
        status = ""
    closed = state in (APPROVED, PURGED, DISCARDED)
    expired = () if closed else tuple(facts.expired_parts)
    unmade = () if closed else _unmade(facts)
    return FinalVideoCardVM(
        header=seconds_header(facts.seconds),
        title=TITLE,
        seconds_label=f"{facts.seconds} s" if facts.seconds > 0 else "",
        badge=PREVIEW_BADGE,
        pill_word=word,
        pill_tone=tone,
        status_text=status,
        # m-25016656: an approved video is still shown (to watch: no buttons)
        show_video=state in (READY, REJOINING, APPROVED, DISCARDED),
        preview_text=PREVIEW_TEXT if state in (READY, REJOINING) else "",
        deadline_text="" if closed else deadline_text(facts.expires_at, zone),
        approve_visible=not closed,
        approve_label=APPROVE_LABEL,
        approve_enabled=bool(facts.can_approve),
        approve_hint=approve_hint(facts),
        quota_text="" if closed else quota_text(facts.video_use, facts.seconds),
        change_part_visible=not closed and _can_change_any(facts),
        rejoin_visible=state == FAILED,
        rejoin_label=REJOIN_LABEL,
        recreate_visible=bool(expired),
        recreate_label=recreate_label(expired),
        recreate_text=recreate_text(expired, facts.recreate_use),
        expired_text=expired_text(expired, facts.planned),
        expired_numbers=expired,
        creating_text="" if closed else creating_text(_creating(facts)),
        unmade_text="" if closed else unmade_text(unmade),
        create_visible=bool(unmade),
        create_label=create_label(unmade),
        create_text=create_text(unmade),
        charged_note=(
            ""
            if closed
            else charged_note(
                tuple(getattr(facts, "approved_parts", ()) or ()), facts.seconds, facts.video_use
            )
        ),
    )


__all__ = [
    "APPROVE_LABEL",
    "APPROVE_WAIT_JOIN_HINT",
    "JOIN_FAILED_TEXT",
    "JOINING_TEXT",
    "JOINING_WORD",
    "PREVIEW_TEXT",
    "PURGED_TEXT",
    "REJOIN_LABEL",
    "TITLE",
    "FinalVideoCardVM",
    "FinalVideoFacts",
    "approve_hint",
    "deadline_text",
    "expired_text",
    "final_video_card",
    "parts_list",
    "pill",
    "quota_text",
    "recreate_label",
    "recreate_text",
    "seconds_header",
]
