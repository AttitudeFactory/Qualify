"""m-25419953: the reply an owner typed and did not send, kept per chat.

Pure helpers over the backend-only dict each channel's state holds: it lives in the tab's
state only, keyed by account and chat, so a text can never show up in another chat.
Every function returns a new dict (the state reassigns it).
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, replace

from .conversations_vm import DraftVM

#: The most of an unsent text a row of the list carries.
PREVIEW_MAX = 120


@dataclass(frozen=True)
class SavedDraft:
    """What goes back into the reply box when its chat is opened again."""

    text: str
    #: m-25407367: an unconfirmed send resends with the same key, never twice.
    send_key: str = ""
    send_content: str = ""
    # Instagram only: the suggestion's link and the picked template's warnings.
    suggestion: DraftVM | None = None
    unresolved: tuple[str, ...] = ()
    blanks: tuple[str, ...] = ()


def chat_key(account_id: str, thread_id: str) -> str:
    """The chat a text belongs to ("" with no chat open)."""
    return f"{account_id}:{thread_id}" if account_id and thread_id else ""


def preview_lines(drafts: dict[str, SavedDraft], *, hidden: Collection[str] = ()) -> dict[str, str]:
    """Thread id → its unsent text on one line, for that chat's row in the list. The
    chats whose key is in `hidden` get none."""
    lines: dict[str, str] = {}
    for key, draft in drafts.items():
        if key in hidden:
            continue
        line = " ".join(draft.text.split())
        if len(line) > PREVIEW_MAX:
            line = line[: PREVIEW_MAX - 1].rstrip() + "…"
        if line:
            lines[key.partition(":")[2]] = line
    return lines


def without_draft(drafts: dict[str, SavedDraft], key: str) -> dict[str, SavedDraft]:
    return {k: v for k, v in drafts.items() if k != key}


def with_draft(drafts: dict[str, SavedDraft], key: str, draft: SavedDraft) -> dict[str, SavedDraft]:
    """Save `draft` under its chat; a blank text removes the entry instead."""
    rest = without_draft(drafts, key)
    if key and draft.text.strip():
        rest[key] = draft
    return rest


def without_sent(drafts: dict[str, SavedDraft], key: str, sent: str) -> dict[str, SavedDraft]:
    """After a send from a chat that is not on screen: its saved text goes only if it is
    what was sent. A newer one stays, without the key and the suggestion of the message
    that already left."""
    saved = drafts.get(key)
    if saved is None:
        return drafts
    if saved.text.strip() == sent.strip():
        return without_draft(drafts, key)
    newer = replace(saved, send_key="", send_content="", suggestion=None)
    return {**drafts, key: newer}


def with_late_text(
    drafts: dict[str, SavedDraft],
    opened: set[str],
    sent: dict[str, str],
    chat: str,
    text: str,
) -> dict[str, SavedDraft]:
    """A keystroke the box's debounce delivers after its chat left the screen: filed
    under that chat. `chat` comes from the browser, so it counts only if this tab had
    that chat open; and a text already sent from it never comes back."""
    if not isinstance(chat, str) or chat not in opened or sent.get(chat) == text.strip():
        return drafts
    saved = drafts.get(chat) or SavedDraft(text="")
    return with_draft(drafts, chat, replace(saved, text=text))
