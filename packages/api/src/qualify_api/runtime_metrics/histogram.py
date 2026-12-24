"""Fixed-bucket histograms, small enough to keep one per minute.

Durations (in ms) by default; `bounds` gives another scale, such as bytes."""

from __future__ import annotations

import json
import math
import threading
from bisect import bisect_left
from dataclasses import dataclass, field

# Upper bounds in milliseconds; one more bucket, past the last bound, takes the overflow.
# Changing them changes what the stored indexes mean: stored data lives up to 14 days.
BOUNDS_MS: tuple[float, ...] = (
    0.5, 1, 2, 3, 5, 7, 10, 20, 30, 50, 70, 100, 150, 200, 300, 500, 700,
    1_000, 2_000, 3_000, 5_000, 10_000, 20_000, 30_000, 60_000,
)  # fmt: skip


@dataclass(frozen=True)
class Snapshot:
    """The non-empty buckets of a period (bucket index -> samples) and the largest sample.

    `bounds` is not stored: whoever reads says which scale it wrote. `max_ms` and the
    percentiles are in the unit of the bounds."""

    counts: dict[int, int] = field(default_factory=dict)
    max_ms: float = 0.0
    bounds: tuple[float, ...] = field(default=BOUNDS_MS, compare=False, repr=False)

    @property
    def count(self) -> int:
        return sum(self.counts.values())

    def __bool__(self) -> bool:
        return bool(self.counts)

    def bound(self, index: int) -> float:
        return self.bounds[index] if index < len(self.bounds) else math.inf

    def merge(self, other: Snapshot) -> Snapshot:
        counts = dict(self.counts)
        for index, number in other.counts.items():
            counts[index] = counts.get(index, 0) + number
        return Snapshot(counts, max(self.max_ms, other.max_ms), self.bounds)

    def percentile(self, percent: float) -> float | None:
        """Upper bound of the bucket holding that percentile; `inf` in the overflow,
        None without samples."""
        rank = math.ceil(self.count * percent / 100)
        seen = 0
        for index in sorted(self.counts):
            seen += self.counts[index]
            if seen >= rank:
                return self.bound(index)
        return None

    def to_json(self) -> str:
        return json.dumps(
            {"b": self.counts, "n": self.count, "m": round(self.max_ms, 2)},
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, raw: str, bounds: tuple[float, ...] = BOUNDS_MS) -> Snapshot:
        data = json.loads(raw)
        counts = {int(k): int(v) for k, v in data["b"].items()}
        return cls(counts, float(data["m"]), bounds)


class Histogram:
    """Thread-safe collector; `drain` hands over the period and starts a new one."""

    def __init__(self, bounds: tuple[float, ...] = BOUNDS_MS) -> None:
        self._bounds = bounds
        self._lock = threading.Lock()
        self._counts: dict[int, int] = {}
        self._max_ms = 0.0

    def record(self, seconds: float) -> None:
        self.add(seconds * 1000)

    def add(self, value: float) -> None:
        """A sample in the unit of the bounds."""
        index = bisect_left(self._bounds, value)
        with self._lock:
            self._counts[index] = self._counts.get(index, 0) + 1
            if value > self._max_ms:
                self._max_ms = value

    def drain(self) -> Snapshot:
        with self._lock:
            snapshot = Snapshot(self._counts, round(self._max_ms, 2), self._bounds)
            self._counts, self._max_ms = {}, 0.0
        return snapshot
