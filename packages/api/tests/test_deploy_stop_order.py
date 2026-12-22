"""A deploy stops the slow workers before the web app (m-25382874).

`docker compose up -d` recreates every container (old one stopped, new one only created), in
dependency order, before it starts any. A service with a long `stop_grace_period` that the
web app does not depend on would keep the app down for as long as it takes to stop. The
`docker-deploy` CI job proves the same with real Compose
(`.github/scripts/deploy_stop_order.py`).
"""

from __future__ import annotations

import importlib.util
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICES: dict[str, Any] = yaml.safe_load(
    (REPO_ROOT / "deploy" / "docker-compose.prod.yml").read_text(encoding="utf-8")
)["services"]


def _script() -> ModuleType:
    path = REPO_ROOT / ".github" / "scripts" / "deploy_stop_order.py"
    spec = importlib.util.spec_from_file_location("deploy_stop_order", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _script()


def _dependencies(services: Mapping[str, Any], name: str) -> set[str]:
    """Everything `name` depends on, at any distance; a cycle includes `name` itself."""
    found: set[str] = set()
    pending = list(services[name].get("depends_on") or {})
    while pending:
        dependency = pending.pop()
        if dependency not in found:
            found.add(dependency)
            pending.extend(services[dependency].get("depends_on") or {})
    return found


def test_the_slow_workers_are_the_known_ones() -> None:
    # a guard on the guard: an unread grace period would make the tests below pass empty
    assert script.slow_services(SERVICES) == [
        "connection-purge-worker",
        "creative-worker",
        "media-worker",
        "reels-worker",
    ]


@pytest.mark.parametrize("web", script.WEB)
def test_every_slow_service_stops_before_the_web_app(web: str) -> None:
    late = set(script.slow_services(SERVICES)) - _dependencies(SERVICES, web)
    assert not late, f"add {sorted(late)} to x-after-slow-workers: {web} would wait for them, down"


@pytest.mark.parametrize("name", script.slow_services(SERVICES))
def test_a_slow_worker_only_orders_the_web_app(name: str) -> None:
    assert "profiles" not in SERVICES[name]  # `up` would refuse a dependency that is off
    for web in set(script.WEB) - {"caddy"}:  # caddy waits through the app
        # `service_healthy` would let a broken worker keep the app down; `restart: true`
        # makes Compose stop the app BEFORE it recreates the worker
        assert SERVICES[web]["depends_on"][name] == {"condition": "service_started"}


def test_no_dependency_cycle() -> None:
    assert [name for name in SERVICES if name in _dependencies(SERVICES, name)] == []


def test_the_ci_proof_keeps_the_shape_of_the_stack() -> None:
    fake = script.stand_in(SERVICES, image="any", log_dir="/tmp/log")["services"]
    assert set(script.WEB) | set(script.slow_services(SERVICES)) <= set(fake)
    assert "migrate" not in fake
    for name, service in fake.items():
        assert service["depends_on"] == (SERVICES[name].get("depends_on") or {})
        assert service.get("stop_grace_period") == SERVICES[name].get("stop_grace_period")


def test_the_ci_proof_sees_an_app_stopped_too_early() -> None:
    web = [f"{name} stopping" for name in script.WEB]
    good = ["w stopping", "w stopped", *web]
    assert script.misplaced(good, ["w"]) == []
    early = ["w stopping", web[0], "w stopped", *web[1:]]
    assert script.misplaced(early, ["w"]) == ["api was stopped before w had finished"]
    assert script.misplaced(web, ["w"]) == ["never logged: w stopped"]


@pytest.mark.parametrize(
    ("text", "expected"), [(None, 10), ("150s", 150), ("4m", 240), ("1m30s", 90)]
)
def test_grace_periods_are_read(text: str | None, expected: int) -> None:
    assert script.seconds(text) == expected
