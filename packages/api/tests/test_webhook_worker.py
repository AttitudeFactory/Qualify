"""`python -m qualify_api.webhooks.worker` argument handling (QUA-147) — offline: the
queue and the processor are replaced, so nothing touches a database."""

from __future__ import annotations

import asyncio
import threading
from datetime import timedelta

import pytest

from qualify_api.webhooks import worker
from qualify_api.webhooks.repository import RETENTION, PurgeReport


class RecordingQueue:
    calls: list[tuple] = []

    def purge_expired(self, *, now, older_than, execute):
        RecordingQueue.calls.append(("expired", older_than, execute))
        return PurgeReport(events=2, deliveries=1, executed=execute)

    def purge_by_entry_id(self, *, entry_id, execute):
        RecordingQueue.calls.append(("account", entry_id, execute))
        return PurgeReport(events=0, deliveries=0, executed=execute)

    def requeue_unsupported_comments(self, *, now, execute, entry_id=None):
        RecordingQueue.calls.append(("requeue", entry_id, execute))
        return 3

    def requeue_unsupported_postbacks(self, *, now, execute, entry_id=None):
        RecordingQueue.calls.append(("requeue-postbacks", entry_id, execute))
        return 4


@pytest.fixture(autouse=True)
def fake_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    RecordingQueue.calls = []
    monkeypatch.setattr(worker, "WebhookQueue", RecordingQueue)
    monkeypatch.setattr(worker, "_load_dotenv", lambda: None)


def test_purge_is_a_dry_run_by_default(capsys) -> None:
    assert worker.main(["--purge"]) == 0
    assert RecordingQueue.calls == [("expired", RETENTION, False)]
    assert "would delete (dry run)" in capsys.readouterr().out


def test_purge_execute_deletes(capsys) -> None:
    assert worker.main(["--purge", "--execute"]) == 0
    assert RecordingQueue.calls == [("expired", RETENTION, True)]
    assert "deleted events=2 deliveries=1" in capsys.readouterr().out


def test_account_purge_is_a_dry_run_by_default() -> None:
    assert worker.main(["--purge-account", "ig-1"]) == 0
    assert RecordingQueue.calls == [("account", "ig-1", False)]


def test_execute_without_a_purge_is_refused() -> None:
    assert worker.main(["--once", "--execute"]) == 2
    assert worker.main(["--execute"]) == 2
    assert RecordingQueue.calls == []


def test_modes_are_mutually_exclusive() -> None:
    with pytest.raises(SystemExit):
        worker.main(["--once", "--purge"])
    with pytest.raises(SystemExit):
        worker.main(["--requeue-comments", "--purge"])


def test_requeue_comments_is_a_dry_run_by_default(capsys) -> None:
    assert worker.main(["--requeue-comments"]) == 0
    assert RecordingQueue.calls == [("requeue", None, False)]
    assert "would requeue (dry run) events=3" in capsys.readouterr().out


def test_requeue_comments_execute_for_one_account(capsys) -> None:
    assert worker.main(["--requeue-comments", "--account", "ig-1", "--execute"]) == 0
    assert RecordingQueue.calls == [("requeue", "ig-1", True)]
    assert "requeued events=3" in capsys.readouterr().out


def test_requeue_postbacks_is_a_dry_run_by_default(capsys) -> None:
    assert worker.main(["--requeue-postbacks"]) == 0
    assert RecordingQueue.calls == [("requeue-postbacks", None, False)]
    assert "instagram postbacks: would requeue (dry run) events=4" in capsys.readouterr().out


def test_requeue_postbacks_execute_for_one_account(capsys) -> None:
    assert worker.main(["--requeue-postbacks", "--account", "ig-1", "--execute"]) == 0
    assert RecordingQueue.calls == [("requeue-postbacks", "ig-1", True)]
    assert "instagram postbacks: requeued events=4" in capsys.readouterr().out


def test_the_two_requeues_are_exclusive() -> None:
    with pytest.raises(SystemExit):
        worker.main(["--requeue-postbacks", "--requeue-comments"])


def test_account_without_requeue_is_refused() -> None:
    assert worker.main(["--purge", "--account", "ig-1"]) == 2
    assert RecordingQueue.calls == []


def test_a_too_short_interval_is_refused() -> None:
    assert worker.main(["--interval", str(worker.MIN_INTERVAL_SECONDS - 1)]) == 2


def test_retention_plus_purge_cadence_stays_within_thirty_days() -> None:
    """The QUA-127 arithmetic: 29 days retention + one purge every 24 h ≤ 30 days."""
    assert RETENTION + worker.PURGE_EVERY <= timedelta(days=30)


# --- m-25017174: messages first, housekeeping on its own clocks ------------------------


class _Batches:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def run_once(self, *, limit: int = 100):
        self.log.append("batch")
        from qualify_api.webhooks.processor import ProcessReport

        return ProcessReport()


def _housekeeping(log: list[str], now: list[float], *, prefill: object = object()):
    async def sentiment() -> None:
        log.append("sentiment")

    async def comments() -> None:
        log.append("comments")

    async def prefill_pass(_runner) -> None:
        log.append("prefill")

    return worker._Housekeeping(
        queue=RecordingQueue(),
        prefill=prefill,  # type: ignore[arg-type]
        purge=lambda _queue: log.append("purge"),
        sentiment_sweep=sentiment,
        comment_sweep=comments,
        prefill_pass=prefill_pass,
        monotonic=lambda: now[0],
    )


async def test_the_message_batch_runs_before_the_sweeps_and_the_prefill() -> None:
    log: list[str] = []
    now = [0.0]
    await worker.run_loop(
        _Batches(log),
        _housekeeping(log, now),
        interval=5,
        limit=10,
        sleep=lambda _s: _noop(),
        monotonic=lambda: now[0],
        max_passes=1,
    )
    assert log == ["batch", "purge", "sentiment", "comments", "prefill"]


async def _noop() -> None:
    return None


class _Held:
    """Housekeeping that runs until it is let go, like a sweep waiting for Claude."""

    def __init__(self) -> None:
        self.runs = 0
        self.go = threading.Event()

    async def run_due(self) -> None:
        self.runs += 1
        await asyncio.to_thread(self.go.wait)


async def test_messages_do_not_wait_for_a_sweep_and_sweeps_do_not_pile_up() -> None:
    log: list[str] = []
    held = _Held()

    async def tick(_seconds: float) -> None:
        await asyncio.sleep(0)
        if len(log) == 10:
            assert held.runs == 1  # ten batches went by while the same sweep was running
            held.go.set()

    await asyncio.wait_for(
        worker.run_loop(
            _Batches(log),
            held,  # type: ignore[arg-type]
            interval=5,
            limit=10,
            sleep=tick,
            max_passes=10,
        ),
        timeout=10,
    )
    assert log == ["batch"] * 10


async def test_a_message_waits_one_tick_at_most_while_a_sweep_runs() -> None:
    """The whole wait is the tick: the loop asks to sleep `interval`, sweep or no sweep."""
    held, slept = _Held(), []

    async def tick(seconds: float) -> None:
        slept.append(seconds)
        await asyncio.sleep(0)
        if len(slept) == 3:
            held.go.set()

    await worker.run_loop(
        _Batches([]),
        held,  # type: ignore[arg-type]
        interval=5,
        limit=10,
        sleep=tick,
        monotonic=lambda: 0.0,
        max_passes=3,
    )
    assert slept == [5, 5, 5]


async def test_a_sweep_that_runs_over_fifteen_minutes_is_logged_once(caplog) -> None:
    held, now = _Held(), [0.0]

    async def tick(_seconds: float) -> None:
        now[0] += 5
        if now[0] <= 900:
            assert "still running" not in caplog.text
        await asyncio.sleep(0)
        if now[0] == 2_000:
            held.go.set()

    with caplog.at_level("WARNING"):
        await worker.run_loop(
            _Batches([]),
            held,  # type: ignore[arg-type]
            interval=5,
            limit=10,
            sleep=tick,
            monotonic=lambda: now[0],
            max_passes=400,
        )
    assert held.runs == 1
    assert [r.getMessage() for r in caplog.records] == [
        "webhooks.housekeeping still running after 15 min"
    ]


async def test_housekeeping_that_raises_does_not_stop_the_messages(caplog) -> None:
    log: list[str] = []

    class Broken:
        async def run_due(self) -> None:
            raise RuntimeError("boom")

    await worker.run_loop(
        _Batches(log),
        Broken(),  # type: ignore[arg-type]
        interval=5,
        limit=10,
        sleep=lambda _s: asyncio.sleep(0),
        max_passes=5,
    )
    assert log == ["batch"] * 5
    assert "webhooks.housekeeping failed" in caplog.text


async def test_stopping_the_loop_stops_its_housekeeping() -> None:
    cancelled = []

    class Waiting:
        async def run_due(self) -> None:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.append(True)
                raise

    loop = asyncio.create_task(
        worker.run_loop(_Batches([]), Waiting(), interval=5, limit=10)  # type: ignore[arg-type]
    )
    await asyncio.sleep(0.05)
    loop.cancel()
    with pytest.raises(asyncio.CancelledError):
        await loop
    await asyncio.sleep(0)
    assert cancelled == [True]


async def test_a_five_second_tick_does_not_run_the_sweeps_or_the_prefill_more_often() -> None:
    log: list[str] = []
    now = [0.0]
    housekeeping = _housekeeping(log, now)
    for _ in range(121):  # t = 0 … 600 s
        await housekeeping.run_due()
        now[0] += 5
    assert log.count("purge") == 1  # every 24 h
    assert log.count("sentiment") == log.count("comments") == 2  # t = 0 and t = 600 (10 min)
    assert log.count("prefill") == 21  # t = 0, 30, …, 600: every 30 s, as before


async def test_no_prefill_runner_means_no_prefill_pass() -> None:
    log: list[str] = []
    await _housekeeping(log, [0.0], prefill=None).run_due()
    assert "prefill" not in log


def test_the_default_interval_is_five_seconds_and_the_override_still_works(monkeypatch) -> None:
    assert worker.DEFAULT_INTERVAL_SECONDS == 5
    assert worker.build_parser().parse_args([]).interval == 5
    seen: list[int] = []

    async def fake_loop(*, interval: int, limit: int) -> None:
        seen.append(interval)

    monkeypatch.setattr(worker, "_run_loop", fake_loop)
    assert worker.main([]) == 0
    assert worker.main(["--interval", "30"]) == 0
    assert seen == [5, 30]
