"""Read-only team command: `just runtime-metrics` (m-25398455)."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from qualify_api.runtime_metrics.histogram import Snapshot
from qualify_api.runtime_metrics.store import METRICS, SERVICES, new_client, read_range

_LABELS = {"pool_wait": "espera del pool", "loop_lag": "retraso del loop"}
_OVERFLOW = ">60 s"


def parse_range(start: str | None, end: str | None, now: datetime) -> tuple[datetime, datetime]:
    """[start, end) in UTC, on whole minutes. A value without offset is UTC; a bare date as
    `end` includes that day. Default: the last 24 hours."""

    def parse(text: str) -> datetime:
        value = datetime.fromisoformat(text)
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    last = parse(end) if end else now.astimezone(UTC)
    if end and len(end) == 10:
        last += timedelta(days=1)
    first = parse(start) if start else last - timedelta(hours=24)
    first = first.replace(second=0, microsecond=0)
    if last.second or last.microsecond:
        last = last.replace(second=0, microsecond=0) + timedelta(minutes=1)
    if first >= last:
        raise ValueError("--from debe ser anterior a --to")
    return first, last


def _value(ms: float | None) -> float | str | None:
    return _OVERFLOW if ms is not None and math.isinf(ms) else ms


def _entry(snapshot: Snapshot, minutes: int, minutes_in_range: int) -> dict:
    return {
        "count": snapshot.count,
        **{f"p{p}_ms": _value(snapshot.percentile(p)) for p in (50, 95, 99)},
        "max_ms": snapshot.max_ms if snapshot else None,
        "minutes_with_data": minutes,
        "minutes_in_range": minutes_in_range,
    }


def render(report: dict) -> str:
    def ms(value: float | str | None) -> str:
        if value is None:
            return "—"
        return value if isinstance(value, str) else f"{value:g} ms"

    lines = [f"Hilos y event loop, {report['from']} a {report['to']} (UTC)"]
    lines.append("servicio / medida / muestras / p50 / p95 / p99 / máximo / minutos con datos")
    for service, metrics in report["services"].items():
        for metric, row in metrics.items():
            lines.append(
                f"{service} / {_LABELS[metric]} / {row['count']} / {ms(row['p50_ms'])} / "
                f"{ms(row['p95_ms'])} / {ms(row['p99_ms'])} / {ms(row['max_ms'])} / "
                f"{row['minutes_with_data']}/{row['minutes_in_range']}"
            )
    lines.append("Los percentiles son el límite superior del tramo donde cae la muestra.")
    if not any(row["count"] for metrics in report["services"].values() for row in metrics.values()):
        lines.append("Sin datos en ese rango.")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="start", help="ISO date or datetime, UTC by default")
    parser.add_argument("--to", dest="end", help="ISO date (inclusive) or datetime (exclusive)")
    parser.add_argument("--service", choices=SERVICES)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        start, end = parse_range(args.start, args.end, datetime.now(UTC))
    except ValueError as error:
        parser.error(str(error))
    total = int((end - start) // timedelta(minutes=1))
    try:
        client = new_client()
        read = {
            service: read_range(client, service, start, end)
            for service in ([args.service] if args.service else SERVICES)
        }
    except Exception as error:  # noqa: BLE001 — a message, not a traceback with the URL
        print(f"Redis no responde ({type(error).__name__}).", file=sys.stderr)
        return 1
    report = {
        "timezone": "UTC",
        "from": f"{start:%Y-%m-%d %H:%M}",
        "to": f"{end:%Y-%m-%d %H:%M}",
        "services": {
            service: {metric: _entry(*metrics[metric], total) for metric in METRICS}
            for service, metrics in read.items()
        },
    }
    print(json.dumps(report) if args.json else render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
