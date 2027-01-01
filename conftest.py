"""Repo-wide test isolation: every pytest run uses `qualify_test` + Redis db 15, never the
development `qualify` (see `testing/testdb.py` for why and how).

- Import time: unset DSNs / Redis URL are pointed at the test targets — before any
  engine exists (the sanctioned DB doors create theirs lazily, on first use).
- `pytest_configure`: the guardrail. A DSN naming a non-`*_test` database, or Redis db 0,
  aborts the run, whatever command was used.
- After collection, when `db` tests are selected: `qualify_test` is created / migrated
  forward (never emptied), and every sanctioned door is checked to really connect there.
- `--reset-test-db`: DROP + CREATE + migrate `qualify_test` BEFORE the run. Explicit only:
  without it, whatever a run leaves stays in `qualify_test` for inspection.
- With pytest-xdist (`-n`): each worker has its own copy of `qualify_test`
  (`qualify_gw0_test`, ...) and its own Redis db; `--reset-test-db` runs once, before them.
- After collection: what collection built is frozen out of the garbage collector.
- Every test: no export to a real Langfuse (`_no_langfuse_export`).
- Every test not marked `integration`: the R2 keys are blanked, and botocore in the pytest
  process refuses a request to `*.r2.cloudflarestorage.com` (`_no_real_bucket`).
"""

from __future__ import annotations

import gc
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "testing"))

import testdb  # noqa: E402

testdb.apply_test_defaults()
if "PYTEST_XDIST_WORKER" in os.environ:
    testdb.point_at_worker(os.environ["PYTEST_XDIST_WORKER"])

#: The business every offline test's paid reads are charged to (ADR 42 R5).
OFFLINE_TEST_TENANT = UUID("0ff11e00-0000-4000-8000-00000000c0de")


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--reset-test-db",
        action="store_true",
        default=False,
        help="Drop, recreate and migrate the TEST database (qualify_test) and flush the "
        "test Redis db before running. Never touches the development database.",
    )


def pytest_configure(config: pytest.Config) -> None:
    try:
        testdb.require_safe()
    except testdb.DbGuardError as exc:
        pytest.exit(str(exc), returncode=pytest.ExitCode.USAGE_ERROR)


# Only pytest-xdist calls it, in the controller, before any worker exists.
@pytest.hookimpl(optionalhook=True)
def pytest_xdist_setupnodes(config: pytest.Config) -> None:
    if not config.getoption("--reset-test-db"):
        return
    try:
        testdb.reset()
    except Exception as exc:  # noqa: BLE001 — a refusal, or Postgres not running
        pytest.exit(
            f"The test database was not reset ({type(exc).__name__}: {exc})",
            returncode=pytest.ExitCode.USAGE_ERROR,
        )


# `trylast`: pytest's own `-m` / `-k` deselection is ALSO a `pytest_collection_modifyitems`
# hook, and conftest hooks run before built-in plugins. Without `trylast` this saw every
# collected `db` test even under `-m "not db"`, tried to reach Postgres, and aborted the
# offline-only CI job (found 2026-10-05 by the first `ci` run of the `test` job).
@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    needs_db = any(item.get_closest_marker("db") for item in items)
    workerinput = getattr(config, "workerinput", None)
    if workerinput is not None:
        if needs_db:
            _prepare_worker(workerinput)
        return
    reset = config.getoption("--reset-test-db")
    if not (needs_db or reset):
        return  # no database work: unit-only runs never need Postgres up
    try:
        status = testdb.reset() if reset else testdb.ensure()
        if needs_db:
            testdb.verify_live_connections()
    except testdb.DbGuardError as exc:
        pytest.exit(str(exc), returncode=pytest.ExitCode.USAGE_ERROR)
    except Exception as exc:  # noqa: BLE001 — e.g. Postgres not running: say so plainly
        pytest.exit(
            f"The test database is not usable ({type(exc).__name__}: {exc}). "
            "Is Postgres up (`just up`)?",
            returncode=pytest.ExitCode.USAGE_ERROR,
        )
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_line(f"test database: {status}")


def _prepare_worker(workerinput: dict[str, str]) -> None:
    # `UsageError`, not `pytest.exit`: it is what xdist reports from a worker, with its text.
    try:
        testdb.prepare_worker(workerinput["workerid"], workerinput["testrunuid"])
        testdb.verify_live_connections()
    except testdb.DbGuardError as exc:
        raise pytest.UsageError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — e.g. Postgres not running: say so plainly
        raise pytest.UsageError(
            f"The test database is not usable ({type(exc).__name__}: {exc}). "
            "Is Postgres up (`just up`)?"
        ) from exc


def pytest_collection_finish(session: pytest.Session) -> None:
    """The video steps call `gc.collect()` after each decoder and encoder (`release_memory`),
    and each call walks every live object: with the whole suite collected that was most of
    the time of the tests that assemble video (`test_clip_approved_edit_db.py`: 53 s alone,
    267 s in the `db` run). Modules and test items live as long as the session, so they are
    moved out of the collector's sight; what the tests create is collected as before."""
    gc.collect()
    gc.freeze()


@pytest.fixture(autouse=True)
def _no_langfuse_export(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No test traces to a real Langfuse. Since 2026-10-13 the app's .env carries the
    LANGFUSE_* keys, and modules that load it (`load_dotenv`) would make the suite export
    its spans to the local server — and make tracing state leak between tests. A test that
    needs tracing configures its own client (`observability.capture_spans`)."""
    from qualify_shared import observability

    for name in (observability.PUBLIC_KEY_ENV, observability.SECRET_KEY_ENV):
        monkeypatch.delenv(name, raising=False)
    observability.reset()
    yield
    observability.reset()


@pytest.fixture(autouse=True)
def _no_real_bucket(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keeps a test not marked `integration` off the real bucket (m-25460583): a shell or a
    `load_dotenv` may carry production's keys, and that bucket refuses deletes for 90 days.

    - The keys are blanked before the test. Blank, not deleted, so
      `load_dotenv(override=False)` cannot put them back.
    - `load_dotenv(override=True)` can (Reflex's rxconfig does it, on the first import of the
      app), so botocore also refuses to send to `*.r2.cloudflarestorage.com`.

    Both last one test, in the pytest process. Not covered: a child process a test starts, and
    what runs before this fixture (collection, module or session fixtures)."""
    if request.node.get_closest_marker("integration"):
        return
    for name in (
        "QUALIFY_R2_ENDPOINT_URL",
        "QUALIFY_R2_ACCESS_KEY_ID",
        "QUALIFY_R2_SECRET_ACCESS_KEY",
        "QUALIFY_R2_BUCKET",
    ):
        monkeypatch.setenv(name, "")
    try:
        from botocore.httpsession import URLLib3Session
    except ImportError:  # a package suite that does not install boto3
        return
    send = URLLib3Session.send

    def refuse_r2(session: URLLib3Session, prepared: Any) -> Any:
        if (urlsplit(prepared.url).hostname or "").endswith(".r2.cloudflarestorage.com"):
            raise RuntimeError("a test tried to reach the real bucket (m-25460583)")
        return send(session, prepared)

    monkeypatch.setattr(URLLib3Session, "send", refuse_r2)


@pytest.fixture(autouse=True)
def _scrapecreators_gate_offline(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The ScrapeCreators gate (ADR 42 R2) reads and writes `vendor_balance` on every
    call. Offline tests get an empty in-memory balance (= no floor known yet), the switch
    on and no 402 stop carried over from another test; a test that exercises the gate
    installs its own store. Nothing here ever reaches the vendor: tests still pass a
    `MockTransport` client, as before."""
    try:
        from qualify_api.vendors import scrapecreators, uncapped, usage
        from qualify_api.vendors.balance import InMemoryBalanceStore
        from qualify_api.vendors.balance_alert import LowBalanceAlert, NullTeamNotifier
    except ImportError:  # a package suite that does not install qualify_api
        yield
        return
    monkeypatch.delenv(scrapecreators.PAID_SWITCH_ENV, raising=False)
    scrapecreators.configure_balance_store(InMemoryBalanceStore())
    # R5 (m-24854849): a charged call books its credit here, never in Postgres.
    usage.configure_store(usage.InMemoryUsageStore())
    # m-24956180: whether a business is uncapped is read here, never in Postgres.
    uncapped.configure_store(uncapped.InMemoryUncappedStore())
    # VE-04b (m-24921057): a paid transcript's consumption-ledger row goes nowhere offline.
    scrapecreators.configure_consumption_ledger(lambda **_row: None)
    # m-24955649: a paid Claude call's ledger booking goes nowhere offline (a test that
    # checks the booking installs its own recorder).
    from qualify_api import claude_tools

    claude_tools.configure_consumption_sink(lambda _record: None)
    # Never the production alert: a developer's .env may carry a real Lark webhook.
    scrapecreators.configure_balance_alert(
        LowBalanceAlert(NullTeamNotifier(), dispatch=lambda job: job())
    )
    scrapecreators.reset_halt()
    # R5: the gate refuses a read no business is charged for — and no business is in
    # scope by default, so a screen path that forgets `usage.charge_to` fails its test.
    # A test of the vendor module itself asks for `paid_reads_charged`.
    yield
    scrapecreators.configure_balance_store(None)
    usage.configure_store(None)
    uncapped.configure_store(None)
    scrapecreators.configure_consumption_ledger(None)
    claude_tools.configure_consumption_sink(None)
    scrapecreators.configure_balance_alert(None)
    scrapecreators.reset_halt()


@pytest.fixture
def paid_reads_charged() -> Iterator[UUID]:
    """Opt-in (ADR 42 R5): charge every paid read of the test to a placeholder business
    (in memory only) — for tests of the vendor module itself, where who pays is not
    the point. Screen paths must open their own `usage.charge_to`."""
    from qualify_api.vendors import usage

    with usage.charge_to(OFFLINE_TEST_TENANT):
        yield OFFLINE_TEST_TENANT
