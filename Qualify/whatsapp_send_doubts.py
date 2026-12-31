"""m-25453522: the drawer sends not yet known to have gone, remembered per chat by content.

Closing a «+» panel drops its request key, so sending the same thing again would mint a new
one and the customer would get it twice. Pure helpers over the backend-only dict the state
holds: chat key → what was sent (`send_about`, a hash) → [request key, source, when, doubt].
An entry is written when the send starts, so a second try made while it is in flight goes with
the same key; its `doubt` is "" until the send ends unknown, and only then do the panels say
so. Every function returns a new dict (the state reassigns it).
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from datetime import datetime, timedelta
from typing import Final

#: How long an unknown send keeps its key.
TTL: Final = timedelta(hours=24)

SendDoubts = dict[str, dict[str, list[str]]]


def _live(entry: list[str], now: datetime) -> bool:
    return now - datetime.fromisoformat(entry[2]) < TTL


def _in_doubt(entry: list[str], now: datetime) -> bool:
    return bool(entry[3]) and _live(entry, now)


def prune(doubts: SendDoubts, now: datetime) -> SendDoubts:
    """Without what is older than `TTL`."""
    kept: SendDoubts = {}
    for chat, entries in doubts.items():
        live = {about: list(entry) for about, entry in entries.items() if _live(entry, now)}
        if live:
            kept[chat] = live
    return kept


def remember(
    doubts: SendDoubts,
    chat: str,
    about: str,
    *,
    request_key: str,
    source: str,
    now: datetime,
    doubt: bool = True,
) -> SendDoubts:
    """This content may or may not be queued in this chat under `request_key`; `doubt` False:
    it is being sent right now. Nothing is kept for an unknown content (""); the same key
    keeps its first date, and a doubt is never taken back here."""
    kept = prune(doubts, now)
    if not chat or not about or not request_key:
        return kept
    entries = kept.get(chat, {})
    known = entries.get(about)
    if known is not None and known[0] == request_key:
        entry = [*known[:3], "1" if doubt else known[3]]
    else:
        entry = [request_key, source, now.isoformat(), "1" if doubt else ""]
    return {**kept, chat: {**entries, about: entry}}


def key_for(doubts: SendDoubts, chat: str, about: str, *, now: datetime) -> str:
    """The key this content went out with, or is going with ("" → none)."""
    entry = doubts.get(chat, {}).get(about) if about else None
    return entry[0] if entry is not None and _live(entry, now) else ""


def is_doubted(doubts: SendDoubts, chat: str, about: str, *, now: datetime) -> bool:
    """Whether a send of this content to this chat ended unknown."""
    entry = doubts.get(chat, {}).get(about)
    return entry is not None and _in_doubt(entry, now)


def used_for_other(doubts: SendDoubts, chat: str, about: str, request_key: str) -> bool:
    """Whether `request_key` went out with other content: sending this one with it would
    queue nothing."""
    entries = doubts.get(chat, {})
    return bool(about) and any(
        entry[0] == request_key and other != about for other, entry in entries.items()
    )


def has_source(doubts: SendDoubts, chat: str, sources: Collection[str], *, now: datetime) -> bool:
    """Whether something sent from one of these drawers is still unknown in this chat."""
    return any(
        entry[1] in sources and _in_doubt(entry, now) for entry in doubts.get(chat, {}).values()
    )


def _without(doubts: SendDoubts, chat: str, drop: Callable[[list[str]], bool]) -> SendDoubts:
    entries = {about: entry for about, entry in doubts.get(chat, {}).items() if not drop(entry)}
    rest = forget_chat(doubts, chat)
    if entries:
        rest[chat] = entries
    return rest


def forget(doubts: SendDoubts, chat: str, request_key: str) -> SendDoubts:
    """The outcome of `request_key` is known now."""
    return _without(doubts, chat, lambda entry: entry[0] == request_key)


def release(doubts: SendDoubts, chat: str, request_key: str) -> SendDoubts:
    """The try that was sending `request_key` was refused before queuing: its note goes,
    unless another try already left the key in doubt."""
    return _without(doubts, chat, lambda entry: entry[0] == request_key and not entry[3])


def forget_chat(doubts: SendDoubts, chat: str) -> SendDoubts:
    return {key: entries for key, entries in doubts.items() if key != chat}
