"""m-25205412: the stored reel copy keeps the source's first audio stream (our player has
sound), capped like the video at 60 s; a silent source still works, and the `edit` window
cut from a source WITH audio stays silent (ADR 44 §13.2). Synthetic MP4s; offline."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import pytest

av = pytest.importorskip("av")
np = pytest.importorskip("numpy")

from qualify_api.referentes import reel_analysis_source as source  # noqa: E402
from qualify_api.referentes.reel_analysis_source import remux_source  # noqa: E402


def _write(path: Path, seconds: float, *, audio: bool, rate: int = 10) -> Path:
    tick = Fraction(1, rate)
    with av.open(str(path), "w", format="mp4") as sink:
        video = sink.add_stream("libx264", rate=rate)
        video.width, video.height, video.pix_fmt = 72, 128, "yuv420p"
        video.options = {"preset": "ultrafast"}
        video.codec_context.time_base = tick
        sound = sink.add_stream("aac", rate=16000, layout="mono") if audio else None
        for index in range(round(seconds * rate)):
            picture = np.full((128, 72, 3), (index * 7) % 255, np.uint8)
            frame = av.VideoFrame.from_ndarray(picture, format="rgb24")
            frame.pts, frame.time_base = index, tick
            for packet in video.encode(frame):
                sink.mux(packet)
        for packet in video.encode():
            sink.mux(packet)
        if sound is not None:
            pcm = (np.sin(np.arange(round(seconds * 16000)) / 20) * 8000).astype(np.int16)
            for start in range(0, len(pcm), 1024):
                chunk = pcm[start : start + 1024][None, :]
                frame = av.AudioFrame.from_ndarray(chunk, format="s16", layout="mono")
                frame.sample_rate, frame.pts = 16000, start
                for packet in sound.encode(frame):
                    sink.mux(packet)
            for packet in sound.encode():
                sink.mux(packet)
    return path


def _audio_seconds(path: Path) -> float:
    with av.open(str(path)) as probe:
        assert len(probe.streams.audio) == 1
        stream = probe.streams.audio[0]
        end = max(
            float((p.pts + p.duration) * stream.time_base)
            for p in probe.demux(stream)
            if p.pts is not None and p.size
        )
    return end


def test_the_copy_keeps_the_audio_track(tmp_path: Path) -> None:
    src = _write(tmp_path / "src.mp4", 3.0, audio=True)
    facts = remux_source(src, tmp_path / "out.mp4")
    assert _audio_seconds(tmp_path / "out.mp4") == pytest.approx(3.0, abs=0.2)
    assert facts.fps == pytest.approx(10.0)
    assert facts.covered_to_s == pytest.approx(3.0, abs=0.2)


def test_the_audio_is_cut_at_the_same_cap_as_the_video(tmp_path: Path) -> None:
    src = _write(tmp_path / "src.mp4", 5.0, audio=True)
    facts = remux_source(src, tmp_path / "out.mp4", max_seconds=2.0)
    assert _audio_seconds(tmp_path / "out.mp4") == pytest.approx(2.0, abs=0.2)
    assert facts.covered_to_s == pytest.approx(2.0, abs=0.2)


def test_a_silent_source_still_remuxes_without_audio(tmp_path: Path) -> None:
    src = _write(tmp_path / "src.mp4", 2.0, audio=False)
    remux_source(src, tmp_path / "out.mp4")
    with av.open(str(tmp_path / "out.mp4")) as out:
        assert len(out.streams.video) == 1
        assert len(out.streams.audio) == 0


def test_the_edit_window_cut_from_a_source_with_audio_is_silent(tmp_path: Path) -> None:
    from qualify_creative.video.cut import cut_window

    src = _write(tmp_path / "src.mp4", 6.0, audio=True)
    copy = tmp_path / "copy.mp4"
    remux_source(src, copy)
    window = cut_window(copy, 0.0, 4.0, out=tmp_path / "win.mp4")
    assert window.seconds == 4
    with av.open(window.path) as out:
        assert len(out.streams.audio) == 0


def test_a_failing_audio_track_falls_back_to_the_video_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = source._remux

    def refuse_audio(src: Path, dst: Path, max_seconds: float, *, with_audio: bool):
        if with_audio:
            raise source.SourceError("source_unreadable", "MP4 refuses this audio codec")
        return real(src, dst, max_seconds, with_audio=False)

    monkeypatch.setattr(source, "_remux", refuse_audio)
    src = _write(tmp_path / "src.mp4", 2.0, audio=True)
    facts = remux_source(src, tmp_path / "out.mp4")
    assert facts.covered_to_s == pytest.approx(2.0, abs=0.2)
    with av.open(str(tmp_path / "out.mp4")) as out:
        assert len(out.streams.video) == 1
        assert len(out.streams.audio) == 0
