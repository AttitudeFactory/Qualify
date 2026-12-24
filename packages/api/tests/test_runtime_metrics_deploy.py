"""Runtime metrics (m-25398455, m-25398458): on in production in every process, by name."""

from __future__ import annotations

from pathlib import Path

import pytest

from qualify_api.runtime_metrics import store

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICES = yaml.safe_load(
    (REPO_ROOT / "deploy" / "docker-compose.prod.yml").read_text(encoding="utf-8")
)["services"]


APP = {
    name: service["environment"]
    for name, service in SERVICES.items()
    if "QUALIFY_APP_DSN" in (service.get("environment") or {})
}
ONE_SHOT = {"migrate", "connection-purge"}


def test_every_app_process_is_measured_under_its_own_name() -> None:
    assert {name for name in APP if name not in ONE_SHOT} == set(store.PROCESSES)
    assert all(environment["QUALIFY_RUNTIME_METRICS"] == "1" for environment in APP.values())
    names = {name: env.get("QUALIFY_PROCESS_NAME") or env["PGAPPNAME"] for name, env in APP.items()}
    assert names == {name: name for name in APP}
