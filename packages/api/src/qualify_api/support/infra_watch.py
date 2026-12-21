"""Infrastructure watchdog (m-25377742): tells the team when Postgres, Redis or the disk fail.

Hosted by the production calendar-worker (`planner.worker --all-tenants`) on its OWN daemon
thread, so a hung or failing tick, chore or sidecar never delays it. Every minute it probes,
each probe isolated and bounded in time:

- Postgres: `SELECT 1`. Down when 3 of the last 5 probes failed (a crash loop answers
  intermittently); back only after 5 in a row succeed, so the alert does not flap.
- Redis: `INFO persistence`. "Cannot save" when the last background save failed; down with
  the same window as Postgres.
- Disk: free space of `/` (in the container, the host root filesystem). Low under
  `QUALIFY_DISK_ALERT_FREE_GB` (8 GB: a deploy needs about 7.5), critical under 2 GB.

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
import os
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from typing import Any

import redis
from qualify_shared.db.admin import admin_session
from sqlalchemy import text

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
_GB = 1024**3
_PREFIX = "Infraestructura de Qualify\n"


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


class _Window:
    """Down at `WINDOW_FAILURES` of the last `WINDOW`; up again when none of them failed."""

    def __init__(self) -> None:
        self._failed: deque[bool] = deque(maxlen=WINDOW)
        self.down = False

    def add(self, ok: bool) -> int:
        self._failed.append(not ok)
        failures = sum(self._failed)
        if failures >= WINDOW_FAILURES:
            self.down = True
        elif not failures:
            self.down = False
        return failures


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
        failures = self._database_window.add(ok)
        self._settle(
            "database_down",
            f"Postgres (la base de datos) no responde bien (revisiones fallidas: {failures} de "
            f"las últimas {WINDOW}). La app y las publicaciones programadas pueden estar "
            "caídas. Revisar: `just deploy-status qualify-prod`, "
            "`just deploy-logs qualify-prod postgres` y el espacio en disco."
            if self._database_window.down
            else None,
            f"Postgres volvió a responder: {WINDOW} revisiones seguidas correctas.",
        )

    def _check_redis(self) -> None:
        ok, info = self._redis()
        failures = self._redis_window.add(ok)
        self._settle(
            "redis_down",
            f"Redis no responde bien (revisiones fallidas: {failures} de las últimas {WINDOW}). "
            "Revisar: `just deploy-status qualify-prod` y "
            "`just deploy-logs qualify-prod redis`."
            if self._redis_window.down
            else None,
            f"Redis volvió a responder: {WINDOW} revisiones seguidas correctas.",
        )
        if not ok:
            return  # unknown: neither alert nor declare the save recovered
        self._settle(
            "redis_cannot_save",
            "Redis no puede guardar en disco (el último guardado falló) y puede estar "
            "rechazando escrituras. Revisar: `just deploy-logs qualify-prod redis` y el "
            "espacio en disco."
            if info.get("rdb_last_bgsave_status") != "ok"
            else None,
            "Redis volvió a guardar en disco correctamente.",
        )

    def _check_disk(self) -> None:
        ok, free = self._disk()
        if not ok:
            return
        gb = free / _GB
        critical = gb < DISK_CRITICAL_FREE_GB
        self._settle(
            "disk_critical",
            f"El disco del servidor está casi lleno: quedan {gb:.1f} GB libres. Postgres y "
            "Redis pueden dejar de funcionar. Liberar espacio ya: revisar en el servidor "
            "`df -h /` y `docker system df`."
            if critical
            else None,
            f"El disco del servidor salió del nivel crítico: quedan {gb:.1f} GB libres.",
        )
        if critical:
            return  # the critical message already says it; no second one for "low"
        self._settle(
            "disk_low",
            f"Queda poco espacio en el disco del servidor: {gb:.1f} GB libres (mínimo "
            f"{self._disk_alert_free_gb:g} GB). El próximo deploy puede no caber. Revisar en "
            "el servidor `df -h /` y `docker system df`."
            if gb < self._disk_alert_free_gb
            else None,
            f"El disco del servidor volvió a tener espacio suficiente: {gb:.1f} GB libres.",
        )

    def _settle(self, condition: str, alert: str | None, recovery: str) -> None:
        """`alert` is the message while the condition holds, None once it does not."""
        sent_at = self._sent.get(condition)
        if alert is None:
            if sent_at is not None and self._deliver(recovery):
                del self._sent[condition]
            return
        logger.warning("infra.watch.active condition=%s %s", condition, alert)
        now = self._clock()
        if (sent_at is None or now - sent_at >= REPEAT_SECONDS) and self._deliver(alert):
            self._sent[condition] = now

    def _deliver(self, message: str) -> bool:
        try:
            return self._send(_PREFIX + message)
        except Exception as exc:  # noqa: BLE001 — retried next minute
            logger.error("infra.watch.send_failed reason=%s", type(exc).__name__)
            return False


def disk_alert_free_gb(environ: Mapping[str, str] = os.environ) -> float:
    raw = environ.get(DISK_ALERT_ENV, "").strip()
    if not raw:
        return DEFAULT_DISK_ALERT_FREE_GB
    try:
        return float(raw)
    except ValueError:
        logger.warning("infra.watch.bad_threshold %s is not a number", DISK_ALERT_ENV)
        return DEFAULT_DISK_ALERT_FREE_GB


def _ping_database() -> None:
    with admin_session() as session:  # reads no table: only "does Postgres answer"
        session.execute(text("SELECT 1"))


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
        ping_database=_ping_database,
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
