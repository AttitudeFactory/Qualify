"""`assert_local` of the Alta prefill cost measurement: it spends real money and writes as the
owner, so it only runs on a database of this machine. Pure: no Postgres."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "evals" / "alta_prefill_cost" / "run_experiment.py"
LOCAL = "postgresql+psycopg://u:s3cr3t@localhost:5432/q"
DSN_NAMES = ("QUALIFY_APP_DSN", "QUALIFY_ADMIN_DSN", "QUALIFY_MIGRATION_DSN")


@pytest.fixture
def experiment(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("alta_prefill_cost_experiment", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # its dataclass looks itself up
    spec.loader.exec_module(module)
    for name in ("PGHOSTADDR", "PGSERVICE", "QUALIFY_DEPLOY_ENV"):
        monkeypatch.delenv(name, raising=False)
    for name in DSN_NAMES:
        monkeypatch.setenv(name, LOCAL)
    return module


def _refusal(experiment: ModuleType) -> str:
    with pytest.raises(SystemExit) as stopped:
        experiment.assert_local()
    message = str(stopped.value.code)
    for leaked in ("s3cr3t", "postgresql", "db.example", "203.0.113"):
        assert leaked not in message
    return message


@pytest.mark.parametrize(
    "dsn",
    [
        LOCAL,
        "postgresql+psycopg://u:p@127.0.0.1/q",
        "postgresql+psycopg://u:p@[::1]:5432/q",
        f"{LOCAL}?application_name=x&connect_timeout=5&sslmode=disable",
    ],
)
def test_a_local_database_is_accepted(
    experiment: ModuleType, monkeypatch: pytest.MonkeyPatch, dsn: str
) -> None:
    for name in DSN_NAMES:
        monkeypatch.setenv(name, dsn)
    monkeypatch.setenv("PGHOSTADDR", "127.0.0.1")
    experiment.assert_local()


@pytest.mark.parametrize("name", DSN_NAMES)
@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql+psycopg://u:s3cr3t@db.example/q",
        "postgresql+psycopg://u:s3cr3t@db.example,@localhost:5432/q",
        "postgresql+psycopg://u:s3cr3t@/q",
        f"{LOCAL}?host=db.example",
        f"{LOCAL}?conninfo=hostaddr%3D203.0.113.9",
        f"{LOCAL}#?host=db.example",
        "postgresql+psycopg://u:s3cr3t@localhost:s3cr3t/q",
        "host=db.example password=s3cr3t",
    ],
)
def test_a_dsn_that_may_leave_this_machine_is_refused(
    experiment: ModuleType, monkeypatch: pytest.MonkeyPatch, name: str, dsn: str
) -> None:
    monkeypatch.setenv(name, dsn)
    assert name in _refusal(experiment)


@pytest.mark.parametrize(
    ("variable", "value"),
    [("PGSERVICE", "production"), ("PGSERVICE", ""), ("PGHOSTADDR", "203.0.113.9")],
)
def test_a_libpq_variable_that_moves_the_connection_is_refused(
    experiment: ModuleType, monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)
    assert variable in _refusal(experiment)
