"""m-25143472: the R2 key of a sound cut out of a piece's video for «Mostrar a la IA», and
what that key says about it. Pure: no I/O, no database — `video_pipeline.ai_parts` reads
an audio's seconds from it without touching the file.

`t/{tenant}/generated/{draft_id}/sound-{sha16}-{N}s.{mp3|wav}`:

- under the piece's own folder, so the purge that empties a piece (`PURGEABLE_ROOTS`)
  takes its sounds too, and `owned_by` / `parse_tenant_key` already accept it;
- `sha16`: the first 16 hex digits of the SOURCE video's sha256 — another video (a piece
  made again) is another key;
- `N`: the seconds of sound the file holds, from second 0 — a whole number or one decimal
  («15», «10.6»). The same video cut for another model's limit is another key, so a key
  is written once and never overwritten (the production bucket refuses it on `t/`).
"""

from __future__ import annotations

import math
import re
from uuid import UUID

#: The file name of a piece's sound: `sound-{sha16}-{N}s.{ext}`.
_NAME = re.compile(r"sound-(?P<sha>[0-9a-f]{16})-(?P<seconds>\d{1,3}(?:\.\d)?)s\.(?:mp3|wav)")
_KEY = re.compile(
    r"t/[0-9a-f-]{36}/generated/[0-9a-f-]{36}/" + _NAME.pattern,
)
#: The extensions a sound may be cut to (`sound.extract_audio`).
SOUND_SUFFIXES = (".mp3", ".wav")


def sound_seconds_label(seconds: float) -> str:
    """`N` of the key: whole seconds as «15», else one decimal as «10.6»."""
    tenths = round(seconds * 10)
    return str(tenths // 10) if tenths % 10 == 0 else f"{tenths // 10}.{tenths % 10}"


def used_seconds(source_seconds: float, most: float) -> float:
    """How many seconds of a sound of `source_seconds` a model taking at most `most` per
    audio uses: all of it up to the cap, rounded DOWN to a tenth so the file never holds
    more than its source or the cap."""
    return math.floor(min(source_seconds, most) * 10 + 1e-6) / 10


def piece_sound_key(
    tenant_id: UUID, draft_id: UUID, sha16: str, seconds: float, suffix: str
) -> str:
    """The key of `seconds` of sound of the video whose bytes hash to `sha16`, in the
    piece `draft_id`'s folder."""
    if not re.fullmatch(r"[0-9a-f]{16}", sha16):
        raise ValueError("sha16 is 16 lowercase hex digits")
    if suffix not in SOUND_SUFFIXES:
        raise ValueError(f"a piece's sound is one of {SOUND_SUFFIXES}")
    return (
        f"t/{tenant_id}/generated/{draft_id}/sound-{sha16}-{sound_seconds_label(seconds)}s{suffix}"
    )


def piece_sound_seconds(key: str | None) -> float | None:
    """The seconds a piece's sound key says its file holds, or None when `key` is not one
    (an owner's own audio, any other file)."""
    if not key:
        return None
    found = _KEY.fullmatch(key)
    return float(found.group("seconds")) if found else None


def piece_sound_provenance(key: str | None) -> dict[str, object] | None:
    """What a piece's sound key records of where it came from — the same fields as its
    `params["sound"]["files"][N]` entry but the source video's key: the piece, the sha
    of the video's bytes, `start_s` 0 and the seconds. None for any other key."""
    if not key:
        return None
    found = _KEY.fullmatch(key)
    if not found:
        return None
    return {
        "key": key,
        "piece": key.split("/")[3],
        "sha16": found.group("sha"),
        "start_s": 0.0,
        "seconds": float(found.group("seconds")),
    }


__all__ = [
    "SOUND_SUFFIXES",
    "piece_sound_key",
    "piece_sound_provenance",
    "piece_sound_seconds",
    "sound_seconds_label",
    "used_seconds",
]
