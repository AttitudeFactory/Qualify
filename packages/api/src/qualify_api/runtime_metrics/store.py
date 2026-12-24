"""Redis layout: one hash per service and UTC hour, one field per minute, metric and process.

The process instance in the field name keeps the old and the new container of a deploy from
overwriting each other within the same minute. Only numbers are stored.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from qualify_api.redis_env import redis_url
from qualify_api.runtime_metrics.histogram import Snapshot

SERVICES = ("api", "reflex")
METRICS = ("pool_wait", "loop_lag")
TTL_SECONDS = 14 * 24 * 3600


def new_client():  # noqa: ANN201 — redis.Redis
    import redis  # noqa: PLC0415 — lazy, like planner.heartbeat

    return redis.Redis.from_url(
        redis_url(), decode_responses=True, socket_timeout=2, socket_connect_timeout=2
    )


def hour_key(service: str, at: datetime) -> str:
    return f"qualify:runtime:{service}:{at.astimezone(UTC):%Y%m%d%H}"


def write_minute(
    client,  # noqa: ANN001 — redis.Redis
    service: str,
    started: datetime,
    instance: str,
    snapshots: Mapping[str, Snapshot],
) -> None:
    """Store the metrics that have samples under the minute `started` falls in."""
    minute = started.astimezone(UTC).minute
    fields = {
        f"{minute:02d}:{metric}:{instance}": snapshot.to_json()
        for metric, snapshot in snapshots.items()
        if snapshot
    }
    if not fields:
        return
    key = hour_key(service, started)
    pipe = client.pipeline()
    pipe.hset(key, mapping=fields)
    pipe.expire(key, TTL_SECONDS)
    pipe.execute()


def read_range(
    client,  # noqa: ANN001 — redis.Redis
    service: str,
    start: datetime,
    end: datetime,
) -> tuple[dict[str, tuple[Snapshot, int]], int]:
    """Per metric, the merged histogram of the minutes in [start, end) and how many of
    those minutes have data; and how many damaged fields were skipped. Read only."""
    hours: list[datetime] = []
    hour = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    while hour < end:
        hours.append(hour)
        hour += timedelta(hours=1)
    pipe = client.pipeline()
    for hour in hours:
        pipe.hgetall(hour_key(service, hour))
    merged = {metric: Snapshot() for metric in METRICS}
    minutes: dict[str, set[datetime]] = {metric: set() for metric in METRICS}
    damaged = 0
    for hour, fields in zip(hours, pipe.execute(), strict=True):
        for name, raw in fields.items():
            try:
                minute, metric, _instance = name.split(":")
                number = int(minute)
                if metric not in merged or not 0 <= number < 60:
                    raise ValueError("unexpected field name")
                at = hour + timedelta(minutes=number)
                if not start <= at < end:
                    continue
                snapshot = Snapshot.from_json(raw)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                damaged += 1
                continue
            merged[metric] = merged[metric].merge(snapshot)
            minutes[metric].add(at)
    read = {metric: (merged[metric], len(minutes[metric])) for metric in METRICS}
    return read, damaged
