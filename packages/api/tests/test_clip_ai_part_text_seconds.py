"""m-25129406 bug: Seedance answers the length as text and the producer keeps it so in
`image_assets.params.duration_seconds`; a «parte con IA» read that way had «no video» and
its Clip failed with the parts already charged. The params here are the real ones: the
adapter's own `_result` over a mocked ModelArk, written by `MediaProducer`."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from qualify_creative.adapters.byteplus_ark import SeedanceVideoAdapter
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import models as orm

from . import test_clip_ai_parts as offline
from . import test_clip_ai_parts_db as dbt
from .test_creative_media_byteplus import TENANT_ID, _produce
from .test_creative_part_clip import _part_brief, _setup


def _ark(request: httpx.Request) -> httpx.Response:
    if request.method == "POST":
        return httpx.Response(200, json={"id": "cgt-part"})
    return httpx.Response(
        200,
        json={
            "id": "cgt-part",
            "status": "succeeded",
            "content": {"video_url": "https://ark/part.mp4"},
            "usage": {"completion_tokens": 40000},
            "duration": 4,
            "resolution": "480p",
            "draft": True,
        },
    )


def _written_params() -> dict[str, Any]:
    adapter = SeedanceVideoAdapter(transport=httpx.MockTransport(_ark), sleep=lambda _: None)
    producer, *_ = _setup(seedance=adapter)
    outcome = _produce(producer, _part_brief("reference"), uuid4())
    assert outcome.failure is None, outcome.detail
    (video,) = outcome.media
    assert video.params["duration_seconds"] == "4"  # text, as stored today
    return video.params


def _stored_row(monkeypatch: pytest.MonkeyPatch, params: dict[str, Any]) -> None:
    """`part_video`'s one query answered with a row holding `params`."""
    row = SimpleNamespace(id=uuid4(), object_key="t/x/video.mp4", params=params)

    @contextmanager
    def session(tenant_id: UUID) -> Iterator[Any]:
        yield SimpleNamespace(execute=lambda *_: SimpleNamespace(first=lambda: row))

    monkeypatch.setattr("qualify_shared.db.session.tenant_session", session)


class _StoredRows(offline._Rows):  # noqa: SLF001
    def part_video(self, *, tenant_id: UUID, part_id: UUID) -> cap.AiPartVideo | None:
        return cap.PostgresAiPartsStore().part_video(tenant_id=tenant_id, part_id=part_id)


def test_a_part_stored_with_a_text_length_is_assembled(monkeypatch: pytest.MonkeyPatch) -> None:
    _stored_row(monkeypatch, _written_params())
    store = _StoredRows(
        cap.AiPartRow(id=uuid4(), slot=1, status="generated"),
        cap.AiPartRow(id=uuid4(), slot=2, status="generated"),
    )
    gate = cap.ai_parts_gate(
        tenant_id=TENANT_ID, clip_id=uuid4(), brief=offline._clip(), store=store
    )
    assert isinstance(gate, cap.AiPartsReady)
    assert [video.seconds for video in gate.videos.values()] == [4.0, 4.0]


@pytest.mark.parametrize(("stored", "seconds"), [(5, 5.0), (4.5, 4.5), ("5", 5.0), ("4.5", 4.5)])
def test_a_positive_length_is_read(
    monkeypatch: pytest.MonkeyPatch, stored: object, seconds: float
) -> None:
    _stored_row(monkeypatch, {"duration_seconds": stored})
    video = cap.PostgresAiPartsStore().part_video(tenant_id=TENANT_ID, part_id=uuid4())
    assert video is not None and video.seconds == seconds


@pytest.mark.parametrize(
    "stored",
    [None, "", "abc", "nan", "inf", float("nan"), float("inf"), True, 0, "0", -1, "-3"],
)
def test_anything_else_is_no_video(monkeypatch: pytest.MonkeyPatch, stored: object) -> None:
    _stored_row(monkeypatch, {"duration_seconds": stored})
    assert cap.PostgresAiPartsStore().part_video(tenant_id=TENANT_ID, part_id=uuid4()) is None


@pytest.mark.db
def test_a_stored_text_length_is_read_from_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    params = _written_params()
    world = dbt._world(monkeypatch)  # noqa: SLF001
    tenant = world["tenant"]
    brief = dbt._clip(world["brand"], tenant)  # noqa: SLF001
    made = dbt._create(world, brief=brief)  # noqa: SLF001
    (part_id,) = made.part_ids
    key = f"t/{tenant}/generated/{part_id}/r1/video.mp4"
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE content_drafts SET status = 'generated' WHERE id = :p"), {"p": part_id}
        )
        session.add(
            orm.ImageAsset(
                tenant_id=tenant,
                draft_id=part_id,
                media_url=key,
                object_key=key,
                media_type="video",
                provider="seedance",
                model_id="dreamina-seedance-2-5",
                params=params,
            )
        )
    gate = cap.ai_parts_gate(
        tenant_id=tenant, clip_id=made.clip_id, brief=brief, store=cap.PostgresAiPartsStore()
    )
    assert isinstance(gate, cap.AiPartsReady)
    assert [video.seconds for video in gate.videos.values()] == [4.0]
