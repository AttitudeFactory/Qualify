"""The email of a Clip whose AI part failed (m-25142979): one or more «partes con IA» of
the Clip could not be made, and the Clip waits for its owner's choice (m-25129407), or a
part the owner added to a made Clip could not be made (m-25142982).

Pure assembly, no external reads: the outbox (`creative.clip_avatar_mail`) passes in the
business name, the Clip's link, the date the Clip stops waiting, which parts failed and
what the owner can do with them. The layout is the avatar email's
(`mail.clip_avatar.render_mail`). On screen a part is «Parte con IA n», counted among the
AI parts in track order (`Qualify/ai_block_vm.NAME`) — the same `n` as the part's place
(`part_index`) on a Clip's first «Crear», so the email names it the same way. A part
added to a made Clip is named «la parte con IA que agregaste» (its place counts the parts
made before, which the screen no longer shows as AI blocks). The action names are the
ones the Clip's failed part offers (`clip_ai_part_actions`, `part_progress.failed_part`).
Reviewed by ux-designer on 2026-11-27 (`qualify-copy-es`).

m-25188613: a «Sigue a la anterior» that cannot continue the owner's own video offers
only «Quitar» (`qualify_creative.enums.OWN_VIDEO_REASONS`); its way on is another mode
(«Nueva»), which only the screen offers, in the part's «¿Cómo la hacemos?». Those parts
get their reason (`OWN_VIDEO_WHY`, shared with the part's detail:
`qualify_creative.enums.OWN_VIDEO_FAILED_TEXTS`), their own sentence (`OWN_VIDEO_NEXT*`)
and a cost line that prices «Nueva» (`OWN_VIDEO_COST*`); and an email with no action to
name never says «Elige» with nothing after it (`NO_CHOICE`). When they fail together
with parts that failed for another reason, the email names them apart
(`MIXED_OWN_VIDEO*`, `COST_MANY_MIXED*`). Reviewed by ux-designer on 2026-11-30 and
2026-12-01.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from qualify_creative.enums import OWN_VIDEO_FAILED_TEXTS

from qualify_api.mail import OutgoingMail
from qualify_api.mail.clip_avatar import (
    PREHEADER,
    business_zone,
    render_mail,
    spanish_deadline,
    video_url,
)

#: Provenance of every staged row (`clip_avatar_failure_mails.source_version`): bump it
#: when a word or the layout changes (v1 = the words after the ux-designer review of
#: 2026-11-27; none was ever sent before. v2 = m-25188613: the own video's sentence and
#: the email with no action to name. v3 = m-25188613 after the ux-designer's review of
#: 2026-12-01: «¿Cómo la hacemos?», the shared reasons and the mixed email).
AI_PART_TEMPLATE_VERSION = "clip-ai-part-failed-v3"
#: m-25112921 (ADR 50 §14.5): the ONE email of a Clip whose avatars and AI parts failed in
#: the same pass. v1 = its first words and the mixed email's own cost and wait texts
#: (`MIXED_COST*`, `MIXED_OWN_VIDEO_COST*`, `WAIT_MIXED_NO_REMOVE`, reviewed by ux-designer
#: on 2026-12-18); no mixed email was ever sent before, so none needs a new version.
MIXED_TEMPLATE_VERSION = "clip-avatar-and-ai-part-failed-v1"

#: The kind of email (`clip_avatar_failure_mails.kind`, migration 0193).
AI_PART_FAILED = "ai_part_failed"

#: What the owner can ask for on a failed part, in the screen's words and order
#: (`part_progress.PartAction` values; «Quitar» as `clip_ai_part_actions` names it).
ACTION_WORDS: dict[str, str] = {
    "retry": "Intentar de nuevo",
    "change": "Cambiar",
    "make_new": "Hacerla nueva",
    "remove": "Quitar",
}
#: «Cambiar» alone does not say what changes, outside the screen (ux-designer).
CHANGE_HINT = "(su descripción o sus fotos)"

# -- one part ----------------------------------------------------------------------------
SUBJECT = "{business}: una parte con IA de tu video no salió"
HEADING = "La Parte con IA {n} de tu video no salió"
LEAD = (
    "Tu video de {business} está esperando en Por aprobar. La Parte con IA {n} no se pudo "
    "crear y no se descontó su vista previa. {next}"
)
CHOOSE = "Elige {actions}."
#: Making a part again charges one vista previa (`clip_ai_part_actions`, all or nothing);
#: taking it out charges nothing.
COST = (
    "Volver a crearla usa una vista previa de tu plan. Quitarla no cuesta nada: armamos tu "
    "video sin ella y tú lo apruebas antes de publicar."
)
COST_NO_REMOVE = "Volver a crearla usa una vista previa de tu plan."
# -- m-25188613: parts after an own video they cannot continue (ux-designer 2026-11-30) --
#: Why, when ONE part failed so (its code, `part_extend.OwnTailRefused`): the same
#: sentence as the failed part's detail on the screen.
OWN_VIDEO_WHY: Mapping[str, str] = OWN_VIDEO_FAILED_TEXTS
#: The way on is the part's «¿Cómo la hacemos?» on the Clip's screen, where the owner
#: picks «Nueva» (no button is named after `change_mode`).
OWN_VIDEO_NEXT = (
    "Para terminar tu video, ábrelo y en «¿Cómo la hacemos?» elige «Nueva», o quita la parte."
)
OWN_VIDEO_NEXT_NO_REMOVE = "Para terminar tu video, ábrelo y en «¿Cómo la hacemos?» elige «Nueva»."
OWN_VIDEO_NEXT_MANY = (
    "Para terminar tu video, ábrelo y en «¿Cómo la hacemos?» de cada una elige «Nueva», o "
    "quita las partes."
)
OWN_VIDEO_NEXT_MANY_NO_REMOVE = (
    "Para terminar tu video, ábrelo y en «¿Cómo la hacemos?» de cada una elige «Nueva»."
)
#: «Nueva» makes the part again: one vista previa — never a charge by surprise.
OWN_VIDEO_COST = (
    "Quitarla no cuesta nada: armamos tu video sin ella y tú lo apruebas antes de publicar. "
    "Cambiarla a «Nueva» usa una vista previa."
)
OWN_VIDEO_COST_MANY = (
    "Quitarlas no cuesta nada: armamos tu video sin ellas y tú lo apruebas antes de "
    "publicar. Cada parte que cambies a «Nueva» usa una vista previa."
)
OWN_VIDEO_COST_ADDED = (
    "Quitarla no cuesta nada: tu video queda como estaba. Cambiarla a «Nueva» usa una vista previa."
)
OWN_VIDEO_COST_NO_REMOVE = "Cambiarla a «Nueva» usa una vista previa."
OWN_VIDEO_COST_MANY_NO_REMOVE = "Cada parte que cambies a «Nueva» usa una vista previa."
#: Nothing the email can name (only another mode, on the screen): never «Elige» alone.
NO_CHOICE = "Abre tu video en Por aprobar para ver cómo terminarlo."
WAIT = (
    "Tienes hasta el {deadline} (hora de {business}). Si no eliges antes, el video se "
    "descarta y habría que crearlo de nuevo."
)
# -- two or more parts seen failed in one pass (one email per Clip and pass) -------------
SUBJECT_MANY = "{business}: algunas partes con IA de tu video no salieron"
HEADING_MANY = "Algunas partes con IA de tu video no salieron"
#: Each part offers its own actions: the list is what at least one of them offers, so
#: the owner chooses on the screen, part by part.
LEAD_MANY = (
    "Tu video de {business} está esperando en Por aprobar. Las Partes con IA {numbers} no "
    "se pudieron crear y no se descontaron sus vistas previas. {next}"
)
CHOOSE_MANY = "Entra a tu video y elige qué hacer con cada una: {actions}."
#: m-25188613: some parts cannot continue the owner's own video and others failed for
#: another reason — after `CHOOSE_MANY` (the others' actions), the own-video ones apart.
MIXED_OWN_VIDEO = (
    "La Parte con IA {n} usa un video que subiste y no se puede continuar. Esa no se "
    "intenta de nuevo: en «¿Cómo la hacemos?» elige «Nueva», o quítala."
)
MIXED_OWN_VIDEO_NO_REMOVE = (
    "La Parte con IA {n} usa un video que subiste y no se puede continuar. Esa no se "
    "intenta de nuevo: en «¿Cómo la hacemos?» elige «Nueva»."
)
MIXED_OWN_VIDEO_MANY = (
    "Las Partes con IA {numbers} usan un video que subiste y no se pueden continuar. Esas "
    "no se intentan de nuevo: en «¿Cómo la hacemos?» de cada una elige «Nueva», o quítalas."
)
MIXED_OWN_VIDEO_MANY_NO_REMOVE = (
    "Las Partes con IA {numbers} usan un video que subiste y no se pueden continuar. Esas "
    "no se intentan de nuevo: en «¿Cómo la hacemos?» de cada una elige «Nueva»."
)
COST_MANY = (
    "Volver a crear una parte usa una vista previa de tu plan. Quitar una parte no cuesta "
    "nada: armamos tu video sin ella y tú lo apruebas antes de publicar."
)
COST_MANY_NO_REMOVE = "Volver a crear una parte usa una vista previa de tu plan."
#: The mixed email: «Nueva» is priced too — never a charge by surprise.
COST_MANY_MIXED = (
    "Volver a crear una parte, o cambiarla a «Nueva», usa una vista previa de tu plan. "
    "Quitar una parte no cuesta nada: armamos tu video sin ella y tú lo apruebas antes de "
    "publicar."
)
COST_MANY_MIXED_NO_REMOVE = (
    "Volver a crear una parte, o cambiarla a «Nueva», usa una vista previa de tu plan."
)
# -- m-25142982: a part added to a made Clip. Its owner's time running out never loses
# the video: it is assembled without the part, as it was (`ai_parts_gate`, `added`).
SUBJECT_ADDED = "{business}: la parte con IA que agregaste a tu video no salió"
HEADING_ADDED = "La parte con IA que agregaste no salió"
LEAD_ADDED = (
    "Tu video de {business} está esperando en Por aprobar. La parte con IA que agregaste "
    "no se pudo crear y no se descontó su vista previa. {next}"
)
COST_ADDED = (
    "Volver a crearla usa una vista previa de tu plan. Quitarla no cuesta nada: tu video "
    "queda como estaba."
)
WAIT_ADDED = (
    "Tienes hasta el {deadline} (hora de {business}). Si no eliges antes, tu video queda "
    "como estaba, sin esa parte."
)
PREHEADER_ADDED = "Elige antes del {deadline}. Si no, tu video queda como estaba."
FOOTER = (
    "Recibes este aviso porque un video de {business} con partes con IA está esperando en Qualify."
)
# -- m-25112921 (ADR 50 §14.5): avatars AND AI parts failed in the same pass, in ONE email.
# The parts' paragraphs are the ones above; these are the mixed email's own words.
SUBJECT_MIXED = "{business}: tu video con avatar y partes con IA espera tu decisión"
HEADING_MIXED = "Tu video con avatar y partes con IA necesita tu decisión"
MIXED_COST = "Volver a crearla usa una vista previa de tu plan. Quitarla no cuesta nada."
# The mixed email's own cost texts by case (one part that «Quitar» takes out: `MIXED_COST`;
# one that «Quitar» cannot take out: `COST_NO_REMOVE`). Without «Quitar», the last sentence goes.
MIXED_COST_MANY = (
    "Volver a crear una parte usa una vista previa de tu plan. Quitar una parte no cuesta nada."
)
MIXED_COST_MANY_NO_REMOVE = "Volver a crear una parte usa una vista previa de tu plan."
MIXED_OWN_VIDEO_COST = (
    "Cambiarla a «Nueva» usa una vista previa de tu plan. Quitarla no cuesta nada."
)
MIXED_OWN_VIDEO_COST_NO_REMOVE = "Cambiarla a «Nueva» usa una vista previa de tu plan."
MIXED_OWN_VIDEO_COST_MANY = (
    "Cada parte que cambies a «Nueva» usa una vista previa de tu plan. Quitar una parte no "
    "cuesta nada."
)
MIXED_OWN_VIDEO_COST_MANY_NO_REMOVE = (
    "Cada parte que cambies a «Nueva» usa una vista previa de tu plan."
)
MIXED_COST_MANY_MIXED = (
    "Volver a crear una parte, o cambiarla a «Nueva», usa una vista previa de tu plan. Quitar "
    "una parte no cuesta nada."
)
MIXED_COST_MANY_MIXED_NO_REMOVE = (
    "Volver a crear una parte, o cambiarla a «Nueva», usa una vista previa de tu plan."
)
MIXED_AVATAR = "Uno de tus avatares no se pudo crear. Elige «Intentar de nuevo» o «Quitar avatar»."
MIXED_AVATAR_MANY = (
    "Algunos de tus avatares no se pudieron crear. Con cada avatar, elige «Intentar de "
    "nuevo» o «Quitar avatar»."
)
MIXED_AVATAR_LONG = (
    "Con tu avatar, el video dura más de 60 segundos y así no se puede armar. Elige "
    "«Intentar de nuevo» y escribe un texto más corto para tu avatar, o elige «Quitar avatar»."
)
WAIT_MIXED = (
    "Tienes hasta el {deadline} (hora de {business}). Si no eliges antes, el video se "
    "descarta y habría que crearlo de nuevo. Si quitas un avatar o una parte, armamos tu "
    "video sin eso y tú lo apruebas antes de publicar."
)
#: No failed part offers «Quitar»: only the avatars can be taken out.
WAIT_MIXED_NO_REMOVE = (
    "Tienes hasta el {deadline} (hora de {business}). Si no eliges antes, el video se "
    "descarta y habría que crearlo de nuevo. Si quitas un avatar, armamos tu video sin él y "
    "tú lo apruebas antes de publicar."
)
FOOTER_MIXED = (
    "Recibes este aviso porque un video de {business} con avatar y partes con IA está "
    "esperando en Qualify."
)
TEXTS = (
    SUBJECT,
    HEADING,
    LEAD,
    CHOOSE,
    COST,
    COST_NO_REMOVE,
    *OWN_VIDEO_WHY.values(),
    OWN_VIDEO_NEXT,
    OWN_VIDEO_NEXT_NO_REMOVE,
    OWN_VIDEO_NEXT_MANY,
    OWN_VIDEO_NEXT_MANY_NO_REMOVE,
    OWN_VIDEO_COST,
    OWN_VIDEO_COST_MANY,
    OWN_VIDEO_COST_ADDED,
    OWN_VIDEO_COST_NO_REMOVE,
    OWN_VIDEO_COST_MANY_NO_REMOVE,
    NO_CHOICE,
    WAIT,
    SUBJECT_MANY,
    HEADING_MANY,
    LEAD_MANY,
    CHOOSE_MANY,
    MIXED_OWN_VIDEO,
    MIXED_OWN_VIDEO_NO_REMOVE,
    MIXED_OWN_VIDEO_MANY,
    MIXED_OWN_VIDEO_MANY_NO_REMOVE,
    COST_MANY,
    COST_MANY_NO_REMOVE,
    COST_MANY_MIXED,
    COST_MANY_MIXED_NO_REMOVE,
    SUBJECT_ADDED,
    HEADING_ADDED,
    LEAD_ADDED,
    COST_ADDED,
    WAIT_ADDED,
    PREHEADER_ADDED,
    FOOTER,
    SUBJECT_MIXED,
    HEADING_MIXED,
    MIXED_COST,
    MIXED_COST_MANY,
    MIXED_COST_MANY_NO_REMOVE,
    MIXED_OWN_VIDEO_COST,
    MIXED_OWN_VIDEO_COST_NO_REMOVE,
    MIXED_OWN_VIDEO_COST_MANY,
    MIXED_OWN_VIDEO_COST_MANY_NO_REMOVE,
    MIXED_COST_MANY_MIXED,
    MIXED_COST_MANY_MIXED_NO_REMOVE,
    MIXED_AVATAR,
    MIXED_AVATAR_MANY,
    MIXED_AVATAR_LONG,
    WAIT_MIXED,
    WAIT_MIXED_NO_REMOVE,
    FOOTER_MIXED,
    CHANGE_HINT,
    *ACTION_WORDS.values(),
)


def spanish_list(items: Sequence[str]) -> str:
    """«a», «a y b», «a, b y c». Pure."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} y {items[-1]}"


def spanish_choice(items: Sequence[str]) -> str:
    """«a», «a o b», «a, b o c». Pure."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} o {items[-1]}"


def action_words(actions: Iterable[str]) -> list[str]:
    """The quoted names of `actions`, in the screen's order, each once («Cambiar» with
    what it changes); an action the email has no words for (another mode) is left out.
    Pure."""
    wanted = set(actions)
    return [
        f"«{words}» {CHANGE_HINT}" if action == "change" else f"«{words}»"
        for action, words in ACTION_WORDS.items()
        if action in wanted
    ]


@dataclass(frozen=True)
class PartWords:
    """The words of the failed parts' email: what `ai_part_failure_mail` renders, and what
    the mixed email (`mixed_failure_mail`) takes its parts' paragraphs from."""

    subject: str
    heading: str
    preheader: str
    lead: str
    cost: str
    wait: str
    #: «Quitar» is offered on at least one of the failed parts (the mixed email picks its
    #: cost and wait texts with it)
    removable: bool


def part_words(
    *,
    business: str,
    wait_until: datetime,
    timezone: str,
    slots: Sequence[int],
    actions: Iterable[str],
    added: bool = False,
    own_video: Iterable[str] = (),
    own_slots: Sequence[int] = (),
    own_removable: bool = True,
    own_any_removable: bool | None = None,
) -> PartWords:
    """The email of `slots` (the failed parts' places, «Parte con IA n») of one Clip;
    `actions`: what the owner can ask for on them (`ACTION_WORDS` keys; in a mixed email,
    on the parts that did NOT fail for their own video); `added`: the part
    was added to a made Clip (m-25142982), whose video stays as it was; `own_video`: the
    codes, when every part failed because it cannot continue the owner's own video
    (m-25188613) — only «Nueva» on the screen or «Quitar» help; `own_slots`: the places
    of the parts that failed so, whenever at least one did — with others that failed for
    another reason, the email names them apart (`MIXED_OWN_VIDEO*`); `own_removable`:
    whether «Quitar» is offered on every one of them; `own_any_removable`: on at least
    one of them (None: as `own_removable`) — the mixed email says «Quitar» when it is."""
    if not slots:
        raise ValueError("an AI part failure email names at least one part")
    numbers = sorted(set(slots))
    many = len(numbers) > 1 and not added
    wanted = set(actions)
    choices = action_words(wanted)
    own = sorted(set(own_video))
    own_numbers = sorted(set(own_slots) & set(numbers))
    mixed = many and not own and bool(own_numbers) and own_numbers != numbers
    # mixed: `actions` are the OTHER parts' — «Quitar» may be offered on the own-video
    # ones alone (`own_any_removable`)
    own_any = own_removable if own_any_removable is None else own_any_removable
    removable = "remove" in wanted or (mixed and own_any)
    deadline = spanish_deadline(wait_until, business_zone(timezone))
    if mixed:
        # the others' actions first, then the own-video parts apart (m-25188613)
        if len(own_numbers) == 1:
            apart = (MIXED_OWN_VIDEO if own_removable else MIXED_OWN_VIDEO_NO_REMOVE).format(
                n=own_numbers[0]
            )
        else:
            apart = (
                MIXED_OWN_VIDEO_MANY if own_removable else MIXED_OWN_VIDEO_MANY_NO_REMOVE
            ).format(numbers=spanish_list([str(n) for n in own_numbers]))
        others = CHOOSE_MANY.format(actions=spanish_choice(choices))
        # the others with nothing to name: where to look, never «Elige» alone
        next_step = f"{others if choices else NO_CHOICE} {apart}"
    elif own:
        why = OWN_VIDEO_WHY.get(own[0]) if len(own) == 1 and not many else None
        if many:
            step = OWN_VIDEO_NEXT_MANY if removable else OWN_VIDEO_NEXT_MANY_NO_REMOVE
        else:
            step = OWN_VIDEO_NEXT if removable else OWN_VIDEO_NEXT_NO_REMOVE
        next_step = f"{why} {step}" if why else step
    elif not choices:
        next_step = NO_CHOICE
    else:
        choice = spanish_choice(choices)
        next_step = (CHOOSE_MANY if many else CHOOSE).format(actions=choice)
    if added:
        subject = SUBJECT_ADDED.format(business=business)
        heading = HEADING_ADDED
        lead = LEAD_ADDED.format(business=business, next=next_step)
        if own:
            cost = OWN_VIDEO_COST_ADDED if removable else OWN_VIDEO_COST_NO_REMOVE
        else:
            cost = COST_ADDED if removable else COST_NO_REMOVE
        wait = WAIT_ADDED.format(business=business, deadline=deadline)
    elif many:
        subject = SUBJECT_MANY.format(business=business)
        heading = HEADING_MANY
        lead = LEAD_MANY.format(
            business=business, numbers=spanish_list([str(n) for n in numbers]), next=next_step
        )
        if mixed:
            cost = COST_MANY_MIXED if removable else COST_MANY_MIXED_NO_REMOVE
        elif own:
            cost = OWN_VIDEO_COST_MANY if removable else OWN_VIDEO_COST_MANY_NO_REMOVE
        else:
            cost = COST_MANY if removable else COST_MANY_NO_REMOVE
        wait = WAIT.format(business=business, deadline=deadline)
    else:
        subject = SUBJECT.format(business=business)
        heading = HEADING.format(n=numbers[0])
        lead = LEAD.format(business=business, n=numbers[0], next=next_step)
        if own:
            cost = OWN_VIDEO_COST if removable else OWN_VIDEO_COST_NO_REMOVE
        else:
            cost = COST if removable else COST_NO_REMOVE
        wait = WAIT.format(business=business, deadline=deadline)
    return PartWords(
        subject=subject,
        heading=heading,
        preheader=(PREHEADER_ADDED if added else PREHEADER).format(deadline=deadline),
        lead=lead,
        cost=cost,
        wait=wait,
        removable=removable,
    )


def ai_part_failure_mail(
    *,
    to: str,
    business: str,
    clip_id: UUID,
    wait_until: datetime,
    timezone: str,
    base_url: str,
    idempotency_key: str,
    slots: Sequence[int],
    actions: Iterable[str],
    added: bool = False,
    own_video: Iterable[str] = (),
    own_slots: Sequence[int] = (),
    own_removable: bool = True,
    own_any_removable: bool | None = None,
) -> OutgoingMail:
    """The email of `slots` (see `part_words`) of one Clip."""
    words = part_words(
        business=business,
        wait_until=wait_until,
        timezone=timezone,
        slots=slots,
        actions=actions,
        added=added,
        own_video=own_video,
        own_slots=own_slots,
        own_removable=own_removable,
        own_any_removable=own_any_removable,
    )
    return render_mail(
        to=to,
        subject=words.subject,
        heading=words.heading,
        preheader=words.preheader,
        paragraphs=(words.lead, words.cost, words.wait),
        footer=FOOTER.format(business=business),
        url=video_url(base_url, clip_id),
        base_url=base_url,
        idempotency_key=idempotency_key,
    )


def _mixed_cost(
    words: PartWords,
    *,
    slots: Sequence[int],
    own_video: Iterable[str],
    own_slots: Sequence[int],
) -> str:
    """The mixed email's cost sentence: the case is read as `part_words` reads it (one part
    or several; every part failed for the owner's own video, or only some of them), and
    `words.removable` decides whether the sentence about «Quitar» goes. A single part that
    «Quitar» cannot take out keeps `COST_NO_REMOVE`. Pure."""
    numbers = sorted(set(slots))
    many = len(numbers) > 1
    own = bool(tuple(own_video))
    own_numbers = sorted(set(own_slots) & set(numbers))
    mixed = many and not own and bool(own_numbers) and own_numbers != numbers
    keep = words.removable
    if mixed:
        return MIXED_COST_MANY_MIXED if keep else MIXED_COST_MANY_MIXED_NO_REMOVE
    if own:
        if many:
            return MIXED_OWN_VIDEO_COST_MANY if keep else MIXED_OWN_VIDEO_COST_MANY_NO_REMOVE
        return MIXED_OWN_VIDEO_COST if keep else MIXED_OWN_VIDEO_COST_NO_REMOVE
    if many:
        return MIXED_COST_MANY if keep else MIXED_COST_MANY_NO_REMOVE
    return MIXED_COST if keep else COST_NO_REMOVE


def mixed_failure_mail(
    *,
    to: str,
    business: str,
    clip_id: UUID,
    wait_until: datetime,
    timezone: str,
    base_url: str,
    idempotency_key: str,
    slots: Sequence[int],
    actions: Iterable[str],
    avatar_count: int,
    avatar_too_long: bool = False,
    own_video: Iterable[str] = (),
    own_slots: Sequence[int] = (),
    own_removable: bool = True,
    own_any_removable: bool | None = None,
) -> OutgoingMail:
    """ONE email for a Clip whose avatars AND AI parts failed in the same pass (ADR 50
    §14.5, Deivid 2026-12-17): the failed parts' words as `part_words` says them (their
    own actions), then the avatars' (`avatar_count` of them; `avatar_too_long`: the Clip
    passes 60 s with one — the avatar email's «Tu video quedó muy largo» case), each with
    its own actions. One date: the earlier of the two clocks."""
    if avatar_count < 1:
        raise ValueError("a mixed failure email names at least one avatar")
    words = part_words(
        business=business,
        wait_until=wait_until,
        timezone=timezone,
        slots=slots,
        actions=actions,
        own_video=own_video,
        own_slots=own_slots,
        own_removable=own_removable,
        own_any_removable=own_any_removable,
    )
    if avatar_too_long:
        avatars = MIXED_AVATAR_LONG
    elif avatar_count > 1:
        avatars = MIXED_AVATAR_MANY
    else:
        avatars = MIXED_AVATAR
    deadline = spanish_deadline(wait_until, business_zone(timezone))
    cost = _mixed_cost(words, slots=slots, own_video=own_video, own_slots=own_slots)
    wait = WAIT_MIXED if words.removable else WAIT_MIXED_NO_REMOVE
    return render_mail(
        to=to,
        subject=SUBJECT_MIXED.format(business=business),
        heading=HEADING_MIXED,
        preheader=PREHEADER.format(deadline=deadline),
        paragraphs=(
            words.lead,
            cost,  # right after the parts, before the avatars (ux-designer, 2026-12-18)
            avatars,
            wait.format(business=business, deadline=deadline),
        ),
        footer=FOOTER_MIXED.format(business=business),
        url=video_url(base_url, clip_id),
        base_url=base_url,
        idempotency_key=idempotency_key,
    )


__all__ = [
    "ACTION_WORDS",
    "AI_PART_FAILED",
    "AI_PART_TEMPLATE_VERSION",
    "CHANGE_HINT",
    "MIXED_TEMPLATE_VERSION",
    "TEXTS",
    "PartWords",
    "action_words",
    "ai_part_failure_mail",
    "mixed_failure_mail",
    "part_words",
    "spanish_choice",
    "spanish_list",
]
