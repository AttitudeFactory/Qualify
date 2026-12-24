"""Read-only team command: `just runtime-metrics` (m-25398455)."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from qualify_api.runtime_metrics.histogram import Snapshot
from qualify_api.runtime_metrics.store import (
    METRICS,
    SERVICES,
    TTL_SECONDS,
    new_client,
    read_range,
)

_LABELS = {"pool_wait": "espera del pool", "loop_lag": "retraso del loop"}
_OVERFLOW = ">60 s"
_RETENTION = timedelta(seconds=TTL_SECONDS)


def _now() -> datetime:
    return datetime.now(UTC)


def parse_range(start: str | None, end: str | None, now: datetime) -> tuple[datetime, datetime]:
    """[start, end) in UTC, on whole minutes. A value without offset is UTC; a bare date as
    `end` includes that day. Default: the last 24 hours."""

    def parse(text: str) -> datetime:
        try:
            value = datetime.fromisoformat(text)
            return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        except (ValueError, OverflowError):
            raise _invalid_date(text) from None

    last = parse(end) if end else now.astimezone(UTC)
    if end and len(end) == 10:
        try:
            last += timedelta(days=1)
        except OverflowError:
            raise _invalid_date(end) from None
    if start:
        first = parse(start)
    else:  # counted from now when `end` is ahead of it
        try:
            first = min(last, now.astimezone(UTC)) - timedelta(hours=24)
        except OverflowError:
            raise _invalid_date(end or "") from None
    first = first.replace(second=0, microsecond=0)
    if last.second or last.microsecond:
        last = last.replace(second=0, microsecond=0) + timedelta(minutes=1)
    if first >= last:
        raise ValueError("--from debe ser anterior a --to")
    return first, last


def _invalid_date(text: str) -> ValueError:
    return ValueError(
        f'Fecha no válida: "{text}". Usa 2026-12-24 o 2026-12-24T15:00 (UTC si no indicas zona).'
    )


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
    if report["retention_clamped"]:
        lines.append(f"Solo se guardan {_RETENTION.days} días: se muestra desde {report['from']}.")
    lines.append("servicio / medida / muestras / p50 / p95 / p99 / máximo / minutos con datos")
    for service, metrics in report["services"].items():
        for metric, row in metrics.items():
            lines.append(
                f"{service} / {_LABELS[metric]} / {row['count']} / {ms(row['p50_ms'])} / "
                f"{ms(row['p95_ms'])} / {ms(row['p99_ms'])} / {ms(row['max_ms'])} / "
                f"{row['minutes_with_data']}/{row['minutes_in_range']}"
            )
    lines.append(
        "Los percentiles son el límite superior del tramo donde cae la muestra; "
        "el máximo es exacto, por eso puede ser menor."
    )
    if not any(row["count"] for metrics in report["services"].values() for row in metrics.values()):
        lines.append(
            f"Sin datos en ese rango. Se guardan {_RETENTION.days} días y solo si "
            "QUALIFY_RUNTIME_METRICS está encendida en el servicio."
        )
    if damaged := report["damaged"]:
        lines.append(
            "Se omitió 1 dato dañado." if damaged == 1 else f"Se omitieron {damaged} datos dañados."
        )
    return "\n".join(lines)


class _SpanishHelp(argparse.HelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None) -> None:  # noqa: ANN001
        super().add_usage(usage, actions, groups, "uso: " if prefix is None else prefix)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m qualify_api.runtime_metrics.cli",
        description=(
            "Muestra la espera del pool de hilos y el retraso del event loop de api y reflex. "
            "Solo lee. Las horas son UTC. Sin --from ni --to muestra las últimas 24 horas."
        ),
        add_help=False,
        formatter_class=_SpanishHelp,
    )
    options = parser.add_argument_group("opciones")
    options.add_argument("-h", "--help", action="help", help="muestra esta ayuda y termina")
    options.add_argument(
        "--from",
        dest="start",
        metavar="FECHA",
        help="inicio: fecha (2026-12-24) o fecha y hora (2026-12-24T15:00), UTC si no indicas "
        f"zona. Por defecto, 24 horas antes del final. Solo se guardan {_RETENTION.days} días",
    )
    options.add_argument(
        "--to",
        dest="end",
        metavar="FECHA",
        help="final, por defecto ahora: con solo fecha incluye ese día completo; "
        "con hora excluye ese minuto",
    )
    options.add_argument(
        "--service",
        choices=SERVICES,
        metavar="SERVICIO",
        help=f"solo un servicio ({' o '.join(SERVICES)}); por defecto, los dos",
    )
    options.add_argument("--json", action="store_true", help="salida en JSON en vez de tabla")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    now = _now()
    try:
        start, end = parse_range(args.start, args.end, now)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    oldest = (now - _RETENTION).replace(second=0, microsecond=0)
    clamped = start < oldest
    if clamped:
        start, end = oldest, max(end, oldest)
    # Nothing is stored ahead of now, and each hour in the range costs one Redis read.
    end = max(start, min(end, now.replace(second=0, microsecond=0) + timedelta(minutes=1)))
    total = int((end - start) // timedelta(minutes=1))
    try:
        client = new_client()
        read = {
            service: read_range(client, service, start, end)
            for service in ([args.service] if args.service else SERVICES)
        }
    except Exception as error:  # noqa: BLE001 — a message, not a traceback with the URL
        print(
            f"No se pudieron leer las medidas ({type(error).__name__}). Revisa que Redis esté "
            "arriba y que QUALIFY_REDIS_URL sea correcta.",
            file=sys.stderr,
        )
        return 1
    report = {
        "timezone": "UTC",
        "from": f"{start:%Y-%m-%d %H:%M}",
        "to": f"{end:%Y-%m-%d %H:%M}",
        "retention_clamped": clamped,
        "damaged": sum(damaged for _metrics, damaged in read.values()),
        "services": {
            service: {metric: _entry(*metrics[metric], total) for metric in METRICS}
            for service, (metrics, _damaged) in read.items()
        },
    }
    print(json.dumps(report) if args.json else render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
