"""Read-only team command: `just runtime-metrics` (m-25398455, m-25398458, m-25398459)."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta

from qualify_api.runtime_metrics.events import BYTE_BOUNDS, EventStats
from qualify_api.runtime_metrics.histogram import BOUNDS_MS, Snapshot
from qualify_api.runtime_metrics.store import (
    DB_WAIT,
    METRICS,
    PROCESSES,
    SERVICES,
    TTL_SECONDS,
    Connections,
    Reading,
    new_client,
    read_events,
    read_range,
)

_LABELS = {"pool_wait": "espera de un hilo", "loop_lag": "retraso del loop"}
_OVERFLOW = ">60 s"
#: Postgres admits 100 by default; from here on, no process gets more threads (m-25398447).
CONNECTIONS_ALARM = 70
_RETENTION = timedelta(seconds=TTL_SECONDS)


#: Only the Reflex backend runs events.
EVENTS_SERVICE = "reflex"
DEFAULT_LIMIT = 20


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


def _connections_entry(reading: Reading, minutes_in_range: int) -> dict:
    held = reading.connections
    waits = _entry(*reading.metrics[DB_WAIT], minutes_in_range)
    return {
        "max_open": max((minute.open for minute in held.values()), default=None),
        "max_in_use": max((minute.in_use for minute in held.values()), default=None),
        "wait": {name: waits[name] for name in ("count", "p50_ms", "p95_ms", "p99_ms", "max_ms")},
        "minutes_with_data": len(held),
        "minutes_in_range": minutes_in_range,
    }


def _peak_total(readings: Mapping[str, Reading]) -> dict | None:
    """The minute with the most open connections, adding up every process's own maximum.

    Those maxima need not coincide within the minute: an upper bound for what was recorded."""
    totals: dict[datetime, Connections] = {}
    for reading in readings.values():
        for at, held in reading.connections.items():
            totals[at] = totals.get(at, Connections()) + held
    if not totals:
        return None
    at = max(sorted(totals), key=lambda minute: totals[minute].open)
    opened = totals[at].open
    by_service = {
        service: reading.connections[at].open
        for service, reading in readings.items()
        if at in reading.connections and reading.connections[at].open
    }
    return {
        "open": opened,
        "at": f"{at:%Y-%m-%d %H:%M}",
        "alarm": opened >= CONNECTIONS_ALARM,
        "by_service": dict(sorted(by_service.items(), key=lambda item: -item[1])),
    }


def _render_connections(report: dict, ms: Callable[[float | str | None], str]) -> list[str]:
    def number(value: int | None) -> str:
        return "—" if value is None else str(value)

    lines = [
        "Conexiones a Postgres por proceso",
        "proceso / máximo abiertas / máximo en uso / pedidos de conexión / espera p50 / "
        "espera p95 / espera p99 / espera máxima / minutos con datos",
    ]
    services = report["connections"]["services"]
    silent = [
        service
        for service, row in services.items()
        if not (row["minutes_with_data"] or row["wait"]["count"])
    ]
    if len(silent) == len(services):
        silent = []  # nothing to set apart: the rows stay, with the "no data" message
    for service, row in services.items():
        if service in silent:
            continue
        wait = row["wait"]
        lines.append(
            f"{service} / {number(row['max_open'])} / {number(row['max_in_use'])} / "
            f"{wait['count']} / {ms(wait['p50_ms'])} / {ms(wait['p95_ms'])} / "
            f"{ms(wait['p99_ms'])} / {ms(wait['max_ms'])} / "
            f"{row['minutes_with_data']}/{row['minutes_in_range']}"
        )
    if silent:
        lines.append(
            f"Sin datos de conexiones: {', '.join(silent)}. No abrieron ninguna, están "
            "detenidos o no miden."
        )
    if peak := report["connections"].get("peak_total"):
        held = ", ".join(f"{service} {opened}" for service, opened in peak["by_service"].items())
        lines += [
            f"Máximo entre todos los procesos: {peak['open']} abiertas ({peak['at']}).",
            *([f"En ese minuto: {held}."] if held else []),
            "Es aproximado: suma el máximo de cada proceso en ese minuto (juntos pudieron ser "
            "menos) y no cuenta migrate, respaldos ni psql.",
        ]
        if peak["alarm"]:
            lines.append(
                f"Atención: llegó a {CONNECTIONS_ALARM} o más y Postgres admite 100 por defecto. "
                "No des más hilos a ningún proceso. Si a esa hora hubo un deploy, puede ser "
                "pasajero: cuentan el contenedor viejo y el nuevo. Si no, mira quién las tiene: "
                "docs/despliegue-hetzner.md §7.7."
            )
    return lines


def render(report: dict) -> str:
    def ms(value: float | str | None) -> str:
        if value is None:
            return "—"
        return value if isinstance(value, str) else f"{value:g} ms"

    threads, processes = report["services"], report["connections"]["services"]
    title = "Hilos, event loop y conexiones" if threads else "Conexiones"
    lines = [f"{title}, {report['from']} a {report['to']} (UTC)"]
    if report["retention_clamped"]:
        lines.append(f"Solo se guardan {_RETENTION.days} días: se muestra desde {report['from']}.")
    if threads:
        lines.append("servicio / medida / muestras / p50 / p95 / p99 / máximo / minutos con datos")
    for service, metrics in threads.items():
        for metric, row in metrics.items():
            lines.append(
                f"{service} / {_LABELS[metric]} / {row['count']} / {ms(row['p50_ms'])} / "
                f"{ms(row['p95_ms'])} / {ms(row['p99_ms'])} / {ms(row['max_ms'])} / "
                f"{row['minutes_with_data']}/{row['minutes_in_range']}"
            )
    lines += _render_connections(report, ms)
    lines.append(
        "Los percentiles son el límite superior del tramo donde cae la muestra; "
        "el máximo es exacto, por eso puede ser menor. "
        f"{BOUNDS_MS[0]:g} ms es el tramo más bajo: incluye los que no esperaron."
    )
    if not any(
        row["count"] for metrics in threads.values() for row in metrics.values()
    ) and not any(row["minutes_with_data"] or row["wait"]["count"] for row in processes.values()):
        lines.append(
            f"Sin datos en ese rango. Se guardan {_RETENTION.days} días y solo si "
            "QUALIFY_RUNTIME_METRICS está encendida en el servicio."
        )
    if damaged := report["damaged"]:
        lines.append(
            "Se omitió 1 dato dañado." if damaged == 1 else f"Se omitieron {damaged} datos dañados."
        )
    return "\n".join(lines)


def _event_rows(events: Mapping[str, EventStats], sort: str, limit: int) -> list[dict]:
    """The `limit` events with the highest p95 of `sort` (duration or bytes)."""

    def rank(name: str) -> tuple[float, int, str]:
        stats = events[name]
        snapshot = stats.sent if sort == "bytes" else stats.duration
        return (-(snapshot.percentile(95) or 0), -stats.duration.count, name)

    def sent(value: float | None) -> int | str | None:
        if value is None:
            return None
        return f">{_size(BYTE_BOUNDS[-1])}" if math.isinf(value) else round(value)

    return [
        {
            "event": name,
            "background": events[name].background,
            "count": events[name].duration.count,
            "duration_p50_ms": _value(events[name].duration.percentile(50)),
            "duration_p95_ms": _value(events[name].duration.percentile(95)),
            "sent_p50_bytes": sent(events[name].sent.percentile(50)),
            "sent_p95_bytes": sent(events[name].sent.percentile(95)),
        }
        for name in sorted(events, key=rank)[:limit]
    ]


def _size(value: float | str | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    if value < 1024:
        return f"{value:.0f} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB"
    return f"{value / (1024 * 1024):.1f} MB"


_EVENTS_FOOTER = (
    "Los percentiles son el límite superior del tramo donde cae la muestra, no el valor exacto.",
    "La duración es la del servidor, sin la red ni lo que tarda el navegador en dibujar. Cuenta "
    "desde que le llega el turno al evento: incluye la espera por el estado de la pestaña (por "
    "ejemplo, si lo tiene uno en segundo plano), no el tiempo en cola detrás de otro evento "
    "normal de la misma pestaña ni el guardado en disco, que va después. Un evento lento puede "
    "hacer esperar a los siguientes sin que se note en las cifras de ellos.",
    "Los bytes son antes de comprimir. Una subida de archivos puede salir con 0 B porque "
    "responde por otra vía. Los de segundo plano pueden durar mucho a propósito.",
)


def _events_heading(report: dict) -> str:
    shown, total = len(report["events"]), report["events_total"]
    order = "bytes enviados" if report["sort"] == "bytes" else "duración"
    if shown < total:
        which = "El evento" if shown == 1 else f"Los {shown} eventos"
        return f"{which} con mayor p95 de {order}, de {total}. Para ver más: --limit {total}."
    if total == 1:
        return "1 evento."
    return f"{total} eventos, de mayor a menor p95 de {order}."


def render_events(report: dict) -> str:
    def ms(value: float | str | None) -> str:
        if value is None:
            return "—"
        return value if isinstance(value, str) else f"{value:g} ms"

    lines = [f"Eventos de la pantalla, {report['from']} a {report['to']} (UTC)"]
    if report["retention_clamped"]:
        lines.append(f"Solo se guardan {_RETENTION.days} días: se muestra desde {report['from']}.")
    if rows := report["events"]:
        lines.append(_events_heading(report))
        lines.append("evento / veces / duración p50 / duración p95 / enviado p50 / enviado p95")
        for row in rows:
            mark = " (en segundo plano)" if row["background"] else ""
            lines.append(
                f"{row['event']}{mark} / {row['count']} / {ms(row['duration_p50_ms'])} / "
                f"{ms(row['duration_p95_ms'])} / {_size(row['sent_p50_bytes'])} / "
                f"{_size(row['sent_p95_bytes'])}"
            )
        lines += _EVENTS_FOOTER
    else:
        lines.append(
            "Sin datos de eventos en ese rango. Puede que nadie usara la app, que "
            "QUALIFY_RUNTIME_METRICS esté apagada en reflex o que una actualización de Reflex "
            "impida medir: busca «event metrics» en `dc logs reflex`. "
            f"Se guardan {_RETENTION.days} días."
        )
    if damaged := report["damaged"]:
        lines.append(
            "Se omitió 1 dato dañado." if damaged == 1 else f"Se omitieron {damaged} datos dañados."
        )
    if report["events"]:
        lines.append("Cómo leerlo: docs/despliegue-hetzner.md §7.7.")
    return "\n".join(lines)


class _SpanishHelp(argparse.HelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None) -> None:  # noqa: ANN001
        super().add_usage(usage, actions, groups, "uso: " if prefix is None else prefix)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m qualify_api.runtime_metrics.cli",
        description=(
            "Muestra la espera de un hilo y el retraso del event loop de api y reflex, y "
            "las conexiones a Postgres de cada proceso. Con --events, la duración y los "
            "bytes enviados por cada evento de la pantalla. "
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
        choices=PROCESSES,
        metavar="SERVICIO",
        help=f"solo un servicio ({', '.join(PROCESSES)}); por defecto, todos",
    )
    options.add_argument("--json", action="store_true", help="salida en JSON en vez de tabla")
    options.add_argument(
        "--events",
        action="store_true",
        help="duración y bytes enviados por evento, en vez de hilos y conexiones",
    )
    options.add_argument(
        "--sort",
        metavar="ORDEN",
        help="con --events: ordena por p95 de duration (por defecto) o de bytes",
    )
    options.add_argument(
        "--limit",
        metavar="N",
        help=f"con --events: cuántos eventos muestra (por defecto {DEFAULT_LIMIT})",
    )
    return parser


def _options_problem(args: argparse.Namespace) -> str | None:
    if not args.events:
        if args.sort is not None or args.limit is not None:
            return "--sort y --limit solo valen con --events. Añade --events o quítalos."
        return None
    if args.service not in (None, EVENTS_SERVICE):
        return (
            f"Los eventos solo se miden en {EVENTS_SERVICE}. "
            f"Quita --service o usa --service {EVENTS_SERVICE}."
        )
    if args.sort not in (None, "duration", "bytes"):
        return "--sort debe ser duration (duración) o bytes."
    if args.limit is not None and _positive(args.limit) is None:
        return "--limit debe ser un número entero, 1 o más."
    return None


def _positive(text: str) -> int | None:
    try:
        value = int(text)
    except ValueError:
        return None
    return value if value >= 1 else None


def _read_failed(error: Exception) -> int:
    print(
        f"No se pudieron leer las medidas ({type(error).__name__}). Revisa que Redis esté "
        "arriba y que QUALIFY_REDIS_URL sea correcta.",
        file=sys.stderr,
    )
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if problem := _options_problem(args):
        print(problem, file=sys.stderr)
        return 2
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
    if args.events:
        try:
            reading = read_events(new_client(), EVENTS_SERVICE, start, end)
        except Exception as error:  # noqa: BLE001 — a message, not a traceback with the URL
            return _read_failed(error)
        sort = args.sort or "duration"
        report = {
            "timezone": "UTC",
            "from": f"{start:%Y-%m-%d %H:%M}",
            "to": f"{end:%Y-%m-%d %H:%M}",
            "retention_clamped": clamped,
            "damaged": reading.damaged,
            "sort": sort,
            "events_total": len(reading.events),
            "events": _event_rows(
                reading.events, sort, _positive(args.limit or "") or DEFAULT_LIMIT
            ),
        }
        print(json.dumps(report) if args.json else render_events(report))
        return 0
    try:
        client = new_client()
        read = {
            service: read_range(client, service, start, end)
            for service in ([args.service] if args.service else PROCESSES)
        }
    except Exception as error:  # noqa: BLE001 — a message, not a traceback with the URL
        return _read_failed(error)
    report = {
        "timezone": "UTC",
        "from": f"{start:%Y-%m-%d %H:%M}",
        "to": f"{end:%Y-%m-%d %H:%M}",
        "retention_clamped": clamped,
        "damaged": sum(reading.damaged for reading in read.values()),
        "services": {
            service: {metric: _entry(*reading.metrics[metric], total) for metric in METRICS}
            for service, reading in read.items()
            if service in SERVICES
        },
        "connections": {
            "services": {
                service: _connections_entry(reading, total) for service, reading in read.items()
            },
            # A total of one process would only repeat its row.
            **({} if args.service else {"peak_total": _peak_total(read)}),
        },
    }
    print(json.dumps(report) if args.json else render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
