"""m-25026640 (ED-08b, delivery 1): a Clip waiting for its «parte con IA» blocks, on its
detail (`/drafts/<id>`) — each part's state and, on a failed one, what the owner may do.

Pure: takes what `creative_provider.clip_parts_wait_read` returns and gives the screen its
words. Which buttons a part gets is the server's (`parts_view`'s `actions`); only «¿Cómo la
hacemos?» is left out when it has no way to offer (founder, 2026-12-22). The words are this
Clip's own («la parte con IA n», `docs/mockups/editor-unico/05-resultado.html`); «Video por
partes» keeps its own.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from qualify_api.creative.clip_ai_part_actions import PART_FAILED_TEXT
from qualify_api.creative.part_actions import PART_SAME_PHOTOS_TEXT

from . import clip_avatar_vm, part_editor_vm, part_review_vm
from .creative_vm import PREVIEW_RECOVERING_TEXT

PART_NAME: Final = "Parte con IA {n}"
LIST_LABEL: Final = "Partes con IA de tu video"

QUEUED: Final = "queued"
CREATING: Final = "creating"
#: stopped behind a part that failed: only the owner's choice moves it
HELD: Final = "held"
READY: Final = "ready"
FAILED: Final = "failed"
REMOVED: Final = "removed"

#: The word and the tone of each state (never colour alone).
STATE_WORDS: Final = {
    QUEUED: "En fila",
    CREATING: "Creándose",
    HELD: "En espera",
    READY: "Lista",
    FAILED: "No salió",
}
STATE_TONES: Final = {
    QUEUED: "neutral",
    CREATING: "info",
    HELD: "neutral",
    READY: "ok",
    FAILED: "error",
}

#: A «Sigue a la anterior» part waiting for the one before it.
WAITING_LINE: Final = "Se crea cuando esté la parte con IA {n}."
HELD_LINE: Final = "Espera a que decidas qué hacer con la parte con IA {n}."
ANNOUNCE: Final = {
    QUEUED: "La parte con IA {n} está en fila.",
    CREATING: "Estamos creando la parte con IA {n}.",
    HELD: "La parte con IA {n} está en espera.",
    READY: "La parte con IA {n} está lista.",
    FAILED: "La parte con IA {n} no salió.",
}
ALL_CREATED: Final = "Las {n} partes con IA están creadas."

#: A failed part the server has no concrete reason for (`PART_FAILED_TEXT`).
NO_REASON_TEXT: Final = "Esta parte no salió. Elige qué hacer con ella."
#: The detail's pill while a part waits for the owner.
DECIDE_BADGE: Final = "Espera tu decisión"
#: No part listed (the only one was removed): what is left, with and without an avatar.
ASSEMBLING: Final = "Estamos armando tu video."
NEEDS_AVATAR: Final = "Falta un avatar para armar tu video."

DECIDE_ONE: Final = "Falta que decidas qué hacer con una parte con IA"
DECIDE_MANY: Final = "Falta que decidas qué hacer con {k} partes con IA"
STATUS_CREATING: Final = "Creando tus partes con IA: van {done} de {total}"
STATUS_READY_ONE: Final = "Tu parte con IA está creada. Estamos armando tu video."
STATUS_READY_MANY: Final = "Tus {n} partes con IA están creadas. Estamos armando tu video."
#: A Clip with avatars whose parts are made before its avatar is (proposed).
STATUS_AVATAR_ONE: Final = "Tu parte con IA está creada. Falta un avatar para armar tu video."
STATUS_AVATAR_MANY: Final = (
    "Tus {n} partes con IA están creadas. Falta un avatar para armar tu video."
)
AVATAR_LINK: Final = "Ver el avatar en Por aprobar"

#: Until when the video waits for the owner's choice, and what happens then.
UNTIL_FIRST: Final = (
    "Elige antes del {when}. Si no, este video se descarta y te devolvemos sus vistas previas."
)
#: …for a part added to a made video.
UNTIL_ADDED: Final = "Elige antes del {when}. Si no, tu video queda como estaba, sin esa parte."
FREE_REMOVE: Final = "Quitar una parte no cuesta nada."

REMOVED_TEXT: Final = "Quitaste la parte con IA {n}. Tu video sigue sin ella."
#: Asked before removing a part the next one continues: that one not made yet…
REMOVE_CONFIRM_WAITING: Final = (
    "¿Quitar la parte con IA {n}? La parte con IA {next} iba a continuarla. Si quitas esta, "
    "la crearemos por separado, así que puede notarse el cambio entre escenas. No usa otra "
    "vista previa."
)
REMOVED_NEXT_TEXT: Final = "Quitaste la parte con IA {n}. Estamos creando la siguiente."
#: …or failed too.
REMOVE_CONFIRM_FAILED: Final = (
    "¿Quitar la parte con IA {n}? La parte con IA {next} tampoco salió. Si quitas esta, "
    "podrás crearla por separado; usa 1 vista previa."
)
#: Why a failed part has no «Quitar» while the one that continues it is not made.
NO_REMOVE: Final = "No puedes quitarla porque la parte con IA {next} empieza donde termina esta."
#: Proposed.
REMOVE_RECIPE_TEXT: Final = (
    "No podemos quitar esta parte, porque sin ella tu video no se puede armar. "
    "Prueba otra de sus opciones."
)
REMOVE_FAILED_TEXT: Final = "No pudimos quitar esta parte. Vuelve a intentarlo en un momento."
CHANGE_NOT_APPLIED_TEXT: Final = (
    "Esta parte ya se estaba creando, así que tu cambio no se aplicó. "
    "Cuando termine, mira cómo quedó."
)
STOPPED_READING_TEXT: Final = (
    "Dejamos de actualizar esta pantalla. Recarga la página para ver cómo va tu video."
)

CHANGE_TITLE: Final = "Cambia la descripción o las fotos"
PHOTOS_HINT: Final = "Toca una foto para usarla o quitarla."
UPLOAD_LABEL: Final = "Subir fotos"
UPLOAD_ARIA: Final = "Subir fotos de tu producto"
UPLOAD_STOP: Final = "Dejar de subir"
UPLOADING_TEXT: Final = "Subiendo tu foto…"
PHOTO_ADDED: Final = "Foto agregada."
#: After the reason, when one bad file of several keeps all of them out.
NONE_ADDED: Final = "No agregamos ninguna. Quita esa y vuelve a elegirlas."
SOME_DID_NOT_FIT_TEXT: Final = (
    "Agregamos {k} de tus {n} fotos; no caben más. Para usar otra, quita una."
)
NO_ROOM_TEXT: Final = "No caben más fotos en esta parte. Quita una para agregar otra."
UPLOAD_FAILED_TEXT: Final = "No pudimos subir tu foto. Vuelve a intentarlo en un momento."
UPLOAD_WAIT: Final = "Espera a que termine de subir tu foto."
OPEN_FAILED_TEXT: Final = "No pudimos abrir esta parte. Vuelve a intentarlo en un momento."
#: The photos were refused and there is no other to choose.
STUCK_REMOVE: Final = (
    "Con esta foto no saldría. Sube otra foto, o quita esta parte para seguir con tu video."
)
STUCK_NEW: Final = "Con esta foto no saldría. Sube otra foto, o crea el video de nuevo."
#: The part's photos are not of the product: they cannot be taken out here, so uploading
#: another one does not help.
_STUCK_OTHER: Final = (
    "Esta parte no salió por una foto que no es de tu producto, y aquí no puedes cambiarla. "
)
STUCK_OTHER_REMOVE: Final = _STUCK_OTHER + "Quita la parte para seguir con tu video."
STUCK_OTHER_NEW: Final = _STUCK_OTHER + "Para seguir, crea el video de nuevo."

# -- a part of a made Clip (delivery 2) -----------------------------------------------------
REDO_LABEL: Final = "Rehacer esta parte"
REDO_ARIA: Final = "Rehacer esta parte: parte con IA {n}"
REDO_SUBMIT: Final = "Crear otra versión"
REDO_TAB_WORDS: Final = "Descripción y fotos"
REDO_QUESTION: Final = "¿Qué quieres cambiar?"
REDO_ONLY_THIS: Final = "Cambia solo esta parte; las demás quedan igual."
REDO_SAME_WORDS: Final = "Puedes dejarla igual para probar otra vez."
#: «¿Cómo la hacemos?», with and without changes waiting in «Descripción y fotos».
REDO_MODE_DROPS: Final = (
    "Lo que cambiaste en «Descripción y fotos» no se incluye. Son dos cambios y se hacen "
    "por separado."
)
#: Its mirror in «Descripción y fotos», with a way chosen in the other panel.
REDO_CHANGE_DROPS: Final = (
    "Lo que elegiste en «¿Cómo la hacemos?» no se incluye. Son dos cambios y se hacen por separado."
)
REDO_MODE_ONLY: Final = "Solo cambia la forma. La descripción y las fotos quedan como estaban."
#: The cost, on one line. With the vistas previas unknown the count is not said.
REDO_COST: Final = "Usa 1 vista previa (te quedan {n}) y 1 de tus {cap} cambios de hoy."
REDO_COST_LAST: Final = "Usa 1 vista previa (te queda 1) y 1 de tus {cap} cambios de hoy."
REDO_COST_UNKNOWN: Final = "Usa 1 vista previa y 1 de tus {cap} cambios de hoy."
#: Beside «Editar texto», off while a part's panel is open.
TEXT_WAITS_FOR_PARTS: Final = "Termina o cancela lo de tus partes antes."
#: A part with a saved trim: the new version keeps that stretch's length.
REDO_TRIM_NOTE: Final = "Se mantiene tu recorte: seguirá durando lo mismo."
REDO_CAP_TEXT: Final = "Ya usaste los {cap} cambios de hoy. Mañana podrás rehacer esta parte."
#: While a part of a made Clip is made again.
REDOING_STATUS: Final = "Estamos creando otra versión de la parte con IA {n}."
REDOING_KEEPS: Final = (
    "Si la parte no sale, tu video queda como está y te devolvemos la vista previa. "
    "El cambio de hoy sí cuenta."
)

RETRY: Final = "retry"
CHANGE: Final = "change"
MAKE_NEW: Final = "make_new"
CHANGE_MODE: Final = "change_mode"
REMOVE: Final = "remove"
#: (words, accessible name, spends on the tap, the main one)
_BUTTONS: Final = {
    RETRY: ("Intentar de nuevo", "Intentar de nuevo la parte con IA {n}", True, True),
    CHANGE: ("Cambiar", "Cambiar la parte con IA {n}", False, False),
    MAKE_NEW: ("Hacerla nueva", "Hacerla nueva: parte con IA {n}", True, True),
    CHANGE_MODE: (
        part_editor_vm.QUESTION,
        "¿Cómo la hacemos? Parte con IA {n}",
        False,
        False,
    ),
    REMOVE: ("Quitar parte", "Quitar la parte con IA {n}", False, False),
}

#: The final button of each panel (the one that spends).
CHANGE_SUBMIT: Final = _BUTTONS[RETRY][0]
MODE_SUBMIT: Final = "Crear esta parte"
CANCEL: Final = "Cancelar"
MODE_NEEDS_CHOICE: Final = "Elige otra opción."

# -- «Agregar parte con IA» on a made Clip (m-25142982, words approved by the founder) -------
ADD_LABEL: Final = "Agregar parte con IA"
ADD_ONLY_THIS: Final = "Solo se crea esta parte. Lo demás de tu video queda igual."
ADD_SECONDS_LABEL: Final = "¿Cuánto dura?"
#: Under 4 s the part is made at the generation's minimum and that is what the month pays.
ADD_SHORT_NOTE: Final = (
    "Se crea de {min} s y, al aprobar tu video, usa {min} s de tu mes. En tu video se ven {n} s."
)
ADD_PLACE_LABEL: Final = "¿Dónde va?"
ADD_PLACE_FIRST: Final = "Al principio"
#: By what the block is: a photo or video is numbered among all the blocks, a part with AI
#: among the parts with AI, as «Rehacer» and «Recortar» number it; an avatar among the
#: avatars, as the editor's track does.
ADD_PLACE_AFTER: Final = {
    "photo": "Después de la foto {n}",
    "video": "Después del video {n}",
    "ai_part": "Después de la parte con IA {n}",
    "avatar": "Después del avatar {n}",
}
ADD_PLACE_LAST: Final = "Al final"
ADD_SUBMIT: Final = "Agregar parte"
ADD_ON_TRACKS_LINE: Final = (
    "Esta parte usará las «Fotos de referencia» y los «Videos de referencia» de tu video."
)
ADD_FAILED_TEXT: Final = "No pudimos agregar esta parte. Vuelve a intentarlo en un momento."
#: The video changed under the open panel: the place is chosen again. Only this screen's
#: (`CLIP_MOVED_TEXT` of the server stays where the panel cannot take another choice).
ADD_MOVED_TEXT: Final = "Tu video cambió mientras tanto. Elige de nuevo dónde va esta parte."
ADD_CAP_TEXT: Final = "Ya usaste los {cap} cambios de hoy. Mañana podrás agregar esta parte."
#: No second left under 60 s: with «Recortar partes» on screen, and without it. Only this
#: screen's: the editor of «Crear publicación» keeps `ai_block_vm.FULL_SECONDS_LINE`.
ADD_FULL_TRIM_TEXT: Final = (
    "Tu video ya dura 60 s, el máximo. Acorta una parte en «Recortar partes» para agregar otra."
)
#: The same where «Editar video» took the place of «Recortar partes» (m-25389196).
ADD_FULL_EDIT_TEXT: Final = (
    "Tu video ya dura 60 s, el máximo. Acorta una parte en «Editar video» para agregar otra."
)
ADD_FULL_TEXT: Final = "Tu video ya dura 60 s, el máximo. Crea un video nuevo para agregar más."


@dataclass
class PartButton:
    action: str
    label: str
    aria_label: str
    #: the tap itself spends a vista previa (the cost is said beside it)
    spends: bool = False
    primary: bool = False


@dataclass
class PartRow:
    part_id: str
    n: int
    name: str
    state: str
    word: str
    tone: str
    detail: str = ""
    notice: str = ""
    buttons: list[PartButton] = field(default_factory=list)
    #: what «Quitar parte» asks first ("" = removed at once)
    remove_confirm: str = ""
    #: why there is no «Quitar parte" ("" = nothing to say)
    remove_note: str = ""
    #: what is said once it is removed
    removed_says: str = ""
    #: m-25419940: its paid video is being recovered by itself
    recovering: bool = False


def rows(parts: Sequence[Any], *, avatar_failed: bool = False) -> list[PartRow]:
    """The parts the Clip still waits for or has, in their places and numbered without a
    gap. A removed part is not listed, nor a failed one that offers nothing: the Clip no
    longer waits for it."""
    kept = sorted(
        (p for p in parts if p.state != REMOVED and (p.state != FAILED or p.actions)),
        key=lambda p: p.slot,
    )
    #: continues the AI part before it (one that continues the owner's own video does not)
    follows = [at > 0 and p.mode == "extend" and not p.own_video for at, p in enumerate(kept)]
    out: list[PartRow] = []
    #: m-25419940: «sigue en camino» asks nothing of the owner: not said while he must act
    owner_waits = avatar_failed or any(p.state == FAILED for p in kept)
    #: the failed part the held ones wait for
    culprit = 0
    for at, part in enumerate(kept):
        n = at + 1
        state, detail = str(part.state), ""
        if state == CREATING and follows[at] and out[at - 1].state in (FAILED, HELD):
            state = HELD
            detail = HELD_LINE.format(n=culprit)
        elif state == CREATING and follows[at] and out[at - 1].state != READY:
            state = QUEUED
            detail = WAITING_LINE.format(n=n - 1)
        elif state == CREATING and part.queued:
            state = QUEUED
        recovering = part.recovering and state in (CREATING, QUEUED) and not owner_waits
        if recovering:
            detail = PREVIEW_RECOVERING_TEXT
        if state == FAILED:
            culprit, detail = n, part.owner_text or ""
            if detail == PART_FAILED_TEXT:  # no concrete reason: this screen's own words
                detail = NO_REASON_TEXT
        buttons = [_button(a, n) for a in part.actions if _offered(a, part)]
        confirm = note = ""
        removed = REMOVED_TEXT
        if at + 1 < len(kept) and follows[at + 1]:
            following = kept[at + 1].state
            if REMOVE in part.actions:
                if following == CREATING:  # waiting: it is made on its own, free
                    confirm, removed = REMOVE_CONFIRM_WAITING, REMOVED_NEXT_TEXT
                elif following == FAILED:
                    confirm = REMOVE_CONFIRM_FAILED
                confirm = confirm.format(n=n, next=n + 1)
            elif state == FAILED and following == CREATING:
                note = NO_REMOVE.format(next=n + 1)
        out.append(
            PartRow(
                part_id=str(part.part_id),
                n=n,
                name=PART_NAME.format(n=n),
                state=state,
                word=STATE_WORDS[state],
                tone=STATE_TONES[state],
                detail=detail,
                notice=part.notice_text or "",
                buttons=buttons,
                remove_confirm=confirm,
                remove_note=note,
                removed_says=removed.format(n=n),
                recovering=recovering,
            )
        )
    return out


def _offered(action: str, part: Any) -> bool:
    """The server's actions, but «¿Cómo la hacemos?» only with a way to offer besides the
    one «Hacerla nueva» already gives — always where nothing else remakes the part (the
    owner's own video cannot be continued)."""
    if action not in _BUTTONS:
        return False
    if action != CHANGE_MODE or not {RETRY, CHANGE, MAKE_NEW} & set(part.actions):
        return True
    given = "reference" if MAKE_NEW in part.actions else ""
    return any(mode != given for mode in part.open_modes)


def _button(action: str, n: int) -> PartButton:
    label, aria, spends, primary = _BUTTONS[action]
    return PartButton(action, label, aria.format(n=n), spends=spends, primary=primary)


def making(shown: Sequence[PartRow]) -> bool:
    return any(row.state in (QUEUED, CREATING) for row in shown)


def waits_for_owner(shown: Sequence[PartRow], *, avatar_pending: bool) -> bool:
    """Nothing is being made and something else has to happen first: the owner's choice on
    a part, or an avatar. The screen then reads less often."""
    return not making(shown) and (avatar_pending or any(row.state == FAILED for row in shown))


def to_decide(shown: Sequence[PartRow]) -> int:
    """How many parts wait for the owner's choice."""
    return sum(1 for row in shown if row.state == FAILED)


def status_line(
    shown: Sequence[PartRow], *, avatar_pending: bool = False, redoing: bool = False
) -> str:
    """With no part listed (the only one was removed) only the video is left to put
    together. `redoing`: a made Clip, one of its parts being made again."""
    if redoing:
        again = next((row for row in shown if row.state in (QUEUED, CREATING)), None)
        if again is not None:
            return REDOING_STATUS.format(n=again.n)
    total = len(shown)
    if not total:
        return NEEDS_AVATAR if avatar_pending else ASSEMBLING
    failed = to_decide(shown)
    if failed:
        return DECIDE_ONE if failed == 1 else DECIDE_MANY.format(k=failed)
    done = sum(1 for row in shown if row.state == READY)
    if done < total:
        return STATUS_CREATING.format(done=done, total=total)
    if avatar_pending:
        return STATUS_AVATAR_ONE if total == 1 else STATUS_AVATAR_MANY.format(n=total)
    return STATUS_READY_ONE if total == 1 else STATUS_READY_MANY.format(n=total)


def announcement(
    before: dict[str, str], shown: Sequence[PartRow], *, avatar_pending: bool = False
) -> str:
    """What the live region says after a read: the last part that changed, or that all are
    made. `before`: each part's state on the read before (empty on the first: silent)."""
    changed = [r for r in shown if r.part_id in before and before[r.part_id] != r.state]
    if not changed:
        return ""
    if all(r.state == READY for r in shown):
        if avatar_pending:
            return status_line(shown, avatar_pending=True)
        if len(shown) > 1:
            return ALL_CREATED.format(n=len(shown))
    return ANNOUNCE[changed[-1].state].format(n=changed[-1].n)


def until_line(when: datetime | None, *, added: bool) -> str:
    """`when`: already in the business's zone. "" without a deadline."""
    if when is None:
        return ""
    text = UNTIL_ADDED if added else UNTIL_FIRST
    # the hour ends in «p. m.»: one full stop, not two
    return text.format(when=clip_avatar_vm.day_time_text(when)).replace("m.. ", "m. ")


def cost_line(previews: tuple[int, int, str] | None) -> tuple[str, bool]:
    """(what a spending button says beside it, no vista previa left). `previews`:
    (left, quota, renews), None when unknown or without a quota — then the plain note,
    never a block (the service still refuses what it cannot pay)."""
    if previews is None or previews[1] <= 0:
        return part_review_vm.CHANGE_NOTE, False
    left, _quota, renews = previews
    if left <= 0:
        if renews:
            return part_review_vm.NO_PREVIEWS_TEXT.format(renews=renews), True
        return part_review_vm.NO_PREVIEWS_SOON_TEXT, True
    if left == 1:
        return "Usa 1 vista previa. Te queda 1.", False
    return part_review_vm.CHANGE_USE_TEXT.format(p=left), False


def redo_cost_line(previews: tuple[int, int, str] | None, *, cap: int) -> tuple[str, bool]:
    """(the one line beside «Crear otra versión», no vista previa left — then it is only
    the reason). `previews` as `cost_line`."""
    line, out = cost_line(previews)
    if out:
        return line, True
    if previews is None or previews[1] <= 0:
        return REDO_COST_UNKNOWN.format(cap=cap), False
    if previews[0] == 1:
        return REDO_COST_LAST.format(cap=cap), False
    return REDO_COST.format(n=previews[0], cap=cap), False


def change_reason(
    description: str,
    selected: Collection[str],
    initial: Collection[str],
    *,
    choices: Collection[str],
    all_keys: Collection[str],
    retry_offered: bool,
    remove_offered: bool,
) -> str:
    """Why «Intentar de nuevo» of «Cambiar» is off ("" = on). `initial`: the part's product
    photos; `choices`: the ones it can choose from; `all_keys`: every photo of the part.
    Without «Intentar de nuevo» on the part, its photos are what was refused: they have to
    change, and when they cannot the owner is told what to do instead. A part whose only
    photos are not of the product cannot change them here."""
    if not retry_offered and all_keys and not initial:
        return STUCK_OTHER_REMOVE if remove_offered else STUCK_OTHER_NEW
    if not retry_offered and not set(selected) - set(initial):
        # nothing new chosen yet: can the owner change the photos with the ones on screen?
        can_change = len(initial) > 1 or bool(set(choices) - set(initial))
        if not can_change:
            return STUCK_REMOVE if remove_offered else STUCK_NEW
    if not description.strip():
        return part_review_vm.DESCRIPTION_REQUIRED
    if initial and not selected:
        return part_review_vm.PHOTO_REQUIRED
    if not retry_offered and set(selected) == set(initial):
        return PART_SAME_PHOTOS_TEXT
    return ""
