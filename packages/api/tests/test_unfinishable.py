"""m-25434896: what the owner of a closed video reads, and why a Clip's view says it ended.
Pure: no database."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from qualify_creative.queue_errors import UNCERTAIN_VIDEO_TEXT
from qualify_shared.objects.gate import ObjectNotFound

from qualify_api.creative import clip_final as cf
from qualify_api.creative import unfinishable
from qualify_api.creative.draft_mode import (
    FINAL_EXPIRED_TEXT,
    FINAL_LOST,
    closed_video_text,
    says_lost,
)
from qualify_api.creative.media import R2ReadingMediaStore


@pytest.mark.parametrize(
    ("cause", "words"),
    [
        (
            "lost",
            "No pudimos recuperar una parte de tu video final, así que no podemos completarlo. "
            "Te devolvimos los 15 segundos. Para tenerlo, crea la publicación otra vez.",
        ),
        (
            "stopped",
            "No pudimos preparar una parte de tu video final, así que no podemos completarlo. "
            "Te devolvimos los 15 segundos. Crea otra publicación para tenerlo.",
        ),
        (
            "expired",
            "Pasó mucho tiempo y ya no podemos preparar una parte de tu video final. "
            "Te devolvimos los 15 segundos. Crea otra publicación para tenerlo.",
        ),
        (
            "cancelled",
            "Se canceló una parte de tu video final, así que no podemos completarlo. "
            "Te devolvimos los 15 segundos. Crea otra publicación para tenerlo.",
        ),
    ],
)
def test_the_words_of_a_closed_video(cause: str, words: str) -> None:
    assert closed_video_text(cause, seconds=15) == words
    assert says_lost(words) is (cause == "lost")


def test_the_seconds_still_on_their_way_are_said_after_the_ones_given_back() -> None:
    assert (
        "Te devolvimos los 5 segundos. Los otros 10 vuelven cuando termine la parte que "
        "sigue en proceso. Crea otra publicación para tenerlo."
    ) in closed_video_text("stopped", seconds=5, pending=10)


def test_one_second_is_said_in_singular() -> None:
    assert " Te devolvimos 1 segundo. " in closed_video_text("expired", seconds=1)


@pytest.mark.parametrize(
    ("block", "cause"),
    [
        ({"status": "failed", FINAL_LOST: True}, "lost"),
        ({"status": "failed", "error": FINAL_EXPIRED_TEXT}, "expired"),
        ({"status": "failed", "failure_reason": "cancelled"}, "cancelled"),
        ({"status": "failed", "failure_reason": UNCERTAIN_VIDEO_TEXT}, "stopped"),
        ({"status": "failed"}, None),  # «Intentar de nuevo» can still work
    ],
)
def test_the_clips_view_says_why_it_ended(block: dict[str, object], cause: str | None) -> None:
    child = uuid4()
    view = cf.final_view(
        {"finish": cf.FINISH_CLIP_FINAL, "status": cf.CLIP_FINAL_PENDING},
        {child: [{"draft": block}]},
    )
    assert view is not None and view.cause == cause


def test_a_part_no_retry_can_make_ends_the_clip_as_stopped() -> None:
    child = uuid4()
    view = cf.final_view(
        {"finish": cf.FINISH_CLIP_FINAL, "status": cf.CLIP_FINAL_PENDING},
        {child: [{"draft": {"status": "failed"}}]},
        closed={child},
    )
    assert view is not None and view.cause == "stopped"


@pytest.mark.parametrize("held", [True, False, None])
def test_only_the_store_itself_says_a_file_is_not_there(held: bool | None) -> None:
    """Its HEAD decides; the purge lookup (which refuses when the database is down) does
    not, and a HEAD that fails says nothing."""
    tenant = uuid4()
    key = f"t/{tenant}/generated/{uuid4()}/r1/raw.mp4"

    class Gate:
        def has_object(self, _tenant: UUID, _key: str) -> bool:
            if held is None:
                raise ConnectionError("R2 is not answering")
            return held

    def refuse(_tenant: UUID, name: str) -> None:
        raise ObjectNotFound(name)

    store = R2ReadingMediaStore(SimpleNamespace(), Gate(), refuse_purged=refuse)
    if held is None:
        with pytest.raises(ConnectionError):
            store.surely_missing(tenant, key)
    else:
        assert store.surely_missing(tenant, key) is not held


def test_every_video_gets_a_turn_whatever_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    videos = sorted(uuid4() for _ in range(5))
    tenant = uuid4()

    def candidates(_tenant: UUID, after: UUID | None, cap: int) -> list[UUID]:
        return [v for v in videos if after is None or v > after][:cap]

    monkeypatch.setattr(unfinishable, "_CAP", 2)
    monkeypatch.setattr(unfinishable, "_candidates", candidates)
    monkeypatch.setattr(unfinishable, "_turn", {})
    passes = [unfinishable._next_videos(tenant) for _ in range(5)]  # noqa: SLF001
    assert all(len(found) == 2 == len(set(found)) for found in passes)
    assert [v for found in passes for v in found] == videos * 2


def test_one_second_still_on_its_way_reads_in_singular() -> None:
    words = closed_video_text("lost", seconds=4, pending=1)
    assert "El otro segundo vuelve cuando termine la parte que sigue en proceso." in words
