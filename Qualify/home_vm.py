"""Inicio's view models (m-24842962, NAV-4) — pure, tested in `test_home_vm.py`.

`build_home_vm` turns the backend's `HomeCounts` into what the screen prints, in the
owner's words, and decides which blocks show:

- «Hoy tienes»: tappable cards, only the ones with something pending, each linking to the
  list already filtered (N11); first the style options waiting to be chosen (m-25042557).
- «Para tu primera publicación»: the checklist with its progress («Llevas 1 de 2»); a
  finished step stays visible with ✓ «Listo» and stops being a link (N2). The whole
  block goes away once every step is done.
- «Todo al día»: nothing pending and nothing missing — never an empty screen (N8).
- «Así te fue esta semana»: three figures of the last 7 days, each linking to its
  detail; without Instagram connected and with nothing to count, it says what to connect;
  connected but a quiet week, it suggests a new publication instead of three zeros (N8).

Which figures matter to the owner is a *hypothesis* (perfil-cliente-pyme §5, pregunta 7).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from qualify_api.home import HomeCounts

from .catalog_vm import BRAND_STYLE_PATH
from .clarity_vm import es_int
from .nav_url import WHATSAPP_CHATS_HREF, with_query

# Destinations. A query names the filter the list opens with (N11); the receiving
# screens read it (`inbox_list_vm.filter_from_params`, `planner_vm.gallery_filter_from_param`).
# m-25017859: `people_waiting` counts Instagram chats under the «Por responder» rule, so it
# opens the single list on «Por responder» narrowed to Instagram — the same number.
CONVERSATIONS_PENDING_URL = "/responder?tab=mensajes&filtro=por-responder&canal=instagram"
DRAFTS_TO_APPROVE_URL = "/drafts?estado=por-completar"
# founder 2026-10-24: the same list, every piece, the soonest-expiring vistas previas first
VIDEOS_EXPIRING_URL = "/drafts?estado=por-completar&orden=vence"
COMMENTS_URL = "/inbox"
CONVERSATIONS_URL = "/conversations"
# m-25029799: WhatsApp's chats are attended in «Por responder», narrowed to WhatsApp.
WHATSAPP_CHATS_URL = WHATSAPP_CHATS_HREF
# m-24843003: mentions are Resultados › «Quién habla de ti».
MENTIONS_URL = "/resultados?tab=menciones"
CONNECTIONS_URL = "/connections"
CREATE_URL = "/create"
BRAND_URL = "/brand"
#: m-25042557: «¿Cómo se vería tu marca?», with the way back here.
STYLE_OPTIONS_URL = with_query(BRAND_STYLE_PATH, volver="/")
#: m-25042560: the message for a business that already creates and was never asked
INVITE_TITLE = "Tus imágenes nuevas, con el estilo de tu marca"
INVITE_TEXT = (
    "Te preparamos opciones con tu logo y un producto tuyo, sin usar tus creaciones. Eliges "
    "una y tus imágenes nuevas saldrán así, para que se reconozca tu negocio. Cuando estén "
    "listas, te pediremos elegir antes de crear otra imagen."
)
INVITE_KEPT = "Lo que ya creaste, aprobaste o programaste queda igual."
INVITE_SEE = "Ver cómo se vería"
INVITE_CLOSE = "Entendido"
NEEDS_LOGO = "Para empezar, falta tu logo."
NEEDS_PHOTO = "Solo falta una foto de un producto."
#: PASOS-4 (m-24852243): Tu marca left halfway is the first thing to finish (N2: Inicio
#: shows what was left halfway). Only listed while the kit is unfinished; the caller
#: passes the line with what is left (`brand_minimal_vm.brand_left_label`).
BRAND_STEP_LABEL = "Termina tu marca"


@dataclass(frozen=True)
class TodayCardVM:
    key: str
    count: int
    label: str
    href: str
    icon: str


@dataclass(frozen=True)
class FirstStepVM:
    key: str
    label: str
    href: str
    icon: str
    #: Done: the row stays, with ✓ «Listo», and is no longer a link.
    done: bool = False


@dataclass(frozen=True)
class WeekStatVM:
    key: str
    label: str
    value: int
    hint: str
    href: str
    #: `value` with the thousands dot («1.171»), what the card prints.
    value_label: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "value_label", es_int(self.value))


@dataclass(frozen=True)
class HomeVM:
    today: list[TodayCardVM] = field(default_factory=list)
    first_steps: list[FirstStepVM] = field(default_factory=list)
    week: list[WeekStatVM] = field(default_factory=list)
    #: «Así te fue» has nothing to count yet and Instagram is not connected.
    week_needs_connection: bool = True
    #: Instagram is connected but the week counted nothing: a way out, not three zeros.
    week_quiet: bool = False
    invite: InviteVM | None = None

    @property
    def steps_done(self) -> int:
        return sum(1 for step in self.first_steps if step.done)

    @property
    def first_steps_pending(self) -> bool:
        return self.steps_done < len(self.first_steps)

    @property
    def first_steps_progress(self) -> str:
        return first_steps_progress_label(self.steps_done, len(self.first_steps))

    @property
    def all_clear(self) -> bool:
        return not self.today and not self.first_steps_pending


def _plural(n: int, one: str, many: str) -> str:
    return (one if n == 1 else many).format(n=n)


def people_waiting_label(n: int) -> str:
    # m-25017859: the figure counts Instagram chats only (`HomeCounts.people_waiting`);
    # the words say so until Inicio counts every channel.
    return _plural(
        n,
        "{n} persona espera tu respuesta por Instagram",
        "{n} personas esperan tu respuesta por Instagram",
    )


def drafts_to_approve_label(n: int) -> str:
    # The action the owner takes in that list (review), not a one-tap promise.
    return _plural(
        n,
        "{n} publicación espera tu revisión",
        "{n} publicaciones esperan tu revisión",
    )


def videos_expiring_label(n: int) -> str:
    """Founder 2026-10-24: from 2 days before a vista previa expires."""
    return _plural(n, "{n} video vence pronto", "{n} videos vencen pronto")


def comments_unanswered_label(n: int) -> str:
    # The count covers the last 7 days only; the label says so.
    return _plural(
        n,
        "{n} comentario de esta semana sin responder",
        "{n} comentarios de esta semana sin responder",
    )


def first_steps_progress_label(done: int, total: int) -> str:
    return f"Llevas {done} de {total}"


def videos_review_label(total: int, late: int = 0) -> str:
    if late and total <= 1:
        return "1 video no salió: falta tu confirmación"
    if late:
        verb = "ya debía salir" if late == 1 else "ya debían salir"
        return f"{total} videos esperan tu confirmación; {late} {verb}"
    return _plural(total, "1 video listo para revisar", "{n} videos listos para revisar")


def style_options_label(n: int) -> str:
    return _plural(
        n,
        "{n} opción de estilo lista para elegir",
        "{n} opciones de estilo listas para elegir",
    )


def _today(counts: HomeCounts, style_options: int = 0) -> list[TodayCardVM]:
    intersection = counts.videos_ready_late
    if intersection is None:
        intersection = min(counts.videos_to_confirm, counts.videos_late)
    review_total = counts.videos_to_confirm + counts.videos_late - intersection
    cards = [
        TodayCardVM(
            "style",
            style_options,
            style_options_label(style_options),
            STYLE_OPTIONS_URL,
            "palette",
        ),
        TodayCardVM(
            "final-review",
            review_total,
            videos_review_label(review_total, counts.videos_late),
            "/planner?revisar=videos",
            "clapperboard",
        ),
        TodayCardVM(
            "final-failed",
            counts.finals_failed,
            _plural(
                counts.finals_failed,
                "Revisa 1 video final que no se pudo preparar",
                "Revisa {n} videos finales que no se pudieron preparar",
            ),
            "/planner?revisar=videos&fallos=1",
            "triangle-alert",
        ),
        TodayCardVM(
            "people",
            counts.people_waiting,
            people_waiting_label(counts.people_waiting),
            CONVERSATIONS_PENDING_URL,
            "messages-square",
        ),
        TodayCardVM(
            "drafts",
            counts.drafts_to_approve,
            drafts_to_approve_label(counts.drafts_to_approve),
            DRAFTS_TO_APPROVE_URL,
            "layout-list",
        ),
        # founder 2026-10-24: a vista previa about to expire loses its video final
        TodayCardVM(
            "expiring",
            counts.videos_expiring_soon,
            videos_expiring_label(counts.videos_expiring_soon),
            VIDEOS_EXPIRING_URL,
            "clock",
        ),
        TodayCardVM(
            "comments",
            counts.comments_unanswered,
            comments_unanswered_label(counts.comments_unanswered),
            COMMENTS_URL,
            "message-circle",
        ),
    ]
    return [card for card in cards if card.count > 0]


def _first_steps(
    counts: HomeCounts, *, brand_done: bool = True, brand_label: str = BRAND_STEP_LABEL
) -> list[FirstStepVM]:
    connected = counts.instagram_connected
    created = counts.has_publication
    brand = [] if brand_done else [FirstStepVM("brand", brand_label, BRAND_URL, "palette")]
    return brand + [
        FirstStepVM(
            "connect",
            "Conectaste tu Instagram"
            if connected
            else "Conecta tu Instagram para publicar desde aquí",
            CONNECTIONS_URL,
            "link",
            done=connected,
        ),
        FirstStepVM(
            "create",
            "Creaste tu primera publicación"
            if created
            else "Crea tu primera publicación con la foto de un producto",
            CREATE_URL,
            "wand-sparkles",
            done=created,
        ),
    ]


def _messages_hint(counts: HomeCounts) -> str:
    dm, whatsapp = es_int(counts.messages_week_dm), es_int(counts.messages_week_whatsapp)
    return f"{dm} por Instagram · {whatsapp} por WhatsApp"


def _week(counts: HomeCounts) -> list[WeekStatVM]:
    return [
        WeekStatVM(
            "messages",
            "Te escribieron",
            counts.messages_week,
            _messages_hint(counts),
            # Always the same place, whichever channel carried the week.
            CONVERSATIONS_URL,
        ),
        WeekStatVM(
            "comments", "Comentaron", counts.comments_week, "En tus publicaciones", COMMENTS_URL
        ),
        WeekStatVM(
            "mentions", "Hablaron de ti", counts.mentions_week, "Te etiquetaron", MENTIONS_URL
        ),
    ]


@dataclass(frozen=True)
class InviteVM:
    """The style message's line about what is missing ("" when nothing) and its button."""

    line: str
    button: str
    href: str


def build_home_vm(
    counts: HomeCounts,
    *,
    brand_done: bool = True,
    brand_label: str = BRAND_STEP_LABEL,
    style_options: int = 0,
    invite: InviteVM | None = None,
) -> HomeVM:
    """``brand_done=False`` (Tu marca unfinished) puts «Termina tu marca» first, said
    as ``brand_label`` (what is left). ``style_options``: how many wait to be chosen."""
    week = _week(counts)
    nothing_counted = all(stat.value == 0 for stat in week)
    return HomeVM(
        # never the message and the style card of «Hoy tienes» together
        today=_today(counts, 0 if invite else style_options),
        invite=invite,
        first_steps=_first_steps(counts, brand_done=brand_done, brand_label=brand_label),
        week=week,
        week_needs_connection=nothing_counted and not counts.instagram_connected,
        week_quiet=nothing_counted and counts.instagram_connected,
    )


EMPTY_HOME = build_home_vm(HomeCounts())

__all__ = [
    "BRAND_STEP_LABEL",
    "BRAND_URL",
    "COMMENTS_URL",
    "CONNECTIONS_URL",
    "CONVERSATIONS_PENDING_URL",
    "CONVERSATIONS_URL",
    "CREATE_URL",
    "DRAFTS_TO_APPROVE_URL",
    "EMPTY_HOME",
    "MENTIONS_URL",
    "WHATSAPP_CHATS_URL",
    "FirstStepVM",
    "HomeVM",
    "TodayCardVM",
    "WeekStatVM",
    "build_home_vm",
    "comments_unanswered_label",
    "drafts_to_approve_label",
    "first_steps_progress_label",
    "people_waiting_label",
]
