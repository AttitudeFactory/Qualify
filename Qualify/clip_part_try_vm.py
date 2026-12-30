"""«Probar esta parte» (m-25026640): what the AI part's panel says, pure — no Reflex, no
database, no network.

The screen never works out a cost or a chain: what a touch would do is the server's
`ClipAiPartsService.try_quote` (`previews`, `reused`, `refusal`), the button's label is its
`try_button_text` and the live tries are its `tries_of`. This module only turns those into
the one button of the panel, its line and its status.

Words: the contract (`docs/contrato-editor-unico.md`, «Probar esta parte»), the server's own
texts and the signed design m-25026602. Nothing is invented here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from qualify_api.creative.clip_ai_parts import (
    QUEUE_OFF_CODE,
    TRY_CHAIN_HINT,
    try_button_text,
)
from qualify_api.creative.part_extend import PREVIOUS_TRY_FAILED_TEXT
from qualify_api.creative.part_progress import PartState

from . import ai_block_vm, part_progress_vm, part_review_vm

#: «Ver la prueba» found no video to show.
OPEN_FAILED_LINE: Final = part_review_vm.REVIEW_FAILED_TEXT

#: What the button does when tapped.
ACTION_SEND: Final = "send"
ACTION_PLAY: Final = "play"
ACTION_READ: Final = "read"

#: A try's statuses the screen tells apart (`content_drafts.status`).
MAKING: Final = "drafting"
MADE: Final = "generated"
FAILED: Final = "failed"


def failed_line(n: int, detail: str = "") -> str:
    """A try that did not come out: the server's own words when the part before it was
    gone, else the screen's words for a failed part (design D16)."""
    if detail == PREVIOUS_TRY_FAILED_TEXT:
        return PREVIOUS_TRY_FAILED_TEXT
    said = ai_block_vm.announcement(n, PartState.FAILED)
    return f"{said} {part_progress_vm.NOT_COUNTED}"


def expired_line(n: int) -> str:
    return ai_block_vm.announcement(n, PartState.EXPIRED)


def pause_label(n: int) -> str:
    return ai_block_vm.with_ai_name(part_progress_vm.PAUSE_PREVIEW_TEXT.format(n=n))


def made_line(n: int) -> str:
    """«La parte con IA 1 está para revisar.»: said when its try is ready."""
    return ai_block_vm.announcement(n, PartState.TO_REVIEW)


def play_label(n: int) -> str:
    return ai_block_vm.with_ai_name(part_progress_vm.PLAY_PREVIEW_TEXT.format(n=n))


def panel(
    plan: Mapping[str, Any],
    *,
    n: int,
    quote: Mapping[str, Any] | None,
    run: Mapping[str, Any] | None,
    previews_left: int,
    previews_quota: int,
    renews: str = "",
    sending: bool = False,
    reading: bool = False,
) -> dict[str, str]:
    """The panel of one part, in strings: `label` (the one button), `off` ("1"), `hidden`
    ("1": no button at all, the queue is off), `line` (under the button, its description),
    `status` (the live region; `quiet` "1": only for a screen reader), `action` (what a
    tap does), `busy` ("1": the cost is being read) and `tried` ("1": a live try exists).

    `quote`: what the server answered for this part as it is now (None = not read yet);
    `run`: the try this screen knows was made for the part (`status`, `draft_id`,
    `detail`, `expired`)."""
    description = str(plan.get("description") or "").strip()
    out = {
        "label": ai_block_vm.TRY_LABEL,
        "off": "",
        "hidden": "",
        "line": "",
        "status": "",
        "action": ACTION_READ,
        "quiet": "",
        "busy": "",
        "tried": "",
    }
    if not description:
        return {**out, "off": "1", "line": ai_block_vm.TRY_NEEDS_DESCRIPTION}
    making = {**out, "off": "1", "quiet": "1", "tried": "1"}
    making["status"] = ai_block_vm.TRY_STARTED_LINE.format(n=n)
    if sending:
        return making
    run = run or {}
    ran = str(run.get("status") or "")
    said = ""
    if ran == FAILED:
        said = failed_line(n, str(run.get("detail") or ""))
    if quote is None:
        return {**out, "status": said, "busy": "1" if reading else ""}
    if quote.get("error"):
        hidden = "1" if quote.get("code") == QUEUE_OFF_CODE else ""
        return {**out, "off": "1", "hidden": hidden, "line": str(quote["error"]), "status": said}
    previews = int(quote.get("previews") or 0)
    if previews == 0:
        if quote.get("status") == MADE:
            return {
                **out,
                "label": try_button_text(0),
                "action": ACTION_PLAY,
                "status": made_line(n),
                "tried": "1",
            }
        return making
    if not said and run.get("draft_id"):
        if run.get("expired"):
            said = expired_line(n)
        elif ran in (MAKING, MADE):
            said = ai_block_vm.TRY_CHANGED_LINE
    out = {**out, "label": try_button_text(previews), "action": ACTION_SEND, "status": said}
    if previews_quota > 0 and previews > previews_left:
        short = (
            ai_block_vm.no_previews_text(renews)
            if previews_left <= 0
            else ai_block_vm.try_short_month(previews_left, previews, renews)
        )
        return {**out, "off": "1", "line": short}
    if previews > 1:
        left = f" {ai_block_vm.left_sentence(previews_left)}" if previews_quota > 0 else ""
        return {**out, "line": TRY_CHAIN_HINT + left}
    line, _reason = ai_block_vm.try_line(
        plan, previews_left=previews_left, previews_quota=previews_quota, renews=renews
    )
    return {**out, "line": line}
