"""m-25453522 — the memory of drawer sends whose outcome is unknown (pure helpers)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from . import whatsapp_send_doubts as doubts_of

NOW = datetime(2026, 12, 30, 15, 0, tzinfo=UTC)
CHAT = "number:thread"
OTHER = "number:other"


def _one(*, chat: str = CHAT, about: str = "a", key: str = "k1", source: str = "menu") -> dict:
    return doubts_of.remember({}, chat, about, request_key=key, source=source, now=NOW)


def test_the_key_is_kept_per_chat_and_content() -> None:
    kept = _one()
    assert doubts_of.key_for(kept, CHAT, "a", now=NOW) == "k1"
    assert doubts_of.key_for(kept, CHAT, "b", now=NOW) == ""
    assert doubts_of.key_for(kept, OTHER, "a", now=NOW) == ""


def test_unknown_content_chat_or_key_is_never_kept() -> None:
    assert _one(about="") == _one(chat="") == _one(key="") == {}
    assert doubts_of.key_for(_one(), CHAT, "", now=NOW) == ""


def test_it_lasts_a_day_from_the_first_doubt() -> None:
    later = NOW + timedelta(hours=23)
    kept = doubts_of.remember(_one(), CHAT, "a", request_key="k1", source="menu", now=later)
    assert doubts_of.key_for(kept, CHAT, "a", now=later) == "k1"
    gone = NOW + doubts_of.TTL
    assert doubts_of.key_for(kept, CHAT, "a", now=gone) == ""
    assert not doubts_of.has_source(kept, CHAT, ("menu",), now=gone)
    assert doubts_of.prune(kept, gone) == {}


def test_a_key_that_went_with_other_content_is_told_apart() -> None:
    kept = _one()
    assert doubts_of.used_for_other(kept, CHAT, "b", "k1")
    assert not doubts_of.used_for_other(kept, CHAT, "a", "k1")
    assert not doubts_of.used_for_other(kept, CHAT, "b", "k2")
    assert not doubts_of.used_for_other(kept, CHAT, "", "k1")


def test_has_source_looks_at_this_chat_only() -> None:
    kept = _one()
    assert doubts_of.has_source(kept, CHAT, ("menu", "photo"), now=NOW)
    assert not doubts_of.has_source(kept, CHAT, ("photo",), now=NOW)
    assert not doubts_of.has_source(kept, OTHER, ("menu",), now=NOW)


def test_forgetting_a_key_or_a_chat_leaves_the_rest() -> None:
    kept = doubts_of.remember(_one(), CHAT, "b", request_key="k2", source="menu", now=NOW)
    kept = doubts_of.remember(kept, OTHER, "a", request_key="k3", source="menu", now=NOW)

    settled = doubts_of.forget(kept, CHAT, "k1")
    assert set(settled[CHAT]) == {"b"} and set(settled[OTHER]) == {"a"}
    assert set(doubts_of.forget(settled, CHAT, "k2")) == {OTHER}
    assert set(doubts_of.forget_chat(kept, CHAT)) == {OTHER}
    assert doubts_of.forget(kept, CHAT, "nope") == kept
    assert set(kept[CHAT]) == {"a", "b"}  # nothing is mutated


def _in_flight() -> dict:
    return doubts_of.remember({}, CHAT, "a", request_key="k1", source="menu", now=NOW, doubt=False)


def test_a_send_in_flight_keeps_its_key_and_says_nothing() -> None:
    kept = _in_flight()
    assert doubts_of.key_for(kept, CHAT, "a", now=NOW) == "k1"
    assert not doubts_of.is_doubted(kept, CHAT, "a", now=NOW)
    assert not doubts_of.has_source(kept, CHAT, ("menu",), now=NOW)

    unsure = doubts_of.remember(kept, CHAT, "a", request_key="k1", source="menu", now=NOW)
    assert doubts_of.is_doubted(unsure, CHAT, "a", now=NOW)
    again = doubts_of.remember(
        unsure, CHAT, "a", request_key="k1", source="menu", now=NOW, doubt=False
    )
    assert again == unsure  # a later try never takes the doubt back


def test_releasing_a_refused_try_leaves_a_doubt_on_its_key() -> None:
    assert doubts_of.release(_in_flight(), CHAT, "k1") == {}
    assert doubts_of.release(_one(), CHAT, "k1") == _one()
    assert doubts_of.release(_in_flight(), CHAT, "k2") == _in_flight()
