"""m-25205615: each AI part stores the real length of its generated video (`made_seconds`)."""

from __future__ import annotations

import pytest
from qualify_creative.schemas import PartRef

from qualify_api.creative import media
from qualify_api.creative.media import _part_provenance
from qualify_api.creative.part_join import made_seconds
from qualify_api.creative.video_pipeline.local import _part_meta


def _part() -> PartRef:
    return PartRef(index=1, seconds=5, generation_seconds=5, mode="reference")


def test_the_measured_length_is_stored(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[bytes] = []

    def measure(data: bytes) -> float | None:
        seen.append(data)
        return 4.23456

    monkeypatch.setattr(media, "_media_seconds", measure)
    stored = _part_provenance(_part(), None, prompt_version=1, video=b"mp4")["part"]
    assert stored["made_seconds"] == 4.235
    assert seen == [b"mp4"]
    assert made_seconds({"part": stored}) == 4.235


def test_an_unmeasurable_part_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media, "_media_seconds", lambda data: None)
    assert (
        "made_seconds" not in _part_provenance(_part(), None, prompt_version=1, video=b"x")["part"]
    )
    # no bytes, or a garbage file (the real measurer swallows its errors): still no field
    assert "made_seconds" not in _part_provenance(_part(), None, prompt_version=1)["part"]
    monkeypatch.undo()
    garbage = _part_provenance(_part(), None, prompt_version=1, video=b"not a video")["part"]
    assert "made_seconds" not in garbage


def test_an_old_asset_falls_back_to_generation_seconds() -> None:
    assert made_seconds({"part": {"generation_seconds": 6.5}}) == 6.5
    assert made_seconds({"part": {"made_seconds": 4.0, "generation_seconds": 6.5}}) == 4.0
    assert made_seconds({"part": {"seconds": 5}}) is None
    assert made_seconds({}) is None
    assert made_seconds(None) is None


def test_a_local_part_stores_its_real_length() -> None:
    meta = _part_meta(_part(), "k.mp4", 3.21)
    assert meta["made_seconds"] == 3.21
    assert made_seconds({"part": meta}) == 3.21
