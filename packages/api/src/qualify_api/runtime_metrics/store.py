"""Redis layout: one hash per service and UTC hour, one field per minute, metric and process.
Reflex events (m-25398459) have their own hash, with the event name in the metric's place.

The process instance in the field name keeps the old and the new container of a deploy from
overwriting each other within the same minute. Only numbers and event names are stored.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from qualify_api.redis_env import redis_url
from qualify_api.runtime_metrics.events import EventStats
from qualify_api.runtime_metrics.histogram import Snapshot

#: The two with an event loop to watch; every process records its connections.
SERVICES = ("api", "reflex")
METRICS = ("pool_wait", "loop_lag")
#: `QUALIFY_PROCESS_NAME` of each always-on Python service (`deploy/docker-compose.prod.yml`).
PROCESSES = (
    *SERVICES,
    "ads-reads-worker",
    "calendar-worker",
    "connection-purge-worker",
    "conversations-worker",
    "creative-worker",
    "media-worker",
    "reels-worker",
    "webhook-worker",
    "whatsapp-worker",
)
DB_WAIT = "db_wait"  # a histogram, like METRICS
DB_CONNECTIONS = "db_conns"
TTL_SECONDS = 14 * 24 * 3600


@dataclass(frozen=True)
class Connections:
    """The most Postgres connections open, and in use, at one moment of a minute."""

    open: int = 0
    in_use: int = 0

    def __bool__(self) -> bool:
        return bool(self.open or self.in_use)

    def __add__(self, other: Connections) -> Connections:
        return Connections(self.open + other.open, self.in_use + other.in_use)

    def to_json(self) -> str:
        return json.dumps([self.open, self.in_use], separators=(",", ":"))

    @classmethod
    def from_json(cls, raw: str) -> Connections:
        opened, in_use = json.loads(raw)
        return cls(int(opened), int(in_use))


@dataclass(frozen=True)
class Reading:
    """What one service stored in a range."""

    metrics: dict[str, tuple[Snapshot, int]]
    """Per histogram, the samples merged and how many minutes have any."""
    connections: dict[datetime, Connections]
    """Per minute, added up over the process instances alive in it."""
    damaged: int
    """Unreadable fields, skipped."""


@dataclass(frozen=True)
class EventReading:
    """Reflex events merged over a range."""

    events: dict[str, EventStats]
    damaged: int


def new_client():  # noqa: ANN201 — redis.Redis
    import redis  # noqa: PLC0415 — lazy, like planner.heartbeat

    return redis.Redis.from_url(
        redis_url(), decode_responses=True, socket_timeout=2, socket_connect_timeout=2
    )


def hour_key(service: str, at: datetime) -> str:
    return f"qualify:runtime:{service}:{at.astimezone(UTC):%Y%m%d%H}"


def events_key(service: str, at: datetime) -> str:
    return f"qualify:runtime-events:{service}:{at.astimezone(UTC):%Y%m%d%H}"


def write_events(
    client,  # noqa: ANN001 — redis.Redis
    service: str,
    started: datetime,
    instance: str,
    events: Mapping[str, EventStats],
) -> None:
    minute = started.astimezone(UTC).minute
    fields = {f"{minute:02d}:{name}:{instance}": stats.to_json() for name, stats in events.items()}
    _write(client, events_key(service, started), fields)


def write_minute(
    client,  # noqa: ANN001 — redis.Redis
    service: str,
    started: datetime,
    instance: str,
    snapshots: Mapping[str, Snapshot | Connections],
) -> None:
    """Store the metrics that have something to say under the minute `started` falls in."""
    minute = started.astimezone(UTC).minute
    fields = {
        f"{minute:02d}:{metric}:{instance}": snapshot.to_json()
        for metric, snapshot in snapshots.items()
        if snapshot
    }
    _write(client, hour_key(service, started), fields)


def _write(client, key: str, fields: dict[str, str]) -> None:  # noqa: ANN001 — redis.Redis
    if not fields:
        return
    pipe = client.pipeline()
    pipe.hset(key, mapping=fields)
    pipe.expire(key, TTL_SECONDS)
    pipe.execute()


def read_range(
    client,  # noqa: ANN001 — redis.Redis
    service: str,
    start: datetime,
    end: datetime,
) -> Reading:
    """The minutes in [start, end). Read only."""
    merged = {metric: Snapshot() for metric in (*METRICS, DB_WAIT)}
    minutes: dict[str, set[datetime]] = {metric: set() for metric in merged}
    connections: dict[datetime, Connections] = {}
    damaged = 0
    for hour, fields in _read_hours(client, lambda at: hour_key(service, at), _hours(start, end)):
        for name, raw in fields.items():
            try:
                minute, metric, _instance = name.split(":")
                number = int(minute)
                if (metric not in merged and metric != DB_CONNECTIONS) or not 0 <= number < 60:
                    raise ValueError("unexpected field name")
                at = hour + timedelta(minutes=number)
                if not start <= at < end:
                    continue
                if metric == DB_CONNECTIONS:
                    # Two instances at once (a deploy) both hold connections: they add up.
                    held = Connections.from_json(raw)
                    connections[at] = connections.get(at, Connections()) + held
                    continue
                snapshot = Snapshot.from_json(raw)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                damaged += 1
                continue
            merged[metric] = merged[metric].merge(snapshot)
            minutes[metric].add(at)
    read = {metric: (merged[metric], len(minutes[metric])) for metric in merged}
    return Reading(read, connections, damaged)


def read_events(
    client,  # noqa: ANN001 — redis.Redis
    service: str,
    start: datetime,
    end: datetime,
) -> EventReading:
    """The minutes in [start, end). Read only.

    One hour per round trip, merged as it arrives: memory follows the events, not the range
    (14 busy days held at once would not fit next to what `api` already uses)."""
    merged: dict[str, EventStats] = {}
    damaged = 0
    for hour in _hours(start, end):
        ((_, fields),) = _read_hours(client, lambda at: events_key(service, at), [hour])
        for name, raw in fields.items():
            try:
                minute, event, _instance = name.split(":")
                number = int(minute)
                if not 0 <= number < 60:
                    raise ValueError("unexpected field name")
                if not start <= hour + timedelta(minutes=number) < end:
                    continue
                stats = EventStats.from_json(raw)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                damaged += 1
                continue
            merged[event] = merged[event].merge(stats) if event in merged else stats
    return EventReading(merged, damaged)


def _hours(start: datetime, end: datetime) -> Iterator[datetime]:
    """Every hour that [start, end) touches."""
    hour = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    while hour < end:
        yield hour
        hour += timedelta(hours=1)


def _read_hours(
    client,  # noqa: ANN001 — redis.Redis
    key: Callable[[datetime], str],
    hours: Iterable[datetime],
) -> list[tuple[datetime, dict[str, str]]]:
    """Those hours with the fields of their hashes, in one round trip."""
    asked = list(hours)
    pipe = client.pipeline()
    for hour in asked:
        pipe.hgetall(key(hour))
    return list(zip(asked, pipe.execute(), strict=True))
