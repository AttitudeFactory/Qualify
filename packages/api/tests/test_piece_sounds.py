"""m-25143472: «De tus publicaciones» in «Audio» — the sound of a piece's video as a
reference audio (`qualify_api.creative.piece_sounds`), its key (`piece_sound_keys`), the
seconds rule of the tracks (`ai_parts.reference_problems`) and the screen's doors
(`Qualify.creative_provider`).

Offline: tiny MP4s made here with PyAV (one with sound, one without), an in-memory R2
that refuses overwrites under `t/` like the production bucket, fake readers and records.
No database, no vendor, nothing paid."""

from __future__ import annotations

import ast
import wave
from collections.abc import Iterator
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import ClipReference, MediaInputs, PartRef
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.memory import MemoryObjectStore

from qualify_api.creative import piece_sounds as ps
from qualify_api.creative.media import _part_provenance
from qualify_api.creative.piece_sound_keys import (
    piece_sound_key,
    piece_sound_provenance,
    piece_sound_seconds,
    sound_seconds_label,
    used_seconds,
)
from qualify_api.creative.pieces import PieceFile
from qualify_api.creative.video_pipeline import ai_parts

av = pytest.importorskip("av")
np = pytest.importorskip("numpy")

TENANT = UUID("a1000000-0000-4000-8000-000000143472")
BRAND = UUID("b1000000-0000-4000-8000-000000143472")
V20 = "dreamina-seedance-2-0"
V25 = "dreamina-seedance-2-5"
REPO = Path(__file__).resolve().parents[3]


# -- tiny videos -------------------------------------------------------------------------


def _mp4(path: Path, *, seconds: float, sound: float | None) -> Path:
    """`seconds` of 32×32 10 fps picture and, unless `sound` is None, `sound` seconds of
    a 440 Hz tone (AAC 44.1 kHz mono)."""
    with av.open(str(path), "w", format="mp4") as sink:
        video = sink.add_stream("libx264", rate=10)
        video.width, video.height, video.pix_fmt = 32, 32, "yuv420p"
        video.options = {"preset": "ultrafast"}
        track = None
        if sound is not None:
            track = sink.add_stream("aac", rate=44_100)
            track.layout = "mono"
        for i in range(round(seconds * 10)):
            frame = av.VideoFrame.from_ndarray(
                np.full((32, 32, 3), i % 255, dtype=np.uint8), format="rgb24"
            )
            frame.pts = i
            frame.time_base = Fraction(1, 10)
            for packet in video.encode(frame):
                sink.mux(packet)
        if track is not None and sound is not None:
            total = round(sound * 44_100)
            tone = (0.3 * np.sin(2 * np.pi * 440 * np.arange(total) / 44_100)).astype(np.float32)
            for start in range(0, total, 1024):
                frame = av.AudioFrame.from_ndarray(
                    tone[None, start : start + 1024], format="fltp", layout="mono"
                )
                frame.sample_rate = 44_100
                frame.pts = start
                frame.time_base = Fraction(1, 44_100)
                for packet in track.encode(frame):
                    sink.mux(packet)
            for packet in track.encode():
                sink.mux(packet)
        for packet in video.encode():
            sink.mux(packet)
    return path


@pytest.fixture(scope="module")
def videos(tmp_path_factory: pytest.TempPathFactory) -> dict[str, bytes]:
    folder = tmp_path_factory.mktemp("piece-sounds")
    made = {
        "sound": _mp4(folder / "sound.mp4", seconds=3.0, sound=3.0),
        "long": _mp4(folder / "long.mp4", seconds=16.5, sound=16.5),
        "short": _mp4(folder / "short.mp4", seconds=1.5, sound=1.5),
        "silent": _mp4(folder / "silent.mp4", seconds=3.0, sound=None),
    }
    return {name: path.read_bytes() for name, path in made.items()}


# -- fakes -------------------------------------------------------------------------------


class Files:
    """`DbPieceFiles` over a list: `file` finds by key, `files` lists them all."""

    def __init__(self, rows: list[PieceFile]) -> None:
        self.rows = rows
        self.asked: list[str] = []

    def file(self, *, tenant_id: UUID, brand_id: UUID, object_key: str) -> PieceFile | None:
        self.asked.append(object_key)
        return next((f for f in self.rows if f.object_key == object_key), None)

    def files(self, *, tenant_id: UUID, brand_id: UUID, limit: int = 60) -> list[PieceFile]:
        return list(self.rows)


class Records:
    """`DbSoundRecords` in memory, with the SQL's first-writer-wins rules."""

    def __init__(self) -> None:
        self.sounds: dict[UUID, dict[str, Any]] = {}
        self.measures = 0
        self.file_writes = 0

    def record_measure(self, tenant_id: UUID, asset_id: UUID, sound: Any) -> bool:
        self.measures += 1
        held = self.sounds.get(asset_id)
        if held is not None and held.get("version") == sound.get("version"):
            return False
        self.sounds[asset_id] = {**dict(sound), "files": dict(sound.get("files") or {})}
        return True

    def record_file(self, tenant_id: UUID, asset_id: UUID, label: str, entry: Any) -> bool:
        sound = self.sounds.get(asset_id)
        if sound is None or label in sound["files"]:
            return False
        self.file_writes += 1
        sound["files"][label] = dict(entry)
        return True


class SpyGate(ObjectGate):
    """An `ObjectGate` that records every call — a refusal «without reading anything»
    leaves `calls` empty."""

    def __init__(self, store: MemoryObjectStore) -> None:
        super().__init__(store)
        self.calls: list[str] = []
        self.lie_absent = 0  # `has_object` says False this many times (a racing call)

    def has_object(self, tenant_id: UUID, object_key: str) -> bool:
        self.calls.append("has_object")
        if self.lie_absent:
            self.lie_absent -= 1
            return False
        return super().has_object(tenant_id, object_key)

    def open_object(self, tenant_id: UUID, object_key: str) -> Any:
        self.calls.append("open_object")
        return super().open_object(tenant_id, object_key)

    def put_media(self, tenant_id: UUID, object_key: str, fileobj: Any, content_type: str) -> None:
        self.calls.append("put_media")
        super().put_media(tenant_id, object_key, fileobj, content_type)


def _piece(name: str, *, sound: dict[str, Any] | None = None) -> PieceFile:
    draft = uuid4()
    return PieceFile(
        draft_id=draft,
        object_key=f"t/{TENANT}/generated/{draft}/r1/{name}.mp4",
        media_type="video",
        content_type="video/mp4",
        width=32,
        height=32,
        position=0,
        poster_key=None,
        topic="Promo",
        title=f"Video {name}",
        asset_id=uuid4(),
        sound=sound,
    )


@pytest.fixture
def world(videos: dict[str, bytes]) -> Iterator[dict[str, Any]]:
    store = MemoryObjectStore()
    gate = SpyGate(store)
    rows = {name: _piece(name) for name in videos}
    for name, row in rows.items():
        store.objects[row.object_key] = videos[name]
    yield {
        "store": store,
        "gate": gate,
        "rows": rows,
        "files": Files(list(rows.values())),
        "records": Records(),
    }


def _make(world: dict[str, Any], name: str, model: str = V20, **kw: Any) -> ps.PieceSoundResult:
    return ps.piece_sound_reference(
        TENANT,
        BRAND,
        world["rows"][name].object_key,
        model=model,
        files=world["files"],
        gate=world["gate"],
        records=world["records"],
        **kw,
    )


def _measured(world: dict[str, Any], name: str) -> PieceFile:
    """The row as `DbPieceFiles` returns it once its measure was recorded."""
    row = world["rows"][name]
    return replace(row, sound=world["records"].sounds[row.asset_id])


# -- the sound helpers -------------------------------------------------------------------


def test_probe_sound_tells_sound_from_silence(tmp_path: Path, videos: dict[str, bytes]) -> None:
    from qualify_creative.video.sound import probe_sound

    (tmp_path / "s.mp4").write_bytes(videos["sound"])
    (tmp_path / "q.mp4").write_bytes(videos["silent"])
    has, seconds = probe_sound(tmp_path / "s.mp4")
    assert has and seconds == pytest.approx(3.0, abs=0.1)
    assert probe_sound(tmp_path / "q.mp4") == (False, 0.0)


def test_extract_audio_cuts_mp3_never_longer_than_asked(
    tmp_path: Path, videos: dict[str, bytes]
) -> None:
    from qualify_creative.video.sound import extract_audio, mp3_encoder, probe_sound

    source = tmp_path / "long.mp4"
    source.write_bytes(videos["long"])
    out, content_type = extract_audio(source, tmp_path, "cut", seconds=15.0)
    if mp3_encoder() is None:  # a PyAV without MP3: the WAV is the answer
        assert out.endswith(".wav") and content_type == "audio/wav"
    else:
        assert out.endswith(".mp3") and content_type == "audio/mpeg"
    has, seconds = probe_sound(out)
    assert has and 14.9 <= seconds <= 15.0
    assert not list(tmp_path.glob(".*.part"))  # nothing half-written is left


def test_a_cut_at_the_minimum_never_falls_under_it(
    tmp_path: Path, videos: dict[str, bytes]
) -> None:
    """The MP3's 50 ms of safety is not taken when it would leave the file under the
    model's 2-second minimum."""
    from qualify_creative.video.sound import extract_audio, probe_sound

    source = tmp_path / "s.mp4"
    source.write_bytes(videos["sound"])
    out, _ = extract_audio(source, tmp_path, "min", seconds=2.0, min_seconds=2.0)
    assert probe_sound(out)[1] >= 2.0


def test_extract_wav_holds_exactly_the_seconds(tmp_path: Path, videos: dict[str, bytes]) -> None:
    from qualify_creative.video.sound import SAMPLE_RATE, extract_wav

    source = tmp_path / "s.mp4"
    source.write_bytes(videos["sound"])
    extract_wav(source, tmp_path / "cut.wav", seconds=2.5)
    with wave.open(str(tmp_path / "cut.wav"), "rb") as cut:
        assert cut.getnframes() == round(2.5 * SAMPLE_RATE)
        assert (cut.getnchannels(), cut.getframerate()) == (2, SAMPLE_RATE)


# -- the key -----------------------------------------------------------------------------


def test_the_key_names_the_piece_the_video_and_the_seconds() -> None:
    draft = uuid4()
    key = piece_sound_key(TENANT, draft, "0123456789abcdef", 10.6, ".mp3")
    assert key == f"t/{TENANT}/generated/{draft}/sound-0123456789abcdef-10.6s.mp3"
    assert piece_sound_seconds(key) == 10.6
    assert piece_sound_seconds(key.replace("10.6s", "15s")) == 15.0
    assert piece_sound_seconds(f"uploads/{TENANT}/voz.mp3") is None
    assert piece_sound_seconds(None) is None
    assert piece_sound_provenance(key) == {
        "key": key,
        "piece": str(draft),
        "sha16": "0123456789abcdef",
        "start_s": 0.0,
        "seconds": 10.6,
    }
    with pytest.raises(ValueError):
        piece_sound_key(TENANT, draft, "XYZ", 3, ".mp3")
    with pytest.raises(ValueError):
        piece_sound_key(TENANT, draft, "0123456789abcdef", 3, ".ogg")


@pytest.mark.parametrize(
    ("source", "most", "used", "label"),
    [(42.3, 15, 15.0, "15"), (10.66, 15, 10.6, "10.6"), (3.0, 30, 3.0, "3"), (31, 30, 30.0, "30")],
)
def test_the_seconds_used_never_pass_the_source_or_the_cap(
    source: float, most: float, used: float, label: str
) -> None:
    assert used_seconds(source, most) == used
    assert sound_seconds_label(used) == label


def test_the_model_limits_are_the_documented_ones() -> None:
    """docs/voz-clonada-en-modelos-de-video.md:85 — 2.0: 2-15 s each, 15 in all; 2.5: 2-30
    s, 30 in all."""
    assert ai_parts.reference_audio_seconds(V20) == (2.0, 15.0, 15.0)
    assert ai_parts.reference_audio_seconds("dreamina-seedance-2-0-fast") == (2.0, 15.0, 15.0)
    assert ai_parts.reference_audio_seconds(V25) == (2.0, 30.0, 30.0)
    assert ps.sound_limits(V25) == {"min_s": 2.0, "max_s": 30.0, "total_s": 30.0}


# -- piece_sound_reference ---------------------------------------------------------------


def test_a_long_sound_is_cut_to_the_models_limit_and_says_so(world: dict[str, Any]) -> None:
    made = _make(world, "long", start_s=1.0, row=2)
    ref = made.reference
    row = world["rows"]["long"]
    assert (made.used_seconds, made.trimmed) == (15.0, True)
    assert made.source_seconds == pytest.approx(16.5, abs=0.1)
    assert made.notice == "La IA usa solo los primeros 15 segundos de este sonido."
    assert (ref.kind, ref.origin, ref.source_id) == ("audio", "piece", str(row.draft_id))
    assert (ref.start_s, ref.end_s, ref.row) == (1.0, 16.0, 2)
    assert ref.key.startswith(f"t/{TENANT}/generated/{row.draft_id}/sound-")
    assert piece_sound_seconds(ref.key) == 15.0
    assert ref.key in world["store"].objects
    entry = world["records"].sounds[row.asset_id]["files"]["15"]
    assert entry == {
        "key": ref.key,
        "source_key": row.object_key,
        "sha16": world["records"].sounds[row.asset_id]["sha16"],
        "start_s": 0.0,
        "seconds": 15.0,
        "format": ref.key.rsplit(".", 1)[1],
        "version": ps.PIECE_SOUND_VERSION,
    }
    as_dict = made.as_dict()
    assert as_dict["reference"]["key"] == ref.key and as_dict["trimmed"] is True
    assert ClipReference.model_validate(as_dict["reference"]) == ref


def test_on_2_5_the_same_sound_fits_whole(world: dict[str, Any]) -> None:
    made = _make(world, "long", model=V25)
    assert made.trimmed is False and made.notice == ""
    assert made.used_seconds == pytest.approx(16.5, abs=0.1)
    assert piece_sound_seconds(made.reference.key) == made.used_seconds


def test_a_short_clip_with_sound_is_used_whole(world: dict[str, Any]) -> None:
    made = _make(world, "sound")
    assert made.trimmed is False
    assert made.used_seconds == pytest.approx(3.0, abs=0.1)
    assert made.reference.end_s == made.used_seconds


def test_asking_twice_cuts_once_and_never_overwrites(world: dict[str, Any]) -> None:
    first = _make(world, "sound")
    row = world["rows"]["sound"]
    world["files"].rows = [_measured(world, "sound")]
    world["gate"].calls.clear()
    second = _make(world, "sound")
    assert second.reference.key == first.reference.key
    assert world["store"].puts.count(first.reference.key) == 1
    # measured and recorded: the second time only asks R2 whether the cut is there
    assert world["gate"].calls == ["has_object"]
    assert world["records"].file_writes == 1 and world["records"].measures == 1
    assert row.asset_id in world["records"].sounds


def test_an_upload_refused_because_a_twin_stored_it_first_is_a_success(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ps, "_UPLOAD_WAIT_S", 0)
    first = _make(world, "sound")
    world["files"].rows = [_measured(world, "sound")]
    world["records"].sounds[world["rows"]["sound"].asset_id]["files"].clear()
    world["gate"].lie_absent = 2  # both checks before the PUT miss the twin's object
    again = _make(world, "sound")
    assert again.reference.key == first.reference.key
    assert world["store"].puts.count(first.reference.key) == 1  # the bucket refused it


def test_a_passing_r2_failure_is_tried_again(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ps, "_UPLOAD_WAIT_S", 0)
    world["store"].fail_puts = 1
    made = _make(world, "sound")
    assert made.reference.key in world["store"].objects


def test_r2_down_keeps_nothing_and_says_try_again(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ps, "_UPLOAD_WAIT_S", 0)
    world["store"].fail_puts = 10
    with pytest.raises(ps.PieceSoundRefused) as refused:
        _make(world, "sound")
    assert refused.value.code == "failed"
    assert refused.value.text == "No pudimos sacar el sonido de este video. Prueba de nuevo."
    assert not [k for k in world["store"].objects if "/sound-" in k]


def test_a_passing_read_failure_says_try_again_not_unavailable(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_a: Any, **_k: Any) -> Any:
        raise ConnectionError("R2 down (test)")

    monkeypatch.setattr(world["gate"], "open_object", down)
    with pytest.raises(ps.PieceSoundRefused) as refused:
        _make(world, "sound")
    assert refused.value.code == "failed" and world["records"].measures == 0
    # the list skips it for now and measures it on a later call
    listed = ps.piece_sound_files(
        TENANT, BRAND, files=world["files"], gate=world["gate"], records=world["records"]
    )
    assert all(item.has_audio is None for item in listed)


def test_a_video_gone_from_r2_is_unavailable_and_never_read_again(world: dict[str, Any]) -> None:
    del world["store"].objects[world["rows"]["sound"].object_key]
    with pytest.raises(ps.PieceSoundRefused) as refused:
        _make(world, "sound")
    assert refused.value.code == "unavailable"
    cached = world["records"].sounds[world["rows"]["sound"].asset_id]
    assert (cached["version"], cached["has_audio"], cached["problem"]) == (
        ps.PIECE_SOUND_VERSION,
        False,
        "missing",
    )
    assert cached["checked_at"].endswith("+00:00")
    # cached: the next pick is refused without touching R2
    world["files"].rows = [_measured(world, "sound")]
    world["gate"].calls.clear()
    with pytest.raises(ps.PieceSoundRefused) as again:
        _make(world, "sound")
    assert again.value.code == "unavailable" and world["gate"].calls == []


def test_an_unreadable_video_is_cached_once_never_as_plain_silence(
    world: dict[str, Any],
) -> None:
    world["store"].objects[world["rows"]["sound"].object_key] = b"not a video"
    with pytest.raises(ps.PieceSoundRefused) as refused:
        _make(world, "sound")
    assert (refused.value.code, refused.value.text) == (
        "unreadable",
        "No podemos usar el sonido de este video. Elige otro.",
    )
    cached = world["records"].sounds[world["rows"]["sound"].asset_id]
    assert (cached["has_audio"], cached["problem"]) == (False, "unreadable")
    assert "duration_s" not in cached and "sha16" not in cached
    world["files"].rows = [_measured(world, "sound")]
    world["gate"].calls.clear()
    with pytest.raises(ps.PieceSoundRefused) as again:
        _make(world, "sound")
    assert again.value.code == "unreadable" and world["gate"].calls == []
    assert world["records"].measures == 1


def test_the_cut_fits_the_seconds_left_under_the_part(world: dict[str, Any]) -> None:
    made = _make(world, "long", max_seconds=5.0)
    assert (made.used_seconds, made.trimmed) == (5.0, True)
    assert made.notice == "La IA usa solo los primeros 5 segundos de este sonido."
    assert piece_sound_seconds(made.reference.key) == 5.0
    world["gate"].calls.clear()
    with pytest.raises(ps.PieceSoundRefused) as refused:
        _make(world, "long", max_seconds=1.5)
    assert (refused.value.code, refused.value.text) == (
        "no_room",
        "Ya no caben más audios en esta parte con IA.",
    )
    assert world["gate"].calls == []


@pytest.mark.parametrize("key", ["foreign", "purged"])
def test_a_foreign_or_purged_video_is_refused_without_reading_anything(
    world: dict[str, Any], key: str
) -> None:
    """`DbPieceFiles.file` answers None for another brand's or a purged piece's key."""
    other = f"t/{uuid4()}/generated/{uuid4()}/r1/a.mp4" if key == "foreign" else None
    asked = other or f"t/{TENANT}/generated/{uuid4()}/r1/gone.mp4"
    with pytest.raises(ps.PieceSoundRefused) as refused:
        ps.piece_sound_reference(
            TENANT,
            BRAND,
            asked,
            model=V20,
            files=world["files"],
            gate=world["gate"],
            records=world["records"],
        )
    assert refused.value.code == "unavailable"
    assert refused.value.text == "Este video ya no está disponible. Elige otro."
    assert world["gate"].calls == [] and world["records"].measures == 0


def test_a_photo_of_a_piece_is_not_a_sound(world: dict[str, Any]) -> None:
    photo = replace(world["rows"]["sound"], media_type="image", object_key="t/x/y/z.jpg")
    world["files"].rows = [photo]
    with pytest.raises(ps.PieceSoundRefused) as refused:
        ps.piece_sound_reference(
            TENANT, BRAND, photo.object_key, model=V20, files=world["files"], gate=world["gate"]
        )
    assert refused.value.code == "unavailable" and world["gate"].calls == []


@pytest.mark.parametrize(
    ("name", "code", "text"),
    [
        ("silent", "no_sound", "Este video no tiene sonido. Elige otro."),
        (
            "short",
            "too_short",
            "El sonido de este video dura menos de 2 segundos y la IA necesita al menos "
            "2 segundos. Elige otro video.",
        ),
    ],
)
def test_no_sound_or_too_short_is_refused_before_r2_is_written(
    world: dict[str, Any], name: str, code: str, text: str
) -> None:
    with pytest.raises(ps.PieceSoundRefused) as refused:
        _make(world, name)
    assert (refused.value.code, refused.value.text) == (code, text)
    assert "put_media" not in world["gate"].calls  # read to measure, never written
    assert world["records"].measures == 1  # the measure is kept for next time
    # measured: the next refusal does not even touch R2
    world["files"].rows = [_measured(world, name)]
    world["gate"].calls.clear()
    with pytest.raises(ps.PieceSoundRefused):
        _make(world, name)
    assert world["gate"].calls == []


# -- piece_sound_files: the lazy measure -------------------------------------------------


def test_at_most_ten_videos_are_measured_per_call(
    world: dict[str, Any], videos: dict[str, bytes]
) -> None:
    rows = [_piece(f"v{i}") for i in range(12)]
    for row in rows:
        world["store"].objects[row.object_key] = videos["sound"]
    photo = replace(_piece("foto"), media_type="image")
    files = Files([*rows, photo])
    listed = ps.piece_sound_files(
        TENANT, BRAND, files=files, gate=world["gate"], records=world["records"]
    )
    assert len(listed) == 12  # the photo is not a sound
    assert sum(item.has_audio is not None for item in listed) == ps.MEASURE_PER_CALL == 10
    assert [item.has_audio for item in listed[10:]] == [None, None]
    assert world["records"].measures == 10
    # the next call measures the two left, the ten recorded are read back
    files.rows = [replace(r, sound=world["records"].sounds.get(r.asset_id)) for r in files.rows]
    world["gate"].calls.clear()
    again = ps.piece_sound_files(
        TENANT, BRAND, files=files, gate=world["gate"], records=world["records"]
    )
    assert all(item.has_audio for item in again)
    assert world["gate"].calls.count("open_object") == 2


def _list(world: dict[str, Any], files: Files) -> list[ps.PieceSound]:
    return ps.piece_sound_files(
        TENANT, BRAND, files=files, gate=world["gate"], records=world["records"]
    )


def _reread(world: dict[str, Any], files: Files) -> None:
    """`files` as `DbPieceFiles` returns them after the recorded measures."""
    files.rows = [replace(r, sound=world["records"].sounds.get(r.asset_id)) for r in files.rows]


@pytest.mark.parametrize(
    ("problem", "spoil"),
    [
        ("missing", lambda store, key: store.objects.pop(key)),
        ("unreadable", lambda store, key: store.objects.__setitem__(key, b"not a video")),
    ],
)
def test_a_video_that_cannot_be_measured_is_cached_once_and_never_downloaded_again(
    world: dict[str, Any], problem: str, spoil: Any
) -> None:
    row = world["rows"]["sound"]
    spoil(world["store"], row.object_key)
    files = Files([row])
    listed = _list(world, files)
    assert (listed[0].has_audio, listed[0].problem) == (False, problem)
    assert world["records"].measures == 1
    assert world["records"].sounds[row.asset_id]["problem"] == problem
    _reread(world, files)
    world["gate"].calls.clear()
    for _ in range(3):  # every later opening reads the cache only
        again = _list(world, files)
        assert (again[0].has_audio, again[0].problem) == (False, problem)
    assert world["gate"].calls == [] and world["records"].measures == 1


@pytest.mark.parametrize(
    "error",
    [ConnectionError("R2 down (test)"), TimeoutError("slow (test)"), RuntimeError("503 (test)")],
)
def test_a_passing_failure_is_never_cached_and_is_tried_again(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    row = world["rows"]["sound"]
    files = Files([row])
    real_open = world["gate"].open_object

    def down(*_a: Any, **_k: Any) -> Any:
        raise error

    monkeypatch.setattr(world["gate"], "open_object", down)
    listed = _list(world, files)
    assert (listed[0].has_audio, listed[0].problem) == (None, None)
    assert world["records"].measures == 0 and world["records"].sounds == {}
    # R2 back: the next opening measures it for real
    monkeypatch.setattr(world["gate"], "open_object", real_open)
    again = _list(world, files)
    assert again[0].has_audio is True and again[0].problem is None


@pytest.mark.parametrize(
    "error",
    [
        OSError("disk (test)"),
        av.error.MemoryError(12, "out of memory (test)"),
        av.error.OSError(5, "EIO (test)"),
        av.error.DemuxerNotFoundError(-1, "demuxer missing (test)"),
        av.error.ExitError(-1, "exit (test)"),
        av.error.EOFError(-1, "eof (test)"),
    ],
)
def test_a_probe_that_fails_outside_the_file_is_never_cached(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """Only FFmpeg's «invalid data» marks a video unreadable: anything else the probe
    raises (memory, the disk, a PyAV build without the demuxer) is a passing failure,
    and the next opening measures the video for real."""
    from qualify_creative.video import sound as sound_mod

    real_probe = sound_mod.probe_sound

    def broken(_path: Any) -> Any:
        raise error

    files = Files([world["rows"]["sound"]])
    monkeypatch.setattr(sound_mod, "probe_sound", broken)
    listed = _list(world, files)
    assert listed[0].has_audio is None and world["records"].sounds == {}
    monkeypatch.setattr(sound_mod, "probe_sound", real_probe)
    again = _list(world, files)
    assert again[0].has_audio is True and again[0].problem is None


def test_a_passing_decode_error_inside_the_probe_is_raised_not_silence(
    tmp_path: Path, videos: dict[str, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`probe_sound` answers «no sound» only for audio FFmpeg calls invalid data: a
    memory or I/O error while decoding propagates (it is never cached as silence)."""
    from qualify_creative.video.sound import probe_sound

    class Headerless:
        """A container whose audio stream says no duration: the probe must decode."""

        def __init__(self, error: Exception) -> None:
            self.error = error
            self.duration = None
            self.streams = type("S", (), {"audio": [type("A", (), {"duration": None})()]})()

        def __enter__(self) -> Headerless:
            return self

        def __exit__(self, *_exc: Any) -> None:
            return None

        def decode(self, _stream: Any) -> Any:
            raise self.error

    monkeypatch.setattr(av, "open", lambda *_a, **_k: Headerless(av.error.MemoryError(12, "x")))
    with pytest.raises(av.error.MemoryError):
        probe_sound(tmp_path / "any.mp4")
    monkeypatch.setattr(
        av, "open", lambda *_a, **_k: Headerless(av.error.InvalidDataError(-1, "x"))
    )
    assert probe_sound(tmp_path / "any.mp4") == (False, 0.0)


def test_a_new_recipe_version_measures_the_cached_problems_again(
    world: dict[str, Any],
) -> None:
    row = world["rows"]["sound"]
    old = {
        "version": "piece-sound-v0",
        "has_audio": False,
        "problem": "unreadable",
        "checked_at": "2026-11-01T00:00:00+00:00",
    }
    world["records"].sounds[row.asset_id] = {**old, "files": {}}
    files = Files([replace(row, sound=old)])
    listed = _list(world, files)
    assert (listed[0].has_audio, listed[0].problem) == (True, None)
    assert world["gate"].calls.count("open_object") == 1
    stored = world["records"].sounds[row.asset_id]
    assert stored["version"] == ps.PIECE_SOUND_VERSION and "problem" not in stored


# -- the tracks: an audio's seconds against the model ------------------------------------


def _media(refs: list[ClipReference]) -> MediaInputs:
    """A local Clip: own video 0-4 s, then one «Nueva» AI part 4-9 s."""
    from qualify_creative.schemas import SourceSegment, VideoPartPlan, ai_part_key

    return MediaInputs(
        duration_seconds=5,
        clip_reference_mode="local",
        segments=(
            SourceSegment(key=f"uploads/{TENANT}/cocina.mp4", start_s=0.0, end_s=4.0),
            SourceSegment(key=ai_part_key(0), start_s=0.0, end_s=5.0, kind="ai_part"),
        ),
        ai_parts=(VideoPartPlan(mode="reference", seconds=5, description="Una arepa"),),
        clip_references=tuple(refs),
        references_version=1,
    )


def _sound_ref(seconds: float, *, start: float = 4.0) -> ClipReference:
    """A piece's sound under the AI part (4-9 s of the Clip)."""
    key = piece_sound_key(TENANT, uuid4(), uuid4().hex[:16], seconds, ".mp3")
    return ClipReference(
        kind="audio",
        key=key,
        start_s=start,
        end_s=start + 1,
        origin="piece",
        source_id=key.split("/")[3],
    )


def _codes(media: MediaInputs, model: str, **kw: Any) -> list[tuple[str, str]]:
    return [(p.code, p.field) for p in ai_parts.reference_problems(media, model=model, **kw)]


@pytest.fixture
def media_of() -> Any:
    return _media


def test_a_piece_sound_within_the_limits_passes(media_of: Any) -> None:
    assert _codes(media_of([_sound_ref(15)]), V20) == []
    assert _codes(media_of([_sound_ref(30)]), V25) == []


def test_a_sound_over_the_models_limit_or_under_two_seconds_is_refused(media_of: Any) -> None:
    assert ("reference_audio_too_long", "clip_references[0].key") in _codes(
        media_of([_sound_ref(30)]), V20
    )
    assert ("reference_audio_too_short", "clip_references[0].key") in _codes(
        media_of([_sound_ref(1.5)]), V25
    )


def test_a_parts_sounds_together_pass_the_total(media_of: Any) -> None:
    two = [_sound_ref(10), _sound_ref(10, start=6)]
    assert ("reference_audios_too_long", "ai_parts[0].references.audio") in _codes(
        media_of(two), V20
    )
    assert _codes(media_of(two), V25) == []


def test_an_owners_audio_is_judged_only_when_its_seconds_are_given(media_of: Any) -> None:
    own = ClipReference(kind="audio", key=f"uploads/{TENANT}/voz.mp3", start_s=4, end_s=5)
    assert _codes(media_of([own]), V20) == []
    assert ("reference_audio_too_long", "clip_references[0].key") in _codes(
        media_of([own]), V20, audio_seconds={own.key: 16.0}
    )


def test_the_audio_seconds_texts_name_the_models_numbers() -> None:
    assert ai_parts.reference_text("reference_audio_too_short", model=V20) == (
        "Este audio dura menos de 2 segundos y la IA necesita al menos 2 segundos. "
        "Usa uno más largo para seguir."
    )
    assert ai_parts.reference_text("reference_audio_too_long", model=V25) == (
        "Este audio dura más de 30 segundos. Quítalo y vuelve a elegirlo para seguir."
    )
    assert ai_parts.reference_text("reference_audios_too_long", model=V20) == (
        "Los audios de esta parte con IA suman más de 15 segundos. Quita alguno para seguir."
    )


def test_a_part_made_with_a_piece_sound_records_where_it_came_from() -> None:
    sound = _sound_ref(15).key
    part = PartRef(index=1, seconds=5, generation_seconds=5, mode="reference")
    provenance = _part_provenance(
        part, None, prompt_version=1, sounds=(sound, f"uploads/{TENANT}/voz.mp3")
    )
    assert provenance["part"]["piece_sounds"] == [piece_sound_provenance(sound)]
    assert "piece_sounds" not in _part_provenance(part, None, prompt_version=1)["part"]


# -- the screen's doors -------------------------------------------------------------------


def test_the_screen_rows_carry_what_the_ui_shows(
    monkeypatch: pytest.MonkeyPatch, world: dict[str, Any]
) -> None:
    from Qualify import creative_provider as cp

    long_row = replace(
        world["rows"]["long"],
        sound={"version": ps.PIECE_SOUND_VERSION, "has_audio": True, "duration_s": 42.3},
    )
    silent = replace(
        world["rows"]["silent"],
        sound={"version": ps.PIECE_SOUND_VERSION, "has_audio": False, "duration_s": 0.0},
    )
    listed = [
        ps.PieceSound(file=long_row, has_audio=True, duration_s=42.3),
        ps.PieceSound(file=silent, has_audio=False, duration_s=0.0),
        ps.PieceSound(file=world["rows"]["sound"], has_audio=None, duration_s=None),
    ]
    monkeypatch.setattr(ps, "piece_sound_files", lambda *_a, **_k: listed)
    monkeypatch.setenv("QUALIFY_SEEDANCE_REFERENCE_MODEL", V20)
    rows = cp.piece_sounds(TENANT, BRAND)
    assert rows[0] == {
        "piece": str(long_row.draft_id),
        "key": long_row.object_key,
        "label": "Video long",
        "view": "",
        "measured": "1",
        "has_audio": "1",
        "duration_s": "42.3",
        "used_s": "15",
        "max_s": "15",
        "trimmed": "1",
        "notice": "La IA usa solo los primeros 15 segundos de este sonido.",
        "problem": "",
        "selectable": "1",
        "duration_label": "0:42",
        "used_label": "15",
    }
    assert (rows[1]["has_audio"], rows[1]["problem"]) == (
        "0",
        "Este video no tiene sonido. Elige otro.",
    )
    assert (rows[2]["measured"], rows[2]["has_audio"], rows[2]["problem"]) == ("", "", "")
    assert rows[2]["duration_label"] == "" and rows[2]["used_label"] == ""
    assert cp.piece_sound_limits(V25) == {"min_s": "2", "max_s": "30", "total_s": "30"}


@pytest.mark.parametrize(
    ("problem", "shown_text", "refusal"),
    [
        (
            "unreadable",
            "Este sonido no se puede usar.",
            "No podemos usar el sonido de este video. Elige otro.",
        ),
        (
            "missing",
            "Este video ya no está disponible.",
            "Este video ya no está disponible. Elige otro.",
        ),
    ],
)
def test_a_video_never_checked_shows_why_and_cannot_be_picked(
    monkeypatch: pytest.MonkeyPatch,
    world: dict[str, Any],
    problem: str,
    shown_text: str,
    refusal: str,
) -> None:
    from Qualify import creative_provider as cp

    cached = {
        "version": ps.PIECE_SOUND_VERSION,
        "has_audio": False,
        "problem": problem,
        "checked_at": "2026-11-30T12:00:00+00:00",
    }
    row = replace(world["rows"]["sound"], sound=cached)
    world["files"].rows = [row]
    monkeypatch.setattr(ps, "DbPieceFiles", lambda: world["files"])
    monkeypatch.setattr(ps, "DbSoundRecords", lambda: world["records"])
    monkeypatch.setattr(ps, "_default_gate", lambda: world["gate"])
    monkeypatch.setenv("QUALIFY_SEEDANCE_REFERENCE_MODEL", V20)
    (shown,) = cp.piece_sounds(TENANT, BRAND)
    assert {
        name: shown[name]
        for name in ("measured", "has_audio", "problem", "selectable", "duration_s", "used_s")
    } == {
        "measured": "1",
        "has_audio": "0",
        "problem": shown_text,
        "selectable": "",
        "duration_s": "",
        "used_s": "",
    }
    import asyncio

    made = asyncio.run(cp.make_piece_sound_reference(TENANT, BRAND, row.object_key, model=V20))
    assert made == {"error": refusal}
    assert world["gate"].calls == [] and world["records"].measures == 0


def test_the_screen_knows_the_seconds_still_free_under_a_part() -> None:
    from Qualify import creative_provider as cp

    ten = _sound_ref(10).key
    own = f"uploads/{TENANT}/voz.mp3"
    assert cp.piece_sound_seconds_left([], V20) == 15.0
    assert cp.piece_sound_seconds_left([ten, ten], V20) == 5.0  # one audio counted once
    assert cp.piece_sound_seconds_left([ten, own], V20, {own: 7.0}) == 0.0
    assert cp.piece_sound_seconds_left([ten], V25) == 20.0
    # rounded down, never up: 15 - 7.35 is 7.6, so a cut of it keeps the part at 15
    assert cp.piece_sound_seconds_left([own], V20, {own: 7.35}) == 7.6


def test_the_screen_gets_the_owners_words_on_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    from Qualify import creative_provider as cp

    def refuse(*_a: Any, **_k: Any) -> Any:
        raise ps.PieceSoundRefused("no_sound", "Este video no tiene sonido.")

    monkeypatch.setattr(ps, "piece_sound_reference", refuse)
    assert cp.piece_sound_reference(TENANT, BRAND, "t/x/y/z.mp4") == {
        "error": "Este video no tiene sonido."
    }


def test_the_screen_never_imports_the_object_gate() -> None:
    """The screen reaches R2 only through `qualify_api` (`piece_sounds` builds the gate)."""
    tree = ast.parse((REPO / "Qualify" / "creative_provider.py").read_text(encoding="utf-8"))
    imported = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert not {name for name in imported if name.startswith("qualify_shared.objects")}
