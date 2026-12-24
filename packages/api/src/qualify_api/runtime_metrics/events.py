"""Time and bytes sent per Reflex event (m-25398459). No Reflex here:
`Qualify/event_metrics.py` feeds it and the reflex `Flusher` drains it once a minute.

Only the event's name (class and handler) and numbers. The names are those of the app's
registered handlers, so the collector stays bounded even if nobody drains it.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass

from qualify_api.runtime_metrics.histogram import Histogram, Snapshot

_RATIO = 1.1
_TOP = 20 * 1024 * 1024


def _byte_bounds() -> tuple[float, ...]:
    """0 (sent nothing), then 100 B growing 10 % a step, so a percentile is within 10 %."""
    bounds = [0.0, 100.0]
    while bounds[-1] < _TOP:
        bounds.append(100.0 * _RATIO ** (len(bounds) - 1))
    return tuple(bounds)


BYTE_BOUNDS = _byte_bounds()


@dataclass(frozen=True)
class EventStats:
    """One event over a period."""

    duration: Snapshot
    sent: Snapshot
    """Bytes."""
    background: bool

    def merge(self, other: EventStats) -> EventStats:
        return EventStats(
            self.duration.merge(other.duration),
            self.sent.merge(other.sent),
            self.background or other.background,
        )

    def to_json(self) -> str:
        return json.dumps(
            {
                "d": json.loads(self.duration.to_json()),
                "s": json.loads(self.sent.to_json()),
                "bg": int(self.background),
            },
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, raw: str) -> EventStats:
        data = json.loads(raw)
        return cls(
            Snapshot.from_json(json.dumps(data["d"])),
            Snapshot.from_json(json.dumps(data["s"]), BYTE_BOUNDS),
            bool(data["bg"]),
        )


class Collector:
    """Thread-safe; `drain` hands over the period and starts a new one."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, tuple[Histogram, Histogram, bool]] = {}

    def record(self, event: str, seconds: float, sent_bytes: int, background: bool) -> None:
        with self._lock:
            entry = self._events.get(event)
            if entry is None:
                entry = (Histogram(), Histogram(BYTE_BOUNDS), background)
                self._events[event] = entry
            entry[0].record(seconds)
            entry[1].add(sent_bytes)

    def drain(self) -> dict[str, EventStats]:
        with self._lock:
            taken, self._events = self._events, {}
        return {
            event: EventStats(duration.drain(), sent.drain(), background)
            for event, (duration, sent, background) in taken.items()
        }


#: This process's.
_collector = Collector()
record = _collector.record
drain = _collector.drain
