"""m-25188613: «Sigue a la anterior» after the owner's own video no longer fails for a few
milliseconds nor for the 2 s minimum. The file's VIDEO TRACK is the truth: an `end_s` up
to 50 ms past it (plus whatever the file's audio runs past the picture) is held to it,
further is `extend_own_video_past_end`; a stretch under 2 s (less 1 ms of float error) is
`extend_own_video_short` — both refused by the producer before anything is cut or paid,
in the owner's words, never as an unexplained `part_failed`. The tail, the cut and the
quote come from the same measured end. Offline: no vendor, the videos are made here."""

from __future__ import annotations

import io
from fractions import Fraction
from uuid import uuid4

import av
import pytest
from PIL import Image
from qualify_creative.enums import OWN_VIDEO_FAILED_TEXTS
from qualify_creative.schemas import RECIPE_REFUSALS, SourceSegment

from qualify_api.creative.media import PART_FAILED_TEXT, _MediaFailed, _Saver
from qualify_api.creative.part_extend import (
    EXTEND_OWN_END_SLACK_S,
    EXTEND_SOURCE_MIN_S,
    EXTEND_SWITCH,
    OwnTailRefused,
    own_end_slack,
    own_tail,
    own_tail_seconds,
    own_video_ends,
)
from qualify_api.creative.video_pipeline.ai_parts import (
    AI_PART_TEXTS,
    CLIP_EXTEND_OWN_VIDEO_SWITCH,
    EXTEND_OWN_MIN_S,
    ai_part_text,
)

from .test_content_service import TENANT_ID
from .test_video_pipeline_local import ExplodingByteplus, ReadingStore, _producer

OWN = f"uploads/{TENANT_ID}/mi-local.mp4"
FPS = 30


def _video_bytes(video_s: float, audio_s: float | None = None) -> bytes:
    """A 30 fps H.264 of `video_s` (64x64), with a mono 48 kHz AAC track of `audio_s`
    (None: no audio) — a phone's audio running past its picture when longer."""
    import numpy as np

    out = io.BytesIO()
    with av.open(out, mode="w", format="mp4") as sink:
        stream = sink.add_stream("libx264", rate=FPS)
        stream.width, stream.height = 64, 64
        stream.pix_fmt = "yuv420p"
        stream.codec_context.time_base = Fraction(1, FPS)
        track = None
        if audio_s is not None:
            track = sink.add_stream("aac", rate=48_000)
            track.layout = "mono"
        picture = Image.new("RGB", (64, 64), (20, 160, 60))
        for index in range(round(video_s * FPS)):
            frame = av.VideoFrame.from_image(picture).reformat(format="yuv420p")
            frame.pts = index
            frame.time_base = Fraction(1, FPS)
            for packet in stream.encode(frame):
                sink.mux(packet)
        if track is not None and audio_s is not None:
            t = np.arange(round(audio_s * 48_000)) / 48_000
            wave = (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
            for start in range(0, len(wave), 1024):
                chunk = av.AudioFrame.from_ndarray(
                    wave[start : start + 1024].reshape(1, -1), format="fltp", layout="mono"
                )
                chunk.sample_rate = 48_000
                chunk.pts = start
                chunk.time_base = Fraction(1, 48_000)
                for packet in track.encode(chunk):
                    sink.mux(packet)
            for packet in track.encode():
                sink.mux(packet)
        for packet in stream.encode():
            sink.mux(packet)
    return out.getvalue()


def _own(start: float, end: float) -> SourceSegment:
    return SourceSegment(key=OWN, start_s=start, end_s=end, speed=1)


def _call(store: ReadingStore, own: SourceSegment) -> dict:
    draft = uuid4()
    producer = _producer(store, ExplodingByteplus())
    save = _Saver(store, TENANT_ID, draft, 1)
    return producer._own_extend_source(TENANT_ID, draft, own, save)  # noqa: SLF001


@pytest.fixture
def switch_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, "on")
    monkeypatch.setenv(EXTEND_SWITCH, "draft")


# -- the rule, pure ---------------------------------------------------------------------


@pytest.mark.parametrize("over_ms", [1, 25, 50])
def test_an_end_up_to_50_ms_past_the_picture_is_held_to_it(over_ms: int) -> None:
    tail = own_tail(0.0, 6.0 + over_ms / 1000, video_end_s=6.0)
    assert tail.end_s == 6.0 and tail.seconds == 6 and tail.start_s == 0.0


def test_an_end_51_ms_past_the_picture_is_refused_with_its_own_code() -> None:
    with pytest.raises(OwnTailRefused) as refused:
        own_tail(0.0, 6.051, video_end_s=6.0)
    assert refused.value.code == "extend_own_video_past_end"


def test_the_audio_running_past_the_picture_widens_the_slack_by_that_much() -> None:
    """The editor's `end_s` is the file's length (its header: the audio's end); the cut
    stops at the picture. Past the file's own end by more than 50 ms is still refused."""
    assert own_end_slack(4.0) == EXTEND_OWN_END_SLACK_S
    assert own_end_slack(4.0, 3.9) == EXTEND_OWN_END_SLACK_S  # a header shorter: no credit
    assert own_end_slack(4.0, 4.3) == pytest.approx(0.35)
    tail = own_tail(0.0, 4.3, video_end_s=4.0, container_s=4.3)
    assert tail.end_s == 4.0 and tail.seconds == 4
    with pytest.raises(OwnTailRefused) as refused:
        own_tail(0.0, 4.36, video_end_s=4.0, container_s=4.3)
    assert refused.value.code == "extend_own_video_past_end"


def test_the_credit_for_audio_past_the_picture_is_capped() -> None:
    """A file with 60 s of audio after 5 s of picture: never 60 s of slack."""
    assert own_end_slack(5.0, 65.0) == pytest.approx(EXTEND_OWN_END_SLACK_S + 0.5)
    with pytest.raises(OwnTailRefused) as refused:
        own_tail(0.0, 30.0, video_end_s=5.0, container_s=65.0)
    assert refused.value.code == "extend_own_video_past_end"


def test_short_only_once_held_to_the_picture_is_the_end_not_the_length() -> None:
    """3.0 s of picture, 3.3 s of audio, marked 1.2-3.3 s (2.1 s, as the editor shows):
    held to 3.0 s, 1.8 s are left — the owner is told about the end, not «under 2 s»."""
    with pytest.raises(OwnTailRefused) as refused:
        own_tail(1.2, 3.3, video_end_s=3.0, container_s=3.3)
    assert refused.value.code == "extend_own_video_past_end"
    with pytest.raises(OwnTailRefused) as only_audio:
        own_tail(3.1, 3.3, video_end_s=3.0, container_s=3.3)
    assert only_audio.value.code == "extend_own_video_past_end"


@pytest.mark.parametrize(("seconds", "whole"), [(2.0, 2), (2.05, 2), (1.9995, 2), (4.71, 4)])
def test_two_seconds_and_a_little_more_give_two(seconds: float, whole: int) -> None:
    assert own_tail_seconds(seconds) == whole
    tail = own_tail(0.0, seconds, video_end_s=seconds)
    assert tail.seconds == whole and tail.end_s == seconds


@pytest.mark.parametrize("seconds", [1.9, 1.95, 1.998])
def test_under_two_seconds_is_refused_as_short(seconds: float) -> None:
    """Seedance takes no reference video under 2 s: only a float error is forgiven."""
    with pytest.raises(ValueError):
        own_tail_seconds(seconds)
    with pytest.raises(OwnTailRefused) as refused:
        own_tail(0.0, seconds, video_end_s=seconds)
    assert refused.value.code == "extend_own_video_short"


def test_a_held_end_can_leave_a_stretch_too_short() -> None:
    """2.03 s marked on a 1.98 s picture: held to 1.98 s, then under 2 s."""
    with pytest.raises(OwnTailRefused) as refused:
        own_tail(0.0, 2.03, video_end_s=1.98)
    assert refused.value.code == "extend_own_video_short"


def test_the_clip_refuses_the_same_short_videos_as_the_producer() -> None:
    assert EXTEND_OWN_MIN_S == pytest.approx(EXTEND_SOURCE_MIN_S - 1e-3)


def test_the_new_code_is_the_last_refusal_and_has_its_words() -> None:
    at = RECIPE_REFUSALS.index("extend_own_video_past_end")
    # appended after m-25143472's codes (the last, the sound of a piece's)
    assert RECIPE_REFUSALS[at - 1] == "reference_audios_too_long"
    text = ai_part_text("extend_own_video_past_end")
    assert text == AI_PART_TEXTS["extend_own_video_past_end"] and text != PART_FAILED_TEXT


# -- the file, measured ----------------------------------------------------------------


def test_the_video_track_is_measured_not_the_audio() -> None:
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "v.mp4"
        path.write_bytes(_video_bytes(3.0, audio_s=3.3))
        video_end, container_s = own_video_ends(path)
    assert video_end == pytest.approx(3.0, abs=1e-3)
    assert container_s is not None and container_s > 3.2


# -- the producer ----------------------------------------------------------------------


def test_audio_longer_than_the_picture_with_end_at_the_file_cuts(switch_on: None) -> None:
    """The bug: `end_s` is the file's length (3.3 s, its audio), the picture ends at 3 s."""
    data = _video_bytes(3.0, audio_s=3.3)
    store = ReadingStore({OWN: data})
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "v.mp4"
        path.write_bytes(data)
        _, container_s = own_video_ends(path)
    assert container_s is not None
    manifest = _call(store, _own(0.0, container_s))
    start, end = manifest["source_window"]
    assert end == pytest.approx(3.0, abs=1e-3) and end - start == pytest.approx(3.0, abs=1e-3)
    assert manifest["input_seconds"] == pytest.approx(3.0, abs=0.05)


@pytest.mark.parametrize("over_ms", [1, 25, 50])
def test_an_end_a_few_ms_past_the_picture_cuts(over_ms: int, switch_on: None) -> None:
    store = ReadingStore({OWN: _video_bytes(4.0)})
    manifest = _call(store, _own(0.0, 4.0 + over_ms / 1000))
    start, end = manifest["source_window"]
    assert end == pytest.approx(4.0, abs=1e-3) and end - start == pytest.approx(4.0, abs=1e-3)


def test_an_end_51_ms_past_the_file_is_refused_in_words_before_cutting(switch_on: None) -> None:
    store = ReadingStore({OWN: _video_bytes(4.0)})
    with pytest.raises(_MediaFailed) as refused:
        _call(store, _own(0.0, 4.051))
    assert refused.value.failure == "extend_own_video_past_end"  # its own code: no retry
    assert refused.value.detail == OWN_VIDEO_FAILED_TEXTS["extend_own_video_past_end"]
    assert (refused.value.raw or "").startswith("extend_own_video_past_end")
    assert not any("extend-source-own" in key for key in store.files)


@pytest.mark.parametrize(("seconds", "whole"), [(2.0, 2), (2.05, 2)])
def test_two_seconds_and_a_little_more_cut_two(seconds: float, whole: int, switch_on: None) -> None:
    # 2.05 s at 30 fps is 62 frames: 2.0667 s of picture, the stretch marked 2.05 s
    store = ReadingStore({OWN: _video_bytes(seconds)})
    manifest = _call(store, _own(0.0, seconds))
    start, end = manifest["source_window"]
    assert end - start == pytest.approx(whole, abs=1e-3)
    assert manifest["input_seconds"] == pytest.approx(whole, abs=0.05)


def test_under_two_seconds_is_refused_in_words_before_cutting(switch_on: None) -> None:
    store = ReadingStore({OWN: _video_bytes(1.9)})
    with pytest.raises(_MediaFailed) as refused:
        _call(store, _own(0.0, 1.9))
    assert refused.value.failure == "extend_own_video_short"
    assert refused.value.detail == OWN_VIDEO_FAILED_TEXTS["extend_own_video_short"]
    assert not any("extend-source-own" in key for key in store.files)


@pytest.mark.parametrize(("video_s", "end_s"), [(4.7, 4.7), (6.0, 6.04), (12.3, 12.3)])
def test_the_quote_is_the_cut(video_s: float, end_s: float, switch_on: None) -> None:
    """The bench quotes `tail_seconds` of the stretch; the producer cuts `own_tail` of the
    measured file — the same whole seconds, so the same price."""
    from qualify_creative.pricing import JsonPricingTable

    from qualify_api.evals import extend_own_video_bench as bench

    store = ReadingStore({OWN: _video_bytes(video_s)})
    manifest = _call(store, _own(0.0, end_s))
    start, end = manifest["source_window"]
    cut_seconds = round(end - start)
    assert cut_seconds == own_tail(0.0, end_s, video_end_s=end).seconds
    assert cut_seconds == bench.tail_seconds(min(end_s, video_s))
    pricing = JsonPricingTable(bench.PRICING_VERSION)
    case = bench.CASES[0]
    assert bench.case_quote(case, pricing, manifest["input_seconds"]) == bench.case_quote(
        case, pricing, float(cut_seconds)
    )
