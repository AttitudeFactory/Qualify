"""m-25143472, `db`: a piece video's sound is measured ONCE and cached in
`image_assets.params["sound"]` — the write is idempotent (first writer wins, RLS-scoped),
a cut is recorded once per length, and `DbPieceFiles` reads the cache back so the next
opening of «De tus publicaciones» never downloads the video again.

Provisioning through `admin_session`; the reads and writes through `tenant_session`. R2
is in memory; the video is a tiny MP4 made here. Nothing paid."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.gate import ObjectGate
from qualify_shared.objects.memory import MemoryObjectStore
from sqlalchemy import select

from qualify_api.creative import models as creative
from qualify_api.creative import piece_sounds as ps
from qualify_api.creative.pieces import DbPieceFiles
from qualify_api.tenancy.models import Brand, Tenant

pytestmark = pytest.mark.db

av = pytest.importorskip("av")
np = pytest.importorskip("numpy")

TENANT = UUID("c0000000-0000-4000-8000-000025143472")
OTHER = UUID("d0000000-0000-4000-8000-000025143472")


def _brand(tenant_id: UUID) -> UUID:
    with admin_session() as session:
        if session.get(Tenant, tenant_id) is None:
            session.add(
                Tenant(
                    id=tenant_id,
                    name=f"sounds-{tenant_id}",
                    country="CO",
                    timezone="America/Bogota",
                    currency="COP",
                )
            )
            session.flush()
        brand = session.scalar(select(Brand).where(Brand.tenant_id == tenant_id))
        if brand is None:
            brand = Brand(tenant_id=tenant_id, name="sonidos")
            session.add(brand)
            session.flush()
        return brand.id


def _video_piece(tenant_id: UUID, brand_id: UUID) -> tuple[str, UUID]:
    """A generated piece with one video: its key and its asset id."""
    with tenant_session(tenant_id) as session:
        brief = creative.ContentBrief(
            tenant_id=tenant_id,
            brand_id=brand_id,
            objective="sale",
            topic=f"Sonido {uuid4().hex[:6]}",
            platform="instagram",
            format="reels_9_16",
            intent="organic",
            content_type="promotion",
            image_route="template_only",
        )
        session.add(brief)
        session.flush()
        draft = creative.ContentDraft(
            tenant_id=tenant_id,
            brief_id=brief.id,
            brand_id=brand_id,
            status="generated",
            pipeline_version="test",
        )
        session.add(draft)
        session.flush()
        key = f"t/{tenant_id}/generated/{draft.id}/r1/clip.mp4"
        asset = creative.ImageAsset(
            tenant_id=tenant_id,
            draft_id=draft.id,
            media_url=key,
            object_key=key,
            content_type="video/mp4",
            media_type="video",
            position=0,
            params={"thumbnail_key": f"t/{tenant_id}/generated/{draft.id}/r1/clip.jpg"},
        )
        session.add(asset)
        session.flush()
        return key, asset.id


def _mp4(path: Path) -> bytes:
    """3 s of 32×32 picture with 3 s of a 440 Hz tone."""
    with av.open(str(path), "w", format="mp4") as sink:
        video = sink.add_stream("libx264", rate=10)
        video.width, video.height, video.pix_fmt = 32, 32, "yuv420p"
        track = sink.add_stream("aac", rate=44_100)
        track.layout = "mono"
        for i in range(30):
            frame = av.VideoFrame.from_ndarray(np.zeros((32, 32, 3), np.uint8), format="rgb24")
            frame.pts, frame.time_base = i, Fraction(1, 10)
            for packet in video.encode(frame):
                sink.mux(packet)
        tone = (0.3 * np.sin(2 * np.pi * 440 * np.arange(3 * 44_100) / 44_100)).astype(np.float32)
        for start in range(0, tone.size, 1024):
            frame = av.AudioFrame.from_ndarray(
                tone[None, start : start + 1024], format="fltp", layout="mono"
            )
            frame.sample_rate, frame.pts, frame.time_base = 44_100, start, Fraction(1, 44_100)
            for packet in track.encode(frame):
                sink.mux(packet)
        for stream in (track, video):
            for packet in stream.encode():
                sink.mux(packet)
    return path.read_bytes()


class CountingGate(ObjectGate):
    def __init__(self, store: MemoryObjectStore) -> None:
        super().__init__(store)
        self.read_keys: list[str] = []

    def open_object(self, tenant_id: UUID, object_key: str) -> Any:
        self.read_keys.append(object_key)
        return super().open_object(tenant_id, object_key)


def _sound(tenant_id: UUID, asset_id: UUID) -> dict[str, Any] | None:
    with tenant_session(tenant_id) as session:
        params = session.scalar(
            select(creative.ImageAsset.params).where(creative.ImageAsset.id == asset_id)
        )
    return (params or {}).get("sound")


def test_a_measure_is_written_once_and_never_replaced() -> None:
    brand = _brand(TENANT)
    _, asset_id = _video_piece(TENANT, brand)
    records = ps.DbSoundRecords()
    first = {
        "version": ps.PIECE_SOUND_VERSION,
        "has_audio": True,
        "duration_s": 3.0,
        "sha16": "0" * 16,
        "files": {},
    }
    assert records.record_measure(TENANT, asset_id, first) is True
    assert records.record_measure(TENANT, asset_id, {**first, "duration_s": 9.9}) is False
    stored = _sound(TENANT, asset_id)
    assert stored == first
    # the other keys of params are kept
    with tenant_session(TENANT) as session:
        params = session.scalar(
            select(creative.ImageAsset.params).where(creative.ImageAsset.id == asset_id)
        )
    assert "thumbnail_key" in params
    entry = {"key": "k", "seconds": 3.0}
    assert records.record_file(TENANT, asset_id, "3", entry) is True
    assert records.record_file(TENANT, asset_id, "3", {"key": "other"}) is False
    assert records.record_file(TENANT, asset_id, "15", {"key": "k15"}) is True
    assert _sound(TENANT, asset_id)["files"] == {"3": entry, "15": {"key": "k15"}}


def test_a_measure_of_an_older_recipe_is_replaced_once() -> None:
    brand = _brand(TENANT)
    _, asset_id = _video_piece(TENANT, brand)
    records = ps.DbSoundRecords()
    old = {
        "version": "piece-sound-v0",
        "has_audio": False,
        "duration_s": 0.0,
        "sha16": "2" * 16,
        "files": {},
    }
    new = {**old, "version": ps.PIECE_SOUND_VERSION, "has_audio": True, "duration_s": 3.0}
    assert records.record_measure(TENANT, asset_id, old) is True
    assert records.record_measure(TENANT, asset_id, new) is True
    assert records.record_measure(TENANT, asset_id, {**new, "duration_s": 9.0}) is False
    assert _sound(TENANT, asset_id) == new


def test_another_business_cannot_write_the_measure() -> None:
    brand = _brand(TENANT)
    _brand(OTHER)
    _, asset_id = _video_piece(TENANT, brand)
    sound = {
        "version": ps.PIECE_SOUND_VERSION,
        "has_audio": True,
        "duration_s": 3.0,
        "sha16": "1" * 16,
        "files": {},
    }
    assert ps.DbSoundRecords().record_measure(OTHER, asset_id, sound) is False  # RLS
    assert _sound(TENANT, asset_id) is None


def test_the_lazy_measure_is_written_once_and_read_back(tmp_path: Path) -> None:
    brand = _brand(TENANT)
    key, asset_id = _video_piece(TENANT, brand)
    store = MemoryObjectStore()
    store.objects[key] = _mp4(tmp_path / "clip.mp4")
    gate = CountingGate(store)

    listed = {item.file.object_key: item for item in ps.piece_sound_files(TENANT, brand, gate=gate)}
    assert listed[key].has_audio is True
    assert listed[key].duration_s == pytest.approx(3.0, abs=0.1)
    assert gate.read_keys.count(key) == 1
    cached = _sound(TENANT, asset_id)
    assert cached is not None and cached["has_audio"] is True and len(cached["sha16"]) == 16

    again = {item.file.object_key: item for item in ps.piece_sound_files(TENANT, brand, gate=gate)}
    assert again[key].has_audio is True
    assert gate.read_keys.count(key) == 1  # measured once: never downloaded again
    piece = DbPieceFiles().file(tenant_id=TENANT, brand_id=brand, object_key=key)
    assert piece is not None and piece.sound == cached and piece.asset_id == asset_id

    made = ps.piece_sound_reference(TENANT, brand, key, model="dreamina-seedance-2-0", gate=gate)
    assert made.reference.key in store.objects
    label = next(iter(_sound(TENANT, asset_id)["files"]))
    assert _sound(TENANT, asset_id)["files"][label]["key"] == made.reference.key


def test_a_problem_is_cached_once_and_replaced_only_by_a_new_recipe() -> None:
    """A video that could not be measured is written ONCE by the same idempotent merge:
    a second writer of the same version is refused, a newer recipe replaces it."""
    brand = _brand(TENANT)
    _, asset_id = _video_piece(TENANT, brand)
    records = ps.DbSoundRecords()
    problem = {
        "version": ps.PIECE_SOUND_VERSION,
        "has_audio": False,
        "problem": "unreadable",
        "checked_at": "2026-11-30T12:00:00+00:00",
    }
    assert records.record_measure(TENANT, asset_id, problem) is True
    assert records.record_measure(TENANT, asset_id, {**problem, "problem": "missing"}) is False
    assert _sound(TENANT, asset_id) == problem
    newer = {
        "version": "piece-sound-v-next",
        "has_audio": True,
        "duration_s": 3.0,
        "sha16": "3" * 16,
        "files": {},
    }
    assert records.record_measure(TENANT, asset_id, newer) is True
    assert _sound(TENANT, asset_id) == newer


@pytest.mark.parametrize("problem", ["unreadable", "missing"])
def test_a_video_that_cannot_be_measured_is_read_once_and_cached(problem: str) -> None:
    brand = _brand(TENANT)
    key, asset_id = _video_piece(TENANT, brand)
    store = MemoryObjectStore()
    if problem == "unreadable":
        store.objects[key] = b"not a video"
    gate = CountingGate(store)

    def listed() -> ps.PieceSound:
        items = ps.piece_sound_files(TENANT, brand, gate=gate)
        return next(item for item in items if item.file.object_key == key)

    first = listed()
    assert (first.has_audio, first.problem) == (False, problem)
    assert gate.read_keys.count(key) == 1
    cached = _sound(TENANT, asset_id)
    assert cached is not None
    assert (cached["version"], cached["has_audio"], cached["problem"]) == (
        ps.PIECE_SOUND_VERSION,
        False,
        problem,
    )
    again = listed()
    assert (again.has_audio, again.problem) == (False, problem)
    assert gate.read_keys.count(key) == 1  # never downloaded again
    with pytest.raises(ps.PieceSoundRefused):
        ps.piece_sound_reference(TENANT, brand, key, model="dreamina-seedance-2-0", gate=gate)
    assert gate.read_keys.count(key) == 1
