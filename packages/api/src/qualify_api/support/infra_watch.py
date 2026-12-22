"""Infrastructure watchdog (m-25377742): tells the team when Postgres, Redis or the disk fail.

Hosted by the production calendar-worker (`planner.worker --all-tenants`) on its OWN daemon
thread, so a hung or failing tick, chore or sidecar never delays it. Every minute it probes,
each probe isolated and bounded in time:

- Postgres: `SELECT 1` (`ping_database`). Down when 3 of the last 5 probes failed (a crash
  loop answers intermittently).
- Redis: `INFO persistence`. "Cannot save" at once when the last background save failed;
  down with the same window as Postgres.
- Disk: free space of `/` (in the container, the host root filesystem). Low under
  `QUALIFY_DISK_ALERT_FREE_GB` (8 GB: a deploy needs about 7.5), critical under 2 GB, and
  "cannot be measured" with the same window.

Nothing flaps: every condition clears only after 5 clean checks in a row, and a disk
threshold only once the free space is 1 GB above it. Low and critical disk are ONE incident
with two levels: going back and forth repeats nothing before 4 h, and a single «Resuelto»
closes it when the disk is fine again.

One message when a condition starts, again every 4 h while it lasts, one when it clears. The
latches live in this process's memory: they must work with Postgres down and Redis refusing
writes. A restart of the worker may therefore repeat an alert. A message counts as sent only
when the channel accepted it, so a failed delivery is retried the next minute.

Destination: `support.webhook.production_channel` (devops bot, else support channel). Logs
carry exception types only — messages may hold DSNs or URLs.

Not covered: the whole server down or the calendar-worker itself dead.
"""

from __future__ import annotations

import logging
import math
import os
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from typing import Any

import redis
from qualify_shared.db.session import ping_database

from qualify_api.config import redis_url
from qualify_api.support.webhook import production_channel

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 60
REPEAT_SECONDS = 4 * 60 * 60
PROBE_TIMEOUT_SECONDS = 10.0
REDIS_SOCKET_TIMEOUT_SECONDS = 5
WINDOW = 5
WINDOW_FAILURES = 3
DISK_ALERT_ENV = "QUALIFY_DISK_ALERT_FREE_GB"
DEFAULT_DISK_ALERT_FREE_GB = 8.0
DISK_CRITICAL_FREE_GB = 2.0
#: A disk condition clears only this far above its threshold.
DISK_RECOVERY_MARGIN_GB = 1.0
_GB = 1024**3
#: Last line of every message: the deploy bot may filter by the keyword `Deploy`.
_SIGNATURE = "Infraestructura · Deploy de Qualify"
_REDIS_EFFECT = (
    "fallan las publicaciones en Instagram y Facebook, la conexión de cuentas y la "
    "descarga de las piezas."
)


class _Probe:
    """Runs one probe on a throwaway daemon thread and gives up after `timeout`. A probe
    still hung from an earlier minute counts as failed and no second thread is started."""

    def __init__(self, name: str, run: Callable[[], object], timeout: float) -> None:
        self.name = name
        self._run = run
        self._timeout = timeout
        self._thread: threading.Thread | None = None

    def __call__(self) -> tuple[bool, Any]:
        """(True, value), or (False, None) when it raised or did not answer in time."""
        if self._thread is not None and self._thread.is_alive():
            return self._failed("Timeout")
        outcome: list[tuple[bool, Any]] = []

        def target() -> None:
            try:
                outcome.append((True, self._run()))
            except Exception as exc:  # noqa: BLE001 — any failure is the finding
                outcome.append((False, type(exc).__name__))

        try:
            self._thread = threading.Thread(target=target, daemon=True, name=f"probe-{self.name}")
            self._thread.start()
            self._thread.join(self._timeout)
        except RuntimeError as exc:  # no thread could be started
            return self._failed(type(exc).__name__)
        if not outcome:
            return self._failed("Timeout")
        ok, value = outcome[0]
        return (True, value) if ok else self._failed(value)

    def _failed(self, reason: str) -> tuple[bool, None]:
        logger.warning("infra.watch.probe_failed probe=%s reason=%s", self.name, reason)
        return False, None


class _Latch:
    """On as soon as a check is bad; off only after `WINDOW` clean checks in a row. A check
    that is neither (inside the margin, or unknown) restarts the count."""

    def __init__(self) -> None:
        self.on = False
        self.since = 0.0
        self._clean = 0

    def update(self, *, bad: bool, clean: bool, now: float) -> bool:
        self._clean = self._clean + 1 if clean else 0
        if bad and not self.on:
            self.on, self.since = True, now
        elif self._clean >= WINDOW:
            self.on = False
        return self.on

    @property
    def failing(self) -> bool:
        """On, and the latest check was not a clean one."""
        return self.on and not self._clean

    def unknown(self) -> None:
        self._clean = 0


class _Window:
    """A probe that may fail now and then: bad at `WINDOW_FAILURES` of the last `WINDOW`."""

    def __init__(self) -> None:
        self._failed: deque[bool] = deque(maxlen=WINDOW)
        self.latch = _Latch()
        self.failures = 0

    def add(self, ok: bool, *, now: float) -> bool:
        self._failed.append(not ok)
        self.failures = sum(self._failed)
        bad = not ok and self.failures >= WINDOW_FAILURES
        return self.latch.update(bad=bad, clean=ok, now=now)

    def detail(self) -> str:
        return f"falló {self.failures} de las últimas {WINDOW} revisiones, una por minuto"


def _message(title: str, body: str, *commands: str) -> str:
    """Plain text for a phone: what happened first, one command per line."""
    lines = [title, body]
    if commands:
        lines += ["Revisar:", *commands]
    return "\n".join([*lines, _SIGNATURE])


def _duration(seconds: float) -> str:
    hours = int(seconds // 3600)
    if not hours:
        return "unos minutos"
    return "más de 1 hora" if hours == 1 else f"más de {hours} horas"


class InfraWatch:
    def __init__(
        self,
        *,
        ping_database: Callable[[], object],
        redis_persistence: Callable[[], Mapping[str, Any]],
        disk_free_bytes: Callable[[], int],
        send: Callable[[str], bool],
        clock: Callable[[], float] = time.monotonic,
        disk_alert_free_gb: float = DEFAULT_DISK_ALERT_FREE_GB,
        timeout: float = PROBE_TIMEOUT_SECONDS,
    ) -> None:
        self._database = _Probe("postgres", ping_database, timeout)
        self._redis = _Probe("redis", redis_persistence, timeout)
        self._disk = _Probe("disk", disk_free_bytes, timeout)
        self._database_window = _Window()
        self._redis_window = _Window()
        self._disk_window = _Window()
        self._redis_save = _Latch()
        self._disk_low = _Latch()
        self._disk_critical = _Latch()
        self._send = send
        self._clock = clock
        self._disk_alert_free_gb = disk_alert_free_gb
        #: Condition -> when its alert was last accepted by the channel.
        self._sent: dict[str, float] = {}

    def check(self) -> None:
        for step in (self._check_database, self._check_redis, self._check_disk):
            try:
                step()
            except Exception as exc:  # noqa: BLE001 — one step never stops the others
                logger.error("infra.watch.check_failed reason=%s", type(exc).__name__)

    def _check_database(self) -> None:
        ok, _ = self._database()
        now = self._clock()
        window = self._database_window
        if window.add(ok, now=now):
            self._alert(
                "database_down",
                window.latch,
                _message(
                    "URGENTE: la base de datos no responde",
                    f"No responde desde hace {_duration(now - window.latch.since)} "
                    f"({window.detail()}). La app y las publicaciones programadas pueden "
                    "estar caídas.",
                    "just deploy-status qualify-prod",
                    "just deploy-logs qualify-prod postgres",
                    "ssh qualify-prod df -h /",
                ),
            )
        else:
            self._recover(
                ("database_down",),
                _message(
                    "Resuelto: la base de datos volvió a responder",
                    f"Respondió en las últimas {WINDOW} revisiones.",
                ),
            )

    def _check_redis(self) -> None:
        ok, info = self._redis()
        now = self._clock()
        window = self._redis_window
        if window.add(ok, now=now):
            self._alert(
                "redis_down",
                window.latch,
                _message(
                    "URGENTE: Redis no responde",
                    f"No responde desde hace {_duration(now - window.latch.since)} "
                    f"({window.detail()}). Mientras siga así {_REDIS_EFFECT}",
                    "just deploy-status qualify-prod",
                    "just deploy-logs qualify-prod redis",
                ),
            )
        else:
            self._recover(
                ("redis_down",),
                _message(
                    "Resuelto: Redis volvió a responder",
                    f"Respondió en las últimas {WINDOW} revisiones.",
                ),
            )
        if not ok:
            self._redis_save.unknown()  # neither alert nor declare the save recovered
            return
        failed = info.get("rdb_last_bgsave_status") != "ok"
        if self._redis_save.update(bad=failed, clean=not failed, now=now):
            self._alert(
                "redis_cannot_save",
                self._redis_save,
                _message(
                    "URGENTE: Redis no puede guardar en el disco",
                    f"Falló un guardado y Redis está rechazando los cambios: {_REDIS_EFFECT}",
                    "just deploy-logs qualify-prod redis",
                    "ssh qualify-prod df -h /",
                ),
            )
        else:
            self._recover(
                ("redis_cannot_save",),
                _message(
                    "Resuelto: Redis volvió a guardar en el disco",
                    f"El guardado salió bien en las últimas {WINDOW} revisiones.",
                ),
            )

    def _check_disk(self) -> None:
        ok, free = self._disk()
        now = self._clock()
        window = self._disk_window
        if window.add(ok, now=now):
            self._alert(
                "disk_unreadable",
                window.latch,
                _message(
                    "Aviso: no se puede medir el disco del servidor",
                    f"No se puede medir desde hace {_duration(now - window.latch.since)} "
                    f"({window.detail()}). Mientras tanto no habrá avisos de disco lleno.",
                    "just deploy-logs qualify-prod calendar-worker",
                    "ssh qualify-prod df -h /",
                ),
            )
        else:
            self._recover(
                ("disk_unreadable",),
                _message(
                    "Resuelto: el disco del servidor se puede volver a medir",
                    f"Se midió en las últimas {WINDOW} revisiones.",
                ),
            )
        if not ok:
            self._disk_low.unknown()
            self._disk_critical.unknown()
            return
        gb = free / _GB
        critical = self._disk_level(self._disk_critical, gb, DISK_CRITICAL_FREE_GB, now)
        low = self._disk_level(self._disk_low, gb, self._disk_alert_free_gb, now)
        commands = ("ssh qualify-prod df -h /", "ssh qualify-prod docker system df")
        if critical:
            self._alert(
                "disk_critical",
                self._disk_critical,
                _message(
                    "URGENTE: el disco del servidor está casi lleno",
                    f"Quedan {gb:.1f} GB libres. La base de datos y Redis pueden dejar de "
                    "funcionar. Hay que liberar espacio ya.",
                    *commands,
                ),
            )
        elif low:
            self._alert(
                "disk_low",
                self._disk_low,
                _message(
                    "Aviso: queda poco disco en el servidor",
                    f"Quedan {gb:.1f} GB libres (avisa por debajo de "
                    f"{self._disk_alert_free_gb:g} GB). El próximo despliegue puede no caber "
                    "y, si sigue bajando, la base de datos puede dejar de funcionar.",
                    *commands,
                ),
            )
        else:
            self._recover(
                ("disk_critical", "disk_low"),
                _message(
                    "Resuelto: el disco del servidor vuelve a tener espacio",
                    f"Quedan {gb:.1f} GB libres.",
                ),
            )

    @staticmethod
    def _disk_level(latch: _Latch, gb: float, threshold: float, now: float) -> bool:
        return latch.update(
            bad=gb < threshold, clean=gb >= threshold + DISK_RECOVERY_MARGIN_GB, now=now
        )

    def _alert(self, condition: str, latch: _Latch, message: str) -> None:
        if not latch.failing:
            return  # a latch waiting to clear: no reminder or retry about a past problem
        logger.warning("infra.watch.active condition=%s %s", condition, message.partition("\n")[0])
        now = self._clock()
        sent_at = self._sent.get(condition)
        if (sent_at is None or now - sent_at >= REPEAT_SECONDS) and self._deliver(message):
            self._sent[condition] = now

    def _recover(self, conditions: tuple[str, ...], message: str) -> None:
        """One message for the conditions that were announced, none if none was."""
        announced = [c for c in conditions if c in self._sent]
        if announced and self._deliver(message):
            for condition in announced:
                del self._sent[condition]

    def _deliver(self, message: str) -> bool:
        try:
            return self._send(message)
        except Exception as exc:  # noqa: BLE001 — retried next minute
            logger.error("infra.watch.send_failed reason=%s", type(exc).__name__)
            return False


def disk_alert_free_gb(environ: Mapping[str, str] = os.environ) -> float:
    raw = environ.get(DISK_ALERT_ENV, "").strip()
    if not raw:
        return DEFAULT_DISK_ALERT_FREE_GB
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if math.isfinite(value) and value > 0:
        return value
    logger.warning("infra.watch.bad_threshold %s is not a positive number", DISK_ALERT_ENV)
    return DEFAULT_DISK_ALERT_FREE_GB


def _redis_persistence() -> Mapping[str, Any]:
    client = redis.Redis.from_url(
        redis_url(),
        decode_responses=True,
        socket_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
        socket_connect_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
    )
    try:
        return client.info("persistence")
    finally:
        client.close()


def production_watch(environ: Mapping[str, str] = os.environ) -> InfraWatch:
    channel = production_channel(environ)
    if channel is None:
        logger.warning(
            "infra.watch.no_channel set QUALIFY_DEVOPS_WEBHOOK_URL (or "
            "QUALIFY_SUPPORT_WEBHOOK_URL): infrastructure problems are only logged"
        )
    return InfraWatch(
        ping_database=ping_database,
        redis_persistence=_redis_persistence,
        disk_free_bytes=lambda: shutil.disk_usage("/").free,
        send=channel.send if channel is not None else lambda _message: False,
        disk_alert_free_gb=disk_alert_free_gb(environ),
    )


def run_watch(
    watch: InfraWatch, stop: threading.Event, *, interval: float = INTERVAL_SECONDS
) -> None:
    while not stop.is_set():
        watch.check()
        stop.wait(interval)


def start_infra_watch() -> threading.Thread:
    """Starts the minute loop on a daemon thread; it ends with the process."""
    thread = threading.Thread(
        target=run_watch,
        args=(production_watch(), threading.Event()),
        daemon=True,
        name="infra-watch",
    )
    thread.start()
    logger.info("infra.watch.started interval=%ss", INTERVAL_SECONDS)
    return thread
