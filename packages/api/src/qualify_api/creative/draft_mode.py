"""Seedance 2.5 draft mode (m-24820142): the state a video made as a 480p draft carries.

A model with a draft mode (2.5) makes every video as a cheap 480p draft; approving the
piece turns it into the 1080p final from the draft's task id alone
(`MediaProducer.finalize`), which then REPLACES the draft in the same `image_assets`
row — every reader (Piezas, downloads, the Planificador) keeps reading the piece's one
video. What the final needs lives in that row's `params["draft"]`.

Its own small module so the Planificador can tell a draft from a final without
importing the media producer.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from qualify_creative.adapters.byteplus_ark import DRAFT_TTL_SECONDS
from qualify_creative.queue_errors import FINAL_EXPIRED_TEXT, uncertain_error

#: `params["draft"]["status"]`: the 480p draft waiting for approval; the final being
#: made; the final in place; the final failed (retried while the draft id lives).
DRAFT_READY = "draft"
DRAFT_RENDERING = "rendering"
DRAFT_FINAL = "final"
DRAFT_FINAL_SCHEDULED = "final_scheduled"
DRAFT_FINAL_READY = "final_ready"
DRAFT_FAILED = "failed"
#: Client-facing: no vendor name (qualify-copy-es) — what the operator does next.
DRAFT_EXPIRED_TEXT = (
    "Las vistas previas duran 7 días. Crea la publicación otra vez para tener una nueva."
)
#: An approved piece whose final was never ordered (the approval was saved, ordering
#: it failed): the operator orders it with «Reintentar».
FINAL_NOT_ORDERED_TEXT = "El video final no se llegó a pedir. Inténtalo de nuevo."


def draft_state(params: Mapping[str, object] | None) -> Mapping[str, Any] | None:
    """The draft block of a video's `params`, or None for a video made directly."""
    block = (params or {}).get("draft")
    return block if isinstance(block, Mapping) else None


def draft_pending(params: Mapping[str, object] | None) -> bool:
    """A video still at its 480p draft — not publishable until its final is in place."""
    block = draft_state(params)
    if block is None:
        return False
    from qualify_api.creative.final_review import final_confirmed

    return not final_confirmed(params, object_key=block.get("final_object_key"))


#: m-25111780: the vendor task id of a paid raw 1080p (`raw_final.task_id`) whose spend
#: is not in `creative_usage_events` yet. Written with the raw file the moment it is
#: kept (before the final is settled), cleared by the settle that records that spend in
#: the same transaction. A pass that finishes the final from the kept file while the
#: marker still names its task records the spend then — once per task id, never twice.
#: A block whose `raw_final` names a task but no mark has that spend recorded already.
#: m-25112161: the event now names its task too (`vendor_task_id`, unique per tenant,
#: 0179) and a repeat adds no spend; the mark stays because it is what tells a raw
#: file paid and NOT recorded from one recorded before the column existed (rows with
#: no task id), so a pass never rebuilds — and counts twice — an older spend.
#: Known limit (m-25112161): a raw T1 marked due that turns out unreadable is handed
#: to the settle of the pass that pays T2 in its place (recorded on T1's key). If THAT
#: settle is rolled back too (a second lost lease in a row), T1 is gone from the block —
#: `on_raw_kept` already wrote T2 over it — and its spend stays only in the cost log.
#: Keeping T1's record in the block until recorded would mean a second durable write
#: path (`on_raw_kept` + the settle + the next pass's rebuild), not worth it for a case
#: that needs two lost leases and an unreadable store object together.
FINAL_USAGE_DUE = "final_usage_due"
#: A final that failed and whose refund could not be saved: `{"attempt", "error"}` of the
#: order that failed. It stays `rendering` and charged until both are written together.
FINAL_FAILURE_DUE = "final_failure_due"
#: m-25419928: a paid final whose file could not be brought in time (`final_recovery`). Its
#: seconds went back; it is never asked nor resumed again.
FINAL_LOST = "final_lost"
FINAL_LOST_TEXT = "No pudimos recuperar tu video final."
#: m-25434896: a final cancelled before it was sent because its video could not be completed
#: (`parts.cancel_unsent_finals`). While another part explains the close, this one is not its
#: cause, whatever its vista previa reads later. Cleared when it is ordered again.
FINAL_UNSENT = "final_unsent_incomplete"
#: m-25419928: a final on its way that no tap moves (`final_orders.unclosed_blocks`).
FINAL_RECOVERING = "final_recovering"
FINAL_RECOVERING_TEXT = "Tu video final sigue en camino. No tienes que hacer nada."


def lost_final_text(*, given_back: bool, seconds: int) -> str:
    """The end of a final that was lost, in the founder's words; the refund is said only when
    it is on record, with its seconds when they are known."""
    if not given_back:
        return f"{FINAL_LOST_TEXT} Para tenerlo, crea la publicación otra vez."
    amount = f"los {seconds} segundos" if seconds > 1 else "sus segundos"
    return (
        f"No pudimos recuperar tu video final y te devolvimos {amount}. "
        "Para tenerlo, crea la publicación otra vez."
    )


_UNRECOVERED = "No pudimos recuperar "


def lost_part_text(*, given_back: bool) -> str:
    """`lost_final_text` for a video made of parts (a Clip, a video by parts) one of whose
    paid finals was lost (founder's words): the video can no longer be made."""
    refund = " y te devolvimos sus segundos" if given_back else ""
    return (
        f"{_UNRECOVERED}una parte de tu video final{refund}. "
        "Para tenerlo, crea la publicación otra vez."
    )


#: m-25434896: what ended a video that can no longer be completed, as `closed_video_text`
#: says it. `stopped`: used up, blocked or in doubt.
_CLOSED_WORDS: dict[str, tuple[str, str]] = {
    "lost": (
        f"{_UNRECOVERED}una parte de tu video final, así que no podemos completarlo.",
        "Para tenerlo, crea la publicación otra vez.",
    ),
    "stopped": (
        "No pudimos preparar una parte de tu video final, así que no podemos completarlo.",
        "Crea otra publicación para tenerlo.",
    ),
    "expired": (
        "Pasó mucho tiempo y ya no podemos preparar una parte de tu video final.",
        "Crea otra publicación para tenerlo.",
    ),
    "cancelled": (
        "Se canceló una parte de tu video final, así que no podemos completarlo.",
        "Crea otra publicación para tenerlo.",
    ),
}


def closed_video_text(cause: str, *, seconds: int, pending: int = 0) -> str:
    """What the owner reads of a closed video (m-25434896): why, the seconds the ledger
    gave back (`seconds`), those of the parts still on their way (`pending`) and what to
    do. Pure."""
    what, todo = _CLOSED_WORDS[cause]
    back = "Te devolvimos 1 segundo." if seconds == 1 else f"Te devolvimos los {seconds} segundos."
    if pending == 1:
        back += " El otro segundo vuelve cuando termine la parte que sigue en proceso."
    elif pending > 1:
        back += f" Los otros {pending} vuelven cuando termine la parte que sigue en proceso."
    return f"{what} {back} {todo}"


def says_closed(words: str) -> bool:
    """Whether `words` (the server's) are a closed video's (`closed_video_text`): it will
    never have its final and its seconds are back."""
    return any(words.startswith(f"{what} Te devolvimos ") for what, _ in _CLOSED_WORDS.values())


def says_lost(words: str) -> bool:
    """Whether `words` (the server's) say a paid final was lost."""
    return words.startswith(_UNRECOVERED)


def final_failure_due(block: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """The failure still owed by the order this final is at; a new order owes nothing."""
    due = (block or {}).get(FINAL_FAILURE_DUE)
    waiting = (DRAFT_RENDERING, DRAFT_FINAL_SCHEDULED)
    if block is None or block.get("status") not in waiting or not isinstance(due, Mapping):
        return None
    return due if due.get("attempt") == block.get("attempt") else None


def raw_final_task_id(raw: Mapping[str, Any] | None) -> str | None:
    """The vendor task id of a raw 1080p record, or None when it did not come back."""
    task = (raw or {}).get("task_id")
    return task if isinstance(task, str) and task else None


def kept_raw_final(block: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """The paid 1080p final a failed finish left in the store (`raw_final`, with its
    `key` and provenance), or None: a retry finishes it instead of paying again."""
    raw = (block or {}).get("raw_final")
    if isinstance(raw, Mapping) and isinstance(raw.get("key"), str) and raw["key"]:
        return raw
    return None


def approved_join(block: Mapping[str, Any]) -> bool:
    """m-25434911: the join of a video by parts, once approved. Its date is its oldest
    part's, and each part answers for its own expiry: the join itself has none."""
    return block.get("finish") == "join" and bool(block.get("approved_fingerprint"))


def draft_expired(block: Mapping[str, Any], now: float | None = None) -> bool:
    """Whether the draft's id can no longer make a final (7 days from `created_at`,
    Unix seconds). A draft whose date did not come back is left for ModelArk to judge;
    one whose raw final is already paid for and kept (`kept_raw_final`) needs the
    vendor no more, so it never expires. Nor does an approved join (`approved_join`)."""
    if kept_raw_final(block) is not None or approved_join(block):
        return False
    created = block.get("created_at")
    if isinstance(created, bool) or not isinstance(created, int | float):
        return False
    return (time.time() if now is None else now) - created >= DRAFT_TTL_SECONDS


def preview_expired(block: Mapping[str, Any], now: float | None = None) -> bool:
    """`draft_expired` as a piece's final reads it: a lost final stays lost, with what was
    given back, also once its vista previa is past its days (m-25419928)."""
    return not block.get(FINAL_LOST) and draft_expired(block, now)


def draft_expires_at(params: list[Mapping[str, object] | None]) -> float | None:
    """When the first of a piece's vistas previas stops being able to give its video
    final (Unix seconds: its `created_at` + 7 days) — for «Apruébala antes del …»
    (founder, 2026-10-24). Only drafts still waiting count (not a final, not one whose
    paid final is kept); None when there is none, or no date came back."""
    ends = []
    for block in (draft_state(p) for p in params):
        if block is None or kept_raw_final(block) is not None or approved_join(block):
            continue
        if str(block.get("status") or DRAFT_READY) not in (DRAFT_READY, DRAFT_FAILED):
            continue
        created = block.get("created_at")
        if isinstance(created, bool) or not isinstance(created, int | float):
            continue
        ends.append(float(created) + DRAFT_TTL_SECONDS)
    return min(ends) if ends else None


#: A final still `rendering` this long after its work started (ordered, or claimed by
#: the thread making it) was left by a dead process (an `InlineDispatcher` thread dies
#: with it): the operator may order it again. Over the Seedance adapter's 8-minute poll
#: window plus the download and the re-encode.
FINAL_STALE_SECONDS = 20 * 60
#: What a final left half-made by a dead process says on the screen.
FINAL_STALE_TEXT = (
    "El video final se quedó a medias. Toca Reintentar: sigue donde quedó, sin cobrarte otra vez."
)


def final_stale(block: Mapping[str, Any] | None, now: float | None = None) -> bool:
    """A final `rendering` past `FINAL_STALE_SECONDS` since its work last started."""
    if block is None or block.get("status") != DRAFT_RENDERING:
        return False
    started = block.get("rendering_at")
    if isinstance(started, bool) or not isinstance(started, int | float):
        return False
    return (time.time() if now is None else now) - started >= FINAL_STALE_SECONDS


def final_retryable(
    block: Mapping[str, Any] | None, now: float | None = None, *, approved: bool = False
) -> bool:
    """A final the operator may order again: it failed, or a dead process left it — or,
    on an `approved` piece, it was never ordered (the approval was saved and ordering
    the finals failed: still at its draft)."""
    if block is None:
        return False
    if block.get("error") == FINAL_EXPIRED_TEXT or block.get("failure_reason") == "cancelled":
        return False
    if uncertain_error(block.get("failure_reason")) or uncertain_error(block.get("error")):
        return False
    status = block.get("status") or DRAFT_READY
    if approved and status == DRAFT_READY:
        return True
    return status == DRAFT_FAILED or final_stale(block, now)


def draft_rendering(params: list[Mapping[str, object] | None], now: float | None = None) -> bool:
    """Whether any of a piece's videos has its final being made right now (not stale) —
    what keeps the screen polling even when another video of it already failed."""
    return any(
        block.get("status") == DRAFT_RENDERING and not final_stale(block, now)
        for block in (draft_state(p) for p in params)
        if block is not None
    )


#: `draft_summary` adds this state: a draft (or a failed final) whose id expired.
DRAFT_EXPIRED = "expired"
#: Which state a piece with several draft videos (a carousel) shows: the one that
#: needs the operator first.
_SUMMARY_ORDER = (
    DRAFT_EXPIRED,
    DRAFT_FAILED,
    DRAFT_RENDERING,
    DRAFT_FINAL_READY,
    DRAFT_FINAL_SCHEDULED,
    DRAFT_READY,
    DRAFT_FINAL,
)


def draft_summary(
    params: list[Mapping[str, object] | None],
    now: float | None = None,
    *,
    approved: bool = False,
) -> tuple[str, str | None, str]:
    """A piece's draft videos as one state for its screen: (state, the drafts' cost in
    USD as a string or None, the last failure's words). State "" = no draft video. On an
    `approved` piece a video still at its draft never had its final ordered: it shows
    as failed, so the screen offers to order it (`final_retryable`)."""
    blocks = [block for block in (draft_state(p) for p in params) if block is not None]
    if not blocks:
        return "", None, ""
    states = []
    errors = []
    for block in blocks:
        status = str(block.get("status") or DRAFT_READY)
        if status == DRAFT_FINAL:
            from qualify_api.creative.final_review import final_confirmed

            if not final_confirmed({"draft": block}, object_key=block.get("final_object_key")):
                status = DRAFT_FINAL_READY
        if status not in _SUMMARY_ORDER:
            status = DRAFT_READY
        if block.get("error") == FINAL_EXPIRED_TEXT and status != DRAFT_FINAL:
            status = DRAFT_EXPIRED
            errors.append(FINAL_EXPIRED_TEXT)
        elif final_stale(block, now):
            # a dead process left it: retryable, like a failed final (`final_retryable`)
            status = DRAFT_FAILED
            errors.append(FINAL_STALE_TEXT)
        elif approved and status == DRAFT_READY:
            status = DRAFT_FAILED
            errors.append(FINAL_NOT_ORDERED_TEXT)
        elif block.get("error"):
            errors.append(str(block["error"]))
        if status in (DRAFT_READY, DRAFT_FAILED) and preview_expired(block, now):
            status = DRAFT_EXPIRED
        states.append(status)
    uncertain = next((error for error in errors if uncertain_error(error)), None)
    state = DRAFT_FAILED if uncertain else min(states, key=_SUMMARY_ORDER.index)
    costs = [block.get("cost_usd") for block in blocks]
    cost = None
    if all(isinstance(c, str) and c for c in costs):
        cost = str(sum((Decimal(str(c)) for c in costs), Decimal(0)))
    expired_error = FINAL_EXPIRED_TEXT if FINAL_EXPIRED_TEXT in errors else None
    return state, cost, uncertain or expired_error or (errors[-1] if errors else "")
