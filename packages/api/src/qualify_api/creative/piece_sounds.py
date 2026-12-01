"""m-25143472: «De tus publicaciones» in «Audio» of «Mostrar a la IA» — the sound of one of
the business's own videos, offered to the AI as a reference audio.

Two doors, both local and free (no vendor, nothing paid):

- **`piece_sound_files`** — the brand's piece videos with their sound as measured ONCE
  (`image_assets.params["sound"]`): whether it has sound, how long, and the sha of the
  video's bytes. A video not measured yet is measured lazily, at most `MEASURE_PER_CALL`
  per call; the write is idempotent (`WHERE params->'sound' IS NULL`), so two screens
  measuring the same video at once store it once. A video PyAV cannot decode, or one R2
  answers «no such object» for, is cached once too, with its `problem` («unreadable» /
  «missing», `SOUND_PROBLEMS`): never downloaded again until `PIECE_SOUND_VERSION`
  changes. A passing failure (network, R2 5xx, a timeout) caches nothing — a later call
  tries again. The screen runs it off its event loop
  (`Qualify.creative_provider.load_piece_sounds`).
- **`piece_sound_reference`** — the chosen video's sound, from second 0 up to the model's
  limit per audio (`ai_parts.reference_audio_seconds`), cut to MP3 (WAV when this PyAV
  has no MP3 encoder: `sound.extract_audio`) and stored ONCE under the piece's own folder
  (`piece_sound_keys`). Validated with `DbPieceFiles.file` first — another brand's,
  purged or pending video is refused before anything is read. A video without sound or
  under the model's minimum is refused before R2 is written. Returns the
  `ClipReference(kind="audio", origin="piece", source_id=<piece>)` with the seconds used,
  so the screen can say «La IA usa solo los primeros N segundos».

Write-once: `t/` refuses overwrites in the production bucket, so a key already held is
reused (`has_object` before anything is cut) and an upload refused because a racing call
stored it first is a success. A failed upload never leaves a half file under the key
(the store PUT is whole) and never changes what the owner had. Provenance of every cut
file is `params["sound"]["files"][N]` (source key, sha, `start_s` 0, seconds, format,
version); a part made with it records it again from its key (`media._part_provenance`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from qualify_creative.schemas import ClipReference

from qualify_api.creative.piece_sound_keys import (
    piece_sound_key,
    sound_seconds_label,
    used_seconds,
)
from qualify_api.creative.pieces import DbPieceFiles, PieceFile

logger = logging.getLogger(__name__)

#: The recipe of the measure and of the cut (provenance).
PIECE_SOUND_VERSION = "piece-sound-v1"
#: At most this many videos measured per `piece_sound_files` call: the first opening of
#: the tab never downloads a whole gallery.
MEASURE_PER_CALL = 10
#: An upload attempt more after a passing R2 failure, then the owner tries again.
_UPLOAD_ATTEMPTS = 3
_UPLOAD_WAIT_S = 0.5
#: Over the cap by more than this, the screen says only the first seconds are used.
_TRIM_SLACK_S = 0.05

#: Why a video's sound could not be measured, cached once in `params["sound"]["problem"]`
#: so it is never downloaded again: PyAV cannot decode it / R2 has no object at its key.
SOUND_PROBLEMS = ("unreadable", "missing")
#: Why a sound cannot be used (`PieceSoundRefused.code`).
REFUSAL_CODES = ("unavailable", "no_sound", "too_short", "failed", "no_room", "unreadable")
#: What the owner reads for each (`qualify-copy-es`); `too_short` names the model's minimum.
PIECE_SOUND_TEXTS: dict[str, str] = {
    "no_sound": "Este video no tiene sonido. Elige otro.",
    "unavailable": "Este video ya no está disponible. Elige otro.",
    "too_short": (
        "El sonido de este video dura menos de {min} segundos y la IA necesita al menos "
        "{min} segundos. Elige otro video."
    ),
    "failed": "No pudimos sacar el sonido de este video. Prueba de nuevo.",
    "no_room": "Ya no caben más audios en esta parte con IA.",
    "unreadable": "No podemos usar el sonido de este video. Elige otro.",
}
#: A row whose video could not be measured for good (`SOUND_PROBLEMS`), in the list: a
#: fixed state, never «try again» (ux-designer, 2026-11-30).
UNCHECKED_TEXTS: dict[str, str] = {
    "unreadable": "Este sonido no se puede usar.",
    "missing": "Este video ya no está disponible.",
}
#: The notice when the sound is longer than the model takes (`PieceSoundResult.notice`).
TRIMMED_NOTICE = "La IA usa solo los primeros {seconds} segundos de este sonido."


def _number(value: float) -> str:
    """Seconds in Spanish: «15», «10,6»."""
    return sound_seconds_label(value).replace(".", ",")


def sound_limits(model: str | None = None) -> dict[str, float]:
    """The reference-audio limits of `model` (the active video model by default), for the
    screen to show before the owner picks: `{"min_s", "max_s", "total_s"}` — 2/15/15 on
    Seedance 2.0, 2/30/30 on 2.5. An unknown model raises `ValueError`."""
    from qualify_api.creative.video_pipeline.ai_parts import (  # noqa: PLC0415 — light, but a cycle
        reference_audio_seconds,
    )

    low, each, total = reference_audio_seconds(model)
    return {"min_s": low, "max_s": each, "total_s": total}


def audio_seconds_left(
    keys: Sequence[str], model: str | None = None, *, measured: Mapping[str, float] | None = None
) -> float:
    """m-25143472: the seconds of reference audio still free under one AI part that
    already takes the audios `keys` (each counted once): the model's total less what
    they last — a piece's sound by its key, any other by `measured` (unknown: 0). Never
    below 0. What `piece_sound_reference(max_seconds=…)` takes."""
    from qualify_api.creative.piece_sound_keys import piece_sound_seconds  # noqa: PLC0415

    taken = 0.0
    for key in dict.fromkeys(keys):
        seconds = (measured or {}).get(key)
        if seconds is None:
            seconds = piece_sound_seconds(key)
        taken += float(seconds or 0.0)
    # rounded DOWN to a tenth (as `used_seconds`): a cut never pushes the part over
    left = math.floor((sound_limits(model)["total_s"] - taken) * 10 + 1e-6) / 10
    return max(0.0, left)


def refusal_text(code: str, model: str | None = None) -> str:
    """The Spanish words for a `PieceSoundRefused` code."""
    text = PIECE_SOUND_TEXTS.get(code, PIECE_SOUND_TEXTS["failed"])
    if "{min}" in text:
        return text.format(min=_number(sound_limits(model)["min_s"]))
    return text


def trimmed_notice(seconds: float) -> str:
    """«La IA usa solo los primeros 15 segundos de este sonido.»"""
    return TRIMMED_NOTICE.format(seconds=_number(seconds))


class PieceSoundRefused(Exception):
    """The sound cannot be used; `code` is one of `REFUSAL_CODES`, `text` the owner's."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(code)
        self.code = code
        self.text = text


@dataclass(frozen=True)
class PieceSoundResult:
    """What `piece_sound_reference` gives the screen: the reference to put on the track,
    how many seconds of the sound the AI uses (`used_seconds`, at most the model's
    limit), how long the sound is (`source_seconds`), and whether it was cut short
    (`trimmed`: the screen then shows `notice`)."""

    reference: ClipReference
    used_seconds: float
    source_seconds: float
    trimmed: bool

    @property
    def notice(self) -> str:
        return trimmed_notice(self.used_seconds) if self.trimmed else ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "reference": self.reference.model_dump(mode="json"),
            "used_seconds": self.used_seconds,
            "source_seconds": self.source_seconds,
            "trimmed": self.trimmed,
            "notice": self.notice,
        }


@dataclass(frozen=True)
class PieceSound:
    """One piece video in «De tus publicaciones»: its file and its measured sound (None
    while not measured yet — the screen shows it as «sin medir» and asks again).
    `problem` is one of `SOUND_PROBLEMS` when the video could not be measured for good
    (`has_audio` False then): it cannot be picked."""

    file: PieceFile
    has_audio: bool | None
    duration_s: float | None
    problem: str | None = None


# -- ports -------------------------------------------------------------------------------


class Objects(Protocol):
    """What this module reads and writes in R2 (`ObjectGate`'s methods)."""

    def has_object(self, tenant_id: UUID, object_key: str) -> bool: ...

    def open_object(self, tenant_id: UUID, object_key: str) -> Any: ...

    def put_media(
        self, tenant_id: UUID, object_key: str, fileobj: Any, content_type: str
    ) -> None: ...


class SoundRecords(Protocol):
    def record_measure(self, tenant_id: UUID, asset_id: UUID, sound: Mapping[str, Any]) -> bool: ...

    def record_file(
        self, tenant_id: UUID, asset_id: UUID, label: str, entry: Mapping[str, Any]
    ) -> bool: ...


#: First writer wins: a video already measured (by this recipe's version) keeps its
#: measure; one measured by another version is measured again and replaced once.
_RECORD_MEASURE = """
UPDATE image_assets
   SET params = COALESCE(params, '{}'::jsonb) || jsonb_build_object('sound', CAST(:sound AS jsonb))
 WHERE id = :id
   AND (params IS NULL
        OR params->'sound' IS NULL
        OR params #>> '{sound,version}' IS DISTINCT FROM CAST(:version AS text))
"""
#: One entry per cut length, written once: a second cut of the same length keeps the first.
_RECORD_FILE = """
UPDATE image_assets
   SET params = jsonb_set(
         params, '{sound,files}',
         COALESCE(params #> '{sound,files}', '{}'::jsonb)
           || jsonb_build_object(CAST(:label AS text), CAST(:entry AS jsonb)))
 WHERE id = :id
   AND jsonb_typeof(params->'sound') = 'object'
   AND params #> ARRAY['sound', 'files', CAST(:label AS text)] IS NULL
"""


class DbSoundRecords:
    """`params["sound"]` through the tenant door (RLS scopes every write)."""

    def record_measure(self, tenant_id: UUID, asset_id: UUID, sound: Mapping[str, Any]) -> bool:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            done = session.execute(
                text(_RECORD_MEASURE),
                {
                    "id": asset_id,
                    "sound": json.dumps(dict(sound)),
                    "version": str(sound.get("version") or ""),
                },
            )
            return bool(done.rowcount)

    def record_file(
        self, tenant_id: UUID, asset_id: UUID, label: str, entry: Mapping[str, Any]
    ) -> bool:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            done = session.execute(
                text(_RECORD_FILE),
                {"id": asset_id, "label": label, "entry": json.dumps(dict(entry))},
            )
            return bool(done.rowcount)


def _default_gate() -> Objects:
    from qualify_api.creative.owner_uploads import default_gate  # noqa: PLC0415

    return default_gate()


# -- measuring ---------------------------------------------------------------------------


def _is_piece_video(tenant_id: UUID, file: PieceFile) -> bool:
    """A piece video this module can read: a video, in this business's `t/` folder."""
    from qualify_api.creative.media import owned_by  # noqa: PLC0415

    return (
        file.media_type == "video"
        and file.object_key.startswith(f"t/{tenant_id}/")
        and owned_by(tenant_id, file.object_key)
    )


def _download(gate: Objects, tenant_id: UUID, key: str, folder: Path) -> tuple[Path, str]:
    """`key` streamed to a file in `folder`, and the sha256 of its bytes."""
    path = folder / f"source{Path(key).suffix.lower() or '.mp4'}"
    digest = hashlib.sha256()
    with gate.open_object(tenant_id, key) as stream, path.open("wb") as out:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            out.write(chunk)
    return path, digest.hexdigest()


class _ReadFailed(Exception):
    """The video could not be read or measured NOW (R2 down or slow, a 5xx, the disk):
    nothing is cached, a later call tries again."""


class _Unreadable(Exception):
    """PyAV read the downloaded bytes and could not make sense of them: cached once as
    `problem: "unreadable"`."""


def _problem_measure(problem: str) -> dict[str, Any]:
    """What is cached in `params["sound"]` for a video that could not be measured for
    good (`SOUND_PROBLEMS`): no sound to offer, and when it was checked. Replaced only by
    a measure of another `PIECE_SOUND_VERSION`."""
    return {
        "version": PIECE_SOUND_VERSION,
        "has_audio": False,
        "problem": problem,
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def _measure_file(path: Path, sha: str) -> dict[str, Any]:
    """What is cached in `params["sound"]` for a video read to `path`. Bytes PyAV cannot
    decode (`av.error.InvalidDataError`) raise `_Unreadable` (cached with its problem,
    never as a plain «no sound»); anything else that fails here (PyAV missing, memory,
    the disk, any other PyAV error) raises `_ReadFailed`."""
    try:
        import av  # noqa: PLC0415
        from qualify_creative.video.sound import probe_sound  # noqa: PLC0415
    except Exception as exc:  # an environment problem, never the video's
        logger.warning("piece_sound.reader_missing error_type=%s", type(exc).__name__)
        raise _ReadFailed from exc

    try:
        has_audio, seconds = probe_sound(path)
    except av.error.InvalidDataError as exc:
        # only FFmpeg's AVERROR_INVALIDDATA speaks of the bytes: every other PyAV error
        # (ENOMEM, EIO, a demuxer missing from this build, a timeout) is passing
        logger.info("piece_sound.unreadable error_type=%s", type(exc).__name__)
        raise _Unreadable from exc
    except Exception as exc:
        logger.warning("piece_sound.probe_failed error_type=%s", type(exc).__name__)
        raise _ReadFailed from exc
    return {
        "version": PIECE_SOUND_VERSION,
        "has_audio": has_audio,
        "duration_s": round(seconds, 2),
        "sha16": sha[:16],
        "files": {},
    }


def _sound_of(file: PieceFile) -> dict[str, Any] | None:
    """The cached measure, when it is this module's."""
    sound = file.sound
    if not sound or sound.get("version") != PIECE_SOUND_VERSION:
        return None
    return sound


def _problem_of(sound: Mapping[str, Any] | None) -> str | None:
    """The cached `SOUND_PROBLEMS` entry of a measure, else None."""
    problem = (sound or {}).get("problem")
    return problem if problem in SOUND_PROBLEMS else None


def piece_sound_files(
    tenant_id: UUID,
    brand_id: UUID,
    *,
    measure: int = MEASURE_PER_CALL,
    files: Any | None = None,
    gate: Objects | None = None,
    records: SoundRecords | None = None,
) -> list[PieceSound]:
    """The brand's piece videos (newest first, as `DbPieceFiles.files`), each with its
    sound. Up to `measure` videos not measured yet are read from R2 and measured now —
    the rest stay `None` until a later call. A video gone from R2 (without its piece
    being purged) or that PyAV cannot decode is cached once with its `problem` and never
    read again; one that cannot be read NOW (R2 down, a timeout) stays `None` and still
    spends one of the `measure`. Blocking: never on the screen's event loop."""
    files = files or DbPieceFiles()
    rows = [
        f
        for f in files.files(tenant_id=tenant_id, brand_id=brand_id)
        if _is_piece_video(tenant_id, f)
    ]
    out: list[PieceSound] = []
    budget = max(0, measure)
    for file in rows:
        sound = _sound_of(file)
        if sound is None and budget > 0 and file.asset_id is not None:
            budget -= 1
            gate = gate or _default_gate()
            records = records or DbSoundRecords()
            try:
                with tempfile.TemporaryDirectory(prefix="piece-sound-") as tmp:
                    sound, _ = _measure_now(
                        tenant_id, file, gate=gate, records=records, folder=Path(tmp)
                    )
            except _ReadFailed:
                sound = None  # tried again on a later call
        out.append(
            PieceSound(
                file=file,
                has_audio=None if sound is None else bool(sound.get("has_audio")),
                duration_s=None if sound is None else float(sound.get("duration_s") or 0.0),
                problem=_problem_of(sound),
            )
        )
    return out


def _measure_now(
    tenant_id: UUID,
    file: PieceFile,
    *,
    gate: Objects,
    records: SoundRecords,
    folder: Path,
) -> tuple[dict[str, Any], Path | None]:
    """Read one video into `folder`, measure it and cache the measure: the measure and
    the downloaded file. A video R2 has no object for (`ObjectNotFound`: the store's own
    «no such key», never a 5xx or a timeout) or whose bytes PyAV cannot decode is cached
    with its `problem` and comes back with no file; `_ReadFailed` when it could not be
    read NOW (nothing cached, a later call tries again). A failed cache write is logged:
    the measure is still used, and written by a later call."""
    from qualify_shared.objects.gate import ObjectNotFound  # noqa: PLC0415

    path: Path | None
    try:
        path, sha = _download(gate, tenant_id, file.object_key, folder)
    except ObjectNotFound:
        logger.info("piece_sound.source_missing")
        sound, path = _problem_measure("missing"), None
    except Exception as exc:  # R2 down: the next call measures it
        logger.warning("piece_sound.measure_failed error_type=%s", type(exc).__name__)
        raise _ReadFailed from exc
    else:
        try:
            sound = _measure_file(path, sha)
        except _Unreadable:
            sound, path = _problem_measure("unreadable"), None
    if file.asset_id is not None:
        try:
            if not records.record_measure(tenant_id, file.asset_id, sound):
                logger.info("piece_sound.measure_already_recorded")
        except Exception as exc:  # noqa: BLE001 — the cache only; the measure stands
            logger.warning("piece_sound.measure_not_recorded error_type=%s", type(exc).__name__)
    return sound, path


# -- the reference -------------------------------------------------------------------------


def _upload(gate: Objects, tenant_id: UUID, key: str, path: Path, content_type: str) -> None:
    """Store `path` under the write-once `key`: a refused PUT whose key now exists (a
    racing call stored it, the bucket refused the overwrite) is a success; a passing
    failure is tried again; anything else raises."""
    for attempt in range(1, _UPLOAD_ATTEMPTS + 1):
        try:
            with path.open("rb") as source:
                gate.put_media(tenant_id, key, source, content_type)
            return
        except Exception as exc:
            if gate.has_object(tenant_id, key):
                return  # the race lost: the same cut is already there
            if attempt == _UPLOAD_ATTEMPTS:
                raise
            logger.warning(
                "piece_sound.upload_retry attempt=%d error_type=%s", attempt, type(exc).__name__
            )
            time.sleep(_UPLOAD_WAIT_S * attempt)


def piece_sound_reference(
    tenant_id: UUID,
    brand_id: UUID,
    video_key: str,
    *,
    model: str | None = None,
    start_s: float = 0.0,
    end_s: float | None = None,
    row: int = 0,
    max_seconds: float | None = None,
    files: Any | None = None,
    gate: Objects | None = None,
    records: SoundRecords | None = None,
) -> PieceSoundResult:
    """The sound of the brand's piece video `video_key` as a reference audio for `model`
    (the active video model by default), placed at `[start_s, end_s)` of the Clip on
    track line `row` (`end_s` None: as long as the seconds used). `max_seconds`: what
    is still free under the AI part (the model's total less its other audios,
    `audio_seconds_left`) — the cut is at most that, and under the model's minimum it is
    refused (`no_room`). Raises `PieceSoundRefused` with the owner's words. Blocking (it
    may download and encode): never on the screen's event loop."""
    files = files or DbPieceFiles()
    file = files.file(tenant_id=tenant_id, brand_id=brand_id, object_key=video_key)
    if file is None or not _is_piece_video(tenant_id, file):
        raise PieceSoundRefused("unavailable", refusal_text("unavailable", model))
    limits = sound_limits(model)
    cap = limits["max_s"] if max_seconds is None else min(limits["max_s"], max_seconds)
    if cap < limits["min_s"]:
        raise PieceSoundRefused("no_room", refusal_text("no_room", model))
    records = records or DbSoundRecords()
    sound = _sound_of(file)
    if sound is not None:
        _usable(sound, limits, model)  # measured before: refused without touching R2
    gate = gate or _default_gate()
    with tempfile.TemporaryDirectory(prefix="piece-sound-") as tmp:
        folder = Path(tmp)
        source: Path | None = None
        if sound is None:
            try:
                measured = _measure_now(tenant_id, file, gate=gate, records=records, folder=folder)
            except _ReadFailed as exc:
                raise PieceSoundRefused("failed", refusal_text("failed", model)) from exc
            sound, source = measured
            _usable(sound, limits, model)
        duration = float(sound["duration_s"])
        used = used_seconds(duration, cap)
        label = sound_seconds_label(used)
        try:
            key = _existing_key(gate, tenant_id, sound, label)
        except Exception as exc:
            logger.warning("piece_sound.head_failed error_type=%s", type(exc).__name__)
            raise PieceSoundRefused("failed", refusal_text("failed", model)) from exc
        if key is None:
            key = _cut(
                gate,
                tenant_id,
                file,
                sound,
                used,
                folder=folder,
                source=source,
                model=model,
                min_seconds=limits["min_s"],
            )
        entry = {
            "key": key,
            "source_key": file.object_key,
            "sha16": sound["sha16"],
            "start_s": 0.0,
            "seconds": used,
            "format": Path(key).suffix.lstrip("."),
            "version": PIECE_SOUND_VERSION,
        }
        if file.asset_id is not None:
            try:
                records.record_file(tenant_id, file.asset_id, label, entry)
            except Exception as exc:  # noqa: BLE001 — the file is stored; the key says it
                logger.warning("piece_sound.file_not_recorded error_type=%s", type(exc).__name__)
    reference = ClipReference(
        kind="audio",
        key=key,
        start_s=start_s,
        end_s=end_s if end_s is not None else start_s + used,
        row=row,
        origin="piece",
        source_id=str(file.draft_id),
    )
    return PieceSoundResult(
        reference=reference,
        used_seconds=used,
        source_seconds=duration,
        trimmed=duration > cap + _TRIM_SLACK_S,
    )


def _usable(sound: Mapping[str, Any], limits: Mapping[str, float], model: str | None) -> bool:
    """Raise when the measured sound cannot be a reference: a video gone from R2 or that
    could not be decoded (cached: refused without downloading it again), none, or under
    the minimum."""
    problem = _problem_of(sound)
    if problem == "missing":
        raise PieceSoundRefused("unavailable", refusal_text("unavailable", model))
    if problem == "unreadable":
        raise PieceSoundRefused("unreadable", refusal_text("unreadable", model))
    if not sound.get("has_audio"):
        raise PieceSoundRefused("no_sound", refusal_text("no_sound", model))
    if float(sound.get("duration_s") or 0.0) < limits["min_s"]:
        raise PieceSoundRefused("too_short", refusal_text("too_short", model))
    return True


def _existing_key(
    gate: Objects, tenant_id: UUID, sound: Mapping[str, Any], label: str
) -> str | None:
    """A cut of this length already recorded and still in R2, else None."""
    entry = (sound.get("files") or {}).get(label)
    key = entry.get("key") if isinstance(entry, dict) else None
    if isinstance(key, str) and gate.has_object(tenant_id, key):
        return key
    return None


def _cut(
    gate: Objects,
    tenant_id: UUID,
    file: PieceFile,
    sound: Mapping[str, Any],
    used: float,
    *,
    folder: Path,
    source: Path | None,
    model: str | None,
    min_seconds: float,
) -> str:
    """Cut `used` seconds of `file`'s sound and store it once; its key."""
    from qualify_creative.video.sound import extract_audio, mp3_encoder  # noqa: PLC0415

    suffix = ".mp3" if mp3_encoder() is not None else ".wav"
    key = piece_sound_key(tenant_id, file.draft_id, str(sound["sha16"]), used, suffix)
    try:
        if gate.has_object(tenant_id, key):
            return key  # stored before, by this call's twin: never overwritten
        if source is None:
            source, sha = _download(gate, tenant_id, file.object_key, folder)
            if sha[:16] != sound["sha16"]:
                # the bytes changed under the same key (never expected on `t/`)
                logger.warning("piece_sound.sha_mismatch")
                raise PieceSoundRefused("unavailable", refusal_text("unavailable", model))
        cut, content_type = extract_audio(
            source, folder, "sound", seconds=used, min_seconds=min_seconds
        )
        _upload(gate, tenant_id, key, Path(cut), content_type)
    except PieceSoundRefused:
        raise
    except Exception as exc:
        logger.warning("piece_sound.cut_failed error_type=%s", type(exc).__name__)
        raise PieceSoundRefused("failed", refusal_text("failed", model)) from exc
    return key


__all__ = [
    "MEASURE_PER_CALL",
    "PIECE_SOUND_TEXTS",
    "PIECE_SOUND_VERSION",
    "REFUSAL_CODES",
    "SOUND_PROBLEMS",
    "TRIMMED_NOTICE",
    "UNCHECKED_TEXTS",
    "DbSoundRecords",
    "PieceSound",
    "PieceSoundRefused",
    "PieceSoundResult",
    "audio_seconds_left",
    "piece_sound_files",
    "piece_sound_reference",
    "refusal_text",
    "sound_limits",
    "trimmed_notice",
]
