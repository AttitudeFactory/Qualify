"""Plain-language final review states; no provider, session or database objects."""

from __future__ import annotations

from dataclasses import dataclass

FINAL_SCHEDULED_NOTE = "Tu video final estará listo mañana temprano."
FINAL_NIGHT_RUNNING_NOTE = "Tu video final estará listo en unas horas."
FINAL_IMMEDIATE_NOTE = (
    "Tu video final estará listo en unos minutos. Te lo mostramos aquí para que lo confirmes."
)
FINAL_READY_NOTE = "Tu video final está listo. Míralo y confírmalo para que salga."
FINAL_FAILED_NOTE = (
    "No pudimos preparar el video final. Inténtalo de nuevo; no se descuentan segundos de tu mes."
)
FINAL_APPROVED_NOTE = (
    "Tu video final estará listo mañana temprano. Elige ya cuándo sale: "
    "lo confirmas antes de que salga."
)
FINAL_KEEP_NOTE = (
    "Te quedas con esta versión. Esta noche preparamos el video final "
    "y mañana lo confirmas antes de que salga."
)


@dataclass(frozen=True)
class FinalVideoVM:
    url: str
    label: str


#: The panel's notice and its «Intentar de nuevo»: where the focus goes after a retry.
PANEL_NOTICE_ID = "q-final-panel-notice"
PANEL_RETRY_ID = "q-final-panel-retry"
#: Its «Descartar», and the success message that takes the focus once it is gone.
PANEL_DISCARD_ID = "q-final-panel-discard"
PANEL_SUCCESS_ID = "q-final-panel-success"
#: The panel after «Descartar»: only the way to the next video is left.
PANEL_DISCARDED = "discarded"


@dataclass(frozen=True)
class FinalPanelVM:
    piece_id: str = ""
    title: str = "Revisa el video final"
    state: str = ""
    badge: str = ""
    tone: str = "neutral"
    note: str = ""
    videos: tuple[FinalVideoVM, ...] = ()
    date_note: str = "Todavía sin fecha"
    can_confirm: bool = False
    can_retry: bool = False
    can_another: bool = False
    #: m-25406906: the server says this piece can be thrown out for its failed final.
    can_discard: bool = False
    #: the dialog also says the seconds come back (a video made of parts)
    discard_gives_back: bool = False
    #: Among the failed videos, the way to the next one is offered before any action.
    always_next: bool = False
    another_note: str = ""
    confirm_label: str = "Confirmar video"
    confirmed_note: str = ""
    reschedule_href: str = ""
    event_id: str = ""
    next_count: int = 0
    next_label: str = ""
    other_version_pending: str = ""
    #: «No salió: parte con IA 2.», under a Clip's final failure ("" = nothing to name).
    failed_parts: str = ""
    #: A Clip's own words under «No salió a las…» / «Vencido» ("" = `note` says them).
    clip_note: str = ""
    #: An expired Clip, given back: «Crear otra publicación» goes under its words.
    create_another: bool = False


def next_label(count: int) -> str:
    return f"Revisar el siguiente ({count} más)" if count else "Ver Tu semana"


def final_state(
    state: str,
    *,
    nightly: bool = False,
    during_night: bool = False,
    overdue: bool = False,
    expired: bool = False,
    hour: str = "",
    lost: bool = False,
    to_approve: bool = False,
) -> tuple[str, str, str]:
    """The badge, its tone and the words. Past its time (`overdue`: within the 24 h in which
    it can still go out; `expired`: after them) they depend on the video (m-25419928)."""
    preparing = state in ("rendering", "final_scheduled")
    # m-25434911: without the final an approved video has nothing to confirm (a piece still
    # `to_approve` says so instead, m-25418467)
    if (lost and (overdue or expired)) or (overdue and state == "failed" and not to_approve):
        return (
            "Falta el video final",
            "error",
            f"No salió a las {hour} porque falta el video final.",
        )
    if preparing and expired:
        return (
            "Vencido",
            "warn",
            "La hora de esta publicación ya pasó y tu video final sigue en camino. "
            "Cuando esté listo, elige otra hora.",
        )
    if preparing and overdue:
        return (
            "Preparando el video final",
            "info",
            f"No salió a las {hour} porque tu video final sigue en camino. "
            "Cuando esté listo, confírmalo para que salga.",
        )
    if expired:
        return "Vencido", "warn", "La hora de esta publicación ya venció. Elige otra hora."
    if overdue and state != "final":
        return (
            "Falta tu confirmación",
            "warn",
            f"No salió a las {hour} porque falta que confirmes el video.",
        )
    if state == "final_scheduled":
        return "Video final mañana", "neutral", FINAL_SCHEDULED_NOTE
    if state == "rendering":
        if nightly:
            return (
                "Video final mañana",
                "neutral",
                FINAL_NIGHT_RUNNING_NOTE if during_night else FINAL_SCHEDULED_NOTE,
            )
        return "Preparando el video final", "info", FINAL_IMMEDIATE_NOTE
    if state == "final_ready":
        return "Revisa el video", "warn", FINAL_READY_NOTE
    if state == "final":
        return "Listo para publicar", "ok", "Video confirmado."
    if state == "failed":
        return "Falta el video final", "error", FINAL_FAILED_NOTE
    return (
        "Por revisar",
        "warn",
        "Estamos creando otra versión. Cuando esté, la revisas y la apruebas.",
    )


def _seconds(count: int) -> str:
    return "1 segundo" if count == 1 else f"{count} segundos"


def another_version_use(
    videos_left: int, *, quota: int = 40, renews: str = "", seconds: int = 0
) -> str:
    """«Pedir otra versión» (D20) in SECONDS of video (ADR 44 F1 = (b), m-24921139):
    `videos_left` and `quota` are the month's seconds, `seconds` what this video uses
    when its new version is approved (0 = unknown). Never a count of videos."""
    back = f" Vuelven el {renews}." if renews else ""
    if videos_left <= 0:
        return f"Ya usaste tus {_seconds(quota)} de video de este mes.{back}"
    if seconds <= 0:
        return (
            "Usa 1 vista previa y, al aprobarla, los segundos de este video. "
            f"Te quedan {_seconds(videos_left)} de video este mes."
        )
    if seconds > videos_left:
        left_now = ("te queda " if videos_left == 1 else "te quedan ") + _seconds(videos_left)
        return f"Esta versión usa {_seconds(seconds)} de video y este mes {left_now}." + (
            f" Tus {_seconds(quota)} vuelven el {renews}." if renews else ""
        )
    left = videos_left - seconds
    remain = "Te quedaría" if left == 1 else "Te quedarían"
    return (
        f"Usa 1 vista previa y, al aprobarla, {_seconds(seconds)} de video. "
        f"{remain} {_seconds(left)}."
    )


#: m-25434911: a video by parts back in review because a part changed: no other version
#: is being made, its parts are joined again.
_NO_MORE_SECONDS = "No usa más segundos de tu mes."
REJOINING_TEXT = (
    f"Estamos juntando tus partes otra vez. {_NO_MORE_SECONDS} "
    "Cuando esté, revisa el video y apruébalo."
)
#: The same when approving again would charge (a part given back as `video_incomplete`):
#: the sentence about the seconds is not true there, so it is not said.
REJOINING_CHARGED_TEXT = REJOINING_TEXT.replace(f" {_NO_MORE_SECONDS}", "")
#: «Tu semana», the approved video whose join failed because a part changed. Said only
#: while approving again charges nothing; the server's `JOIN_PARTS_CHANGED_TEXT` else.
PARTS_CHANGED_REVIEW_TEXT = (
    "Una parte de tu video cambió después de que lo aprobaste. Toca Intentar de nuevo: "
    f"juntamos tus partes y te lo mostramos para que lo apruebes otra vez. {_NO_MORE_SECONDS}"
)


def other_version_pending(
    *, day: str = "", hour: str = "", today: bool = False, dates: int = 0
) -> str:
    start = "Estamos creando otra versión. Cuando esté, la revisas y la apruebas."
    end = ": si no la confirmas antes, no se publica."
    if dates > 1:
        return start + f" Sigue programada en las {dates} fechas que elegiste" + end
    if dates == 1:
        when = "hoy" if today else f"el {day}"
        return start + f" Sigue programada para {when} a las {hour}" + end
    return start


def confirmation_note(*, dates: int, day: str = "", hour: str = "") -> str:
    if dates > 1:
        return f"Confirmado. Sale en las {dates} fechas que elegiste."
    if dates:
        return f"Confirmado. Sale el {day} a las {hour.rstrip(chr(46))}."
    return "Confirmado. Ahora elige cuándo sale."
