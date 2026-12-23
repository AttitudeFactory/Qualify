"""m-25026640 (ED-08b, delivery 1): a Clip waiting for its «parte con IA» blocks, on its
detail (`/drafts/<id>`) — each part's state and, on a failed one, what the owner may do.

Pure: takes what `creative_provider.clip_parts_wait_read` returns and gives the screen its
words. Which buttons a part gets is the server's (`parts_view`'s `actions`), never decided
here. Copy is reused from «Video por partes» (`part_progress_vm`, `part_review_vm`) with
«la parte con IA n», as the signed mockup says (`docs/mockups/editor-unico/05-resultado.html`).
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from qualify_api.creative.part_actions import PART_SAME_PHOTOS_TEXT

from . import clip_avatar_vm, part_editor_vm, part_progress_vm, part_review_vm

PART_NAME: Final = "Parte con IA {n}"

QUEUED: Final = "queued"
CREATING: Final = "creating"
READY: Final = "ready"
FAILED: Final = "failed"
REMOVED: Final = "removed"

#: The word and the tone of each state (never colour alone).
STATE_WORDS: Final = {
    QUEUED: "En fila",
    CREATING: "Creándose",
    READY: "Lista",
    FAILED: "No salió",
}
STATE_TONES: Final = {QUEUED: "neutral", CREATING: "info", READY: "ok", FAILED: "error"}

#: A «Sigue a la anterior» part waiting for the one before it.
WAITING_LINE: Final = "Se crea cuando esté la parte con IA {n}."
ANNOUNCE: Final = {
    QUEUED: "La parte con IA {n} está en fila.",
    CREATING: "Estamos creando la parte con IA {n}.",
    READY: "La parte con IA {n} está lista.",
    FAILED: "La parte con IA {n} no salió.",
}

#: Until when the video waits for the owner's choice, and what happens then.
UNTIL_FIRST: Final = (
    "Elige antes del {when}. Si no, no armamos este video y no se descuentan tus vistas previas."
)
#: …for a part added to a made video: the video is assembled without it.
UNTIL_ADDED: Final = "Elige antes del {when}. Si no, armamos tu video sin esa parte."

RETRY: Final = "retry"
CHANGE: Final = "change"
MAKE_NEW: Final = "make_new"
CHANGE_MODE: Final = "change_mode"
REMOVE: Final = "remove"
#: (words, accessible name, spends on the tap, the solid one)
_BUTTONS: Final = {
    RETRY: ("Intentar de nuevo", "Intentar de nuevo la parte con IA {n}", True, True),
    CHANGE: ("Cambiar", "Cambiar la parte con IA {n}", False, False),
    MAKE_NEW: ("Hacerla nueva", "Hacer nueva la parte con IA {n}", True, True),
    CHANGE_MODE: (
        part_editor_vm.QUESTION,
        "Elegir cómo hacemos la parte con IA {n}",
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
    #: its place among the parts (`slot`), to tell its changes apart between reads
    slot: int = 0


def rows(parts: Sequence[Any]) -> list[PartRow]:
    """The parts kept, in their places and numbered without a gap."""
    kept = sorted((p for p in parts if p.state != REMOVED), key=lambda p: p.slot)
    out: list[PartRow] = []
    #: the part before this one is not going to be made until the owner chooses
    held = False
    for at, part in enumerate(kept):
        n = at + 1
        state, detail = str(part.state), ""
        follows = part.mode == "extend" and at > 0
        if state == CREATING and follows and out[at - 1].state != READY:
            state = QUEUED
            detail = WAITING_LINE.format(n=n - 1)
            held = held or out[at - 1].state == FAILED
        else:
            held = False
            if state == CREATING and part.queued:
                state = QUEUED
        if state == FAILED:
            detail = part.owner_text or ""
        following = kept[at + 1] if at + 1 < len(kept) else None
        confirm = ""
        if REMOVE in part.actions and following is not None and following.mode == "extend":
            confirm = part_progress_vm.REMOVE_CONFIRM_TEXT.format(n=n, next=n + 1)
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
                buttons=[_button(a, n) for a in part.actions if a in _BUTTONS],
                remove_confirm=confirm,
                slot=part.slot,
            )
        )
    return out


def _button(action: str, n: int) -> PartButton:
    label, aria, spends, primary = _BUTTONS[action]
    return PartButton(action, label, aria.format(n=n), spends=spends, primary=primary)


def making(shown: Sequence[PartRow]) -> bool:
    """Something is being made or in line for it — not a part that waits for one that
    failed, which only the owner's choice moves."""
    held: set[int] = set()
    for at, row in enumerate(shown):
        before = shown[at - 1] if at else None
        waits = row.state == QUEUED and row.detail == WAITING_LINE.format(n=row.n - 1)
        if waits and before is not None and (before.state == FAILED or before.n in held):
            held.add(row.n)
    return any(row.state in (QUEUED, CREATING) and row.n not in held for row in shown)


def keeps_reading(shown: Sequence[PartRow]) -> bool:
    """Read again: something is being made, or nothing failed and the server is about to
    assemble the video by itself."""
    return making(shown) or not any(row.state == FAILED for row in shown)


def status_line(shown: Sequence[PartRow]) -> str:
    total = len(shown)
    if not total:
        return ""
    failed = sum(1 for row in shown if row.state == FAILED)
    if failed:
        if failed == 1:
            return part_progress_vm.DECIDE_TITLE_ONE
        return part_progress_vm.DECIDE_TITLE_MANY.format(k=failed)
    done = sum(1 for row in shown if row.state == READY)
    if done < total:
        return part_progress_vm.STATUS_CREATING.format(done=done, total=total)
    if total == 1:
        return part_progress_vm.STATUS_READY_ONE
    return part_progress_vm.STATUS_READY_MANY.format(total=total)


def announcement(before: dict[str, str], shown: Sequence[PartRow]) -> str:
    """What the live region says after a read: the last part that changed, or that all are
    made. `before`: each part's state on the read before (empty on the first: silent)."""
    changed = [r for r in shown if r.part_id in before and before[r.part_id] != r.state]
    if not changed:
        return ""
    if len(shown) > 1 and all(r.state == READY for r in shown):
        return part_progress_vm.ALL_CREATED_TEXT.format(total=len(shown))
    return ANNOUNCE[changed[-1].state].format(n=changed[-1].n)


def until_line(when: datetime | None, *, added: bool) -> str:
    """`when`: already in the business's zone. "" without a deadline."""
    if when is None:
        return ""
    text = UNTIL_ADDED if added else UNTIL_FIRST
    return text.format(when=clip_avatar_vm.day_time_text(when))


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


def change_reason(
    description: str,
    selected: Collection[str],
    initial: Collection[str],
    *,
    retry_offered: bool,
) -> str:
    """Why «Intentar de nuevo» of «Cambiar» is off ("" = on). Without «Intentar de nuevo»
    on the part, its photos are what was refused: they have to change."""
    if not description.strip():
        return part_review_vm.DESCRIPTION_REQUIRED
    if initial and not selected:
        return part_review_vm.PHOTO_REQUIRED
    if not retry_offered and initial and set(selected) == set(initial):
        return PART_SAME_PHOTOS_TEXT
    return ""


def removed_notice(n: int, left: int) -> str:
    return part_progress_vm.removed_notice(n, left)
