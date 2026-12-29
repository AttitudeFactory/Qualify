"""A removed Galería medium is refused (offline: the database lookup is replaced)."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import UUID

import pytest
from qualify_shared.objects.gate import ObjectNotFound

from qualify_api.catalog import removed_media

TENANT = UUID("a0000000-0000-4000-8000-00000000000a")
OTHER = UUID("b0000000-0000-4000-8000-00000000000b")
ITEM = UUID("c0000000-0000-4000-8000-00000000000c")
KEY = f"gallery/{TENANT}/{ITEM}/photo.jpg"


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    removed_media.clear_cache()
    yield
    removed_media.clear_cache()


def _answers(monkeypatch: pytest.MonkeyPatch, *answers: bool) -> list[tuple[UUID, UUID]]:
    asked: list[tuple[UUID, UUID]] = []
    queue = list(answers)

    def lookup(tenant: UUID, media: UUID) -> bool:
        asked.append((tenant, media))
        return queue.pop(0)

    monkeypatch.setattr(removed_media, "lookup", lookup)
    return asked


def test_only_a_medium_that_is_there_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _answers(monkeypatch, False, True)
    with pytest.raises(ObjectNotFound):
        removed_media.refuse_if_removed(TENANT, KEY)
    removed_media.refuse_if_removed(TENANT, KEY)  # its row committed meanwhile
    removed_media.refuse_if_removed(TENANT, KEY)  # cached
    assert asked == [(TENANT, ITEM)] * 2


def test_forget_asks_again(monkeypatch: pytest.MonkeyPatch) -> None:
    _answers(monkeypatch, True, False)
    assert not removed_media.is_removed_object(TENANT, KEY)
    removed_media.forget(TENANT, ITEM)
    assert removed_media.is_removed_object(TENANT, KEY)


def test_other_keys_never_ask(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _answers(monkeypatch)
    for key in (f"t/{TENANT}/generated/{ITEM}/a.jpg", f"gallery/{OTHER}/{ITEM}/photo.jpg"):
        assert not removed_media.is_removed_object(TENANT, key)
    assert asked == []


def test_a_failed_lookup_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(tenant: UUID, media: UUID) -> bool:
        raise RuntimeError("database down")

    monkeypatch.setattr(removed_media, "lookup", broken)
    assert removed_media.is_removed_object(TENANT, KEY)
