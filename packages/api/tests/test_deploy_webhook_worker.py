"""Static guards on `deploy/docker-compose.prod.yml` for the QUA-147 webhook processor.

The receiver only RECORDS Meta webhooks; without a running processor every mention stays
`pending`. These checks pin that production runs it by default and that it publishes nothing.
The calendar-worker's own guards live in `test_deploy_calendar_worker.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE = yaml.safe_load(
    (REPO_ROOT / "deploy" / "docker-compose.prod.yml").read_text(encoding="utf-8")
)
SERVICES = COMPOSE["services"]


def test_webhook_worker_runs_by_default() -> None:
    worker = SERVICES["webhook-worker"]
    assert "profiles" not in worker  # no profile: it starts with every `up`
    assert worker["restart"] == "unless-stopped"
    command = worker["command"]
    assert command[:3] == ["python", "-m", "qualify_api.webhooks.worker"]
    assert "--interval" in command
    assert "--once" not in command  # a long-running loop, not a one-shot


def test_webhook_worker_publishes_nothing_and_exposes_nothing() -> None:
    worker = SERVICES["webhook-worker"]
    assert "ports" not in worker
    assert "volumes" not in worker
    assert not any("planner" in str(part) for part in worker["command"])
    assert worker["depends_on"]["postgres"]["condition"] == "service_healthy"


def test_webhook_worker_interval_defaults_to_five_seconds_with_the_env_override() -> None:
    """m-25017174: 30 s made every inbound message wait up to half a minute."""
    command = SERVICES["webhook-worker"]["command"]
    assert command[command.index("--interval") + 1] == "${QUALIFY_WEBHOOK_WORKER_INTERVAL:-5}"


def test_no_new_service_for_the_conversations_poll() -> None:
    """m-25017174: the poll runs on a thread of conversations-worker, not a new container."""
    command = SERVICES["conversations-worker"]["command"]
    assert "--sync" in command and "--sync-only" not in command
    assert not any("sync" in name and name != "conversations-worker" for name in SERVICES)


def test_the_two_services_that_run_sentiment_ship_it_on_with_a_cap() -> None:
    """m-24854496: on through the compose defaults, off with one line in the server's env."""
    on = {name for name, s in SERVICES.items() if _sentiment(s)}
    assert on == {"reflex", "webhook-worker"}
    for name in on:
        assert _sentiment(SERVICES[name]) == {
            "QUALIFY_SENTIMENT_PROVIDER": "${QUALIFY_SENTIMENT_PROVIDER:-haiku}",
            "QUALIFY_SENTIMENT_MAX_USD_PER_DAY": "${QUALIFY_SENTIMENT_MAX_USD_PER_DAY:-0.10}",
        }


def _sentiment(service: dict) -> dict:
    env = service.get("environment") or {}
    return {k: v for k, v in env.items() if k.startswith("QUALIFY_SENTIMENT_")}
