"""Fixed-bucket histograms of durations, small enough to keep one per minute."""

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
    """The non-empty buckets of a period (bucket index -> samples) and the largest sample."""

    counts: dict[int, int] = field(default_factory=dict)
    max_ms: float = 0.0

    @property
    def count(self) -> int:
        return sum(self.counts.values())

    def __bool__(self) -> bool:
        return bool(self.counts)

    @staticmethod
    def bound(index: int) -> float:
        return BOUNDS_MS[index] if index < len(BOUNDS_MS) else math.inf

    def merge(self, other: Snapshot) -> Snapshot:
        counts = dict(self.counts)
        for index, number in other.counts.items():
            counts[index] = counts.get(index, 0) + number
        return Snapshot(counts, max(self.max_ms, other.max_ms))

    def percentile(self, percent: float) -> float | None:
        """Upper bound (ms) of the bucket holding that percentile; `inf` in the overflow,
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
    def from_json(cls, raw: str) -> Snapshot:
        data = json.loads(raw)
        return cls({int(k): int(v) for k, v in data["b"].items()}, float(data["m"]))


class Histogram:
    """Thread-safe collector; `drain` hands over the period and starts a new one."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[int, int] = {}
        self._max_ms = 0.0

    def record(self, seconds: float) -> None:
        ms = seconds * 1000
        index = bisect_left(BOUNDS_MS, ms)
        with self._lock:
            self._counts[index] = self._counts.get(index, 0) + 1
            if ms > self._max_ms:
                self._max_ms = ms

    def drain(self) -> Snapshot:
        with self._lock:
            snapshot = Snapshot(self._counts, round(self._max_ms, 2))
            self._counts, self._max_ms = {}, 0.0
        return snapshot
